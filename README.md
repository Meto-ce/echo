# echo 2.26.0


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

Windows 10/11 64-bit. Nothing else to install.

## What is in it

| Part | What it does |
| --- | --- |
| Notch | A shape flush with the screen edge, rounded underneath, that springs open and closed |
| Tabs | One icon per skill, plus settings |
| Media | Cover art, scrolling title, live equalizer, seek bar, previous / play / next. The closed notch is a mini player: click the bars to pause, hover for all three buttons |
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
| Media | Play, skip, seek, ±10 s, volume and mute, copy the song name, recently played |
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

The built-in skills draw themselves with the shared kit in `python/echo/ui.py`.
A skill may add `height(ctx, width)` to ask for a taller panel.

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

The release zip on the [releases page](https://github.com/Meto-ce/echo/releases) holds the prebuilt `echo.exe`. To rebuild:

    build.cmd

It looks for CMake and either Visual Studio or a MinGW g++ (including a winget
WinLibs install), builds, runs the core tests and copies the exe next to this
file.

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
* The notch covers the top edge of one monitor at a time.
