import struct
import zlib

import pytest

from open_label.document import DocumentPackage, LabelDocument
from open_label.document.model import (
    BarcodeElement,
    CsvSource,
    GroupElement,
    ImageElement,
    LabelSize,
    LiteralPart,
    LiteralRun,
    StyleOverride,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)


def tiny_png() -> bytes:
    """A valid 2 x 2 black and white PNG."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 2, 2, 8, 0, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x00\xff\x00\xff\x00")
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


def slice_package() -> DocumentPackage:
    """The vertical-slice label: bold literal plus token, a bound QR code, a logo, a group."""
    source = CsvSource(id="src-parts", name="Parts", path="parts.csv")
    part = Variable(
        id="var-part", name="PartNumber", source=source.id, column="PN", provisional="PN-0001"
    )
    package = DocumentPackage(LabelDocument(label=LabelSize(width=62, height=29)))
    document = package.document
    document.sources.append(source)
    document.variables.append(part)
    logo = package.add_asset(tiny_png(), "image/png", "logo.png")
    document.elements += [
        TextElement(
            id="el-text",
            x=2,
            y=2,
            width=40,
            height=10,
            runs=[
                LiteralRun(text="Part Number: ", style=StyleOverride(weight=700)),
                VariableRun(variable=part.id),
            ],
        ),
        GroupElement(
            id="el-group",
            name="Code and logo",
            x=44,
            y=2,
            rotation=90,
            children=[
                BarcodeElement(
                    id="el-qr",
                    symbology="qr",
                    data=[LiteralPart(text="PN:"), VariablePart(variable=part.id)],
                    module_size=0.5,
                    quiet_zone=4,
                ),
                ImageElement(id="el-logo", x=0, y=14, width=6, height=6, asset=logo.sha256),
            ],
        ),
    ]
    return package


@pytest.fixture
def package() -> DocumentPackage:
    return slice_package()
