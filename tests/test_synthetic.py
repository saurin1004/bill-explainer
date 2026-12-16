from decimal import Decimal

import pytest

from bill_explainer.flags import FlagKind
from bill_explainer.synthetic import COMPONENTS, corpus, generate, render_text

ZERO = Decimal("0.00")


def _eob_lines_consistent(line):
    return (
        line.billed - line.adjustment == line.allowed
        and line.plan_paid + line.patient_responsibility == line.allowed
        and line.deductible + line.copay + line.coinsurance == line.patient_responsibility
    )


@pytest.mark.parametrize("seed", range(50))
def test_clean_scenario_is_internally_consistent(seed):
    sc = generate(seed)
    assert sc.planted == []
    assert all(_eob_lines_consistent(li) for li in sc.eob.line_items)
    t = sc.eob.totals
    assert t.total_billed == sum((li.billed for li in sc.eob.line_items), ZERO)
    assert t.total_patient_responsibility == sum(
        (li.patient_responsibility for li in sc.eob.line_items), ZERO
    )
    assert sc.bill.totals.amount_due == t.total_patient_responsibility
    assert [li.billed for li in sc.bill.line_items] == [li.billed for li in sc.eob.line_items]


def test_generation_is_deterministic():
    assert (
        generate(7, [FlagKind.DUPLICATE_CHARGE]).bill
        == generate(7, [FlagKind.DUPLICATE_CHARGE]).bill
    )


def test_synthetic_identifiers_are_marked():
    sc = generate(3)
    assert sc.eob.member_id.startswith("SYN")
    assert "SYNTHETIC" in render_text(sc.bill)


@pytest.mark.parametrize("kind", list(FlagKind))
def test_each_kind_plants_exactly_one_error(kind):
    for seed in range(20):
        sc = generate(seed, [kind])
        assert [p.kind for p in sc.planted] == [kind]


def test_duplicate_points_at_two_identical_lines():
    sc = generate(11, [FlagKind.DUPLICATE_CHARGE])
    a, b = (sc.bill.line(i) for i in sc.planted[0].line_ids)
    assert (a.service_date, a.code, a.billed) == (b.service_date, b.code, b.billed)


def test_unbundling_adds_component_on_panel_date():
    sc = generate(5, [FlagKind.UNBUNDLING])
    lines = [sc.bill.line(i) for i in sc.planted[0].line_ids]
    panels = [li for li in lines if li.code in COMPONENTS]
    comps = [li for li in lines if li.code not in COMPONENTS]
    assert panels and comps
    assert any(
        c.code in {s.code for s in COMPONENTS[p.code]} and c.service_date == p.service_date
        for p in panels
        for c in comps
    )


def test_balance_billing_raises_amount_due_by_line_adjustment():
    sc = generate(9, [FlagKind.BALANCE_BILLING])
    line = sc.eob.line(sc.planted[0].line_ids[0])
    assert sc.bill.totals.amount_due - sc.eob.totals.total_patient_responsibility == line.adjustment


def test_line_arithmetic_breaks_one_line_only():
    sc = generate(4, [FlagKind.LINE_ARITHMETIC])
    bad = [li.line_id for li in sc.eob.line_items if not _eob_lines_consistent(li)]
    assert bad == sc.planted[0].line_ids


def test_corpus_size():
    assert len(corpus(n_clean=5, n_per_kind=2)) == 5 + 2 * len(FlagKind)
