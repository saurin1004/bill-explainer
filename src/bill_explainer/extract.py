"""Document extraction interface.

The real extractor (LLM with structured outputs into schema.Document) is not built
yet. FakeExtractor returns fixed documents so the API and pipeline can be tested
without network calls or keys.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .schema import Document, DocumentKind

ALLOWED_MEDIA_TYPES = frozenset({"application/pdf", "image/png", "image/jpeg", "text/plain"})


@dataclass
class Usage:
    """Token counts and cost for one extraction, for per-request cost tracking."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class Extraction:
    document: Document
    usage: Usage = field(default_factory=Usage)


class Extractor(Protocol):
    def extract(self, content: bytes, media_type: str, kind: DocumentKind) -> Extraction: ...


class ExtractionError(Exception):
    """The document could not be turned into line items."""


class FakeExtractor:
    """Returns a preset document per kind and records what it was called with."""

    def __init__(self, documents: dict[DocumentKind, Document]):
        self.documents = documents
        self.calls: list[tuple[int, str, DocumentKind]] = []

    def extract(self, content: bytes, media_type: str, kind: DocumentKind) -> Extraction:
        self.calls.append((len(content), media_type, kind))
        if kind not in self.documents:
            raise ExtractionError(f"no {kind} configured")
        return Extraction(document=self.documents[kind])
