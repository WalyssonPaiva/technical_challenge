from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    no_llm: bool = False
    dry_run: bool = False


class SyncOptions(SyncRequest):
    trigger_source: str


class SyncItemResult(BaseModel):
    entity_type: str
    action: str
    status: str
    local_id: str | None = None
    external_id: str | None = None
    message: str | None = None


class SyncRunResult(BaseModel):
    run_id: str
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    trigger_source: str
    dry_run: bool
    no_llm: bool
    processed: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    needs_review: int = 0
    items: list[SyncItemResult] = Field(default_factory=list)
