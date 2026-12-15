"""
What the speakers are actually playing, as a handful of bar heights.

Three tiers, best first; each falls through to the next when its package or
OS support is missing, and `mode` says which one is live:

  spectrum   loopback capture of the output device (package `soundcard`, Windows/WASAPI)
             -> FFT -> log-spaced bands.  Real frequencies.
  peak       the output device's peak meter (pycaw).  Real loudness, bars shaped by it.
  simulated  nothing available; bars breathe on their own.

`bands_from_samples` is pure (numpy only) so it is unit-tested.
"""
from __future__ import annotations

import math
import sys
import threading
import time

try:
    import numpy as np
except Exception:                                    # numpy is optional; without it the tiers below degrade
    np = None

RATE = 44100
CHUNK = 1024


def bands_from_samples(samples, count: int, rate: int = RATE) -> list[float]:
    """Mono float samples in [-1, 1] -> `count` log-spaced band levels in [0, 1]."""
    if np is None or len(samples) < 64:
        return [0.0] * count
    data = np.asarray(samples, dtype=np.float32)
    window = np.hanning(len(data))
    spectrum = np.abs(np.fft.rfft(data * window)) / (len(data) / 4.0)
    freqs = np.fft.rfftfreq(len(data), 1.0 / rate)
    edges = np.geomspace(60.0, min(12000.0, rate / 2 - 1), count + 1)
    levels = []
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (freqs >= low) & (freqs < high)
        peak = float(spectrum[mask].max()) if mask.any() else 0.0
        db = 20.0 * math.log10(peak + 1e-6)
        levels.append(min(1.0, max(0.0, (db + 62.0) / 52.0)))   # -62 dB .. -10 dB -> 0 .. 1
    return levels


class AudioMeter:
    """Start it while something plays, stop it when nothing does."""

    def __init__(self) -> None:
        self.mode = "simulated"
        self.loudness = 0.0
        self._bands: list[float] = [0.0] * 16
        self._running = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # -- public ----------------------------------------------------------------
    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, name="echo-meter", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def levels(self, count: int) -> list[float]:
        """`count` values in [0, 1]; resampled from whatever the live tier produces."""
        with self._lock:
            bands = list(self._bands)
        if not bands:
            return [0.0] * count
        out = []
        for i in range(count):
            position = i * (len(bands) - 1) / max(1, count - 1)
            low = int(position)
            high = min(len(bands) - 1, low + 1)
            out.append(bands[low] + (bands[high] - bands[low]) * (position - low))
        return out

    # -- tiers -----------------------------------------------------------------
    def _publish(self, bands: list[float]) -> None:
        with self._lock:
            self._bands = bands
        self.loudness = sum(bands) / max(1, len(bands))

    def _run(self) -> None:
        if sys.platform == "win32":
            if self._run_spectrum() or self._run_peak():
                return
        self._run_simulated()

    def _run_spectrum(self) -> bool:
        try:
            import soundcard as sc
            speaker = sc.default_speaker()
            mic = sc.get_microphone(speaker.name, include_loopback=True)
            with mic.recorder(samplerate=RATE, channels=1, blocksize=CHUNK) as recorder:
                self.mode = "spectrum"
                while self._running:
                    block = recorder.record(numframes=CHUNK)[:, 0]
                    self._publish(bands_from_samples(block, 16))
            return True
        except Exception:
            return False

    def _run_peak(self) -> bool:
        try:
            import comtypes
            comtypes.CoInitialize()
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
            device = AudioUtilities.GetSpeakers()
            interface = device.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
            meter = cast(interface, POINTER(IAudioMeterInformation))
            self.mode = "peak"
            t = 0.0
            while self._running:
                peak = float(meter.GetPeakValue())
                t += 0.05
                shaped = []
                for i in range(16):
                    wobble = 0.55 + 0.45 * math.sin(t * (2.0 + i * 0.37) + i)
                    shaped.append(min(1.0, peak ** 0.6 * 1.15 * wobble))
                self._publish(shaped)
                time.sleep(0.033)
            return True
        except Exception:
            return False

    def _run_simulated(self) -> None:
        self.mode = "simulated"
        t = 0.0
        while self._running:
            t += 0.05
            self._publish([0.25 + 0.55 * abs(math.sin(t * (1.3 + i * 0.21) + i * 0.8)) for i in range(16)])
            time.sleep(0.04)
