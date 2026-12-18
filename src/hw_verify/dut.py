"""Simulated DUT (device-under-test) models: FIFO, ALU, cache controller.

These are cycle/transaction-level Python models of hardware blocks --
the kind of golden RTL behaviour a verification engineer writes a
testbench against. Each accepts an optional ``bug`` name from
:mod:`hw_verify.bugs`; with ``bug=None`` the model implements its spec
exactly, otherwise it implements the spec with one deliberate defect.

Specs (the reference models in :mod:`hw_verify.reference` implement the
same specs independently):

FIFO -- synchronous, ``depth`` entries of ``width`` bits.
    ``cycle(write_en, write_data, read_en)``:
    * A read succeeds iff the FIFO was non-empty at cycle start (no
      fall-through); ``underflow`` flags a read attempt while empty.
    * A write succeeds iff there is a free slot, counting a slot freed
      by a simultaneous successful read; ``overflow`` flags a rejected
      write.
    * ``read_data`` is the popped word on a successful read, else 0.
    * Flags/count in the result are post-cycle state.

ALU -- ``width``-bit, ops ADD SUB AND OR XOR SHL SHR SLT MUL.
    * Shift amount is ``b`` masked to ``log2(width)`` bits.
    * Carry: ADD unsigned carry-out; SUB no-borrow (1 iff a >= b);
      SHL/SHR last bit shifted out (0 if shift amount is 0);
      MUL 1 iff the full product exceeds ``width`` bits; logic/SLT 0.
    * Overflow: signed overflow for ADD/SUB, else 0.
    * SLT is a signed comparison. ``zero``/``negative`` from the result.

Cache controller -- set-associative, write-back, write-allocate, LRU.
    * Byte addresses, 4-byte words, ``line_bytes`` per line,
      ``num_sets`` sets x ``ways`` ways, ``memory_bytes`` backing store.
    * ``access(write, addr, write_data)`` returns the word after the
      access (for a write, the written word), hit/miss, and whether a
      victim line was evicted / was dirty.
    * ``flush()`` writes back all dirty lines and invalidates the cache.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .bugs import BUGS


def _check_bug(bug: Optional[str], dut: str) -> Optional[str]:
    if bug is None:
        return None
    if bug not in BUGS:
        raise ValueError(f"unknown bug {bug!r}")
    if BUGS[bug].dut != dut:
        raise ValueError(f"bug {bug!r} targets {BUGS[bug].dut!r}, not {dut!r}")
    return bug


# --------------------------------------------------------------------------
# FIFO
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class FifoOutputs:
    read_data: int
    count: int
    full: bool
    empty: bool
    almost_full: bool
    almost_empty: bool
    overflow: bool
    underflow: bool


class SyncFIFO:
    """Synchronous FIFO implemented as a circular buffer with pointers."""

    def __init__(self, depth: int = 8, width: int = 8, bug: Optional[str] = None) -> None:
        if depth < 2:
            raise ValueError("FIFO depth must be >= 2")
        if width < 1:
            raise ValueError("FIFO width must be >= 1")
        self.depth = depth
        self.width = width
        self.mask = (1 << width) - 1
        self.bug = _check_bug(bug, "fifo")
        self._storage = [0] * depth
        self._wr_ptr = 0
        self._rd_ptr = 0
        self._count = 0
        self._prev_read_data = 0  # for fifo_stale_read

    @property
    def count(self) -> int:
        return self._count

    @property
    def _capacity(self) -> int:
        # fifo_full_off_by_one: full asserts one entry early.
        return self.depth - 1 if self.bug == "fifo_full_off_by_one" else self.depth

    def cycle(self, write_en: bool, write_data: int, read_en: bool) -> FifoOutputs:
        do_read = bool(read_en) and self._count > 0
        underflow = bool(read_en) and self._count == 0

        free_slots = self._capacity - self._count + (1 if do_read else 0)
        do_write = bool(write_en) and free_slots > 0
        if self.bug == "fifo_drop_simultaneous_write" and read_en:
            do_write = False
        overflow = bool(write_en) and not do_write

        read_data = 0
        if do_read:
            read_data = self._storage[self._rd_ptr]
            self._rd_ptr = (self._rd_ptr + 1) % self.depth
            self._count -= 1
        if do_write:
            stored = write_data & self.mask
            if self.bug == "fifo_data_lsb_flip":
                stored ^= 1
            self._storage[self._wr_ptr] = stored
            self._wr_ptr = (self._wr_ptr + 1) % self.depth
            self._count += 1

        if self.bug == "fifo_stale_read":
            read_data, self._prev_read_data = self._prev_read_data, read_data

        return FifoOutputs(
            read_data=read_data,
            count=self._count,
            full=self._count >= self._capacity,
            empty=self._count == 0,
            almost_full=self._count >= self.depth - 1,
            almost_empty=self._count <= 1,
            overflow=overflow,
            underflow=underflow,
        )


# --------------------------------------------------------------------------
# ALU
# --------------------------------------------------------------------------


class AluOp(Enum):
    ADD = "ADD"
    SUB = "SUB"
    AND = "AND"
    OR = "OR"
    XOR = "XOR"
    SHL = "SHL"
    SHR = "SHR"
    SLT = "SLT"
    MUL = "MUL"


@dataclass(frozen=True)
class AluResult:
    result: int
    zero: bool
    negative: bool
    carry: bool
    overflow: bool


class ALU:
    """Combinational ALU with result flags."""

    def __init__(self, width: int = 8, bug: Optional[str] = None) -> None:
        if width < 2 or (width & (width - 1)) != 0:
            raise ValueError("ALU width must be a power of two >= 2")
        self.width = width
        self.mask = (1 << width) - 1
        self.sign_bit = 1 << (width - 1)
        self._shamt_mask = width - 1
        self.bug = _check_bug(bug, "alu")

    def _signed(self, value: int) -> int:
        return value - (1 << self.width) if value & self.sign_bit else value

    def execute(self, op: AluOp, a: int, b: int) -> AluResult:
        a &= self.mask
        b &= self.mask
        carry = False
        overflow = False

        if op is AluOp.ADD:
            full = a + b
            result = full & self.mask
            carry = full > self.mask
            if self.bug == "alu_carry_inverted":
                carry = not carry
            overflow = bool(
                (a & self.sign_bit) == (b & self.sign_bit)
                and (result & self.sign_bit) != (a & self.sign_bit)
            )
        elif op is AluOp.SUB:
            result = (a - b) & self.mask
            carry = a >= b  # no-borrow
            overflow = bool(
                (a & self.sign_bit) != (b & self.sign_bit)
                and (result & self.sign_bit) != (a & self.sign_bit)
            )
        elif op is AluOp.AND:
            result = a & b
        elif op is AluOp.OR:
            result = a | b
        elif op is AluOp.XOR:
            result = a ^ b
        elif op is AluOp.SHL:
            shamt = b & self._shamt_mask
            if self.bug == "alu_shift_off_by_one":
                shamt += 1
            result = (a << shamt) & self.mask
            carry = bool(shamt) and bool((a >> (self.width - shamt)) & 1) if shamt <= self.width else False
        elif op is AluOp.SHR:
            shamt = b & self._shamt_mask
            result = a >> shamt
            carry = bool(shamt) and bool((a >> (shamt - 1)) & 1)
        elif op is AluOp.SLT:
            if self.bug == "alu_slt_unsigned":
                result = 1 if a < b else 0
            else:
                result = 1 if self._signed(a) < self._signed(b) else 0
        elif op is AluOp.MUL:
            full = a * b
            result = full & self.mask
            carry = full > self.mask
        else:  # pragma: no cover - Enum is exhaustive
            raise ValueError(f"unknown op {op!r}")

        if self.bug == "alu_no_overflow":
            overflow = False

        return AluResult(
            result=result,
            zero=result == 0,
            negative=bool(result & self.sign_bit),
            carry=carry,
            overflow=overflow,
        )


# --------------------------------------------------------------------------
# Cache controller
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CacheResult:
    read_data: int
    hit: bool
    evicted: bool
    evicted_dirty: bool


class _CacheLine:
    __slots__ = ("valid", "tag", "dirty", "words", "age")

    def __init__(self, words_per_line: int) -> None:
        self.valid = False
        self.tag = 0
        self.dirty = False
        self.words = [0] * words_per_line
        self.age = 0  # larger = more recently used


class CacheController:
    """Set-associative write-back cache with LRU replacement.

    Implemented with per-way line arrays and age counters (the reference
    model uses ordered dicts instead, so the two share only the spec).
    """

    WORD_BYTES = 4

    def __init__(
        self,
        num_sets: int = 8,
        ways: int = 2,
        line_bytes: int = 16,
        memory_bytes: int = 4096,
        bug: Optional[str] = None,
    ) -> None:
        if num_sets < 1 or (num_sets & (num_sets - 1)) != 0:
            raise ValueError("num_sets must be a power of two")
        if ways < 1:
            raise ValueError("ways must be >= 1")
        if line_bytes < self.WORD_BYTES or line_bytes % self.WORD_BYTES != 0:
            raise ValueError("line_bytes must be a multiple of the word size")
        if memory_bytes < line_bytes or memory_bytes % line_bytes != 0:
            raise ValueError("memory_bytes must be a multiple of line_bytes")
        self.num_sets = num_sets
        self.ways = ways
        self.line_bytes = line_bytes
        self.memory_bytes = memory_bytes
        self.words_per_line = line_bytes // self.WORD_BYTES
        self._offset_bits = int(math.log2(line_bytes))
        self._index_bits = int(math.log2(num_sets))
        self._tag_bits = int(math.log2(memory_bytes)) - self._offset_bits - self._index_bits
        self.bug = _check_bug(bug, "cache")
        self._sets: list[list[_CacheLine]] = [
            [_CacheLine(self.words_per_line) for _ in range(ways)]
            for _ in range(num_sets)
        ]
        self._memory = bytearray(memory_bytes)
        self._clock = 0

    # -- address decomposition ------------------------------------------------
    def _split(self, addr: int) -> tuple[int, int, int]:
        if not 0 <= addr < self.memory_bytes:
            raise ValueError(f"address {addr} outside memory ({self.memory_bytes} bytes)")
        word_index = (addr % self.line_bytes) // self.WORD_BYTES
        set_index = (addr >> self._offset_bits) & (self.num_sets - 1)
        tag = addr >> (self._offset_bits + self._index_bits)
        return tag, set_index, word_index

    def _line_base(self, tag: int, set_index: int) -> int:
        return (tag << (self._offset_bits + self._index_bits)) | (
            set_index << self._offset_bits
        )

    def _tag_matches(self, stored_tag: int, tag: int) -> bool:
        if self.bug == "cache_tag_alias" and self._tag_bits >= 2:
            msb = 1 << (self._tag_bits - 1)
            return (stored_tag & ~msb) == (tag & ~msb)
        return stored_tag == tag

    # -- memory helpers -------------------------------------------------------
    def _load_line(self, line: _CacheLine, base: int) -> None:
        for i in range(self.words_per_line):
            start = base + i * self.WORD_BYTES
            line.words[i] = int.from_bytes(
                self._memory[start : start + self.WORD_BYTES], "little"
            )

    def _writeback(self, line: _CacheLine, set_index: int) -> None:
        base = self._line_base(line.tag, set_index)
        for i, word in enumerate(line.words):
            start = base + i * self.WORD_BYTES
            self._memory[start : start + self.WORD_BYTES] = (
                word & 0xFFFFFFFF
            ).to_bytes(self.WORD_BYTES, "little")

    def _touch(self, line: _CacheLine) -> None:
        self._clock += 1
        line.age = self._clock

    # -- main interface -------------------------------------------------------
    def access(self, write: bool, addr: int, write_data: int = 0) -> CacheResult:
        tag, set_index, word_index = self._split(addr)
        ways = self._sets[set_index]

        for line in ways:
            if line.valid and self._tag_matches(line.tag, tag):
                # Hit.
                if write:
                    if self.bug != "cache_stale_after_write":
                        line.words[word_index] = write_data & 0xFFFFFFFF
                    line.dirty = True
                    read_data = write_data & 0xFFFFFFFF
                else:
                    read_data = line.words[word_index]
                if self.bug != "cache_lru_frozen":
                    self._touch(line)
                return CacheResult(read_data, hit=True, evicted=False, evicted_dirty=False)

        # Miss: pick a victim -- invalid way first, else least recently used.
        victim = next((line for line in ways if not line.valid), None)
        if victim is None:
            victim = min(ways, key=lambda line: line.age)
        evicted = victim.valid
        evicted_dirty = bool(victim.valid and victim.dirty)
        if evicted_dirty and self.bug != "cache_no_dirty_writeback":
            self._writeback(victim, set_index)

        self._load_line(victim, self._line_base(tag, set_index))
        victim.valid = True
        victim.tag = tag
        victim.dirty = False
        self._touch(victim)

        if write:
            victim.words[word_index] = write_data & 0xFFFFFFFF
            victim.dirty = True
            read_data = write_data & 0xFFFFFFFF
        else:
            read_data = victim.words[word_index]
        return CacheResult(
            read_data, hit=False, evicted=evicted, evicted_dirty=evicted_dirty
        )

    def flush(self) -> None:
        """Write back all dirty lines and invalidate the whole cache."""
        for set_index, ways in enumerate(self._sets):
            for line in ways:
                if line.valid and line.dirty:
                    if self.bug != "cache_no_dirty_writeback":
                        self._writeback(line, set_index)
                line.valid = False
                line.dirty = False

    def memory_word(self, addr: int) -> int:
        """Read a word straight from backing memory (post-flush checks)."""
        start = addr - (addr % self.WORD_BYTES)
        return int.from_bytes(self._memory[start : start + self.WORD_BYTES], "little")
