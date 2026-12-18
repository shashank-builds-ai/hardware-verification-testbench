"""Verification campaigns: coverage closure and bug-injection sweeps.

Two campaign types, mirroring DV sign-off practice:

* **Closure campaign** -- run constrained-random transactions against a
  clean DUT until functional coverage reaches the target (default
  100%), recording how many transactions closure took. The clean run
  must also produce zero scoreboard mismatches (no false positives).
* **Bug campaign** -- inject each catalogued bug, one at a time, over
  several seeds, and record whether the scoreboard catches it and how
  many transactions detection took. Bugs caught / bugs injected is the
  environment's measured fault-detection rate.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Optional, Sequence

from .bugs import Bug, bugs_for
from .environments import CacheEnv, make_env


@dataclass
class ClosureResult:
    dut: str
    seed: int
    target_percent: float
    closed: bool
    txns_to_closure: Optional[int]  # None if the cap was hit first
    total_txns: int
    coverage_percent: float
    covered_bins: int
    total_bins: int
    mismatches: int
    uncovered: list[str] = field(default_factory=list)
    # (txns, coverage %) checkpoints on the way to closure.
    history: list[tuple[int, float]] = field(default_factory=list)


@dataclass
class BugResult:
    bug: Bug
    detected: bool
    seeds_tried: int
    seeds_detected: int
    median_txns_to_detect: Optional[float]
    max_txns_per_seed: int


@dataclass
class CampaignReport:
    seed: int
    closures: list[ClosureResult]
    bug_results: list[BugResult]

    @property
    def bugs_caught(self) -> int:
        return sum(1 for r in self.bug_results if r.detected)

    @property
    def bugs_injected(self) -> int:
        return len(self.bug_results)

    def to_text(self) -> str:
        lines = [f"Verification campaign (seed {self.seed})", ""]
        lines.append("Coverage closure (clean DUTs):")
        for c in self.closures:
            status = (
                f"closed in {c.txns_to_closure} transactions"
                if c.closed
                else f"NOT closed after {c.total_txns} transactions"
            )
            lines.append(
                f"  {c.dut:6s} {c.coverage_percent:6.2f}% coverage "
                f"({c.covered_bins}/{c.total_bins} bins), {status}, "
                f"{c.mismatches} mismatches"
            )
            if c.uncovered:
                lines.append(f"         uncovered: {', '.join(c.uncovered)}")
        lines.append("")
        lines.append(
            f"Bug injection: {self.bugs_caught}/{self.bugs_injected} bugs caught"
        )
        for r in self.bug_results:
            if r.detected:
                lines.append(
                    f"  CAUGHT  {r.bug.name:32s} "
                    f"({r.seeds_detected}/{r.seeds_tried} seeds, "
                    f"median {r.median_txns_to_detect:.0f} txns to detect)"
                )
            else:
                lines.append(
                    f"  MISSED  {r.bug.name:32s} "
                    f"(0/{r.seeds_tried} seeds within {r.max_txns_per_seed} txns)"
                )
        return "\n".join(lines)


def run_closure(
    dut: str,
    seed: int = 42,
    target_percent: float = 100.0,
    max_txns: int = 200_000,
    batch: int = 50,
) -> ClosureResult:
    """Run a clean DUT until coverage closes or ``max_txns`` is reached."""
    env = make_env(dut, seed=seed)
    history: list[tuple[int, float]] = [(0, env.coverage_percent)]
    txns_to_closure: Optional[int] = None
    while env.txns < max_txns:
        env.run(min(batch, max_txns - env.txns))
        history.append((env.txns, env.coverage_percent))
        if env.coverage.is_closed(target_percent):
            txns_to_closure = env.txns
            break
    return ClosureResult(
        dut=dut,
        seed=seed,
        target_percent=target_percent,
        closed=txns_to_closure is not None,
        txns_to_closure=txns_to_closure,
        total_txns=env.txns,
        coverage_percent=env.coverage_percent,
        covered_bins=env.coverage.covered_bins,
        total_bins=env.coverage.total_bins,
        mismatches=env.scoreboard.mismatch_count,
        uncovered=env.coverage.uncovered(),
        history=history,
    )


def run_bug(
    bug: Bug,
    seeds: Sequence[int] = (42, 43, 44, 45, 46),
    max_txns: int = 5_000,
) -> BugResult:
    """Inject one bug across several seeds; measure detection latency."""
    detection_txns: list[int] = []
    for seed in seeds:
        env = make_env(bug.dut, seed=seed, bug=bug.name)
        detected_at: Optional[int] = None
        for _ in range(max_txns):
            env.step()
            if env.scoreboard.mismatch_count > 0:
                detected_at = env.scoreboard.first_mismatch_txn
                assert detected_at is not None
                detected_at += 1  # transactions run up to and including it
                break
        if detected_at is None and isinstance(env, CacheEnv):
            # Lost dirty data may only surface at flush time.
            if env.final_memory_check() > 0:
                detected_at = env.txns
        if detected_at is not None:
            detection_txns.append(detected_at)
    return BugResult(
        bug=bug,
        detected=len(detection_txns) == len(seeds),
        seeds_tried=len(seeds),
        seeds_detected=len(detection_txns),
        median_txns_to_detect=(
            statistics.median(detection_txns) if detection_txns else None
        ),
        max_txns_per_seed=max_txns,
    )


def run_bug_campaign(
    duts: Sequence[str] = ("fifo", "alu", "cache"),
    seeds: Sequence[int] = (42, 43, 44, 45, 46),
    max_txns: int = 5_000,
) -> list[BugResult]:
    results: list[BugResult] = []
    for dut in duts:
        for bug in bugs_for(dut):
            results.append(run_bug(bug, seeds=seeds, max_txns=max_txns))
    return results


def run_full_campaign(seed: int = 42) -> CampaignReport:
    """Closure for all three DUTs plus the full bug-injection sweep."""
    closures = [run_closure(dut, seed=seed) for dut in ("fifo", "alu", "cache")]
    bug_results = run_bug_campaign(seeds=(seed, seed + 1, seed + 2, seed + 3, seed + 4))
    return CampaignReport(seed=seed, closures=closures, bug_results=bug_results)
