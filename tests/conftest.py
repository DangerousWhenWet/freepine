import keyring
import keyring.backend
import numpy as np
import pytest
import skia


class MemoryKeyring(keyring.backend.KeyringBackend):
    """Passwords in memory: tests never use the system keyring."""

    priority = 1

    def __init__(self) -> None:
        super().__init__()
        self.passwords: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.passwords.get((service, username))

    def set_password(self, service, username, password):
        self.passwords[(service, username)] = password

    def delete_password(self, service, username):
        self.passwords.pop((service, username), None)


@pytest.fixture(autouse=True)
def memory_keyring():
    fake = MemoryKeyring()
    keyring.set_keyring(fake)
    return fake


@pytest.fixture(autouse=True)
def app_data(tmp_path, monkeypatch):
    """Tests never write to the real app data folder (recovery copies, media)."""
    folder = tmp_path / "app-data"
    monkeypatch.setenv("FREEPINE_DATA_DIR", str(folder))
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


class FakePrinting:
    """A print backend with made-up printers. Records the jobs it gets."""

    name = "fake"

    def __init__(self, printers=None, default=None, unavailable=None, profile=None, dpi=180):
        from freepine.printing.cups import PrinterState

        self.unavailable = unavailable
        self.states = [PrinterState(q, "idle", True) for q in (printers or [])]
        self._default = default
        self._profile = profile  # values for the resolved profile, or None for unknown
        self.dpi = dpi
        self.jobs: list[dict] = []
        self.fail: str | Exception | None = None
        self.black_only = False

    def refresh(self):
        pass

    def printers(self):
        return list(self.states)

    def default(self):
        return self._default

    def resolution(self, queue):
        return self.dpi

    def profile(self, queue, media, store):
        from freepine.printing.profiles import PrinterIdentity, ProfileValues, resolve

        printer = PrinterIdentity(queue, "Fake", "fake", "linux")
        driver = ProfileValues(**self._profile) if self._profile else None
        profile = resolve(printer, media, driver, store, builtins=[])
        profile.black_only = self.black_only
        return profile

    def media_problem(self, queue, media):
        return None

    def print(self, queue, scenes, media, fonts, title, profile, slots=None):
        from freepine.printing import compose
        from freepine.printing.cups import PrintError
        from freepine.printing.jobs import JobResult

        if isinstance(self.fail, Exception):
            raise self.fail
        if self.fail:
            raise PrintError(self.fail)
        slots = slots or compose.FIRST_SLOT
        pages = compose.pages(scenes, media, profile, tape_page_across=True, slots=slots)
        self.jobs.append(
            {"queue": queue, "labels": len(scenes), "title": title, "scenes": scenes,
             "slots": slots, "pages": pages}
        )  # fmt: skip
        return JobResult(f"{queue}-{len(self.jobs)}", profile, len(pages), len(scenes))


@pytest.fixture(autouse=True)
def patient_should_see(monkeypatch):
    """`User.should_see` waits 2 s, not 0.3 s. A print writes the label state file
    before and after it is sent, and the Windows runner can need longer (#315). A check
    that passes returns at once."""
    from nicegui.testing import User

    original = User.should_see

    async def should_see(self, *args, retries: int = 20, **kwargs):
        await original(self, *args, retries=retries, **kwargs)

    monkeypatch.setattr(User, "should_see", should_see)


@pytest.fixture(autouse=True)
def quick_state_files(monkeypatch):
    """Label state files are not flushed to the disk in tests: it is slow on Windows."""
    monkeypatch.setattr("freepine.printing.state.DURABLE", False)


@pytest.fixture(autouse=True)
def printing(monkeypatch):
    """The app never reaches the real printing system in tests. Tests can replace it."""
    fake = FakePrinting()
    monkeypatch.setattr("freepine.printing.jobs.make_backend", lambda: fake)
    return fake
