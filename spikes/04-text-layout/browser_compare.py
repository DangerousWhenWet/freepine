"""Lay out the spike cases with the browser's own text engine (Qt WebEngine) and compare.

Run with the project venv (PySide6). Usage: python browser_compare.py OUTDIR
"""

import json
import sys
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWidgets import QApplication

SCALE = 20  # CSS px per mm: large, so pixel rounding stays small
out = Path(sys.argv[1])
cases = json.loads((out / "cases_browser.json").read_text())
fonts = sorted({r["font"] for c in cases.values() for r in c["runs"]})
fam = {f: f"F{i}" for i, f in enumerate(fonts)}
css = "".join(f"@font-face{{font-family:{fam[f]};src:url('file://{f}')}}" for f in fonts)
boxes = []
for name, c in cases.items():
    spans = "".join(
        f'<span style="font-family:{fam[r["font"]]};font-size:{r["size"] * 25.4 / 72 * SCALE}px">'
        f"{r['text']}</span>"
        for r in c["runs"]
    )
    d = c["runs"][0]["dir"]
    boxes.append(
        f'<div id="{name}" dir="{d}" style="width:{c["width"] * SCALE}px;'
        f'white-space:normal;line-height:normal;text-align:left">{spans}</div>'
    )
html = f"<html><head><style>{css} body{{margin:0}} div{{margin:0 0 40px 0}}</style></head><body>{''.join(boxes)}</body></html>"
js = (
    """
(async () => {
  await document.fonts.ready;
  const S = %d, res = {};
  for (const div of document.querySelectorAll('div')) {
    const top = div.getBoundingClientRect().top, left = div.getBoundingClientRect().left;
    const lines = [];  // group characters by their rect top
    const walker = document.createTreeWalker(div, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      for (let i = 0; i < node.length; i++) {
        const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + 1);
        const rect = r.getBoundingClientRect();
        if (!rect.width && node.data[i] !== ' ') continue;
        let line = lines.find(l => Math.abs(l.top - rect.top) < 1);
        if (!line) { line = {top: rect.top, text: '', l: 1e9, r: -1e9}; lines.push(line); }
        line.text += node.data[i];
        if (node.data[i] !== ' ') { line.l = Math.min(line.l, rect.left); line.r = Math.max(line.r, rect.right); }
      }
    }
    // canvas measureText of each whole line, same fonts
    res[div.id] = lines.map(l => ({text: l.text, width_mm: (l.r - l.l) / S, top_mm: (l.top - top) / S}));
  }
  return JSON.stringify(res);
})()
"""
    % SCALE
)

app = QApplication(sys.argv)
page = QWebEnginePage()
page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)


def done(result):
    (out / "browser.json").write_text(result or "null")
    app.quit()


def loaded(ok):
    # runJavaScript does not await promises: poll a global instead
    page.runJavaScript("window.__r = null; (" + js.strip() + ").then(r => window.__r = r);")
    poll = QTimer(app)
    poll.timeout.connect(
        lambda: page.runJavaScript("window.__r", lambda r: r and (poll.stop(), done(r)))
    )
    poll.start(100)


page.loadFinished.connect(loaded)
(out / "browser.html").write_text(html)
page.load(QUrl.fromLocalFile(str(out / "browser.html")))
QTimer.singleShot(20000, lambda: (print("timeout"), app.quit()))
app.exec()
