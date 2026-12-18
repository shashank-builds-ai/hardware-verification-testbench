import pytest

from hw_verify.dut import ALU, AluOp, AluResult
from hw_verify.reference import AluReference

# (op, a, b, expected) -- directed flag-corner cases from the spec.
DIRECTED = [
    # ADD: unsigned carry, no signed overflow (255 + 1)
    (AluOp.ADD, 0xFF, 0x01, AluResult(0x00, True, False, True, False)),
    # ADD: signed overflow, no carry (127 + 1)
    (AluOp.ADD, 0x7F, 0x01, AluResult(0x80, False, True, False, True)),
    # SUB: borrow clears carry (0 - 1)
    (AluOp.SUB, 0x00, 0x01, AluResult(0xFF, False, True, False, False)),
    # SHL: last bit out becomes carry (0x81 << 1)
    (AluOp.SHL, 0x81, 1, AluResult(0x02, False, False, True, False)),
    # SLT is signed: -1 < 1
    (AluOp.SLT, 0xFF, 0x01, AluResult(1, False, False, False, False)),
    # MUL: high bits set carry (16 * 16 = 256)
    (AluOp.MUL, 0x10, 0x10, AluResult(0x00, True, False, True, False)),
    # XOR with itself is zero; logic ops clear carry/overflow
    (AluOp.XOR, 0xA5, 0xA5, AluResult(0x00, True, False, False, False)),
]


@pytest.mark.parametrize("op,a,b,expected", DIRECTED)
def test_alu_directed_flag_corners(op, a, b, expected):
    assert ALU().execute(op, a, b) == expected
    assert AluReference().execute(op, a, b) == expected


def test_alu_shift_amount_masked_to_width():
    alu = ALU(width=8)
    # Shift amount 9 masks to 1.
    assert alu.execute(AluOp.SHL, 0x01, 9).result == 0x02
    assert alu.execute(AluOp.SHR, 0x80, 9).result == 0x40


def test_alu_exhaustive_add_sub_against_reference():
    dut, ref = ALU(), AluReference()
    for op in (AluOp.ADD, AluOp.SUB):
        for a in range(256):
            for b in (0, 1, 0x7F, 0x80, 0xFF, a):
                assert dut.execute(op, a, b) == ref.execute(op, a, b)
