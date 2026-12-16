import itertools
from datetime import date
from decimal import Decimal

import pytest

from bill_explainer.checks import (
    check_allowed_exceeds_billed,
    check_balance_billing,
    check_duplicates,
    check_line_arithmetic,
    check_totals,
    check_unbundling,
    run_checks,
)
from bill_explainer.evaluate import detected, evaluate
from bill_explainer.flags import FlagKind
from bill_explainer.refdata import BUNDLES
from bill_explainer.schema import Document, DocumentKind, LineItem, Totals
from bill_explainer.synthetic import COMPONENTS, corpus, generate

D = Decimal
DAY = date(2026, 3, 2)


def line(line_id, code, billed, **kw):
    return LineItem(
        line_id=line_id, code=code, billed=D(billed), service_date=kw.pop("service_date", DAY), **kw
    )


def bill(*lines, **totals):
    return Document(kind=DocumentKind.BILL, line_items=list(lines), totals=Totals(**totals))


def eob(*lines, **totals):
    return Document(kind=DocumentKind.EOB, line_items=list(lines), totals=Totals(**totals))


def eob_line(line_id, code, billed, allowed, paid, ded="0", copay="0", coins="0"):
    patient = D(ded) + D(copay) + D(coins)
    return line(
        line_id,
        code,
        billed,
        allowed=D(allowed),
        adjustment=D(billed) - D(allowed),
        plan_paid=D(paid),
        deductible=D(ded),
        copay=D(copay),
        coinsurance=D(coins),
        patient_responsibility=patient,
    )


# --- planted errors in the synthetic corpus ---------------------------------------


def test_every_planted_error_is_caught_and_clean_pairs_raise_nothing():
    report = evaluate(corpus(n_clean=100, n_per_kind=100))
    assert report.clean_with_flags == 0
    for kind, score in report.by_kind.items():
        assert score.recall == 1.0, kind
        assert score.extra_flags == 0, kind


@pytest.mark.parametrize("pair", list(itertools.combinations(FlagKind, 2)))
def test_two_planted_errors_are_both_caught(pair):
    for seed in range(1000, 1015):
        sc = generate(seed, list(pair))
        flags = run_checks(bill=sc.bill, eob=sc.eob)
        for p in sc.planted:
            assert detected(p, flags), (seed, p)


def test_generator_bundles_are_known_to_the_checks():
    for panel, comps in COMPONENTS.items():
        assert {c.code for c in comps} <= BUNDLES[panel]


# --- duplicates ----------------------------------------------------------------------


def test_duplicate_flag_cites_both_lines():
    flags = check_duplicates(bill(line("L1", "85025", "80.00"), line("L2", "85025", "80.00")))
    assert len(flags) == 1
    assert flags[0].cited_lines(DocumentKind.BILL) == {"L1", "L2"}
    assert flags[0].amount == D("80.00")


@pytest.mark.parametrize("modifier", ["76", "91"])
def test_repeat_modifier_is_not_a_duplicate(modifier):
    doc = bill(line("L1", "85025", "80.00"), line("L2", "85025", "80.00", modifiers=[modifier]))
    assert check_duplicates(doc) == []


def test_same_code_on_different_dates_is_not_a_duplicate():
    doc = bill(
        line("L1", "99213", "150.00"), line("L2", "99213", "150.00", service_date=date(2026, 3, 9))
    )
    assert check_duplicates(doc) == []


# --- line arithmetic -----------------------------------------------------------------


def test_consistent_eob_line_passes():
    assert (
        check_line_arithmetic(
            eob(eob_line("L1", "71046", "400.00", "180.00", "144.00", coins="36.00"))
        )
        == []
    )


def test_one_cent_rounding_is_tolerated():
    li = eob_line("L1", "71046", "400.00", "180.00", "144.01", coins="36.00")
    assert check_line_arithmetic(eob(li)) == []


def test_plan_paid_off_is_flagged():
    li = eob_line("L1", "71046", "400.00", "180.00", "150.00", coins="36.00")
    flags = check_line_arithmetic(eob(li))
    assert [f.kind for f in flags] == [FlagKind.LINE_ARITHMETIC]
    assert flags[0].amount == D("6.00")
    assert flags[0].cited_lines(DocumentKind.EOB) == {"L1"}


def test_missing_columns_are_skipped_not_flagged():
    assert check_line_arithmetic(eob(line("L1", "71046", "400.00", allowed=D("180.00")))) == []


# --- allowed vs billed ---------------------------------------------------------------


def test_allowed_above_billed_is_flagged():
    li = line("L1", "93000", "200.00", allowed=D("250.00"))
    flags = check_allowed_exceeds_billed(eob(li))
    assert flags[0].amount == D("50.00")


# --- totals --------------------------------------------------------------------------


def test_totals_mismatch_on_eob():
    doc = eob(line("L1", "1", "10.00"), line("L2", "2", "20.00"), total_billed=D("35.00"))
    flags = check_totals(doc)
    assert len(flags) == 1 and flags[0].amount == D("5.00")


def test_bill_totals_without_line_columns_only_check_amount_due():
    doc = bill(
        line("L1", "1", "100.00"),
        total_billed=D("100.00"),
        total_adjustment=D("40.00"),
        total_plan_paid=D("50.00"),
        amount_due=D("20.00"),
    )
    flags = check_totals(doc)
    assert len(flags) == 1
    assert flags[0].amount == D("10.00")


# --- unbundling ----------------------------------------------------------------------


def test_panel_with_component_same_day_is_flagged():
    doc = bill(line("L1", "80053", "200.00"), line("L2", "82947", "40.00"))
    flags = check_unbundling(doc)
    assert flags[0].cited_lines(DocumentKind.BILL) == {"L1", "L2"}


def test_component_with_distinct_service_modifier_is_not_flagged():
    doc = bill(line("L1", "80053", "200.00"), line("L2", "82947", "40.00", modifiers=["59"]))
    assert check_unbundling(doc) == []


def test_component_on_other_day_is_not_flagged():
    doc = bill(
        line("L1", "80053", "200.00"), line("L2", "82947", "40.00", service_date=date(2026, 3, 5))
    )
    assert check_unbundling(doc) == []


# --- balance billing -----------------------------------------------------------------


def test_balance_billing_cites_line_whose_adjustment_matches_gap():
    e = eob(
        eob_line("L1", "71046", "400.00", "180.00", "144.00", coins="36.00"),
        eob_line("L2", "93000", "300.00", "100.00", "80.00", coins="20.00"),
        total_patient_responsibility=D("56.00"),
    )
    b = bill(line("L1", "71046", "400.00"), line("L2", "93000", "300.00"), amount_due=D("256.00"))
    flags = check_balance_billing(b, e)
    assert flags[0].amount == D("200.00")
    assert flags[0].cited_lines(DocumentKind.EOB) == {"L2"}


def test_bill_below_eob_share_is_not_balance_billing():
    e = eob(
        eob_line("L1", "71046", "400.00", "180.00", "144.00", coins="36.00"),
        total_patient_responsibility=D("36.00"),
    )
    b = bill(line("L1", "71046", "400.00"), amount_due=D("30.00"))
    assert check_balance_billing(b, e) == []


def test_run_checks_with_bill_only():
    sc = generate(2, [FlagKind.DUPLICATE_CHARGE])
    kinds = {f.kind for f in run_checks(bill=sc.bill)}
    assert kinds == {FlagKind.DUPLICATE_CHARGE}


def test_every_flag_cites_something_that_exists():
    for sc in corpus(n_clean=0, n_per_kind=20):
        docs = {DocumentKind.BILL: sc.bill, DocumentKind.EOB: sc.eob}
        for f in run_checks(bill=sc.bill, eob=sc.eob):
            for c in f.citations:
                if c.line_id:
                    docs[c.document].line(c.line_id)
