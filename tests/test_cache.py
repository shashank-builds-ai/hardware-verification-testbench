import pytest

from hw_verify.dut import CacheController
from hw_verify.reference import CacheReference

# Default geometry: 8 sets x 2 ways, 16-byte lines, 4 KiB memory.
# Addresses 0x000, 0x080, 0x100 all map to set 0 with different tags.
SET0 = [0x000, 0x080, 0x100, 0x180]


def test_miss_then_hit_and_write_allocate():
    cache = CacheController()
    assert not cache.access(False, 0x40).hit       # cold miss
    assert cache.access(False, 0x40).hit           # now resident
    out = cache.access(True, 0x80, 0xDEADBEEF)     # write miss allocates
    assert not out.hit and out.read_data == 0xDEADBEEF
    out = cache.access(False, 0x80)
    assert out.hit and out.read_data == 0xDEADBEEF


def test_dirty_eviction_writes_back():
    cache = CacheController()
    cache.access(True, SET0[0], 0x11111111)
    cache.access(True, SET0[1], 0x22222222)
    out = cache.access(True, SET0[2], 0x33333333)  # evicts LRU (SET0[0]), dirty
    assert out.evicted and out.evicted_dirty
    # Data survived eviction: re-reading SET0[0] misses but returns the value.
    out = cache.access(False, SET0[0])
    assert not out.hit and out.read_data == 0x11111111


def test_clean_eviction_reports_not_dirty():
    cache = CacheController()
    cache.access(False, SET0[0])
    cache.access(False, SET0[1])
    out = cache.access(False, SET0[2])
    assert out.evicted and not out.evicted_dirty


def test_lru_victim_is_least_recently_used():
    cache = CacheController()
    cache.access(False, SET0[0])
    cache.access(False, SET0[1])
    cache.access(False, SET0[0])   # touch SET0[0]; SET0[1] is now LRU
    cache.access(False, SET0[2])   # evicts SET0[1]
    assert cache.access(False, SET0[0]).hit
    assert not cache.access(False, SET0[1]).hit


def test_flush_persists_dirty_lines_to_memory():
    cache = CacheController()
    cache.access(True, 0x40, 0xCAFEBABE)
    cache.access(True, 0x44, 0x12345678)
    cache.flush()
    assert cache.memory_word(0x40) == 0xCAFEBABE
    assert cache.memory_word(0x44) == 0x12345678
    assert not cache.access(False, 0x40).hit  # invalidated by flush


def test_word_offsets_within_line():
    cache = CacheController()
    cache.access(True, 0x40, 0xAAAAAAAA)
    cache.access(True, 0x4C, 0xBBBBBBBB)  # same line, last word
    assert cache.access(False, 0x40).read_data == 0xAAAAAAAA
    assert cache.access(False, 0x4C).read_data == 0xBBBBBBBB
    assert cache.access(False, 0x44).read_data == 0  # untouched word


def test_address_out_of_range_rejected():
    cache = CacheController()
    with pytest.raises(ValueError):
        cache.access(False, 4096)


def test_dut_matches_reference_on_directed_stream():
    dut, ref = CacheController(), CacheReference()
    stream = [
        (True, SET0[0], 0x10), (True, SET0[1], 0x20), (False, SET0[0], 0),
        (True, SET0[2], 0x30), (False, SET0[1], 0), (False, SET0[0], 0),
        (True, 0x40, 0x40), (False, 0x40, 0), (True, SET0[3], 0x50),
        (False, SET0[2], 0), (False, SET0[3], 0),
    ]
    for write, addr, data in stream:
        assert dut.access(write, addr, data) == ref.access(write, addr, data)
