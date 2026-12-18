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


if __name__ == "__main__":
    part_label()
