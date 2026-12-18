import json

import pytest

from open_label.document.model import Media, PageSize
from open_label.printing import cups, windows
from open_label.printing.profiles import (
    BuiltinProfile,
    PrinterIdentity,
    ProfileError,
    ProfileStore,
    ProfileValues,
    builtin_profiles,
    media_key,
    resolve,
)

TAPE_24 = Media(kind="tape", width=70, height=24)
LINUX_D600 = PrinterIdentity(
    "PT-D600", "Brother PT-D600", "Brother PT-P700 Foomatic/ptouch-pt (recommended)", "linux"
)
WINDOWS_D600 = PrinterIdentity("Brother PT-D600", "Brother PT-D600", "Brother PT-D600", "windows")

# A PPD in the form the CUPS ptouch driver gives (written for this test, not copied).
PPD = """*PPD-Adobe: "4.3"
*Manufacturer: "Brother"
*ModelName:     "Brother PT-P700"
*NickName:      "Brother PT-P700 Foomatic/ptouch-pt (recommended)"
*FoomaticRIPOptionSetting Resolution=180dpi: " -r180x180"
*PageSize tz-12/12mm (TZ Tape): "<</PageSize[34 284]/ImagingBBox null>>setpagedevice"
*PageSize tz-24/24mm (TZ Tape): "<</PageSize[68 284]/ImagingBBox null>>setpagedevice"
*PageSize hs-24/23.6mm (HS Tube): "<</PageSize[67 284]/ImagingBBox null>>setpagedevice"
*ImageableArea tz-12/12mm (TZ Tape): "0 0 34 284"
*ImageableArea tz-24/24mm (TZ Tape): "0 0 68 284"
*ImageableArea hs-24/23.6mm (HS Tube): "0 0 67 284"
*PaperDimension tz-12/12mm (TZ Tape): "34 284"
*PaperDimension tz-24/24mm (TZ Tape): "68 284"
*PaperDimension hs-24/23.6mm (HS Tube): "67 284"
*PaperDimension Letter/US Letter: "612 792"
*ImageableArea Letter/US Letter: "18 36 594 756"
"""


def test_media_keys():
    assert media_key(TAPE_24) == "tape 24 mm"
    assert media_key(Media(width=62, height=29)) == "roll 62 x 29 mm"
    assert (
        media_key(Media(width=50, height=25, columns=2, pitch_x=53)) == "roll 50 x 25 mm, 2 across"
    )
    sheet = Media(
        kind="sheet",
        width=63.5,
        height=38.1,
        rows=7,
        columns=3,
        page=PageSize(width=210, height=297),
    )
    assert media_key(sheet) == "sheet 210 x 297 mm"


def test_built_in_profiles_load_and_match_by_platform_model_and_driver():
    profiles = builtin_profiles()
    assert {p.platform for p in profiles} == {"linux", "windows"}
    linux = resolve(LINUX_D600, TAPE_24)
    assert linux.builtin and linux.builtin.platform == "linux"
    assert (linux.offset_y, linux.margin_top, linux.margin_bottom) == (-3.7, 4.0, 3.5)
    assert linux.printable(TAPE_24) == pytest.approx((0.5, 4.0, 69.5, 16.5))
    windows_profile = resolve(WINDOWS_D600, TAPE_24)
    assert windows_profile.builtin and windows_profile.builtin.platform == "windows"
    assert windows_profile.offset_y == 0
    other = PrinterIdentity("Q", "Brother QL-800", "Brother QL-800", "linux")
    assert resolve(other, TAPE_24).builtin is None


def test_no_data_means_the_full_label_and_unknown():
    profile = resolve(LINUX_D600, Media(kind="tape", width=70, height=12))
    assert not profile.known
    assert profile.printable(Media(kind="tape", width=70, height=12)) == (0, 0, 70, 12)
    assert set(profile.sources.values()) == {"none"}


def test_layers_override_value_by_value(tmp_path):
    store = ProfileStore(tmp_path / "profiles.json")
    store.set("PT-D600", "tape 24 mm", ProfileValues(offset_y=-3.0))
    driver = ProfileValues(margin_left=0, margin_top=0, margin_right=0, margin_bottom=0)
    profile = resolve(LINUX_D600, TAPE_24, driver, store)
    assert profile.offset_y == -3.0 and profile.sources["offset_y"] == "user"
    assert profile.margin_top == 4.0 and profile.sources["margin_top"] == "built-in"
    assert profile.known

    builtins = [
        BuiltinProfile(
            name="x", platform="windows", model="nothing", driver=".", source="t", media={}
        )
    ]
    driver_only = resolve(LINUX_D600, TAPE_24, driver, None, builtins)
    assert driver_only.sources["margin_top"] == "driver" and driver_only.margin_top == 0


def test_user_values_are_stored_and_reset(tmp_path):
    path = tmp_path / "sub" / "profiles.json"
    store = ProfileStore(path)
    store.set("PT-D600", "tape 24 mm", ProfileValues(offset_x=0.5, margin_left=1))
    store.set("Other", "roll 62 x 29 mm", ProfileValues(margin_top=2))
    data = json.loads(path.read_text())
    assert data["version"] == 1
    assert data["profiles"][1]["values"] == {"margin_left": 1.0, "offset_x": 0.5}
    again = ProfileStore(path)
    assert again.get("PT-D600", "tape 24 mm") == ProfileValues(offset_x=0.5, margin_left=1)
    again.reset("PT-D600", "tape 24 mm")
    assert ProfileStore(path).get("PT-D600", "tape 24 mm") is None
    assert ProfileStore(path).get("Other", "roll 62 x 29 mm").margin_top == 2


def test_a_damaged_profile_file_is_reported(tmp_path):
    path = tmp_path / "profiles.json"
    path.write_text('{"version": 1, "profiles": [{"printer": "x"}]}')
    with pytest.raises(ProfileError, match="cannot be read"):
        ProfileStore(path)


def test_negative_margins_are_refused():
    with pytest.raises(ValueError):
        ProfileValues(margin_left=-1)


# ---------------------------------------------------------------- CUPS


def test_ppd_fields_and_the_tape_page():
    info = cups.parse_ppd(PPD)
    assert info.model_name == "Brother PT-P700"
    assert info.nick_name == "Brother PT-P700 Foomatic/ptouch-pt (recommended)"
    assert info.resolution == (180, 180)
    assert info.pages["tz-24"].width == 68 and info.pages["tz-24"].area == (0, 0, 68, 284)
    # 24 mm tape takes tz-24 (24.0 mm), not hs-24 (23.6 mm); the driver reports no margins
    assert cups.driver_report(info, TAPE_24) == ProfileValues(
        margin_left=0, margin_top=0, margin_right=0, margin_bottom=0
    )
    assert cups.driver_report(info, Media(kind="tape", width=70, height=36)) is None


def test_ppd_default_resolution_wins():
    info = cups.parse_ppd('*DefaultResolution: 300x600dpi\n*Resolution 203dpi/203: ""\n')
    assert info.resolution == (300, 600)


def test_ppd_margins_of_a_sheet_page():
    info = cups.parse_ppd(PPD)
    sheet = Media(
        kind="sheet",
        width=66.7,
        height=25.4,
        rows=10,
        columns=3,
        pitch_x=69.85,
        margin_left=4.8,
        margin_top=12.7,
        page=PageSize(width=215.9, height=279.4),
    )
    report = cups.driver_report(info, sheet)
    assert report.margin_left == pytest.approx(6.35)  # 18 pt
    assert report.margin_top == pytest.approx(12.7)  # 792 - 756 = 36 pt
    assert report.margin_bottom == pytest.approx(12.7)


def test_tape_page_margins_become_design_margins():
    page = {"left": 1, "top": 2, "right": 3, "bottom": 4}
    assert cups.tape_margins(page) == {
        "margin_top": 1,
        "margin_bottom": 3,
        "margin_left": 4,
        "margin_right": 2,
    }


def test_model_from_device_uri():
    assert cups.model_from_uri("usb://Brother/PT-D600?serial=A1B2C3") == "Brother PT-D600"
    assert cups.model_from_uri("usb://Brother%20Ind/QL-800") == "Brother Ind QL-800"
    assert cups.model_from_uri("ipp://printer.local/ipp/print") == ""


# ---------------------------------------------------------------- Windows


def test_windows_driver_report_from_device_caps():
    # Recorded from the Brother PT-D600 driver for 24 x 70 mm tape in landscape (#7).
    caps = {
        "LOGPIXELSX": 180,
        "LOGPIXELSY": 180,
        "PHYSICALWIDTH": 497,
        "PHYSICALHEIGHT": 170,
        "PHYSICALOFFSETX": 14,
        "PHYSICALOFFSETY": 21,
        "HORZRES": 469,
        "VERTRES": 128,
    }
    report = windows.driver_report(caps)
    assert report.margin_left == report.margin_right == pytest.approx(1.976, abs=0.001)
    assert report.margin_top == report.margin_bottom == pytest.approx(2.963, abs=0.001)
    builtin = resolve(WINDOWS_D600, TAPE_24)
    assert builtin.margin_top == pytest.approx(report.margin_top, abs=0.01)
