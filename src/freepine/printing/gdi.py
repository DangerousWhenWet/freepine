"""The Windows print API through ctypes (#89, ADR-0021). Only this module calls Windows.

`printing.windows` holds the logic and is tested on every platform with a stand-in for
`Gdi`. This module runs only on Windows: the CI job on the Windows runner prints to the
"Microsoft Print to PDF" printer through it.
"""

from __future__ import annotations

import ctypes
import struct
import sys
from collections.abc import Iterable, Iterator
from ctypes import wintypes
from dataclasses import dataclass

from freepine.printing.cups import PrintError

# EnumPrinters
PRINTER_ENUM_LOCAL = 0x2
PRINTER_ENUM_CONNECTIONS = 0x4
# DocumentProperties
DM_OUT_BUFFER = 0x2
DM_IN_BUFFER = 0x8
IDOK = 1
# DeviceCapabilities
DC_PAPERS = 2
DC_PAPERSIZE = 3
DC_PAPERNAMES = 16
# GetDeviceCaps
CAPS = {
    "HORZRES": 8,
    "VERTRES": 10,
    "LOGPIXELSX": 88,
    "LOGPIXELSY": 90,
    "PHYSICALWIDTH": 110,
    "PHYSICALHEIGHT": 111,
    "PHYSICALOFFSETX": 112,
    "PHYSICALOFFSETY": 113,
}
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
GDI_ERROR = 0xFFFFFFFF
ERROR_INSUFFICIENT_BUFFER = 122


@dataclass
class PrinterInfo:
    name: str
    port: str
    driver: str
    status: int  # PRINTER_STATUS_* flags
    attributes: int  # PRINTER_ATTRIBUTE_* flags
    jobs: int


@dataclass
class Band:
    """Rows of a page in device pixels: a top-down DIB, rows padded to 4 bytes. `depth` 24
    is BGR. `depth` 1 has one bit per dot, 0 for black and 1 for white."""

    x: int  # where the band goes on the device, in device pixels
    y: int
    width: int
    height: int
    bits: bytes
    depth: int = 24


class _PRINTER_INFO_2(ctypes.Structure):
    _fields_ = [
        ("pServerName", wintypes.LPWSTR),
        ("pPrinterName", wintypes.LPWSTR),
        ("pShareName", wintypes.LPWSTR),
        ("pPortName", wintypes.LPWSTR),
        ("pDriverName", wintypes.LPWSTR),
        ("pComment", wintypes.LPWSTR),
        ("pLocation", wintypes.LPWSTR),
        ("pDevMode", ctypes.c_void_p),
        ("pSepFile", wintypes.LPWSTR),
        ("pPrintProcessor", wintypes.LPWSTR),
        ("pDatatype", wintypes.LPWSTR),
        ("pParameters", wintypes.LPWSTR),
        ("pSecurityDescriptor", ctypes.c_void_p),
        ("Attributes", wintypes.DWORD),
        ("Priority", wintypes.DWORD),
        ("DefaultPriority", wintypes.DWORD),
        ("StartTime", wintypes.DWORD),
        ("UntilTime", wintypes.DWORD),
        ("Status", wintypes.DWORD),
        ("cJobs", wintypes.DWORD),
        ("AveragePPM", wintypes.DWORD),
    ]


class _DOCINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_int),
        ("lpszDocName", wintypes.LPCWSTR),
        ("lpszOutput", wintypes.LPCWSTR),
        ("lpszDatatype", wintypes.LPCWSTR),
        ("fwType", wintypes.DWORD),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class _BITMAPINFO_MONO(ctypes.Structure):
    """The header of a 1-bit DIB with its two colours, as 0x00RRGGBB."""

    _fields_ = [("header", _BITMAPINFOHEADER), ("colors", ctypes.c_uint32 * 2)]


def bitmap_info(band: Band) -> ctypes.Structure:
    """The BITMAPINFO of a band."""
    header = _BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    header.biWidth = band.width
    header.biHeight = -band.height  # top-down rows
    header.biPlanes = 1
    header.biBitCount = band.depth
    header.biSizeImage = len(band.bits)
    if band.depth != 1:
        return header
    return _BITMAPINFO_MONO(header, (ctypes.c_uint32 * 2)(0x000000, 0xFFFFFF))


class Gdi:
    """The Windows calls that `printing.windows` needs."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("The Windows print API exists only on Windows.")
        self.winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self._declare()

    def _declare(self) -> None:
        w, g = self.winspool, self.gdi32
        HANDLE, HDC = wintypes.HANDLE, wintypes.HDC
        w.EnumPrintersW.argtypes = [
            wintypes.DWORD,
            wintypes.LPWSTR,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
        ]
        w.EnumPrintersW.restype = wintypes.BOOL
        w.GetDefaultPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        w.GetDefaultPrinterW.restype = wintypes.BOOL
        w.OpenPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(HANDLE), ctypes.c_void_p]
        w.OpenPrinterW.restype = wintypes.BOOL
        w.ClosePrinter.argtypes = [HANDLE]
        w.ClosePrinter.restype = wintypes.BOOL
        w.DocumentPropertiesW.argtypes = [
            wintypes.HWND,
            HANDLE,
            wintypes.LPWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        w.DocumentPropertiesW.restype = wintypes.LONG
        w.DeviceCapabilitiesW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.WORD,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        w.DeviceCapabilitiesW.restype = ctypes.c_int
        g.CreateDCW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_void_p,
        ]
        g.CreateDCW.restype = HDC
        g.CreateICW.argtypes = g.CreateDCW.argtypes
        g.CreateICW.restype = HDC
        g.DeleteDC.argtypes = [HDC]
        g.DeleteDC.restype = wintypes.BOOL
        g.GetDeviceCaps.argtypes = [HDC, ctypes.c_int]
        g.GetDeviceCaps.restype = ctypes.c_int
        g.StartDocW.argtypes = [HDC, ctypes.POINTER(_DOCINFOW)]
        g.StartDocW.restype = ctypes.c_int
        for name in ("StartPage", "EndPage", "EndDoc", "AbortDoc"):
            getattr(g, name).argtypes = [HDC]
            getattr(g, name).restype = ctypes.c_int
        g.StretchDIBits.argtypes = (
            [HDC]
            + [ctypes.c_int] * 8
            + [
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.UINT,
                wintypes.DWORD,
            ]
        )
        g.StretchDIBits.restype = ctypes.c_int

    # ---------------------------------------------------------------- printers

    def printers(self) -> list[PrinterInfo]:
        flags = PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS
        needed, count = wintypes.DWORD(), wintypes.DWORD()
        self.winspool.EnumPrintersW(
            flags, None, 2, None, 0, ctypes.byref(needed), ctypes.byref(count)
        )
        if not needed.value:
            return []
        buffer = ctypes.create_string_buffer(needed.value)
        if not self.winspool.EnumPrintersW(
            flags, None, 2, buffer, needed, ctypes.byref(needed), ctypes.byref(count)
        ):
            return []
        items = ctypes.cast(buffer, ctypes.POINTER(_PRINTER_INFO_2))
        return [
            PrinterInfo(
                items[i].pPrinterName or "",
                items[i].pPortName or "",
                items[i].pDriverName or "",
                items[i].Status,
                items[i].Attributes,
                items[i].cJobs,
            )
            for i in range(count.value)
        ]

    def default_printer(self) -> str | None:
        size = wintypes.DWORD(0)
        self.winspool.GetDefaultPrinterW(None, ctypes.byref(size))
        if not size.value:
            return None
        buffer = ctypes.create_unicode_buffer(size.value)
        if not self.winspool.GetDefaultPrinterW(buffer, ctypes.byref(size)):
            return None
        return buffer.value or None

    # ---------------------------------------------------------------- page setup

    def devmode(self, printer: str, changes: Iterable[tuple[int, str, int]] = ()) -> bytes:
        """The printer's DEVMODE with `changes` (offset, struct format, value) merged by the
        driver, which can adjust or refuse them."""
        handle = wintypes.HANDLE()
        if not self.winspool.OpenPrinterW(printer, ctypes.byref(handle), None):
            raise PrintError(f"The printer {printer} cannot be opened.")
        try:
            size = self.winspool.DocumentPropertiesW(None, handle, printer, None, None, 0)
            if size <= 0:
                raise PrintError(f"The driver of {printer} gives no page settings.")
            current = ctypes.create_string_buffer(size)
            if (
                self.winspool.DocumentPropertiesW(
                    None, handle, printer, current, None, DM_OUT_BUFFER
                )
                != IDOK
            ):
                raise PrintError(f"The driver of {printer} gives no page settings.")
            changes = list(changes)
            if not changes:
                return current.raw
            wanted = bytearray(current.raw)
            for offset, fmt, value in changes:
                struct.pack_into(fmt, wanted, offset, value)
            given = ctypes.create_string_buffer(bytes(wanted), size)
            merged = ctypes.create_string_buffer(size)
            mode = DM_IN_BUFFER | DM_OUT_BUFFER
            if (
                self.winspool.DocumentPropertiesW(None, handle, printer, merged, given, mode)
                != IDOK
            ):
                raise PrintError(f"The driver of {printer} refused the page settings.")
            return merged.raw
        finally:
            self.winspool.ClosePrinter(handle)

    def papers(self, printer: str, port: str) -> list[tuple[int, str, float, float]]:
        """The driver's paper sizes: (id, name, width mm, length mm), portrait."""
        caps = self.winspool.DeviceCapabilitiesW
        count = caps(printer, port, DC_PAPERS, None, None)
        if count <= 0:
            return []
        ids = (wintypes.WORD * count)()
        sizes = (wintypes.POINT * count)()
        names = ctypes.create_unicode_buffer(64 * count)
        caps(printer, port, DC_PAPERS, ids, None)
        caps(printer, port, DC_PAPERSIZE, sizes, None)
        caps(printer, port, DC_PAPERNAMES, names, None)
        raw = ctypes.wstring_at(ctypes.addressof(names), 64 * count)
        return [
            (
                ids[i],
                raw[64 * i : 64 * (i + 1)].split("\0", 1)[0],
                sizes[i].x / 10,
                sizes[i].y / 10,
            )
            for i in range(count)
        ]

    def device_caps(self, printer: str, devmode: bytes) -> dict[str, int]:
        buffer = ctypes.create_string_buffer(devmode, len(devmode))
        dc = self.gdi32.CreateICW(None, printer, None, buffer)
        if not dc:
            raise PrintError(f"The printer {printer} cannot be opened.")
        try:
            return {name: self.gdi32.GetDeviceCaps(dc, index) for name, index in CAPS.items()}
        finally:
            self.gdi32.DeleteDC(dc)

    # ---------------------------------------------------------------- jobs

    def print_pages(
        self,
        printer: str,
        devmode: bytes,
        title: str,
        pages: Iterable[Iterator[Band]],
        output: str | None = None,
    ) -> int:
        """Print pages of bands. Returns the spooler's job ID. With `output`, the driver
        writes to that file (for "Microsoft Print to PDF" in tests)."""
        buffer = ctypes.create_string_buffer(devmode, len(devmode))
        dc = self.gdi32.CreateDCW(None, printer, None, buffer)
        if not dc:
            raise PrintError(f"The printer {printer} cannot be opened.")
        g = self.gdi32
        started = False
        try:
            info = _DOCINFOW(ctypes.sizeof(_DOCINFOW), title, output, None, 0)
            job = g.StartDocW(dc, ctypes.byref(info))
            if job <= 0:
                raise PrintError(
                    f"The printer {printer} did not take the job (error {ctypes.get_last_error()})."
                )
            started = True
            for bands in pages:
                if g.StartPage(dc) <= 0:
                    raise PrintError(f"The printer {printer} did not start a page.")
                for band in bands:
                    self._draw(dc, band)
                if g.EndPage(dc) <= 0:
                    raise PrintError(f"The printer {printer} did not finish a page.")
            if g.EndDoc(dc) <= 0:
                raise PrintError(f"The printer {printer} did not finish the job.")
            started = False
            return job
        finally:
            if started:
                g.AbortDoc(dc)
            g.DeleteDC(dc)

    def _draw(self, dc: int, band: Band) -> None:
        info = bitmap_info(band)
        bits = ctypes.create_string_buffer(band.bits, len(band.bits))
        lines = self.gdi32.StretchDIBits(
            dc,
            band.x,
            band.y,
            band.width,
            band.height,
            0,
            0,
            band.width,
            band.height,
            bits,
            ctypes.byref(info),
            DIB_RGB_COLORS,
            SRCCOPY,
        )
        if lines == 0 or lines & 0xFFFFFFFF == GDI_ERROR:
            raise PrintError("The printer driver did not take the page image.")
