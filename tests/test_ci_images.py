"""Issue #278: ci.yml names each CI image by the hash of its Dockerfile, so a changed
Dockerfile cannot go unnoticed with an old image."""

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
IMAGES = ROOT / ".gitea" / "ci-images"
CI = ROOT / ".gitea" / "workflows" / "ci.yml"


def tag(name: str) -> str:
    """The tag that build.sh gives: the name and the start of the SHA-256, without CRs."""
    text = (IMAGES / f"{name}.Dockerfile").read_bytes().replace(b"\r", b"")
    return f"{name}-{hashlib.sha256(text).hexdigest()[:12]}"


@pytest.mark.parametrize("name", ["test", "package"])
def test_ci_yml_uses_the_image_of_the_current_dockerfile(name):
    used = re.findall(rf"open-label-ci:({name}-[0-9a-f]+)", CI.read_text(encoding="utf-8"))
    assert used == [tag(name)], (
        f"{name}.Dockerfile changed: build and push its image with .gitea/ci-images/build.sh"
        f" (docs/ci-setup.md, CI images), then use the tag {tag(name)} in ci.yml."
    )


def test_every_dockerfile_has_a_job():
    names = sorted(p.name.removesuffix(".Dockerfile") for p in IMAGES.glob("*.Dockerfile"))
    assert names == ["package", "test"]
