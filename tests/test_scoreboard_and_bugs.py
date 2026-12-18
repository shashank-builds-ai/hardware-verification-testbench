import pytest

from hw_verify.bugs import BUGS
from hw_verify.campaign import run_bug
from hw_verify.dut import FifoOutputs
from hw_verify.environments import make_env
from hw_verify.scoreboard import Scoreboard


def _outputs(**overrides) -> FifoOutputs:
    base = dict(
        read_data=0, count=0, full=False, empty=True,
        almost_full=False, almost_empty=True, overflow=False, underflow=False,
    )
    base.update(overrides)
    return FifoOutputs(**base)


def test_scoreboard_records_field_level_mismatch():
    board = Scoreboard()
    assert board.check(0, "idle", _outputs(), _outputs())
    assert not board.check(1, "wr=1", _outputs(count=1, empty=False), _outputs())
    assert board.checked == 2
    assert board.first_mismatch_txn == 1
    fields = {m.field for m in board.mismatches}
    assert fields == {"count", "empty"}
    assert "FAIL" in board.summary()


def test_scoreboard_pass_summary():
    board = Scoreboard(name="fifo-scoreboard")
    board.check(0, "idle", _outputs(), _outputs())
    assert board.passed
    assert "PASS" in board.summary()


@pytest.mark.parametrize("dut", ["fifo", "alu", "cache"])
def test_clean_env_no_false_positives(dut):
    env = make_env(dut, seed=123)
    env.run(3000)
    if dut == "cache":
        assert env.final_memory_check() == 0
    assert env.scoreboard.mismatch_count == 0
    assert env.scoreboard.passed


@pytest.mark.parametrize("bug_name", sorted(BUGS))
def test_every_injected_bug_is_caught(bug_name):
    result = run_bug(BUGS[bug_name], seeds=(42, 43), max_txns=5000)
    assert result.detected, f"{bug_name} escaped detection"
    assert result.median_txns_to_detect is not None
    assert result.median_txns_to_detect <= 5000
