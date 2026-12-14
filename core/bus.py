"""One bus. The UI, the brain, the skills and the providers only meet here."""
from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any, Callable

# topics
ASK = "llm.ask"            # prompt, request_id
ANSWER = "llm.answer"      # request_id, ok, text, error
STATE = "state.set"        # state
TOAST = "ui.toast"         # text
MEDIA = "media.now"        # sessions, current, title, artist, playing
SYSTEM = "system.now"      # wifi, bluetooth, brightness
USER_INPUT = "user.input"  # text
MOOD = "echo.mood"         # mood (dimension name), polarity, vector
LEARNED = "echo.learned"   # what the last growth round added
FEEDBACK = "echo.feedback" # prompt, reply, source, good
APPROVE = "skill.approve"  # skill, args, approved
NOTIFY = "notify.post"     # app, title, body, level
STT = "stt.event"          # kind (state|partial|final|error), text
CAMERA = "camera.seen"     # present, x, y, size
SEARCH = "search.results"  # query, results, error


class Bus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[..., Any]]] = defaultdict(list)
        self._lock = threading.Lock()

    def on(self, topic: str, handler: Callable[..., Any]) -> None:
        with self._lock:
            self._subs[topic].append(handler)

    def emit(self, topic: str, **payload: Any) -> None:
        with self._lock:
            handlers = list(self._subs.get(topic, ()))
        for handler in handlers:
            try:
                handler(**payload)
            except Exception as error:                     # a bad listener never kills the app
                print(f"[bus] {topic}: {type(error).__name__}: {error}")
