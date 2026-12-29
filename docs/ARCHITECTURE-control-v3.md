# echo 2.31: control architecture v3

## 1. One control surface

`skills/control/capabilities.json` is the registry (69 capabilities). Every driver ends in
`Control.call` (`skills/control/script/main.py`):

| Driver | Path |
|---|---|
| Instinct reply block | `hands.py` → gate, step budget → `Control.call` |
| mock / planner / auto.run | `planner.py` → tier check → `Control.call` |
| echo's own model | `chain.py` parses its ```echo block → planner → `Control.call` |
| Router commands, voice | `commands.py` / `voiceloop.py` → the same |

Same guard (`reach` follows the autonomy level for everyone), same tiers, same
`control.log` with a `via` field. `Control.call` also writes the undo journal and adds an
actionable hint to failures. `preview` (dry run) is beside it.

Optional hooks beside a capability: `<name>_tier` (effective tier), `_<name>_preview`,
`_<name>_undo` (inverse captured before the step runs).

**Undo** exists for: file write (≤5 MB), delete, move and copy to a new name, mkdir, mouse
move and scroll, volume, brightness. Nothing else. `files.delete` now moves to `data/trash`
(kept 14 days).

**Confirm.** One held action at a time. The prompt lists every step with every value, or
refuses to hold (over 3000 characters). `history.undo/repeat` are pinned to a step before
the prompt is shown. Ways to confirm:

- notch Instinct field or echo chat field: «تأكيد»
- phone or web, in the Instinct thread: «تأكيد 1234» (the code of that hold, in a newer
  message of yours). `remote_confirm: false` turns this off.
- voice: never. It can cancel and stop.

**Stop.** «وقف» typed or sent from the phone while something runs or waits, the wake-word
loop, or `history.stop`: ends steps, plans, pending holds, hops in flight and speech.

## 2. Provider chain (`python/echo/chain.py`)

`instinct → echo → mock`. A command or plan mock already knows is answered first, with no
model call. Each hop records `ok`, `why`, `ms`. A hop fails when it is unavailable, raises,
returns nothing or exceeds its timeout. Two failures rest it 30 s, a 429 rests it 90 s. A
hop that was given up on can no longer execute anything. A fallback appends who answered
and why the others did not. If all fail, the reply lists every reason.

A line typed in the Instinct tab is watched: send failure or silence for
`instinct_timeout` seconds moves it to echo, then mock; the answer appears in echo's chat.
This needs a signed-in Instinct.

Settings (`data/settings.json`): `provider_chain`, `instinct_timeout` (90),
`echo_timeout` (45), `remote_confirm`, `input_pace` (`human`/`instant`),
`screen_confidence` (0.75, floor 0.6).

## 3. Plan format (`python/echo/planner.py`)

```json
{"goal": "افتح المفكرة واكتب «أهلا»", "source": "rules",
 "steps": [
  {"cap": "apps.launch", "params": {"target": "المفكره"}, "expect": {"window": "notepad"}},
  {"cap": "keyboard.type", "params": {"text": "أهلا", "window": "notepad"}, "expect": {}}]}
```

`expect` keys: `window`, `contains`, `exists`; a step's `ok` is always required.
Sources, in order: exact sentence that worked (`memory`), grammar (`rules`), same sentence
shape with other values (`shape`), similar sentence (`similar`, shown first and needs
«تأكيد»). One unknown clause means no plan. At most 6 steps. Only read steps and window
focus are retried. Dangerous steps and raw mouse coordinates are never learned. A learned
plan that fails is forgotten.

## 4. Screen (`python/echo/vision.py`)

capture → locate (UI Automation, then Windows OCR in Arabic and English; template match for
icons) → act → verify. It does not click below `screen_confidence`, when two targets tie,
or inside echo's own window. It clicks once; `retry=true` allows one more click only if
nothing changed. No vision model is used.

## 5. Diagnosing a failure

| Question | Where |
|---|---|
| Who answered, why not the others | `data/chain.log`, or `provider.status` |
| What ran, by whom, with what result | `data/control.log`, `data/hands.log` |
| Why a plan stopped | `data/mock/runs.jsonl` (step, parameters, `why`) |
| Why a click failed | `data/traces/<time>/trace.txt`, `before-1.png`, `after-1.png` |
| What can be undone | `history.list` |

Traces are screenshots of your screen. The newest 20 are kept.
