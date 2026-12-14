"""Offline provider: proves the wiring without a network or a key."""
NAME = "mock"
NEEDS_KEY = False
DEFAULT_MODEL = "mock-1"


def run(prompt, *, model="", api_key="", system_prompt="", timeout=30.0, config=None):
    return f"(mock) {prompt.strip()[:300]}"
