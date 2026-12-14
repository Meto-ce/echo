"""Any /chat/completions endpoint: OpenAI, Groq, OpenRouter, Ollama, llama.cpp."""
from __future__ import annotations

import json
import urllib.error
import urllib.request

NAME = "openai_compat"
NEEDS_KEY = True
DEFAULT_MODEL = "gpt-4o-mini"


def run(prompt, *, model="", api_key="", system_prompt="", timeout=30.0, config=None):
    cfg = config or {}
    base = str(cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    body = json.dumps({
        "model": model or DEFAULT_MODEL,
        "messages": messages,
        "temperature": float(cfg.get("temperature", 0.4)),
    }).encode()
    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"HTTP {error.code}: {error.read().decode('utf-8', 'replace')[:250]}")
    except urllib.error.URLError as error:
        raise RuntimeError(f"network: {error.reason}")
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"unexpected response: {str(data)[:250]}")
