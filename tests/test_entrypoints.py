from datetime import UTC, datetime

from fastapi.testclient import TestClient
from typer.testing import CliRunner

import app.cli as cli_module
from app.api.dependencies import get_sync_service
from app.main import create_app
from app.services.sync.types import SyncRunResult


class StubSyncService:
    def __init__(self):
        self.calls = []

    def run(self, options):
        self.calls.append(options)
        return SyncRunResult(
            run_id="run-1",
            status="completed",
            started_at=datetime(2026, 4, 28, 12, 0, tzinfo=UTC),
            finished_at=datetime(2026, 4, 28, 12, 1, tzinfo=UTC),
            trigger_source=options.trigger_source,
            dry_run=options.dry_run,
            no_llm=options.no_llm,
            processed=1,
            succeeded=1,
            failed=0,
            skipped=0,
            needs_review=0,
            items=[],
        )


def test_http_sync_route_uses_shared_service():
    app = create_app()
    stub = StubSyncService()
    app.dependency_overrides[get_sync_service] = lambda: stub
    client = TestClient(app)

    response = client.post("/api/v1/sync", json={"no_llm": True, "dry_run": False})

    assert response.status_code == 200
    assert response.json()["trigger_source"] == "http"
    assert stub.calls[0].no_llm is True


def test_cli_sync_command_uses_shared_service(monkeypatch):
    stub = StubSyncService()
    monkeypatch.setattr(cli_module, "build_sync_service", lambda settings: stub)
    monkeypatch.setattr(cli_module, "get_settings", lambda: object())

    runner = CliRunner()
    result = runner.invoke(cli_module.cli, ["sync", "--no-llm"])

    assert result.exit_code == 0
    assert '"trigger_source": "cli"' in result.stdout
    assert stub.calls[0].trigger_source == "cli"
