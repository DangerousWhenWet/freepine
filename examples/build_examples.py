"""Write the example documents in this folder. Run again after a format change.

Usage: python examples/build_examples.py
"""

from pathlib import Path

from open_label.document.model import (
    BarcodeElement,
    LiteralRun,
    Media,
    StyleOverride,
    TextElement,
    TextStyle,
    VariablePart,
    VariableRun,
)
from open_label.session import DocumentSession

HERE = Path(__file__).parent


def part_label() -> None:
    """The vertical-slice label on 12 mm tape: "**Part Number:** {PartNumber}", the
    description, and a QR code with the part number."""
    session = DocumentSession.new(Media(kind="tape", width=50, height=12, name="12 mm tape"))
    session.save(HERE / "part-label.olabel")
    parts = session.link_csv(HERE / "parts.csv", name="Parts")
    # Fixed IDs, and no absolute path: the file is the same on every machine.
    parts.id, parts.absolute_path = "parts", None
    session.refresh()
    part = session.bind("PartNumber", parts, "PartNumber")
    part.id = "part-number"
    description = session.bind("Description", parts, "Description")
    description.id = "description"
    session.document.elements += [
        TextElement(
            id="part-number-text",
            x=2,
            y=1,
            width=38,
            height=5,
            style=TextStyle(size=9),
            runs=[
                LiteralRun(text="Part Number: ", style=StyleOverride(weight=700)),
                VariableRun(variable=part.id),
            ],
        ),
        TextElement(
            id="description-text",
            x=2,
            y=6,
            width=38,
            height=5,
            style=TextStyle(size=7),
            vertical_align="bottom",
            runs=[VariableRun(variable=description.id)],
        ),
        # 21 + 2 x 4 modules of 0.3 mm: 8.7 mm. At 180 dpi a module snaps to 2 dots.
        BarcodeElement(
            id="part-number-qr",
            x=40.8,
            y=1.65,
            symbology="qr",
            data=[VariablePart(variable=part.id)],
            module_size=0.3,
            quiet_zone=4,
        ),
    ]
    session.save()


def part_label_24mm() -> None:
    """The vertical-slice label on 24 mm tape, 70 mm long, for test prints on the PT-D600.

    Everything that prints is inside the measured printable band of the PT-D600 on Linux
    (issue #85: 4.0 to 20.5 mm across the tape). The QR code's quiet zone may lie outside it.
    """
    session = DocumentSession.new(Media(kind="tape", width=70, height=24, name="24 mm tape"))
    session.save(HERE / "part-label-24mm.olabel")
    parts = session.link_csv(HERE / "parts.csv", name="Parts")
    parts.id, parts.absolute_path = "parts", None
    session.refresh()
    part = session.bind("PartNumber", parts, "PartNumber")
    part.id = "part-number"
    description = session.bind("Description", parts, "Description")
    description.id = "description"
    module = 4 * 25.4 / 180  # 4 dots at 180 dpi
    side = (21 + 2 * 4) * module  # QR version 1 with its quiet zone: 16.4 mm
    session.document.elements += [
        TextElement(
            id="part-number-text",
            x=3,
            y=5,
            width=47,
            height=6.5,
            style=TextStyle(size=12),
            runs=[
                LiteralRun(text="Part Number: ", style=StyleOverride(weight=700)),
                VariableRun(variable=part.id),
            ],
        ),
        TextElement(
            id="description-text",
            x=3,
            y=12.5,
            width=47,
            height=6.5,
            style=TextStyle(size=11),
            runs=[VariableRun(variable=description.id)],
        ),
        BarcodeElement(
            id="part-number-qr",
            x=round(70 - 1.5 - side, 2),
            y=round((24 - side) / 2, 2),
            symbology="qr",
            data=[VariablePart(variable=part.id)],
            module_size=round(module, 4),
            quiet_zone=4,
        ),
    ]
    session.save()


if __name__ == "__main__":
    part_label()
    part_label_24mm()
