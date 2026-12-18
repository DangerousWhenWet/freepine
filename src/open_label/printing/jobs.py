"""Print jobs: labels to a printer through its OS driver (ADR-0010, ADR-0021)."""

from __future__ import annotations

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
