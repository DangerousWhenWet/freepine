"""Print jobs: labels to a printer through its OS driver (ADR-0010, ADR-0021)."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from freepine.document.model import Media
from freepine.printing import compose, cups
from freepine.printing.profiles import Profile, ProfileStore, resolve
from freepine.render.scene import Scene
from freepine.render.skia_output import pages_to_pdf
from freepine.text.fonts import FontLibrary

DEFAULT_DPI = 180


@dataclass
class JobResult:
    job_id: str
    profile: Profile
    pages: int
    labels: int = 0


def cups_profile(queue: str, media: Media, store: ProfileStore | None = None) -> Profile:
    """The profile for a CUPS queue and media, with the driver's report as the lowest layer."""
    text = cups.fetch_ppd(queue)
    info = cups.parse_ppd(text) if text else cups.PpdInfo()
    return resolve(cups.identity(queue, info), media, cups.driver_report(info, media), store)


def to_pdf(
    pages: Sequence[compose.PrinterPage], fonts: FontLibrary, dots_dpi: float | None = None
) -> bytes:
    return pages_to_pdf(
        [(p.width, p.height, [(c.scene, c.transform) for c in p.placements]) for p in pages],
        fonts,
        dots_dpi,
    )


def cups_pdf(
    scenes: Sequence[Scene],
    media: Media,
    profile: Profile,
    fonts: FontLibrary,
    slots: compose.JobSlots = compose.FIRST_SLOT,
    dpi: float = DEFAULT_DPI,
) -> tuple[bytes, list[compose.PrinterPage]]:
    """The PDF for CUPS. A black-only printer gets dots at `dpi` (ADR-0023)."""
    pages = compose.pages(scenes, media, profile, tape_page_across=True, slots=slots)
    return to_pdf(pages, fonts, dpi if profile.black_only else None), pages


def print_cups(
    queue: str,
    scenes: Sequence[Scene],
    media: Media,
    fonts: FontLibrary,
    title: str,
    store: ProfileStore | None = None,
    profile: Profile | None = None,
    submit=cups.submit,
    slots: compose.JobSlots = compose.FIRST_SLOT,
    page_name: str | None = None,
    dpi: float = DEFAULT_DPI,
) -> JobResult:
    """Print the labels on a CUPS queue: one per scene, placed in slots on imposed media."""
    if not scenes:
        raise cups.PrintError("There is nothing to print.")
    if profile is None:
        profile = cups_profile(queue, media, store)
    pdf, pages = cups_pdf(scenes, media, profile, fonts, slots, dpi)
    if page_name:
        job_id = submit(queue, pdf, pages[0].width, pages[0].height, title, page_name=page_name)
    else:
        job_id = submit(queue, pdf, pages[0].width, pages[0].height, title)
    return JobResult(job_id, profile, len(pages), len(scenes))


class CupsBackend:
    """Printers through CUPS, for the print dialog. Reads each queue's PPD once."""

    name = "cups"
    tape_page_across = True  # the driver's page for tape runs across the tape
    unavailable: str | None = None  # a reason for the user when printing is not possible

    def __init__(self) -> None:
        self._ppds: dict[str, cups.PpdInfo] = {}

    def refresh(self) -> None:
        self._ppds.clear()

    def _ppd(self, queue: str) -> cups.PpdInfo:
        if queue not in self._ppds:
            text = cups.fetch_ppd(queue)
            self._ppds[queue] = cups.parse_ppd(text) if text else cups.PpdInfo()
        return self._ppds[queue]

    def printers(self) -> list[cups.PrinterState]:
        return cups.printers()

    def default(self) -> str | None:
        return cups.default_printer()

    def resolution(self, queue: str) -> int:
        dpi = self._ppd(queue).resolution
        return dpi[0] if dpi else DEFAULT_DPI

    def profile(self, queue: str, media: Media, store: ProfileStore | None) -> Profile:
        info = self._ppd(queue)
        return resolve(cups.identity(queue, info), media, cups.driver_report(info, media), store)

    def media_problem(self, queue: str, media: Media) -> str | None:
        """A message when the driver has no page for this tape width or sheet."""
        info = self._ppd(queue)
        if not info.pages:
            return None
        if media.kind == "tape" and cups.driver_report(info, media) is None:
            return f"The driver of {queue} has no page size for {media.height:g} mm tape."
        if media.kind == "sheet" and cups.sheet_page_name(info, media) is None:
            assert media.page is not None
            return (
                f"The driver of {queue} has no {media.page.width:g} x {media.page.height:g} mm "
                "page. The page is sent as a custom size."
            )
        return None

    def print(
        self,
        queue: str,
        scenes: Sequence[Scene],
        media: Media,
        fonts: FontLibrary,
        title: str,
        profile: Profile,
        slots: compose.JobSlots = compose.FIRST_SLOT,
    ) -> JobResult:
        page_name = cups.sheet_page_name(self._ppd(queue), media)
        return print_cups(
            queue,
            scenes,
            media,
            fonts,
            title,
            profile=profile,
            slots=slots,
            page_name=page_name,
            dpi=self.resolution(queue),
        )


class UnavailableBackend:
    """Stands in where printing is not ready yet."""

    name = "none"

    def __init__(self, reason: str) -> None:
        self.unavailable = reason

    def refresh(self) -> None:
        pass

    def printers(self) -> list[cups.PrinterState]:
        return []

    def default(self) -> str | None:
        return None


NO_CUPS = (
    "CUPS is not installed, so Freepine cannot print. Install the CUPS client (the "
    "cups-client package on Debian and Ubuntu). Use Preview to save a PDF."
)


def make_backend():
    if sys.platform.startswith("linux"):
        if shutil.which("lpstat") is None or shutil.which("lp") is None:
            return UnavailableBackend(NO_CUPS)
        return CupsBackend()
    if sys.platform == "win32":
        from freepine.printing.windows import WindowsBackend

        try:
            return WindowsBackend()
        except OSError as error:
            return UnavailableBackend(f"The Windows print system cannot be used: {error}")
    return UnavailableBackend(
        "Printing on this system is not ready yet. Use Preview to save a PDF and print it."
    )
