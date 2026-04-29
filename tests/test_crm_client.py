import httpx
import pytest

from app.core.retry import BackoffPolicy
from app.integrations.crm.client import MockCRMClient, MockCRMTransportError


def build_client(base_url: str = "http://host.docker.internal:8001/v1") -> MockCRMClient:
    return MockCRMClient(
        base_url=base_url,
        api_key="demo-key-123",
        timeout_seconds=1,
        page_size=50,
        backoff_policy=BackoffPolicy(max_attempts=1, base_seconds=0, max_seconds=0),
    )


def test_mock_crm_client_uses_relative_entity_paths(monkeypatch):
    client = build_client()
    captured: dict[str, str] = {}

    def fake_request(method, path, params=None, json=None):
        captured["method"] = method
        captured["path"] = path
        return httpx.Response(
            200,
            json={"data": [], "next_cursor": None, "has_more": False},
            request=httpx.Request(method, str(client.client.base_url.join(path))),
        )

    monkeypatch.setattr(client.client, "request", fake_request)

    rows = list(client.list_records("company", updated_since=None, include_deleted=True))

    assert rows == []
    assert captured["method"] == "GET"
    assert captured["path"] == "companies"
    assert str(client.client.base_url.join(captured["path"])) == "http://host.docker.internal:8001/v1/companies"


def test_mock_crm_client_timeout_error_keeps_v1_prefix(monkeypatch):
    client = build_client()

    def fake_request(method, path, params=None, json=None):
        raise httpx.ReadTimeout("timed out", request=httpx.Request(method, str(client.client.base_url.join(path))))

    monkeypatch.setattr(client.client, "request", fake_request)

    with pytest.raises(MockCRMTransportError) as exc_info:
        list(client.list_records("company", updated_since=None, include_deleted=True))

    assert "GET http://host.docker.internal:8001/v1/companies failed: timed out" in str(exc_info.value)


def test_mock_crm_client_rewrites_localhost_base_url_inside_docker(monkeypatch):
    monkeypatch.setattr(MockCRMClient, "_is_running_in_docker", staticmethod(lambda: True))

    client = build_client("http://localhost:8001/v1")

    assert str(client.client.base_url) == "http://host.docker.internal:8001/v1/"
