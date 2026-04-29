from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import text
from sqlalchemy.orm import Session


class SyncAlreadyRunningError(RuntimeError):
    """Raised when another sync run currently holds the lock."""


class SyncLock:
    def __init__(self, advisory_key: int = 172903):
        self._advisory_key = advisory_key
        self._fallback_lock = threading.Lock()

    @contextmanager
    def acquire(self, session: Session) -> Iterator[None]:
        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            acquired = session.execute(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": self._advisory_key},
            ).scalar_one()
            if not acquired:
                raise SyncAlreadyRunningError("A sync run is already in progress.")
            try:
                yield
            finally:
                session.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": self._advisory_key})
        else:
            acquired = self._fallback_lock.acquire(blocking=False)
            if not acquired:
                raise SyncAlreadyRunningError("A sync run is already in progress.")
            try:
                yield
            finally:
                self._fallback_lock.release()
