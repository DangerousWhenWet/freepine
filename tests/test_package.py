import re

import open_label


def test_version_is_pep440():
    assert re.fullmatch(r"\d+\.\d+\.\d+((a|b|rc)\d+)?(\.dev\d+)?", open_label.__version__)


def test_packaged_version_uses_only_the_build_commit(tmp_path, monkeypatch):
    from open_label import revision

    monkeypatch.setattr(revision.sys, "frozen", True, raising=False)
    monkeypatch.setattr(revision.sys, "executable", str(tmp_path / "open-label"))
    assert revision.display_version() == open_label.__version__
    stamp = tmp_path / "commit.txt"
    stamp.write_text("0123456789" * 4 + "\n", encoding="ascii")
    assert revision.display_version() == f"{open_label.__version__} (01234567)"
    stamp.write_text("invalid", encoding="ascii")
    assert revision.display_version() == open_label.__version__


def test_source_version_without_a_checkout(tmp_path):
    from open_label.revision import checkout_commit

    assert checkout_commit(tmp_path) == ""
