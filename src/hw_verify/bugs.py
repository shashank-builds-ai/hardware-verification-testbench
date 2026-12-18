"""Seeded bug catalog: deliberate RTL-style defects injected into DUTs.

Each bug is a small, realistic design mistake (off-by-one full flag,
inverted carry, missing dirty writeback, ...). Injecting a known bug and
checking that the scoreboard catches it is how a verification
environment proves it can actually fail -- the Python analogue of
mutation testing / fault injection in DV sign-off.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Bug:
    name: str
    dut: str  # "fifo" | "alu" | "cache"
    description: str


BUGS: dict[str, Bug] = {
    bug.name: bug
    for bug in [
        # --- FIFO ---
        Bug(
            "fifo_full_off_by_one",
            "fifo",
            "Full flag asserts at depth-1; the last slot is unusable and "
            "writes overflow one entry early.",
        ),
        Bug(
            "fifo_data_lsb_flip",
            "fifo",
            "Stored data has its LSB inverted on write (datapath bit flip).",
        ),
        Bug(
            "fifo_stale_read",
            "fifo",
            "Read data is registered one cycle late: a read returns the "
            "previous read's data.",
        ),
        Bug(
            "fifo_drop_simultaneous_write",
            "fifo",
            "A write in the same cycle as a read is silently dropped.",
        ),
        # --- ALU ---
        Bug(
            "alu_carry_inverted",
            "alu",
            "ADD carry-out flag is inverted.",
        ),
        Bug(
            "alu_no_overflow",
            "alu",
            "Signed overflow flag is tied to zero for ADD/SUB.",
        ),
        Bug(
            "alu_shift_off_by_one",
            "alu",
            "SHL shifts by (amount + 1) instead of amount.",
        ),
        Bug(
            "alu_slt_unsigned",
            "alu",
            "SLT compares operands as unsigned instead of signed.",
        ),
        # --- Cache controller ---
        Bug(
            "cache_stale_after_write",
            "cache",
            "A write hit sets the dirty bit but never updates the line "
            "data, so later reads return stale data.",
        ),
        Bug(
            "cache_no_dirty_writeback",
            "cache",
            "Evicting a dirty line discards it instead of writing it back "
            "to memory; the data is lost.",
        ),
        Bug(
            "cache_tag_alias",
            "cache",
            "Tag comparison ignores the tag MSB, so two addresses whose "
            "tags differ only in that bit alias to the same line.",
        ),
        Bug(
            "cache_lru_frozen",
            "cache",
            "LRU order is not updated on hits, so eviction picks the "
            "wrong victim way.",
        ),
    ]
}


def bugs_for(dut: str) -> list[Bug]:
    """All catalogued bugs for one DUT, in catalog order."""
    return [bug for bug in BUGS.values() if bug.dut == dut]
