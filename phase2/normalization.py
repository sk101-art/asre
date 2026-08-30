"""Canonical normalization shared by exact and semantic retrieval."""

from __future__ import annotations

import hashlib
import re

_SPACE_RE = re.compile(r"\s+")
_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_HEX_RE = re.compile(r"\b0x[0-9a-f]+\b", re.IGNORECASE)
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|secret|password|token|bearer|credentials?)[\s:=]+[\"']?[^\s\"',]+[\"']?",
    re.IGNORECASE,
)


def normalize_template(value: str) -> str:
    """Return a stable representation without destroying error semantics."""
    normalized = _SECRET_RE.sub(r"\1 <REDACTED>", value.strip())
    normalized = _UUID_RE.sub("<UUID>", normalized)
    normalized = _HEX_RE.sub("<HEX>", normalized)
    return _SPACE_RE.sub(" ", normalized).casefold()


def incident_fingerprint(target_service: str, log_template: str) -> str:
    """Fingerprint the Phase 1 contract key: (service, log template)."""
    service = _SPACE_RE.sub(" ", target_service.strip()).casefold()
    template = normalize_template(log_template)
    return hashlib.sha256(f"{service}::{template}".encode("utf-8")).hexdigest()
