# Working on echo

## Setup

    py -m venv .venv
    .venv\Scripts\activate
    py -m pip install -r requirements.txt
    py main.py --check          # config, skills, providers, memory, no window
    py main.py                  # the notch

Models are not in the repository. Fetch them once:

    py main.py --fetch-models

## Tests

    py -m pytest -q

The suite runs headless. Camera and speech tests skip themselves when
`opencv-python`, `mediapipe` or a model is missing, so a green run on a
machine without a camera is expected.

## Style

- One concern per module in `core/`, `senses/`, `ui/`, `providers/`.
- A new provider is one file in `providers/` exposing `NAME`, `NEEDS_KEY`,
  `DEFAULT_MODEL` and `run(...)`; it is discovered automatically.
- A new skill is one file in `skills/`; a new theme is one JSON file in
  `themes/`.
- Nothing in `core/workshop.py` may write outside `skills/`, `themes/` and
  `config/`, and it never writes Python.

## Commits

Short imperative subject, then what changed and why.
