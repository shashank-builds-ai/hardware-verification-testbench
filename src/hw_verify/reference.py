"""Golden reference models: the spec, implemented independently of the DUTs.

A scoreboard is only as good as its reference. Each model here computes
the same outputs as its DUT counterpart from the written spec, but with
deliberately different machinery so a coding slip is unlikely to be
mirrored on both sides:

* FIFO reference: a ``collections.deque`` (DUT: circular buffer pointers).
* ALU reference: unbounded Python integers with explicit signed
  conversion (DUT: bit-level flag logic).
* Cache reference: an ideal word-addressed memory dict for data plus
  per-set ``OrderedDict`` tag/dirty tracking for hit/miss/eviction
  prediction (DUT: line arrays with age counters and a bytearray
  backing store).
"""

from __future__ import annotations

import math
from collections import OrderedDict, deque

from .dut import AluOp, AluResult, CacheResult, FifoOutputs


class FifoReference:
    def __init__(self, depth: int = 8, width: int = 8) -> None:
        self.depth = depth
        self.mask = (1 << width) - 1
        self._queue: deque[int] = deque()

    @property
    def count(self) -> int:
        return len(self._queue)

    def cycle(self, write_en: bool, write_data: int, read_en: bool) -> FifoOutputs:
        do_read = bool(read_en) and len(self._queue) > 0
        underflow = bool(read_en) and len(self._queue) == 0
        do_write = bool(write_en) and (
            len(self._queue) < self.depth or do_read
        )
        overflow = bool(write_en) and not do_write

        read_data = self._queue.popleft() if do_read else 0
        if do_write:
            self._queue.append(write_data & self.mask)

        count = len(self._queue)
        return FifoOutputs(
            read_data=read_data,
            count=count,
            full=count == self.depth,
            empty=count == 0,
            almost_full=count >= self.depth - 1,
            almost_empty=count <= 1,
            overflow=overflow,
            underflow=underflow,
        )


class AluReference:
    def __init__(self, width: int = 8) -> None:
        self.width = width
        self.mask = (1 << width) - 1
        self._min_signed = -(1 << (width - 1))
        self._max_signed = (1 << (width - 1)) - 1

    def _to_signed(self, value: int) -> int:
        value &= self.mask
        return value - (1 << self.width) if value > self._max_signed else value

    def execute(self, op: AluOp, a: int, b: int) -> AluResult:
        a &= self.mask
        b &= self.mask
        sa, sb = self._to_signed(a), self._to_signed(b)
        carry = False
        overflow = False

        if op is AluOp.ADD:
            result = (a + b) & self.mask
            carry = a + b > self.mask
            overflow = not (self._min_signed <= sa + sb <= self._max_signed)
        elif op is AluOp.SUB:
            result = (a - b) & self.mask
            carry = a >= b
            overflow = not (self._min_signed <= sa - sb <= self._max_signed)
        elif op is AluOp.AND:
            result = a & b
        elif op is AluOp.OR:
            result = a | b
        elif op is AluOp.XOR:
            result = a ^ b
        elif op is AluOp.SHL:
            shamt = b % self.width
            result = (a << shamt) & self.mask
            carry = shamt > 0 and ((a << shamt) >> self.width) & 1 == 1
        elif op is AluOp.SHR:
            shamt = b % self.width
            result = a >> shamt
            carry = shamt > 0 and (a >> (shamt - 1)) & 1 == 1
        elif op is AluOp.SLT:
            result = 1 if sa < sb else 0
        elif op is AluOp.MUL:
            result = (a * b) & self.mask
            carry = a * b > self.mask
        else:  # pragma: no cover - Enum is exhaustive
            raise ValueError(f"unknown op {op!r}")

        return AluResult(
            result=result,
            zero=result == 0,
            negative=self._to_signed(result) < 0,
            carry=carry,
            overflow=overflow,
        )


class CacheReference:
    """Ideal-memory data model + OrderedDict tag/LRU prediction."""

    WORD_BYTES = 4

    def __init__(
        self,
        num_sets: int = 8,
        ways: int = 2,
        line_bytes: int = 16,
        memory_bytes: int = 4096,
    ) -> None:
        self.num_sets = num_sets
        self.ways = ways
        self.line_bytes = line_bytes
        self.memory_bytes = memory_bytes
        self._offset_bits = int(math.log2(line_bytes))
        self._index_bits = int(math.log2(num_sets))
        # Ideal memory: word address -> value. Reads always see the last
        # write, regardless of cache state -- that is the spec.
        self._ideal: dict[int, int] = {}
        # Per set: tag -> dirty, ordered LRU (front) to MRU (back).
        self._sets: list[OrderedDict[int, bool]] = [
            OrderedDict() for _ in range(num_sets)
        ]

    def _split(self, addr: int) -> tuple[int, int]:
        set_index = (addr >> self._offset_bits) & (self.num_sets - 1)
        tag = addr >> (self._offset_bits + self._index_bits)
        return tag, set_index

    def access(self, write: bool, addr: int, write_data: int = 0) -> CacheResult:
        if not 0 <= addr < self.memory_bytes:
            raise ValueError(f"address {addr} outside memory ({self.memory_bytes} bytes)")
        tag, set_index = self._split(addr)
        ways = self._sets[set_index]
        word_addr = addr - (addr % self.WORD_BYTES)

        if tag in ways:
            ways.move_to_end(tag)  # LRU update on hit
            if write:
                ways[tag] = True
                self._ideal[word_addr] = write_data & 0xFFFFFFFF
            return CacheResult(
                read_data=self._ideal.get(word_addr, 0),
                hit=True,
                evicted=False,
                evicted_dirty=False,
            )

        evicted = False
        evicted_dirty = False
        if len(ways) >= self.ways:
            _victim_tag, victim_dirty = ways.popitem(last=False)  # LRU end
            evicted = True
            evicted_dirty = victim_dirty
        ways[tag] = bool(write)  # write-allocate: dirty iff this access writes
        if write:
            self._ideal[word_addr] = write_data & 0xFFFFFFFF
        return CacheResult(
            read_data=self._ideal.get(word_addr, 0),
            hit=False,
            evicted=evicted,
            evicted_dirty=evicted_dirty,
        )

    def ideal_word(self, addr: int) -> int:
        """The value backing memory must hold after a flush."""
        return self._ideal.get(addr - (addr % self.WORD_BYTES), 0)
