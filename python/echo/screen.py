"""The whole desktop as a PNG, for the screenshot command.

Windows only, through GDI: the same call sequence the Instinct tab uses for the
picture it attaches. Everywhere else ``capture()`` returns nothing and the
command says so instead of pretending.
"""
from __future__ import annotations

import struct
import sys
import time
import zlib
from pathlib import Path


def png(width: int, height: int, rgb: bytes) -> bytes:
    """A truecolour PNG from packed RGB, no third-party encoder needed."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    row = width * 3
    raw = b"".join(b"\x00" + rgb[y * row:(y + 1) * row] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _rgb(data: bytes, width: int, height: int, bits: int, bottom_up: bool) -> bytes:
    """BGRA/BGR rows (as GDI hands them over) to packed RGB, top row first."""
    size = bits // 8
    stride = (width * size + 3) // 4 * 4
    out = bytearray(width * height * 3)
    for y in range(height):
        start = ((height - 1 - y) if bottom_up else y) * stride
        row = data[start:start + width * size]
        base = y * width * 3
        out[base:base + width * 3:3] = row[2::size]
        out[base + 1:base + width * 3:3] = row[1::size]
        out[base + 2:base + width * 3:3] = row[0::size]
    return bytes(out)


def capture() -> bytes:
    """Every monitor, as PNG bytes; empty when there is nothing to capture."""
    found = grab()
    if found is None:
        return b""
    _left, _top, width, height, pixels = found
    return png(width, height, _rgb(pixels, width, height, 32, False))


def grab():
    """(left, top, width, height, top-down BGRA) of every monitor, or None."""
    if not sys.platform.startswith("win"):
        return None
    import ctypes
    import ctypes.wintypes as wt

    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    for name in ("CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
        getattr(gdi32, name).restype = ctypes.c_void_p
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.BitBlt.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p,
                             ctypes.c_int, ctypes.c_int, wt.DWORD]
    gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    # 76..79 are the virtual screen's left, top, width and height: every monitor.
    x, y, width, height = (user32.GetSystemMetrics(index) for index in (76, 77, 78, 79))
    if width <= 0 or height <= 0:
        return None
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    old = gdi32.SelectObject(memory, bitmap)
    try:
        gdi32.BitBlt(memory, 0, 0, width, height, screen, x, y, 0x00CC0020)
        gdi32.SelectObject(memory, old)
        info = ctypes.create_string_buffer(
            struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0), 56)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(memory, bitmap, 0, height, pixels, info, 0):
            return None
        return x, y, width, height, pixels.raw
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)


def save(folder: Path) -> Path | None:
    """Write one capture into ``folder``; the path, or None when it failed."""
    data = capture()
    if not data:
        return None
    folder = Path(folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / time.strftime("shot-%Y%m%d-%H%M%S.png")
        path.write_bytes(data)
        return path
    except OSError:
        return None
