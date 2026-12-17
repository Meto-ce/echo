"""
What the speakers are actually playing, as a handful of bar heights.

The bars must move, so there is a ladder of sources and the first one that works
is used. Which one is live is printed once and reported by `describe()`:

  session-peak  the playing app's own peak meter (pycaw, per audio session).
                No capture device and no loopback: it is the loudness of that app.
  loopback      loopback capture of the output device (package `soundcard`).
                Real frequencies, and it needs a capture device to exist.
  clock         nothing to measure, so the bars are driven by the track itself:
                its playback position plus the wall clock since the last poll.
                Deterministic (the same second of the same track looks the same)
                and always moving while something plays.

When the meter stops it says why in one line (`source_note`), so a person is never
left with dead bars and no explanation.

One thread for the whole run. `start()` opens the source once, `set_playing()`
gates the work, and `stop()` only clears a flag: it never joins, because the notch
calls it from the UI thread between two painted frames, and a one second join
there is exactly the stutter this file used to cause. `levels()` is safe from any
thread and always answers immediately from the newest frame.

`Shaper` is why the bars move with quiet music as well as loud: a slow automatic
gain follows the loudest thing each band has played recently, so a soft passage
still uses the height of the pill instead of sitting at the floor.

`bands_from_samples`, `clock_frame` and `Shaper` are pure, so they are unit-tested.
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
BANDS = 16
FRAME_SECONDS = CHUNK / float(RATE)                  # one spectrum frame is 23 ms of sound

SOURCES = ("session-peak", "loopback", "clock")

SILENT_FLOOR = 0.004        # a peak or a band this low is silence, not quiet music
SILENT_SECONDS = 2.5        # a source that stays silent this long while playing is not working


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


def clock_frame(position: float, count: int = BANDS) -> list[float]:
    """Bars made from the track itself: its position, and nothing else.

    Same position, same picture, so the animation is tied to the track rather than to
    how long a window has been open. It is a fallback, not a measurement, but it is
    always alive, which is what "the bars never move" was really about.
    """
    t = max(0.0, float(position))
    swell = 0.45 + 0.55 * abs(math.sin(t * 0.55))                 # the whole strip breathes slowly
    return [min(1.0, 0.10 + 0.85 * swell * abs(math.sin(t * (1.9 + i * 0.31) + i * 0.77)) ** 1.3)
            for i in range(count)]


def peak_frame(peak: float, moment: float, count: int = BANDS) -> list[float]:
    """One loudness number spread over the bands, with a shape that moves while it plays."""
    level = max(0.0, min(1.0, float(peak)))
    return [min(1.0, level ** 0.6 * 1.15 * (0.55 + 0.45 * math.sin(moment * (2.0 + i * 0.37) + i)))
            for i in range(count)]


class Shaper:
    """Raw band levels -> what the bars show: automatic gain, quick attack, slow release.

    Without the gain, a quiet track sits near the floor and a loud one pins the bars,
    so the bars stop looking like the music. The gain follows the recent peak of each
    band, which keeps the shape of the sound visible at any volume.
    """

    def __init__(self, count: int = BANDS, attack: float = 20.0, release: float = 6.0,
                 hold_seconds: float = 1.5, gain_floor: float = 0.18, gamma: float = 0.75) -> None:
        self.count = count
        self.attack = attack
        self.release = release
        self.hold_seconds = max(0.2, hold_seconds)
        self.gain_floor = gain_floor
        self.gamma = gamma
        self.value = [0.0] * count
        self.peak = [gain_floor] * count

    def push(self, raw, playing: bool = True, dt: float = 1.0 / 60.0) -> list[float]:
        dt = max(1e-4, min(0.25, float(dt)))
        decay = math.exp(-dt / self.hold_seconds)
        for index in range(self.count):
            level = 0.0
            if index < len(raw):
                try:
                    level = max(0.0, min(1.0, float(raw[index])))
                except (TypeError, ValueError):
                    level = 0.0
            self.peak[index] = max(level, self.peak[index] * decay)
            target = 0.0
            if playing and self.peak[index] > 0.001:
                target = min(1.0, level / max(self.gain_floor, self.peak[index])) ** self.gamma
            rate = self.attack if target > self.value[index] else self.release
            self.value[index] += (target - self.value[index]) * min(1.0, rate * dt)
        return list(self.value)


class SessionPeaks:
    """The peak meter of each app that is making sound, through pycaw. No capture device.

    Two ways to the same number, because the first one is not always offered: the playing
    app's own session meter when Windows hands it out, and otherwise the output device's
    meter, which is pycaw's own documented recipe and always exists. Either way it is real
    loudness, not an animation.
    """

    REFRESH_SECONDS = 3.0

    def __init__(self, enumerator=None, device_meter=None) -> None:
        self._enumerator = enumerator
        self._meters: dict[str, object] = {}
        self._read_at = 0.0
        self._device = device_meter            # the output device's own meter, opened on first need
        self._device_tried = device_meter is not None
        self.error = ""

    def available(self) -> bool:
        if self._enumerator is not None:
            return True
        try:
            import comtypes  # noqa: F401
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation  # noqa: F401
            return True
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"
            return False

    def _enumerate(self) -> dict[str, object]:
        if self._enumerator is not None:
            return dict(self._enumerator())
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        found: dict[str, object] = {}
        for session in AudioUtilities.GetAllSessions():
            try:
                process = session.Process
                name = (process.name() if process is not None else "") or ""
            except Exception:
                name = ""
            if not name:
                # psutil cannot name every session (the system sounds one, a protected app).
                # The meter is still real, so keep it and let "the loudest session" pick it.
                name = f"session{len(found)}"
            try:
                found[name.lower()] = session._ctl.QueryInterface(IAudioMeterInformation)
            except Exception:
                continue
        return found

    def _device_peak(self) -> float | None:
        """The output device's own peak, opened once. pycaw's documented recipe."""
        if self._device is None and not self._device_tried:
            self._device_tried = True
            try:
                from ctypes import POINTER, cast

                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
                interface = AudioUtilities.GetSpeakers().Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
                self._device = cast(interface, POINTER(IAudioMeterInformation))
            except Exception as error:
                self._device = None
                self.error = f"{type(error).__name__}: {error}"
        return self._value(self._device) if self._device is not None else None

    def refresh(self) -> None:
        try:
            self._meters = self._enumerate()
            self.error = "" if self._meters else "no audio sessions"
        except Exception as error:
            self._meters = {}
            self.error = f"{type(error).__name__}: {error}"
        self._read_at = time.monotonic()

    def peak(self, app: str = "") -> float | None:
        """Loudness of `app`'s session (0..1), the loudest session, or the output device.

        None only when nothing can be measured at all, which is what sends the meter on to
        the next source. An empty enumeration is retried on the refresh interval, never on
        every frame.
        """
        if time.monotonic() - self._read_at > self.REFRESH_SECONDS:
            self.refresh()
        if not self._meters:
            return self._device_peak()
        wanted = (app or "").strip().lower()
        if wanted:
            for name, meter in self._meters.items():
                if wanted in name or name.startswith(wanted):
                    value = self._value(meter)
                    if value is not None:
                        return value
        best = 0.0
        seen = False
        for meter in self._meters.values():
            value = self._value(meter)
            if value is None:
                continue
            seen = True
            best = max(best, value)
        if seen:
            return best
        return self._device_peak()             # no session hands out a meter: the device's is the truth

    @staticmethod
    def _value(meter) -> float | None:
        try:
            return max(0.0, min(1.0, float(meter.GetPeakValue())))
        except Exception:
            return None


class AudioMeter:
    """Start it while something plays, stop it when nothing does. Neither call blocks."""

    def __init__(self, count: int = BANDS, tiers=None, session_peaks=None) -> None:
        self.count = count
        self.mode = "clock"                  # kept for anything that read it before
        self.source = ""                     # session-peak | loopback | clock, once started
        self.source_note = "not started"
        self.loudness = 0.0
        self._lock = threading.Lock()
        self._levels: list[float] = [0.0] * count
        self._shaper = Shaper(count)
        self._playing = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._position = 0.0
        self._position_at = time.monotonic()
        self._app = ""
        self._peaks = session_peaks or SessionPeaks()
        self._silent = 0.0                   # seconds the live source has reported nothing while playing
        self.fallback_note = ""              # why the previous source was dropped, for --media-check
        self.tiers = tiers or (self._run_session_peak, self._run_loopback, self._run_clock)

    # -- public ----------------------------------------------------------------
    @property
    def playing(self) -> bool:
        return self._playing.is_set()

    def start(self) -> None:
        """Begin sampling. Idempotent, and it never waits for a device to open."""
        with self._lock:
            self._stop.clear()
            self._playing.set()
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="echo-meter", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Stop sampling. The last frame stays on screen; the thread is not joined here."""
        self._playing.clear()

    def shutdown(self) -> None:
        """Stop for good (the app is closing). Safe from any thread."""
        self._playing.clear()
        self._stop.set()

    def set_playing(self, playing: bool) -> None:
        """The one call the UI makes: nothing playing means no capture and the bars fall."""
        if playing:
            self.start()
        else:
            self.stop()

    def set_track(self, position: float | None = None, app: str = "") -> None:
        """What is playing, so the fallback animation follows the track and the peak tier
        picks the right app. Called on every media update, from the UI thread."""
        if position is not None:
            try:
                self._position = max(0.0, float(position))
            except (TypeError, ValueError):
                pass
            self._position_at = time.monotonic()
        if app:
            self._app = str(app)

    def levels(self, count: int) -> list[float]:
        """`count` values in [0, 1]; resampled from the newest frame, immediately."""
        with self._lock:
            bands = list(self._levels)
        if not bands:
            return [0.0] * count
        if count == len(bands):
            return bands
        out = []
        for i in range(count):
            position = i * (len(bands) - 1) / max(1, count - 1)
            low = int(position)
            high = min(len(bands) - 1, low + 1)
            out.append(bands[low] + (bands[high] - bands[low]) * (position - low))
        return out

    def describe(self) -> list[str]:
        """Plain lines for --media-check: which source, why, and what it is showing right now."""
        levels = self.levels(8)
        lines = [f"bar source: {self.source or 'not started'}",
                 f"bar source note: {self.source_note}"]
        if self.fallback_note:
            lines.append(f"dropped: {self.fallback_note}")
        return lines + [
                f"levels now: {', '.join(f'{value:.2f}' for value in levels)}",
                f"loudness: {self.loudness:.3f}"]

    # -- frames ----------------------------------------------------------------
    def _set_source(self, source: str, note: str) -> None:
        """Say once which source is live, so a still bar always has an explanation."""
        if source == self.source:
            return
        self.source = source
        self.mode = source
        self.source_note = note
        self._silent = 0.0
        print(f"[media] bars from {source}: {note}")

    def _publish(self, bands, dt: float = 1.0 / 60.0, playing: bool = True) -> None:
        """Shape one frame and store it. The only writer of `_levels`."""
        shaped = self._shaper.push(bands, playing=playing, dt=dt)
        with self._lock:
            self._levels = shaped
        self.loudness = sum(shaped) / max(1, len(shaped))

    def _publish_ready(self, values) -> None:
        """Store a frame that is already the right shape (the clock tier draws its own envelope).

        It skips the shaper on purpose: the gain is there to make real audio visible, and
        applying it to a made-up animation would flatten every band to the same height.
        """
        shaped = [max(0.0, min(1.0, float(value))) for value in values]
        with self._lock:
            self._levels = shaped
        self.loudness = sum(shaped) / max(1, len(shaped))

    def _idle(self, seconds: float = 0.05) -> None:
        """Nothing is playing: let the bars fall away and do not hold the audio device."""
        self._relax(seconds)
        time.sleep(seconds)

    def _relax(self, seconds: float) -> None:
        """Ease the stored frame down instead of dropping it: bars that fall look alive, bars that blink do not.

        A sixth of a second, and then exactly zero. A third of a second was too slow: half a
        second after a pause the stored frame was still at 7% and the panel's strip kept a
        visible residue, which is a bar that looks like it is still moving. The frame now
        reaches the floor inside half a second and stays there.
        """
        factor = math.exp(-max(0.0, seconds) / 0.15)
        with self._lock:
            values = [value * factor for value in self._levels]
            if max(values, default=0.0) < 0.05:          # close enough: make it exactly nothing
                values = [0.0] * len(values)
            self._levels = values
        self.loudness = sum(self._levels) / max(1, len(self._levels))

    # -- the worker ------------------------------------------------------------
    def _run(self) -> None:
        try:
            for tier in self.tiers:
                try:
                    if tier():
                        return
                except Exception as error:               # a broken tier falls through, it never ends the meter
                    print(f"[media] bar source failed: {type(error).__name__}: {error}")
                    continue
            self._run_clock()
        finally:
            with self._lock:
                self._thread = None

    def _run_session_peak(self) -> bool:
        """The playing app's own peak meter: real loudness, and no capture device at all."""
        if not self._peaks.available():
            return False
        first = self._peaks.peak(self._app)
        if first is None:
            return False
        self._set_source("session-peak", "a pycaw peak meter (the playing app's, else the output device's), "
                                         "no capture device")
        started = time.monotonic()
        while not self._stop.is_set():
            if not self._playing.is_set():
                self._idle()
                continue
            value = self._peaks.peak(self._app)
            if value is None:
                return False                             # the app closed: the next source takes over
            self._silent = self._silent + 0.033 if value <= SILENT_FLOOR else 0.0
            if self._silent > SILENT_SECONDS:
                self.fallback_note = (f"session-peak reported silence for {SILENT_SECONDS:.0f}s while the "
                                      f"session said it was playing")
                print("[media] " + self.fallback_note + "; trying the next source")
                return False
            self._publish(peak_frame(value, time.monotonic() - started), dt=0.033)
            time.sleep(0.033)
        return True

    def _run_loopback(self) -> bool:
        """Loopback capture of what the speakers play: real frequencies."""
        if sys.platform != "win32":
            return False
        try:
            import soundcard as sc
            speaker = sc.default_speaker()
            mic = sc.get_microphone(speaker.name, include_loopback=True)
        except Exception as error:
            self.source_note = f"loopback unavailable: {type(error).__name__}: {error}"
            return False
        while not self._stop.is_set():
            if not self._playing.is_set():
                self._idle()
                continue
            try:
                with mic.recorder(samplerate=RATE, channels=1, blocksize=CHUNK) as recorder:
                    self._set_source("loopback", "loopback capture of the output device (soundcard)")
                    while not self._stop.is_set() and self._playing.is_set():
                        block = recorder.record(numframes=CHUNK)[:, 0]
                        bands = bands_from_samples(block, self.count)
                        self._silent = self._silent + FRAME_SECONDS if max(bands) <= SILENT_FLOOR else 0.0
                        if self._silent > SILENT_SECONDS:
                            self.fallback_note = (f"loopback capture returned silence for {SILENT_SECONDS:.0f}s "
                                                  f"while the session said it was playing")
                            print("[media] " + self.fallback_note + "; trying the next source")
                            return False
                        self._publish(bands, dt=FRAME_SECONDS)
            except Exception as error:
                self.source_note = f"loopback stopped: {type(error).__name__}: {error}"
                return False                             # the device went away: fall through
        return True

    def _run_clock(self) -> bool:
        """Nothing to measure: bars driven by the track's position and the clock, so they always move."""
        self._set_source("clock", "nothing to measure, so the bars follow the track's position")
        while not self._stop.is_set():
            if not self._playing.is_set():
                self._idle()
                continue
            moment = self._position + (time.monotonic() - self._position_at)
            self._publish_ready(clock_frame(moment, self.count))
            time.sleep(0.04)
        return True
