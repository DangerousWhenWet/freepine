"""Test cases for spike #4. Fonts are Debian system fonts (fonts-noto-core, fonts-dejavu-core)."""

from layout import Run, Style

NOTO = "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"
NOTO_B = "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"
ARABIC = "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"
DEVA = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"

CASES = {
    # name: (runs, box width mm)
    "mixed_9pt": (
        [Run("Part Number: ", Style(NOTO_B, 9)), Run("PN-004217-A rev C", Style(NOTO, 9))],
        30.0,
    ),
    "kerning_ligatures_8pt": (
        [Run("AVATAR Wave office affix: To Type, ffi fl. 0123456789", Style(NOTO, 8))],
        40.0,
    ),
    "tiny_6pt": (
        [Run("Bin 14 ", Style(NOTO_B, 6)), Run("M3x8 socket head cap screw, A2", Style(NOTO, 6))],
        25.0,
    ),
    "large_14pt": (
        [Run("Gridfinity ", Style(NOTO_B, 14)), Run("M4 nuts", Style(NOTO, 14))],
        45.0,
    ),
    "arabic_10pt": ([Run("رقم القطعة الجديدة", Style(ARABIC, 10, "rtl"))], 40.0),
    "devanagari_10pt": ([Run("भाग संख्या और विवरण", Style(DEVA, 10))], 40.0),
}
