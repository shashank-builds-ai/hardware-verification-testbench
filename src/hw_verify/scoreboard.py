"""Scoreboard: field-by-field DUT-vs-reference comparison.

Every transaction's DUT outputs are compared against the reference
model's outputs. A mismatch is recorded with the transaction index, the
stimulus that produced it, and exactly which fields diverged -- enough
to replay and debug from the seed alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class Mismatch:
    txn_index: int
    stimulus: str
    field: str
    expected: Any
    actual: Any

    def __str__(self) -> str:
        return (
            f"txn {self.txn_index} [{self.stimulus}] field {self.field}: "
            f"expected {self.expected!r}, got {self.actual!r}"
        )


@dataclass
class Scoreboard:
    """Compares dataclass outputs field by field, counting mismatches."""

    name: str = "scoreboard"
    checked: int = 0
    mismatches: list[Mismatch] = field(default_factory=list)

    def check(self, txn_index: int, stimulus: str, expected: Any, actual: Any) -> bool:
        """Compare one transaction. Returns True iff everything matched."""
        self.checked += 1
        if not (is_dataclass(expected) and is_dataclass(actual)):
            if expected != actual:
                self.mismatches.append(
                    Mismatch(txn_index, stimulus, "<value>", expected, actual)
                )
                return False
            return True
        ok = True
        for f in fields(expected):
            exp_value = getattr(expected, f.name)
            act_value = getattr(actual, f.name)
            if exp_value != act_value:
                self.mismatches.append(
                    Mismatch(txn_index, stimulus, f.name, exp_value, act_value)
                )
                ok = False
        return ok

    def record(self, mismatch: Mismatch) -> None:
        """Record an out-of-band mismatch (e.g. post-flush memory check)."""
        self.mismatches.append(mismatch)

    @property
    def mismatch_count(self) -> int:
        return len(self.mismatches)

    @property
    def first_mismatch_txn(self) -> Optional[int]:
        if not self.mismatches:
            return None
        return min(m.txn_index for m in self.mismatches)

    @property
    def passed(self) -> bool:
        return not self.mismatches

    def summary(self) -> str:
        if self.passed:
            return f"{self.name}: PASS ({self.checked} transactions checked, 0 mismatches)"
        first = self.mismatches[0]
        return (
            f"{self.name}: FAIL ({self.checked} checked, "
            f"{self.mismatch_count} field mismatches; first: {first})"
        )
