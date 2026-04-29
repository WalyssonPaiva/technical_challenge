from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.time import ensure_utc, utcnow
from app.db.models import (
    Address,
    Company,
    Contact,
    ContactDeal,
    Deal,
    ReviewItem,
    SyncRun,
    SyncState,
)
from app.integrations.crm.client import (
    MockCRMClient,
    address_payload_from_model,
    company_payload_from_model,
    contact_payload_from_model,
    deal_payload_from_model,
)
from app.services.matching.service import CompanyMatcher
from app.services.sync.locks import SyncAlreadyRunningError, SyncLock
from app.services.sync.types import SyncItemResult, SyncOptions, SyncRunResult

ENTITY_ORDER = ("company", "address", "contact", "deal")
ROW_MAX_ATTEMPTS = 3
logger = logging.getLogger(__name__)


class SyncService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        crm_client_factory,
        company_matcher: CompanyMatcher,
        lock: SyncLock,
    ):
        self.settings = settings
        self.session_factory = session_factory
        self.crm_client_factory = crm_client_factory
        self.company_matcher = company_matcher
        self.lock = lock

    def run(self, options: SyncOptions) -> SyncRunResult:
        with self.session_factory() as session:
            with self.lock.acquire(session):
                logger.info(
                    "Starting sync run trigger_source=%s dry_run=%s no_llm=%s",
                    options.trigger_source,
                    options.dry_run,
                    options.no_llm,
                )
                run = SyncRun(
                    trigger_source=options.trigger_source,
                    dry_run=options.dry_run,
                    no_llm=options.no_llm,
                    status="running",
                    summary={},
                )
                session.add(run)
                session.commit()

                result = SyncRunResult(
                    run_id=str(run.id),
                    status="running",
                    started_at=run.started_at,
                    trigger_source=options.trigger_source,
                    dry_run=options.dry_run,
                    no_llm=options.no_llm,
                )
                client = self.crm_client_factory()

                try:
                    self._pull(session, client, result, options)
                    self._push(session, client, result, options)
                    result.status = "completed_with_errors" if result.failed else "completed"
                except Exception as exc:  # pragma: no cover
                    result.status = "failed"
                    self._record(result, "system", "sync", "failed", message=str(exc))
                finally:
                    result.finished_at = utcnow()
                    run.status = result.status
                    run.finished_at = result.finished_at
                    run.summary = result.model_dump(mode="json")
                    session.add(run)
                    session.commit()
                    logger.info(
                        "Finished sync run run_id=%s status=%s processed=%s succeeded=%s failed=%s skipped=%s needs_review=%s",
                        result.run_id,
                        result.status,
                        result.processed,
                        result.succeeded,
                        result.failed,
                        result.skipped,
                        result.needs_review,
                    )

                return result

    def _pull(
        self,
        session: Session,
        client: MockCRMClient,
        result: SyncRunResult,
        options: SyncOptions,
    ) -> None:
        for entity_type in ENTITY_ORDER:
            logger.info("Pulling remote %s rows into local db", entity_type)
            state = session.get(SyncState, entity_type)
            updated_since = ensure_utc(state.last_remote_updated_at) if state else None
            latest_seen = updated_since
            had_failures = False

            for remote in client.list_records(
                entity_type,
                updated_since=updated_since,
                include_deleted=True,
            ):
                remote_updated_at = self._parse_datetime(remote["updated_at"])
                if latest_seen is None or remote_updated_at > latest_seen:
                    latest_seen = remote_updated_at
                if not self._process_pull_row(session, result, entity_type, remote, options):
                    had_failures = True

            if latest_seen and not had_failures and not options.dry_run:
                state = state or SyncState(entity_type=entity_type)
                state.last_remote_updated_at = latest_seen
                state.updated_at = utcnow()
                session.add(state)
                session.commit()

    def _push(
        self,
        session: Session,
        client: MockCRMClient,
        result: SyncRunResult,
        options: SyncOptions,
    ) -> None:
        for entity_type in ENTITY_ORDER:
            logger.info("Pushing local %s rows to remote api", entity_type)
            model = self._model_for(entity_type)
            stmt = select(model).where(model.needs_sync.is_(True)).order_by(model.updated_at.asc())
            for record in session.scalars(stmt).all():
                self._process_push_row(session, client, result, entity_type, record, options)

    def _process_pull_row(
        self,
        session: Session,
        result: SyncRunResult,
        entity_type: str,
        remote: dict[str, Any],
        options: SyncOptions,
    ) -> bool:
        external_id = str(remote.get("id")) if remote.get("id") else None
        for attempt in range(1, ROW_MAX_ATTEMPTS + 1):
            try:
                self._pull_record(session, result, entity_type, remote, options)
                return True
            except Exception as exc:
                session.rollback()
                logger.warning(
                    "Pull row attempt %s/%s failed entity_type=%s external_id=%s error=%s",
                    attempt,
                    ROW_MAX_ATTEMPTS,
                    entity_type,
                    external_id,
                    exc,
                )
                if attempt >= ROW_MAX_ATTEMPTS:
                    self._record(
                        result,
                        entity_type,
                        "pull",
                        "failed",
                        external_id=external_id,
                        message=f"Skipped after {ROW_MAX_ATTEMPTS} attempts: {exc}",
                    )
                    return False
        return False

    def _process_push_row(
        self,
        session: Session,
        client: MockCRMClient,
        result: SyncRunResult,
        entity_type: str,
        record,
        options: SyncOptions,
    ) -> bool:
        local_id = record.id
        external_id = record.external_id
        for attempt in range(1, ROW_MAX_ATTEMPTS + 1):
            try:
                self._push_record(session, client, result, entity_type, record, options)
                return True
            except Exception as exc:
                session.rollback()
                logger.warning(
                    "Push row attempt %s/%s failed entity_type=%s local_id=%s external_id=%s error=%s",
                    attempt,
                    ROW_MAX_ATTEMPTS,
                    entity_type,
                    local_id,
                    external_id,
                    exc,
                )
                if attempt >= ROW_MAX_ATTEMPTS:
                    error_message = f"Skipped after {ROW_MAX_ATTEMPTS} attempts: {exc}"
                    failed_record = session.get(self._model_for(entity_type), local_id)
                    if failed_record is not None:
                        failed_record.sync_error = error_message
                        session.add(failed_record)
                        session.commit()
                    self._record(
                        result,
                        entity_type,
                        "push",
                        "failed",
                        local_id=local_id,
                        external_id=external_id,
                        message=error_message,
                    )
                    return False
        return False

    def _pull_record(self, session: Session, result: SyncRunResult, entity_type: str, remote: dict[str, Any], options: SyncOptions) -> None:
        if entity_type == "company":
            self._pull_company(session, result, remote, options)
        elif entity_type == "address":
            self._pull_address(session, result, remote, options)
        elif entity_type == "contact":
            self._pull_contact(session, result, remote, options)
        else:
            self._pull_deal(session, result, remote, options)

    def _push_record(self, session: Session, client: MockCRMClient, result: SyncRunResult, entity_type: str, record, options: SyncOptions) -> None:
        if entity_type == "company":
            self._push_company(session, client, result, record, options)
        elif entity_type == "address":
            self._push_address(session, client, result, record, options)
        elif entity_type == "contact":
            self._push_contact(session, client, result, record, options)
        else:
            self._push_deal(session, client, result, record, options)

    def _pull_company(self, session: Session, result: SyncRunResult, remote: dict[str, Any], options: SyncOptions) -> None:
        external_id = str(remote["id"])
        company = session.scalar(select(Company).where(Company.external_id == external_id))
        remote_deleted_at = self._parse_optional_datetime(remote.get("deleted_at"))
        remote_updated_at = self._parse_datetime(remote["updated_at"])

        if company is None and remote_deleted_at is None:
            decision = self.company_matcher.match(session, remote, use_llm=not options.no_llm)
            if decision.decision == "review":
                if decision.company_id:
                    company = session.get(Company, decision.company_id)
                    if company and not options.dry_run:
                        company.needs_review = True
                        session.add(company)
                self._save_review(
                    session,
                    entity_type="company",
                    external_id=external_id,
                    local_id=company.id if company else None,
                    reason="company_match_review",
                    payload={"remote": remote, "candidates": self._json_candidates(decision.candidates)},
                    dry_run=options.dry_run,
                )
                self._record(result, "company", "pull", "review", external_id=external_id, local_id=company.id if company else None, message=decision.reason)
                return
            if decision.decision == "match" and decision.company_id:
                company = session.get(Company, decision.company_id)
                if company and not options.dry_run:
                    if company.external_id is None:
                        company.external_id = external_id
                    session.add(company)
                    session.commit()

        if company is None:
            if remote_deleted_at is not None:
                self._record(result, "company", "pull", "skipped", external_id=external_id, message="Remote company is already deleted.")
                return
            if options.dry_run:
                self._record(result, "company", "pull", "skipped", external_id=external_id, message="Dry-run: would create local company.")
                return
            company = Company(
                external_id=external_id,
                name=remote["name"],
                domain=remote.get("domain"),
                industry=remote.get("industry"),
                size=remote.get("size"),
                updated_at=remote_updated_at,
                remote_updated_at=remote_updated_at,
                deleted_at=remote_deleted_at,
                needs_sync=False,
                needs_review=False,
            )
            session.add(company)
            session.commit()
            self._record(result, "company", "pull", "synced", local_id=company.id, external_id=external_id)
            return

        action = self._compare_remote(company, remote_updated_at)
        if action == "skip":
            self._record(result, "company", "pull", "skipped", local_id=company.id, external_id=external_id, message="Already synced.")
            return
        if action == "local_wins":
            if not options.dry_run:
                company.external_id = company.external_id or external_id
                company.needs_sync = True
                session.add(company)
                session.commit()
            self._record(result, "company", "pull", "skipped", local_id=company.id, external_id=external_id, message="Local company is newer.")
            return
        if options.dry_run:
            self._record(result, "company", "pull", "skipped", local_id=company.id, external_id=external_id, message="Dry-run: would update local company.")
            return

        if company.external_id is None:
            company.external_id = external_id
        company.name = remote["name"]
        company.domain = remote.get("domain")
        company.industry = remote.get("industry")
        company.size = remote.get("size")
        self._mark_remote_applied(company, remote_updated_at, remote_deleted_at)
        session.add(company)
        session.commit()
        self._record(result, "company", "pull", "synced", local_id=company.id, external_id=external_id)

    def _pull_address(self, session: Session, result: SyncRunResult, remote: dict[str, Any], options: SyncOptions) -> None:
        external_id = str(remote["id"])
        company = session.scalar(select(Company).where(Company.external_id == str(remote["company_id"])))
        if company is None:
            self._save_review(session, "address", external_id, None, "missing_parent_company", remote, options.dry_run)
            self._record(result, "address", "pull", "review", external_id=external_id, message="Parent company is missing locally.")
            return

        address = session.scalar(select(Address).where(Address.external_id == external_id))
        if address is None:
            address = session.scalar(select(Address).where(Address.company_id == company.id))
        remote_deleted_at = self._parse_optional_datetime(remote.get("deleted_at"))
        remote_updated_at = self._parse_datetime(remote["updated_at"])

        if address is None:
            if remote_deleted_at is not None:
                self._record(result, "address", "pull", "skipped", external_id=external_id, message="Remote address is already deleted.")
                return
            if options.dry_run:
                self._record(result, "address", "pull", "skipped", external_id=external_id, message="Dry-run: would create local address.")
                return
            address = Address(
                external_id=external_id,
                company_id=company.id,
                line1=remote["line1"],
                line2=remote.get("line2"),
                city=remote["city"],
                state=remote.get("state"),
                postal_code=remote.get("postal_code"),
                country=remote["country"],
                updated_at=remote_updated_at,
                remote_updated_at=remote_updated_at,
                deleted_at=remote_deleted_at,
                needs_sync=False,
                needs_review=False,
            )
            session.add(address)
            session.commit()
            self._record(result, "address", "pull", "synced", local_id=address.id, external_id=external_id)
            return

        action = self._compare_remote(address, remote_updated_at)
        if action == "skip":
            self._record(result, "address", "pull", "skipped", local_id=address.id, external_id=external_id, message="Already synced.")
            return
        if action == "local_wins":
            if not options.dry_run:
                address.external_id = address.external_id or external_id
                address.needs_sync = True
                session.add(address)
                session.commit()
            self._record(result, "address", "pull", "skipped", local_id=address.id, external_id=external_id, message="Local address is newer.")
            return
        if options.dry_run:
            self._record(result, "address", "pull", "skipped", local_id=address.id, external_id=external_id, message="Dry-run: would update local address.")
            return

        address.external_id = external_id
        address.company_id = company.id
        address.line1 = remote["line1"]
        address.line2 = remote.get("line2")
        address.city = remote["city"]
        address.state = remote.get("state")
        address.postal_code = remote.get("postal_code")
        address.country = remote["country"]
        self._mark_remote_applied(address, remote_updated_at, remote_deleted_at)
        session.add(address)
        session.commit()
        self._record(result, "address", "pull", "synced", local_id=address.id, external_id=external_id)

    def _pull_contact(self, session: Session, result: SyncRunResult, remote: dict[str, Any], options: SyncOptions) -> None:
        external_id = str(remote["id"])
        company = session.scalar(select(Company).where(Company.external_id == str(remote["company_id"])))
        if company is None:
            self._save_review(session, "contact", external_id, None, "missing_parent_company", remote, options.dry_run)
            self._record(result, "contact", "pull", "review", external_id=external_id, message="Parent company is missing locally.")
            return

        contact = session.scalar(select(Contact).where(Contact.external_id == external_id))
        remote_deleted_at = self._parse_optional_datetime(remote.get("deleted_at"))
        remote_updated_at = self._parse_datetime(remote["updated_at"])

        if contact is None:
            if remote_deleted_at is not None:
                self._record(result, "contact", "pull", "skipped", external_id=external_id, message="Remote contact is already deleted.")
                return
            if options.dry_run:
                self._record(result, "contact", "pull", "skipped", external_id=external_id, message="Dry-run: would create local contact.")
                return
            contact = Contact(
                external_id=external_id,
                company_id=company.id,
                first_name=remote["first_name"],
                last_name=remote["last_name"],
                email=remote.get("email"),
                phone=remote.get("phone"),
                title=remote.get("title"),
                updated_at=remote_updated_at,
                remote_updated_at=remote_updated_at,
                deleted_at=remote_deleted_at,
                needs_sync=False,
                needs_review=False,
            )
            session.add(contact)
            session.commit()
            self._record(result, "contact", "pull", "synced", local_id=contact.id, external_id=external_id)
            return

        action = self._compare_remote(contact, remote_updated_at)
        if action == "skip":
            self._record(result, "contact", "pull", "skipped", local_id=contact.id, external_id=external_id, message="Already synced.")
            return
        if action == "local_wins":
            if not options.dry_run:
                contact.external_id = contact.external_id or external_id
                contact.needs_sync = True
                session.add(contact)
                session.commit()
            self._record(result, "contact", "pull", "skipped", local_id=contact.id, external_id=external_id, message="Local contact is newer.")
            return
        if options.dry_run:
            self._record(result, "contact", "pull", "skipped", local_id=contact.id, external_id=external_id, message="Dry-run: would update local contact.")
            return

        contact.external_id = external_id
        contact.company_id = company.id
        contact.first_name = remote["first_name"]
        contact.last_name = remote["last_name"]
        contact.email = remote.get("email")
        contact.phone = remote.get("phone")
        contact.title = remote.get("title")
        self._mark_remote_applied(contact, remote_updated_at, remote_deleted_at)
        session.add(contact)
        session.commit()
        self._record(result, "contact", "pull", "synced", local_id=contact.id, external_id=external_id)

    def _pull_deal(self, session: Session, result: SyncRunResult, remote: dict[str, Any], options: SyncOptions) -> None:
        external_id = str(remote["id"])
        deal = session.scalar(select(Deal).where(Deal.external_id == external_id))
        remote_deleted_at = self._parse_optional_datetime(remote.get("deleted_at"))
        remote_updated_at = self._parse_datetime(remote["updated_at"])

        if deal is None:
            if remote_deleted_at is not None:
                self._record(result, "deal", "pull", "skipped", external_id=external_id, message="Remote deal is already deleted.")
                return
            if options.dry_run:
                self._record(result, "deal", "pull", "skipped", external_id=external_id, message="Dry-run: would create local deal.")
                return
            deal = Deal(
                external_id=external_id,
                name=remote["name"],
                stage=remote["stage"],
                amount=self._parse_decimal(remote.get("amount")),
                currency=remote.get("currency"),
                close_date=self._parse_date(remote.get("close_date")),
                updated_at=remote_updated_at,
                remote_updated_at=remote_updated_at,
                deleted_at=remote_deleted_at,
                needs_sync=False,
                needs_review=False,
            )
            session.add(deal)
            session.commit()
            self._replace_local_deal_contacts(session, deal, remote.get("contact_ids", []), options)
            self._record(result, "deal", "pull", "synced", local_id=deal.id, external_id=external_id)
            return

        action = self._compare_remote(deal, remote_updated_at)
        if action == "skip":
            self._record(result, "deal", "pull", "skipped", local_id=deal.id, external_id=external_id, message="Already synced.")
            return
        if action == "local_wins":
            if not options.dry_run:
                deal.external_id = deal.external_id or external_id
                deal.needs_sync = True
                session.add(deal)
                session.commit()
            self._record(result, "deal", "pull", "skipped", local_id=deal.id, external_id=external_id, message="Local deal is newer.")
            return
        if options.dry_run:
            self._record(result, "deal", "pull", "skipped", local_id=deal.id, external_id=external_id, message="Dry-run: would update local deal.")
            return

        deal.external_id = external_id
        deal.name = remote["name"]
        deal.stage = remote["stage"]
        deal.amount = self._parse_decimal(remote.get("amount"))
        deal.currency = remote.get("currency")
        deal.close_date = self._parse_date(remote.get("close_date"))
        self._mark_remote_applied(deal, remote_updated_at, remote_deleted_at)
        session.add(deal)
        session.commit()
        self._replace_local_deal_contacts(session, deal, remote.get("contact_ids", []), options)
        self._record(result, "deal", "pull", "synced", local_id=deal.id, external_id=external_id)

    def _replace_local_deal_contacts(self, session: Session, deal: Deal, remote_contact_ids: list[str], options: SyncOptions) -> None:
        local_contact_ids: list[UUID] = []
        missing_remote_ids: list[str] = []
        for remote_contact_id in remote_contact_ids:
            contact = session.scalar(select(Contact).where(Contact.external_id == str(remote_contact_id)))
            if contact is None:
                missing_remote_ids.append(str(remote_contact_id))
                continue
            local_contact_ids.append(contact.id)

        existing = {
            relation.contact_id: relation
            for relation in session.scalars(select(ContactDeal).where(ContactDeal.deal_id == deal.id)).all()
        }
        desired = set(local_contact_ids)

        if not options.dry_run:
            for contact_id, relation in existing.items():
                if contact_id not in desired:
                    session.delete(relation)
            for contact_id in desired:
                if contact_id not in existing:
                    session.add(ContactDeal(deal_id=deal.id, contact_id=contact_id))
            deal.needs_review = bool(missing_remote_ids)
            session.add(deal)
            session.commit()

        if missing_remote_ids:
            self._save_review(
                session,
                "deal",
                deal.external_id,
                deal.id,
                "missing_contact_link",
                {"missing_remote_contact_ids": missing_remote_ids},
                options.dry_run,
            )

    def _push_company(self, session: Session, client: MockCRMClient, result: SyncRunResult, company: Company, options: SyncOptions) -> None:
        payload = company_payload_from_model(company)
        if company.deleted_at and company.external_id is None:
            if not options.dry_run:
                company.needs_sync = False
                session.add(company)
                session.commit()
            self._record(result, "company", "push", "skipped", local_id=company.id, message="Local company is deleted and was never pushed.")
            return
        if options.dry_run:
            action = "delete" if company.deleted_at else ("create" if company.external_id is None else "update")
            self._record(result, "company", "push", "skipped", local_id=company.id, external_id=company.external_id, message=f"Dry-run: would {action} remote company.")
            return
        if company.deleted_at and company.external_id:
            client.delete_record("company", company.external_id)
            company.needs_sync = False
            company.sync_error = None
            company.remote_updated_at = company.updated_at
            session.add(company)
            session.commit()
            self._record(result, "company", "push", "synced", local_id=company.id, external_id=company.external_id)
            return
        remote = client.create_record("company", payload) if company.external_id is None else client.patch_record("company", company.external_id, payload)
        company.external_id = str(remote["id"])
        self._mark_remote_applied(company, self._parse_datetime(remote["updated_at"]), self._parse_optional_datetime(remote.get("deleted_at")))
        session.add(company)
        session.commit()
        self._record(result, "company", "push", "synced", local_id=company.id, external_id=company.external_id)

    def _push_address(self, session: Session, client: MockCRMClient, result: SyncRunResult, address: Address, options: SyncOptions) -> None:
        company = session.get(Company, address.company_id)
        if company is None or company.external_id is None:
            self._save_review(session, "address", address.external_id, address.id, "missing_parent_company", {"company_id": str(address.company_id)}, options.dry_run)
            self._record(result, "address", "push", "review", local_id=address.id, external_id=address.external_id, message="Parent company is not synced yet.")
            return
        payload = address_payload_from_model(address, company.external_id)
        if address.deleted_at and address.external_id is None:
            if not options.dry_run:
                address.needs_sync = False
                session.add(address)
                session.commit()
            self._record(result, "address", "push", "skipped", local_id=address.id, message="Local address is deleted and was never pushed.")
            return
        if options.dry_run:
            action = "delete" if address.deleted_at else ("create" if address.external_id is None else "update")
            self._record(result, "address", "push", "skipped", local_id=address.id, external_id=address.external_id, message=f"Dry-run: would {action} remote address.")
            return
        if address.deleted_at and address.external_id:
            client.delete_record("address", address.external_id)
            address.needs_sync = False
            address.sync_error = None
            address.remote_updated_at = address.updated_at
            session.add(address)
            session.commit()
            self._record(result, "address", "push", "synced", local_id=address.id, external_id=address.external_id)
            return
        remote = client.create_record("address", payload) if address.external_id is None else client.patch_record("address", address.external_id, payload)
        address.external_id = str(remote["id"])
        self._mark_remote_applied(address, self._parse_datetime(remote["updated_at"]), self._parse_optional_datetime(remote.get("deleted_at")))
        session.add(address)
        session.commit()
        self._record(result, "address", "push", "synced", local_id=address.id, external_id=address.external_id)

    def _push_contact(self, session: Session, client: MockCRMClient, result: SyncRunResult, contact: Contact, options: SyncOptions) -> None:
        company = session.get(Company, contact.company_id)
        if company is None or company.external_id is None:
            self._save_review(session, "contact", contact.external_id, contact.id, "missing_parent_company", {"company_id": str(contact.company_id)}, options.dry_run)
            self._record(result, "contact", "push", "review", local_id=contact.id, external_id=contact.external_id, message="Parent company is not synced yet.")
            return
        payload = contact_payload_from_model(contact, company.external_id)
        if contact.deleted_at and contact.external_id is None:
            if not options.dry_run:
                contact.needs_sync = False
                session.add(contact)
                session.commit()
            self._record(result, "contact", "push", "skipped", local_id=contact.id, message="Local contact is deleted and was never pushed.")
            return
        if options.dry_run:
            action = "delete" if contact.deleted_at else ("create" if contact.external_id is None else "update")
            self._record(result, "contact", "push", "skipped", local_id=contact.id, external_id=contact.external_id, message=f"Dry-run: would {action} remote contact.")
            return
        if contact.deleted_at and contact.external_id:
            client.delete_record("contact", contact.external_id)
            contact.needs_sync = False
            contact.sync_error = None
            contact.remote_updated_at = contact.updated_at
            session.add(contact)
            session.commit()
            self._record(result, "contact", "push", "synced", local_id=contact.id, external_id=contact.external_id)
            return
        remote = client.create_record("contact", payload) if contact.external_id is None else client.patch_record("contact", contact.external_id, payload)
        contact.external_id = str(remote["id"])
        self._mark_remote_applied(contact, self._parse_datetime(remote["updated_at"]), self._parse_optional_datetime(remote.get("deleted_at")))
        session.add(contact)
        session.commit()
        self._record(result, "contact", "push", "synced", local_id=contact.id, external_id=contact.external_id)

    def _push_deal(self, session: Session, client: MockCRMClient, result: SyncRunResult, deal: Deal, options: SyncOptions) -> None:
        if deal.deleted_at and deal.external_id is None:
            if not options.dry_run:
                deal.needs_sync = False
                session.add(deal)
                session.commit()
            self._record(result, "deal", "push", "skipped", local_id=deal.id, message="Local deal is deleted and was never pushed.")
            return
        if options.dry_run:
            action = "delete" if deal.deleted_at else ("create" if deal.external_id is None else "update")
            self._record(result, "deal", "push", "skipped", local_id=deal.id, external_id=deal.external_id, message=f"Dry-run: would {action} remote deal.")
            return
        if deal.deleted_at and deal.external_id:
            client.delete_record("deal", deal.external_id)
            deal.needs_sync = False
            deal.sync_error = None
            deal.remote_updated_at = deal.updated_at
            session.add(deal)
            session.commit()
            self._record(result, "deal", "push", "synced", local_id=deal.id, external_id=deal.external_id)
            return

        payload = deal_payload_from_model(deal)
        remote = client.create_record("deal", payload) if deal.external_id is None else client.patch_record("deal", deal.external_id, payload)
        deal.external_id = str(remote["id"])
        self._mark_remote_applied(deal, self._parse_datetime(remote["updated_at"]), self._parse_optional_datetime(remote.get("deleted_at")))
        self._sync_remote_deal_contacts(session, client, deal, remote.get("contact_ids", []), options)
        if deal.needs_review:
            deal.needs_sync = True
        else:
            refreshed = client.get_record("deal", deal.external_id)
            self._mark_remote_applied(
                deal,
                self._parse_datetime(refreshed["updated_at"]),
                self._parse_optional_datetime(refreshed.get("deleted_at")),
            )
        session.add(deal)
        session.commit()
        self._record(result, "deal", "push", "synced" if not deal.needs_review else "review", local_id=deal.id, external_id=deal.external_id, message=None if not deal.needs_review else "Deal associations need review.")

    def _sync_remote_deal_contacts(self, session: Session, client: MockCRMClient, deal: Deal, current_remote_ids: list[str], options: SyncOptions) -> None:
        local_contact_ids = session.scalars(select(ContactDeal.contact_id).where(ContactDeal.deal_id == deal.id)).all()
        desired_remote_ids: list[str] = []
        missing_local_ids: list[str] = []
        for contact_id in local_contact_ids:
            contact = session.get(Contact, contact_id)
            if contact is None or contact.external_id is None:
                missing_local_ids.append(str(contact_id))
                continue
            desired_remote_ids.append(contact.external_id)

        if missing_local_ids:
            deal.needs_review = True
            self._save_review(
                session,
                "deal",
                deal.external_id,
                deal.id,
                "missing_contact_link",
                {"missing_contact_ids": missing_local_ids},
                options.dry_run,
            )
            return

        current = set(current_remote_ids)
        desired = set(desired_remote_ids)
        for contact_external_id in desired - current:
            client.associate_deal_contact(deal.external_id, contact_external_id)
        for contact_external_id in current - desired:
            client.disassociate_deal_contact(deal.external_id, contact_external_id)
        deal.needs_review = False

    @staticmethod
    def _compare_remote(record, remote_updated_at: datetime) -> str:
        local_updated_at = ensure_utc(record.updated_at) or record.updated_at
        record_remote_updated_at = ensure_utc(record.remote_updated_at)
        if record_remote_updated_at and remote_updated_at <= record_remote_updated_at:
            return "skip"
        if record.needs_sync and local_updated_at > remote_updated_at:
            return "local_wins"
        return "remote_wins"

    @staticmethod
    def _mark_remote_applied(record, remote_updated_at: datetime, deleted_at: datetime | None) -> None:
        record.updated_at = remote_updated_at
        record.remote_updated_at = remote_updated_at
        record.deleted_at = deleted_at
        record.needs_sync = False
        record.needs_review = False
        record.sync_error = None

    def _save_review(
        self,
        session: Session,
        entity_type: str,
        external_id: str | None,
        local_id: UUID | None,
        reason: str,
        payload: dict[str, Any],
        dry_run: bool,
    ) -> None:
        if dry_run:
            return
        review = session.scalar(
            select(ReviewItem).where(
                ReviewItem.entity_type == entity_type,
                ReviewItem.external_id == external_id,
                ReviewItem.local_id == local_id,
                ReviewItem.reason == reason,
                ReviewItem.status == "open",
            )
        )
        if review is None:
            review = ReviewItem(
                entity_type=entity_type,
                external_id=external_id,
                local_id=local_id,
                reason=reason,
                payload=payload,
            )
        else:
            review.payload = payload
        session.add(review)
        session.commit()

    @staticmethod
    def _json_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for candidate in candidates:
            normalized.append(
                {
                    **candidate,
                    "company_id": str(candidate["company_id"]),
                }
            )
        return normalized

    @staticmethod
    def _model_for(entity_type: str):
        return {
            "company": Company,
            "address": Address,
            "contact": Contact,
            "deal": Deal,
        }[entity_type]

    @staticmethod
    def _record(
        result: SyncRunResult,
        entity_type: str,
        action: str,
        status: str,
        *,
        local_id: UUID | None = None,
        external_id: str | None = None,
        message: str | None = None,
    ) -> None:
        destination = "local db" if action == "pull" else "remote api" if action == "push" else "sync run"
        log_message = (
            f"entity_type={entity_type} action={action} status={status} "
            f"local_id={local_id} external_id={external_id} message={message}"
        )
        if status == "skipped" and not result.dry_run:
            logger.info("Skipped 1 %s row on %s %s", entity_type, destination, log_message)
            return
        result.processed += 1
        if status == "synced":
            result.succeeded += 1
        elif status == "failed":
            result.failed += 1
        elif status == "skipped":
            result.skipped += 1
        elif status == "review":
            result.needs_review += 1
        if status == "synced":
            logger.info("Synced 1 %s row on %s %s", entity_type, destination, log_message)
        elif status == "failed":
            logger.error("Failed 1 %s row on %s %s", entity_type, destination, log_message)
        elif status == "review":
            logger.warning("Review needed for 1 %s row on %s %s", entity_type, destination, log_message)
        else:
            logger.info("Skipped 1 %s row on %s %s", entity_type, destination, log_message)
        result.items.append(
            SyncItemResult(
                entity_type=entity_type,
                action=action,
                status=status,
                local_id=str(local_id) if local_id else None,
                external_id=external_id,
                message=message,
            )
        )

    @staticmethod
    def _parse_datetime(value: str | datetime) -> datetime:
        if isinstance(value, datetime):
            return ensure_utc(value) or value
        return ensure_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))  # type: ignore[return-value]

    @staticmethod
    def _parse_optional_datetime(value: str | datetime | None) -> datetime | None:
        if value is None:
            return None
        return SyncService._parse_datetime(value)

    @staticmethod
    def _parse_decimal(value: Decimal | str | None) -> Decimal | None:
        if value is None:
            return None
        return value if isinstance(value, Decimal) else Decimal(str(value))

    @staticmethod
    def _parse_date(value: str | date | None) -> date | None:
        if value is None or value == "":
            return None
        return value if isinstance(value, date) else date.fromisoformat(value)


__all__ = ["SyncAlreadyRunningError", "SyncService"]
