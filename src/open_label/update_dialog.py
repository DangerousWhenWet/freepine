"""Manual and opt-in update checks, download and install (ADR-0030, ADR-0044)."""

import contextlib
import hashlib
import os
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

from nicegui import app, context, run, ui

from open_label import __version__, update_install, updates
from open_label.dialogs import Frame
from open_label.revision import display_version


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _download(release: updates.Release, target: update_install.Installer) -> tuple[Path, bytes]:
    asset = release.package()
    if asset is None:
        raise updates.UpdateError("This release has no package for this computer.")
    folder = target.download_folder()
    folder.mkdir(parents=True, exist_ok=True)
    # Stage separately even if the current AppImage has the release file name.
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        package = updates.download(release, asset, staging)
        if target.kind == "windows":
            update_install.check_authenticode(package)
        digest = _digest(package)
        with tempfile.NamedTemporaryFile(dir=folder, suffix=package.suffix, delete=False) as f:
            destination = Path(f.name)
        try:
            os.replace(package, destination)
        except OSError:
            destination.unlink(missing_ok=True)
            raise
    return destination, digest


class UpdateDialog:
    def __init__(self, safe: Callable[[], Awaitable[bool]], quit_app: Callable[[], None]):
        self.safe = safe
        self.quit_app = quit_app
        self.settings = updates.UpdateSettings()
        self.target = update_install.installer() if app.native.main_window is not None else None
        self.release: updates.Release | None = None
        self.package: tuple[Path, bytes] | None = None
        self.busy = False
        with ui.dialog() as self.dialog:
            frame = Frame("Software updates", 720, "updates", self.dialog.close)
        with frame.body, ui.element("div").classes("ol-split"):
            with ui.column():
                ui.label(f"Installed · {display_version()}").classes("font-medium")
                self.status = ui.label().props("role=status").mark("update-status")
                self.notes = ui.column().classes("w-full max-h-44 overflow-auto")
            with ui.column():
                ui.label("Update preferences").classes("font-medium")
                self.auto = (
                    ui.checkbox("Check at most once a day", value=self.settings.automatic)
                    .props("dense")
                    .mark("update-auto")
                )
                self.pre = (
                    ui.checkbox("Include pre-releases", value=self.settings.prereleases)
                    .props("dense")
                    .mark("update-pre")
                )
                self.override = bool(os.environ.get(updates.RELEASES_URL_ENV))
                self.address = (
                    ui.input(
                        "Release list (HTTPS)",
                        value=self.settings.url()
                        if self.override
                        else self.settings.releases_url or "",
                    )
                    .props("outlined dense")
                    .classes("w-full")
                    .mark("update-url")
                )
                if self.override:
                    self.address.disable()
                    ui.label("The environment sets the address.")
                self.save = (
                    ui.button("Save preferences", on_click=self._save)
                    .props("outline")
                    .mark("update-save")
                )
                for field in (self.pre, self.address, self.auto):
                    field.on_value_change(self._reset)
        with frame.actions:
            ui.space()
            ui.button("Close", on_click=self.dialog.close).props("flat")
            self.check_button = ui.button("Check now", on_click=self.check).mark("update-check")
            self.get = ui.button("Download and verify", on_click=self.download).mark(
                "update-download"
            )
            self.install_button = ui.button("Install update…", on_click=self.install).mark(
                "update-install"
            )
        self._reset()
        context.client.on_delete(self._clear_package)
        if app.native.main_window is not None and self.settings.due() and self.settings.url():
            ui.timer(1, self.automatic, once=True)

    def open(self) -> None:
        self.dialog.open()

    def _clear_package(self) -> None:
        if self.package:
            with contextlib.suppress(OSError):
                self.package[0].unlink(missing_ok=True)
            self.package = None

    def _reset(self) -> None:
        self.release = None
        self._clear_package()
        self.notes.clear()
        self.get.set_visibility(False)
        self.install_button.set_visibility(False)
        self.check_button.set_enabled(not self.busy and self._has_address())
        self.status.text = (
            "Check now to look for a newer version."
            if self._has_address()
            else "Set a release address before checking."
        )

    def _has_address(self) -> bool:
        return bool((self.address.value or "").strip() or updates.DEFAULT_RELEASES_URL)

    def _busy(self, value: bool) -> None:
        self.busy = value
        for control in (
            self.auto,
            self.pre,
            self.get,
            self.install_button,
            self.save,
        ):
            control.set_enabled(not value)
        self.address.set_enabled(not value and not self.override)
        self.check_button.set_enabled(not value and self._has_address())

    def _preferences(self) -> updates.UpdateSettings:
        address = (self.address.value or "").strip()
        if address and (urlsplit(address).scheme != "https" or not urlsplit(address).hostname):
            raise ValueError("Enter an HTTPS release address.")
        settings = updates.UpdateSettings()
        if not self.override:
            settings.releases_url = address or None
        settings.automatic = self.auto.value
        settings.prereleases = self.pre.value
        return settings

    def _save(self) -> None:
        self._reset()
        try:
            settings = self._preferences()
            settings.save()
            self.settings = settings
        except (OSError, ValueError) as error:
            self.status.text = f"Cannot save preferences. {error}"
            return
        self.status.text = (
            "Preferences saved." if settings.url() else "Set a release address before checking."
        )

    async def automatic(self) -> None:
        if not self.busy and not self.dialog.value and self.settings.due() and self.settings.url():
            await self._check(self.settings, automatic=True)

    async def check(self) -> None:
        if self.busy:
            return
        try:
            preferences = self._preferences()
        except ValueError as error:
            self.status.text = str(error)
            return
        if preferences.url():
            await self._check(preferences, automatic=False)
        else:
            self.status.text = "Set a release address before checking."

    async def _check(self, preferences: updates.UpdateSettings, *, automatic: bool) -> None:
        self._busy(True)
        self._reset()
        self.status.text = "Checking for updates…"
        try:
            # A manual check must not opt the user into future checks.
            self.settings.checked()
            self.release = await run.io_bound(
                updates.check, preferences.url(), __version__, preferences.prereleases
            )
            if not self.release:
                self.status.text = "Up to date. No newer version is available."
                return
            self.status.text = f"Version {self.release.version} available."
            with self.notes:
                if self.release.page.startswith("https://"):
                    ui.link("Release notes", self.release.page, new_tab=True)
                ui.label(self.release.notes).classes("whitespace-pre-wrap")
                if self.target and self.release.package():
                    self.get.set_visibility(True)
                else:
                    ui.label("Use your usual installation method to update this copy.")
            if automatic:
                ui.notify(self.status.text + " See File → Check for updates.")
        except (updates.UpdateError, OSError, ValueError, TypeError) as error:
            self.status.text = f"Could not check for updates. {error}"
        finally:
            self._busy(False)

    async def download(self) -> None:
        if self.busy or not self.release or not self.target or self.package:
            return
        self._busy(True)
        self.status.text = "Downloading and verifying…"
        try:
            self.package = await run.io_bound(_download, self.release, self.target)
            self.status.text = "Verified download. Ready to install."
            self.get.set_visibility(False)
            self.install_button.set_visibility(True)
        except (updates.UpdateError, OSError, ValueError) as error:
            self.status.text = f"Cannot download or verify the update. {error}"
        finally:
            self._busy(False)

    async def install(self) -> None:
        if self.busy or not self.package or not self.target or not self.release:
            return
        self._busy(True)
        try:
            windows = self.target.kind == "windows"
            with ui.dialog() as confirm:
                frame = Frame("Install update?", 460, "install-confirm")
            with frame.body:
                ui.label(f"Install OpenLabel {self.release.version}?")
                ui.label(
                    "OpenLabel will close." if windows else "Restart OpenLabel after installation."
                )
            with frame.actions:
                ui.space()
                ui.button("Cancel", on_click=lambda: confirm.submit(False)).props("flat")
                ui.button("Install", on_click=lambda: confirm.submit(True)).mark("install-approve")
            approved = await confirm
            confirm.delete()
            if not approved:
                return
            if windows and not await self.safe():
                return
            path, digest = self.package
            if await run.io_bound(_digest, path) != digest:
                raise updates.UpdateError("The downloaded file changed.")
            if windows:
                update_install.start_windows_installer(path, self.target)
                self.quit_app()
            else:
                update_install.replace_appimage(path, self.target.path)
            self.package = None
            self._reset()
            self.status.text = "Update installed. Restart OpenLabel to use it."
        except (updates.UpdateError, OSError) as error:
            self._reset()
            self.status.text = f"Cannot install the update. {error}"
        finally:
            self._busy(False)
