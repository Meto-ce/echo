"""Voice notes played inside the notch: play, pause, seek.

The file is decoded to memory with PyAV (it reads what phones record: ogg/opus,
m4a, webm, mp3, wav), so the position is just an index and seeking is instant.
"""
from __future__ import annotations

import array
import threading

RATE = 48000
MAX_SECONDS = 20 * 60


def decode(path) -> bytes:
    """Any audio file as 16 bit mono at 48 kHz."""
    import av
    chunks, total = [], 0
    with av.open(str(path)) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)

        def take(frames) -> None:
            nonlocal total
            for frame in frames:
                data = bytes(frame.planes[0])[:frame.samples * 2]
                chunks.append(data)
                total += len(data)

        for frame in container.decode(container.streams.audio[0]):
            take(resampler.resample(frame))
            if total > MAX_SECONDS * RATE * 2:
                break
        take(resampler.resample(None))
    if not total:
        raise ValueError("no sound in the file")
    return b"".join(chunks)


def bars(pcm: bytes, count: int = 48) -> list:
    """Loudness for drawing, 0..255, when the message carries no waveform."""
    samples = array.array("h", pcm)
    step = max(1, len(samples) // count)
    peaks = []
    for i in range(count):
        part = samples[i * step:(i + 1) * step:8]     # every 8th is plenty to draw
        peaks.append(max(max(part), -min(part)) if part else 0)
    top = max(max(peaks), 1)
    return [min(255, p * 255 // top) for p in peaks]


class Player:
    """One voice note at a time; each remembers where it was paused."""

    def __init__(self, ensure, on_fail=None, stream_factory=None) -> None:
        self.ensure = ensure
        self.on_fail = on_fail or (lambda path: None)
        self.stream_factory = stream_factory
        self.lock = threading.RLock()
        self.key = ""
        self.loading = ""           # key being downloaded or decoded
        self.playing = False
        self.pcm = b""
        self.levels = []
        self.position = 0           # bytes into pcm
        self.resume = {}            # key -> fraction
        self.stream = None
        self.finished = False
        self.turn = 0

    # -- what the drawing asks ---------------------------------------------
    def progress(self, key: str) -> float:
        with self.lock:
            if key == self.key and self.pcm:
                return min(1.0, self.position / len(self.pcm))
            return self.resume.get(key, 0.0)

    @property
    def duration_ms(self) -> int:
        return len(self.pcm) * 1000 // (RATE * 2)

    # -- loading -------------------------------------------------------------
    def prepare(self, key: str) -> int:
        """Say a note is on its way; returns a ticket that load() must match."""
        with self.lock:
            self.pause()
            self._remember()
            self.turn += 1
            self.loading = key
            return self.turn

    def cancel(self) -> None:
        with self.lock:
            self.turn += 1
            self.loading = ""

    def load(self, ticket: int, key: str, path, start: float = 0.0) -> None:
        """Decode and play. Slow the first time (libraries), so call off the UI."""
        try:
            if not (self.ensure("av") and self.ensure("sounddevice")):
                raise RuntimeError("the audio libraries are missing")
            pcm = decode(path)
            levels = bars(pcm)
        except Exception:                    # noqa: BLE001 - say so, offer the file
            with self.lock:
                if ticket != self.turn:
                    return
                self.loading = ""
            self.on_fail(path)
            return
        with self.lock:
            if ticket != self.turn:
                return                       # another note was tapped meanwhile
            self.key, self.pcm, self.levels, self.loading = key, pcm, levels, ""
            self.position = 0
            self.seek(start or self.resume.get(key, 0.0))
            self.play()

    # -- transport -----------------------------------------------------------
    def play(self) -> bool:
        with self.lock:
            if not self.pcm or self.playing:
                return self.playing
            if self.position >= len(self.pcm):
                self.position = 0
            self.finished = False
            try:
                self.stream = self._open()
                self.stream.start()
            except Exception:                # noqa: BLE001 - no output device
                self._close()
                return False
            self.playing = True
            return True

    def pause(self) -> None:
        with self.lock:
            self.playing = False
        self._close()

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def seek(self, fraction: float) -> None:
        with self.lock:
            fraction = max(0.0, min(1.0, fraction))
            self.position = int(fraction * len(self.pcm)) // 2 * 2
            self.finished = False

    def poll(self) -> None:
        """Called every tick: a note that ran out goes back to its start."""
        if self.finished:
            self.pause()
            with self.lock:
                self.finished, self.position = False, 0
                self.resume.pop(self.key, None)

    def stop(self) -> None:
        self.cancel()
        self.pause()
        with self.lock:
            self.key, self.pcm, self.levels, self.position = "", b"", [], 0
            self.resume.clear()

    # -- plumbing ------------------------------------------------------------
    def _remember(self) -> None:
        if self.key and self.pcm:
            self.resume[self.key] = self.position / len(self.pcm)

    def _open(self):
        if self.stream_factory:
            return self.stream_factory(self.fill)
        import sounddevice as sd
        return sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", callback=self.fill)

    def _close(self) -> None:
        # Outside the lock: stopping waits for the callback, which takes it.
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:                # noqa: BLE001
                pass

    def fill(self, out, frames, time_info=None, status=None) -> None:
        wanted = frames * 2
        chunk = self.pcm[self.position:self.position + wanted]
        self.position += len(chunk)
        out[:len(chunk)] = chunk
        if len(chunk) < wanted:
            out[len(chunk):wanted] = bytes(wanted - len(chunk))
            self.finished = True


def button_down() -> bool:
    """Is the main mouse button held right now? Echo reports no release."""
    import sys
    if sys.platform != "win32":
        return False
    import ctypes
    user32 = ctypes.windll.user32
    key = 0x02 if user32.GetSystemMetrics(23) else 0x01      # swapped buttons
    return bool(user32.GetAsyncKeyState(key) & 0x8000)
