import pytest

from hw_verify.dut import SyncFIFO
from hw_verify.reference import FifoReference


def test_write_then_read_in_order():
    fifo = SyncFIFO(depth=4)
    for value in (10, 20, 30):
        out = fifo.cycle(write_en=True, write_data=value, read_en=False)
    assert out.count == 3 and not out.empty and not out.full
    read_back = [
        fifo.cycle(write_en=False, write_data=0, read_en=True).read_data
        for _ in range(3)
    ]
    assert read_back == [10, 20, 30]


def test_full_overflow_and_empty_underflow():
    fifo = SyncFIFO(depth=2)
    out = fifo.cycle(False, 0, True)  # read while empty
    assert out.underflow and out.empty and out.read_data == 0
    fifo.cycle(True, 1, False)
    out = fifo.cycle(True, 2, False)
    assert out.full and out.almost_full
    out = fifo.cycle(True, 3, False)  # write while full, no read
    assert out.overflow and out.count == 2
    # The rejected write must not corrupt stored data.
    assert fifo.cycle(False, 0, True).read_data == 1
    assert fifo.cycle(False, 0, True).read_data == 2


def test_simultaneous_read_write_at_full():
    fifo = SyncFIFO(depth=2)
    fifo.cycle(True, 0xA, False)
    fifo.cycle(True, 0xB, False)
    out = fifo.cycle(True, 0xC, True)  # read frees the slot the write needs
    assert not out.overflow and out.read_data == 0xA and out.count == 2 and out.full
    assert fifo.cycle(False, 0, True).read_data == 0xB
    assert fifo.cycle(False, 0, True).read_data == 0xC


def test_simultaneous_read_write_at_empty_no_fallthrough():
    fifo = SyncFIFO(depth=4)
    out = fifo.cycle(True, 0x5A, True)
    assert out.underflow and not out.overflow and out.count == 1
    assert fifo.cycle(False, 0, True).read_data == 0x5A


def test_pointer_wraparound():
    fifo = SyncFIFO(depth=4)
    for round_ in range(10):
        for i in range(4):
            fifo.cycle(True, round_ * 4 + i, False)
        for i in range(4):
            out = fifo.cycle(False, 0, True)
            assert out.read_data == round_ * 4 + i
        assert out.empty and out.almost_empty


def test_data_masked_to_width():
    fifo = SyncFIFO(depth=2, width=4)
    fifo.cycle(True, 0xFF, False)
    assert fifo.cycle(False, 0, True).read_data == 0xF


def test_dut_matches_reference_on_directed_stream():
    dut, ref = SyncFIFO(depth=8), FifoReference(depth=8)
    stream = (
        [(True, i, False) for i in range(10)]          # fill past full
        + [(True, 0xEE, True)] * 4                     # simultaneous at full
        + [(False, 0, True)] * 12                      # drain past empty
        + [(True, 7, True), (False, 0, False)] * 3     # mixed + idle
    )
    for wr, data, rd in stream:
        assert dut.cycle(wr, data, rd) == ref.cycle(wr, data, rd)
    # Bug injection is validated against the catalog.
    with pytest.raises(ValueError):
        SyncFIFO(bug="alu_carry_inverted")  # wrong DUT
    with pytest.raises(ValueError):
        SyncFIFO(bug="no_such_bug")
