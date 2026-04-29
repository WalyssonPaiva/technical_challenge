from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_sync_service
from app.services.sync.service import SyncAlreadyRunningError, SyncService
from app.services.sync.types import SyncOptions, SyncRequest, SyncRunResult

router = APIRouter(tags=["sync"])


@router.post("/sync", response_model=SyncRunResult)
def trigger_sync(
    payload: SyncRequest | None = None,
    service: SyncService = Depends(get_sync_service),
) -> SyncRunResult:
    payload = payload or SyncRequest()
    try:
        return service.run(
            SyncOptions(
                no_llm=payload.no_llm,
                dry_run=payload.dry_run,
                trigger_source="http",
            )
        )
    except SyncAlreadyRunningError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
