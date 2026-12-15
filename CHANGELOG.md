# Changelog
## 2.3.0
- Self-update: `VERSION` at the project root is the only place the version lives, and `setup.iss` reads it at compile time. `core/updater.py` reads the newest GitHub release with a 6 hour cache in `data/updates.json`, compares versions, downloads the installer with a size check, and on Windows backs up `data/` and `memory/`, runs `setup.exe` silently and puts them back.
- `py main.py --update` prints the installed version, the newest one, the release notes and asks before installing; `--update --check` only reports. In the notch, «في تحديث؟» / "any update?" answers with the version state, and «حدّث نفسك» / "update yourself" asks first and then installs.
- No token needed: the repository is public, so a fresh install can read it as it is. `data/keys.json` under `"github"` is only for a private mirror or a higher rate limit.
- `config/settings.json` gained an `updates` block (enabled, repo, check_on_start, channel).
- Notifications from every app: `senses/notifications.py` reads the Windows notification centre through the User Notification Listener and posts what is new, so a toast from WhatsApp, Slack, Mail or anything else shows in the notch with the app's initial, the title and the body. Several arriving together queue (the "+N" badge) instead of replacing each other, and nothing is painted over a spoken turn or a pending reply. The first pass marks what was already on screen as read, so a restart does not replay old toasts.
- The listener is a Windows capability, and Windows only grants it to an app with package identity: an echo installed by `setup.exe` can be told "allowed" and still be handed an empty list. So the notch says in one line what really happened (not Windows, `winrt` missing, denied, the permission prompt unanswered, listening, or "allowed but nothing arrived yet") instead of pretending, and the same line sits in the notifications panel header.
## 2.2
- Face mimic (mediapipe FaceLandmarker), idle life, welcome, touch behaviour; notification queue; event-driven media; wake word + voice conversation + mute; JSON UI languages and reply-language following; confetti and ambient mood; workshop.
## 2.0
- Notch rewritten: spring motion, painted controls, mood-aware eyes, peek text, section memory, tray, global hotkey.
- Chat canvas (bidi-correct, 👍/👎, approvals), media panel, control centre, settings window with learning dashboard.
- Learning: normalization, 24-D lexicon, fuzzy/semantic memory, generator, mock expander, feedback loop.
- 12 JSON themes with `extends`, hot reload and import.
