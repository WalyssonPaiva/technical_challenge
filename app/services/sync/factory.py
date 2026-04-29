from __future__ import annotations

import logging

from app.core.config import Settings
from app.core.retry import BackoffPolicy
from app.db.session import get_session_factory
from app.integrations.crm.client import MockCRMClient
from app.services.matching.service import CompanyMatcher
from app.services.sync.locks import SyncLock
from app.services.sync.service import SyncService

logger = logging.getLogger(__name__)


def build_sync_service(settings: Settings) -> SyncService:
    session_factory = get_session_factory(settings)
    backoff_policy = BackoffPolicy(
        max_attempts=4,
        base_seconds=2.0,
        max_seconds=8.0,
    )

    def crm_client_factory() -> MockCRMClient:
        logger.info(
            "Configuring CRM client base_url=%s timeout_seconds=%s page_size=%s",
            settings.external_api_base_url,
            settings.external_api_timeout_seconds,
            settings.external_api_page_size,
        )
        return MockCRMClient(
            base_url=settings.external_api_base_url,
            api_key=settings.external_api_token,
            timeout_seconds=settings.external_api_timeout_seconds,
            page_size=settings.external_api_page_size,
            backoff_policy=backoff_policy,
        )

    return SyncService(
        settings=settings,
        session_factory=session_factory,
        crm_client_factory=crm_client_factory,
        company_matcher=CompanyMatcher(settings),
        lock=SyncLock(),
    )
