"""Multi-seed regression aggregation + sign-off gate tests."""

import json

import pytest

from hw_verify import evaluate_signoff, run_regression


def test_regression_aggregates_closure_across_seeds():
    report = run_regression(duts=("fifo", "cache"), seeds=(42, 43, 44))
    assert report.total_runs == 6
    assert report.total_mismatches == 0
    for name in ("fifo", "cache"):
        entry = report.dut(name)
        assert entry.seeds == (42, 43, 44)
        assert entry.closure_rate == 1.0
        assert entry.worst_coverage_percent == 100.0
        assert entry.persistent_holes == ()
        assert entry.median_txns_to_closure is not None
        assert entry.worst_txns_to_closure >= entry.median_txns_to_closure
    with pytest.raises(KeyError):
        report.dut("alu")


def test_signoff_passes_clean_regression_and_renders():
    report = run_regression(duts=("fifo",), seeds=(42, 43))
    result = evaluate_signoff(report, require_all_bugs_caught=False)
    assert result.passed and result.failures == ()
    assert "SIGN-OFF PASS" in result.summary()
    md = report.to_markdown()
    assert "| fifo | 100% (2/2) |" in md
    assert "Simulated DUTs" in md
    data = json.loads(report.to_json())
    assert data["simulated_duts"] is True
    assert data["duts"]["fifo"]["closure_rate"] == 1.0
    assert data["bugs"] == {"caught": 0, "injected": 0, "missed": []}


def test_short_budget_exposes_persistent_holes_and_fails_signoff():
    # 50 transactions cannot fill a depth-8 FIFO to every occupancy bin;
    # the same holes recur on both seeds, which is the diagnostic signal.
    report = run_regression(duts=("fifo",), seeds=(42, 43), max_txns=50)
    entry = report.dut("fifo")
    assert entry.closure_rate == 0.0
    assert entry.median_txns_to_closure is None
    assert "occupancy_after.full" in entry.persistent_holes
    assert all(
        entry.hole_counts[name] == 2 for name in entry.persistent_holes
    )
    result = evaluate_signoff(report, require_all_bugs_caught=False)
    assert not result.passed
    assert any("closure rate" in f for f in result.failures)
    assert any("persistent coverage holes" in f for f in result.failures)
    # Relaxing the closure gate alone still leaves the hole failure...
    relaxed = evaluate_signoff(
        report, min_closure_rate=0.0, require_all_bugs_caught=False
    )
    assert not relaxed.passed
    # ...but at a sub-100% target the uncovered remainder is accepted.
    partial = run_regression(
        duts=("fifo",), seeds=(42,), target_percent=50.0, max_txns=50
    )
    assert evaluate_signoff(
        partial, require_all_bugs_caught=False
    ).passed


def test_bug_gate_requires_evidence_and_passes_when_collected():
    closure_only = run_regression(duts=("fifo",), seeds=(42,))
    missing = evaluate_signoff(closure_only)  # bugs required by default
    assert not missing.passed
    assert any("include_bugs" in f for f in missing.failures)

    with_bugs = run_regression(
        duts=("fifo",), seeds=(42, 43), include_bugs=True
    )
    assert len(with_bugs.bug_results) == 4  # fifo bug catalog
    assert with_bugs.bugs_caught == 4
    assert evaluate_signoff(with_bugs).passed
    assert "4/4 caught" in with_bugs.to_markdown()


def test_regression_input_validation_and_dedup():
    with pytest.raises(ValueError, match="at least one DUT"):
        run_regression(duts=(), seeds=(42,))
    with pytest.raises(ValueError, match="at least one seed"):
        run_regression(duts=("fifo",), seeds=())
    with pytest.raises(ValueError, match="target_percent"):
        run_regression(duts=("fifo",), seeds=(42,), target_percent=101)
    with pytest.raises(ValueError, match="unknown DUT"):
        run_regression(duts=("tpu",), seeds=(42,))
    deduped = run_regression(duts=("fifo", "fifo"), seeds=(42, 42))
    assert deduped.total_runs == 1
    report = run_regression(duts=("fifo",), seeds=(42,))
    with pytest.raises(ValueError, match="min_closure_rate"):
        evaluate_signoff(report, min_closure_rate=1.5)
    with pytest.raises(ValueError, match="max_mismatches"):
        evaluate_signoff(report, max_mismatches=-1)


def test_regression_is_deterministic_per_seed_set():
    first = run_regression(duts=("cache",), seeds=(7, 8))
    second = run_regression(duts=("cache",), seeds=(7, 8))
    assert first.to_dict() == second.to_dict()
