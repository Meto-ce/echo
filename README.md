# echo 2.32.0

## Install

1. Download `echo_2.32.0.zip` from the [releases page](https://github.com/Meto-ce/echo/releases).
2. Unpack it anywhere (or run `echo-Setup-2.32.0.exe` when the release has one).
3. Run `run.cmd`. Python 3.10 or newer has to be installed first (see [Run](#run)).

Licence: MIT, see `LICENSE`. Code signing is not set up yet: [docs/SIGNING.md](docs/SIGNING.md).

## Instinct: voice, check-up, scripts, plans

The Instinct tab has four screens: **Chat**, **Health**, **Plans** and **Tools**.
The control level is a chip in the header on every screen (Asks first / Auto / Full), so
it is never something you have to remember.

* **Voice**: the speaker button reads new replies aloud; each reply also has its own speak button. Arabic needs an Arabic voice installed in Windows (Settings > Time & language > Speech).
* **Health**: a read-only check of disks, memory, protection, firewall, drivers, system errors and network, with an HTML report in `data/reports`. A check that could not be read is shown as such, never as fine.
* **Scripts**: saved in `data/scripts`. The screen says what each one does (the first line of
  its own docstring), and running one always waits for «تأكيد»: the first press asks, the
  second runs it. It runs on a worker, so the notch keeps drawing, and what the script
  printed comes back under the list. **New** opens the chat with the sentence started, and
  «اعمل سكربت ...» turns it into a script: cleaning a folder, backing one up, the biggest
  files, finding a file by name, and sorting a folder by kind. The ones that change files
  print first and need `--go`.
* **Plans**: tick steps in the tab, or open a plan as a page.
* **Typed commands**: «افحص الجهاز», «اقرا الرد», «اسكت», «الخطط», «علم انستنكت» (tells Instinct what echo can do; do this once).

Writing code or settings inside echo, installing an unknown package, typing text with line breaks and opening a path now wait for «تأكيد» too.

## Autonomy and extensions

Choose a level in **Instinct > Tools**. Only you can change it.

| Level | Runs without «تأكيد» | Still asks |
| --- | --- | --- |
| Ask me (default) | safe steps, and writes of ordinary files inside echo | everything risky |
| Auto | also files anywhere, closing apps, locking | code, commands, mouse, keyboard |
| Full | also code, commands, scripts, extensions, mouse, keyboard | deleting, power, echo's code and settings, secret-looking files, commands that look destructive |

**In Full, these limits catch accidents; they are not a security wall.** Code that runs unasked can do anything your Windows account can, including getting round the list. A file or web page that Instinct reads could try to steer it. Use Full while you are watching, and go back to Ask me afterwards.

**Extensions** are new abilities Instinct writes: one folder each in `data/capabilities`, each run in its own process. In Ask me and Auto they ask until you press **Trust**; editing the code removes the trust.

echo also asks Instinct by itself: **Fix it** after a check-up, **Run** on a plan, and the optional automatic check-up (Settings > Instinct).

## Notifications troubleshooting

Open the **Notifications** tab and use **Test** to verify that Echo can render a notification in the collapsed notch. This test does not depend on Windows notification access. Then enable **Windows** in the same tab and send a notification from another app. If Windows notifications cannot be read, the status line reports the database/reader error instead of appearing silently empty. Echo reads Windows notification history; it does not delete or modify Windows notifications.

A real notch for Windows: a black pill that hangs from the top edge of the
screen, opens into a panel, and is built out of skills you can add to.

**The C++ half draws. The Python half decides.** Every pixel you see is a list of
drawing operations produced by Python and executed by a Direct2D renderer, so a
new skill never needs a compiler.

```
echo.exe            the host: window, Direct2D, input, tray, hotkey
python/main.py           the brain: layout, state, skills, settings
python/echo/*.py         canvas, view compiler, skills, media, system, notch
skills/<id>/             one folder per skill
themes/*.json            colour tokens
data/                    your settings, notes and logs (created on first run)
```

## Run

1. `run.cmd` (installs one optional package the first time), or just start
   `echo.exe`.
2. Hover the notch at the top of the screen, or press **Ctrl+Alt+E**.
3. Right-click the notch or the tray icon for the menu; **Quit** is there.

Windows 10/11 64-bit. **Python 3.10 or newer must already be installed**
(python.org); echo does not bundle Python. `run.cmd` looks for `py` or `python`
and says what to do when it finds neither.

## What is in it

| Part | What it does |
| --- | --- |
| Notch | A shape flush with the screen edge, rounded underneath, that springs open and closed |
| Tabs | One icon per skill, plus settings |
| Media | Cover art, scrolling title, live equalizer, seek bar, previous / play / next. The closed notch is a mini player: click the bars to pause, hover for all three buttons. With lyrics it grows one more row, centred under the title, for the line being sung |
| System | CPU, memory, battery, clock |
| Timer | Countdown with +1 / -1 minute, start, pause, reset |
| Notes | Grabs the clipboard into `data/notes.txt`; open the file from the notch |
| Badges | A round badge pops out beside the notch for a track change, a tab switch or a notification; click it to jump there |
| Peek | Hover the notch: it widens and two bubbles slide out, the date on the left and the clock on the right. Click to open properly |
| Settings | A window of its own, floating under the notch: 11 themes, accent, shape, motion, behaviour, live preview |
| Notification centre | Reads Windows' own notifications from every app, plus echo's: app-aware marks, live notch toasts, time, open, dismiss, clear, per-app rules and DND |
| Quick reply | On a chat notification, pick a canned reply and it is typed into the app's own message box - you press Enter |
| Chat | Type in the notch and talk to any OpenAI-compatible model; the conversation is kept |
| Disk | Measures temp files, browser caches and the recycle bin, then deletes only the groups you tick |
| System controls | Volume and mute, brightness, Wi-Fi toggle, Bluetooth settings and live system probes |

Settings are saved to `data/settings.json` as you change them.

## Themes and shape

Eleven themes ship in `themes/`. Put your own JSON files in `data/themes/`: they
survive updates, and one with the same `name` replaces the built-in theme. Press
**Reload** in Settings > Skills, or restart, to pick them up.

```json
{ "name": "Mine", "bg": "#101014", "accent": "#FF5C8A" }
```

That is enough: card shades, outline and text-on-accent are derived. The other
tokens are `bg_to` (gradient), `bg_alt`, `card`, `card_alt`, `line`, `text`,
`muted`, `accent_alt`, `on_accent`, `danger`, `success`, `warning`, `rim`,
`radius`, `ear`, `corner` (`smooth` or `round`), `glow`, `shadow` and `order`.

**Settings > Shape** overrides the theme's geometry: notch or island, corner
style and radius, the flare into the screen edge, and sizes.

## How it moves

* **The shape leans toward the pointer.** Opening starts from where you touched
  the notch and settles back to the centre as it reaches full size, driven by a
  frame-rate independent spring (never a linear tween).
* **Content arrives in order.** Each row inside a panel fades in and lifts a few
  pixels, a beat after the row above it, instead of appearing at once.
* **Light reacts to state.** The glow is faint when idle, warmer while something
  is playing, and swells briefly for a notification.
* **The collapsed pill shows real content**: waveform bars driven by the actual
  playback position (they stop when the track does) or breathing eyes that blink
  and go quiet when you are away. Or the clock, if you turn that on.
* **The motion is timed, not counted.** Windows' timer is quantised to ~15.6 ms
  and fires late under load, so the host raises the timer resolution to 1 ms and
  measures real time with the performance counter. Python then advances the
  animation in fixed 1/120 s steps, so a late frame catches up in the right
  amount of motion instead of jumping, and the same animation looks identical on
  a slow laptop and a fast desktop.
* **Only the moved part reaches the desktop.** The window is one layered
  surface, but each frame uploads just the rectangle covering the old and new
  outlines, so a hover costs a few hundred kilobytes instead of two megabytes.
* **Nothing runs hot.** Python tells the host how often it needs frames: 60 fps
  while something is moving, 30 for the equalizer and scrolling titles, 10 when
  nothing is, and frames are only sent
  when the picture actually changes. The moment the pointer touches the window
  the host goes back to 60 fps by itself, so hovering never waits for the next
  idle frame.
* **One spring drives the opening.** Width and height are read from the same
  progress value, so the shape never stretches unevenly, and the end of the
  animation snaps within a fraction of a pixel instead of popping.
* **The two faces never overlap.** The collapsed face is gone before the panel
  starts, so no frame draws both.

## The shape

The default theme, **Black**, is a solid black notch with the Mac's geometry:
square at the top because it is part of the edge, generously rounded underneath,
no border worth noticing, and nothing drawn outside it. Seven other themes are
there for colour, but Black is what it starts as. The corner radius is a setting
if you want it rounder still.

## Peek, then open

Hovering does not throw the whole panel at you any more. The notch widens a
little and two bubbles slide out of its ends: the date on the left, the clock on
the right, both in the notch's own colours. Click either one, or the notch
itself, and it opens. A click anywhere else on the screen puts it away.

Both bubbles can be switched off in settings, and the clock can be 12 or 24
hour.

## Settings

Open it with the gear in the notch, or **Settings** in the tray menu.

| Tab | What you can change |
| --- | --- |
| General | Click and hover behaviour, delays, badges, sounds, clock, start with Windows, mouse wheel, date language |
| Look | Theme, accent, idle face, motion, opacity, glow, fading, bubbles, mini player |
| Shape | Notch or island, corners, edge flare, open and closed size, position, monitor, frame rate |
| Games | Full-screen behaviour and gaming mode |
| Skills | Turn skills on or off, reorder, import a zip, export one, update them, reload, open the folder, create a new one |
| Updates | Check the app's GitHub releases and install one |

## Full screen and games

Over a full-screen video or app the notch is hidden until you push the pointer
against the top of the screen (or choose *Hide*, *Mini* or *Show*). Mini is a
small click-through clock. Presentations always hide it.

Gaming mode starts by itself for exclusive full screen and for full-screen
programs in Steam, Epic, Riot, GOG, Ubisoft, EA and Xbox folders. For any other
game, open the Games tab after playing and choose **Always treat … as a game**.

## Usable-app basics

* One running copy is enforced with a process mutex; starting it again reveals
  the existing instance.
* “Start with Windows” is available from the tray menu and is stored in the
  current-user Run registry key.
* The tray menu exports or imports `data/settings.json`, resets settings, copies
  a Doctor report, cycles monitors, opens settings, restarts Python, and checks for updates.
* Python-side crashes are automatically restarted by a watchdog after 3 seconds.
  Host and Python logs rotate after 2 MB.
* The window honors the taskbar work area and supports cycling among monitors.
* `py python/main.py --doctor` writes `data/doctor.json` with the version,
  platform, interpreter, settings, themes, skills, paths and disk information.
* `setup.iss` is a ready Inno Setup installer definition. Build it with
  `iscc setup.iss` after building `echo.exe`.
* `tools/updater.py` checks GitHub Releases for `echo.exe`. Configure
  `data/updater.json` as `{"repository":"owner/repository"}`.

## Modes

* `notch`: flush with the top edge of the screen, square at the top,
  rounded underneath, with a small flare into the edge.
* `island` (default): a floating pill a few pixels below the edge, rounded on all sides.

Switch with the Mode row in settings.

## The skills

| Skill | What it does |
|---|---|
| Media | Play, skip, seek, ±10 s, volume and mute, copy the song name, recently played, and the words: the line being sung, from LRCLIB, with the line in the closed notch switchable |
| Timer | Countdown with presets, stopwatch with laps, Pomodoro (25/5/15); survives a restart |
| Notes | Add, pin, tick off, copy, delete with undo, filter All / To do / Done |
| System | CPU and memory history, disk, battery, volume, brightness, Wi-Fi, Bluetooth, DND, snip, lock, sleep |
| Inbox | All / Unread / Muted apps, full message view, reply, mute an app, mark all read |
| Chat | Message bubbles, click a reply to copy it, retry, new chat, suggestions |
| Shelf | File tiles with previews, pin, show in folder, copy path, zip all |
| Selection | Ask the model, change case, tidy spaces, save to Notes, search the web |
| Disk cleanup | Temp, browser, thumbnail, shader, crash dump and Recycle bin; Clean asks twice |
| HUD | Volume and brightness bars, Caps Lock, charger and low battery |
| Voice | Offline speech; stops by itself after you stop talking |
| Control | No tab, no view: every capability echo has on this machine, one file each, with a catalogue that is the contract. See below |

The built-in skills draw themselves with the shared kit in `python/echo/ui.py`.
A skill may add `height(ctx, width)` to ask for a taller panel.

## Commands in the chat

The Instinct tab is also where echo takes orders. Type a line in Arabic or
English, press Enter, and the notch does it:

| Type | Get |
| --- | --- |
| `شغّل الموسيقى` / `وقف الموسيقى` / `اللي بعدها` | Media transport |
| `play` / `pause` / `stop the music` / `next` / `previous` | The same, in English |
| `شغّل love me` / `شغّل بحبك` | That song on YouTube Music |
| `ارفع الصوت` / `وطي الصوت` / `اكتم` / `نور الشاشة` | Volume and brightness |
| `مؤقت 5 دقايق` / `timer 5 minutes` / `المؤقت` | A countdown, and how much is left |
| `اكتب نوتة اشتري لبن` / `النوتس` | Notes |
| `سكرين شوت` / `screenshot` | The desktop saved to `data/screenshots/` |
| `افتح الميديا` / `اقفل` | Tabs |
| `حالة النظام` / `system status` / `حالة الميديا` | CPU, memory, battery, the playing track |
| `المهارات` / `skills` / `الأوامر` / `commands` | The catalogue, and what ran |
| `الإمكانيات` / `control` | What control can do on this machine, from its own catalogue |
| `سجل اليدين` / `/hands` | What Instinct actually ran on this machine |
| `وقف التنفيذ` / `/stop` | Stop a plan that is running |
| `اقفل الشاشة` / `سكون` / `امسح ملف <path>` | Held until you confirm |

`/play`, `/screenshot`, `/log` and the rest work as well as the Arabic, for when
a slash is easier to type than a phrase.

The fast path is strict on purpose. It used to take anything that began with
«شغل», so «play it i want you mor smart» became a search for that whole string
and opened a Melanie Martinez track, and «play it» played «Tag, You're It»
because "it" is a whole word in the title. A line runs here only when it is an
exact, unambiguous command: a whole phrase, a number for the timer, the confirm
word, a name from a closed set it can check (an installed skill, after «افتح»),
or the song command in one of its two safe forms. Everything else - a sentence,
a question, «play it», «شغل دي», «it عايزك أذكى» - is not a command: it reaches
Instinct untouched, as if this router did not exist, and it is never answered
with a warning. When the router takes a line it cannot finish with confidence,
it puts that same line back into the chat, so nothing is swallowed.

`شغّل <اسم الأغنية>` is the one command that goes to the network, and it has
two safe forms: a quoted name («شغل «love me»» / play "love me"), which is
taken as it is, or a name of a few words that resolves with confidence. It
resolves the name with `ytmusicapi` - no key, no account, the same endpoints
the YouTube Music page uses - and opens `music.youtube.com/watch?v=<id>` so the
track starts playing.

Two things decide which song of that name. The word guard is the floor: a hit
that has nothing to do with what he typed is never played. Above it, a query
with no artist in it drops the hits nobody plays (below a hundredth of the best
match's plays), and among what is left a title that is exactly what he typed
comes first, then the search's own order - because his region put a 13K-play
track called «Love Me» ahead of JMSN's. Naming the artist skips the ranking
entirely. A name it cannot confirm, no library or no network fall back to
YouTube Music's own search page rather than playing something random.

The first time it needs the library it installs it itself, on the worker
thread, saying «بجهّز يوتيوب ميوزيك أول مرة…» while it does: `sys.executable -m
pip` in a source run, and `py -3 -m pip --target <data>/pylibs` in a built echo,
which cannot pip into itself. A failed install is written to
`data/song-install.txt` and not retried for six hours, and the reason is said in
the thread in Arabic - no traceback ever reaches it. `data/commands.log` records
which route each song took: `resolved`, `installed`, `install-failed` or
`search`, and `/log` shows it in brackets. The catalogue is built from what is
actually installed: switch a skill off in Settings and its commands leave with
it.

The line is never sent as typed. The notch takes it before it leaves, runs it
against the skill that owns the action, and puts the **result** into the thread
instead - "✓ المؤقت 5:00 — شغال" - so the conversation shows what happened and
Instinct's next reply can build on it. `/share off` keeps results in the notch
as a toast instead, when the answer should not leave the machine.

Three rules hold it up:

* **Only his own keyboard, and only when it is sure.** A command is only ever
  the line typed into the chat box and pressed with Enter, and only when it
  matches the catalogue exactly. A reply from Instinct, a notification, a
  dropped file or another skill's output can never run one, whatever it says;
  and a sentence that merely begins like a command is not one - it goes to
  Instinct untouched.
* **The dangerous ones ask.** Opening a tab, media, volume, a timer, a note and
  a screenshot run at once. Locking the screen, sleeping, deleting a file and
  running a shell command are held until «تأكيد» is typed in the same box;
  anything else cancels them, and they expire after 45 seconds.
* **Everything is written down.** `data/commands.log` holds one JSON line per
  command: what was typed, which command it was, its tier, whether it ran, was
  held or was cancelled, and the result.

The router is `python/echo/commands.py` and it lives in the core, not in a
skill: it reaches other skills through `Skill.action(ctx, ident, 0, 0)`, the
same entry a click uses. Settings keys are `commands`, `command_share` and
`command_confirm_seconds`.

## Instinct's hands on this machine

Commands let him ask the notch for something it already knows how to do. This
lets Instinct do the work itself: a reply in the notch tab may carry a block,
echo runs it here, and the result goes back into the same thread so the next
reply can act on what actually happened on his PC instead of on a guess. It is
what turns "here is a zip, try it and tell me" into "it was broken, I looked,
I fixed it, here is the log".

A block is a fenced code block tagged `echo`. The body is one step or a list of
them, and a step names a capability:

````text
```echo
{"steps": [
  {"op": "control", "cap": "logs.env"},
  {"op": "control", "cap": "files.list", "path": "python/echo"},
  {"op": "control", "cap": "songs.find", "name": "love me"}
]}
```
````

```echo:run
py -m pip show ytmusicapi
```

A step is the capability's name plus that capability's own parameters, either
flat as above or inside `args`. The capability, its parameters and its tier all
come from `capabilities.json`; a name that is not in the catalogue runs nothing,
and a parameter the capability does not take is refused instead of ignored.

The op names from before the control skill existed still work, and each one now
maps to the capability that replaced it:

| Old `op` | Capability |
| --- | --- |
| `env` | `logs.env` |
| `run` | `shell.run` |
| `py` / `pip` | `python.run` / `python.pip` |
| `read` / `write` / `list` / `delete` | `files.read` / `files.write` / `files.list` / `files.delete` |
| `log` | `logs.read` |
| `shot` | `screen.shot` |
| `song` | `songs.find` |
| `skill` | `bridge.command` |

A worked loop, which is the case that failed on his machine: `logs.env` says
`ytmusicapi missing`; `{"op": "control", "cap": "python.pip", "package":
"ytmusicapi"}` installs it; `songs.find` resolves the name again and comes back
with the watch URL. Three steps, no build, and the thread shows each one.

Five rules hold it up:

* **Only a reply to his own message.** `note_typed()` is fed by the notch's own
  keyboard (and by the result of a command he asked for), a turn opens on that
  message and on nothing else, and it closes when he types again, when the step
  budget is spent, when he stops it, or after ten minutes. A reply to a reply
  runs nothing, and neither does a reply to a message echo sent itself.
* **Anything past echo's own folders asks.** Deleting, writing outside the
  project and `data/`, a shell command that is not a plain read, and any Python
  are held until «تأكيد» - the same hold, the same timeout, as the typed
  commands. The rest of the plan waits behind it, in order.
* **A turn is bounded.** Six steps per message by default, and every process
  has a timeout, so a mistake cannot run forever. `وقف التنفيذ` kills the
  running process and closes the turn.
* **Never on the drawing thread.** `poll()` only compares message ids and
  starts a thread; the notch keeps drawing while a command runs.
* **Everything is written down.** `data/hands.log` holds one JSON line per
  step: what was asked, the capability, the tier, the exit code, the head of the
  output and the time. `data/control.log` holds one line per capability call,
  whoever made it. The same step appears in `data/commands.log`, so «الأوامر»
  shows it too, and `سجل اليدين` prints the last few in the thread.

Settings keys are `agent_hands` (the switch in Settings), `agent_hands_steps`
and `agent_hands_seconds`. The gate is `python/echo/hands.py`, in the core, and
it is now a dispatcher: it resolves a step to a capability and asks the control
skill to run it. It reaches other skills through the router, exactly as a
button press does.

## The control skill

Every capability echo has on this machine lives in one skill, one file each,
with no tab and no view. It is the layer Instinct plans against: read the
catalogue, order the steps, run them.

```
skills/control/
  manifest.json        id, permissions; hidden, so there is no tab
  capabilities.json    the contract: every file, every capability, its tier,
                       parameters, what it returns, and what it needs
  script/main.py       the door: loads the package, holds the catalogue, runs a call
  script/dispatch.py   checks the catalogue against the code both ways, then calls
  script/files.py      files and folders: list, read, write, copy, move, mkdir, find, stat, delete
  script/shell.py      the command line, one line at a time
  script/python.py     a Python snippet, and pip
  script/mouse.py      where the pointer is, move, click, scroll, drag
  script/keyboard.py   typing, and pressing keys
  script/screen.py     a screenshot, and what the displays are
  script/system.py     readings, volume, brightness, lock, sleep, power, Wi-Fi, settings
  script/apps.py       open windows, launch, focus, close, write into a program
  script/logs.py       echo's own logs, and what this machine's echo is
  script/songs.py      a song's name, resolved without opening anything
  script/bridge.py     one of echo's own commands, pressed through the router
```

`capabilities.json` is what makes the structure worth having: the code has to
match it, and the tests check both directions - every listed capability exists,
and every public function in a capability file is listed. Adding a capability
means adding it in two places, and forgetting either one fails the suite.

Three tiers, and the catalogue decides which:

* `read` runs at once. `control` changes something and runs at once when the
  paths are inside echo's own project and `data/`. `confirm` waits for his typed
  «تأكيد» - deleting, any Python, locking, sleeping, shutting down, closing a
  window, a click, a drag, a key combination, and a write or a move that leaves
  echo's folders.
* The guard (`python/echo/guard.py`) is the one object a capability is given:
  `inside()` for a path, `confirmed` for his word, `read_only()` for a shell
  line, and the two primitives every capability needs - a process with a
  timeout, and the Python echo can reach. The skill never decides on its own
  that a path is fine.
* Every call is one line in `data/control.log`: the capability, the tier, who
  called it (`hands`, `mock`, a test), whether it ran or was held, how long it
  took and the head of the result.

### mock uses the same capabilities

mock is echo's own voice, so it gets the same catalogue and the same guard, and
none of the shortcuts: `notch.mock.use_control("files.list", {"path": "."})`
runs the same function a reply block runs, with `confirmed` false, so anything
destructive is refused with the reason instead of running. mock answers a
sentence with a capability when it recognises one («حالة النظام», «سكرين شوت»,
«النوافذ المفتوحة»), and its own system words - volume, brightness, Wi-Fi, the
network settings - go through the same capabilities rather than a second copy
of the same code. It remembers what it did too: the sentence and the capability
it ran are kept in `data/mock/actions.json`, so the same words run the same
thing again without the model.

### echo reaching Instinct

`python/echo/reach.py` is the other direction: echo may send Instinct a
message, and the whole module is the leash. Six messages an hour by default,
ninety seconds apart, one switch (`echo_reach`), one more for asking on its own
(`echo_reach_auto`, off), and every attempt - sent or refused, with the reason -
written to `data/reach.log`.

### Who said it in the thread

Instinct has no way to say "this is not the user": anything written into the thread
arrives as a message from him. So every line echo writes carries `echo: ` in front of it
(`echo.commands.MARK`), and the notch draws those lines with a **from echo** label and an
outline instead of his colour, including after the server sends them back. Without it a
step result - «✓ [1/20] files.launch» - reads as something he typed, on his phone too.
`echo_mark_lines` in `data/settings.json` turns the mark off.

A message from echo never arms the hands layer: a reply to it is a reply to
something he did not type, so rule one refuses it. echo can ask Instinct for an
answer; it cannot use Instinct to run something on the machine.

## Writing a skill

A skill is a folder. That is the whole contract:

```
skills/weather/
  manifest.json      id, name, version, icon, order, entry, permissions
  view.json          the panel UI (compiled by echo/view.py)
  script/main.py     the logic
```

`script/main.py` may define any of:

```python
def create(ctx):        # returns an object, or a dict of the hooks below
def state(ctx):         # dict of data that view.json binds to
def action(ctx, id, x, y):   # a click; return True if you used it
def tick(ctx, dt):      # called once per frame
def draw(ctx, canvas, box):  # optional: paint yourself instead of using view.json
def pill(ctx):          # optional: a few words in the closed notch
def caption(ctx):       # optional: one line under the closed player (the media
                        # skill shows the lyric being sung there); the notch
                        # grows a row while it returns something and shrinks
                        # back the moment it returns ""
```

`ctx` gives you `settings`, `theme`, `media`, `system`, `now`, `open_skill()`,
`close()`, `log()`, `skill()`, `skill_settings()` and `skill_defaults()`.

Two of those are how skills work together. `ctx.skill("voice")` hands you
another skill's live object (or `None` when it is off), and
`ctx.skill_settings("voice")` is that skill's own settings: `get`, `set`, `all`.
A skill with no view of its own sets `"hidden": true` in its manifest: it loads
and runs and can be used by the others, but it gets no tab.

### settings.json

A skill can carry a settings page. Put `settings.json` next to the manifest:

```json
{
  "title": "Voice",
  "subtitle": "Offline speech with vosk.",
  "fields": [
    {"key": "language", "type": "choice", "label": "Language", "default": "en",
     "options": [["en", "English"], ["ar", "العربية"]]},
    {"key": "auto_install", "type": "toggle", "label": "Install what it needs", "default": true}
  ],
  "models": true
}
```

Tap the skill's name in Settings > Skills and that page opens. The values are
kept in `data/skill-settings.json` and read back with
`ctx.skill_settings("<id>").get(key, default)`, so replacing the skill with a
new version never loses them. `"models": true` asks the manager for a live
section: the skill's own `settings_state(ctx)` returns
`{"status": "...", "models": [{"key", "name", "size", "installed", "current"}]}`
and the buttons send `use:<key>`, `get:<key>` and `remove:<key>` to
`settings_action(ctx, action)`.

### Shipping a skill, and keeping it fresh

A skill is shared as a zip of its folder, and imported by dropping that zip on
the notch: echo reads its `manifest.json` and asks before installing it. Imported
skills live in `data/skills/`, so an app update never removes them; the ones in
`skills/` ship with echo. **Export** in Settings > Skills writes a zip of any
skill to `data/skills-export/`.

A skill updates itself from a source its manifest names:

```json
"update": { "repo": "Meto-ce/echo-skill-weather" }
"update": { "url": "https://example.com/weather.json" }
```

The GitHub form reads that repo's releases, takes the newest published one and
downloads its `.zip` asset (or the one named in `"asset"`). The URL form reads
`{"version": "...", "zip": "https://..."}`. **Check updates** in the manager
asks every skill, an update shows on its row, and installing one keeps the old
version in `data/skill-backups/` first.

A skill is **Official** (green) when it carries a signature by a key the app
trusts, and **Unofficial** (red) otherwise, shipped skills included: a skill
that ships with echo but carries no signature is shown as Unofficial, with the
reason, until it is signed:

```json
"signature": { "algo": "rsa-sha256", "key": "echo-1", "value": "<base64>" }
```

The signed bytes are every file's path and SHA-256, sorted
(`echo/skillstore.py:folder_digest`). Make a key, sign a folder and check it:

```
py tools/skill_sign.py new  --name echo-1 --out echo-1.key.json
py tools/skill_sign.py sign --key echo-1.key.json --skill skills/weather
py tools/skill_sign.py check --skill skills/weather --keys echo-1.key.json
```

The private key stays out of the repo; the public half goes in
`python/echo/keys.py`, or in `settings.json` under `trusted_keys`.

### view.json

A small flexbox. Containers are `column` and `row` with `gap`, `padding` and
`grow`; the rest are leaves.

```json
{
  "type": "row", "gap": 10,
  "children": [
    { "type": "icon", "name": "media", "size": 34, "color": "accent" },
    { "type": "column", "gap": 2, "grow": 1, "children": [
      { "type": "text", "value": "{{title}}", "size": 16, "weight": "bold" },
      { "type": "text", "value": "{{subtitle}}", "size": 12, "color": "muted" }
    ]},
    { "type": "button", "id": "playpause", "icon": "{{play_icon}}", "size": 44,
      "radius": 22, "fill": "accent", "color": "bg" }
  ]
}
```

| Node | Fields |
| --- | --- |
| `column`, `row` | `gap`, `padding`, `grow`, `children`, `repeat` + `item` |
| `text` | `value`, `size`, `color`, `weight`, `align`, `lines`, `width`, `grow` |
| `icon` | `name`, `size`, `color` |
| `button` | `id`, `icon` or `label`, `size`, `width`, `radius`, `fill`, `color` |
| `progress` | `value` (0..1), `height`, `color`, `track` |
| `slider` | `id`, `value` (0..1), `height`, `radius`, `track`, `color`, `thumb`, `thumb_color` |
| `meter` | `label`, `value` (0..100), `suffix`, `fill` |
| `divider`, `spacer`, `swatch` | `thickness`, `size`, `color`, `selected` |

`{{binding}}` reads from the dict `state()` returns. `repeat` iterates a list and
exposes `{{item.…}}` and `{{index}}`. Colours are theme tokens (`text`, `muted`,
`accent`, `card`, `line`, …) or a literal `#rrggbb`.

Icons are vector paths (`python/echo/icons.py`), so there are no image files to ship:
`play pause next prev gear clock timer note selection bell media music chip gauge
volume mute sun moon close minus plus reset check chat mic folder shelf file
network bluetooth battery memory disk shield eye lock power trash send email
camera image video calendar alert info magnifier chevron-left chevron-right
globe download upload grid terminal code monitor laptop users user phone gamepad
keyboard mouse star heart sparkle circle`.

## How the two halves talk

One JSON object per line, over the child process's stdin and stdout.

    host -> python   {"t":"init","w":900,"h":560,"scale":1.0}
                     {"t":"tick","dt":0.016}
                     {"t":"pointer","kind":"click","x":450,"y":18,"id":"tab:media"}
                     {"t":"quit"}

    python -> host   {"t":"scene","ops":[...],"hits":[["id",x,y,w,h]],"shape":[x,y,w,h]}
                     {"t":"size","w":900,"h":560}
                     {"t":"idle","fps":10}      how often frames are needed
                     {"t":"log","msg":"..."}

`shape` is the rectangle that should take the mouse; everything else in the
overlay window is click-through, so the notch never blocks the desktop.

## Build

**The `src/` folder in this repository is older than this build.** The `echo.exe`
in the release zip was built by the maintainer from a newer tree, so a fresh
clone builds an older core until the current `src/` is committed.

The release zip on the [releases page](https://github.com/Meto-ce/echo/releases) holds the prebuilt `echo.exe`. To rebuild:

    build.cmd

It looks for CMake and either Visual Studio or a MinGW g++ (including a winget
WinLibs install), builds, runs the core tests and copies the exe next to this
file.

The installer and the per-skill update packages are built from `VERSION`:

    py tools/build_setup.py     -> dist/echo-Setup-<version>.exe (needs Inno Setup 6)
    py tools/pack_skills.py     -> dist/skills/<id>-<version>.zip

What has not been tried on a real Windows machine yet, and how to try it:
[docs/WINDOWS-CHECKLIST.md](docs/WINDOWS-CHECKLIST.md) and
`py tools/smoke_windows.py`. Signing the skills:
`py tools/skill_sign.py sign --key echo-1.key.json --skill skills/instinct`.

Without a compiler you can still check the Python side:

    py python/main.py --check        loads themes, skills and settings
    py python/main.py --frame f.json renders one frame to JSON
    py tools/preview.py f.json f.png renders that frame to a PNG
    py tests/test_protocol.py        drives the whole protocol end to end

## Everyday controls

| Do this | Get this |
| --- | --- |
| Click the equalizer bars on the closed notch | Play / pause |
| Hover the closed notch | Previous, play / pause, next |
| Scroll the mouse wheel over the notch | Volume up / down |
| Start a timer | Countdown in the closed notch, then a sound and a notification |
| Push the pointer to the top over a full-screen app | The notch comes back |
| Press Ctrl+Alt+G | Gaming mode on or off |

## Testing

    py tests/test_python.py          behaviour and regression tests
    py tests/test_protocol.py        the host <-> Python protocol
    py tests/test_golden_frames.py   layout snapshots (--write after a deliberate change)

Tests use a temporary data folder (`ECHO_DATA`), never your settings.

## Known limits

* Cover art, position and seek need Windows' media session API (installed
  automatically on first run) and a player that reports them. Without it the
  notch reads window titles and sends the keyboard media keys.
* Changing Wi-Fi needs administrator rights; without them the button opens the
  Windows network settings.
* Lyrics come from LRCLIB, which is kept by its users: a track nobody has
  written down, or one it files under another spelling, has none, and untimed
  lyrics cannot follow the music. Fetching them needs the network; without it
  the player carries on as usual.
* The notch covers the top edge of one monitor at a time.
* Chat commands are typed into the Instinct tab, so they need the account
  linked to appear in the thread; without it the result is a toast in the
  notch. Nothing Instinct writes back can run one, by design.
* `شغّل <song>` needs `ytmusicapi` (in `requirements.txt`) and the network. A
  title the search engine spells differently from what you typed will not be
  confirmed, and the command opens the search page instead of guessing; an
  Arabic artist whose songs are listed in Latin script is the usual case.
