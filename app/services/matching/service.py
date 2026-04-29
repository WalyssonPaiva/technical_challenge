from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Callable
from uuid import UUID

from rapidfuzz import fuzz
from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.hashing import stable_hash
from app.core.normalize import (
    build_company_search_text,
    normalize_company_name,
    normalize_domain,
    normalize_text,
)
from app.core.time import utcnow
from app.db.models import Company, CompanyMatchCache


LLMDecision = Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]]
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class MatchDecision:
    decision: str
    company_id: UUID | None = None
    confidence: float = 0.0
    reason: str = ""
    candidates: list[dict[str, Any]] = field(default_factory=list)


class CompanyMatcher:
    def __init__(self, settings: Settings, llm_decider: LLMDecision | None = None):
        self.settings = settings
        self.llm_decider = llm_decider

    def match(self, session: Session, remote: dict[str, Any], *, use_llm: bool) -> MatchDecision:
        candidates = self._find_candidates(session, remote)
        remote_name = self._remote_label(remote)
        if not candidates:
            logger.info("Company matching found no candidates remote_name=%s use_llm=%s", remote_name, use_llm)
            return MatchDecision(decision="create", reason="No matching local company found.")

        fallback = self._fallback_decision(candidates)
        logger.info(
            "Company matching candidate scan remote_name=%s use_llm=%s candidate_count=%s top_score=%.4f fallback_decision=%s",
            remote_name,
            use_llm,
            len(candidates),
            candidates[0]["score"],
            fallback.decision,
        )
        if not use_llm:
            logger.info(
                "Company matching is using deterministic fallback because no_llm is enabled remote_name=%s",
                remote_name,
            )
            return fallback
        if not self.settings.openai_api_key:
            logger.warning(
                "Company matching is skipping OpenAI because OPENAI_API_KEY is not configured remote_name=%s model=%s",
                remote_name,
                self.settings.llm_model_name,
            )
            return fallback

        llm_result = self._load_or_run_llm_decision(session, remote, candidates)
        if llm_result is None:
            logger.warning(
                "Company matching fell back to deterministic decision after OpenAI was unavailable remote_name=%s model=%s",
                remote_name,
                self.settings.llm_model_name,
            )
            return fallback
        decision = self._decision_from_llm_result(llm_result, candidates)
        logger.info(
            "Company matching used OpenAI decision remote_name=%s model=%s decision=%s confidence=%.4f reason=%s",
            remote_name,
            self.settings.llm_model_name,
            decision.decision,
            decision.confidence,
            self._truncate_reason(decision.reason),
        )
        return decision

    def _load_or_run_llm_decision(
        self,
        session: Session,
        remote: dict[str, Any],
        candidates: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        remote_name = self._remote_label(remote)
        if self.llm_decider is None:
            self.llm_decider = self._build_openai_llm_decider()
        if self.llm_decider is None:
            return None

        cache_key = stable_hash(
            {
                "remote": remote,
                "candidates": candidates,
                "model_name": self.settings.llm_model_name,
                "thresholds": {
                    "auto": self.settings.company_match_auto_threshold,
                    "review": self.settings.company_match_review_threshold,
                },
            }
        )
        cache = session.scalar(
            select(CompanyMatchCache).where(
                CompanyMatchCache.cache_key == cache_key,
                CompanyMatchCache.expires_at > utcnow(),
            )
        )
        if cache is not None:
            logger.info(
                "Company matching is using cached OpenAI decision remote_name=%s model=%s candidate_count=%s",
                remote_name,
                self.settings.llm_model_name,
                len(candidates),
            )
            return cache.decision_payload

        try:
            logger.info(
                "Calling OpenAI company matcher remote_name=%s model=%s candidate_count=%s",
                remote_name,
                self.settings.llm_model_name,
                len(candidates),
            )
            llm_result = self.llm_decider(remote, candidates)
        except Exception as exc:  # pragma: no cover - network/runtime path
            logger.warning(
                "OpenAI company matching failed remote_name=%s model=%s error=%s",
                remote_name,
                self.settings.llm_model_name,
                exc,
            )
            return None
        logger.info(
            "OpenAI company matcher returned remote_name=%s model=%s match_id=%s confidence=%s reasoning=%s",
            remote_name,
            self.settings.llm_model_name,
            llm_result.get("match_id"),
            llm_result.get("confidence"),
            self._truncate_reason(str(llm_result.get("reasoning", ""))),
        )
        cache = CompanyMatchCache(
            cache_key=cache_key,
            model_name=self.settings.llm_model_name,
            decision_payload=llm_result,
            expires_at=utcnow() + timedelta(seconds=self.settings.llm_cache_ttl_seconds),
        )
        session.add(cache)
        session.commit()
        logger.info(
            "Cached OpenAI company decision remote_name=%s model=%s ttl_seconds=%s",
            remote_name,
            self.settings.llm_model_name,
            self.settings.llm_cache_ttl_seconds,
        )
        return llm_result

    def _find_candidates(self, session: Session, remote: dict[str, Any]) -> list[dict[str, Any]]:
        domain = normalize_domain(remote.get("domain"))
        name = normalize_text(remote.get("name")) or ""
        core_name = normalize_company_name(remote.get("name")) or name
        search_text = build_company_search_text(
            remote.get("name"),
            remote.get("domain"),
            remote.get("industry"),
            remote.get("size"),
        )
        if not name:
            return []

        bind = session.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            return self._find_candidates_pg_trgm(session, domain, name, core_name, search_text)
        return self._find_candidates_fallback(session, domain, name, core_name, search_text)

    def _find_candidates_pg_trgm(
        self,
        session: Session,
        domain: str | None,
        name: str,
        core_name: str,
        search_text: str,
    ) -> list[dict[str, Any]]:
        similarity_expr = func.similarity(Company.name_normalized, name)
        domain_clause = Company.domain_normalized == domain if domain else false()
        stmt = (
            select(Company, similarity_expr.label("name_similarity"))
            .where(
                Company.deleted_at.is_(None),
                or_(similarity_expr > 0.12, domain_clause),
            )
            .order_by(similarity_expr.desc(), Company.created_at.asc())
            .limit(5)
        )

        rows = session.execute(stmt).all()
        candidates: list[dict[str, Any]] = []
        for index, (company, name_similarity) in enumerate(rows, start=1):
            score = self._score(
                company=company,
                domain=domain,
                name=name,
                core_name=core_name,
                search_text=search_text,
                name_similarity=float(name_similarity or 0.0),
            )
            candidates.append(self._candidate_payload(index, company, score, float(name_similarity or 0.0)))
        return candidates

    def _find_candidates_fallback(
        self,
        session: Session,
        domain: str | None,
        name: str,
        core_name: str,
        search_text: str,
    ) -> list[dict[str, Any]]:
        stmt = select(Company).where(Company.deleted_at.is_(None))
        companies = session.scalars(stmt).all()

        candidates: list[dict[str, Any]] = []
        for company in companies:
            local_name = normalize_text(company.name) or ""
            name_similarity = fuzz.ratio(name, local_name) / 100.0 if local_name else 0.0
            score = self._score(
                company=company,
                domain=domain,
                name=name,
                core_name=core_name,
                search_text=search_text,
                name_similarity=name_similarity,
            )
            if score <= 0:
                continue
            candidates.append(self._candidate_payload(0, company, score, name_similarity))

        candidates.sort(key=lambda item: item["score"], reverse=True)
        for index, candidate in enumerate(candidates[:5], start=1):
            candidate["match_id"] = index
        return candidates[:5]

    def _fallback_decision(self, candidates: list[dict[str, Any]]) -> MatchDecision:
        top = candidates[0]
        band = self._confidence_band(top["score"])
        if band == "high":
            return MatchDecision(
                decision="match",
                company_id=UUID(top["company_id"]),
                confidence=top["score"],
                reason="High similarity match.",
                candidates=candidates,
            )
        if band == "medium":
            return MatchDecision(
                decision="review",
                company_id=UUID(top["company_id"]),
                confidence=top["score"],
                reason="Medium similarity match requires review.",
                candidates=candidates,
            )
        return MatchDecision(
            decision="create",
            confidence=top["score"],
            reason="Low similarity score, creating a new company.",
            candidates=candidates,
        )

    def _decision_from_llm_result(
        self,
        llm_result: dict[str, Any],
        candidates: list[dict[str, Any]],
    ) -> MatchDecision:
        match_id = llm_result.get("match_id")
        confidence = float(llm_result.get("confidence", 0.0))
        reasoning = str(llm_result.get("reasoning", ""))
        band = self._confidence_band(confidence)
        candidate = next((item for item in candidates if item["match_id"] == match_id), None)

        if match_id is None:
            if band == "medium":
                return MatchDecision(
                    decision="review",
                    confidence=confidence,
                    reason=reasoning or "LLM was uncertain about the duplicate match.",
                    candidates=candidates,
                )
            return MatchDecision(
                decision="create",
                confidence=confidence,
                reason=reasoning or "LLM found no reliable duplicate.",
                candidates=candidates,
            )

        if candidate is None:
            logger.warning("LLM returned unknown company match_id=%s, falling back to review.", match_id)
            return MatchDecision(
                decision="review",
                confidence=confidence,
                reason="LLM returned an invalid candidate reference.",
                candidates=candidates,
            )

        if band == "high":
            return MatchDecision(
                decision="match",
                company_id=UUID(candidate["company_id"]),
                confidence=confidence,
                reason=reasoning or "LLM selected a high-confidence duplicate match.",
                candidates=candidates,
            )
        if band == "medium":
            return MatchDecision(
                decision="review",
                company_id=UUID(candidate["company_id"]),
                confidence=confidence,
                reason=reasoning or "LLM selected a medium-confidence duplicate match.",
                candidates=candidates,
            )
        return MatchDecision(
            decision="create",
            confidence=confidence,
            reason=reasoning or "LLM confidence was too low to merge.",
            candidates=candidates,
        )

    @staticmethod
    def _score(
        *,
        company: Company,
        domain: str | None,
        name: str,
        core_name: str,
        search_text: str,
        name_similarity: float,
    ) -> float:
        local_name = normalize_text(company.name) or ""
        local_core_name = normalize_company_name(company.name) or local_name
        local_domain = normalize_domain(company.domain)
        local_search_text = build_company_search_text(company.name, company.domain, company.industry, company.size)
        raw_name_ratio = fuzz.ratio(name, local_name) / 100.0 if local_name else 0.0
        core_name_ratio = fuzz.ratio(core_name, local_core_name) / 100.0 if local_core_name else 0.0
        partial_name_ratio = fuzz.partial_ratio(core_name, local_core_name) / 100.0 if local_core_name else 0.0
        same_canonical_name = bool(core_name and local_core_name and core_name == local_core_name)
        canonical_token_count = len(core_name.split()) if same_canonical_name else 0
        best_name_signal = max(min(name_similarity, 1.0), raw_name_ratio, core_name_ratio, partial_name_ratio)
        score = best_name_signal * 0.8

        if domain and local_domain and domain == local_domain:
            score += 0.2

        if search_text and local_search_text:
            score += 0.10 * (fuzz.token_set_ratio(search_text, local_search_text) / 100.0)

        if same_canonical_name:
            score = max(score, 0.97 if canonical_token_count >= 2 else 0.85)

        return round(min(score, 1.0), 4)

    @staticmethod
    def _candidate_payload(index: int, company: Company, score: float, name_similarity: float) -> dict[str, Any]:
        return {
            "match_id": index,
            "company_id": str(company.id),
            "name": company.name,
            "domain": company.domain,
            "industry": company.industry,
            "size": company.size,
            "score": score,
            "name_similarity": round(name_similarity, 4),
        }

    def _confidence_band(self, score: float) -> str:
        if score >= self.settings.company_match_auto_threshold:
            return "high"
        if score >= self.settings.company_match_review_threshold:
            return "medium"
        return "low"

    def _build_openai_llm_decider(self) -> LLMDecision | None:
        if not self.settings.openai_api_key:
            return None
        try:
            from openai import OpenAI
        except Exception as exc:  # pragma: no cover - dependency/runtime path
            logger.warning("OpenAI SDK is unavailable, falling back to deterministic matching: %s", exc)
            return None

        logger.info(
            "Initializing OpenAI company matcher model=%s api_key_configured=%s",
            self.settings.llm_model_name,
            bool(self.settings.openai_api_key),
        )
        client = OpenAI(api_key=self.settings.openai_api_key)

        def decide(remote: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any]:
            prompt_candidates = [
                {
                    "match_id": candidate["match_id"],
                    "name": candidate["name"],
                    "domain": candidate.get("domain"),
                    "industry": candidate.get("industry"),
                    "size": candidate.get("size"),
                    "heuristic_score": candidate["score"],
                    "name_similarity": candidate.get("name_similarity"),
                }
                for candidate in candidates
            ]
            response = client.responses.create(
                model=self.settings.llm_model_name,
                input=[
                    {
                        "role": "system",
                        "content": (
                            "You are deciding whether an incoming CRM company is a duplicate of one of the existing local companies. "
                            "Return JSON only. The confidence must be a number between 0 and 1. "
                            "Use match_id=null if none of the candidates should be merged."
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "remote_company": {
                                    "name": remote.get("name"),
                                    "domain": remote.get("domain"),
                                    "industry": remote.get("industry"),
                                    "size": remote.get("size"),
                                },
                                "candidates": prompt_candidates,
                            }
                        ),
                    },
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "company_match",
                        "strict": True,
                        "schema": {
                            "type": "object",
                            "properties": {
                                "match_id": {"type": ["integer", "null"]},
                                "confidence": {"type": "number"},
                                "reasoning": {"type": "string"},
                            },
                            "required": ["match_id", "confidence", "reasoning"],
                            "additionalProperties": False,
                        },
                    }
                },
            )
            output_text = getattr(response, "output_text", None)
            if not output_text and getattr(response, "output", None):
                try:
                    output_text = response.output[0].content[0].text
                except Exception as exc:  # pragma: no cover - defensive
                    raise RuntimeError("OpenAI response did not include structured text output") from exc
            if not output_text:
                raise RuntimeError("OpenAI response was empty")
            return json.loads(output_text)

        return decide

    @staticmethod
    def _remote_label(remote: dict[str, Any]) -> str:
        name = normalize_text(remote.get("name")) or ""
        return name or str(remote.get("id") or "unknown")

    @staticmethod
    def _truncate_reason(reason: str, limit: int = 180) -> str:
        normalized = " ".join(reason.split())
        if len(normalized) <= limit:
            return normalized
        return f"{normalized[: limit - 3]}..."
