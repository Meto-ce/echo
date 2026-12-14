"""Reusable client for the notrack.ai chat-dispatch endpoint.

Set NOTRACK_COOKIE in the environment if the service requires a browser
session. Do not put session cookies in source code.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import Any, TypedDict, cast

import requests


API_URL = os.environ.get("NOTRACK_API_URL", "https://notrack.ai").rstrip("/")
DEFAULT_MODEL = os.environ.get("NOTRACK_MODEL", "C")
DEFAULT_TIMEOUT = 120.0
USER_AGENT = "simple-agent/1.0"


class Reply(TypedDict):
    content: str
    message_id: str | None
    time: str
    elapsed: float | None


def _data_events(lines: Iterable[str | bytes]) -> Iterator[str]:
    """Yield data payloads from SSE lines, including multi-line events."""
    data_lines: list[str] = []
    for raw_line in lines:
        line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else raw_line
        line = line.rstrip("\r\n")
        if not line:
            if data_lines:
                yield "\n".join(data_lines)
                data_lines.clear()
            continue
        if line.startswith(":"):
            continue
        field, separator, value = line.partition(":")
        if field == "data":
            if separator and value.startswith(" "):
                value = value[1:]
            data_lines.append(value)
    if data_lines:
        yield "\n".join(data_lines)


def extract_reply(
    raw_text: str | Iterable[str | bytes],
    start_time: float | None = None,
) -> Reply:
    """Extract assistant text and timing metadata from an SSE response."""
    lines = raw_text.splitlines() if isinstance(raw_text, str) else raw_text
    deltas: list[str] = []
    message: str | None = None
    message_id: str | None = None

    for payload in _data_events(lines):
        if not payload or payload == "[DONE]":
            continue
        try:
            raw_event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if not isinstance(raw_event, dict):
            continue
        event = cast(dict[str, object], raw_event)
        if event.get("speaker") != "C":
            continue

        if event.get("type") == "delta":
            chunk = event.get("chunk")
            if isinstance(chunk, str):
                deltas.append(chunk)
        elif event.get("type") == "message":
            content = event.get("content")
            if isinstance(content, str):
                message = content
            event_message_id = event.get("message_id")
            if isinstance(event_message_id, str):
                message_id = event_message_id

    now = time.time()
    return {
        "content": message if message is not None else "".join(deltas),
        "message_id": message_id,
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "elapsed": round(now - start_time, 2) if start_time is not None else None,
    }


def _request_headers() -> dict[str, str]:
    headers = {
        "Accept": "text/event-stream, application/json",
        "User-Agent": USER_AGENT,
    }
    cookie = os.environ.get("NOTRACK_COOKIE")
    if cookie:
        headers["Cookie"] = cookie
    return headers


def ask(
    prompt: str,
    *,
    model: str = DEFAULT_MODEL,
    timeout: float = DEFAULT_TIMEOUT,
    session: requests.Session | None = None,
) -> Reply:
    """Send one prompt and return parsed text and response metadata."""
    if not prompt.strip():
        raise ValueError("Prompt must not be empty.")
    if timeout <= 0:
        raise ValueError("Timeout must be greater than zero.")

    payload: dict[str, Any] = {
        "user_input": prompt,
        "mode": "usual",
        "model": model,
        "persona": "normal",
        "max_turns": 6,
        "chat_id": None,
        "attachments": [],
        "regenerate": False,
        "edit": False,
        "edit_mid": None,
        "via": "typed",
    }

    owns_session = session is None
    client = session if session is not None else requests.Session()
    started = time.time()
    try:
        with client.post(
            f"{API_URL}/api/dispatch",
            headers=_request_headers(),
            json=payload,
            stream=True,
            timeout=(min(10.0, timeout), timeout),
        ) as response:
            response.raise_for_status()
            reply = extract_reply(response.iter_lines(), start_time=started)
    finally:
        if owns_session:
            client.close()

    if not reply["content"]:
        raise RuntimeError(
            "The server returned no assistant text. Check the service response "
            "and, if required, configure NOTRACK_COOKIE."
        )
    return reply


def chat(
    prompt: str,
    *,
    model: str = DEFAULT_MODEL,
    timeout: float = DEFAULT_TIMEOUT,
    session: requests.Session | None = None,
) -> str:
    """Send one prompt and return only the assistant's reply text.

    Other modules can use ``from deepseek import chat`` and call
    ``chat("Hello")``. Pass a shared ``requests.Session`` to reuse its
    connection across multiple calls; the caller owns and closes that session.
    """
    return ask(
        prompt,
        model=model,
        timeout=timeout,
        session=session,
    )["content"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Chat with the configured model.")
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="model identifier used by the API (default: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=_configured_timeout(),
        help="request timeout in seconds (default: %(default)s)",
    )
    parser.add_argument("prompt", nargs="*", help="send one prompt and exit")
    return parser


def _configured_timeout() -> float:
    value = os.environ.get("NOTRACK_TIMEOUT")
    if value is None:
        return DEFAULT_TIMEOUT
    try:
        timeout = float(value)
    except ValueError as error:
        raise ValueError("NOTRACK_TIMEOUT must be a number.") from error
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("NOTRACK_TIMEOUT must be a finite number greater than zero.")
    return timeout


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        print("Timeout must be a finite number greater than zero.", file=sys.stderr)
        return 2

    if args.prompt:
        prompt = " ".join(args.prompt)
        try:
            reply = ask(prompt, model=args.model, timeout=args.timeout)
        except (requests.RequestException, OSError, RuntimeError, ValueError) as error:
            print(f"Request failed: {error}", file=sys.stderr)
            return 1
        print(reply["content"])
        return 0

    print("Mini chat. Type /help for commands or /exit to quit.")
    session = requests.Session()
    try:
        while True:
            try:
                prompt = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not prompt:
                continue
            if prompt.lower() in {"/exit", "/quit"}:
                return 0
            if prompt.lower() == "/help":
                print(
                    "Enter a message to chat. Commands: /help, /exit, /quit\n"
                    "Set NOTRACK_COOKIE in your environment if authentication is required."
                )
                continue

            try:
                reply = ask(
                    prompt,
                    model=args.model,
                    timeout=args.timeout,
                    session=session,
                )
            except (requests.RequestException, OSError, RuntimeError, ValueError) as error:
                print(f"Request failed: {error}", file=sys.stderr)
                continue
            print(reply["content"])
            if reply["elapsed"] is not None:
                print(f"[{reply['elapsed']:.2f}s]")
    finally:
        session.close()

def run(prompt: str, model: str = DEFAULT_MODEL, timeout: float = 45.0) -> str:
    return chat(prompt, model=model, timeout=timeout)

    
if __name__ == "__main__":
    raise SystemExit(main())
"""
Pseudocode for a privacy-preserving local AI model adapter.

PROCEDURE generate(prompt):
    IF local model is not loaded:
        RETURN FAILURE(MODEL_NOT_AVAILABLE)

    response = local_model.complete(prompt)
    IF response contains disallowed sensitive fields:
        response = REMOVE sensitive fields

    RETURN Success(response)

PROCEDURE unload():
    RELEASE model memory
"""
