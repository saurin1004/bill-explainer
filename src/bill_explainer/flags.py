"""Billing problems the checks can raise, and the line citations behind each one."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from .schema import DocumentKind


class FlagKind(StrEnum):
    DUPLICATE_CHARGE = "duplicate_charge"
    LINE_ARITHMETIC = "line_arithmetic"
    ALLOWED_EXCEEDS_BILLED = "allowed_exceeds_billed"
    TOTALS_MISMATCH = "totals_mismatch"
    BALANCE_BILLING = "balance_billing"
    UNBUNDLING = "unbundling"


class Citation(BaseModel):
    """Points at a line (line_id set) or at a document-level total (line_id None)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    document: DocumentKind
    line_id: str | None = None
    field: str | None = None


class Flag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: FlagKind
    message: str
    citations: list[Citation] = Field(min_length=1)
    amount: Decimal | None = Field(
        default=None, description="Dollars in question, when the check can tell"
    )

    def cited_lines(self, document: DocumentKind) -> set[str]:
        return {c.line_id for c in self.citations if c.document == document and c.line_id}
