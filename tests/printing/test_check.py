from open_label.document.model import (
    BarcodeElement,
    LabelDocument,
    LineElement,
    LiteralPart,
    LiteralRun,
    Media,
    ShapeElement,
    TextElement,
)
from open_label.printing.check import element_name, preflight
from open_label.printing.profiles import PrinterIdentity, Profile
from open_label.printing.settings import PrintSettings
from open_label.render.scene import build_scene
from open_label.text.fonts import default_library

FONTS = default_library()
PRINTER = PrinterIdentity("PT-D600", "Brother PT-D600", "ptouch", "linux")
TAPE = Media(kind="tape", width=70, height=24)


def known(**margins) -> Profile:
    profile = Profile(PRINTER, "tape 24 mm", **margins)
    for name in margins:
        profile.sources[name] = "built-in"
    return profile


def check(elements, profile):
    document = LabelDocument(media=TAPE, elements=elements)
    return preflight(document, build_scene(document, None, FONTS, 180), profile)


def rect(id, x, y, w, h, **kw):
    return ShapeElement(id=id, shape="rectangle", x=x, y=y, width=w, height=h, **kw)


def test_elements_inside_the_printable_area_are_fine():
    profile = known(margin_top=3.7, margin_bottom=3.3)
    assert check([rect("a", 10, 4, 50, 16)], profile) == []


def test_reaching_past_an_edge_says_how_far_and_where():
    profile = known(margin_top=3.7, margin_bottom=3.3, margin_left=2, margin_right=2)
    (problem,) = check([rect("a", 1, 2, 10, 5, name="Logo box")], profile)
    assert problem.element_id == "a"
    assert (
        problem.message == '"Logo box" reaches past the printable area (1.0 mm left, 1.7 mm top).'
    )


def test_wholly_outside_and_small_overlaps():
    profile = known(margin_top=3.7, margin_bottom=3.3)
    problems = check([rect("a", 10, 0.5, 5, 3), rect("b", 10, 3.68, 5, 5)], profile)
    assert [p.message for p in problems] == ["Rectangle is outside the printable area."]


def test_a_barcode_quiet_zone_may_reach_into_the_margin():
    module = 4 * 25.4 / 180  # 4 dots at 180 dpi: snapping keeps it
    code = BarcodeElement(
        id="q", symbology="qr", x=10, y=0, module_size=module, data=[LiteralPart(text="A")]
    )
    profile = known(margin_top=3.7, margin_bottom=3.3)
    # quiet zone 4 modules = 2.26 mm: the bars start at y = 2.26, inside the 3.7 mm margin
    (problem,) = check([code], profile)
    assert problem.message == "Barcode reaches past the printable area (1.4 mm top)."
    code.y = 1.6  # bars at 3.86: only the quiet zone is in the margin
    assert check([code], profile) == []


def test_an_unknown_printable_area_is_reported_once():
    (problem,) = check([rect("a", 0, 0, 70, 24)], Profile(PRINTER, "tape 24 mm"))
    assert problem.message.startswith("The printable area of PT-D600 for tape 24 mm is not known.")


def test_element_names():
    text = TextElement(
        id="t", x=0, y=0, width=5, height=5, runs=[LiteralRun(text="Part  Number: long text here")]
    )
    assert element_name(text) == 'Text "Part Number: long te…"'
    assert element_name(LineElement(id="l", x=0, y=0, dx=1, dy=0)) == "Line"
    assert element_name(rect("r", 0, 0, 1, 1)) == "Rectangle"


def test_print_settings_remember_the_last_printer(tmp_path):
    path = tmp_path / "s" / "print-settings.json"
    PrintSettings(path).remember("tape 24 mm", "PT-D600")
    assert PrintSettings(path).last_printer == {"tape 24 mm": "PT-D600"}
    path.write_text("not json")
    assert PrintSettings(path).last_printer == {}


def test_the_24mm_example_prints_whole_on_the_pt_d600():
    """examples/part-label-24mm.olabel stays inside the measured band (#83), every record."""
    from pathlib import Path

    from open_label.printing.profiles import resolve
    from open_label.session import DocumentSession

    path = Path(__file__).parents[2] / "examples" / "part-label-24mm.olabel"
    session = DocumentSession.open(path)
    profile = resolve(PRINTER, session.document.media, None, None)
    assert profile.known and profile.builtin is not None
    count = session.data.record_count("parts")
    assert count == 4
    for record in range(count):
        values = session.data.values(record)
        scene = build_scene(session.document, values, FONTS, 180)
        assert preflight(session.document, scene, profile) == []
        assert len(scene.find("part-number-text").text.lines) == 1
