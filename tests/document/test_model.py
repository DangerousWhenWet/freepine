import math

import pytest
from pydantic import ValidationError

from open_label.document import LabelDocument, new_id
from open_label.document.model import (
    GroupElement,
    ImageElement,
    Media,
    PageSize,
    TextElement,
    Variable,
    VariableRun,
)


def doc(**kwargs) -> LabelDocument:
    return LabelDocument(media=Media(width=50, height=25), **kwargs)


def test_new_ids_are_unique():
    assert len({new_id() for _ in range(10_000)}) == 10_000


def test_walk_is_depth_first_in_stacking_order(package):
    assert [e.id for e in package.document.walk()] == ["el-text", "el-group", "el-qr", "el-logo"]
    assert package.document.find("el-logo").width == 6
    assert package.document.find("nope") is None


def test_duplicate_ids_are_rejected():
    a = TextElement(id="same", width=10, height=5)
    b = TextElement(id="same", width=10, height=5)
    with pytest.raises(ValidationError, match="duplicate ID 'same'"):
        doc(elements=[a, GroupElement(children=[b])])


def test_ids_are_unique_across_kinds():
    with pytest.raises(ValidationError, match="duplicate ID"):
        doc(
            variables=[Variable(id="x1", name="A")],
            elements=[TextElement(id="x1", width=10, height=5)],
        )


def test_unknown_variable_reference_is_rejected():
    text = TextElement(width=10, height=5, runs=[VariableRun(variable="missing")])
    with pytest.raises(ValidationError, match="unknown variable 'missing'"):
        doc(elements=[text])


def test_unknown_source_reference_is_rejected():
    with pytest.raises(ValidationError, match="unknown source"):
        doc(variables=[Variable(name="A", source="nope", column="A")])


def test_source_and_column_go_together():
    with pytest.raises(ValidationError, match="source and column"):
        Variable(name="A", column="A")


def test_unlisted_asset_is_rejected():
    image = ImageElement(width=5, height=5, asset="0" * 64)
    with pytest.raises(ValidationError, match="unlisted asset"):
        doc(elements=[image])


def test_check_finds_problems_added_after_construction(package):
    package.document.elements.append(TextElement(id="el-text", width=1, height=1))
    with pytest.raises(ValueError, match="duplicate ID"):
        package.document.check()


@pytest.mark.parametrize("value", [0, -1, math.nan, math.inf])
def test_sizes_must_be_positive_and_finite(value):
    with pytest.raises(ValidationError):
        TextElement(width=value, height=5)


def test_positions_must_be_finite():
    with pytest.raises(ValidationError):
        TextElement(x=math.nan, width=5, height=5)


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError, match="extra"):
        TextElement(width=5, height=5, colour="red")


def test_unknown_element_type_is_rejected():
    with pytest.raises(ValidationError):
        LabelDocument.model_validate(
            {"media": {"width": 1, "height": 1}, "elements": [{"type": "blob", "id": "a"}]}
        )


# ---------------------------------------------------------------- media


def sheet(**changes):
    values = dict(
        kind="sheet",
        width=63.5,
        height=38.1,
        columns=3,
        rows=7,
        page=PageSize(width=210, height=297),
        margin_left=7.2,
        margin_top=15.1,
        pitch_x=66.0,
        pitch_y=38.1,
    )
    return Media(**{**values, **changes})


def test_pitch_defaults_to_the_label_size():
    media = Media(width=62, height=29)
    assert (media.kind, media.pitch_x, media.pitch_y, media.columns) == ("roll", 62, 29, 1)


def test_a_sheet_layout_must_fit_its_page():
    assert sheet().rows == 7  # 21 labels on A4
    with pytest.raises(ValidationError, match="do not fit on the page"):
        sheet(rows=8)
    with pytest.raises(ValidationError, match="do not fit on the page"):
        sheet(margin_left=20)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (dict(width=50, height=30, pitch_x=40), "labels would overlap"),
        (dict(width=50, height=30, corner_radius=16), "half the label size"),
        (dict(kind="sheet", width=50, height=30), "needs a page size"),
        (dict(kind="roll", width=50, height=30, rows=2), "has no page size or rows"),
        (dict(kind="tape", width=50, height=12, columns=2), "Tape has one column"),
        (dict(width=50, height=30, columns=0), "greater than or equal to 1"),
    ],
)
def test_impossible_media_is_refused(values, message):
    with pytest.raises(ValidationError, match=message):
        Media(**values)
