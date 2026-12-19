"""Read the raster that a Brother P-touch driver sends to the printer (issue #159).

Only for tests: the driver test prints through CUPS and the ptouch driver into a file,
and this turns the file back into an image. The commands follow Brother's raster
command reference for the PT series.
"""

from dataclasses import dataclass, field

import numpy as np

ESC = 0x1B


@dataclass
class Raster:
    """The decoded job. `lines` has one row per raster line, in the order they print
    (along the tape), and one column per head pin (across the tape); True is a dot."""

    tape_width_mm: int = 0
    declared_lines: int = 0
    compression: int = 0
    margin: int = 0
    pages: int = 0
    lines: np.ndarray = field(default_factory=lambda: np.zeros((0, 0), dtype=bool))


def unpack_bits(data: bytes) -> bytes:
    """TIFF PackBits."""
    out = bytearray()
    i = 0
    while i < len(data):
        n = data[i]
        i += 1
        if n < 128:  # n + 1 literal bytes
            out += data[i : i + n + 1]
            i += n + 1
        elif n > 128:  # the next byte, 257 - n times
            out += bytes([data[i]]) * (257 - n)
            i += 1
    return bytes(out)


def decode(job: bytes) -> Raster:
    raster = Raster()
    rows: list[bytes | None] = []
    i = 0
    while i < len(job):
        byte = job[i]
        if byte == 0x00:  # invalidate: padding before the job
            i += 1
        elif byte == ESC and job[i + 1] == ord("@"):  # initialize
            i += 2
        elif byte == ESC and job[i + 1] == ord("i"):
            command = chr(job[i + 2])
            if command == "z":  # print information: 10 bytes
                info = job[i + 3 : i + 13]
                raster.tape_width_mm = info[2]
                raster.declared_lines = int.from_bytes(info[4:8], "little")
                i += 13
            elif command == "d":  # margin, in dots
                raster.margin = int.from_bytes(job[i + 3 : i + 5], "little")
                i += 5
            elif command in "aMKA":  # mode switches with one byte
                i += 4
            elif command == "S":  # status request
                i += 3
            else:
                raise ValueError(f"unknown command ESC i {command!r} at {i}")
        elif byte == ord("M"):  # compression mode
            raster.compression = job[i + 1]
            i += 2
        elif byte in (ord("G"), ord("g")):  # one raster line
            size = int.from_bytes(job[i + 1 : i + 3], "little")
            data = job[i + 3 : i + 3 + size]
            rows.append(unpack_bits(data) if raster.compression == 2 else data)
            i += 3 + size
        elif byte == ord("Z"):  # one blank raster line
            rows.append(None)
            i += 1
        elif byte in (0x0C, 0x1A):  # end of a page; 0x1A also ends the job
            raster.pages += 1
            i += 1
        else:
            raise ValueError(f"unknown byte {byte:#04x} at {i}")
    width = max((len(r) for r in rows if r is not None), default=0)
    lines = np.zeros((len(rows), width * 8), dtype=bool)
    for n, row in enumerate(rows):
        if row is not None:
            lines[n, : len(row) * 8] = np.unpackbits(np.frombuffer(row, dtype=np.uint8)) == 1
    raster.lines = lines
    return raster
