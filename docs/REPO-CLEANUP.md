# Files in the repository that are not in the app tree

The 2.31.x tree that ships no longer has these, but the repository still does.
They are dead weight, and two of them change behaviour if they are restored, so
this is the list and what to do with each.

| Path | What it is | What to do |
| --- | --- | --- |
| `skills/search/` | the old `/search` skill | delete: nothing references it |
| `tests/test_search.py` | its tests | delete with the skill |
| `skills/{chat,media,note,selection,shelf,system,timer}/view.json` | the old declarative views | **delete, do not restore**: a `view.json` wins over the drawn UI in `python/echo/skills.py`, so restoring one replaces the hand-drawn tab |
| `skills/voice/script/tts.py` | the old speech module | delete: speech lives in `python/echo/speech.py` |
| `.github/echo-notch-roadmap-plugin/` | local editor tooling | delete |
| `.github/extensions/echo-notch-roadmap/` | local agent tooling, holds an empty `.source-write.lock` | delete |

Commands, from the repository root:

```
git rm -r skills/search tests/test_search.py
git rm skills/chat/view.json skills/media/view.json skills/note/view.json \
       skills/selection/view.json skills/shelf/view.json skills/system/view.json \
       skills/timer/view.json skills/voice/script/tts.py
git rm -r .github/echo-notch-roadmap-plugin .github/extensions
git commit -m "Remove files the app tree no longer carries"
```

After that, `py -m pytest -q tests` and `py tests/test_golden_frames.py` must
still pass. The golden frames are recorded without those skills, so removing
them cannot change a frame.
