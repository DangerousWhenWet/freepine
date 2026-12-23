import json
import os
import subprocess
import sys

import pytest

from freepine.__main__ import main
from freepine.document import save


@pytest.fixture
def saved(tmp_path):
    from freepine.document import DocumentPackage, LabelDocument
    from freepine.document.model import Asset, ImageElement, Media

    package = DocumentPackage(LabelDocument(media=Media(width=62, height=29)))
    asset = package.add_asset(b"<svg/>", "image/svg+xml", "logo.svg")
    package.document.elements.append(ImageElement(id="img", width=5, height=5, asset=asset.sha256))
    assert isinstance(asset, Asset)
    path = tmp_path / "label.fpine"
    save(package, path)
    return path, asset


def test_dump_prints_document_and_assets(saved, capsys):
    path, asset = saved
    assert main(["dump", str(path)]) == 0
    out = capsys.readouterr().out
    text, _, assets = out.partition("}\nasset ")
    assert json.loads(text + "}")["elements"][0]["id"] == "img"
    assert assets == f"{asset.sha256} image/svg+xml 6 logo.svg\n"


def test_a_console_that_cannot_show_a_character(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "freepine", "validate", str(tmp_path / "\u4e2d.fpine")],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"},
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert b"\\u4e2d.fpine cannot be opened" in result.stdout


def test_dump_reports_a_bad_file(tmp_path, capsys):
    path = tmp_path / "bad.fpine"
    path.write_bytes(b"nope")
    assert main(["dump", str(path)]) == 1
    assert "not a ZIP" in capsys.readouterr().err


def test_dump_does_not_start_the_ui(saved):
    """Git runs `freepine dump` for every diff, so it must stay light."""
    path, _ = saved
    code = (
        "import sys; from freepine.__main__ import main; main(['dump', sys.argv[1]]); "
        "assert 'nicegui' not in sys.modules, 'nicegui imported'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
