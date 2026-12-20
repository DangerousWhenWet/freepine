"""Issue #156: install a checked update. Windows checks Authenticode and runs the installer;
an AppImage replaces itself; other copies do not update themselves."""

import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

from open_label import update_install
from open_label.update_install import Installer
from open_label.updates import UpdateError

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="WinVerifyTrust is Windows")


# --- which copies update themselves -----------------------------------------------------


def test_a_python_install_does_not_update_itself():
    assert update_install.installer(frozen=False) is None


def test_windows_installed_for_the_current_user(tmp_path):
    folder = tmp_path / "Programs" / "OpenLabel"
    folder.mkdir(parents=True)
    (folder / "unins000.exe").write_bytes(b"")
    found = update_install.installer(
        "win32", str(folder / "OpenLabel.exe"), True, {"ProgramFiles": str(tmp_path / "PF")}
    )
    assert found == Installer("windows", folder, all_users=False)


def test_windows_installed_for_all_users(tmp_path):
    folder = tmp_path / "PF" / "OpenLabel"
    folder.mkdir(parents=True)
    (folder / "unins000.exe").write_bytes(b"")
    found = update_install.installer(
        "win32", str(folder / "OpenLabel.exe"), True, {"ProgramFiles": str(tmp_path / "PF")}
    )
    assert found.all_users


def test_the_portable_zip_does_not_update_itself(tmp_path):
    assert update_install.installer("win32", str(tmp_path / "OpenLabel.exe"), True, {}) is None


def test_an_appimage_updates_itself(tmp_path):
    appimage = tmp_path / "OpenLabel.AppImage"
    appimage.write_bytes(b"old")
    found = update_install.installer(
        "linux", "/tmp/.mount_x/OpenLabel", True, {"APPIMAGE": str(appimage)}
    )
    assert found == Installer("appimage", appimage)
    assert found.download_folder() == tmp_path


def test_linux_without_an_appimage_and_macos_do_not_update_themselves(tmp_path):
    assert update_install.installer("linux", "/opt/OpenLabel/OpenLabel", True, {}) is None
    missing = {"APPIMAGE": str(tmp_path / "gone.AppImage")}
    assert update_install.installer("linux", "/x", True, missing) is None
    assert update_install.installer("darwin", "/x", True, {}) is None


def test_windows_downloads_into_the_app_data_folder(app_data, tmp_path):
    assert Installer("windows", tmp_path).download_folder() == app_data / "updates"


# --- AppImage ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="file modes")
def test_the_new_appimage_replaces_the_old_one(tmp_path):
    old = tmp_path / "OpenLabel.AppImage"
    old.write_bytes(b"old")
    old.chmod(0o750)
    new = tmp_path / "OpenLabel-1.1.0-x86_64.AppImage"
    new.write_bytes(b"new")
    new.chmod(0o600)
    update_install.replace_appimage(new, old)
    assert old.read_bytes() == b"new"
    assert stat.S_IMODE(old.stat().st_mode) == 0o750
    assert not new.exists()


def test_the_new_appimage_must_be_beside_the_old_one(tmp_path):
    (tmp_path / "a").mkdir()
    old, new = tmp_path / "OpenLabel.AppImage", tmp_path / "a" / "new.AppImage"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    with pytest.raises(UpdateError, match="folder of the old one"):
        update_install.replace_appimage(new, old)
    assert old.read_bytes() == b"old"


# --- Windows installer ------------------------------------------------------------------


def test_a_valid_signature_passes():
    update_install.check_authenticode(Path("setup.exe"), lambda p: 0)


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (0x800B0100, "no signature"),
        (0x80096010, "changed after it was signed"),
        (0x800B0109, "trusted authority"),
        (0x12345678, "0x12345678"),
    ],
)
def test_an_invalid_signature_is_refused(code, message):
    with pytest.raises(UpdateError, match=message):
        update_install.check_authenticode(Path("setup.exe"), lambda p: code)


def test_the_installer_runs_silently_in_the_same_mode(tmp_path):
    calls = []
    setup = tmp_path / "OpenLabel-1.1.0-setup.exe"
    target = Installer("windows", tmp_path, all_users=True)
    update_install.start_windows_installer(
        setup, target, verify=lambda p: 0, popen=lambda args, **kw: calls.append(args)
    )
    assert calls == [
        [
            str(setup),
            "/SILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            "/CLOSEAPPLICATIONS",
            "/ALLUSERS",
            "/relaunch=1",
        ]
    ]
    assert "/CURRENTUSER" in update_install.installer_command(setup, all_users=False)


def test_an_unsigned_installer_is_not_started(tmp_path):
    calls = []
    with pytest.raises(UpdateError, match="no signature"):
        update_install.start_windows_installer(
            tmp_path / "setup.exe",
            Installer("windows", tmp_path),
            verify=lambda p: 0x800B0100,
            popen=lambda args, **kw: calls.append(args),
        )
    assert calls == []


def test_the_installer_script_starts_the_app_again():
    script = (Path(__file__).parent.parent / "packaging" / "open-label.iss").read_text()
    assert "Check: RelaunchRequested" in script
    assert "{param:relaunch|0}" in script


# --- WinVerifyTrust itself, on Windows ------------------------------------------------


@windows_only
def test_win_verify_trust_refuses_an_unsigned_file(tmp_path):
    path = tmp_path / "unsigned.exe"
    path.write_bytes(b"MZ" + b"\0" * 510)
    assert update_install.win_verify_trust(path) != 0
    with pytest.raises(UpdateError):
        update_install.check_authenticode(path)


@windows_only
def test_win_verify_trust_on_a_signed_and_a_changed_program(tmp_path):
    signed = Path(getattr(sys, "_base_executable", sys.executable))
    if update_install.win_verify_trust(signed) != 0:
        pytest.skip(f"{signed} has no valid signature on this machine")
    update_install.check_authenticode(signed)
    changed = tmp_path / "python.exe"
    shutil.copyfile(signed, changed)
    with changed.open("r+b") as file:
        file.seek(os.path.getsize(changed) // 4)
        byte = file.read(1)
        file.seek(-1, os.SEEK_CUR)
        file.write(bytes([byte[0] ^ 0xFF]))
    assert update_install.win_verify_trust(changed) == 0x80096010  # TRUST_E_BAD_DIGEST
