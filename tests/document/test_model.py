import math

import pytest
from pydantic import ValidationError

from open_label.document import LabelDocument, new_id
from open_label.document.model import (
    GroupElement,
    ImageElement,
    LabelSize,
    TextElement,
    Variable,
    VariableRun,
)


def doc(**kwargs) -> LabelDocument:
    return LabelDocument(label=LabelSize(width=50, height=25), **kwargs)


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
            {"label": {"width": 1, "height": 1}, "elements": [{"type": "blob", "id": "a"}]}
        )
