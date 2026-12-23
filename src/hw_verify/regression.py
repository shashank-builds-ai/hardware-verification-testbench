"""Multi-seed regression: aggregate closure runs into a sign-off decision.

A single seed closing coverage proves little -- DV sign-off runs a
*regression*: the same test across many seeds, then asks whether
closure is reliable, how long it typically takes, and which coverage
bins are *persistent holes* (uncovered on every seed, i.e. probably
unreachable or missing stimulus, vs. merely unlucky on one seed).

:func:`run_regression` runs :func:`~hw_verify.campaign.run_closure`
for each (DUT, seed) pair -- optionally plus the bug-injection sweep --
and aggregates per DUT: closure rate, median/worst transactions to
closure, total mismatches, and hole analysis.  :func:`evaluate_signoff`
then applies explicit gates (closure rate, mismatch budget, bug
detection) and returns every failure reason, so a red regression says
*why* in one place.  Reports render as dict/JSON (CI artifacts) or
Markdown (review docs).  DUTs remain simulated Python models; a green
sign-off here is methodology evidence, not silicon sign-off.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from .campaign import BugResult, ClosureResult, run_bug_campaign, run_closure


@dataclass(frozen=True)
class DutRegression:
    """Aggregated closure results for one DUT across seeds."""

    dut: str
    runs: tuple[ClosureResult, ...]

    @property
    def seeds(self) -> tuple[int, ...]:
        return tuple(r.seed for r in self.runs)

    @property
    def closure_rate(self) -> float:
        return (
            sum(1 for r in self.runs if r.closed) / len(self.runs)
            if self.runs else 0.0
        )

    @property
    def median_txns_to_closure(self) -> Optional[float]:
        closed = [r.txns_to_closure for r in self.runs if r.txns_to_closure]
        return statistics.median(closed) if closed else None

    @property
    def worst_txns_to_closure(self) -> Optional[int]:
        closed = [r.txns_to_closure for r in self.runs if r.txns_to_closure]
        return max(closed) if closed else None

    @property
    def worst_coverage_percent(self) -> float:
        return min((r.coverage_percent for r in self.runs), default=0.0)

    @property
    def total_mismatches(self) -> int:
        return sum(r.mismatches for r in self.runs)

    @property
    def hole_counts(self) -> dict[str, int]:
        """Uncovered bin -> number of seeds that missed it (worst first)."""
        counter: Counter = Counter()
        for run in self.runs:
            counter.update(set(run.uncovered))
        return dict(sorted(counter.items(), key=lambda kv: (-kv[1], kv[0])))

    @property
    def persistent_holes(self) -> tuple[str, ...]:
        """Bins uncovered on *every* seed: suspect unreachable/missing stimulus."""
        return tuple(
            name for name, count in self.hole_counts.items()
            if count == len(self.runs) and self.runs
        )


@dataclass(frozen=True)
class RegressionReport:
    duts: tuple[DutRegression, ...]
    seeds: tuple[int, ...]
    target_percent: float
    bug_results: tuple[BugResult, ...] = ()

    @property
    def total_runs(self) -> int:
        return sum(len(d.runs) for d in self.duts)

    @property
    def total_mismatches(self) -> int:
        return sum(d.total_mismatches for d in self.duts)

    @property
    def bugs_caught(self) -> int:
        return sum(1 for r in self.bug_results if r.detected)

    def dut(self, name: str) -> DutRegression:
        for entry in self.duts:
            if entry.dut == name:
                return entry
        raise KeyError(f"no regression results for DUT {name!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "simulated_duts": True,
            "seeds": list(self.seeds),
            "target_percent": self.target_percent,
            "total_runs": self.total_runs,
            "total_mismatches": self.total_mismatches,
            "duts": {
                d.dut: {
                    "closure_rate": d.closure_rate,
                    "median_txns_to_closure": d.median_txns_to_closure,
                    "worst_txns_to_closure": d.worst_txns_to_closure,
                    "worst_coverage_percent": d.worst_coverage_percent,
                    "total_mismatches": d.total_mismatches,
                    "persistent_holes": list(d.persistent_holes),
                    "hole_counts": d.hole_counts,
                    "runs": [
                        {
                            "seed": r.seed,
                            "closed": r.closed,
                            "txns_to_closure": r.txns_to_closure,
                            "coverage_percent": r.coverage_percent,
                            "mismatches": r.mismatches,
                            "uncovered": list(r.uncovered),
                        }
                        for r in d.runs
                    ],
                }
                for d in self.duts
            },
            "bugs": {
                "caught": self.bugs_caught,
                "injected": len(self.bug_results),
                "missed": [r.bug.name for r in self.bug_results if not r.detected],
            },
        }

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    def to_markdown(self) -> str:
        lines = [
            "# Verification regression report",
            "",
            "> Simulated DUTs (Python models), seeded constrained-random "
            "stimulus; not silicon sign-off.",
            "",
            f"Seeds: {', '.join(str(s) for s in self.seeds)} · "
            f"coverage target {self.target_percent:.1f}% · "
            f"{self.total_runs} closure runs · "
            f"{self.total_mismatches} total mismatches",
            "",
            "| DUT | Closure rate | Median txns | Worst txns | "
            "Worst coverage | Mismatches | Persistent holes |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
        for d in self.duts:
            median = (
                f"{d.median_txns_to_closure:.0f}"
                if d.median_txns_to_closure is not None else "—"
            )
            worst = (
                str(d.worst_txns_to_closure)
                if d.worst_txns_to_closure is not None else "—"
            )
            holes = ", ".join(d.persistent_holes) or "none"
            lines.append(
                f"| {d.dut} | {d.closure_rate:.0%} "
                f"({sum(1 for r in d.runs if r.closed)}/{len(d.runs)}) | "
                f"{median} | {worst} | {d.worst_coverage_percent:.2f}% | "
                f"{d.total_mismatches} | {holes} |"
            )
        if self.bug_results:
            missed = [r.bug.name for r in self.bug_results if not r.detected]
            lines += [
                "",
                f"Bug injection: **{self.bugs_caught}/"
                f"{len(self.bug_results)} caught**"
                + (f"; missed: {', '.join(missed)}" if missed else ""),
            ]
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class SignoffResult:
    passed: bool
    failures: tuple[str, ...]

    def summary(self) -> str:
        if self.passed:
            return "SIGN-OFF PASS: all regression gates met"
        return "SIGN-OFF FAIL:\n" + "\n".join(f"  - {f}" for f in self.failures)


def run_regression(
    duts: Sequence[str] = ("fifo", "alu", "cache"),
    seeds: Sequence[int] = (42, 43, 44),
    *,
    target_percent: float = 100.0,
    max_txns: int = 200_000,
    include_bugs: bool = False,
    bug_max_txns: int = 5_000,
) -> RegressionReport:
    """Run closure for every (DUT, seed); optionally add the bug sweep.

    Duplicate DUTs/seeds are collapsed (first occurrence wins) so a
    config typo cannot double-count a run.  Unknown DUT names raise
    ``ValueError`` from the environment factory.
    """
    unique_duts = tuple(dict.fromkeys(duts))
    unique_seeds = tuple(dict.fromkeys(seeds))
    if not unique_duts:
        raise ValueError("regression needs at least one DUT")
    if not unique_seeds:
        raise ValueError("regression needs at least one seed")
    if not 0.0 < target_percent <= 100.0:
        raise ValueError(f"target_percent must be in (0, 100], got {target_percent}")
    if max_txns <= 0:
        raise ValueError("max_txns must be positive")
    aggregated = tuple(
        DutRegression(
            dut=dut,
            runs=tuple(
                run_closure(
                    dut, seed=seed,
                    target_percent=target_percent, max_txns=max_txns,
                )
                for seed in unique_seeds
            ),
        )
        for dut in unique_duts
    )
    bug_results: tuple[BugResult, ...] = ()
    if include_bugs:
        bug_results = tuple(
            run_bug_campaign(
                duts=unique_duts, seeds=unique_seeds, max_txns=bug_max_txns
            )
        )
    return RegressionReport(
        duts=aggregated,
        seeds=unique_seeds,
        target_percent=target_percent,
        bug_results=bug_results,
    )


def evaluate_signoff(
    report: RegressionReport,
    *,
    min_closure_rate: float = 1.0,
    max_mismatches: int = 0,
    require_all_bugs_caught: bool = True,
) -> SignoffResult:
    """Apply sign-off gates to a regression report, listing every failure.

    The bug gate only applies when the regression actually ran the bug
    sweep; requiring bugs from a closure-only regression is itself a
    failure (the evidence was never collected), not a silent pass.
    """
    if not 0.0 <= min_closure_rate <= 1.0:
        raise ValueError("min_closure_rate must be in [0, 1]")
    if max_mismatches < 0:
        raise ValueError("max_mismatches must be >= 0")
    failures: list[str] = []
    for entry in report.duts:
        if entry.closure_rate < min_closure_rate:
            unclosed = [r.seed for r in entry.runs if not r.closed]
            failures.append(
                f"{entry.dut}: closure rate {entry.closure_rate:.0%} "
                f"< required {min_closure_rate:.0%} "
                f"(unclosed seeds: {unclosed})"
            )
        # Holes only gate at a 100% target: below it, uncovered bins are
        # the accepted remainder, not a defect.
        if report.target_percent >= 100.0 and entry.persistent_holes:
            failures.append(
                f"{entry.dut}: persistent coverage holes on every seed: "
                f"{', '.join(entry.persistent_holes)}"
            )
    if report.total_mismatches > max_mismatches:
        failures.append(
            f"scoreboard mismatches {report.total_mismatches} "
            f"> budget {max_mismatches} (clean DUTs must not mismatch)"
        )
    if require_all_bugs_caught:
        if not report.bug_results:
            failures.append(
                "bug-injection evidence required but regression ran "
                "without include_bugs=True"
            )
        elif report.bugs_caught < len(report.bug_results):
            missed = [r.bug.name for r in report.bug_results if not r.detected]
            failures.append(
                f"bugs caught {report.bugs_caught}/{len(report.bug_results)}; "
                f"missed: {', '.join(missed)}"
            )
    return SignoffResult(passed=not failures, failures=tuple(failures))
