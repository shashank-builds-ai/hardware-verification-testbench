"""Command-line entry point: run a verification campaign and print it."""

from __future__ import annotations

import argparse
import sys

from .campaign import run_bug_campaign, run_closure, run_full_campaign


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hw-verify",
        description=(
            "Constrained-random verification campaigns against simulated "
            "FIFO / ALU / cache-controller DUTs: coverage closure on clean "
            "DUTs plus a seeded bug-injection sweep."
        ),
    )
    parser.add_argument("--seed", type=int, default=42, help="base RNG seed (default 42)")
    parser.add_argument(
        "--dut",
        choices=["fifo", "alu", "cache", "all"],
        default="all",
        help="restrict the campaign to one DUT (default all)",
    )
    parser.add_argument(
        "--closure-only",
        action="store_true",
        help="skip the bug-injection sweep",
    )
    parser.add_argument(
        "--bugs-only",
        action="store_true",
        help="skip coverage closure, run only bug injection",
    )
    args = parser.parse_args(argv)

    duts = ["fifo", "alu", "cache"] if args.dut == "all" else [args.dut]

    if not args.bugs_only and not args.closure_only and args.dut == "all":
        report = run_full_campaign(seed=args.seed)
        print(report.to_text())
        ok = all(c.closed and c.mismatches == 0 for c in report.closures) and (
            report.bugs_caught == report.bugs_injected
        )
        return 0 if ok else 1

    ok = True
    if not args.bugs_only:
        print(f"Coverage closure (seed {args.seed}):")
        for dut in duts:
            result = run_closure(dut, seed=args.seed)
            status = (
                f"closed in {result.txns_to_closure} transactions"
                if result.closed
                else f"NOT closed after {result.total_txns} transactions"
            )
            print(
                f"  {dut:6s} {result.coverage_percent:6.2f}% coverage "
                f"({result.covered_bins}/{result.total_bins} bins), {status}, "
                f"{result.mismatches} mismatches"
            )
            ok = ok and result.closed and result.mismatches == 0
    if not args.closure_only:
        seeds = tuple(args.seed + i for i in range(5))
        results = run_bug_campaign(duts=duts, seeds=seeds)
        caught = sum(1 for r in results if r.detected)
        print(f"\nBug injection: {caught}/{len(results)} bugs caught")
        for r in results:
            if r.detected:
                print(
                    f"  CAUGHT  {r.bug.name:32s} "
                    f"({r.seeds_detected}/{r.seeds_tried} seeds, "
                    f"median {r.median_txns_to_detect:.0f} txns to detect)"
                )
            else:
                print(f"  MISSED  {r.bug.name:32s} (0/{r.seeds_tried} seeds)")
        ok = ok and caught == len(results)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
