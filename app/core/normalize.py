from __future__ import annotations

import re
import unicodedata

COMPANY_TOKEN_CANONICAL_MAP = {
    "co": "company",
    "corp": "corporation",
    "incorporated": "inc",
    "limited": "ltd",
}

COMPANY_TRAILING_DESIGNATORS = {
    "inc",
    "llc",
    "llp",
    "lp",
    "ltd",
    "plc",
}


def normalize_text(value: str | None) -> str | None:
    if not value:
        return None
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    compact = re.sub(r"[^a-zA-Z0-9]+", " ", ascii_only).strip().lower()
    return compact or None


def normalize_domain(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().lower()
    value = re.sub(r"^https?://", "", value)
    value = value.split("/")[0]
    value = value.removeprefix("www.")
    return value or None


def normalize_company_name(value: str | None) -> str | None:
    normalized = normalize_text(value)
    if not normalized:
        return None
    tokens = [COMPANY_TOKEN_CANONICAL_MAP.get(token, token) for token in normalized.split()]
    while tokens and tokens[-1] in COMPANY_TRAILING_DESIGNATORS:
        tokens.pop()
    compact = " ".join(tokens).strip()
    return compact or normalized


def normalize_phone(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D+", "", value)
    return digits or None


def build_company_search_text(*values: str | None) -> str:
    parts = []
    for value in values:
        normalized = normalize_domain(value) if value and "." in value else normalize_text(value)
        if normalized:
            parts.append(normalized)
    return " ".join(part for part in parts if part)
