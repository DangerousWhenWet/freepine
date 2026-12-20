"""Update panel interactions. Use local fakes for the feed and installer."""

from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from nicegui.testing import user_simulation
from packaging.version import Version

from open_label import __version__, app, update_install, updates
from open_label.update_dialog import UpdateDialog


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.delenv(updates.RELEASES_URL_ENV, raising=False)
    monkeypatch.setattr(updates, "DEFAULT_RELEASES_URL", None)
    monkeypatch.setattr(updates, "check", Mock(side_effect=AssertionError("unexpected check")))


def widget(user, marker):
    (element,) = user.find(marker=marker).elements
    return element


async def test_preferences_and_manual_check(monkeypatch):
    check = Mock(return_value=None)
    monkeypatch.setattr(updates, "check", check)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="open-updates").click()
        await user.should_see("Set a release address")
        assert not widget(user, "update-check").enabled
        user.find(marker="update-check").click()
        check.assert_not_called()
        assert not widget(user, "update-auto").value
        widget(user, "update-url").value = "https://releases.test/list"
        assert widget(user, "update-check").enabled
        widget(user, "update-pre").value = True
        user.find(marker="update-save").click()
        check.assert_not_called()
        assert updates.UpdateSettings().prereleases
        widget(user, "update-auto").value = True
        user.find(marker="update-check").click()
        await user.should_see("Up to date")
        assert not updates.UpdateSettings().automatic
        check.assert_called_once_with("https://releases.test/list", __version__, True)
        check.side_effect = updates.UpdateError("Offline")
        user.find(marker="update-check").click()
        await user.should_see("Could not check for updates. Offline")
        await user.should_not_see(marker="update-install")


async def test_opt_in_daily_check(monkeypatch):
    check = Mock(return_value=None)
    monkeypatch.setattr(updates, "check", check)
    panels = []

    def root():
        panels.append(UpdateDialog(AsyncMock(), Mock()))

    async with user_simulation(root=root) as user:
        await user.open("/")
        panel = panels[0]
        panel.settings.releases_url = "https://releases.test/list"
        await panel.automatic()
        check.assert_not_called()
        panel.settings.automatic = True
        await panel.automatic()
        await panel.automatic()
        assert check.call_count == 1
        assert not updates.UpdateSettings().due()


@pytest.mark.parametrize("failure", [True, False])
async def test_verification_and_explicit_approval(monkeypatch, tmp_path, failure):
    release = updates.Release(Version("2.0"), "v2.0", "Sample notes", "", False)
    asset = updates.Asset("demo.AppImage", "https://releases.test/package", 3)
    monkeypatch.setattr(updates.Release, "package", lambda self: asset)
    monkeypatch.setattr(updates, "check", Mock(return_value=release))
    replace = Mock()
    monkeypatch.setattr(update_install, "replace_appimage", replace)
    current = tmp_path / asset.name
    current.write_bytes(b"old")

    def download(release, asset, folder):
        if failure:
            raise updates.UpdateError("Signature rejected")
        file = Path(folder) / asset.name
        file.write_bytes(b"new")
        return file

    get = Mock(side_effect=download)
    monkeypatch.setattr(updates, "download", get)

    def root():
        panel = UpdateDialog(AsyncMock(), Mock())
        panel.target = update_install.Installer("appimage", current)
        panel.open()

    async with user_simulation(root=root) as user:
        await user.open("/")
        widget(user, "update-url").value = "https://releases.test/list"
        user.find(marker="update-check").click()
        await user.should_see("Sample notes")
        get.assert_not_called()
        user.find(marker="update-download").click()
        if failure:
            await user.should_see("Signature rejected")
            await user.should_not_see(marker="update-install")
            replace.assert_not_called()
            return
        await user.should_see(marker="update-install")
        assert current.read_bytes() == b"old"
        user.find(marker="update-install").click()
        await user.should_see(marker="install-approve")
        replace.assert_not_called()
        user.find(marker="install-approve").click()
        await user.should_see("Update installed")
        replace.assert_called_once()


@pytest.mark.parametrize("safe", [True, False])
async def test_windows_respects_unsaved_changes(monkeypatch, tmp_path, safe):
    target = update_install.Installer("windows", tmp_path)
    release = updates.Release(Version("2.0"), "v2.0", "Windows notes", "", False)
    asset = updates.Asset("demo-setup.exe", "https://releases.test/package", 3)
    monkeypatch.setattr(updates.Release, "package", lambda self: asset)
    monkeypatch.setattr(updates, "check", Mock(return_value=release))
    launch = Mock()
    trust = Mock()
    monkeypatch.setattr(update_install, "start_windows_installer", launch)
    monkeypatch.setattr(update_install, "check_authenticode", trust)
    check_document = AsyncMock(return_value=safe)
    quit_app = Mock()

    def download(release, asset, folder):
        file = Path(folder) / asset.name
        file.write_bytes(b"new")
        return file

    monkeypatch.setattr(updates, "download", download)

    def root():
        panel = UpdateDialog(check_document, quit_app)
        panel.target = target
        panel.open()

    async with user_simulation(root=root) as user:
        await user.open("/")
        widget(user, "update-url").value = "https://releases.test/list"
        user.find(marker="update-check").click()
        await user.should_see(marker="update-download")
        user.find(marker="update-download").click()
        await user.should_see(marker="update-install")
        trust.assert_called_once()
        user.find(marker="update-install").click()
        await user.should_see(marker="install-approve")
        launch.assert_not_called()
        user.find(marker="install-approve").click()
        await user.should_not_see(marker="install-approve")
        if safe:
            await user.should_see("Update installed")
        check_document.assert_awaited_once()
        assert launch.call_count == quit_app.call_count == int(safe)
