"""Timing of the naive spike layout. Usage: python perf.py"""

import time

from cases import NOTO, NOTO_B
from layout import Run, Style, layout


def t(fn, n):
    t0 = time.perf_counter()
    for _ in range(n):
        fn()
    return (time.perf_counter() - t0) / n * 1000


label = [Run("Part Number: ", Style(NOTO_B, 9)), Run("PN-004217-A", Style(NOTO, 9))]
para = [
    Run("Inspection note: ", Style(NOTO_B, 7)),
    Run(
        ("Check torque on all M4 fasteners before shipping and record the value. " * 4),
        Style(NOTO, 7),
    ),
]
print(
    f"label text (25 chars), 30 mm box:      {t(lambda: layout(label, 30), 200):7.2f} ms per layout"
)
print(
    f"paragraph ({sum(len(r.text) for r in para)} chars), 60 mm box:   {t(lambda: layout(para, 60), 5):7.2f} ms per layout"
)
t0 = time.perf_counter()
for i in range(1000):
    layout([Run("Part Number: ", Style(NOTO_B, 9)), Run(f"PN-{i:06d}-A", Style(NOTO, 9))], 30)
print(f"batch of 1000 records (label text):    {(time.perf_counter() - t0) * 1000:7.0f} ms total")
