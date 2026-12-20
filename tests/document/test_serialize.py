import json

import pytest

from open_label.document import FORMAT_VERSION, DocumentError, from_json, to_json
from open_label.document.model import LabelDocument, Media, TextElement


def test_round_trip_is_equal(package):
    document = package.document
    assert from_json(to_json(document)) == document


def test_output_is_canonical(package):
    text = to_json(package.document)
    assert text == to_json(from_json(text))
    assert text.endswith("}\n")
    data = json.loads(text)
    assert list(data)[:4] == ["format", "format_version", "document_id", "media"]
    assert data["format"] == "open-label"
    assert data["format_version"] == FORMAT_VERSION == 1
    assert list(data["elements"][0])[:6] == ["type", "id", "x", "y", "rotation", "width"]
    assert '\n  "media": {\n    "name": "",\n    "kind": "roll",\n    "width": 62.0,\n' in text


def test_none_fields_are_left_out(package):
    text = to_json(package.document)
    assert "null" not in text
    assert '"name": "Code and logo"' in text


def test_numbers_are_rounded_to_a_ten_thousandth():
    document = LabelDocument(media=Media(width=10.123456789, height=1 / 3))
    document.elements.append(TextElement(id="t", x=-0.00001, y=0.00005, width=1, height=1))
    data = json.loads(to_json(document))
    assert (data["media"]["width"], data["media"]["height"]) == (10.1235, 0.3333)
    assert (data["media"]["pitch_x"], data["media"]["pitch_y"]) == (10.1235, 0.3333)
    assert data["elements"][0]["x"] == 0.0
    assert '"x": 0.0,' in to_json(document)  # never -0.0


def test_non_ascii_text_is_kept_readable(package):
    package.document.elements[0].runs[0].text = "Größe: "
    assert "Größe" in to_json(package.document)


def test_to_json_checks_the_document(package):
    package.document.elements.append(TextElement(id="el-text", width=1, height=1))
    with pytest.raises(ValueError, match="duplicate ID"):
        to_json(package.document)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "not valid JSON"),
        ('{"format": "other", "format_version": 1}', "not an OpenLabel document"),
        ("[]", "not an OpenLabel document"),
        ('{"format": "open-label"}', "no valid format version"),
        ('{"format": "open-label", "format_version": "1"}', "no valid format version"),
        ('{"format": "open-label", "format_version": 1}', "not valid"),
        (
            '{"format": "open-label", "format_version": 1, "media": {"width": NaN, "height": 1}}',
            "not valid JSON",
        ),
    ],
)
def test_bad_json_is_refused(text, message):
    with pytest.raises(DocumentError, match=message):
        from_json(text)


def test_strings_are_not_coerced_to_numbers():
    text = '{"format": "open-label", "format_version": 1, "media": {"width": "5", "height": 1}}'
    with pytest.raises(DocumentError, match="not valid"):
        from_json(text)
