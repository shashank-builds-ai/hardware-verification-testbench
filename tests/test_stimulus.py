import random

import pytest

from hw_verify.stimulus import (
    ConstraintError,
    ConstraintSet,
    ModeSequencer,
    RandBool,
    RandChoice,
    RandInt,
    SequenceMode,
    weighted_choice,
)


def test_weighted_choice_respects_weights():
    rng = random.Random(1)
    draws = [weighted_choice(rng, [("a", 9), ("b", 1)]) for _ in range(2000)]
    assert draws.count("a") > 1600  # ~90% expected
    assert draws.count("b") > 50


def test_randint_corner_bias_hits_corners():
    rng = random.Random(2)
    var = RandInt(0, 255, corner_prob=0.9, corners=[0x7F, 0x80])
    draws = [var.draw(rng) for _ in range(500)]
    corners = {0, 1, 254, 255, 0x7F, 0x80}
    assert sum(1 for d in draws if d in corners) > 400
    assert all(0 <= d <= 255 for d in draws)
    # Without corner bias the full range is reachable.
    uniform = RandInt(10, 20)
    rng = random.Random(3)
    draws = [uniform.draw(rng) for _ in range(1000)]
    assert min(draws) == 10 and max(draws) == 20


def test_constraint_set_enforces_predicates():
    rng = random.Random(4)
    cs = ConstraintSet(
        variables={
            "op": RandChoice([("shift", 1), ("add", 1)]),
            "amount": RandInt(0, 255),
        },
        constraints=[lambda v: v["op"] != "shift" or v["amount"] <= 15],
    )
    for _ in range(300):
        txn = cs.randomize(rng)
        if txn["op"] == "shift":
            assert txn["amount"] <= 15
    assert cs.rejections > 0  # rejection sampling actually rejected some


def test_constraint_set_unsatisfiable_raises():
    cs = ConstraintSet(
        variables={"x": RandInt(0, 10)},
        constraints=[lambda v: v["x"] > 100],
        max_attempts=50,
    )
    with pytest.raises(ConstraintError):
        cs.randomize(random.Random(5))


def test_seeded_generators_are_deterministic():
    def stream(seed: int) -> list:
        rng = random.Random(seed)
        var = RandInt(0, 255, corner_prob=0.5)
        flag = RandBool(0.3)
        return [(var.draw(rng), flag.draw(rng)) for _ in range(100)]

    assert stream(42) == stream(42)
    assert stream(42) != stream(43)


def test_mode_sequencer_phases_and_weights():
    rng = random.Random(6)
    seq = ModeSequencer(
        rng,
        [SequenceMode("fill", weight=1, min_len=5, max_len=5),
         SequenceMode("drain", weight=1, min_len=5, max_len=5)],
    )
    modes = [seq.next_mode() for _ in range(50)]
    assert set(modes) == {"fill", "drain"}
    # Phases run in blocks of exactly 5.
    blocks = [modes[i:i + 5] for i in range(0, 50, 5)]
    assert all(len(set(block)) == 1 for block in blocks)
