import numpy as np
import pytest
import skia


@pytest.fixture(autouse=True)
def app_data(tmp_path, monkeypatch):
    """Tests never write to the real app data folder (recovery copies, media)."""
    folder = tmp_path / "app-data"
    monkeypatch.setenv("OPEN_LABEL_DATA_DIR", str(folder))
    return folder


def _png_gray(png: bytes) -> np.ndarray:
    """The red channel of a PNG as a 2D array."""
    image = skia.Image.MakeFromEncoded(png)
    out = np.zeros((image.height(), image.width(), 4), np.uint8)
    info = skia.ImageInfo.Make(
        image.width(), image.height(), skia.kRGBA_8888_ColorType, skia.kUnpremul_AlphaType
    )
    assert image.readPixels(info, out, out.strides[0])
    return out[:, :, 0]


@pytest.fixture(scope="session")
def png_gray():
    """Decode a PNG to gray pixels. readPixels into a zeroed buffer, checked for success:
    skia-python's toarray() returned garbage in some runs."""
    return _png_gray
