"""Functional coverage: coverpoints, bins, crosses, and closure tracking.

A small UVM-inspired coverage model. A :class:`Coverpoint` partitions the
values of one sampled signal into named bins (each bin is a predicate).
A :class:`Cross` records which combinations of bins across two or more
coverpoints have been observed together, with an ``ignore`` set for
combinations that are unreachable by construction (UVM's ``ignore_bins``).
A :class:`CoverageGroup` owns coverpoints and crosses, samples them
together, and reports coverage percentage and the bins still uncovered --
the input to coverage-closure tracking in the campaign runner.
"""

from __future__ import annotations

import itertools
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

Predicate = Callable[[Any], bool]


class IllegalBinHit(Exception):
    """Raised when a sampled value falls in a coverpoint's illegal set."""


class Coverpoint:
    """One sampled signal partitioned into named bins.

    ``bins`` maps a bin name to a predicate over the sampled value. Bins
    are tested in definition order and the first match wins, so bins
    should partition the value space. ``illegal`` is an optional predicate
    for values that must never occur; sampling one raises
    :class:`IllegalBinHit`.
    """

    def __init__(
        self,
        name: str,
        bins: Mapping[str, Predicate],
        illegal: Optional[Predicate] = None,
    ) -> None:
        if not bins:
            raise ValueError(f"coverpoint {name!r} needs at least one bin")
        self.name = name
        self._bins: dict[str, Predicate] = dict(bins)
        self._illegal = illegal
        self.hits: dict[str, int] = {bin_name: 0 for bin_name in self._bins}
        self.samples = 0
        self.unbinned = 0

    @property
    def bin_names(self) -> list[str]:
        return list(self._bins)

    def sample(self, value: Any) -> Optional[str]:
        """Record one sample; return the bin hit, or ``None`` if unbinned."""
        self.samples += 1
        if self._illegal is not None and self._illegal(value):
            raise IllegalBinHit(
                f"coverpoint {self.name!r}: illegal value {value!r} sampled"
            )
        for bin_name, predicate in self._bins.items():
            if predicate(value):
                self.hits[bin_name] += 1
                return bin_name
        self.unbinned += 1
        return None

    @property
    def covered_bins(self) -> int:
        return sum(1 for count in self.hits.values() if count > 0)

    @property
    def total_bins(self) -> int:
        return len(self._bins)

    def coverage_percent(self) -> float:
        return 100.0 * self.covered_bins / self.total_bins

    def uncovered(self) -> list[str]:
        return [name for name, count in self.hits.items() if count == 0]

    def reset(self) -> None:
        self.hits = {bin_name: 0 for bin_name in self._bins}
        self.samples = 0
        self.unbinned = 0


class Cross:
    """Combinations of bins across two or more coverpoints.

    The cross's bin space is the cartesian product of the member
    coverpoints' bin names, minus any ``ignore`` combinations declared
    unreachable by construction.
    """

    def __init__(
        self,
        name: str,
        coverpoints: Sequence[Coverpoint],
        ignore: Iterable[tuple[str, ...]] = (),
    ) -> None:
        if len(coverpoints) < 2:
            raise ValueError(f"cross {name!r} needs at least two coverpoints")
        self.name = name
        self.coverpoints = list(coverpoints)
        self._ignore = {tuple(combo) for combo in ignore}
        all_combos = set(
            itertools.product(*(cp.bin_names for cp in self.coverpoints))
        )
        unknown = self._ignore - all_combos
        if unknown:
            raise ValueError(f"cross {name!r}: ignore combos not in bin space: {unknown}")
        self._space = all_combos - self._ignore
        self.hits: dict[tuple[str, ...], int] = {combo: 0 for combo in self._space}

    def sample(self, bin_names: Sequence[Optional[str]]) -> Optional[tuple[str, ...]]:
        """Record one combination of member bin names (``None`` = unbinned)."""
        if any(name is None for name in bin_names):
            return None
        combo = tuple(name for name in bin_names if name is not None)
        if combo in self._ignore:
            return None
        if combo not in self.hits:  # pragma: no cover - defensive
            raise ValueError(f"cross {self.name!r}: combo {combo} outside bin space")
        self.hits[combo] += 1
        return combo

    @property
    def covered_bins(self) -> int:
        return sum(1 for count in self.hits.values() if count > 0)

    @property
    def total_bins(self) -> int:
        return len(self._space)

    def coverage_percent(self) -> float:
        if self.total_bins == 0:
            return 100.0
        return 100.0 * self.covered_bins / self.total_bins

    def uncovered(self) -> list[tuple[str, ...]]:
        return sorted(combo for combo, count in self.hits.items() if count == 0)

    def reset(self) -> None:
        self.hits = {combo: 0 for combo in self._space}


class CoverageGroup:
    """A set of coverpoints and crosses sampled together per transaction."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.coverpoints: dict[str, Coverpoint] = {}
        self.crosses: dict[str, Cross] = {}
        self.samples = 0

    def add_coverpoint(self, coverpoint: Coverpoint) -> Coverpoint:
        if coverpoint.name in self.coverpoints:
            raise ValueError(f"duplicate coverpoint {coverpoint.name!r}")
        self.coverpoints[coverpoint.name] = coverpoint
        return coverpoint

    def add_cross(
        self,
        name: str,
        coverpoint_names: Sequence[str],
        ignore: Iterable[tuple[str, ...]] = (),
    ) -> Cross:
        if name in self.crosses:
            raise ValueError(f"duplicate cross {name!r}")
        members = [self.coverpoints[cp_name] for cp_name in coverpoint_names]
        cross = Cross(name, members, ignore=ignore)
        self.crosses[name] = cross
        return cross

    def sample(self, **values: Any) -> None:
        """Sample one transaction: one value per coverpoint, by name."""
        missing = set(self.coverpoints) - set(values)
        if missing:
            raise ValueError(f"coverage group {self.name!r}: missing values for {missing}")
        self.samples += 1
        hit_bins: dict[str, Optional[str]] = {}
        for cp_name, coverpoint in self.coverpoints.items():
            hit_bins[cp_name] = coverpoint.sample(values[cp_name])
        for cross in self.crosses.values():
            cross.sample([hit_bins[cp.name] for cp in cross.coverpoints])

    @property
    def covered_bins(self) -> int:
        return sum(cp.covered_bins for cp in self.coverpoints.values()) + sum(
            cross.covered_bins for cross in self.crosses.values()
        )

    @property
    def total_bins(self) -> int:
        return sum(cp.total_bins for cp in self.coverpoints.values()) + sum(
            cross.total_bins for cross in self.crosses.values()
        )

    def coverage_percent(self) -> float:
        if self.total_bins == 0:
            return 100.0
        return 100.0 * self.covered_bins / self.total_bins

    def is_closed(self, target_percent: float = 100.0) -> bool:
        return self.coverage_percent() >= target_percent

    def uncovered(self) -> list[str]:
        """Human-readable names of every bin not yet hit."""
        result: list[str] = []
        for cp in self.coverpoints.values():
            result.extend(f"{cp.name}.{bin_name}" for bin_name in cp.uncovered())
        for cross in self.crosses.values():
            result.extend(
                f"{cross.name}[{','.join(combo)}]" for combo in cross.uncovered()
            )
        return result

    def reset(self) -> None:
        self.samples = 0
        for cp in self.coverpoints.values():
            cp.reset()
        for cross in self.crosses.values():
            cross.reset()

    def report(self) -> str:
        lines = [
            f"Coverage group {self.name!r}: "
            f"{self.coverage_percent():.1f}% "
            f"({self.covered_bins}/{self.total_bins} bins, {self.samples} samples)"
        ]
        for cp in self.coverpoints.values():
            lines.append(
                f"  coverpoint {cp.name}: {cp.coverage_percent():.1f}% "
                f"({cp.covered_bins}/{cp.total_bins})"
            )
        for cross in self.crosses.values():
            lines.append(
                f"  cross {cross.name}: {cross.coverage_percent():.1f}% "
                f"({cross.covered_bins}/{cross.total_bins})"
            )
        uncovered = self.uncovered()
        if uncovered:
            lines.append(f"  uncovered: {', '.join(uncovered)}")
        return "\n".join(lines)
