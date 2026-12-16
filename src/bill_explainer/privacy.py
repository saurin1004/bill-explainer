"""Redaction of identifiers in logs.

Logs never get document text, but messages can still pick up identifiers (an
exception that quotes a field, a filename). The logging filter redacts labeled
identifiers, long ID-like tokens, and any identifiers extracted from the current
request's documents.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from contextvars import ContextVar

from .schema import Document

REDACTED = "[REDACTED]"

_LABELED = re.compile(
    r"(?i)\b(patient(?: name)?|member(?: id)?|subscriber(?: id)?|account(?: number| no\.?)?"
    r"|claim(?: number| no\.?)?|policy(?: number)?|mrn)(\s*[:#]\s*)([^\n,;]+)"
)
# Letter/digit tokens with at least 6 digits: member IDs, account and claim numbers.
_ID_TOKEN = re.compile(r"\b(?=[A-Z0-9-]*\d{6})[A-Z0-9][A-Z0-9-]{5,}\b", re.IGNORECASE)

_known: ContextVar[tuple[str, ...]] = ContextVar("known_identifiers", default=())


def identifiers(doc: Document) -> list[str]:
    values = [doc.patient_name, doc.member_id, doc.account_number, doc.claim_number]
    return [v for v in values if v]


def remember(values: Iterable[str]) -> None:
    """Add identifiers for the current request (context-local, cleared per request)."""
    _known.set(tuple(dict.fromkeys((*_known.get(), *[v for v in values if v]))))


def forget() -> None:
    _known.set(())


def redact(text: str, known: Iterable[str] = ()) -> str:
    for value in sorted({*known, *_known.get()}, key=len, reverse=True):
        if len(value) >= 3:
            text = re.sub(re.escape(value), REDACTED, text, flags=re.IGNORECASE)
    text = _LABELED.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    return _ID_TOKEN.sub(REDACTED, text)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        return True
