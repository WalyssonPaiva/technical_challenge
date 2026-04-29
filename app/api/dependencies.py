from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import get_session_factory
from app.services.sync.factory import build_sync_service
from app.services.sync.service import SyncService


@lru_cache(maxsize=1)
def get_db_session_factory() -> sessionmaker[Session]:
    settings: Settings = get_settings()
    return get_session_factory(settings)


def get_db_session() -> Iterator[Session]:
    session = get_db_session_factory()()
    try:
        yield session
    finally:
        session.close()


@lru_cache(maxsize=1)
def get_sync_service() -> SyncService:
    settings: Settings = get_settings()
    return build_sync_service(settings)
