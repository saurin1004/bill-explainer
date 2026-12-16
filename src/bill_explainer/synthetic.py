"""Synthetic bill/EOB generator with planted errors.

Everything here is made up: patients, members, providers, payers and prices.
Descriptions are our own plain wording, not AMA CPT descriptors. A scenario is a
matching bill and EOB for one encounter, plus the list of errors planted in it,
which is the ground truth for testing the checks.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .flags import FlagKind
from .schema import CodeType, Document, DocumentKind, LineItem, Totals, money


@dataclass(frozen=True)
class Service:
    code: str
    code_type: CodeType
    description: str
    low: int  # billed price range, dollars
    high: int


# Plain-language descriptions written for this project.
SERVICES: list[Service] = [
    Service("99213", CodeType.CPT, "Office visit, established patient", 150, 260),
    Service("99214", CodeType.CPT, "Office visit, established patient, longer", 220, 350),
    Service("99284", CodeType.CPT, "Emergency department visit", 900, 1800),
    Service("80053", CodeType.CPT, "Blood chemistry panel", 120, 300),
    Service("80061", CodeType.CPT, "Cholesterol panel", 90, 220),
    Service("85025", CodeType.CPT, "Complete blood count", 60, 160),
    Service("36415", CodeType.CPT, "Blood draw", 20, 60),
    Service("71046", CodeType.CPT, "Chest X-ray, two views", 250, 600),
    Service("93000", CodeType.CPT, "Heart rhythm test (ECG)", 150, 400),
    Service("12001", CodeType.CPT, "Simple wound repair", 400, 900),
    Service("J1100", CodeType.HCPCS, "Dexamethasone injection", 40, 120),
    Service("J7030", CodeType.HCPCS, "Saline infusion, 1000 cc", 80, 250),
    Service("J2405", CodeType.HCPCS, "Ondansetron injection", 50, 150),
]
SERVICE_BY_CODE = {s.code: s for s in SERVICES}

# Comprehensive code -> component codes used to plant unbundling errors. Every pair
# here must also be in refdata.BUNDLES, which the checks use.
COMPONENTS: dict[str, list[Service]] = {
    "80053": [
        Service("82947", CodeType.CPT, "Glucose test", 25, 70),
        Service("84295", CodeType.CPT, "Sodium test", 25, 70),
        Service("82565", CodeType.CPT, "Creatinine test", 25, 70),
    ],
    "80061": [
        Service("82465", CodeType.CPT, "Total cholesterol test", 25, 70),
        Service("83718", CodeType.CPT, "HDL cholesterol test", 30, 80),
        Service("84478", CodeType.CPT, "Triglycerides test", 25, 70),
    ],
    "85025": [Service("85027", CodeType.CPT, "Blood count, no differential", 40, 100)],
}

FIRST = ["Avery", "Jordan", "Riley", "Casey", "Morgan", "Quinn", "Rowan", "Sasha", "Tatum"]
LAST = ["Testwell", "Samplefield", "Mockridge", "Demoford", "Fakeley", "Synthson"]
PROVIDERS = ["Sample Valley Medical Center", "Example County Hospital", "Demo Health Clinic"]
PAYERS = ["Synthetic Health Plan", "Example Mutual Insurance", "Placeholder Care PPO"]

PLANTABLE: list[FlagKind] = list(FlagKind)


@dataclass
class PlantedError:
    kind: FlagKind
    document: DocumentKind
    line_ids: list[str] = field(default_factory=list)  # empty for total-level errors
    note: str = ""


@dataclass
class Scenario:
    seed: int
    bill: Document
    eob: Document
    planted: list[PlantedError] = field(default_factory=list)


def _cents(n: int) -> Decimal:
    return money(Decimal(n) / 100)


def _price(rng: random.Random, svc: Service) -> Decimal:
    return _cents(rng.randint(svc.low * 100, svc.high * 100))


def _is_visit(code: str | None) -> bool:
    return bool(code) and code.startswith("99")


def _adjudicate(rng: random.Random, line: LineItem, state: dict) -> LineItem:
    """Fill in EOB fields: allowed, adjustment, deductible/copay/coinsurance, plan paid."""
    allowed = money(line.billed * Decimal(rng.randint(35, 75)) / 100)
    deductible = copay = coinsurance = Decimal("0.00")
    if _is_visit(line.code):
        copay = min(state["copay"], allowed)
    else:
        deductible = min(state["deductible_left"], allowed)
        state["deductible_left"] -= deductible
        coinsurance = money((allowed - deductible) * state["coinsurance_rate"])
    patient = deductible + copay + coinsurance
    return line.model_copy(
        update={
            "allowed": allowed,
            "adjustment": line.billed - allowed,
            "deductible": deductible,
            "copay": copay,
            "coinsurance": coinsurance,
            "patient_responsibility": patient,
            "plan_paid": allowed - patient,
        }
    )


def _sum(lines: list[LineItem], attr: str) -> Decimal:
    return sum((getattr(li, attr) or Decimal("0.00") for li in lines), Decimal("0.00"))


def eob_totals(lines: list[LineItem]) -> Totals:
    return Totals(
        total_billed=_sum(lines, "billed"),
        total_allowed=_sum(lines, "allowed"),
        total_adjustment=_sum(lines, "adjustment"),
        total_plan_paid=_sum(lines, "plan_paid"),
        total_patient_responsibility=_sum(lines, "patient_responsibility"),
    )


def bill_totals(bill_lines: list[LineItem], eob: Document) -> Totals:
    """Bill after the insurer paid: charges - insurance adjustments - insurance payments."""
    billed = _sum(bill_lines, "billed")
    adj = eob.totals.total_adjustment or Decimal("0.00")
    paid = eob.totals.total_plan_paid or Decimal("0.00")
    return Totals(
        total_billed=billed,
        total_adjustment=adj,
        total_plan_paid=paid,
        amount_due=billed - adj - paid,
    )


def _bill_line(eob_line: LineItem) -> LineItem:
    """A provider bill line shows the charge only; adjudication lives on the EOB."""
    return LineItem(
        line_id=eob_line.line_id,
        service_date=eob_line.service_date,
        code=eob_line.code,
        code_type=eob_line.code_type,
        modifiers=list(eob_line.modifiers),
        description=eob_line.description,
        units=eob_line.units,
        billed=eob_line.billed,
    )


def _relabel(lines: list[LineItem]) -> list[LineItem]:
    return [li.model_copy(update={"line_id": f"L{i}"}) for i, li in enumerate(lines, start=1)]


def generate(seed: int, errors: list[FlagKind] | None = None) -> Scenario:
    """Generate one encounter. `errors` lists the kinds to plant (each at most once)."""
    rng = random.Random(seed)
    errors = list(dict.fromkeys(errors or []))

    start = date(2026, 1, 5) + timedelta(days=rng.randint(0, 300))
    dates = [start + timedelta(days=d) for d in sorted(rng.sample(range(0, 4), rng.randint(1, 2)))]
    state = {
        "deductible_left": money(rng.choice([0, 250, 500, 1000])),
        "copay": money(rng.choice([25, 30, 40, 50])),
        "coinsurance_rate": Decimal(rng.choice(["0.10", "0.20", "0.30"])),
    }

    # Clean encounter: distinct services, never a comprehensive code with its components.
    chosen = rng.sample(SERVICES, rng.randint(3, 7))
    if FlagKind.UNBUNDLING in errors and not any(s.code in COMPONENTS for s in chosen):
        chosen[0] = SERVICE_BY_CODE[rng.choice(sorted(COMPONENTS))]
    raw: list[LineItem] = []
    for svc in chosen:
        raw.append(
            LineItem(
                line_id="",
                service_date=rng.choice(dates),
                code=svc.code,
                code_type=svc.code_type,
                description=svc.description,
                units=1,
                billed=_price(rng, svc),
            )
        )
    raw.sort(key=lambda li: (li.service_date, li.code))

    planted: list[PlantedError] = []

    # Errors that change which lines exist go in before adjudication.
    if FlagKind.UNBUNDLING in errors:
        panel = next(li for li in raw if li.code in COMPONENTS)
        comp = rng.choice(COMPONENTS[panel.code])
        raw.append(
            LineItem(
                line_id="",
                service_date=panel.service_date,
                code=comp.code,
                code_type=comp.code_type,
                description=comp.description,
                billed=_price(rng, comp),
            )
        )
    if FlagKind.DUPLICATE_CHARGE in errors:
        raw.append(rng.choice(raw).model_copy())
    raw.sort(key=lambda li: (li.service_date, li.code))
    raw = _relabel(raw)

    eob_lines = [_adjudicate(rng, li, state) for li in raw]
    bill_lines = [_bill_line(li) for li in eob_lines]

    if FlagKind.UNBUNDLING in errors:
        # Cite only the panel that got a component added and that component.
        keys = [(panel.service_date, panel.code), (panel.service_date, comp.code)]
        ids = [next(li.line_id for li in raw if (li.service_date, li.code) == k) for k in keys]
        planted.append(PlantedError(FlagKind.UNBUNDLING, DocumentKind.BILL, ids))
    if FlagKind.DUPLICATE_CHARGE in errors:
        seen: dict[tuple, str] = {}
        for li in raw:
            key = (li.service_date, li.code, li.billed)
            if key in seen:
                planted.append(
                    PlantedError(
                        FlagKind.DUPLICATE_CHARGE, DocumentKind.BILL, [seen[key], li.line_id]
                    )
                )
                break
            seen[key] = li.line_id

    # Errors inside a single EOB line, each on a different line so they do not overwrite
    # each other. Totals are recomputed from lines afterwards, so only the planted
    # relation is broken. The bill is built from the correct figures (correct_lines):
    # it reflects what was actually adjudicated, the EOB has the printing error.
    correct_lines = list(eob_lines)
    free = list(range(len(eob_lines)))
    rng.shuffle(free)
    if FlagKind.ALLOWED_EXCEEDS_BILLED in errors:
        i = free.pop()
        li = eob_lines[i]
        allowed = li.billed + _cents(rng.randint(1000, 10000))
        eob_lines[i] = correct_lines[i] = li.model_copy(
            update={
                "allowed": allowed,
                "adjustment": li.billed - allowed,
                "plan_paid": allowed - li.patient_responsibility,
            }
        )
        planted.append(
            PlantedError(FlagKind.ALLOWED_EXCEEDS_BILLED, DocumentKind.EOB, [li.line_id])
        )
    if FlagKind.LINE_ARITHMETIC in errors:
        i = free.pop()
        li = eob_lines[i]
        delta = _cents(rng.randint(500, 5000))
        which = rng.choice(["plan_paid", "coinsurance", "adjustment"])
        eob_lines[i] = li.model_copy(update={which: getattr(li, which) + delta})
        planted.append(
            PlantedError(FlagKind.LINE_ARITHMETIC, DocumentKind.EOB, [li.line_id], which)
        )

    eob_tot = eob_totals(eob_lines)
    if FlagKind.TOTALS_MISMATCH in errors:
        delta = _cents(rng.randint(1000, 20000))
        field_name = rng.choice(["total_billed", "total_allowed", "total_plan_paid"])
        eob_tot = eob_tot.model_copy(update={field_name: getattr(eob_tot, field_name) + delta})
        planted.append(PlantedError(FlagKind.TOTALS_MISMATCH, DocumentKind.EOB, [], field_name))

    member = f"SYN{rng.randint(10**8, 10**9 - 1)}"
    patient = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    provider = rng.choice(PROVIDERS)
    payer = rng.choice(PAYERS)
    claim = f"CLM-{rng.randint(10**6, 10**7 - 1)}"
    stmt = max(dates) + timedelta(days=30)

    eob = Document(
        kind=DocumentKind.EOB,
        provider_name=provider,
        payer_name=payer,
        patient_name=patient,
        member_id=member,
        claim_number=claim,
        statement_date=stmt,
        line_items=eob_lines,
        totals=eob_tot,
    )
    correct_eob = eob.model_copy(update={"totals": eob_totals(correct_lines)})
    bill_tot = bill_totals(bill_lines, correct_eob)
    if FlagKind.BALANCE_BILLING in errors:
        # Provider ignores the contractual write-off on one line and bills the patient for it.
        li = eob_lines[free.pop()]
        bill_tot = bill_tot.model_copy(
            update={
                "total_adjustment": bill_tot.total_adjustment - li.adjustment,
                "amount_due": bill_tot.amount_due + li.adjustment,
            }
        )
        planted.append(PlantedError(FlagKind.BALANCE_BILLING, DocumentKind.EOB, [li.line_id]))

    bill = Document(
        kind=DocumentKind.BILL,
        provider_name=provider,
        payer_name=payer,
        patient_name=patient,
        account_number=f"ACCT-{rng.randint(10**5, 10**6 - 1)}",
        statement_date=stmt + timedelta(days=10),
        line_items=bill_lines,
        totals=bill_tot,
    )
    return Scenario(seed=seed, bill=bill, eob=eob, planted=planted)


def corpus(n_clean: int = 100, n_per_kind: int = 100, start_seed: int = 0) -> list[Scenario]:
    """Clean scenarios plus, for every error kind, scenarios with that one error planted."""
    out = [generate(start_seed + i) for i in range(n_clean)]
    seed = start_seed + n_clean
    for kind in PLANTABLE:
        for _ in range(n_per_kind):
            out.append(generate(seed, [kind]))
            seed += 1
    return out


def _fmt(v: Decimal | None) -> str:
    return "" if v is None else f"{v:,.2f}"


def render_text(doc: Document) -> str:
    """Plain-text rendering, used as pasted-text demo input and later for PDF rendering."""
    title = "PATIENT STATEMENT" if doc.kind == DocumentKind.BILL else "EXPLANATION OF BENEFITS"
    out = [title, "THIS IS A SYNTHETIC DOCUMENT FOR TESTING", ""]
    out.append(f"Provider: {doc.provider_name}")
    out.append(f"Insurance: {doc.payer_name}")
    out.append(f"Patient: {doc.patient_name}")
    if doc.member_id:
        out.append(f"Member ID: {doc.member_id}")
    if doc.account_number:
        out.append(f"Account: {doc.account_number}")
    if doc.claim_number:
        out.append(f"Claim: {doc.claim_number}")
    out.append(f"Statement date: {doc.statement_date}")
    out.append("")
    if doc.kind == DocumentKind.BILL:
        out.append(f"{'Date':<11} {'Code':<6} {'Description':<40} {'Charge':>10}")
        for li in doc.line_items:
            out.append(
                f"{li.service_date!s:<11} {li.code:<6} {li.description:<40} {_fmt(li.billed):>10}"
            )
        t = doc.totals
        out += [
            "",
            f"Total charges:            {_fmt(t.total_billed):>10}",
            f"Insurance adjustments:    {_fmt(t.total_adjustment):>10}",
            f"Insurance payments:       {_fmt(t.total_plan_paid):>10}",
            f"Amount due from you:      {_fmt(t.amount_due):>10}",
        ]
    else:
        cols = ["Billed", "Allowed", "Adjust", "Ded", "Copay", "Coins", "Plan paid", "You owe"]
        out.append(f"{'Date':<11} {'Code':<6} " + " ".join(f"{c:>10}" for c in cols))
        for li in doc.line_items:
            vals = [
                li.billed,
                li.allowed,
                li.adjustment,
                li.deductible,
                li.copay,
                li.coinsurance,
                li.plan_paid,
                li.patient_responsibility,
            ]
            out.append(
                f"{li.service_date!s:<11} {li.code:<6} " + " ".join(f"{_fmt(v):>10}" for v in vals)
            )
        t = doc.totals
        out += [
            "",
            f"Total billed:             {_fmt(t.total_billed):>10}",
            f"Total allowed:            {_fmt(t.total_allowed):>10}",
            f"Total plan paid:          {_fmt(t.total_plan_paid):>10}",
            f"Total you owe:            {_fmt(t.total_patient_responsibility):>10}",
        ]
    return "\n".join(out) + "\n"
