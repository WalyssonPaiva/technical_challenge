"""Initial simplified sync schema."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260428_0001"
down_revision = None
branch_labels = None
depends_on = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def _sync_columns() -> list[sa.Column]:
    return [
        sa.Column("external_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remote_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("needs_sync", sa.Boolean(), nullable=False),
        sa.Column("needs_review", sa.Boolean(), nullable=False),
        sa.Column("sync_error", sa.Text(), nullable=True),
    ]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "companies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=True),
        sa.Column("industry", sa.String(length=255), nullable=True),
        sa.Column("size", sa.String(length=64), nullable=True),
        sa.Column("name_normalized", sa.String(length=255), nullable=True),
        sa.Column("domain_normalized", sa.String(length=255), nullable=True),
        sa.Column("search_text", sa.Text(), nullable=True),
        *_sync_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_companies")),
        sa.UniqueConstraint("external_id", name=op.f("uq_companies_external_id")),
    )
    op.create_index(op.f("ix_companies_external_id"), "companies", ["external_id"], unique=False)
    op.create_index(op.f("ix_companies_name_normalized"), "companies", ["name_normalized"], unique=False)
    op.create_index(op.f("ix_companies_domain_normalized"), "companies", ["domain_normalized"], unique=False)
    op.create_index(op.f("ix_companies_remote_updated_at"), "companies", ["remote_updated_at"], unique=False)

    op.create_table(
        "addresses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("line1", sa.String(length=255), nullable=False),
        sa.Column("line2", sa.String(length=255), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=True),
        sa.Column("postal_code", sa.String(length=32), nullable=True),
        sa.Column("country", sa.String(length=2), nullable=False),
        *_sync_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name=op.f("fk_addresses_company_id_companies")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_addresses")),
        sa.UniqueConstraint("company_id", name="uq_addresses_company_id"),
        sa.UniqueConstraint("external_id", name=op.f("uq_addresses_external_id")),
    )
    op.create_index(op.f("ix_addresses_external_id"), "addresses", ["external_id"], unique=False)
    op.create_index(op.f("ix_addresses_remote_updated_at"), "addresses", ["remote_updated_at"], unique=False)

    op.create_table(
        "contacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("first_name", sa.String(length=128), nullable=False),
        sa.Column("last_name", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=True),
        *_sync_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name=op.f("fk_contacts_company_id_companies")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contacts")),
        sa.UniqueConstraint("external_id", name=op.f("uq_contacts_external_id")),
    )
    op.create_index(op.f("ix_contacts_company_id"), "contacts", ["company_id"], unique=False)
    op.create_index(op.f("ix_contacts_email"), "contacts", ["email"], unique=False)
    op.create_index(op.f("ix_contacts_external_id"), "contacts", ["external_id"], unique=False)
    op.create_index(op.f("ix_contacts_remote_updated_at"), "contacts", ["remote_updated_at"], unique=False)

    op.create_table(
        "deals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("close_date", sa.Date(), nullable=True),
        *_sync_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deals")),
        sa.UniqueConstraint("external_id", name=op.f("uq_deals_external_id")),
    )
    op.create_index(op.f("ix_deals_external_id"), "deals", ["external_id"], unique=False)
    op.create_index(op.f("ix_deals_remote_updated_at"), "deals", ["remote_updated_at"], unique=False)

    op.create_table(
        "contact_deals",
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], name=op.f("fk_contact_deals_contact_id_contacts")),
        sa.ForeignKeyConstraint(["deal_id"], ["deals.id"], name=op.f("fk_contact_deals_deal_id_deals")),
        sa.PrimaryKeyConstraint("deal_id", "contact_id", name=op.f("pk_contact_deals")),
    )

    op.create_table(
        "sync_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trigger_source", sa.String(length=16), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False),
        sa.Column("no_llm", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("summary", _json_type(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sync_runs")),
    )

    op.create_table(
        "review_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("local_id", sa.Uuid(), nullable=True),
        sa.Column("external_system", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("payload", _json_type(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_items")),
    )
    op.create_index(op.f("ix_review_items_entity_type"), "review_items", ["entity_type"], unique=False)
    op.create_index(op.f("ix_review_items_local_id"), "review_items", ["local_id"], unique=False)
    op.create_index(op.f("ix_review_items_external_id"), "review_items", ["external_id"], unique=False)

    op.create_table(
        "sync_states",
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("last_remote_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("entity_type", name=op.f("pk_sync_states")),
    )

    op.create_table(
        "company_match_cache",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column("decision_payload", _json_type(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_match_cache")),
        sa.UniqueConstraint("cache_key", name=op.f("uq_company_match_cache_cache_key")),
    )
    op.create_index(op.f("ix_company_match_cache_expires_at"), "company_match_cache", ["expires_at"], unique=False)

    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_companies_name_normalized_trgm "
            "ON companies USING gin (name_normalized gin_trgm_ops)"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_companies_name_normalized_trgm")
    op.drop_index(op.f("ix_company_match_cache_expires_at"), table_name="company_match_cache")
    op.drop_table("company_match_cache")
    op.drop_table("sync_states")
    op.drop_index(op.f("ix_review_items_external_id"), table_name="review_items")
    op.drop_index(op.f("ix_review_items_local_id"), table_name="review_items")
    op.drop_index(op.f("ix_review_items_entity_type"), table_name="review_items")
    op.drop_table("review_items")
    op.drop_table("sync_runs")
    op.drop_table("contact_deals")
    op.drop_index(op.f("ix_deals_remote_updated_at"), table_name="deals")
    op.drop_index(op.f("ix_deals_external_id"), table_name="deals")
    op.drop_table("deals")
    op.drop_index(op.f("ix_contacts_remote_updated_at"), table_name="contacts")
    op.drop_index(op.f("ix_contacts_external_id"), table_name="contacts")
    op.drop_index(op.f("ix_contacts_email"), table_name="contacts")
    op.drop_index(op.f("ix_contacts_company_id"), table_name="contacts")
    op.drop_table("contacts")
    op.drop_index(op.f("ix_addresses_remote_updated_at"), table_name="addresses")
    op.drop_index(op.f("ix_addresses_external_id"), table_name="addresses")
    op.drop_table("addresses")
    op.drop_index(op.f("ix_companies_remote_updated_at"), table_name="companies")
    op.drop_index(op.f("ix_companies_domain_normalized"), table_name="companies")
    op.drop_index(op.f("ix_companies_name_normalized"), table_name="companies")
    op.drop_index(op.f("ix_companies_external_id"), table_name="companies")
    op.drop_table("companies")
