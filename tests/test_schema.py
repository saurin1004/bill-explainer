from decimal import Decimal

import pytest
from pydantic import ValidationError

from bill_explainer.schema import Document, DocumentKind, LineConfidence, LineItem, money


def test_money_rounds_floats_without_binary_artifacts():
    assert money(0.1 + 0.2) == Decimal("0.30")
    assert money("12.345") == Decimal("12.35")


def test_line_rejects_negative_billed():
    with pytest.raises(ValidationError):
        LineItem(line_id="L1", billed=Decimal("-1.00"))


def test_line_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        LineItem(line_id="L1", billed=Decimal("1.00"), surprise=1)


def test_confidence_bounds_and_low_fields():
    with pytest.raises(ValidationError):
        LineConfidence(code=1.5)
    conf = LineConfidence(code=0.4, billed=0.79)
    assert conf.low() == ["code", "billed"]


def test_modifiers_are_normalized():
    li = LineItem(line_id="L1", billed=Decimal("1.00"), modifiers=[" 25", "rt", ""])
    assert li.modifiers == ["25", "RT"]


def test_document_requires_unique_line_ids():
    lines = [LineItem(line_id="L1", billed=Decimal("1.00"))] * 2
    with pytest.raises(ValidationError):
        Document(kind=DocumentKind.BILL, line_items=lines)


def test_without_identifiers_drops_phi():
    doc = Document(
        kind=DocumentKind.EOB,
        patient_name="Avery Testwell",
        member_id="SYN123",
        claim_number="CLM-1",
        line_items=[LineItem(line_id="L1", billed=Decimal("1.00"))],
    )
    clean = doc.without_identifiers()
    assert clean.patient_name is None and clean.member_id is None and clean.claim_number is None
    assert doc.patient_name == "Avery Testwell"


def test_json_schema_is_generated_for_structured_outputs():
    schema = Document.model_json_schema()
    assert "LineItem" in schema["$defs"]
    assert schema["$defs"]["LineItem"]["additionalProperties"] is False
