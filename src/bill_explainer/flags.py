"""Kinds of billing problems the app looks for."""

from enum import StrEnum


class FlagKind(StrEnum):
    DUPLICATE_CHARGE = "duplicate_charge"
    LINE_ARITHMETIC = "line_arithmetic"
    ALLOWED_EXCEEDS_BILLED = "allowed_exceeds_billed"
    TOTALS_MISMATCH = "totals_mismatch"
    BALANCE_BILLING = "balance_billing"
    UNBUNDLING = "unbundling"
