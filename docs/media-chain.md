# The media chain, hop by hop

Every hop below is the code that runs in the built `echo.exe` as well as from source: there is
one implementation, not two. What can differ in the exe is only whether a package is inside the
bundle (winrt, pycaw, soundcard), and that is the one thing a build can silently lose - so
`build.bat` now prints a line about it at the end of the requirements step.

    Windows session (SMTC)      ---- or, when SMTC has nothing playing, a fallback player:
      |                              VLC / AIMP / Winamp / MPC-HC  (senses/players.py)
      v
      MediaSensor            (senses/media.py)        its own thread + asyncio loop
      -> bus MEDIA              (core/bus.py)
      -> Island._on_media       (ui/island.py)           the UI thread
      -> AudioMeter             (senses/audio_meter.py)  its own thread
      -> Island._tick           (ui/island.py)           the frame loop
      -> the painted pill, the panel's strip, the progress bar

## 1. Windows session -> MediaSensor

| | |
| --- | --- |
| Function | `senses/media.py:113` `_manager_module()`, used by `MediaSensor._main` (`senses/media.py:331`) |
| Invoked | once, by the thread `echo-media` started in `MediaSensor.start` (`senses/media.py:289`), from `main.py:747`; stopped by `main.py:750` on quit |
| Connected | yes. The manager is retried with a 2 s -> 30 s backoff, so a machine whose audio service is still starting does not lose media for the session |
| Gated | `MediaSensor.available` (`senses/media.py:240`): Windows, and `winrt.windows.media.control` importable. When false `start()` prints one line and nothing runs |
| In the built app | yes, provided winrt was in the build. `echo.spec` collects the `winrt` namespace; `build.bat` now says out loud whether it made it in |

## 2. Reading a session -> a snapshot

| | |
| --- | --- |
| Function | `snapshot()` (`senses/media.py:164`), called by `_publish` (`senses/media.py:440`) inside the worker loop (`senses/media.py:331`) |
| Invoked | a poll, woken early by change events: `_subscribe` (`senses/media.py:376`) hooks `add_sessions_changed`, `add_current_session_changed`, `add_media_properties_changed`, `add_playback_info_changed`, `add_timeline_properties_changed`; each handler is `poke()` (`senses/media.py:306`) |
| Cadence | `_interval()` (`senses/media.py:362`): `PLAYING_INTERVAL_S` (1 s) while something plays **and for 3 s after it stops** (`GRACE_SECONDS`, `senses/media.py:253`), otherwise the configured `poll_ms` (minimum 1 s) |
| Position | `_live_position` (`senses/media.py:147`): the session's `position` plus the wall clock since its `last_updated_time`, clamped to the duration. Windows writes `position` only when it pushes a timeline update, so the sensor has to do this addition itself |
| Playing | `_status_playing` (`senses/media.py:80`): `value__`, `value`, a plain int, or the enum's name - in that order, because which one winrt hands back has changed between versions |
| Publishing | `_publish` (`senses/media.py:440`) tells the bus only when something on screen changed, or on the 5 s heartbeat (`HEARTBEAT_S`), or when a position drifted more than 1.2 s (`DRIFT_S`). The payload also carries `state` and `error`, which is how the panel can say why media is unavailable instead of showing an empty page |
| Gated | no |

## 2b. Players that publish no Windows media session at all

SMTC is the API a well-behaved player publishes to. VLC 3 does not, and neither does a plain
Winamp install, so while one of those plays SMTC is empty: no session to show, nothing for
the bars to follow, nothing for the play button to command. `senses/players.py` is the second
opinion for that case, and `_publish` consults it whenever no SMTC session is playing.

What each player publishes to the desktop, which is all this reads:

- **VLC 3** - a top-level window whose caption ends in ` - VLC media player`, owned by
  `vlc.exe`; the text before that suffix is the track. Whether it is playing is answered by
  its audio session: active, and a sound heard in the last ten seconds (so a quiet passage
  does not read as a pause). Transport is `WM_APPCOMMAND` with the `APPCOMMAND_MEDIA_*`
  ids. VLC 3 publishes no position, duration or cover without its web interface, so the
  progress bar stays blank rather than showing an invented one.
- **AIMP** - the window class `AIMP2_RemoteInfo` answers state, position and length
  (`WM_USER+0x77` with a property id) and takes play/pause, next, previous and a seek
  (`WM_USER+0x75`). Its shared block of the same name holds the six text fields the track
  is built from.
- **Winamp** - the window class `Winamp v1.7` answers playback state, position and length
  (`WM_USER` with its query ids) and takes its menu command ids (`WM_COMMAND`). The track is
  in the caption as `<index>. <artist> - <title> - Winamp[ [Paused]]`. AIMP opens a window of
  the same class, so the owning process decides which one is Winamp.
- **MPC-HC** - the window class `MediaPlayerClassicW`, whose caption is the file being
  played. It reports no state, so its audio is the evidence (the VLC rule), and transport is
  `WM_APPCOMMAND`.

Every message to a player is sent with a deadline (`SendMessageTimeoutW` with
`SMTO_ABORTIFHUNG`), so a player that has stopped pumping its queue costs one pass and never
the UI. Every reader answers None rather than raising, so an absent player simply means the
next reader is tried. A reader's result is the same row shape the SMTC snapshot produces,
which is why the pipeline, the bars, the pill and the panel need no special case, and
`--media-check` prints one line per reader saying what it found and why.

### Provenance of the fallback readers

`senses/players.py` is implemented against the players' own published interfaces: their
window classes and caption formats, the Win32 messages they answer and the ids inside them,
AIMP's named shared block and its field layout, and MPC-HC's window class. Those are facts
about the players, not anyone's code.

Disclosed in full: the first draft of that file was written by translating another project's
Rust readers (nova-island's `nova-sys-src/players.rs` and `vlc.rs`) - same reader order, same
helper shapes and names, comments carried over. That draft was discarded rather than shipped:
this file is a fresh implementation from the interfaces above, with its own structure,
names and comments, and no code from that project is present in it. The tests were rewritten
the same way, with this project's own examples.

## 3. Snapshot -> bus -> UI thread

| | |
| --- | --- |
| Function | `self.bus.emit(MEDIA, ...)` (`senses/media.py:473`) |
| Bus | `Bus.emit` (`core/bus.py:41`) calls each handler synchronously **on the sensor thread** |
| Thread hop | the island's handler (`ui/island.py:272`) only does `bridge.media.emit(payload)`; `media` is a Qt signal (`ui/island.py:70`), so Qt queues the call to the UI thread |
| Connected | yes - and the panel takes the same signal separately (`ui/media_panel.py:501`), so it updates even when the media page is not on screen |

## 4. Island state and the meter's instructions

| | |
| --- | --- |
| Function | `Island._on_media` (`ui/island.py:386`), connected at `ui/island.py:262` |
| Sets | `media_playing`, `media_title`, `media_app`; `meter.set_track(position, app)` (`ui/island.py:397`); `meter.set_playing(True/False)` (`ui/island.py:399`, `394`); a peek on a new track when media does not take the pill over |
| Gated | no. `media_takeover` only decides which *view* the closed pill shows, never whether the bars exist |

## 5. The meter

| | |
| --- | --- |
| Function | `AudioMeter` (`senses/audio_meter.py:244`), thread `echo-meter` from `start()` (`senses/audio_meter.py:272`) |
| Ladder | `_run` (`senses/audio_meter.py:388`) tries, in order: `_run_session_peak` (`402`, pycaw: the app's own session meter, else the output device's meter), `_run_loopback` (`429`, soundcard capture, real frequencies), `_run_clock` (`462`, the track's position + the wall clock) |
| Source note | `_set_source` prints once which one is live and why; `describe()` feeds `--media-check` |
| Paused | every tier calls `_idle()` (`366`) -> `_relax()` (`371`): the stored frame falls to zero in about half a second and stays there; no tier publishes |
| Read | `levels(count)` (`senses/audio_meter.py:310`), any thread, from the newest frame |
| Gated | the session peak tier needs pycaw; loopback needs soundcard and a capture device; the clock tier always works |

## 6. The frame loop and the painted pill

| | |
| --- | --- |
| Function | `Island._tick` (`ui/island.py:862`), driven by the `clock` QTimer; `_pace` (`ui/island.py:922`) asks for 16 ms while `media_playing`, so the bars animate wherever they are drawn |
| Bars | `self.bars.step(meter.levels(9))` and `self.mini.step(meter.levels(4))` (`ui/island.py:886`-`862`) while playing; both are stepped to zero (`865`-`866`) when it is not |
| Painted | `paintEvent` (`923`) -> `_paint_closed` (`973`): the media takeover strip (`1025`) and the four mini bars `_paint_mini_bars` (`1053`), drawn in the note view (`995`), a peek (`1013`), the eyes view (`1038`) and every other closed view (`1043`) |
| Gated | `_closed_mode` (`805`) picks the view; the mini bars are drawn whenever `media_playing`, whatever the view |

## 7. The media panel

| | |
| --- | --- |
| Function | `MediaPanel` (`ui/media_panel.py:407`), its own connection to the signal (`499`) -> `on_media` (`520`) |
| Progress | `_ticker` at 100 ms (`495`) -> `_advance` (`583`) -> `_position` (`580`) -> `interpolated_position` (`102`), from a base set by `rebase_position` (`49`) |
| Two truths | `_moving` (`419`) follows **every** poll and drives the bar; `_playing` (via `StatusFilter`, `65`) follows two agreeing polls and drives the icon only, so one disagreeing poll cannot make the icon flicker |
| Rate and stamp | the sensor's row carries `stamp` (when its position was true) and `rate`; the panel adds the wall clock since `stamp` times the rate, and re-bases only on a new track, a disagreement over half a second, or the first poll |
| Pause | `on_media` stops the bar where it is instead of re-basing on the player's slightly older timeline (`558`-`565`) |
| Strip | `self.wave` (`474`) is built with `meter=host.meter`, so the panel's waveform is the same real levels as the pill (`ui/waveform.py:111`) |

## 8. Commands (play/pause, skip, seek)

| | |
| --- | --- |
| Function | `MediaPanel._act` (`ui/media_panel.py:616`) -> `host.run_async` (a worker thread) -> `MediaController.play/pause/skip/seek` (`senses/media.py:478`) |
| Executed on | the sensor's own loop and manager (`senses/media.py:544`, `431`), so a click costs milliseconds instead of opening a new COM manager |
| One click, one action | `_command` (`senses/media.py:575`) sends the command the button promises, waits 400 ms, and only if the player did not report the new state asks for the state it wants **by name** - never a second toggle |
| Reconcile | `_reconcile` (`ui/media_panel.py:653`) puts the button and the bar where the player says, and says so in the notch when the player refused |

## Playback state lives in five places

1. `MediaSensor._playing_any` / `_current` - what Windows reports.
2. `Island.media_playing` - the same payload, on the UI thread; the bars and the pill read it.
3. `AudioMeter._playing` - an `Event` set by `set_playing`, gating every tier.
4. `MediaPanel._moving` - the progress bar's truth, updated on every poll.
5. `MediaPanel._playing` (through `StatusFilter`) - the icon only, confirmed over two polls.

## What was wrong, and what it is now

- **The progress bar kept sliding for up to a poll after a real pause, and a pause could pull it
  backwards.** Two causes: the icon waited for two agreeing polls while the sensor had already
  dropped to the slow poll (2 s by default), and the player writes its timeline a moment before
  it stops, so re-basing on that poll moved the bar back. Now the sensor keeps the fast cadence
  for 3 s after a stop, `_moving` follows every poll, and a pause stops the bar where it is.
- **The bars did not reach the floor in half a second** (7% was still on screen), so a paused
  strip looked like it was still moving. `_relax` is now 0.15 s and snaps to exactly zero.
- **The top bar source could report "no audio sessions" while the speakers were loud**: sessions
  whose process psutil cannot name were dropped, and a session that does not hand out a meter
  left nothing at all. Unnamed sessions are kept, and the output device's own meter (pycaw's
  documented recipe) is used when no session offers one.
- **`_status_playing` only understood `value__`.** A winrt version that hands back a plain int or
  `value` would have made the notch believe nothing was ever playing.
- **A build could ship with media silently off**, because the winrt packages are optional for the
  build and fail soft. `build.bat` now prints one line saying whether media and the pycaw peak
  meter are in the build, and the command that adds whichever is missing.

## The VLC answer

If he is watching his videos in VLC, echo saw **no session at all** before this: SMTC is
empty, so `sessions` was empty, `media_playing` stayed false, the bars had no source to
follow and the play button had no session to command. That single fact explains "the bars
are dead", "the progress is frozen" and "it takes two clicks", and it is why the fallback
layer exists rather than another round of fixes inside the SMTC path.

## What only his machine can confirm

- Whether his player answers the fallback messages at all: VLC's window title and its audio
  session, AIMP's remote window, Winamp's IPC window, MPC-HC's window class. Every reader
  fails soft and `--media-check` lists all four with what it found.
- Which bar source is live. The per-session meter is a Windows COM detail; if the session refuses
  the query, the device meter is used, then loopback, then the clock animation. `--media-check`
  names the one in use and says why, and `data/media-check.txt` keeps it.
- Whether the winrt change events fire on his Windows build. If they do not, the 0.25 s poll still
  delivers everything, just without the instant update.

## How to see the whole chain in one line

    py main.py --media-check          # from the project folder
    echo.exe --media-check            # the built app: it writes data\media-check.txt next to it

The file lists the packages present, every session with its app, title, status and position, the
live bar source with its note, the levels at that moment, and a play/pause round trip that says
whether the player followed the command.
