"""Print jobs: labels to a printer through its OS driver (ADR-0010, ADR-0021)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass

from open_label.document.model import Media
from open_label.printing import compose, cups
from open_label.printing.profiles import Profile, ProfileStore, resolve
from open_label.render.scene import Scene
from open_label.render.skia_output import pages_to_pdf
from open_label.text.fonts import FontLibrary


@dataclass
class JobResult:
    job_id: str
    profile: Profile
    pages: int


def cups_profile(queue: str, media: Media, store: ProfileStore | None = None) -> Profile:
    """The profile for a CUPS queue and media, with the driver's report as the lowest layer."""
    text = cups.fetch_ppd(queue)
    info = cups.parse_ppd(text) if text else cups.PpdInfo()
    return resolve(cups.identity(queue, info), media, cups.driver_report(info, media), store)


def cups_pdf(
    scenes: Sequence[Scene], media: Media, profile: Profile, fonts: FontLibrary
) -> tuple[bytes, list[compose.PrinterPage]]:
    pages = compose.pages(scenes, media, profile, tape_page_across=True)
    pdf = pages_to_pdf([(p.width, p.height, p.scene, p.transform) for p in pages], fonts)
    return pdf, pages


def print_cups(
    queue: str,
    scenes: Sequence[Scene],
    media: Media,
    fonts: FontLibrary,
    title: str,
    store: ProfileStore | None = None,
    profile: Profile | None = None,
    submit=cups.submit,
) -> JobResult:
    """Print one page per scene on a CUPS queue. Returns the job ID."""
    if not scenes:
        raise cups.PrintError("There is nothing to print.")
    if profile is None:
        profile = cups_profile(queue, media, store)
    pdf, pages = cups_pdf(scenes, media, profile, fonts)
    job_id = submit(queue, pdf, pages[0].width, pages[0].height, title)
    return JobResult(job_id, profile, len(pages))


DEFAULT_DPI = 180


class CupsBackend:
    """Printers through CUPS, for the print dialog. Reads each queue's PPD once."""

    name = "cups"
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
        """A message when the driver has no page for this tape width."""
        info = self._ppd(queue)
        if media.kind == "tape" and info.pages and cups.driver_report(info, media) is None:
            return f"The driver of {queue} has no page size for {media.height:g} mm tape."
        return None

    def print(
        self,
        queue: str,
        scenes: Sequence[Scene],
        media: Media,
        fonts: FontLibrary,
        title: str,
        profile: Profile,
    ) -> JobResult:
        return print_cups(queue, scenes, media, fonts, title, profile=profile)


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


def make_backend():
    if sys.platform.startswith("linux"):
        return CupsBackend()
    return UnavailableBackend(
        "Printing on this system is not ready yet. Use Preview to save a PDF and print it."
    )
