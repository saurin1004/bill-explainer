"""Line-item schema for bills and EOBs.

The same models are the target of LLM extraction (structured outputs) and the
input to the deterministic checks. Money is Decimal so arithmetic checks are exact.
Every extracted field carries a confidence in [0, 1].
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Money = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]

CENT = Decimal("0.01")


def money(value: str | int | float | Decimal) -> Decimal:
    """Round to cents. Floats go through str() to avoid binary artifacts."""
    if isinstance(value, float):
        value = str(value)
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


class DocumentKind(StrEnum):
    BILL = "bill"
    EOB = "eob"


class CodeType(StrEnum):
    CPT = "cpt"
    HCPCS = "hcpcs"
    REVENUE = "revenue"
    OTHER = "other"


class LineConfidence(BaseModel):
    """Per-field extraction confidence for one line item."""

    model_config = ConfigDict(extra="forbid")

    service_date: Confidence = 1.0
    code: Confidence = 1.0
    modifiers: Confidence = 1.0
    description: Confidence = 1.0
    units: Confidence = 1.0
    billed: Confidence = 1.0
    allowed: Confidence = 1.0
    adjustment: Confidence = 1.0
    plan_paid: Confidence = 1.0
    deductible: Confidence = 1.0
    copay: Confidence = 1.0
    coinsurance: Confidence = 1.0
    patient_responsibility: Confidence = 1.0

    def low(self, threshold: float = 0.8) -> list[str]:
        """Names of fields below the threshold, for asking the user to review them."""
        return [name for name, value in self if value < threshold]


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: str = Field(description="Stable id within the document, e.g. L1")
    service_date: date | None = None
    code: str | None = Field(
        default=None, description="CPT, HCPCS Level II or revenue code as printed"
    )
    code_type: CodeType = CodeType.OTHER
    modifiers: list[str] = Field(default_factory=list)
    description: str = ""
    units: int = Field(default=1, ge=0)
    billed: Money = Field(description="Charge before any insurance adjustment")
    allowed: Money | None = Field(default=None, description="EOB allowed amount")
    adjustment: Money | None = Field(default=None, description="Contractual write-off")
    plan_paid: Money | None = None
    deductible: Money | None = None
    copay: Money | None = None
    coinsurance: Money | None = None
    patient_responsibility: Money | None = None
    confidence: LineConfidence = Field(default_factory=LineConfidence)

    @field_validator("modifiers")
    @classmethod
    def _upper_modifiers(cls, v: list[str]) -> list[str]:
        return [m.strip().upper() for m in v if m.strip()]

    @field_validator("billed")
    @classmethod
    def _billed_non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("billed must be >= 0")
        return v


class TotalsConfidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_billed: Confidence = 1.0
    total_allowed: Confidence = 1.0
    total_adjustment: Confidence = 1.0
    total_plan_paid: Confidence = 1.0
    total_patient_responsibility: Confidence = 1.0
    amount_due: Confidence = 1.0


class Totals(BaseModel):
    """Totals as printed on the document. None when the document does not show one."""

    model_config = ConfigDict(extra="forbid")

    total_billed: Money | None = None
    total_allowed: Money | None = None
    total_adjustment: Money | None = None
    total_plan_paid: Money | None = None
    total_patient_responsibility: Money | None = None
    amount_due: Money | None = Field(default=None, description="Bill: balance the patient owes")
    confidence: TotalsConfidence = Field(default_factory=TotalsConfidence)


class Document(BaseModel):
    """One bill or one EOB."""

    model_config = ConfigDict(extra="forbid")

    kind: DocumentKind
    provider_name: str | None = None
    payer_name: str | None = None
    # Identifiers below are PHI. They are never logged and are dropped from cache keys.
    patient_name: str | None = None
    member_id: str | None = None
    account_number: str | None = None
    claim_number: str | None = None
    statement_date: date | None = None
    line_items: list[LineItem]
    totals: Totals = Field(default_factory=Totals)

    @model_validator(mode="after")
    def _unique_line_ids(self) -> Document:
        ids = [li.line_id for li in self.line_items]
        if len(ids) != len(set(ids)):
            raise ValueError("line_id values must be unique within a document")
        return self

    def line(self, line_id: str) -> LineItem:
        for li in self.line_items:
            if li.line_id == line_id:
                return li
        raise KeyError(line_id)

    def without_identifiers(self) -> Document:
        """Copy with PHI identifiers removed, for cache keys and LLM explanation prompts."""
        return self.model_copy(
            update={
                "patient_name": None,
                "member_id": None,
                "account_number": None,
                "claim_number": None,
            }
        )
