"""
notrack.ai provider - wraps the client file you sent, unchanged.

It is the same protocol: POST {base_url}/api/dispatch, SSE stream back.
Everything that used to be an environment variable is now in settings.json:

    "notrack": {
        "api_key": "",                                  # the session cookie
        "model": "C",
        "base_url": "https://notrack.ai"
    }

The cookie is optional; leave it empty if the endpoint answers without one.
You can still use NOTRACK_COOKIE / NOTRACK_API_URL in the environment.
"""
from __future__ import annotations

import os

NAME = "notrack"
NEEDS_KEY = False
DEFAULT_MODEL = "C"


def run(prompt, *, model="", api_key="", system_prompt="", timeout=30.0, config=None):
    cfg = config or {}
    base = str(cfg.get("base_url") or "https://notrack.ai").rstrip("/")
    os.environ["NOTRACK_API_URL"] = base
    if api_key:
        os.environ["NOTRACK_COOKIE"] = api_key
    os.environ.setdefault("NOTRACK_MODEL", model or DEFAULT_MODEL)

    # imported after the environment is set: the client reads its URL at import time
    from providers import _notrack_client as client

    text = prompt if not system_prompt else f"{system_prompt}\n\n{prompt}"
    return client.run(text, model=model or DEFAULT_MODEL, timeout=float(timeout))
