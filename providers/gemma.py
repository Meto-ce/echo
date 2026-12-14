"""Gemma chat provider for the gemma3.cc endpoint."""
from __future__ import annotations

import json
import random
import re
import urllib.error
import urllib.request

NAME = "gemma"
NEEDS_KEY = False
DEFAULT_MODEL = "gemma-3-27b"

USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Mozilla/5.0 (Linux; Android 10)",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 14_0)",
)


def _parse_reply(text: str) -> str:
    chunks = re.findall(r'\d+:"([^"]*)"', text)
    if not chunks:
        raise RuntimeError(f"unexpected response: {text[:250]}")
    reply = "".join(chunks).replace("\\n", "\n").replace('\\"', '"')
    return re.sub(r"\s+", " ", reply).strip()


def run(prompt, *, model="", api_key="", system_prompt="", timeout=30.0, config=None):
    cfg = config or {}
    base = str(cfg.get("base_url") or "https://gemma3.cc").rstrip("/")
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    body = json.dumps({"model": model or DEFAULT_MODEL, "messages": messages}).encode()
    request = urllib.request.Request(
        f"{base}/api/chat",
        data=body,
        headers={
            "User-Agent": random.choice(USER_AGENTS),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"HTTP {error.code}: {error.read().decode('utf-8', 'replace')[:250]}")
    except urllib.error.URLError as error:
        raise RuntimeError(f"network: {error.reason}")
    return _parse_reply(text)

if __name__ == "__main__":
    while True:
        print(run(input(">>> ")))