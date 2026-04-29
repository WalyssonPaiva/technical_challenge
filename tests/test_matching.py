from datetime import UTC, datetime
import json
import sys
from types import SimpleNamespace

from app.db.models import Company
from app.core.config import Settings
from app.services.matching.service import CompanyMatcher


class FakeLLM:
    def __init__(self):
        self.calls = 0

    def __call__(self, remote, candidates):
        self.calls += 1
        return {
            "match_id": candidates[0]["match_id"],
            "confidence": 1.0,
            "reasoning": "LLM accepted the closest candidate.",
        }


def test_company_matching_autolinks_exact_domain(session, settings):
    company = Company(
        name="Acme Inc",
        domain="acme.test",
        industry="Software",
        size="51-200",
        updated_at=datetime(2026, 4, 28, 10, 0, tzinfo=UTC),
        needs_sync=False,
    )
    session.add(company)
    session.commit()

    matcher = CompanyMatcher(settings)
    decision = matcher.match(
        session,
        {
            "id": "remote-company-1",
            "name": "Acme Incorporated",
            "domain": "https://acme.test",
            "industry": "Software",
            "size": "51-200",
            "updated_at": "2026-04-28T11:00:00Z",
        },
        use_llm=False,
    )

    assert decision.decision == "match"
    assert decision.company_id == company.id


def test_company_matching_uses_llm_cache_for_ambiguous_names(session, settings):
    company = Company(
        name="Acme Incorporated",
        domain=None,
        industry="Software",
        size="51-200",
        updated_at=datetime(2026, 4, 28, 10, 0, tzinfo=UTC),
        needs_sync=False,
    )
    session.add(company)
    session.commit()

    llm = FakeLLM()
    matcher = CompanyMatcher(
        settings.model_copy(
            update={
                "openai_api_key": "test-key",
                "company_match_auto_threshold": 0.99,
                "company_match_review_threshold": 0.40,
            }
        ),
        llm_decider=llm,
    )
    remote = {
        "id": "remote-company-2",
        "name": "Acme Incorporated LLC",
        "domain": None,
        "industry": "Software",
        "size": "51-200",
        "updated_at": "2026-04-28T11:00:00Z",
    }

    first = matcher.match(session, remote, use_llm=True)
    second = matcher.match(session, remote, use_llm=True)

    assert first.decision == "match"
    assert second.decision == "match"
    assert llm.calls == 1


def test_company_matching_without_llm_autolinks_suffix_variant_even_when_company_is_already_linked(session, settings):
    company = Company(
        name="ACME Corporation, Inc.",
        external_id="cmp-existing",
        domain=None,
        industry="Manufacturing",
        size="501-1000",
        updated_at=datetime(2026, 4, 28, 10, 0, tzinfo=UTC),
        needs_sync=False,
    )
    session.add(company)
    session.commit()

    matcher = CompanyMatcher(settings)
    decision = matcher.match(
        session,
        {
            "id": "remote-company-3",
            "name": "ACME Corporation",
            "domain": None,
            "industry": "Manufacturing",
            "size": "501-1000",
            "updated_at": "2026-04-28T11:00:00Z",
        },
        use_llm=False,
    )

    assert decision.decision == "match"
    assert decision.company_id == company.id


def test_company_matching_openai_uses_model_from_settings(session, settings, monkeypatch):
    calls: list[dict[str, str]] = []

    class FakeResponses:
        def create(self, **kwargs):
            calls.append(
                {
                    "model": kwargs["model"],
                }
            )
            return SimpleNamespace(
                output_text=json.dumps(
                    {
                        "match_id": 1,
                        "confidence": 0.99,
                        "reasoning": "Matched the best candidate.",
                    }
                )
            )

    class FakeOpenAI:
        def __init__(self, api_key: str):
            calls.append({"api_key": api_key})
            self.responses = FakeResponses()

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))

    company = Company(
        name="Acme Incorporated",
        domain=None,
        industry="Software",
        size="51-200",
        updated_at=datetime(2026, 4, 28, 10, 0, tzinfo=UTC),
        needs_sync=False,
    )
    session.add(company)
    session.commit()

    matcher = CompanyMatcher(
        Settings(
            database_url="sqlite+pysqlite:///:memory:",
            external_api_base_url=settings.external_api_base_url,
            external_api_token=settings.external_api_token,
            openai_api_key="OPENAI_API_KEY=test-key",
            llm_model_name="gpt-5.4",
            company_match_auto_threshold=0.999,
            company_match_review_threshold=0.40,
        )
    )

    decision = matcher.match(
        session,
        {
            "id": "remote-company-4",
            "name": "Acme Incorporated LLC",
            "domain": None,
            "industry": "Software",
            "size": "51-200",
            "updated_at": "2026-04-28T11:00:00Z",
        },
        use_llm=True,
    )

    assert decision.decision == "match"
    assert {"api_key": "test-key"} in calls
    assert {"model": "gpt-5.4"} in calls


def test_settings_normalize_openai_key_prefixes():
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        openai_api_key="AI__OPENAI_API_KEY=test-key",
    )

    assert settings.openai_api_key == "test-key"
