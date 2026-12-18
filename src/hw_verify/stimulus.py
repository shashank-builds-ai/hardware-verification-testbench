"""Constrained-random stimulus generation.

The pieces a UVM sequence would use, in plain Python:

* :func:`weighted_choice` -- ``dist``-style weighted selection.
* :class:`RandInt` / :class:`RandChoice` / :class:`RandBool` -- random
  variables with distributions and *corner bias*: with a configurable
  probability the value is drawn from the corners of its range
  (min, min+1, max-1, max, zero, sign boundaries) instead of uniformly,
  because hardware bugs live at the boundaries.
* :class:`ConstraintSet` -- named variables plus predicate constraints,
  solved by rejection sampling from a seeded RNG. Every generator in
  this project is seeded, so any failing transaction stream replays
  exactly.
"""

from __future__ import annotations

import random
from typing import Any, Callable, Mapping, Optional, Sequence


class ConstraintError(Exception):
    """Raised when constraints cannot be satisfied within the attempt budget."""


def weighted_choice(rng: random.Random, weighted: Sequence[tuple[Any, float]]) -> Any:
    """Pick one value with probability proportional to its weight."""
    if not weighted:
        raise ValueError("weighted_choice needs at least one option")
    total = sum(weight for _, weight in weighted)
    if total <= 0:
        raise ValueError("weights must sum to a positive value")
    pick = rng.random() * total
    cumulative = 0.0
    for value, weight in weighted:
        cumulative += weight
        if pick < cumulative:
            return value
    return weighted[-1][0]  # floating-point tail


class RandInt:
    """A random integer in ``[lo, hi]`` with optional corner bias.

    With probability ``corner_prob`` the value comes from the corner set
    (range endpoints and their neighbours, zero, and any caller-supplied
    ``corners`` such as 0x7F/0x80 sign boundaries); otherwise it is
    uniform over the range.
    """

    def __init__(
        self,
        lo: int,
        hi: int,
        corner_prob: float = 0.0,
        corners: Optional[Sequence[int]] = None,
    ) -> None:
        if hi < lo:
            raise ValueError(f"empty range [{lo}, {hi}]")
        if not 0.0 <= corner_prob <= 1.0:
            raise ValueError("corner_prob must be in [0, 1]")
        self.lo = lo
        self.hi = hi
        self.corner_prob = corner_prob
        default_corners = {lo, lo + 1, hi - 1, hi}
        if lo <= 0 <= hi:
            default_corners.add(0)
        if corners is not None:
            default_corners.update(corners)
        self.corners = sorted(c for c in default_corners if lo <= c <= hi)

    def draw(self, rng: random.Random) -> int:
        if self.corners and rng.random() < self.corner_prob:
            return rng.choice(self.corners)
        return rng.randint(self.lo, self.hi)


class RandChoice:
    """A random pick from weighted options (a ``dist`` constraint)."""

    def __init__(self, weighted: Sequence[tuple[Any, float]]) -> None:
        if not weighted:
            raise ValueError("RandChoice needs at least one option")
        self.weighted = list(weighted)

    def draw(self, rng: random.Random) -> Any:
        return weighted_choice(rng, self.weighted)


class RandBool:
    """A random boolean, true with probability ``p_true``."""

    def __init__(self, p_true: float = 0.5) -> None:
        if not 0.0 <= p_true <= 1.0:
            raise ValueError("p_true must be in [0, 1]")
        self.p_true = p_true

    def draw(self, rng: random.Random) -> bool:
        return rng.random() < self.p_true


# A random variable is anything with a draw(rng) method.
RandVar = RandInt | RandChoice | RandBool


class ConstraintSet:
    """Named random variables plus predicate constraints over them.

    ``randomize(rng)`` draws every variable, checks every constraint
    (a callable taking the assignment dict), and retries on violation --
    rejection sampling, the same contract as a SystemVerilog
    ``randomize()`` with ``constraint`` blocks, minus the solver.
    """

    def __init__(
        self,
        variables: Mapping[str, RandVar],
        constraints: Sequence[Callable[[dict[str, Any]], bool]] = (),
        max_attempts: int = 1000,
    ) -> None:
        if not variables:
            raise ValueError("ConstraintSet needs at least one variable")
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self.variables = dict(variables)
        self.constraints = list(constraints)
        self.max_attempts = max_attempts
        self.attempts = 0
        self.rejections = 0

    def randomize(self, rng: random.Random) -> dict[str, Any]:
        for _ in range(self.max_attempts):
            self.attempts += 1
            assignment = {name: var.draw(rng) for name, var in self.variables.items()}
            if all(constraint(assignment) for constraint in self.constraints):
                return assignment
            self.rejections += 1
        raise ConstraintError(
            f"constraints unsatisfiable after {self.max_attempts} attempts "
            f"over variables {sorted(self.variables)}"
        )


class SequenceMode:
    """One phase of a stimulus sequence (e.g. FIFO fill / drain / random).

    A sequence generator picks a mode by weight, runs it for a random
    length, then picks the next -- the pattern that drives a DUT into
    corner states (full, empty, thrashing) that flat per-cycle random
    stimulus rarely reaches.
    """

    def __init__(self, name: str, weight: float, min_len: int = 4, max_len: int = 16) -> None:
        if weight <= 0:
            raise ValueError("mode weight must be positive")
        if min_len < 1 or max_len < min_len:
            raise ValueError("invalid mode length range")
        self.name = name
        self.weight = weight
        self.min_len = min_len
        self.max_len = max_len


class ModeSequencer:
    """Cycles through weighted sequence modes with random phase lengths."""

    def __init__(self, rng: random.Random, modes: Sequence[SequenceMode]) -> None:
        if not modes:
            raise ValueError("ModeSequencer needs at least one mode")
        self._rng = rng
        self._modes = list(modes)
        self._current: Optional[SequenceMode] = None
        self._remaining = 0

    @property
    def current_mode(self) -> str:
        if self._current is None:
            self._advance()
        assert self._current is not None
        return self._current.name

    def _advance(self) -> None:
        self._current = weighted_choice(
            self._rng, [(mode, mode.weight) for mode in self._modes]
        )
        self._remaining = self._rng.randint(self._current.min_len, self._current.max_len)

    def next_mode(self) -> str:
        """Return the mode for the next transaction, advancing phases."""
        if self._remaining <= 0:
            self._advance()
        self._remaining -= 1
        assert self._current is not None
        return self._current.name
