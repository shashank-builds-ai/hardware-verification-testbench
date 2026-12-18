import pytest

from hw_verify.campaign import run_closure, run_full_campaign
from hw_verify.environments import make_env


@pytest.mark.parametrize("dut", ["fifo", "alu", "cache"])
def test_coverage_closes_on_clean_dut(dut):
    result = run_closure(dut, seed=42)
    assert result.closed, f"{dut} uncovered: {result.uncovered}"
    assert result.coverage_percent == 100.0
    assert result.mismatches == 0
    assert result.txns_to_closure is not None and result.txns_to_closure > 0
    # Coverage history is monotone non-decreasing.
    percents = [pct for _, pct in result.history]
    assert percents == sorted(percents)


def test_closure_is_deterministic_per_seed():
    first = run_closure("cache", seed=99)
    second = run_closure("cache", seed=99)
    assert first.txns_to_closure == second.txns_to_closure
    assert first.history == second.history
    env_a, env_b = make_env("fifo", seed=7), make_env("fifo", seed=7)
    env_a.run(500)
    env_b.run(500)
    assert env_a.coverage.covered_bins == env_b.coverage.covered_bins
    assert env_a.coverage.uncovered() == env_b.coverage.uncovered()
    assert env_a.scoreboard.checked == env_b.scoreboard.checked == 500


def test_full_campaign_report():
    report = run_full_campaign(seed=42)
    assert report.bugs_injected == 12
    assert report.bugs_caught == 12
    assert all(c.closed and c.mismatches == 0 for c in report.closures)
    text = report.to_text()
    assert "12/12 bugs caught" in text
    assert "100.00% coverage" in text
