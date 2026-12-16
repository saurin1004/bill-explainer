import logging

import pytest
from fastapi.testclient import TestClient

from bill_explainer.api import create_app
from bill_explainer.extract import FakeExtractor
from bill_explainer.flags import FlagKind
from bill_explainer.schema import DocumentKind, LineConfidence
from bill_explainer.synthetic import generate, render_text


@pytest.fixture
def scenario():
    return generate(21, [FlagKind.DUPLICATE_CHARGE, FlagKind.BALANCE_BILLING])


@pytest.fixture
def fake(scenario):
    return FakeExtractor({DocumentKind.BILL: scenario.bill, DocumentKind.EOB: scenario.eob})


@pytest.fixture
def client(fake):
    return TestClient(create_app(extractor=fake))


def test_index_shows_disclaimer_and_privacy_notice(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "not legal, medical or financial advice" in r.text
    assert "not stored" in r.text


def test_upload_pdf_and_paste_text(client, fake, scenario):
    r = client.post(
        "/api/analyze",
        files={"bill": ("bill.pdf", b"%PDF-1.4 fake", "application/pdf")},
        data={"eob_text": render_text(scenario.eob)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert {f["kind"] for f in body["flags"]} == {"duplicate_charge", "balance_billing"}
    assert [c[1:] for c in fake.calls] == [("application/pdf", "bill"), ("text/plain", "eob")]
    assert r.headers["cache-control"] == "no-store"
    assert "not legal" in body["disclaimer"]


def test_response_does_not_echo_identifiers(client, scenario):
    r = client.post("/api/analyze", data={"bill_text": "x", "eob_text": "y"})
    assert scenario.eob.member_id not in r.text
    assert scenario.bill.patient_name not in r.text
    assert scenario.bill.account_number not in r.text


def test_every_flag_cites_existing_lines(client):
    body = client.post("/api/analyze", data={"bill_text": "x", "eob_text": "y"}).json()
    ids = {d["kind"]: {li["line_id"] for li in d["line_items"]} for d in body["documents"]}
    for flag in body["flags"]:
        for c in flag["citations"]:
            if c["line_id"]:
                assert c["line_id"] in ids[c["document"]]


def test_bill_only(client):
    body = client.post("/api/analyze", data={"bill_text": "x"}).json()
    assert [d["kind"] for d in body["documents"]] == ["bill"]
    assert {f["kind"] for f in body["flags"]} == {"duplicate_charge"}


def test_low_confidence_fields_are_reported(scenario):
    line = scenario.bill.line_items[0].model_copy(update={"confidence": LineConfidence(billed=0.3)})
    bill = scenario.bill.model_copy(update={"line_items": [line, *scenario.bill.line_items[1:]]})
    client = TestClient(create_app(extractor=FakeExtractor({DocumentKind.BILL: bill})))
    body = client.post("/api/analyze", data={"bill_text": "x"}).json()
    assert body["low_confidence"] == [
        {"document": "bill", "line_id": line.line_id, "fields": ["billed"]}
    ]


def test_rejects_unsupported_type(client):
    r = client.post("/api/analyze", files={"bill": ("a.docx", b"PK", "application/msword")})
    assert r.status_code == 415


def test_rejects_oversized_upload(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.001")
    r = client.post("/api/analyze", files={"bill": ("a.pdf", b"x" * 2000, "application/pdf")})
    assert r.status_code == 413


def test_requires_some_input(client):
    assert client.post("/api/analyze", data={"bill_text": "  "}).status_code == 400


def test_extraction_failure_is_422(scenario):
    client = TestClient(create_app(extractor=FakeExtractor({DocumentKind.BILL: scenario.bill})))
    assert client.post("/api/analyze", data={"eob_text": "y"}).status_code == 422


def test_no_extractor_returns_503():
    client = TestClient(create_app())
    assert client.post("/api/analyze", data={"bill_text": "x"}).status_code == 503
    assert client.get("/healthz").json() == {"ok": True, "extractor": False}


def test_logs_do_not_contain_identifiers(client, scenario, caplog):
    with caplog.at_level(logging.INFO, logger="bill_explainer"):
        client.post("/api/analyze", data={"bill_text": "x", "eob_text": "y"})
    assert "flags=" in caplog.text
    for value in (scenario.bill.patient_name, scenario.eob.member_id, scenario.eob.claim_number):
        assert value not in caplog.text


def test_demo_runs_on_synthetic_pair(client):
    r = client.get("/api/demo/5?errors=unbundling")
    body = r.json()
    assert "SYNTHETIC" in body["bill_text"]
    assert {f["kind"] for f in body["analysis"]["flags"]} == {"unbundling"}


def test_demo_rejects_unknown_error_kind(client):
    assert client.get("/api/demo/5?errors=nope").status_code == 400
