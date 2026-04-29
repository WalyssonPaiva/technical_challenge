from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.time import ensure_utc
from app.db.base import Base
from app.services.matching.service import CompanyMatcher
from app.services.sync.locks import SyncLock
from app.services.sync.service import SyncService


class FakeCRMClient:
    def __init__(self, seed: dict[str, list[dict[str, Any]]] | None = None):
        self.records = defaultdict(dict)
        self.created: list[tuple[str, dict[str, Any]]] = []
        self.patched: list[tuple[str, str, dict[str, Any]]] = []
        self.deleted: list[tuple[str, str]] = []
        self._counters = defaultdict(int)
        for entity_type, items in (seed or {}).items():
            for item in items:
                self.records[entity_type][str(item["id"])] = dict(item)
                self._counters[entity_type] += 1

    def list_records(self, entity_type: str, *, updated_since=None, include_deleted=True):
        items = list(self.records[entity_type].values())
        items.sort(key=lambda item: item["updated_at"])
        if updated_since is not None:
            normalized_since = ensure_utc(updated_since) or updated_since
            items = [
                item
                for item in items
                if ensure_utc(datetime.fromisoformat(item["updated_at"].replace("Z", "+00:00"))) >= normalized_since
            ]
        if not include_deleted:
            items = [item for item in items if item.get("deleted_at") is None]
        for item in items:
            yield dict(item)

    def get_record(self, entity_type: str, external_id: str, *, include_deleted: bool = False):
        record = dict(self.records[entity_type][external_id])
        if not include_deleted and record.get("deleted_at") is not None:
            raise KeyError(external_id)
        return record

    def create_record(self, entity_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        external_id = f"{entity_type}-{self._counters[entity_type] + 1}"
        self._counters[entity_type] += 1
        record = dict(payload)
        record["id"] = external_id
        record["updated_at"] = datetime.now(UTC).isoformat()
        record["deleted_at"] = None
        if entity_type == "deal":
            record.setdefault("contact_ids", [])
        self.records[entity_type][external_id] = record
        self.created.append((entity_type, dict(record)))
        return dict(record)

    def patch_record(self, entity_type: str, external_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        record = dict(self.records[entity_type][external_id])
        record.update(payload)
        record["updated_at"] = datetime.now(UTC).isoformat()
        if entity_type == "deal":
            record.setdefault("contact_ids", [])
        self.records[entity_type][external_id] = record
        self.patched.append((entity_type, external_id, dict(record)))
        return dict(record)

    def delete_record(self, entity_type: str, external_id: str) -> None:
        record = dict(self.records[entity_type][external_id])
        record["deleted_at"] = datetime.now(UTC).isoformat()
        record["updated_at"] = datetime.now(UTC).isoformat()
        self.records[entity_type][external_id] = record
        self.deleted.append((entity_type, external_id))

    def associate_deal_contact(self, deal_external_id: str, contact_external_id: str) -> None:
        record = self.records["deal"][deal_external_id]
        ids = set(record.get("contact_ids", []))
        ids.add(contact_external_id)
        record["contact_ids"] = sorted(ids)
        record["updated_at"] = datetime.now(UTC).isoformat()

    def disassociate_deal_contact(self, deal_external_id: str, contact_external_id: str) -> None:
        record = self.records["deal"][deal_external_id]
        ids = set(record.get("contact_ids", []))
        ids.discard(contact_external_id)
        record["contact_ids"] = sorted(ids)
        record["updated_at"] = datetime.now(UTC).isoformat()


@pytest.fixture
def session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, class_=Session)


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Session:
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="sqlite+pysqlite:///:memory:",
        external_api_base_url="http://mock-api:8000/v1",
        external_api_token="demo-key-123",
    )


def build_service(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    crm_client: FakeCRMClient,
    matcher: CompanyMatcher,
) -> SyncService:
    return SyncService(
        settings=settings,
        session_factory=session_factory,
        crm_client_factory=lambda: crm_client,
        company_matcher=matcher,
        lock=SyncLock(),
    )
