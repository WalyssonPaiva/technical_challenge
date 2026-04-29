from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict

from app.core.retry import BackoffPolicy, retry_call

ENTITY_PATHS = {
    "company": "companies",
    "address": "addresses",
    "contact": "contacts",
    "deal": "deals",
}


class CursorListResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    data: list[dict[str, Any]]
    next_cursor: str | None = None
    has_more: bool


class MockCRMError(Exception):
    def __init__(self, status_code: int, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.headers = headers or {}

    @property
    def retry_after(self) -> float | None:
        value = self.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return float(value)
        except ValueError:
            return None


class MockCRMTransportError(Exception):
    def __init__(self, method: str, url: str, message: str):
        super().__init__(f"{method} {url} failed: {message}")
        self.method = method
        self.url = url


class MockCRMClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        timeout_seconds: float,
        page_size: int,
        backoff_policy: BackoffPolicy,
    ):
        self.page_size = page_size
        self.backoff_policy = backoff_policy
        normalized_base_url = self._normalize_base_url(base_url)
        self.client = httpx.Client(
            base_url=normalized_base_url,
            timeout=timeout_seconds,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        )

    def list_records(
        self,
        entity_type: str,
        *,
        updated_since: datetime | None,
        include_deleted: bool = True,
    ) -> Iterator[dict[str, Any]]:
        path = ENTITY_PATHS[entity_type]
        cursor: str | None = None

        while True:
            params: dict[str, Any] = {
                "limit": min(self.page_size, 200),
                "include_deleted": str(include_deleted).lower(),
            }
            if updated_since is not None:
                params["updated_since"] = updated_since.isoformat()
            if cursor:
                params["cursor"] = cursor

            payload = CursorListResponse.model_validate(self._request("GET", path, params=params))
            for item in payload.data:
                yield item
            if not payload.has_more:
                return
            cursor = payload.next_cursor
            if not cursor:
                raise MockCRMError(500, f"Cursor pagination broken for {entity_type}: has_more=true but next_cursor is missing")

    def get_record(self, entity_type: str, external_id: str, *, include_deleted: bool = False) -> dict[str, Any]:
        return self._request(
            "GET",
            f"{ENTITY_PATHS[entity_type]}/{external_id}",
            params={"include_deleted": str(include_deleted).lower()},
        )

    def create_record(self, entity_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", ENTITY_PATHS[entity_type], json=payload)

    def patch_record(self, entity_type: str, external_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"{ENTITY_PATHS[entity_type]}/{external_id}", json=payload)

    def delete_record(self, entity_type: str, external_id: str) -> None:
        self._request("DELETE", f"{ENTITY_PATHS[entity_type]}/{external_id}")

    def associate_deal_contact(self, deal_external_id: str, contact_external_id: str) -> None:
        self._request("POST", f"{ENTITY_PATHS['deal']}/{deal_external_id}/contacts/{contact_external_id}")

    def disassociate_deal_contact(self, deal_external_id: str, contact_external_id: str) -> None:
        self._request("DELETE", f"{ENTITY_PATHS['deal']}/{deal_external_id}/contacts/{contact_external_id}")

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = retry_call(
            lambda: self._send(method, path, params=params, json=json),
            policy=self.backoff_policy,
            is_retryable=self._is_retryable,
            get_retry_after=self._retry_after,
        )
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> httpx.Response:
        relative_path = path.lstrip("/")
        url = str(self.client.base_url.join(relative_path))
        try:
            response = self.client.request(method, relative_path, params=params, json=json)
        except httpx.HTTPError as exc:
            raise MockCRMTransportError(method, url, str(exc)) from exc
        if response.status_code == 429 or 500 <= response.status_code < 600:
            raise MockCRMError(response.status_code, f"{method} {url} failed with status {response.status_code}: {response.text}", dict(response.headers))
        if response.status_code >= 400:
            raise MockCRMError(response.status_code, f"{method} {url} failed with status {response.status_code}: {response.text}", dict(response.headers))
        return response

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        if isinstance(exc, MockCRMError):
            return exc.status_code == 429 or 500 <= exc.status_code < 600
        return isinstance(exc, (MockCRMTransportError, httpx.HTTPError))

    @staticmethod
    def _retry_after(exc: Exception) -> float | None:
        if isinstance(exc, MockCRMError):
            return exc.retry_after
        return None

    @staticmethod
    def _normalize_base_url(base_url: str) -> str:
        normalized = f"{base_url.rstrip('/')}/"
        if not MockCRMClient._is_running_in_docker():
            return normalized

        parts = urlsplit(normalized)
        if parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
            return normalized

        host = "host.docker.internal"
        netloc = host
        if parts.port is not None:
            netloc = f"{host}:{parts.port}"
        if parts.username:
            credentials = parts.username
            if parts.password:
                credentials = f"{credentials}:{parts.password}"
            netloc = f"{credentials}@{netloc}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))

    @staticmethod
    def _is_running_in_docker() -> bool:
        return Path("/.dockerenv").exists()


def company_payload_from_model(company) -> dict[str, Any]:
    return {
        "name": company.name,
        "domain": company.domain,
        "industry": company.industry,
        "size": company.size,
    }


def address_payload_from_model(address, company_external_id: str) -> dict[str, Any]:
    return {
        "company_id": company_external_id,
        "line1": address.line1,
        "line2": address.line2,
        "city": address.city,
        "state": address.state,
        "postal_code": address.postal_code,
        "country": address.country,
    }


def contact_payload_from_model(contact, company_external_id: str) -> dict[str, Any]:
    return {
        "company_id": company_external_id,
        "first_name": contact.first_name,
        "last_name": contact.last_name,
        "email": contact.email,
        "phone": contact.phone,
        "title": contact.title,
    }


def deal_payload_from_model(deal) -> dict[str, Any]:
    return {
        "name": deal.name,
        "stage": deal.stage,
        "amount": str(Decimal(deal.amount)) if deal.amount is not None else None,
        "currency": deal.currency,
        "close_date": deal.close_date.isoformat() if isinstance(deal.close_date, date) else None,
    }
