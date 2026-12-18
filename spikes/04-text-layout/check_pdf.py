"""Compare glyph origins in the PDF with the layout (test-only; PyMuPDF is AGPL, never a dependency).

Usage: python check_pdf.py OUTDIR
"""

import json
import sys
from pathlib import Path

import pymupdf

MARGIN = 2.0
PT_TO_MM = 25.4 / 72

out = Path(sys.argv[1])
report = json.loads((out / "layout.json").read_text())
doc = pymupdf.open(out / "cases.pdf")
for (name, case), page in zip(report.items(), doc, strict=True):
    expected = [(g[1], g[2], g[3]) for ln in case["lines"] for g in ln["glyphs"]]
    got = []
    for span in page.get_texttrace():
        for ch in span["chars"]:
            gid, (x, y) = ch[1], ch[2]
            got.append((gid, x * PT_TO_MM - MARGIN, y * PT_TO_MM - MARGIN))
    # PDF may drop glyphs with no outline (spaces); match by order on gids
    gi = iter(got)
    errs, missing = [], 0
    for gid, x, y in expected:
        for g in gi:
            if g[0] == gid:
                errs.append(max(abs(g[1] - x), abs(g[2] - y)))
                break
        else:
            missing += 1
            break
    fonts = sorted({f[3] for f in page.get_fonts()})
    print(
        f"{name:24s} glyphs {len(expected):3d} matched {len(errs):3d} "
        f"max err {max(errs) * 1000:7.3f} um  fonts {fonts}"
    )
