"""Voice notes, screenshots, the clipboard and the file picker."""
from __future__ import annotations

import array
import base64
import io
import os
import struct
import sys
import threading
import time
import wave
import zlib
from pathlib import Path

RATE = 16000
MAX_SECONDS = 300
RISKY = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".scr", ".com", ".lnk",
         ".hta", ".jar", ".reg", ".wsf", ".pif", ".cpl", ".msc", ".dll"}


# -- voice notes ------------------------------------------------------------
class Recorder:
    """The microphone into memory: 16 kHz mono. ``ensure`` installs what is missing."""

    def __init__(self, ensure) -> None:
        self.ensure = ensure
        self.state = "idle"          # idle | starting | recording | failed
        self.level = 0.0
        self.levels = []
        self.error = ""
        self.started = 0.0
        self._chunks = []
        self._stream = None
        self._lock = threading.Lock()
        self._turn = 0

    @property
    def seconds(self) -> float:
        return time.monotonic() - self.started if self.state == "recording" else 0.0

    def start(self) -> None:
        with self._lock:
            if self.state in ("starting", "recording"):
                return
            self._turn += 1
            turn = self._turn
            self.state, self.error, self._chunks, self.levels = "starting", "", [], []
        threading.Thread(target=self._open, args=(turn,), daemon=True).start()

    def _open(self, turn: int) -> None:
        try:
            if not self.ensure("sounddevice"):
                raise RuntimeError("sounddevice")
            import sounddevice as sd
            stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16",
                                       blocksize=1600, callback=self.feed)
            stream.start()
        except Exception as exc:             # noqa: BLE001 - no mic, no permission
            with self._lock:
                if turn == self._turn:
                    self.state, self.error = "failed", str(exc)[:120] or type(exc).__name__
            return
        with self._lock:
            if turn != self._turn or self.state != "starting":
                stream.close()               # cancelled while it was opening
                return
            self._stream, self.state, self.started = stream, "recording", time.monotonic()

    def feed(self, indata, frames=0, time_info=None, flags=None) -> None:
        data = bytes(indata)
        samples = array.array("h", data)
        if not samples or len(self._chunks) > MAX_SECONDS * RATE // 1600:
            return
        peak = max(max(samples), -min(samples)) / 32768.0
        self.level = max(peak, self.level * 0.6)
        self.levels.append(peak)
        self._chunks.append(data)

    def stop(self) -> bytes:
        """Close the microphone and hand back what it heard."""
        with self._lock:
            stream, self._stream = self._stream, None
            self.state = "idle"
            self._turn += 1
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:                # noqa: BLE001
                pass
        data, self._chunks = b"".join(self._chunks), []
        self.level = 0.0
        return data


def waveform(pcm: bytes, bars: int = 48) -> str:
    """Loudness over time as Instinct wants it: base64 of up to 64 bytes."""
    samples = array.array("h", pcm[:len(pcm) // 2 * 2])
    if not samples:
        return ""
    bars = min(bars, len(samples))
    step = len(samples) / bars
    peaks = []
    for i in range(bars):
        part = samples[int(i * step):int((i + 1) * step) or 1]
        peaks.append(max(max(part), -min(part)) if part else 0)
    top = max(max(peaks), 1)
    return base64.b64encode(bytes(min(255, p * 255 // top) for p in peaks)).decode()


def save_voice(pcm: bytes, folder: Path, ensure) -> dict:
    """MP3 when it can be made (small, plays everywhere), otherwise WAV."""
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"voice-{time.strftime('%Y%m%d-%H%M%S')}"
    path, mime = folder / (stem + ".mp3"), "audio/mpeg"
    try:
        if not ensure("soundfile"):
            raise RuntimeError("soundfile")
        import soundfile
        with soundfile.SoundFile(str(path), "w", RATE, 1, format="MP3") as out:
            out.buffer_write(pcm, dtype="int16")
    except Exception:                        # noqa: BLE001 - WAV needs nothing
        try:
            path.unlink()
        except OSError:
            pass
        path, mime = folder / (stem + ".wav"), "audio/wav"
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(pcm)
    return {"path": str(path), "name": path.name, "size": path.stat().st_size, "mime": mime,
            "temp": True, "duration": int(len(pcm) / 2 / RATE * 1000), "waveform": waveform(pcm)}


# -- pictures ----------------------------------------------------------------
def png(width: int, height: int, rgb: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    row = width * 3
    raw = b"".join(b"\x00" + rgb[y * row:(y + 1) * row] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def bgr_to_rgb(data: bytes, width: int, height: int, bits: int, bottom_up: bool) -> bytes:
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


def dib_to_png(dib: bytes) -> bytes:
    """A clipboard bitmap (CF_DIB) as PNG; 24 and 32 bit only."""
    if len(dib) < 40:
        return b""
    head, width, height, _planes, bits, compression = struct.unpack_from("<IiiHHI", dib)
    if bits not in (24, 32) or compression not in (0, 3) or width <= 0 or not height:
        return b""
    offset = head + (12 if compression == 3 and head == 40 else 0)
    rows = abs(height)
    stride = (width * bits // 8 + 3) // 4 * 4
    if len(dib) < offset + stride * rows:
        return b""
    return png(width, rows, bgr_to_rgb(dib[offset:], width, rows, bits, height > 0))


def _win():
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    return ctypes, wintypes, user32, kernel32


def clipboard_read() -> tuple:
    """('files', [paths]) | ('image', png bytes) | ('text', str) | ('', None)."""
    if sys.platform != "win32":
        return "", None
    ctypes, wintypes, user32, kernel32 = _win()
    for _ in range(8):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return "", None

    def blob(fmt) -> bytes:
        handle = user32.GetClipboardData(fmt)
        if not handle:
            return b""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return b""
        try:
            return ctypes.string_at(pointer, kernel32.GlobalSize(handle))
        finally:
            kernel32.GlobalUnlock(handle)

    try:
        drop = user32.GetClipboardData(15)                       # CF_HDROP
        if drop:
            shell32 = ctypes.WinDLL("shell32")
            shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT,
                                               wintypes.LPWSTR, wintypes.UINT]
            paths = []
            for index in range(shell32.DragQueryFileW(drop, 0xFFFFFFFF, None, 0)):
                buffer = ctypes.create_unicode_buffer(32768)
                shell32.DragQueryFileW(drop, index, buffer, 32768)
                paths.append(buffer.value)
            return "files", paths
        data = blob(user32.RegisterClipboardFormatW("PNG"))
        if data.startswith(b"\x89PNG"):
            return "image", data
        data = dib_to_png(blob(8))                               # CF_DIB
        if data:
            return "image", data
        data = blob(13)                                          # CF_UNICODETEXT
        if data:
            return "text", data.decode("utf-16-le", "ignore").split("\0")[0]
        return "", None
    finally:
        user32.CloseClipboard()


def clipboard_write(text: str) -> bool:
    if sys.platform != "win32":
        return False
    ctypes, wintypes, user32, kernel32 = _win()
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        data = (text + "\0").encode("utf-16-le")
        handle = kernel32.GlobalAlloc(0x0002, len(data))
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return False
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        return bool(user32.SetClipboardData(13, handle))
    finally:
        user32.CloseClipboard()


def screenshot() -> bytes:
    """The whole desktop, every monitor, as PNG."""
    if sys.platform != "win32":
        return b""
    ctypes, wintypes, user32, _ = _win()
    gdi32 = ctypes.WinDLL("gdi32")
    for name in ("CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
        getattr(gdi32, name).restype = ctypes.c_void_p
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.BitBlt.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p,
                             ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    x, y, w, h = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(memory, bitmap)
    try:
        gdi32.BitBlt(memory, 0, 0, w, h, screen, x, y, 0x00CC0020)
        gdi32.SelectObject(memory, old)
        info = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0), 56)
        pixels = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(memory, bitmap, 0, h, pixels, info, 0):
            return b""
        return png(w, h, bgr_to_rgb(pixels.raw, w, h, 32, False))
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)


def pick_files(title: str = "Attach") -> list:
    """Windows' own "Open" dialog, several files allowed."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    class OpenFileName(ctypes.Structure):
        _fields_ = [("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND),
                    ("hInstance", wintypes.HINSTANCE), ("lpstrFilter", wintypes.LPCWSTR),
                    ("lpstrCustomFilter", wintypes.LPWSTR), ("nMaxCustFilter", wintypes.DWORD),
                    ("nFilterIndex", wintypes.DWORD), ("lpstrFile", ctypes.c_void_p),
                    ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", wintypes.LPWSTR),
                    ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", wintypes.LPCWSTR),
                    ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
                    ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
                    ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM),
                    ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
                    ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD),
                    ("FlagsEx", wintypes.DWORD)]

    buffer = ctypes.create_unicode_buffer(65536)
    dialog = OpenFileName()
    dialog.lStructSize = ctypes.sizeof(dialog)
    dialog.lpstrFile = ctypes.cast(buffer, ctypes.c_void_p)
    dialog.nMaxFile = len(buffer)
    dialog.lpstrTitle = title
    # explorer, multi-select, file must exist, keep the working folder
    dialog.Flags = 0x00080000 | 0x00000200 | 0x00001000 | 0x00000008
    if not ctypes.WinDLL("comdlg32").GetOpenFileNameW(ctypes.byref(dialog)):
        return []
    return split_dialog(buffer[:])


def split_dialog(raw: str) -> list:
    """'folder\\0a\\0b\\0\\0' or 'full path\\0\\0' -> full paths."""
    parts = raw.split("\0\0", 1)[0].split("\0")
    if len(parts) == 1:
        return [parts[0]] if parts[0] else []
    return [os.path.join(parts[0], name) for name in parts[1:]]


def open_path(path: Path) -> bool:
    """Open a received file; anything that can run is only shown in its folder."""
    path = Path(path)
    if sys.platform != "win32":
        return False
    if path.suffix.lower() in RISKY:
        import subprocess
        subprocess.Popen(["explorer", f"/select,{path}"])
    else:
        os.startfile(str(path))              # noqa: S606 - the user clicked it
    return True
