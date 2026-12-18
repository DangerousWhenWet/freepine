"""Issue #86: the edge of the printable area on the canvas."""

from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.document.model import Media
from open_label.printing.compose import safe_area
from open_label.printing.profiles import PrinterIdentity, Profile
from open_label.printing.settings import PrintSettings

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label-24mm.olabel"
PRINTER = PrinterIdentity("PT-D600", "Brother PT-D600", "ptouch", "linux")
TAPE = Media(kind="tape", width=70, height=24)


def known(media_key: str, **values) -> Profile:
    profile = Profile(PRINTER, media_key, **values)
    for name in values:
        profile.sources[name] = "built-in"
    return profile


def test_safe_area_of_tape_has_lines_only_where_there_is_a_margin():
    area = safe_area(TAPE, known("tape 24 mm", margin_top=3.7, margin_bottom=3.3))
    assert area == {
        "x": 0.0, "y": 3.7, "w": 70.0, "h": pytest.approx(17.0), "sides": [False, True, False, True]
    }  # fmt: skip
    assert safe_area(TAPE, Profile(PRINTER, "tape 24 mm")) is None  # not known
    assert safe_area(TAPE, known("tape 24 mm", margin_top=0)) is None  # all of it prints


def test_safe_area_of_a_sheet_prints_in_every_slot():
    sheet = Media(
        kind="sheet", width=80, height=40, columns=2, rows=3, page={"width": 200, "height": 160},
        margin_left=15, margin_top=10, pitch_x=90, pitch_y=50,
    )  # fmt: skip
    area = safe_area(sheet, known("sheet 200 x 160 mm", margin_left=20, margin_top=5))
    assert area == {"x": 5.0, "y": 0.0, "w": 75.0, "h": 40.0, "sides": [True, False, False, False]}


@pytest.fixture(autouse=True)
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


def printable(user: User):
    (canvas,) = user.find(marker="label-canvas").elements
    return canvas.scene["printable"]


async def test_show_the_printable_area_and_choose_the_printer(printing):
    printing.states = type(printing)(printers=["Office", "PT-D600"]).states
    printing._default = "PT-D600"
    printing._profile = dict(margin_left=0, margin_top=3.7, margin_right=0, margin_bottom=3.3)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        assert printable(user)["sides"] == [False, True, False, True]  # on by default
        user.find(marker="printable").click()
        await user.should_see(marker="printable-printer-PT-D600")  # the default is chosen

        printing._profile = None  # Office: the printable area is not known
        user.find(marker="printable-printer-Office").click()
        assert PrintSettings().last_printer == {"tape 24 mm": "Office"}
        assert printable(user) is None
        await user.should_see("The printable area of Office for tape 24 mm is not known.")

    async with user_simulation(root=app.root) as user:  # remembered on this machine
        printing._profile = dict(margin_left=0, margin_top=3.7, margin_right=0, margin_bottom=3.3)
        await user.open("/")
        assert printable(user)["y"] == 3.7
        user.find(marker="printable").click()
        user.find(marker="printable-toggle").click()
        assert printable(user) is None
        assert not PrintSettings().show_printable


async def test_turned_off_it_stays_off(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing._profile = dict(margin_left=0, margin_top=3.7, margin_right=0, margin_bottom=3.3)
    PrintSettings().set_show_printable(False)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        assert printable(user) is None
        user.find(marker="printable-printer-PT-D600").click()  # choosing a printer turns it on
        assert printable(user) is not None


def test_a_settings_file_from_before_keeps_the_default(tmp_path):
    path = tmp_path / "print-settings.json"
    path.write_text('{"last_printer": {"tape 24 mm": "PT-D600"}}')
    assert PrintSettings(path).show_printable


async def test_without_printers_nothing_is_shown(printing):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        assert printable(user) is None
        user.find(marker="printable").click()
        await user.should_see("No printers are installed.")
