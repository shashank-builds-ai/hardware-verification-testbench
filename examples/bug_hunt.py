"""Inject one bug and watch the scoreboard catch it, transaction by transaction.

Usage:  python examples/bug_hunt.py [bug_name] [seed]
Default: cache_no_dirty_writeback, seed 42.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hw_verify import BUGS, make_env  # noqa: E402


def main() -> int:
    bug_name = sys.argv[1] if len(sys.argv) > 1 else "cache_no_dirty_writeback"
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 42
    bug = BUGS[bug_name]
    print(f"Injecting {bug.name} into the {bug.dut} DUT (seed {seed})")
    print(f"  defect: {bug.description}")

    env = make_env(bug.dut, seed=seed, bug=bug.name)
    for _ in range(5000):
        if not env.step():
            break
    print(f"\n{env.scoreboard.summary()}")
    for mismatch in env.scoreboard.mismatches[:5]:
        print(f"  {mismatch}")
    print(f"\nCoverage at detection: {env.coverage_percent:.1f}% "
          f"({env.coverage.covered_bins}/{env.coverage.total_bins} bins) "
          f"after {env.txns} transactions")
    return 0 if env.scoreboard.mismatch_count else 1


if __name__ == "__main__":
    raise SystemExit(main())
