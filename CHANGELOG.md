## 2.32.0

He asked for three things: the screen, the seam between echo and Instinct, and
the scripts. Nothing that asked before runs unasked now: the block gate, the
two presses before a script runs, and the full-control warning all stay.

- **A line echo writes says it is echo's.** Instinct has no way to say «this is
  not the user», so a step result («✓ [1/20] apps.launch») arrived looking like
  something he typed - in the notch and on his phone. Every line the router puts
  in the thread now starts with `echo: ` (`echo.commands.MARK`), and the notch
  draws those lines with a **from echo** label and an outline instead of his
  colour. The mark travels with the text, so it still reads right after the
  server sends it back or after a restart. `echo_mark_lines` turns it off.
- **The level is on the screen, on every tab.** A chip in the header says
  «بيسألني» / «تلقائي» / «كامل» - red when it is full - instead of the level
  appearing as an unlabelled word at the end of the status line, and only when
  it was not Ask me.
- **The tools card says which fact is which.** «From · the notch», «Steps
  3/20», «Last step · apps.launch», «Waiting · 1», in four labelled cells; it
  used to be one 8.5pt line of dashes. The level buttons have a heading, and
  «وقف كل حاجة» is the one tile drawn in the danger colour.
- **The full-control warning is its own screen.** The level buttons are hidden
  while it asks (they used to show «Auto» as the current level while asking
  about Full), and the sheet is the size of its words instead of a full-height
  box with a hole in the middle.
- **A saved script says what it does.** Each row shows the first line of the
  script's own docstring, so `clean_downloads.py` reads as «Cleans ~/Downloads
  of files older than 30 days» before anything is pressed. The screen says that
  Run asks first and Delete moves it to the bin, and **جديد** opens the chat with
  the sentence started.
- **A run no longer freezes the notch.** Pressing Run called the script on the
  drawing thread and waited up to its whole timeout; it now runs on a worker,
  and what it printed comes back under the list (`آخر تشغيل: …`).
- **Two more recipes.** «دور على ملف «تقرير» في التنزيلات» makes a read-only
  finder, and «رتب مجلد التنزيلات» sorts a folder into kinds - printing the plan
  first, moving only with `--go`. Three templates became five.
- **A short message keeps its time.** The line under a bubble was measured as if
  it were the width of the words, so «19:45» came out «19:4…» on a two-word
  message; the bubble now reserves the room the time line needs.
- **`scripts.list` carries the description**, so anything reading the scripts
  gets the same one line the screen shows.
- **Every shipped skill is signed by echo-1 again.** Chat, control, instinct,
  media, system and voice did not verify in the 2.31.4 zip - two were unsigned
  and four no longer matched their files - so an installed copy lost its
  permissions. All thirteen verify now, and the signature test passes.

## 2.31.4

Stage two: mock is now an engine with a score, not a phrase book that guesses,
and the control skill turns a sentence into a script he can read before it runs.

- **Every reading comes back with a number.** `python/echo/mock/meaning.py`
  scores a sentence against what it knows and what the control catalogue says,
  from how much of the phrase the sentence says, how much of the sentence the
  phrase explains, and a light cut at the front and back of each word so «افتح»
  still meets «فتح». Nothing is a model and nothing is a weight from nowhere.
- **The score decides what happens.** At or above 0.72 it runs; between 0.45 and
  0.72 it does not act at all: it asks one question in the thread ("قصدك كذا؟
  (50٪)؟ اكتب «صح» أو «غلط»"); below 0.45 the sentence is not mock's to answer.
  An answer it acts on says how sure it was when it is not fully sure.
- **«صح» runs it and teaches it.** `python/echo/mock/review.py` keeps the one
  question it is waiting on. «صح» runs the step and remembers the sentence for
  next time (so the same words run at once); «غلط» drops it and it asks again
  rather than guessing. A question he walked away from goes stale after five
  minutes instead of hijacking a later «صح».
- **It never lines up a delete for a «صح».** Confirm-tier capabilities are left
  out of the queue entirely: mock may ask about a look, never about a delete.
- **The chat's offline provider is that engine now.** When the model is out, the
  notch answers through the same scored path instead of a second, simpler one.
- **A sentence becomes a script.** `skills/control/script/recipes.py` turns
  «اعمل سكربت ينضف مجلد التنزيلات من 60 يوم» into `clean_downloads.py` with
  `DAYS = 60` in it, saved but not run; «سكربت باك اب للصور» and «اكبر الملفات»
  are the other two. The generated scripts are plain Python, standard library
  only, and the ones that change files print first and need `--go` to act.
- **A sentence with no recipe stays his sentence.** «اعمل سكربت يفتح يوتيوب»
  is not a command at all: nothing is generated and it goes to Instinct.
- **The tools screen says when the engine is waiting on him**, next to where the
  control came from, and the definition document now explains the thresholds,
  the answer words, and the rule behind them.

## 2.31.3

Stage one of what he asked for: the Instinct and control skills get a definition
anything can read, a full-control level that warns him first, his scripts on the
tools screen, and a repair that traces the steps behind a break. Nothing that
was gated before is unasked now: full control is off until he turns it on, the
warning comes before it switches, and a block still only runs in a reply to a
message he typed.

- **echo in one document.** `python/echo/definition.py` writes
  `data/definition.json` from what actually runs: the block protocol and its
  limits, the three levels and what each lets through, the confirm and cancel
  words, all 69 capabilities with their parameters, all 54 typed commands, and
  every setting of every skill. «تعريف echo» writes it; «عرّف سوسو الإمكانيات»
  now says where it is. A fresh Instinct can read it instead of guessing.
- **Full control warns before it switches.** Pressing «كامل» shows what it
  means - every step runs unasked, echo is not responsible for mistakes - and
  what still asks at every level. It only switches on after «أنا مسؤول، شغّله»,
  and the choice is remembered in settings (`agent_full_ack`). «اسألني» takes
  it back at any time, with no question asked.
- **The tools screen says where control came from.** A line under the mode
  buttons shows «التحكم من التطبيق» or «التحكم من النوتش», how many steps the
  open turn used, and its last step. A message he writes in the app now opens a
  turn too, and the step log records which side it came from; the notch
  keyboard is still the only thing that counts as typing.
- **His scripts are on the screen.** «السكربتات» on the tools tab lists what is
  saved, and runs, opens or bins one. Running and binning each take a second
  press of the same button; binning moves the file to `data/scripts-trash`
  instead of deleting it.
- **Repair traces the steps.** `python/echo/repair.py` reads the journal and the
  hands log: «صلّح آخر حاجة» writes `data/scripts/repair-<stamp>.py` and a
  report, says what broke, and hands him the same steps as one echo block to
  send back.
- **Seven more commands:** «آخر اللي عملته», «ارجع آخر خطوة», «كرر آخر خطوة»,
  «السكربتات المحفوظة», «شغل السكربت <الاسم>», «صلّح آخر حاجة», «تعريف echo».
  Undo, repeat and running a script wait for «تأكيد»; the rest are reads.
- **A late reply cannot open a turn.** When Instinct is slow and echo answers
  itself, the line he typed is remembered, so the thread echoing it back does
  not quietly arm the reply that already lost.
- The instinct skill's code changed, so its badge stays «غير موقّعة» until it is
  signed with the echo-1 key again.

## 2.31.2

Controlling the PC through the notch is faster. Nothing about the safety gates
changed: a block still only runs in a reply to a message he typed, and anything
that reaches past echo's own folders still waits for «تأكيد».

- **A plan is one message, not two per step.** A six-step plan used to post
  twelve times - twelve round trips and twelve messages in his thread. The steps'
  lines now go out together when the plan stops, and a step that runs longer
  than 1.2 s still says "لسه شغالة" on its own, so nothing is silent.
- **Twenty steps per message instead of six** (still bounded by the turn window
  and by his level), so an ordinary job no longer needs a «كمل» round trip.
- **The tab looks for the reply every 0.6 s** for the first thirty seconds after
  he sends, instead of every 2 s.
- **Opening a program or a site is answered on this machine.** «افتح يوتيوب»,
  «افتح كروم», «افتح نوتباد» and the rest of the names in
  `python/echo/commands.py` launch without asking Instinct; «اقفل كروم» is a
  close, so it still waits for his «تأكيد». A name we do not know is still his
  sentence and still goes to Instinct.
- Measured on this tree: a six-step plan went from 12 posts to 1, the dispatch
  overhead per step is 0.1-0.4 ms, and a local «افتح يوتيوب» takes 0.2 ms
  instead of a whole model round trip.

## 2.31.1

A repair pass over 2.31.0. Nothing new to look at: everything here was broken.

- **Tests are green again except the signing one.** The graphics card and `/find`
  are back (both were dropped in 2.26.6, and their tests had been failing ever
  since), the speech tests now target `python/echo/speech.py`, and the
  notification test no longer fails when Windows still holds its temporary
  folder. 505 pass, 1 skipped; the only failure left is the unsigned `instinct`
  skill, which needs the private key.
- **Golden frames regenerated.** They were one or two drawing operations behind
  in every tab, and the `instinct` tab had no frame at all.
- **Three Windows-only failures fixed at the cause:** the hands state file is
  written whole and replaced atomically (a restart could read an empty file),
  the lyrics cache is written before the answer is published (a second play
  could ask the network again), and the selection hotkey selects its own tab
  instead of depending on the clipboard thread.
- **The installer follows `VERSION`.** `setup.iss` takes the number from the
  build (`py tools/build_setup.py`) and fails loudly without one, packs
  `LICENSE`, and is named `echo-Setup-<version>.exe`.
- **Per-skill updates have something to find.** `py tools/pack_skills.py`
  writes `<id>-<version>.zip` for every skill and the release job attaches them,
  which is the shape `python/echo/skillstore.py` already looks for.
- **CI can sign the skills** when `ECHO_SIGNING_KEY` is a repository secret.
- **README tells the truth:** an install section, Python 3.10+ as a real
  requirement, the licence, and a note that `src/` predates this build.
- **New documents:** `docs/WINDOWS-CHECKLIST.md` and `py tools/smoke_windows.py`
  for the parts only a Windows machine can answer, `docs/SIGNING.md` for code
  signing, `docs/REPO-CLEANUP.md` for files the repository still carries.
- **Still open, and needing the owner:** the `echo-1` private key, `src/` for
  this version, a code-signing certificate, and bundling Python.

## 2.31.0

- One surface for every driver: undo journal, preview, hints, «وقف», echo's trash.
- Provider chain Instinct → echo → mock, with reasons and latency.
- Offline planner; screen find/click/verify with traces; wake word with the notch closed.
- Confirm from the phone with a per-hold code; prompts show every step in full.
- Fixed: the `SendInput` structure was 32 bytes instead of 40 on 64-bit Windows.
- Changed: voice defaults to Arabic, wake no longer opens the notch, delete goes to trash.
- Sign again: `chat`, `voice`, `control`, `instinct`. Details in `docs/`.


### The hands layer is a dispatcher now: one file per capability

He called the single file "عك" and set the architecture himself: a skill called
`control`, no tab and no view, one file per capability, a JSON catalogue that is
the contract, and echo itself able to use it.

- **A skill, not one big module.** `skills/control/` holds a file per
  capability: `files.py`, `shell.py`, `python.py`, `mouse.py`, `keyboard.py`,
  `screen.py`, `system.py`, `apps.py`, `logs.py`, `songs.py`, `bridge.py`. The
  new ones are the ones he named: mouse (position, move, click, scroll, drag),
  keyboard (type, press), and apps (windows, launch, focus, close, send), plus
  copy, move, mkdir, find and stat for files, and settings, power and Wi-Fi for
  the system. 38 capabilities in 11 files.
- **`capabilities.json` is the contract.** Every capability names its file and
  function, what it does, its tier, its parameters with their types and
  defaults, what it returns and what it needs. `dispatch.py` checks the file
  against the code in both directions when the skill loads, and the tests fail
  if a capability exists in one and not the other, or if a parameter has a
  different default in the two.
- **The hands layer dispatches.** A reply block now names a capability:
  `{"op": "control", "cap": "files.list", "path": "python/echo"}`. `hands.py`
  keeps the five rules and the log, resolves the step, asks the catalogue what
  tier it needs, hands over a guard and runs it. The gate, the confirm hold, the
  step budget, the log and the reply protocol are unchanged.
- **The old op names still work.** `env`, `run`, `py`, `pip`, `read`, `write`,
  `list`, `log`, `shot`, `song`, `skill` and `delete` each map to the capability
  that replaced them, so a block written before tonight keeps doing what it did.
- **The policy stays in the core.** `python/echo/guard.py` is the one object a
  capability is given: `inside()` for a path, `confirmed` for his word,
  `read_only()` for a shell line, and the two primitives every capability needs
  (a process with a timeout, and the Python echo can reach). The skill cannot
  decide for itself that a path is fine, and a path outside echo's folders is
  still the confirm tier.
- **mock uses the same capabilities.** `notch.mock.use_control(...)` runs the
  same function a reply block runs, with the same guard and without his
  confirmation, so anything destructive is refused with the reason. mock
  recognises a few sentences as capabilities, and keeps what it did in
  `data/mock/actions.json`, so the same words run the same thing again without
  the model.
- **echo can reach Instinct, on a leash.** `python/echo/reach.py`: six messages
  an hour, ninety seconds apart, a switch (`echo_reach`), a second switch for
  asking on its own (`echo_reach_auto`, off), the message marked `[echo]`, and
  every attempt - sent or refused, with the reason - in `data/reach.log`. A
  message from echo never arms the hands layer: a reply to it is a reply to
  something he did not type.
- **`الإمكانيات`** prints the catalogue in the thread: every file, its
  capabilities and their tiers, read from `capabilities.json` itself.
- **The log has a second half.** `data/control.log` is one line per capability
  call - who called it (`hands`, `mock`, a test), the tier, whether it ran or
  was held, how long it took. `data/hands.log` keeps the step as before.
- `control` ships unsigned; main signs it with `echo-1` before it goes to him,
  and `tests/test_skillsettings.py` lists it in `UNSIGNED_SHIPPED` until then.
- 369 tests pass, 1 skipped (41 of them new, in `tests/test_control.py`).

## 2.30.0

- Autonomy levels: Ask me, Auto, Full; longer turns and more steps in Auto and Full.
- Extensions (`ext.*`): new abilities, each in its own folder and process.
- echo can consult Instinct itself: Fix it, Run plan, automatic check-up.

## 2.29.0

- Instinct 3.2: Chat / Health / Plans / Tools screens, replies read aloud, PC check-up with report.
- control 1.1: voice, health, scripts, plan and pages capabilities.
- Confirmation now required for writing code or settings, unknown pip packages, multi-line typing, launching a path, and `git branch/remote/tag` with arguments.
- `control` and `instinct` changed and must be signed again (`tools/skill_sign.py`).

## 2.27.0

### The fast path is strict now: a sentence is his, not a command
- **English works too.** He writes English as often as Arabic, and every
  English line used to cost a round trip. The commands that already existed
  take their obvious English phrases as whole phrases only: play, resume, pause,
  stop the music, next, previous, screenshot, take a screenshot, timer 5
  minutes, open media, system status, disk check, skills, commands, mute, close
  notch. A sentence that merely contains one of those words is still his.
- **The router stopped eating sentences.** «play it i want you mor smart» was
  taken as a song called "it i want you mor smart", passed the word guard on
  "it", and opened a Melanie Martinez track; «play it» played «Tag, You're It».
  The local matcher is now a strict fast path: it fires only on a whole phrase
  from the catalogue, a number for the timer, the confirm word, a name from a
  closed set it can check (an installed skill, after «افتح»), or the song
  command in one of two safe forms.
- **Everything else is his message.** `offer()` returns False, the field's own
  submit runs, and the sentence reaches Instinct untouched - never answered
  with a warning, never opening anything. When the router takes a line it
  cannot finish with confidence, it hands the same line back to the chat, so
  nothing is swallowed either.
- **The song command survives in two forms.** An explicitly quoted name («شغل
  «love me»» / play "love me"), or a name of a few words that resolves with
  confidence: the title must carry one of the words he typed, and he either
  named the artist, typed the title exactly, or the pick carries at least a
  tenth of the plays the best relevant hit has. A pronoun-only name («play it»,
  «شغل دي»), a sentence opening with one («it عايزك أذكى»), or anything longer
  than a few words is his message. `نفذ <command>` left the catalogue: the
  hands layer runs things on this machine now.
- **Which song of that name.** When the name has no artist in it, the search's
  order alone used to decide, and his region put a 13K-play track with the same
  name first. Now the hits that are not prominent (below a hundredth of the
  best match's plays) are dropped, and among what is left a title that is
  exactly what he typed comes first, then the search's own order. Checked
  against the live service: «love me» -> Love Me, JMSN (not the 1.1B-play
  «Love Me (feat. Drake & Future)», and not the 13K one); «بحبك» -> BAHIBEK /
  بحبك, Haifa Wehbe & Saint Levant; «blinding lights the weeknd» -> The Weeknd;
  «love me jmsn» -> JMSN.
- **Short words decide nothing.** One- and two-letter words no longer confirm a
  match, and a query made only of pronouns, demonstratives or filler («it»,
  «دي», «الحاجة دي», «اللي فاتت», «me it») names nothing.
- **The loop is predictable.** A block that arrives while one is running waits
  its turn (it is never started twice and never overtaken); a block written
  before his newer message is dropped, because that turn is closed; two blocks
  in one reply are one plan, run top to bottom, and a step that needs «تأكيد»
  holds everything after it.
- `Settings` now deep-copies its defaults: a shallow copy let one notch's skill
  state leak into the next one's settings (found by the new tests).

### Instinct's hands on this machine
- **A reply can now carry work, not just words.** When Instinct answers in the
  notch tab, the reply may hold a fenced ```echo block with one step or a list
  of them, and echo runs it here: `env`, `run` (one shell command with a
  timeout, stdout and stderr captured), `py`, `pip`, `read`, `write`, `list`,
  `log`, `shot`, `song`, `skill` (another skill's command, through the router)
  and `delete`. Each result goes back into the same thread, so the next reply
  acts on what actually happened on his PC instead of on a guess - the loop that
  used to be a zip he had to test and report back on.
- **Only a reply to a message he typed.** `note_typed()` is fed by the notch's
  own keyboard, and by the result of a command he asked for; a turn opens on
  that message and nothing else, and closes when he types again, when the step
  budget is spent, when he stops it, or after ten minutes. A reply to a reply,
  a message that arrived from elsewhere, a notification, a file name or another
  skill's output never runs anything - each of those is a test.
- **Anything past echo's own folders asks first.** Deleting, writing outside
  the project and `data/`, a shell command that is not a plain read (`ls`,
  `dir`, `type`, `pip show`, `git status` and their kind, with no
  metacharacters and no outside path) and any Python are held until «تأكيد»,
  through the same hold the typed commands already use, with the same 45 s
  timeout. The rest of the plan waits behind it, in order, and «إلغاء» drops it.
- **A turn is bounded and stoppable.** `agent_hands_steps` steps per message
  (6 by default), a timeout on every process, and `وقف التنفيذ` / `/stop` kills
  the running process and closes the turn. The settings switch is
  `agent_hands`, and it is a row in Settings › General.
- **Never on the drawing thread.** `poll()` compares message ids and starts a
  thread; a slow command cannot hold a frame.
- **Everything is written down.** `data/hands.log` keeps one JSON line per
  step - what was asked, what ran, the exit code, the head of the output, the
  time - and the same step lands in `data/commands.log`, so «الأوامر» shows it.
  `سجل اليدين` / `/hands` prints the last few in the thread. Output is cut head
  and tail with a marker rather than dropped, and bytes are decoded as UTF-8
  first so Arabic survives the round trip.
- No skill file changed: the layer is `python/echo/hands.py` in the core and it
  reads the Instinct tab's messages the way the router reads its message box.
  The signed skills still verify.
- Version 2.27.0.

### Commands in the chat
- **The Instinct tab takes orders.** Type a line in the chat box - «شغّل
  الموسيقى», «مؤقت 5 دقايق», «سكرين شوت», «اكتب نوتة اشتري لبن», «افتح الميديا»,
  «حالة النظام» - and the notch does it. The line is taken before it is sent, so
  the thread shows the result instead of the raw command, and the result goes on
  to Instinct, which is how the next message can build on it. «المهارات» prints
  the catalogue of what is installed and what can be asked of each skill;
  «الأوامر» prints the last few that ran.
- **Nothing else can drive it.** A command is only ever the line typed into the
  chat box, and `offer()` refuses every other source by name: a reply from
  Instinct, a notification, a file name, another skill. Commands that change the
  machine - lock, sleep, delete a file, run a shell command - are held until
  «تأكيد» is typed in the same box, and anything else cancels them after 45
  seconds. `data/commands.log` keeps one JSON line per command: what was typed,
  which command it was, its tier, whether it ran or was held, and the result.
- Skills are reached the way their own buttons are - `Skill.action(ctx, ident,
  0, 0)` - so the media, timer, note, system and disk skills keep their logic
  and their own feedback. No skill file changed: the signed ones still verify
  and still read Official.
- `/share off` keeps results in the notch as a toast instead of sending them to
  Instinct. Settings keys: `commands`, `command_share`,
  `command_confirm_seconds`.
- **`شغّل <اسم الأغنية>` plays it on YouTube Music.** The name is resolved with
  `ytmusicapi` - no key, no account, the endpoints the YouTube Music page itself
  uses - and the track opens at `music.youtube.com/watch?v=<id>` in the default
  browser. A result is only taken when one of the words he typed appears in its
  title or artist: YouTube Music answers any query with twenty fuzzy matches, so
  without that guard "zzzqqq" would play whatever came back first. Nothing
  confirmed, no library or no network opens YouTube Music's own search page for
  the name instead. It resolves on its own thread with a 12 s cap, says "بدور
  على ..." in the thread while it works, and is an ordinary control command -
  typed only, logged, no chaining.
- **The song command installs what it needs, itself.** First use with the library
  missing installs it on the worker thread with the interpreter echo runs under
  - `sys.executable -m pip` in a source run, `py -3 -m pip --target
  <data>/pylibs` in a built echo, which has no pip of its own - showing
  «بجهّز يوتيوب ميوزيك أول مرة…» while it works, then resolving once. Only a
  failed install falls back to the search page, and it says why in Arabic with
  no traceback. The attempt is recorded in `data/song-install.txt` so a failure
  is not retried on every command, and `data/commands.log` gains a `route` field
  (`resolved`, `installed`, `install-failed`, `search`) so the three outcomes
  can be told apart.
- `Media.install()` no longer runs `echo.exe -m pip` in a built app: in a frozen
  echo `sys.executable` is the app itself, so that call started a second notch
  instead of installing anything. A build bundles those packages anyway; the
  media panel now reads failed instead.

### Instinct
- **Voice notes play inside the notch.** Play and pause, a waveform that fills
  as it plays with a playhead, elapsed and total time, tap to jump, and a finger
  held on the waveform scrubs it. The note stops when the tab is left or another
  note starts. Decoding is `soundfile` (libsndfile: wav, mp3, flac, ogg vorbis,
  ogg opus) with `av` (PyAV: m4a/aac, webm/opus) installed only when libsndfile
  refuses the file; playback is `sounddevice`, the same backend the microphone
  already uses. No external program to install.
- The Instinct skill is 3.1.0.

### Media
- **The words of the track, in the notch.** The media skill looks up timed
  lyrics on its own thread and the closed notch grows one more row under the
  player for the line being sung: centred under the title, a step larger than
  it, in the theme's own text colour, with air above and below so it never
  touches the progress line. A new line rises in while the old one fades out;
  a line too wide for the notch keeps whole words and lets both ends run under
  a soft mask instead of an ellipsis, and Arabic lines are laid out right to
  left. The open panel has a lyrics view (the line before, the line now in the
  accent, the line after), untimed lyrics scroll with the wheel, and "In notch"
  switches the row off. Lyrics come from LRCLIB (lrclib.net): free, no key, no
  account, timed and plain lyrics. Musixmatch wanted a paid plan for timed
  lyrics and Genius has no lyrics API at all, so the only way into either would
  have been reading their pages.
- Every answer is cached under `data/lyrics/`, including "no such song", so a
  replay never goes back to the network. With no network, no match, an
  instrumental, or words nobody timed, the player is exactly what it was
  before: the notch keeps its height and the lyrics button says why.
- The media skill is 2.1.0 and now declares `network`. It ships unsigned: sign
  it again with `tools/skill_sign.py` or it reads Unofficial, like any skill
  edited after signing.

### Skills
- **The badge says Official or Unofficial**, in green or red, everywhere it used
  to say Built-in or Unsigned. The word follows the signature for every skill,
  shipped ones included: a skill that ships with echo and carries no signature
  reads "Unofficial - ships with echo, not signed" until it is signed with a key
  the app trusts. Permissions are unchanged: a shipped skill keeps the ones it
  declares, an imported unsigned one still loses them.

## 2.26.0

### Skills
- Every skill has a new interface built on one shared kit (`echo/ui.py`), and
  new features; see "The skills" in the README.
- Fixed: "Put my clipboard back afterwards" was ignored; it works now. The
  unused "Keep the answer on screen" switch is gone.
- Fixed: Voice "Install what it needs" was ignored.
- Fixed: Disk cleanup's Scan and Clean buttons overlapped, and it deleted
  Windows' Prefetch folder, which is not junk.
- Clean, Clear and Sleep ask twice.
- Built-in skills are version 2.0.0 and no longer carry the old signatures.
  Sign them with `tools/skill_sign.py` and your private key before publishing;
  until then `test_the_shipped_skills_are_signed_by_the_shipped_key` fails.

## 2.25.0

### Fixed
- **Any wrapped text crashed the renderer** (Selection tab, Updates page, chat
  settings): a null pointer was passed to DirectWrite's SetTrimming.
- Typing in the notch no longer swallows modifier keys or key releases, Ctrl+V
  pastes into the notch field, AltGr characters work, and the keyboard layout of
  the app you are in is used.
- Toggle and segment animations ran at half speed or slower.
- The media progress line drew through notifications and the volume bar.
- The notification card left its lower half empty and truncated short messages.
- Buttons in a row were stretched into tall capsules.
- Icons with "cut-out" details (chat dots, moon, gamepad) drew them invisibly.
- The `ear` setting existed but did nothing. "Bouncy" motion never bounced.

### Changed
- New vector icon set, drawn as cached Direct2D paths with round joins.
- Theme engine: validation, derived tokens, gradients, user themes in
  `data/themes/`, soft cross-fade. New themes: Graphite, Porcelain, Sand.
- Continuous-curvature corners, hairline outline and smoother shadows.
- Theme gallery, more accents, a Shape page, a "Reduced" motion option.
- An idle notch no longer renders at 60 fps; text formats and colours are cached.

## 2.24.1

### Fixed
- **Windows notifications arrived two hours in the past on any machine not on
  UTC.** FILETIME counts from 1601 in UTC, but the value was converted as if it
  were local time, so every notification carried a timestamp hours behind. That
  also made the new "is this new?" filter drop everything: on a machine at
  UTC+2 the reader saw a fresh toast as two hours old and threw it away.
- **The notification reader no longer touches the UI from its own thread.** It
  now hands each notification to the interface thread through a queue, so the
  centre, the badge and the card are only ever changed in one place. The reader
  also starts after the notch has finished setting itself up, instead of
  halfway through.

### Changed
- Notifications carry the app's own icon and a proper name (WhatsApp, Telegram,
  Microsoft Teams, Chrome and friends) instead of a generic bell and a mangled
  AUMID, and the notification tab got a real empty state and labelled controls.

## 2.24.0

### Notification and icon hotfix
- Hardened Windows notification database discovery and snapshot reads, including WAL-aware fallback, schema validation, XML decoding, and clearer reader diagnostics.
- Delayed notification worker startup until the notch UI state is initialized; settings now start/stop the reader immediately.
- Routed Windows notifications through the UI thread and ensured each incoming toast grows the collapsed notch, queues correctly, and opens the notification centre when clicked.
- Added an in-app **Test** control to verify the notch preview independently of Windows notification permissions.
- Rebuilt the vector icon set across the app and replaced generic app initials with application-specific glyphs for common messaging, browser, productivity, and media apps. Unknown icons now render a consistent fallback instead of disappearing.
- Added regression coverage for database snapshots, toast payload parsing, app icons, and notification rendering.

### Added
- **Notifications show up in the notch itself.** When one arrives the closed pill
  grows into a card for a few seconds: the app it came from, the title, and the
  body over two lines. Several arriving together queue up and take turns, a card
  you are pointing at waits for you, and clicking it opens the notification
  centre. Do not Disturb keeps the notch quiet, and notifications that arrive
  while the notch is open wait rather than expiring unseen.
- The notifications tab says so plainly when Windows' notification database
  cannot be read, instead of showing an empty list that looks like a quiet day.

## 2.23.2

### Added
- **Skills update themselves.** Every six hours echo asks each skill's own
  release source for a newer version and installs it, as long as the skill is
  Official; an unsigned skill only ever tells you an update exists. Skill zips
  are published next to the app's own in each release, named `media-1.0.1.zip`,
  and the version comes from that name.
- **The update check says what it found.** Every check, automatic or from the
  button, flashes its result in the notch and writes a line to notch.log:
  "Up to date", "v2.24.0 available", or why it failed. Silence used to look
  exactly like a broken updater.

### Fixed
- A skill's own zip was being measured against the app's release tag, so an
  unchanged skill would have looked out of date on every check and reinstalled
  itself forever. The skill's version now comes from its file name.

## 2.23.1

### Security
- **A skill's signature now covers its manifest.** The digest that gets signed
  skipped manifest.json, so the file that declares a skill's permissions was the
  one file nobody checked: a signed skill could be given `audio.input` or
  `network` by editing four lines, and it still verified as Official. The
  manifest is now signed in canonical form with the signature block removed, so
  changing anything it declares, permissions included, breaks the signature and
  the skill drops to unofficial. Every skill that ships with echo is re-signed
  under the new scheme in this version.

## 2.23.0

### Added
- **The chat skill has a settings page: provider and rules.** Settings > Skills >
  Chat now holds:
  - **Provider**: notrack.ai (the default), any OpenAI-compatible endpoint, or
    local only.
  - **Model**, **Base URL**, **API key** for whichever provider you picked.
  - **Rules**: what echo should follow when it answers, on top of its built-in
    instructions, for example "Reply in Egyptian Arabic, two lines at most".
  Type a value and press Enter; it is saved at once and the chat uses it from
  the next message, with no restart.
- Skill settings pages can now hold typed values, not only toggles and choices.

## 2.22.9

### Fixed
- **The wake word did nothing when you turned it on.** Flipping a skill's
  setting wrote the value and stopped there: nothing told the skill, so the
  listener only started on the next launch, and only if it was already on. A
  settings change now reaches the skill that owns it immediately.
- **It now fetches what it needs before claiming to listen.** Turning the wake
  word on installs vosk and sounddevice if they are missing, downloads the
  speech model for the chosen language, and only then starts the listener. If
  something cannot be done, the notch says which piece is missing instead of
  staying silent.

## 2.22.8

### Changed
- **The update notification installs the update itself.** Its first button is
  now Update instead of Open: one press downloads the release, restarts echo and
  keeps your data. If there is nothing to install it says so and does nothing.

## 2.22.7

### Added
- **echo finds its own updates and tells you.** It looks for a newer release 30
  seconds after it starts and then every 6 hours, without asking and without
  blocking anything. When one exists you get a notification ("تحديث جديد
  v2.22.8") in the notch and in the notification centre, and the closed pill
  flashes the version once. Tapping the notification opens Settings, where the
  update card has the install button. It never rings twice for the same
  release, and a restart remembers what it already told you.

## 2.22.6

### Changed
- **Brightness is instant, and the bar shows the number.** It used to go
  through PowerShell's WMI, which takes about a second to land and cannot report
  the level back, so the notch showed a bar with no value. It now asks the
  display directly (dxva2), which answers immediately and returns the level, so
  the HUD reads 40% like the volume does. Displays that cannot report brightness
  fall back to the old route and show no number rather than a made-up one.

## 2.22.5

### Fixed
- **Selection said "No text was selected" for everything.** The hotkey is
  Ctrl+Alt+S, so Alt was still held when echo sent Ctrl+C, and the app in front
  received Ctrl+Alt+C, which copies nothing. echo now waits for the modifiers to
  come up (and releases them itself) before copying. It also asks Windows'
  clipboard sequence number whether the copy happened, so copying text that was
  already on the clipboard no longer counts as a failure, and it gives a slow
  app a full second, with scan codes on the key events for apps that ignore
  vk-only input.

## 2.22.4

### Fixed
- **The volume HUD never appeared.** The keyboard hook that reports the media
  keys was only installed while you were typing in the notch, so a volume key
  pressed anywhere else reached nothing. The hook now lives as long as the notch
  is on screen, and typing is just one of the things it does.
- **Selection opened the panel before it copied.** Opening the notch can take
  focus off the app that holds the selection, and then Ctrl+C copies nothing.
  The copy now happens first and the panel opens with the text already in it.

### Added
- **Wake word.** Say the phrase and echo opens the chat and starts listening, so
  you never touch it. Off by default: Voice > Listen for the wake word, and the
  phrase is `echo` or `hey echo`. It is vosk with a one-phrase grammar, so it
  runs on a fraction of a core, it never leaves the machine, and it goes quiet
  while echo is listening so it cannot hear itself.

## 2.22.3

### Added
- **The volume shows in the notch.** Press a volume key and the closed pill turns
  into the level: a speaker, a bar, and the percentage, for a moment, instead of
  Windows' own flyout in the middle of the screen. Mute says Muted. The key still
  does exactly what Windows does with it - echo only reads where the level
  landed, it never presses anything again.
- `skills/hud/`: hidden skill, its own settings page (volume on/off, brightness
  on/off, how long the bar stays). The level comes from CoreAudio through pycaw,
  fetched in the background the first time it is needed; with no audio device or
  no pycaw the bar still appears, just without a number.
- Brightness keys show the bar too, without a number: Windows sets brightness
  through WMI and does not report it back cheaply, and a made-up percentage is
  worse than none.

## 2.22.2

### Added
- **Selected text goes to echo.** Highlight text in any app and press
  **Ctrl+Alt+S**: echo copies it, puts your clipboard back exactly as it was,
  and opens a small panel with the text and five things to do with it - Explain,
  Translate, Summarize, Rewrite, Fix. The answer goes through the chat skill, so
  it lands in the conversation and keeps its history. Read again, Copy and Clear
  sit underneath.
- `skills/selection/`: the hotkey work is in the host (one new RegisterHotKey
  that sends the `selection` command), the clipboard work is in the skill
  (`script/clipboard.py`, Win32 through ctypes, no dependency). Every step
  fails soft: no clipboard, no selection, not Windows, and it says so instead of
  throwing.

## 2.22.1

### Added
- **An official key exists.** `echo-1` is in `python/echo/keys.py` and every skill
  that ships with the app is signed with it, so an exported built-in stays
  Official when someone imports it somewhere else. `tools/skill_sign.py` signs
  with the private half, which is not in the repository.

### Changed
- **A skill the app does not trust keeps running but loses its permissions.** An
  imported skill without a valid signature cannot ask for the microphone, the
  network or the clipboard by writing it in its manifest; the manager says
  "its permissions are ignored" instead of listing them.
- Installing a skill or a skill update takes effect immediately: the reload
  after an install is a fresh one, so the new version is the one that runs
  without restarting echo.

## 2.22.0

### Added
- **Skills can have settings of their own.** A skill ships a `settings.json`
  next to its manifest: a title, a subtitle, fields (a toggle, a choice) and,
  if it wants, a live section its own code fills in. The manager opens that page
  when you tap a skill's name, and the values are kept in
  `data/skill-settings.json`, so a new version of the skill inherits them.
- **Voice is a skill now, and it has no window of its own.** It listens on the
  microphone with vosk, offline, and the chat skill asks it for the text
  (`ctx.skill("voice")`). Its settings page is where the models live: which
  language is in use, which models are on disk and how big they are, with
  **Get** and **Remove** next to each one. The chat's mic button disappears when
  the voice skill is off.
- A skill can be **hidden**: it loads and runs, other skills can use it, but it
  gets no tab in the notch. That is what a background skill like voice wants.

### Changed
- The chat skill no longer carries its own recogniser or the `voice_language`
  setting; the language lives in the voice skill's settings.

## 2.21.0

### Changed
- **The app is called echo.** Not "Echo Notch": the window title, the tray, the
  installer, the menus and the dialogs all say `echo`, and the executable is
  `echo.exe`. An install from before the rename is migrated on first run: the
  old `EchoNotch.exe` is removed and the autostart entry, which Windows would
  otherwise keep pointing at the old build, is rewritten under the new name.
  The updater does the same when it applies a build, so an update cannot leave
  two copies behind.

## 2.20.0

### Added
- **Skills are packages.** Drop a skill `.zip` on the notch and the manager asks
  before installing it. Imported skills go to `data/skills/`, so an app update
  never removes them; the built-in ones stay in `skills/`. Every row has a
  **zip** button that exports that skill to `data/skills-export/`.
- **Each skill updates itself.** A manifest can say where its updates come from
  (`"update": {"repo": "owner/repo"}` or `{"url": ".../latest.json"}`), and
  **Check updates** asks all of them. An available version shows on the skill's
  row with an **Update** button; installing keeps the old folder in
  `data/skill-backups/` first, then reloads the skills without a restart.
- **Official vs unsigned.** A skill signed by a key the app trusts shows
  *Official*, the ones that ship with echo show *Built-in*, everything else
  *Unsigned*. `tools/skill_sign.py` makes a key, signs a folder and checks it;
  the public half goes in `python/echo/keys.py` or `settings.json`
  (`trusted_keys`). Zip entries that climb out of the folder are refused, and a
  zip cannot replace a skill that ships with echo.

## 2.19.0

### Added
- **Updates from GitHub.** echo reads the releases of `Meto-ce/echo` (the repo
  in `update_repo`, `settings.json`), picks the newest published one, compares
  it with the running `VERSION`, and says so on a new **Updates** page in the
  panel: Check now, Install and restart, and the release's first line.
- The check runs once a day in the background, the result is kept in
  `data/updates.json`, and a found release is what the panel shows when it
  opens. No network is not an error; it just says "Up to date" or nothing.
- Install downloads the release zip into `data/updates/`, unpacks it, writes
  `apply.cmd`, quits, then copies over the app folder with `robocopy /XD data`
  and starts it again. **Your `data` folder, settings, skills and memory are
  never touched**, and `apply.cmd` deletes itself.

## 2.18.0

### Added
- **mock is part of the core, not a corner of the chat.** `notch.mock` is
  created with the notch, so every skill can call `ctx.notch.mock.think(...)`
  and mock can see and drive every installed skill (`use_skill`,
  `capabilities`). Either side can be the entry point.
- mock can ask echo: `mock.ask_echo` is wired to the chat's model, so a
  sentence mock cannot answer is answered by the model and learned on the way
  back.
- mock drives skills, not only the system: play/pause/next/previous music in
  Arabic or English go to the media skill.
- A **mode switch** in the chat: `Auto` (do it, then memory, then the model),
  `mock` (memory only, and it says when it does not know), `echo` (always the
  model).

## 2.17.0

### Added
- **mock is back**, as `python/echo/mock/`: a brain that lives in
  `data/mock/` and reads every sentence on 24 dimensions (joy, tiredness,
  boredom, affection, help, code, control and the rest), answers from what it
  has learned, and keeps the rest for next time.
  - `dictionary.json` holds the phrases it can say, each tagged with the
    dimensions it fits and how often it landed; `pairs.json` keeps the
    exchanges, `lexicon.json` the word weights, `log.jsonl` a line per event.
  - An answer that gets a thanks wins; one that gets a complaint loses and is
    offered less often, then dropped.
  - Anything the model answers is stored with the sentence that asked for it,
    so the same kind of question is answered here next time, offline.
- **Things echo just does**: volume up/down, mute, brightness up/down, Wi-Fi,
  network settings and lock, in Arabic or English, executed on the spot without
  a model.
- Each answer shows where it came from: a gear (done here), a chip (from
  memory), a dot (from the model).

## 2.16.0

### Added
- **Voice input.** The microphone button in the chat listens with vosk on this
  machine, offline: what you say appears in the field as you speak, and the
  finished sentence is sent. It installs `vosk` and `sounddevice` itself and
  fetches the model once into `data/voice/` (`voice_language`: `en` is the
  40 MB small model, `ar` is the 318 MB MGB-2 model), showing progress in the
  status badge while it downloads.
- `text` nodes can wrap (`wrap: true`) and size themselves to their content
  (`lines: "auto"`), so a long answer is a paragraph instead of a cut-off line.
- A skill can take the wheel (`wheel(ctx, direction)`); the chat uses it to
  scroll back through the conversation.

### Fixed
- Chat messages were each two lines tall and long answers were clipped at the
  panel edge.
- The chat only ever showed four messages with no way back.
- A failed send showed "Offline" with no reason; the error now appears under
  the conversation.

## 2.15.0

### Added
- The open panel is now as tall as the active skill needs. A shelf with two
  rows shows both rows, a one-line skill no longer leaves a hole under it, and
  the setting stays the minimum height.

### Fixed
- `view.measure` built no per-item scope, so a repeated node inside a repeated
  node measured as zero height. The shelf's second row was drawn past the
  panel and clipped away, which also made its files unclickable.
- The chat skill installs its one dependency (`requests`, used by notrack.py)
  itself, quietly, the first time it needs it.

### Changed
- Shelf tiles show the file type next to the size (`PDF · 240 KB`).

## 2.14.0

### Added
- **Shelf.** Drag a file onto the notch and it parks there: click it to open,
  drag it back out onto any app that takes dropped files, or clear it. The
  shelf survives a restart and forgets a file that has been deleted.
- The window now accepts file drops (`DragAcceptFiles`), and a dragged-out row
  becomes a normal shell file drag (`SHDoDragDrop`), so Explorer, Photoshop,
  Slack or a browser all take it as if it came from a folder.
- Skills can take a drop with `drop(ctx, paths)`, and mark a drawn region
  draggable with `ctx.notch.draggable(ident, path)`.
- Buttons in `view.json` can hold a left-aligned label (`align`, `pad`), which
  is what a list row needs.

### Changed
- The pointer now reports `down` as well as `click`, so a press-and-move can
  start a drag while a plain click still opens.

## 2.13.2

### Fixed
- The field's text and placeholder were drawn through their own DirectWrite
  calls and came out blank on screen. The field now draws its text with the
  same call every other label in the notch uses, keeping only the caret from
  the layout's hit test.
- One log line per run records what the field received (value length,
  placeholder length, size, width, caret) so a blank field can be traced to
  the data or the renderer.

## 2.13.1

### Fixed
- The field was painted with the wrong colours: the host read the op one slot
  off, so the background came out as the accent and the text as the muted
  colour. A test now pins the order of the op's fields.

## 2.13.0

### Changed
- The text field is drawn by the host, not assembled in Python. The renderer
  owns the caret: it asks DirectWrite where the insertion point falls
  (`HitTestTextPosition`) and draws it there, so it sits on a glyph boundary
  whatever the font, the size or the DPI.
- That is the only way a caret can be right for Arabic and for joined letters:
  glyph widths are not additive, so no amount of measuring from Python lines
  the caret up. Arabic fields also lay out right-to-left correctly now.
- Long entries scroll inside the field so the caret never leaves it.

### Added
- A `field` scene op: `["field", x, y, w, h, radius, size, value, caret, ...]`,
  caret as a UTF-16 index, negative for hidden.

## 2.12.2

### Fixed
- The caret in a text field now sits where the caret actually is: it was
  drawn at the end of the line whatever the arrow keys did, and its position
  came from a rough per-character guess, so it drifted further from the text
  with every key.
- Widths now come from the font Windows draws with (GDI, same family and size,
  reported by the host on init) instead of an estimate, so the caret lands on
  the character boundary.
- A long entry scrolls inside the field instead of letting the caret run past
  the right edge.

## 2.12.1

### Fixed
- A field declared in `view.json` could not be clicked, so the notch never
  took the keyboard: its hit was named `input:<skill>.<id>`, and the skill
  prefixing turned that into `<skill>.input:<skill>.<id>`, which matched
  nothing. Fields in the chat and notes skills now focus on click and type.
- The same field's Enter now reaches the skill's `action()`.

## 2.12.0

### Added
- `input` is now a first-class view.json node. A skill declares a text field
  the same way it declares a button, and the notch does the rest: drawing,
  the caret, the keyboard and Enter. Nothing is drawn by hand any more.

  ```json
  {"type": "input", "id": "say", "grow": 1, "height": 30,
   "size": 11.5, "placeholder": "Type and press Enter"}
  ```

  The field's text is read with `ctx.notch.field_text("input:<skill>.<id>")`
  and cleared with `set_field_text`. Enter calls the skill's
  `action(ctx, "<id>", 0, 0)` unless the node sets its own `on_submit`.
- The chat skill is now plain `view.json` (header, message list, field) with a
  `state()` supplying the data, instead of drawing code.
- The notes skill takes a typed note: field + Add, Enter saves.

### Fixed
- Typing no longer depends on window focus. Asking Windows for the foreground
  from a background process is refused more often than not, so keys never
  arrived. A keyboard hook delivers every key to the open field whatever app
  has focus, and swallows them so the app behind the notch does not get them.

## 2.11.0

### Added
- Typing in the notch. Click a text field and the notch takes the keyboard:
  every character, Backspace, Delete, the arrow keys, Home/End, Enter and Escape
  work, with a blinking caret. The window drops WS_EX_NOACTIVATE only while a
  field is focused and hands the foreground back when it is done.
- Chat skill: type a question in the notch and get the answer there, through any
  OpenAI-compatible endpoint set in `chat_url` / `chat_key` / `chat_model`.
  Conversation is kept in `data/chat.json`.
- Quick reply can now be typed: the reply row has a text field as well as the
  canned ones, and what you type goes into the chat app's own message box.
- A chat icon in the tab strip.

### Changed
- Clicking outside the notch or pressing Escape ends typing before anything else.

## 2.10.0

### Added
- Windows notifications: the notch reads what every other app puts in Windows' own
  notification centre (app, time, title, body) and shows it in the Notifications
  tab. Nothing is written back to Windows and nothing is deleted there.
- Quick reply: on a chat notification, pick a canned reply (editable in settings)
  and it is pasted into that app's message box with the app brought to the front.
  The user still presses Enter - echo never sends a message on its own.
- Disk skill: measures temp files, browser caches and the recycle bin, shows what
  each group costs, and deletes only the ticked groups. Files in use are skipped.

### Fixed
- `fade()` without an alpha no longer crashes a skill's draw hook.
- TEMP and TMP pointing at the same folder no longer doubles the measured size.

## 2.9.0

### Fixed
- The notch could vanish behind other windows, or stay off screen after a display change, sleep or "show desktop".
- Full-screen detection missed borderless games and hid the notch for full screen on another monitor.
- A hidden notch now comes back with Ctrl+Alt+E, or by starting the app again, even over a full-screen app.

### Added
- Full-screen behaviour: hide, reveal from the top edge (default), mini clock, or show.
- Gaming mode: automatic or manual (Ctrl+Alt+G, tray, settings), with your own game list.
- Settings in five tabs: sizes, position, monitor, opacity, idle fade, idle face, delays, mouse wheel, date language, sounds, badges, frame rate.
- Skills manager: turn skills on or off, reorder, reload, open the folder, create a new one, see errors.

## 2.8.0

### Fixed
- Media buttons and seek in the open player did nothing.
- The notch froze when idle: the clock, track changes and timer stopped updating.
- Seek sent the wrong value type to Windows; position jumped between player updates.
- Small buttons slid away after a click because the notch leaned towards the pointer.
- Hover bubbles closed while moving the mouse to them.
- Tab switches and track changes filled the notification centre with empty entries.
- "Grab clipboard" failed on 64-bit Windows.
- Brightness, Wi-Fi and media commands could freeze the animation.
- Long lists could draw outside the notch.
- Non-English folder paths, log rotation, bridge restarts and the tray icon.

### Added
- Mini player with controls in the closed notch, cover art, scrolling titles.
- Hover glow, click ripple, sliding tab marker, smoother equalizer and meters.
- Volume on mouse wheel, timer countdown and alert, hide over full-screen apps.
- App icon, regression tests.

## 1.7.0

- Added single-instance protection and Windows startup integration.
- Added Doctor diagnostics, local crash reports and rotating logs.
- Added settings export, import and reset.
- Added multi-monitor and taskbar-aware placement.
- Added a watchdog for the Python bridge.
- Added GitHub release update tooling and an Inno Setup installer definition.
- Added golden-frame generation and Windows CI for tests and release builds.
