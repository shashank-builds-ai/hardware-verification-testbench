import pytest

from hw_verify.coverage import CoverageGroup, Coverpoint, Cross, IllegalBinHit


def make_group() -> CoverageGroup:
    group = CoverageGroup("demo")
    group.add_coverpoint(
        Coverpoint("op", {"read": lambda v: v == "read", "write": lambda v: v == "write"})
    )
    group.add_coverpoint(
        Coverpoint("result", {"hit": lambda v: v == "hit", "miss": lambda v: v == "miss"})
    )
    group.add_cross("op_x_result", ["op", "result"])
    return group


def test_coverpoint_bins_and_percent():
    cp = Coverpoint("level", {"low": lambda v: v < 4, "high": lambda v: v >= 4})
    assert cp.sample(1) == "low"
    assert cp.coverage_percent() == 50.0
    assert cp.uncovered() == ["high"]
    cp.sample(9)
    cp.sample(9)
    assert cp.coverage_percent() == 100.0
    assert cp.hits == {"low": 1, "high": 2}
    # A value matching no bin is counted as unbinned, not covered.
    narrow = Coverpoint("op", {"read": lambda v: v == "read"})
    assert narrow.sample("write") is None
    assert narrow.unbinned == 1 and narrow.coverage_percent() == 0.0


def test_illegal_bin_raises():
    cp = Coverpoint(
        "state",
        {"idle": lambda v: v == 0, "busy": lambda v: v == 1},
        illegal=lambda v: v not in (0, 1),
    )
    cp.sample(1)
    with pytest.raises(IllegalBinHit):
        cp.sample(7)


def test_cross_records_combinations():
    group = make_group()
    group.sample(op="read", result="hit")
    group.sample(op="read", result="hit")
    cross = group.crosses["op_x_result"]
    assert cross.total_bins == 4
    assert cross.covered_bins == 1
    assert cross.hits[("read", "hit")] == 2
    assert ("write", "miss") in cross.uncovered()


def test_cross_ignore_bins_shrink_space():
    group = CoverageGroup("g")
    group.add_coverpoint(
        Coverpoint("op", {"and": lambda v: v == "and", "add": lambda v: v == "add"})
    )
    group.add_coverpoint(
        Coverpoint("carry", {"clear": lambda v: not v, "set": lambda v: bool(v)})
    )
    cross = group.add_cross("op_x_carry", ["op", "carry"], ignore=[("and", "set")])
    assert cross.total_bins == 3
    group.sample(op="and", carry=False)
    group.sample(op="add", carry=True)
    group.sample(op="add", carry=False)
    assert cross.coverage_percent() == 100.0


def test_cross_rejects_unknown_ignore_combo():
    a = Coverpoint("a", {"x": lambda v: True})
    b = Coverpoint("b", {"y": lambda v: True})
    with pytest.raises(ValueError):
        Cross("bad", [a, b], ignore=[("x", "nope")])


def test_group_closure_and_report():
    group = make_group()
    assert not group.is_closed()
    for op in ("read", "write"):
        for result in ("hit", "miss"):
            group.sample(op=op, result=result)
    assert group.is_closed()
    assert group.coverage_percent() == 100.0
    assert group.uncovered() == []
    report = group.report()
    assert "100.0%" in report and "op_x_result" in report


def test_group_sample_requires_all_coverpoints():
    group = make_group()
    with pytest.raises(ValueError):
        group.sample(op="read")
