"""The PT raster reader of the driver test, on a job made by hand."""

import numpy as np
from ptraster import decode, unpack_bits


def test_packbits():
    assert unpack_bits(bytes([2, 1, 2, 3, 0xFE, 9, 0, 7])) == bytes([1, 2, 3, 9, 9, 9, 7])


def test_a_small_job():
    line = bytes([0x80] + [0] * 14 + [0x01])  # pin 0 and pin 127
    packed = bytes([15]) + line
    job = (
        bytes(100)
        + b"\x1b@\x1bia\x01\x1biz\x84\x00\x18\x00\x03\x00\x00\x00\x00\x00"
        + b"\x1bid\x0e\x00M\x02"
        + b"G"
        + len(packed).to_bytes(2, "little")
        + packed
        + b"Z"
        + b"G\x02\x00\xf1\xff"  # 16 bytes of 0xff
        + b"\x1a"
    )
    raster = decode(job)
    assert (raster.tape_width_mm, raster.declared_lines, raster.margin) == (24, 3, 14)
    assert raster.pages == 1
    assert raster.lines.shape == (3, 128)
    assert np.flatnonzero(raster.lines[0]).tolist() == [0, 127]
    assert not raster.lines[1].any()
    assert raster.lines[2].all()
