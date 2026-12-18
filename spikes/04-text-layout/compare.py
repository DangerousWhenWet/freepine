"""Print Python layout vs browser layout, line by line. Usage: python compare.py OUTDIR"""

import json
import sys
from pathlib import Path

out = Path(sys.argv[1])
py = json.loads((out / "layout.json").read_text())
br = json.loads((out / "browser.json").read_text())
for name in py:
    pl, bl = py[name]["lines"], br[name]
    same = [a["text"].rstrip() for a in pl] == [b["text"].rstrip() for b in bl]
    print(f"{name}: {'same line breaks' if same else 'DIFFERENT line breaks'}")
    for i in range(max(len(pl), len(bl))):
        a = pl[i] if i < len(pl) else None
        b = bl[i] if i < len(bl) else None
        at = a["text"].rstrip() if a else "-"
        bt = b["text"].rstrip() if b else "-"
        if a and b and at == bt:
            print(
                f"   {at!r:40s} py {a['width_mm']:8.4f}  browser {b['width_mm']:8.4f}  "
                f"diff {1000 * (b['width_mm'] - a['width_mm']):+7.1f} um"
            )
        else:
            print(f"   py {at!r} | browser {bt!r}")
