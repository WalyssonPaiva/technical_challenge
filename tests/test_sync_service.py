from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import Address, Company, Contact, ContactDeal, Deal, ReviewItem
from app.services.matching.service import CompanyMatcher
from app.services.sync.types import SyncOptions

from tests.conftest import FakeCRMClient, build_service


def test_sync_service_pulls_mock_crm_shapes(session_factory, settings):
    crm = FakeCRMClient(
        {
            "company": [
                {
                    "id": "cmp-1",
                    "name": "Remote Co",
                    "domain": "remote.test",
                    "industry": "Software",
                    "size": "11-50",
                    "updated_at": "2026-04-28T10:00:00Z",
                    "deleted_at": None,
                }
            ],
            "address": [
                {
                    "id": "addr-1",
                    "company_id": "cmp-1",
                    "line1": "123 Main St",
                    "line2": None,
                    "city": "Boston",
                    "state": "MA",
                    "postal_code": "02101",
                    "country": "US",
                    "updated_at": "2026-04-28T10:01:00Z",
                    "deleted_at": None,
                }
            ],
            "contact": [
                {
                    "id": "ct-1",
                    "company_id": "cmp-1",
                    "first_name": "Rita",
                    "last_name": "Remote",
                    "email": "rita@remote.test",
                    "phone": "+1 555 0001",
                    "title": "Buyer",
                    "updated_at": "2026-04-28T10:02:00Z",
                    "deleted_at": None,
                }
            ],
            "deal": [
                {
                    "id": "deal-1",
                    "name": "Renewal",
                    "stage": "proposal",
                    "amount": "1000.00",
                    "currency": "USD",
                    "close_date": "2026-05-30",
                    "contact_ids": ["ct-1"],
                    "updated_at": "2026-04-28T10:03:00Z",
                    "deleted_at": None,
                }
            ],
        }
    )
    service = build_service(
        session_factory=session_factory,
        settings=settings,
        crm_client=crm,
        matcher=CompanyMatcher(settings),
    )

    result = service.run(SyncOptions(trigger_source="cli", no_llm=True, dry_run=False))

    assert result.status == "completed"
    assert result.failed == 0

    session = session_factory()
    company = session.query(Company).one()
    address = session.query(Address).one()
    contact = session.query(Contact).one()
    deal = session.query(Deal).one()
    link = session.query(ContactDeal).one()

    assert company.external_id == "cmp-1"
    assert company.industry == "Software"
    assert address.country == "US"
    assert contact.title == "Buyer"
    assert deal.close_date == date(2026, 5, 30)
    assert link.contact_id == contact.id
    session.close()

    second = service.run(SyncOptions(trigger_source="http", no_llm=True, dry_run=False))
    assert second.failed == 0
    assert second.processed == 0
    assert second.items == []


def test_sync_service_merges_remote_duplicate_company_into_existing_synced_company(session_factory, settings):
    session = session_factory()
    company = Company(
        name="ACME Corporation, Inc.",
        external_id="cmp-original",
        domain=None,
        industry="Manufacturing",
        size="501-1000",
        updated_at=datetime(2026, 4, 28, 9, 0, tzinfo=UTC),
        needs_sync=False,
    )
    session.add(company)
    session.commit()
    local_company_id = company.id
    session.close()

    crm = FakeCRMClient(
        {
            "company": [
                {
                    "id": "cmp-duplicate-1",
                    "name": "ACME Corporation",
                    "domain": None,
                    "industry": "Manufacturing",
                    "size": "501-1000",
                    "updated_at": "2026-04-28T10:00:00Z",
                    "deleted_at": None,
                }
            ]
        }
    )
    service = build_service(
        session_factory=session_factory,
        settings=settings,
        crm_client=crm,
        matcher=CompanyMatcher(settings),
    )

    result = service.run(SyncOptions(trigger_source="cli", no_llm=True, dry_run=False))

    session = session_factory()
    companies = session.query(Company).all()
    merged = session.get(Company, local_company_id)
    session.close()

    assert result.failed == 0
    assert result.succeeded == 1
    assert len(companies) == 1
    assert merged is not None
    assert merged.id == local_company_id
    assert merged.external_id == "cmp-original"
    assert merged.name == "ACME Corporation"


def test_sync_service_pushes_local_records_and_deal_associations(session_factory, settings):
    crm = FakeCRMClient()
    service = build_service(
        session_factory=session_factory,
        settings=settings,
        crm_client=crm,
        matcher=CompanyMatcher(settings),
    )

    session = session_factory()
    company = Company(
        name="Local Co",
        domain="local.test",
        industry="SaaS",
        size="11-50",
        updated_at=datetime(2026, 4, 28, 9, 0, tzinfo=UTC),
        needs_sync=True,
    )
    session.add(company)
    session.commit()

    contact = Contact(
        company_id=company.id,
        first_name="Lia",
        last_name="Local",
        email="lia@local.test",
        phone=None,
        title="CTO",
        updated_at=datetime(2026, 4, 28, 9, 5, tzinfo=UTC),
        needs_sync=True,
    )
    session.add(contact)
    session.commit()

    deal = Deal(
        name="Pilot",
        stage="negotiation",
        amount=Decimal("2500.00"),
        currency="USD",
        close_date=date(2026, 6, 1),
        updated_at=datetime(2026, 4, 28, 9, 10, tzinfo=UTC),
        needs_sync=True,
    )
    session.add(deal)
    session.commit()
    session.add(ContactDeal(deal_id=deal.id, contact_id=contact.id))
    session.commit()
    session.close()

    result = service.run(SyncOptions(trigger_source="cli", no_llm=True, dry_run=False))

    assert result.failed == 0
    remote_deal = next(iter(crm.records["deal"].values()))
    assert remote_deal["contact_ids"]


def test_sync_service_marks_ambiguous_company_for_review_without_llm(session_factory, settings):
    session = session_factory()
    company = Company(
        name="Acme Incorporated",
        domain=None,
        industry="Software",
        size="51-200",
        updated_at=datetime(2026, 4, 28, 9, 0, tzinfo=UTC),
        needs_sync=False,
    )
    session.add(company)
    session.commit()
    session.close()

    crm = FakeCRMClient(
        {
            "company": [
                {
                    "id": "cmp-2",
                    "name": "Acme Incorporated LLC",
                    "domain": None,
                    "industry": "Software",
                    "size": "51-200",
                    "updated_at": "2026-04-28T10:00:00Z",
                    "deleted_at": None,
                }
            ]
        }
    )
    review_settings = settings.model_copy(update={"company_match_auto_threshold": 0.99, "company_match_review_threshold": 0.40})
    service = build_service(
        session_factory=session_factory,
        settings=review_settings,
        crm_client=crm,
        matcher=CompanyMatcher(review_settings),
    )

    result = service.run(SyncOptions(trigger_source="cli", no_llm=True, dry_run=False))

    session = session_factory()
    reviews = session.query(ReviewItem).all()
    session.close()

    assert result.needs_review == 1
    assert len(reviews) == 1


class FailingCompanyCRMClient(FakeCRMClient):
    def __init__(self):
        super().__init__()
        self.company_create_attempts = 0

    def create_record(self, entity_type: str, payload: dict):
        if entity_type == "company":
            self.company_create_attempts += 1
            raise RuntimeError("temporary remote failure")
        return super().create_record(entity_type, payload)


def test_sync_service_skips_row_after_three_failed_attempts_and_continues(session_factory, settings):
    crm = FailingCompanyCRMClient()
    service = build_service(
        session_factory=session_factory,
        settings=settings,
        crm_client=crm,
        matcher=CompanyMatcher(settings),
    )

    session = session_factory()
    company = Company(
        name="Broken Co",
        updated_at=datetime(2026, 4, 28, 9, 0, tzinfo=UTC),
        needs_sync=True,
    )
    deal = Deal(
        name="Still Syncs",
        stage="prospect",
        updated_at=datetime(2026, 4, 28, 9, 5, tzinfo=UTC),
        needs_sync=True,
    )
    session.add(company)
    session.add(deal)
    session.commit()
    session.close()

    result = service.run(SyncOptions(trigger_source="cli", no_llm=True, dry_run=False))

    assert crm.company_create_attempts == 3
    assert result.failed == 1
    assert result.succeeded >= 1
    assert crm.records["deal"]
