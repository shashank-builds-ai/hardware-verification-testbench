"""Run the full verification campaign: coverage closure + bug injection.

Usage:  python examples/run_campaign.py [seed]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hw_verify import run_full_campaign  # noqa: E402


def main() -> int:
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 42
    report = run_full_campaign(seed=seed)
    print(report.to_text())
    ok = all(c.closed and c.mismatches == 0 for c in report.closures)
    return 0 if ok and report.bugs_caught == report.bugs_injected else 1


if __name__ == "__main__":
    raise SystemExit(main())
