# Changelog
## 2.3.0
- Self-update: `VERSION` at the project root is the only place the version lives, and `setup.iss` reads it at compile time. `core/updater.py` reads the newest GitHub release with a 6 hour cache in `data/updates.json`, compares versions, downloads the installer with a size check, and on Windows backs up `data/` and `memory/`, runs `setup.exe` silently and puts them back.
- `py main.py --update` prints the installed version, the newest one, the release notes and asks before installing; `--update --check` only reports. In the notch, «في تحديث؟» / "any update?" answers with the version state, and «حدّث نفسك» / "update yourself" asks first and then installs.
- No token needed: the repository is public, so a fresh install can read it as it is. `data/keys.json` under `"github"` is only for a private mirror or a higher rate limit.
- `config/settings.json` gained an `updates` block (enabled, repo, check_on_start, channel).
## 2.2
- Face mimic (mediapipe FaceLandmarker), idle life, welcome, touch behaviour; notification queue; event-driven media; wake word + voice conversation + mute; JSON UI languages and reply-language following; confetti and ambient mood; workshop.
## 2.0
- Notch rewritten: spring motion, painted controls, mood-aware eyes, peek text, section memory, tray, global hotkey.
- Chat canvas (bidi-correct, 👍/👎, approvals), media panel, control centre, settings window with learning dashboard.
- Learning: normalization, 24-D lexicon, fuzzy/semantic memory, generator, mock expander, feedback loop.
- 12 JSON themes with `extends`, hot reload and import.
