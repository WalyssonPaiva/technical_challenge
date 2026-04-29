from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.normalize import (
    build_company_search_text,
    normalize_text,
    normalize_domain,
)
from app.core.time import utcnow
from app.db.base import Base

json_type = JSON().with_variant(JSONB, "postgresql")


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SyncableMixin(TimestampMixin):
    external_id: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    remote_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    needs_sync: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sync_error: Mapped[str | None] = mapped_column(Text)


class Company(SyncableMixin, Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255))
    industry: Mapped[str | None] = mapped_column(String(255))
    size: Mapped[str | None] = mapped_column(String(64))
    name_normalized: Mapped[str | None] = mapped_column(String(255), index=True)
    domain_normalized: Mapped[str | None] = mapped_column(String(255), index=True)
    search_text: Mapped[str | None] = mapped_column(Text)

    address: Mapped["Address | None"] = relationship(back_populates="company", uselist=False)
    contacts: Mapped[list["Contact"]] = relationship(back_populates="company")


class Address(SyncableMixin, Base):
    __tablename__ = "addresses"
    __table_args__ = (UniqueConstraint("company_id", name="uq_addresses_company_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("companies.id"), nullable=False)
    line1: Mapped[str] = mapped_column(String(255), nullable=False)
    line2: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str | None] = mapped_column(String(128))
    postal_code: Mapped[str | None] = mapped_column(String(32))
    country: Mapped[str] = mapped_column(String(2), nullable=False)

    company: Mapped[Company] = relationship(back_populates="address")


class Contact(SyncableMixin, Base):
    __tablename__ = "contacts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("companies.id"), nullable=False, index=True)
    first_name: Mapped[str] = mapped_column(String(128), nullable=False)
    last_name: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), index=True)
    phone: Mapped[str | None] = mapped_column(String(64))
    title: Mapped[str | None] = mapped_column(String(255))

    company: Mapped[Company] = relationship(back_populates="contacts")
    contact_deals: Mapped[list["ContactDeal"]] = relationship(back_populates="contact")


class Deal(SyncableMixin, Base):
    __tablename__ = "deals"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    close_date: Mapped[date | None] = mapped_column(Date)

    contact_deals: Mapped[list["ContactDeal"]] = relationship(back_populates="deal")


class ContactDeal(Base):
    __tablename__ = "contact_deals"

    deal_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("deals.id"), primary_key=True)
    contact_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("contacts.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    contact: Mapped[Contact] = relationship(back_populates="contact_deals")
    deal: Mapped[Deal] = relationship(back_populates="contact_deals")


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trigger_source: Mapped[str] = mapped_column(String(16), nullable=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    no_llm: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    summary: Mapped[dict] = mapped_column(json_type, default=dict, nullable=False)


class ReviewItem(Base):
    __tablename__ = "review_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    local_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    external_system: Mapped[str] = mapped_column(String(64), default="external_crm", nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), index=True)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(json_type, default=dict, nullable=False)


class SyncState(TimestampMixin, Base):
    __tablename__ = "sync_states"

    entity_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_remote_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CompanyMatchCache(Base):
    __tablename__ = "company_match_cache"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    decision_payload: Mapped[dict] = mapped_column(json_type, default=dict, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


@event.listens_for(Company, "before_insert")
@event.listens_for(Company, "before_update")
def normalize_company_fields(_: object, __: object, target: Company) -> None:
    target.name_normalized = normalize_text(target.name)
    target.domain_normalized = normalize_domain(target.domain)
    target.search_text = build_company_search_text(
        target.name,
        target.domain,
        target.industry,
        target.size,
    )
