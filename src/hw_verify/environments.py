"""Verification environments: stimulus + DUT + reference + scoreboard + coverage.

One environment per DUT, UVM-style: a constrained-random sequence
generator drives transactions into both the DUT and its reference
model, the scoreboard compares outputs field by field, and the
coverage group samples the transaction. Everything is seeded, so a
run replays exactly from its seed.
"""

from __future__ import annotations

import random
from typing import Optional

from .coverage import CoverageGroup, Coverpoint
from .dut import ALU, AluOp, CacheController, SyncFIFO
from .reference import AluReference, CacheReference, FifoReference
from .scoreboard import Mismatch, Scoreboard
from .stimulus import (
    ConstraintSet,
    ModeSequencer,
    RandBool,
    RandChoice,
    RandInt,
    SequenceMode,
)


class Environment:
    """Base class: transaction counting, run loop, shared reporting."""

    dut_name = "dut"

    def __init__(self, seed: int, bug: Optional[str] = None) -> None:
        self.seed = seed
        self.bug = bug
        self.rng = random.Random(seed)
        self.scoreboard = Scoreboard(name=f"{self.dut_name}-scoreboard")
        self.coverage: CoverageGroup  # set by subclass
        self.txns = 0

    def step(self) -> bool:
        """Generate and check one transaction. Returns True iff it matched."""
        raise NotImplementedError

    def run(self, n: int) -> int:
        """Run ``n`` transactions; return the number that mismatched."""
        mismatched = 0
        for _ in range(n):
            if not self.step():
                mismatched += 1
        return mismatched

    @property
    def coverage_percent(self) -> float:
        return self.coverage.coverage_percent()


# --------------------------------------------------------------------------
# FIFO environment
# --------------------------------------------------------------------------

_FIFO_MODES = [
    SequenceMode("random", weight=4),
    SequenceMode("fill", weight=2),
    SequenceMode("drain", weight=2),
    SequenceMode("simultaneous", weight=2),
]
# (p_write, p_read) per sequence mode.
_FIFO_MODE_PROBS = {
    "random": (0.5, 0.5),
    "fill": (0.92, 0.05),
    "drain": (0.05, 0.92),
    "simultaneous": (0.85, 0.85),
}


def _fifo_coverage(depth: int) -> CoverageGroup:
    group = CoverageGroup("fifo")
    group.add_coverpoint(
        Coverpoint(
            "op",
            {
                "write_only": lambda v: v == "write_only",
                "read_only": lambda v: v == "read_only",
                "read_write": lambda v: v == "read_write",
                "idle": lambda v: v == "idle",
            },
        )
    )
    group.add_coverpoint(
        Coverpoint(
            "occupancy_after",
            {
                "empty": lambda v: v == 0,
                "one": lambda v: v == 1,
                "low": lambda v: 2 <= v < depth // 2,
                "half": lambda v: v == depth // 2,
                "high": lambda v: depth // 2 < v < depth - 1,
                "almost_full": lambda v: v == depth - 1,
                "full": lambda v: v == depth,
            },
        )
    )
    group.add_coverpoint(
        Coverpoint(
            "occupancy_class_before",
            {
                "empty": lambda v: v == 0,
                "partial": lambda v: 0 < v < depth,
                "full": lambda v: v == depth,
            },
        )
    )
    group.add_coverpoint(
        Coverpoint(
            "event",
            {
                "none": lambda v: v == "none",
                "overflow": lambda v: v == "overflow",
                "underflow": lambda v: v == "underflow",
            },
        )
    )
    group.add_cross("op_x_occupancy", ["op", "occupancy_class_before"])
    return group


class FifoEnv(Environment):
    dut_name = "fifo"

    def __init__(
        self, seed: int = 42, bug: Optional[str] = None, depth: int = 8, width: int = 8
    ) -> None:
        super().__init__(seed, bug)
        self.depth = depth
        self.dut = SyncFIFO(depth=depth, width=width, bug=bug)
        self.reference = FifoReference(depth=depth, width=width)
        self.coverage = _fifo_coverage(depth)
        self._sequencer = ModeSequencer(self.rng, _FIFO_MODES)
        self._data = RandInt(
            0, (1 << width) - 1, corner_prob=0.3, corners=[0xAA, 0x55]
        )

    def step(self) -> bool:
        mode = self._sequencer.next_mode()
        p_write, p_read = _FIFO_MODE_PROBS[mode]
        write_en = self.rng.random() < p_write
        read_en = self.rng.random() < p_read
        if self.rng.random() < 0.05:  # occasional idle cycle in any state
            write_en = read_en = False
        write_data = self._data.draw(self.rng)

        occupancy_before = self.reference.count
        actual = self.dut.cycle(write_en, write_data, read_en)
        expected = self.reference.cycle(write_en, write_data, read_en)

        if write_en and read_en:
            op = "read_write"
        elif write_en:
            op = "write_only"
        elif read_en:
            op = "read_only"
        else:
            op = "idle"
        event = (
            "overflow" if expected.overflow else "underflow" if expected.underflow else "none"
        )
        self.coverage.sample(
            op=op,
            occupancy_after=expected.count,
            occupancy_class_before=occupancy_before,
            event=event,
        )
        stimulus = f"mode={mode} wr={int(write_en)} data=0x{write_data:02x} rd={int(read_en)}"
        ok = self.scoreboard.check(self.txns, stimulus, expected, actual)
        self.txns += 1
        return ok


# --------------------------------------------------------------------------
# ALU environment
# --------------------------------------------------------------------------

_ALU_CORNERS = [0, 1, 2, 0x3F, 0x40, 0x7E, 0x7F, 0x80, 0x81, 0xFE, 0xFF]
_ALU_OP_WEIGHTS = [
    (AluOp.ADD, 3),
    (AluOp.SUB, 3),
    (AluOp.AND, 1),
    (AluOp.OR, 1),
    (AluOp.XOR, 1),
    (AluOp.SHL, 2),
    (AluOp.SHR, 2),
    (AluOp.SLT, 2),
    (AluOp.MUL, 2),
]


def _operand_class(value: int) -> str:
    if value == 0:
        return "zero"
    if value == 1:
        return "one"
    if value < 0x40:
        return "small_pos"
    if value < 0x7F:
        return "large_pos"
    if value == 0x7F:
        return "max_pos"
    if value == 0x80:
        return "min_neg"
    if value < 0xFF:
        return "neg"
    return "all_ones"


def _class_coverpoint(name: str) -> Coverpoint:
    classes = [
        "zero", "one", "small_pos", "large_pos",
        "max_pos", "min_neg", "neg", "all_ones",
    ]
    return Coverpoint(
        name,
        {cls: (lambda c: lambda v: _operand_class(v) == c)(cls) for cls in classes},
    )


def _flag_coverpoint(name: str) -> Coverpoint:
    return Coverpoint(name, {"clear": lambda v: not v, "set": lambda v: bool(v)})


def _alu_coverage() -> CoverageGroup:
    group = CoverageGroup("alu")
    group.add_coverpoint(
        Coverpoint(
            "opcode",
            {op.value: (lambda o: lambda v: v is o)(op) for op in AluOp},
        )
    )
    group.add_coverpoint(_class_coverpoint("a_class"))
    group.add_coverpoint(_class_coverpoint("b_class"))
    for flag in ("carry", "overflow", "zero", "negative"):
        group.add_coverpoint(_flag_coverpoint(flag))
    # Carry is tied to 0 for logic ops and SLT; overflow only exists for
    # ADD/SUB. Those combinations are unreachable by construction.
    group.add_cross(
        "opcode_x_carry",
        ["opcode", "carry"],
        ignore=[(op, "set") for op in ("AND", "OR", "XOR", "SLT")],
    )
    group.add_cross(
        "opcode_x_overflow",
        ["opcode", "overflow"],
        ignore=[
            (op, "set")
            for op in ("AND", "OR", "XOR", "SHL", "SHR", "SLT", "MUL")
        ],
    )
    group.add_cross("opcode_x_zero", ["opcode", "zero"])
    return group


class AluEnv(Environment):
    dut_name = "alu"

    def __init__(self, seed: int = 42, bug: Optional[str] = None, width: int = 8) -> None:
        super().__init__(seed, bug)
        self.dut = ALU(width=width, bug=bug)
        self.reference = AluReference(width=width)
        self.coverage = _alu_coverage()
        max_val = (1 << width) - 1
        self._stimulus = ConstraintSet(
            variables={
                "op": RandChoice(_ALU_OP_WEIGHTS),
                "a": RandInt(0, max_val, corner_prob=0.45, corners=_ALU_CORNERS),
                "b": RandInt(0, max_val, corner_prob=0.45, corners=_ALU_CORNERS),
            },
            constraints=[
                # Shift amounts stay in a sane range (still exercising the
                # DUT's shift-amount masking for amounts >= width).
                lambda v: v["op"] not in (AluOp.SHL, AluOp.SHR) or v["b"] <= 15,
            ],
        )

    def step(self) -> bool:
        txn = self._stimulus.randomize(self.rng)
        op, a, b = txn["op"], txn["a"], txn["b"]
        # Operand correlation: a == b and b == 0 are the combinations
        # that stress zero/carry/overflow flags (and the hardest
        # coverage bins, e.g. OR producing a zero result needs both
        # operands zero), so the sequence forces them occasionally
        # instead of waiting for independent draws to collide.
        if op not in (AluOp.SHL, AluOp.SHR):
            roll = self.rng.random()
            if roll < 0.08:
                b = a
            elif roll < 0.12:
                b = 0
        actual = self.dut.execute(op, a, b)
        expected = self.reference.execute(op, a, b)
        self.coverage.sample(
            opcode=op,
            a_class=a,
            b_class=b,
            carry=expected.carry,
            overflow=expected.overflow,
            zero=expected.zero,
            negative=expected.negative,
        )
        stimulus = f"{op.value} a=0x{a:02x} b=0x{b:02x}"
        ok = self.scoreboard.check(self.txns, stimulus, expected, actual)
        self.txns += 1
        return ok


# --------------------------------------------------------------------------
# Cache environment
# --------------------------------------------------------------------------


def _cache_coverage(num_sets: int) -> CoverageGroup:
    group = CoverageGroup("cache")
    group.add_coverpoint(
        Coverpoint(
            "access",
            {"read": lambda v: v == "read", "write": lambda v: v == "write"},
        )
    )
    group.add_coverpoint(
        Coverpoint(
            "outcome",
            {
                "hit": lambda v: v == "hit",
                "miss_no_evict": lambda v: v == "miss_no_evict",
                "miss_clean_evict": lambda v: v == "miss_clean_evict",
                "miss_dirty_evict": lambda v: v == "miss_dirty_evict",
            },
        )
    )
    group.add_coverpoint(
        Coverpoint(
            "set_index",
            {f"set_{i}": (lambda s: lambda v: v == s)(i) for i in range(num_sets)},
        )
    )
    group.add_cross("access_x_outcome", ["access", "outcome"])
    group.add_cross("outcome_x_set", ["outcome", "set_index"])
    return group


class CacheEnv(Environment):
    """Cache env with a constrained working set.

    80% of accesses go to a hot pool of three lines per set (more lines
    than the 2 ways, so evictions -- clean and dirty -- are constant);
    each set's pool includes a tag pair differing only in the tag MSB.
    The other 20% are uniform random word addresses over the whole
    memory. Writes are 40% of accesses.
    """

    dut_name = "cache"

    def __init__(
        self,
        seed: int = 42,
        bug: Optional[str] = None,
        num_sets: int = 8,
        ways: int = 2,
        line_bytes: int = 16,
        memory_bytes: int = 4096,
    ) -> None:
        super().__init__(seed, bug)
        self.num_sets = num_sets
        self.line_bytes = line_bytes
        self.memory_bytes = memory_bytes
        self.dut = CacheController(
            num_sets=num_sets,
            ways=ways,
            line_bytes=line_bytes,
            memory_bytes=memory_bytes,
            bug=bug,
        )
        self.reference = CacheReference(
            num_sets=num_sets,
            ways=ways,
            line_bytes=line_bytes,
            memory_bytes=memory_bytes,
        )
        self.coverage = _cache_coverage(num_sets)
        self._write = RandBool(p_true=0.4)
        self._data = RandInt(
            0, 0xFFFFFFFF, corner_prob=0.25,
            corners=[0xDEADBEEF, 0xAAAAAAAA, 0x55555555, 0x7FFFFFFF, 0x80000000],
        )
        self._hot_pool = self._build_hot_pool()

    def _build_hot_pool(self) -> list[int]:
        # Tag space: memory / (sets * line_bytes) tags per set.
        num_tags = self.memory_bytes // (self.num_sets * self.line_bytes)
        half = num_tags // 2
        pool: list[int] = []
        for set_index in range(self.num_sets):
            base_tag = self.rng.randrange(half)
            other_tag = self.rng.randrange(half)
            # base_tag and base_tag+half differ only in the tag MSB.
            for tag in {base_tag, base_tag + half, other_tag}:
                line_base = (tag * self.num_sets + set_index) * self.line_bytes
                pool.append(line_base)
        return pool

    def _next_address(self) -> int:
        if self.rng.random() < 0.8:
            line_base = self.rng.choice(self._hot_pool)
            word_offset = self.rng.randrange(self.line_bytes // 4) * 4
            return line_base + word_offset
        return self.rng.randrange(self.memory_bytes // 4) * 4

    def step(self) -> bool:
        write = self._write.draw(self.rng)
        addr = self._next_address()
        write_data = self._data.draw(self.rng) if write else 0
        actual = self.dut.access(write, addr, write_data)
        expected = self.reference.access(write, addr, write_data)

        if expected.hit:
            outcome = "hit"
        elif not expected.evicted:
            outcome = "miss_no_evict"
        elif expected.evicted_dirty:
            outcome = "miss_dirty_evict"
        else:
            outcome = "miss_clean_evict"
        set_index = (addr // self.line_bytes) % self.num_sets
        self.coverage.sample(
            access="write" if write else "read",
            outcome=outcome,
            set_index=set_index,
        )
        stimulus = (
            f"{'write' if write else 'read'} addr=0x{addr:04x}"
            + (f" data=0x{write_data:08x}" if write else "")
        )
        ok = self.scoreboard.check(self.txns, stimulus, expected, actual)
        self.txns += 1
        return ok

    def final_memory_check(self) -> int:
        """Flush the DUT and compare backing memory against the ideal model.

        Catches lost dirty data even if the evicted line was never
        re-read. Returns the number of mismatched words (also recorded
        on the scoreboard).
        """
        self.dut.flush()
        mismatched = 0
        for addr in range(0, self.memory_bytes, 4):
            expected = self.reference.ideal_word(addr)
            actual = self.dut.memory_word(addr)
            if expected != actual:
                mismatched += 1
                self.scoreboard.record(
                    Mismatch(
                        txn_index=self.txns,
                        stimulus=f"post-flush memory check addr=0x{addr:04x}",
                        field="memory_word",
                        expected=expected,
                        actual=actual,
                    )
                )
        return mismatched


ENVIRONMENTS: dict[str, type[Environment]] = {
    "fifo": FifoEnv,
    "alu": AluEnv,
    "cache": CacheEnv,
}


def make_env(dut: str, seed: int = 42, bug: Optional[str] = None) -> Environment:
    if dut not in ENVIRONMENTS:
        raise ValueError(f"unknown DUT {dut!r}; choose from {sorted(ENVIRONMENTS)}")
    return ENVIRONMENTS[dut](seed=seed, bug=bug)
