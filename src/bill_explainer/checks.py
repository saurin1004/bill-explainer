"""Deterministic checks on extracted bills and EOBs. No LLM involved.

Each check returns Flags that cite the lines or totals they are based on. Amounts
are compared with a one-cent tolerance so rounding on the document is not flagged.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from .flags import Citation, Flag, FlagKind
from .refdata import BUNDLES, DISTINCT_MODIFIERS, REPEAT_MODIFIERS
from .schema import Document, DocumentKind, LineItem

TOLERANCE = Decimal("0.01")
ZERO = Decimal("0.00")


def _differs(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) > TOLERANCE


def _cite(doc: Document, line: LineItem, field: str | None = None) -> Citation:
    return Citation(document=doc.kind, line_id=line.line_id, field=field)


def _label(line: LineItem) -> str:
    code = line.code or "no code"
    return f"line {line.line_id} ({code}, {line.service_date or 'no date'})"


def check_duplicates(doc: Document) -> list[Flag]:
    """Same date, code, modifiers, units and charge more than once, with no repeat modifier."""
    groups: dict[tuple, list[LineItem]] = defaultdict(list)
    for li in doc.line_items:
        if not li.code or REPEAT_MODIFIERS & set(li.modifiers):
            continue
        key = (li.service_date, li.code, tuple(sorted(li.modifiers)), li.units, li.billed)
        groups[key].append(li)
    flags = []
    for lines in groups.values():
        if len(lines) < 2:
            continue
        first = lines[0]
        ids = ", ".join(li.line_id for li in lines)
        flags.append(
            Flag(
                kind=FlagKind.DUPLICATE_CHARGE,
                message=(
                    f"Code {first.code} on {first.service_date} is charged {len(lines)} times "
                    f"at ${first.billed:,.2f} each (lines {ids}) with no modifier marking "
                    "it as a repeat service."
                ),
                citations=[_cite(doc, li, "billed") for li in lines],
                amount=first.billed * (len(lines) - 1),
            )
        )
    return flags


def check_line_arithmetic(doc: Document) -> list[Flag]:
    """EOB line relations: billed - adjustment = allowed = plan paid + patient share,
    and patient share = deductible + copay + coinsurance."""
    flags = []
    for li in doc.line_items:
        problems: list[tuple[str, list[str], Decimal]] = []
        if li.allowed is not None and li.adjustment is not None:
            expected = li.billed - li.adjustment
            if _differs(expected, li.allowed):
                problems.append(
                    (
                        f"billed ${li.billed:,.2f} minus adjustment ${li.adjustment:,.2f} "
                        f"is ${expected:,.2f}, but allowed is ${li.allowed:,.2f}",
                        ["billed", "adjustment", "allowed"],
                        expected - li.allowed,
                    )
                )
        if (
            li.allowed is not None
            and li.plan_paid is not None
            and li.patient_responsibility is not None
        ):
            paid = li.plan_paid + li.patient_responsibility
            if _differs(paid, li.allowed):
                problems.append(
                    (
                        f"plan paid ${li.plan_paid:,.2f} plus your share "
                        f"${li.patient_responsibility:,.2f} is ${paid:,.2f}, "
                        f"but allowed is ${li.allowed:,.2f}",
                        ["plan_paid", "patient_responsibility", "allowed"],
                        paid - li.allowed,
                    )
                )
        parts = [li.deductible, li.copay, li.coinsurance]
        if li.patient_responsibility is not None and any(p is not None for p in parts):
            share = sum((p or ZERO for p in parts), ZERO)
            if _differs(share, li.patient_responsibility):
                problems.append(
                    (
                        f"deductible + copay + coinsurance is ${share:,.2f}, "
                        f"but your share is listed as ${li.patient_responsibility:,.2f}",
                        ["deductible", "copay", "coinsurance", "patient_responsibility"],
                        share - li.patient_responsibility,
                    )
                )
        for text, fields, diff in problems:
            flags.append(
                Flag(
                    kind=FlagKind.LINE_ARITHMETIC,
                    message=f"On {_label(li)}, {text}.",
                    citations=[_cite(doc, li, f) for f in fields],
                    amount=abs(diff),
                )
            )
    return flags


def check_allowed_exceeds_billed(doc: Document) -> list[Flag]:
    flags = []
    for li in doc.line_items:
        if li.allowed is not None and li.allowed - li.billed > TOLERANCE:
            flags.append(
                Flag(
                    kind=FlagKind.ALLOWED_EXCEEDS_BILLED,
                    message=(
                        f"On {_label(li)}, the allowed amount ${li.allowed:,.2f} is higher "
                        f"than the charge ${li.billed:,.2f}. Allowed amounts are normally "
                        "at or below the charge."
                    ),
                    citations=[_cite(doc, li, "allowed"), _cite(doc, li, "billed")],
                    amount=li.allowed - li.billed,
                )
            )
    return flags


_TOTAL_TO_LINE = {
    "total_billed": "billed",
    "total_allowed": "allowed",
    "total_adjustment": "adjustment",
    "total_plan_paid": "plan_paid",
    "total_patient_responsibility": "patient_responsibility",
}


def check_totals(doc: Document) -> list[Flag]:
    """Stated totals against the sum of lines, and the bill's amount-due arithmetic."""
    flags = []
    t = doc.totals
    for total_field, line_field in _TOTAL_TO_LINE.items():
        stated = getattr(t, total_field)
        values = [getattr(li, line_field) for li in doc.line_items]
        # Only compare when every line shows the column; bills often have totals only.
        if stated is None or not values or any(v is None for v in values):
            continue
        summed = sum(values, ZERO)
        if _differs(summed, stated):
            name = total_field.removeprefix("total_").replace("_", " ")
            flags.append(
                Flag(
                    kind=FlagKind.TOTALS_MISMATCH,
                    message=(
                        f"The lines' {name} add up to ${summed:,.2f}, but the {doc.kind} "
                        f"shows a total of ${stated:,.2f}."
                    ),
                    citations=[Citation(document=doc.kind, field=total_field)]
                    + [_cite(doc, li, line_field) for li in doc.line_items],
                    amount=abs(summed - stated),
                )
            )
    if doc.kind == DocumentKind.BILL and None not in (
        t.amount_due,
        t.total_billed,
        t.total_adjustment,
        t.total_plan_paid,
    ):
        expected = t.total_billed - t.total_adjustment - t.total_plan_paid
        if _differs(expected, t.amount_due):
            flags.append(
                Flag(
                    kind=FlagKind.TOTALS_MISMATCH,
                    message=(
                        f"Charges ${t.total_billed:,.2f} minus adjustments "
                        f"${t.total_adjustment:,.2f} minus insurance payments "
                        f"${t.total_plan_paid:,.2f} is ${expected:,.2f}, but the amount due "
                        f"is ${t.amount_due:,.2f}."
                    ),
                    citations=[
                        Citation(document=doc.kind, field=f)
                        for f in (
                            "total_billed",
                            "total_adjustment",
                            "total_plan_paid",
                            "amount_due",
                        )
                    ],
                    amount=abs(expected - t.amount_due),
                )
            )
    return flags


def check_unbundling(doc: Document) -> list[Flag]:
    """A comprehensive code and one of its component codes on the same date."""
    by_date: dict[object, list[LineItem]] = defaultdict(list)
    for li in doc.line_items:
        if li.code:
            by_date[li.service_date].append(li)
    flags = []
    for lines in by_date.values():
        for panel in lines:
            components = BUNDLES.get(panel.code)
            if not components:
                continue
            parts = [
                li
                for li in lines
                if li.code in components and not DISTINCT_MODIFIERS & set(li.modifiers)
            ]
            if not parts:
                continue
            codes = ", ".join(sorted({li.code for li in parts}))
            flags.append(
                Flag(
                    kind=FlagKind.UNBUNDLING,
                    message=(
                        f"Code {panel.code} ({_label(panel)}) normally includes code(s) {codes}, "
                        f"which are also charged separately on the same date."
                    ),
                    citations=[_cite(doc, panel, "code")]
                    + [_cite(doc, li, "code") for li in parts],
                    amount=sum((li.billed for li in parts), ZERO),
                )
            )
    return flags


def check_balance_billing(bill: Document, eob: Document) -> list[Flag]:
    """The bill asks for more than the EOB says the patient owes."""
    due = bill.totals.amount_due
    owed = eob.totals.total_patient_responsibility
    if (
        owed is None
        and eob.line_items
        and all(li.patient_responsibility is not None for li in eob.line_items)
    ):
        owed = sum((li.patient_responsibility for li in eob.line_items), ZERO)
    if due is None or owed is None or due - owed <= TOLERANCE:
        return []
    diff = due - owed
    citations = [
        Citation(document=DocumentKind.BILL, field="amount_due"),
        Citation(document=DocumentKind.EOB, field="total_patient_responsibility"),
    ]
    # If the gap equals one line's contractual adjustment, the provider likely did not
    # apply that write-off. Cite those lines.
    matches = [
        li
        for li in eob.line_items
        if li.adjustment is not None and not _differs(li.adjustment, diff)
    ]
    citations += [_cite(eob, li, "adjustment") for li in matches]
    hint = ""
    if matches:
        hint = (
            " The difference equals the insurer's adjustment on "
            + ", ".join(_label(li) for li in matches)
            + ", which the provider may not have written off."
        )
    return [
        Flag(
            kind=FlagKind.BALANCE_BILLING,
            message=(
                f"The bill asks you to pay ${due:,.2f}, but the EOB says your share is "
                f"${owed:,.2f}, a difference of ${diff:,.2f}.{hint}"
            ),
            citations=citations,
            amount=diff,
        )
    ]


def run_checks(bill: Document | None = None, eob: Document | None = None) -> list[Flag]:
    flags: list[Flag] = []
    for doc in (d for d in (bill, eob) if d is not None):
        flags += check_duplicates(doc)
        flags += check_unbundling(doc)
        flags += check_totals(doc)
        flags += check_line_arithmetic(doc)
        flags += check_allowed_exceeds_billed(doc)
    if bill is not None and eob is not None:
        flags += check_balance_billing(bill, eob)
    return flags
