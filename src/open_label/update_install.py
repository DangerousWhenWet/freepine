"""Install a downloaded update (ADR-0030). `updates` finds and checks the release; this
module decides whether this copy can update itself, and installs.

- Windows, installed with the installer: the new installer must have a valid Authenticode
  signature. It runs silently in the same install mode (current user or all users), and
  starts OpenLabel again when it is done. The app quits after it starts the installer.
- Linux, run as an AppImage: the new AppImage is downloaded next to the running one and
  replaces it only after all checks, under the same name.
- Any other copy (portable zip, source checkout, wheel, distribution package) is not
  changed. The user gets the link to the release page.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from open_label.appdata import data_dir
from open_label.updates import UpdateError

UNINSTALLER = "unins000.exe"  # Inno Setup puts it into the program folder


@dataclass(frozen=True)
class Installer:
    """How this copy updates itself."""

    kind: str  # "windows" or "appimage"
    path: Path  # the program folder on Windows, the AppImage file on Linux
    all_users: bool = False  # Windows: installed for all users

    def download_folder(self) -> Path:
        """Where the package goes before the install. An AppImage must be on the same file
        system as the old one, so that the replacement is one rename."""
        if self.kind == "appimage":
            return self.path.parent
        return data_dir() / "updates"


def installer(
    platform: str = sys.platform,
    executable: str = sys.executable,
    frozen: bool = bool(getattr(sys, "frozen", False)),
    environ: Mapping[str, str] = os.environ,
) -> Installer | None:
    """How this copy can update itself, or None when it cannot."""
    if not frozen:
        return None  # Python install: pip or the distribution updates it
    if platform == "win32":
        folder = Path(executable).parent
        if not (folder / UNINSTALLER).is_file():
            return None  # the portable zip
        program_files = [Path(p) for k in ("ProgramFiles", "ProgramW6432") if (p := environ.get(k))]
        all_users = any(folder.is_relative_to(p) for p in program_files)
        return Installer("windows", folder, all_users)
    if platform == "linux":
        appimage = environ.get("APPIMAGE")  # set by the AppImage runtime
        if appimage and Path(appimage).is_file():
            return Installer("appimage", Path(appimage))
    return None


# --- Linux -----------------------------------------------------------------------------


def replace_appimage(new: Path, current: Path) -> None:
    """Make the checked new AppImage executable and put it in place of the running one.
    The running program keeps its mounted image, so it continues until it restarts."""
    if new.parent != current.parent:
        raise UpdateError("The new AppImage must be in the folder of the old one.")
    try:
        mode = stat.S_IMODE(current.stat().st_mode)
        os.chmod(new, mode | stat.S_IXUSR | stat.S_IRUSR)
        if new != current:
            os.replace(new, current)
    except OSError as error:
        raise UpdateError(f"Cannot replace {current}: {error}") from error


# --- Windows ---------------------------------------------------------------------------

TRUST_ERRORS = {
    0x800B0100: "it has no signature",  # TRUST_E_NOSIGNATURE
    0x80096010: "it was changed after it was signed",  # TRUST_E_BAD_DIGEST
    0x800B0109: "its certificate does not come from a trusted authority",  # CERT_E_UNTRUSTEDROOT
    0x800B0101: "its certificate has expired",  # CERT_E_EXPIRED
    0x800B010C: "its certificate was revoked",  # CERT_E_REVOKED
    0x800B0003: "it is not a program file",  # TRUST_E_SUBJECT_FORM_UNKNOWN
    0x800B0004: "its publisher is not trusted",  # TRUST_E_SUBJECT_NOT_TRUSTED
    0x80096019: "its certificate cannot sign programs",  # TRUST_E_BASIC_CONSTRAINTS
}


def win_verify_trust(path: Path) -> int:
    """WinVerifyTrust with the Authenticode policy, without a window. 0 means valid."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class WINTRUST_FILE_INFO(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wintypes.DWORD),
            ("pcwszFilePath", wintypes.LPCWSTR),
            ("hFile", wintypes.HANDLE),
            ("pgKnownSubject", ctypes.POINTER(GUID)),
        ]

    class WINTRUST_DATA(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wintypes.DWORD),
            ("pPolicyCallbackData", ctypes.c_void_p),
            ("pSIPClientData", ctypes.c_void_p),
            ("dwUIChoice", wintypes.DWORD),
            ("fdwRevocationChecks", wintypes.DWORD),
            ("dwUnionChoice", wintypes.DWORD),
            ("pFile", ctypes.POINTER(WINTRUST_FILE_INFO)),
            ("dwStateAction", wintypes.DWORD),
            ("hWVTStateData", wintypes.HANDLE),
            ("pwszURLReference", wintypes.LPCWSTR),
            ("dwProvFlags", wintypes.DWORD),
            ("dwUIContext", wintypes.DWORD),
            ("pSignatureSettings", ctypes.c_void_p),
        ]

    # WINTRUST_ACTION_GENERIC_VERIFY_V2 {00AAC56B-CD44-11d0-8CC2-00C04FC295EE}
    guid_tail = (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE)
    action = GUID(0x00AAC56B, 0xCD44, 0x11D0, guid_tail)
    file_info = WINTRUST_FILE_INFO(ctypes.sizeof(WINTRUST_FILE_INFO), str(path), None, None)
    data = WINTRUST_DATA()
    data.cbStruct = ctypes.sizeof(WINTRUST_DATA)
    data.dwUIChoice = 2  # WTD_UI_NONE
    data.fdwRevocationChecks = 0  # WTD_REVOKE_NONE: the provider's policy decides
    data.dwUnionChoice = 1  # WTD_CHOICE_FILE
    data.pFile = ctypes.pointer(file_info)
    data.dwStateAction = 1  # WTD_STATEACTION_VERIFY
    wintrust = ctypes.WinDLL("wintrust")
    wintrust.WinVerifyTrust.restype = ctypes.c_long
    wintrust.WinVerifyTrust.argtypes = [wintypes.HANDLE, ctypes.POINTER(GUID), ctypes.c_void_p]
    no_window = wintypes.HANDLE(-1)  # INVALID_HANDLE_VALUE: no interactive user
    result = wintrust.WinVerifyTrust(no_window, ctypes.byref(action), ctypes.byref(data))
    data.dwStateAction = 2  # WTD_STATEACTION_CLOSE
    wintrust.WinVerifyTrust(no_window, ctypes.byref(action), ctypes.byref(data))
    return result & 0xFFFFFFFF


def check_authenticode(path: Path, verify: Callable[[Path], int] = win_verify_trust) -> None:
    """Refuse a Windows installer without a valid Authenticode signature (ADR-0030)."""
    result = verify(path)
    if result != 0:
        reason = TRUST_ERRORS.get(result, f"Windows reports error 0x{result:08X}")
        raise UpdateError(f"{path.name} is not installed: {reason}.")


def installer_command(setup: Path, all_users: bool) -> list[str]:
    """The installer runs without questions, shows its progress, closes this app if it
    still runs, and starts OpenLabel again at the end (`/relaunch=1`, open-label.iss)."""
    return [
        str(setup),
        "/SILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/CLOSEAPPLICATIONS",
        "/ALLUSERS" if all_users else "/CURRENTUSER",
        "/relaunch=1",
    ]


def start_windows_installer(
    setup: Path,
    target: Installer,
    verify: Callable[[Path], int] = win_verify_trust,
    popen: Callable[..., object] = subprocess.Popen,
) -> None:
    """Check the installer and start it. The caller then quits the app."""
    check_authenticode(setup, verify)
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        popen(installer_command(setup, target.all_users), creationflags=flags, close_fds=True)
    except OSError as error:
        raise UpdateError(f"Cannot start {setup.name}: {error}") from error
