"""Windows GDI printers: what the driver reports (ADR-0021).

The page is set up so that device x is the design's x: tape is printed in landscape, so
x runs along the tape, as in the design (ADR-0017). Device and design axes then agree.
"""

from __future__ import annotations

from open_label.printing.profiles import ProfileValues

MM_PER_INCH = 25.4


def driver_report(caps: dict[str, int]) -> ProfileValues:
    """Margins from GetDeviceCaps values: LOGPIXELSX/Y, PHYSICALWIDTH/HEIGHT,
    PHYSICALOFFSETX/Y and HORZRES/VERTRES, all in device pixels."""
    mm_x = MM_PER_INCH / caps["LOGPIXELSX"]
    mm_y = MM_PER_INCH / caps["LOGPIXELSY"]
    left = caps["PHYSICALOFFSETX"]
    top = caps["PHYSICALOFFSETY"]
    right = caps["PHYSICALWIDTH"] - caps["HORZRES"] - left
    bottom = caps["PHYSICALHEIGHT"] - caps["VERTRES"] - top
    return ProfileValues(
        margin_left=round(max(0, left) * mm_x, 3),
        margin_top=round(max(0, top) * mm_y, 3),
        margin_right=round(max(0, right) * mm_x, 3),
        margin_bottom=round(max(0, bottom) * mm_y, 3),
    )
