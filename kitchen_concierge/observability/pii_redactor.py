"""Active PII redaction pipeline for logs, traces, and persistent memory.

Supports two backends:
- ``cloud_dlp``: Uses Google Cloud Sensitive Data Protection (Cloud DLP API)
  via ``google.cloud.dlp_v2.DlpServiceClient`` to de-identify sensitive data
  before storage or logging, with deterministic local scrubbing as a fail-safe.
- ``local``: Deterministic pattern-based and structured-field redactor covering
  emails, phone numbers, credit cards, SSNs, street addresses, and API tokens.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from kitchen_concierge.config.settings import AppSettings, get_settings

# Ordered regex rules applied during local redaction (and as a defense-in-depth fallback).
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "[REDACTED_API_KEY]",
        re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{16,}|ghp_[0-9A-Za-z]{20,})\b"),
    ),
    (
        "[REDACTED_EMAIL]",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "[REDACTED_SSN]",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    ),
    (
        "[REDACTED_CREDIT_CARD]",
        re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    ),
    (
        "[REDACTED_PHONE]",
        re.compile(
            r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]?\d{3}[-.\s]?\d{4}(?!\w)"
        ),
    ),
    (
        "[REDACTED_ADDRESS]",
        re.compile(
            r"\b\d{1,6}\s+[A-Za-z0-9.\- ]{2,40}\s+"
            r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|Way|Parkway|Pkwy)\.?\b",
            re.IGNORECASE,
        ),
    ),
)

_SENSITIVE_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "email",
        "email_address",
        "phone",
        "phone_number",
        "address",
        "street_address",
        "delivery_address",
        "credit_card",
        "card_number",
        "ssn",
        "api_key",
        "token",
        "authorization",
        "password",
        "secret",
    }
)

_CLOUD_DLP_INFO_TYPES: tuple[str, ...] = (
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "STREET_ADDRESS",
    "CREDIT_CARD_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "PERSON_NAME",
)


class PIIRedactor:
    """Scrubs PII from free text and structured payloads before logging or storage."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        dlp_client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._dlp_client = dlp_client

    def _get_dlp_client(self) -> Any:
        if self._dlp_client is None:
            from google.cloud import dlp_v2

            self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def redact_text(self, text: str) -> str:
        """Redact sensitive entities from a string.

        When ``PII_REDACTION_BACKEND=cloud_dlp`` and ``GOOGLE_CLOUD_PROJECT`` is
        configured, invokes Google Cloud Sensitive Data Protection (Cloud DLP)
        first and then applies local defense-in-depth scrubbing.
        """
        if not text:
            return text

        sanitized = text
        if (
            self._settings.pii_redaction_backend == "cloud_dlp"
            and self._settings.google_cloud_project
        ):
            sanitized = self._redact_with_cloud_dlp(sanitized)

        for replacement, pattern in _PII_PATTERNS:
            sanitized = pattern.sub(replacement, sanitized)
        return sanitized

    def _redact_with_cloud_dlp(self, text: str) -> str:
        """Invoke Google Cloud DLP ``deidentify_content`` with safe fallback."""
        parent = f"projects/{self._settings.google_cloud_project}/locations/global"
        inspect_config = {
            "info_types": [{"name": info_type} for info_type in _CLOUD_DLP_INFO_TYPES],
        }
        deidentify_config = {
            "info_type_transformations": {
                "transformations": [
                    {
                        "primitive_transformation": {
                            "replace_with_info_type_config": {}
                        }
                    }
                ]
            }
        }
        try:
            client = self._get_dlp_client()
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "deidentify_config": deidentify_config,
                    "inspect_config": inspect_config,
                    "item": {"value": text},
                }
            )
            return str(response.item.value)
        except Exception:
            # Fail-closed into deterministic local redaction so PII is never stored raw.
            return text

    def redact_payload(self, payload: Any) -> Any:
        """Recursively redact PII across dicts, lists, tuples, and strings."""
        if isinstance(payload, str):
            return self.redact_text(payload)
        if isinstance(payload, dict):
            redacted: dict[Any, Any] = {}
            for key, value in payload.items():
                key_lower = str(key).lower()
                if key_lower in _SENSITIVE_FIELD_NAMES and value is not None:
                    redacted[key] = f"[REDACTED_{key_lower.upper()}]"
                else:
                    redacted[key] = self.redact_payload(value)
            return redacted
        if isinstance(payload, list):
            return [self.redact_payload(item) for item in payload]
        if isinstance(payload, tuple):
            return tuple(self.redact_payload(item) for item in payload)
        return payload

    def contains_pii(self, text: str) -> bool:
        """Return True if local deterministic detectors identify PII in ``text``."""
        return any(pattern.search(text) for _, pattern in _PII_PATTERNS)


@lru_cache(maxsize=1)
def get_pii_redactor() -> PIIRedactor:
    """Return a cached PIIRedactor configured from application settings."""
    return PIIRedactor(settings=get_settings())
