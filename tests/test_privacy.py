import logging

from bill_explainer.privacy import REDACTED, RedactingFilter, forget, redact, remember


def test_labeled_identifiers_are_redacted():
    text = "Patient: Avery Testwell\nMember ID: SYN123456789\nClaim # CLM-1234567"
    out = redact(text)
    assert "Avery" not in out and "SYN123456789" not in out and "CLM-1234567" not in out
    assert out.count(REDACTED) == 3


def test_id_like_tokens_are_redacted_but_codes_are_kept():
    out = redact("acct ACCT-123456 billed 99213 and J1100 for 150.00")
    assert "ACCT-123456" not in out
    assert "99213" in out and "J1100" in out and "150.00" in out


def test_known_identifiers_from_request_are_redacted():
    remember(["Rowan Mockridge"])
    try:
        assert "Rowan" not in redact("lookup failed for rowan mockridge")
    finally:
        forget()
    assert redact("rowan mockridge") == "rowan mockridge"


def test_logging_filter_redacts_formatted_args(caplog):
    logger = logging.getLogger("test_privacy")
    logger.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO, logger="test_privacy"):
        logger.info("member %s not found", "SYN987654321")
    assert "SYN987654321" not in caplog.text
    assert REDACTED in caplog.text
