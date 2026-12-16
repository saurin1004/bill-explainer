"""Score the deterministic checks against planted errors in the synthetic corpus."""

from __future__ import annotations

from dataclasses import dataclass, field

from .checks import run_checks
from .flags import Flag, FlagKind
from .synthetic import PlantedError, Scenario, corpus


def detected(planted: PlantedError, flags: list[Flag]) -> bool:
    """A planted error counts as caught if a flag of the same kind cites all its lines."""
    for f in flags:
        if f.kind != planted.kind:
            continue
        if set(planted.line_ids) <= f.cited_lines(planted.document):
            return True
    return False


@dataclass
class KindScore:
    planted: int = 0
    caught: int = 0
    extra_flags: int = 0  # flags of other kinds on these scenarios

    @property
    def recall(self) -> float:
        return self.caught / self.planted if self.planted else 0.0


@dataclass
class Report:
    clean_scenarios: int = 0
    clean_with_flags: int = 0
    by_kind: dict[FlagKind, KindScore] = field(default_factory=dict)

    @property
    def planted(self) -> int:
        return sum(s.planted for s in self.by_kind.values())

    @property
    def caught(self) -> int:
        return sum(s.caught for s in self.by_kind.values())


def evaluate(scenarios: list[Scenario]) -> Report:
    report = Report()
    for sc in scenarios:
        flags = run_checks(bill=sc.bill, eob=sc.eob)
        if not sc.planted:
            report.clean_scenarios += 1
            report.clean_with_flags += bool(flags)
            continue
        kinds = {p.kind for p in sc.planted}
        for p in sc.planted:
            score = report.by_kind.setdefault(p.kind, KindScore())
            score.planted += 1
            score.caught += detected(p, flags)
            score.extra_flags += sum(f.kind not in kinds for f in flags)
    return report


def format_report(report: Report) -> str:
    lines = [f"{'error kind':<24} {'planted':>8} {'caught':>8} {'recall':>8} {'other flags':>12}"]
    for kind in FlagKind:
        s = report.by_kind.get(kind)
        if s is None:
            continue
        lines.append(
            f"{kind:<24} {s.planted:>8} {s.caught:>8} {s.recall:>8.1%} {s.extra_flags:>12}"
        )
    lines.append(
        f"{'all':<24} {report.planted:>8} {report.caught:>8} "
        f"{report.caught / max(report.planted, 1):>8.1%}"
    )
    lines.append(
        f"clean pairs with any flag: {report.clean_with_flags} of {report.clean_scenarios}"
    )
    return "\n".join(lines)


def main(n_clean: int = 200, n_per_kind: int = 200) -> str:
    return format_report(evaluate(corpus(n_clean=n_clean, n_per_kind=n_per_kind)))
