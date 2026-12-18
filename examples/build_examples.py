"""Write the example documents in this folder. Run again after a format change.

Usage: python examples/build_examples.py
"""

from pathlib import Path

from open_label.document.model import (
    LiteralRun,
    StyleOverride,
    TextElement,
    TextStyle,
    VariableRun,
)
from open_label.session import DocumentSession

HERE = Path(__file__).parent


def part_label() -> None:
    """The vertical-slice label: "**Part Number:** {PartNumber}" on 12 mm tape."""
    session = DocumentSession.new(50, 12)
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
            width=46,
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
            width=46,
            height=5,
            style=TextStyle(size=7),
            vertical_align="bottom",
            runs=[VariableRun(variable=description.id)],
        ),
    ]
    session.save()


if __name__ == "__main__":
    part_label()
