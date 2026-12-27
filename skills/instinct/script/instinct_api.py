"""A small client for the API that app.instinct.com itself uses.

Instinct publishes no API. The request shapes follow the notes of the
unofficial instinct-desktop project (MIT), docs/API.md: a session cookie,
plain GraphQL, and a three step upload for files and voice notes. It can change
without warning, so every answer is checked and every failure has a code:

    expired   the session is gone: sign in again
    blocked   Cloudflare refused the request (the session is still fine)
    busy      too many requests
    network   no answer
    server    Instinct answered with an error
    bad       an answer that makes no sense
"""
from __future__ import annotations

import base64
import hashlib
import importlib
import json
import re
import secrets
import subprocess
import sys
import time
from urllib.parse import urlparse

BASE = "https://api.instinct.com"
GRAPHQL = BASE + "/-/api/graphql"
ORIGIN = "https://app.instinct.com"
COOKIE = "__Host-instinct_session"
GATED = "instinct_gated_code"
MAX_UPLOAD = 25 << 20
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

WHOAMI = "query { authSession { user { id name } } }"
CHAT = "mutation { getOrCreatePersistentChat(source: APP) { id } }"
SEND = ("mutation ($input: SendPersistentChatMessageInput!) "
        "{ sendPersistentChatMessage(input: $input) { chatId } }")
UPLOAD = ("mutation ($input: CreateAppChatUploadInput!) { createAppChatUpload(input: $input) "
          "{ uploadId uploadUrl uploadMethod uploadHeaders { name value } } }")

RICH = """id type createdAt
 message { role content clientMessageId readAt
   reactions { user instinct }
   replyTo { preview eventId }
   linkPreview { url title }
   origin { agentDisplayName }
   attachments { kind filename mimeType byteSize signedUrl thumbUrl screenUrl durationMs waveform uploadFailureCode } }
 error { message }
 interaction { title body question options actionSummary }
 interactionResponse { approved selected text summary dismissed }
 draftField { label content userValue }"""
PLAIN = "id type createdAt message { role content clientMessageId }"

TOKEN = re.compile(r"^[A-Za-z0-9._~+/=%\-]{16,}$")


class ApiError(RuntimeError):
    def __init__(self, message: str, code: str = "server") -> None:
        super().__init__(message)
        self.code = code


def ensure(module: str, package: str = "", install: bool = True) -> bool:
    """Import a dependency, asking pip for it once when it is missing."""
    try:
        importlib.import_module(module)
        return True
    except Exception:                        # noqa: BLE001 - missing or half installed
        if not install:
            return False
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet",
                        "--disable-pip-version-check", package or module],
                       capture_output=True, timeout=600, creationflags=NO_WINDOW)
        importlib.invalidate_caches()
        importlib.import_module(module)
        return True
    except Exception:                        # noqa: BLE001 - offline, no pip
        return False


# -- what the user pasted --------------------------------------------------
def _pairs(data):
    if isinstance(data, dict):
        name, value = data.get("name"), data.get("value")
        if isinstance(name, str) and isinstance(value, str):
            yield name, value
        for key, item in data.items():
            if isinstance(item, str):
                yield str(key), item
            elif isinstance(item, (dict, list)):
                yield from _pairs(item)
    elif isinstance(data, list):
        for item in data:
            yield from _pairs(item)


def parse_cookie(text: str) -> tuple:
    """Anything copied from a browser -> (session, gated); ('', '') otherwise."""
    raw = str(text or "").strip().strip('"').strip("'").strip()
    if raw[:7].lower() == "cookie:":
        raw = raw[7:].strip()
    if not raw:
        return "", ""
    found = {COOKIE: "", GATED: ""}

    def take(name, value):
        name = str(name or "").strip().strip('"').strip("'")
        value = str(value or "").strip().strip('"').strip("'").rstrip(";").strip()
        if name in found and value and not found[name] and not re.search(r"[\s;]", value):
            found[name] = value

    if raw[:1] in "{[":
        try:
            for name, value in _pairs(json.loads(raw)):
                take(name, value)
        except ValueError:
            pass
    for chunk in re.split(r"[;\n\r]+", raw):
        chunk = chunk.strip()
        if "\t" in chunk:                       # a row copied out of DevTools
            cells = [cell.strip() for cell in chunk.split("\t")]
            if len(cells) >= 2:
                take(cells[0], cells[1])
        elif "=" in chunk:
            take(*chunk.split("=", 1))
    if not found[COOKIE] and TOKEN.match(raw):
        found[COOKIE] = raw                     # the bare value
    return found[COOKIE], found[GATED]


class Client:
    """One signed in connection. Not thread safe: one thread owns it."""

    def __init__(self, cookie: str, gated: str = "", on_rotate=None, session=None) -> None:
        if session is None:
            if not ensure("curl_cffi"):
                raise ApiError("curl_cffi is missing", "network")
            from curl_cffi import requests as curl_requests
            session = curl_requests.Session(impersonate="chrome")
        self.session = session
        self.cookie = cookie
        self.gated = gated
        self.on_rotate = on_rotate
        self.rich = True

    # -- plumbing ----------------------------------------------------------
    def _headers(self) -> dict:
        jar = f"{COOKIE}={self.cookie}"
        if self.gated:
            jar += f"; {GATED}={self.gated}"
        return {"Cookie": jar, "origin": ORIGIN, "referer": ORIGIN + "/",
                "x-instinct-client": "web", "x-request-id": secrets.token_hex(16),
                "accept": "application/json", "content-type": "application/json"}

    def _absorb(self, answer) -> None:
        """Keep the newest session: the server may rotate it as it is used."""
        try:
            fresh = answer.cookies.get(COOKIE)
            gated = answer.cookies.get(GATED)
            self.session.cookies.clear()     # our header is the only cookie we send
        except Exception:                    # noqa: BLE001 - a jar we cannot read
            return
        changed = False
        if fresh and fresh != self.cookie:
            self.cookie, changed = fresh, True
        if gated and gated != self.gated:
            self.gated, changed = gated, True
        if changed and self.on_rotate:
            self.on_rotate(self.cookie, self.gated)

    def _once(self, query: str, variables: dict, timeout: float) -> dict:
        try:
            answer = self.session.post(GRAPHQL, json={"query": query, "variables": variables},
                                       headers=self._headers(), timeout=timeout,
                                       allow_redirects=False)
        except Exception as exc:             # noqa: BLE001 - curl raises its own
            raise ApiError(f"no answer ({type(exc).__name__})", "network") from None
        self._absorb(answer)
        status = answer.status_code
        if status == 401:
            raise ApiError("signed out", "expired")
        if status == 403:
            raise ApiError("blocked by the edge (403)", "blocked")
        if status == 429:
            raise ApiError("too many requests", "busy")
        if status >= 500:
            raise ApiError(f"HTTP {status}", "server")
        try:
            payload = answer.json()
            problems = payload.get("errors") or []
        except Exception:                    # noqa: BLE001 - an html page
            raise ApiError(f"HTTP {status}, not JSON", "bad") from None
        if problems:
            first = problems[0] if isinstance(problems[0], dict) else {}
            message = str(first.get("message") or "error")
            low = message.lower()
            if any(word in low for word in ("authentication required", "unauthenticated",
                                            "not authenticated", "unauthorized")):
                raise ApiError("signed out", "expired")
            raise ApiError(message[:200], "server")
        if status != 200:
            raise ApiError(f"HTTP {status}", "bad")
        return payload.get("data") or {}

    def graphql(self, query: str, variables: dict | None = None, timeout: float = 30.0,
                retries: int = 0) -> dict:
        for attempt in range(retries + 1):
            try:
                return self._once(query, variables or {}, timeout)
            except ApiError as exc:
                if attempt >= retries or exc.code not in ("network", "server", "busy", "blocked"):
                    raise
                time.sleep(1.5 * (attempt + 1))
        return {}

    # -- what the skill asks -----------------------------------------------
    def whoami(self) -> tuple:
        data = self.graphql(WHOAMI, retries=2)
        user = (data.get("authSession") or {}).get("user") or {}
        if not user.get("id"):
            raise ApiError("signed out", "expired")     # no user is no session
        return str(user["id"]), str(user.get("name") or "")

    def ensure_chat(self) -> str:
        chat = self.graphql(CHAT, retries=2).get("getOrCreatePersistentChat") or {}
        if not chat.get("id"):
            raise ApiError("no chat", "bad")
        return str(chat["id"])

    def history(self, chat_id: str, limit: int = 40, cursor: str = "") -> tuple:
        """(events oldest first, cursor for the page before them)."""
        query = ("query ($chatId: ID!, $limit: Int, $cursor: String) { chatHistory(chatId: $chatId, "
                 "source: APP, limit: $limit, cursor: $cursor) { cursor events { %s } } }")
        variables = {"chatId": chat_id, "limit": limit}
        if cursor:
            variables["cursor"] = cursor
        try:
            data = self.graphql(query % (RICH if self.rich else PLAIN), variables, retries=1)
        except ApiError as exc:
            if not (self.rich and "cannot query field" in str(exc).lower()):
                raise
            self.rich = False                # the API moved: keep the text working
            data = self.graphql(query % PLAIN, variables)
        page = data.get("chatHistory") or {}
        return list(page.get("events") or []), str(page.get("cursor") or "")

    def send(self, chat_id: str, text: str, client_id: str, upload_ids=(), reply_to: str = "") -> None:
        message = {"source": "APP", "message": text, "draftEdits": [], "clientMessageId": client_id}
        if upload_ids:
            message["uploadIds"] = list(upload_ids)
        if reply_to:
            message["replyToEventId"] = reply_to
        # The client id makes a repeat safe: the server sees the same message.
        self.graphql(SEND, {"input": message}, timeout=60, retries=1)

    def react(self, chat_id: str, event_id: str, emoji: str) -> None:
        self.graphql(SEND, {"input": {"source": "APP", "message": "", "draftEdits": [],
                                      "reaction": {"targetEventId": event_id, "emoji": emoji}}})

    def upload(self, name: str, mime: str, data: bytes, duration_ms: int = 0,
               waveform: str = "") -> str:
        if not data:
            raise ApiError("the file is empty", "bad")
        if len(data) > MAX_UPLOAD:
            raise ApiError("the file is larger than 25 MB", "bad")
        wanted = {"mimeType": mime, "byteSize": len(data), "filename": name,
                  "sha256": base64.b64encode(hashlib.sha256(data).digest()).decode()}
        if duration_ms > 0 and waveform and mime.startswith("audio/"):
            wanted.update(durationMs=int(duration_ms), waveform=waveform)
        slot = self.graphql(UPLOAD, {"input": wanted}, retries=1).get("createAppChatUpload") or {}
        url = str(slot.get("uploadUrl") or "")
        if not slot.get("uploadId") or urlparse(url).scheme != "https":
            raise ApiError("the upload was not accepted", "bad")
        headers = {h["name"]: h["value"] for h in slot.get("uploadHeaders") or []}
        if not any(key.lower() == "content-type" for key in headers):
            headers["content-type"] = mime
        method = str(slot.get("uploadMethod") or "PUT").upper()
        try:
            # The storage host gets only the headers it asked for, never the cookie.
            self.session.cookies.clear()
            answer = self.session.request(method, url, data=data, headers=headers, timeout=180)
        except Exception as exc:             # noqa: BLE001
            raise ApiError(f"upload failed ({type(exc).__name__})", "network") from None
        if not 200 <= answer.status_code < 300:
            raise ApiError(f"storage said {answer.status_code}", "server")
        return str(slot["uploadId"])

    def download(self, url: str, limit: int = MAX_UPLOAD * 2) -> bytes:
        if urlparse(str(url)).scheme != "https":
            raise ApiError("not an https address", "bad")
        try:
            self.session.cookies.clear()
            answer = self.session.get(url, timeout=120)
        except Exception as exc:             # noqa: BLE001
            raise ApiError(f"download failed ({type(exc).__name__})", "network") from None
        if answer.status_code != 200 or len(answer.content) > limit:
            raise ApiError(f"download failed ({answer.status_code})", "server")
        return answer.content


# -- events -> messages ------------------------------------------------------
def _strings(value) -> list:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value] if value else []
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            item = next((item[k] for k in ("label", "title", "text", "name", "value")
                         if item.get(k)), "")
        if isinstance(item, str) and item:
            out.append(item)
    return out


def to_message(event: dict) -> dict | None:
    """One history event as something to draw, or None for internal steps."""
    base = {"id": str(event.get("id") or ""), "at": float(event.get("createdAt") or 0),
            "role": "assistant", "text": "", "files": [], "options": [], "kind": "message",
            "client_id": "", "reply": "", "link": "", "read": False, "mine": "", "theirs": "",
            "who": ""}
    if not base["id"]:
        return None
    message = event.get("message")
    if message:
        role = str(message.get("role") or "")
        base["role"] = "user" if role in ("user", "human") else "assistant"
        base["text"] = str(message.get("content") or "").strip()
        base["client_id"] = str(message.get("clientMessageId") or "")
        base["read"] = bool(message.get("readAt"))
        reactions = message.get("reactions") or {}
        base["mine"] = str(reactions.get("user") or "")
        base["theirs"] = str(reactions.get("instinct") or "")
        base["reply"] = str((message.get("replyTo") or {}).get("preview") or "").strip()
        link = str((message.get("linkPreview") or {}).get("url") or "")
        base["link"] = link if link.startswith(("https://", "http://")) else ""
        base["who"] = str((message.get("origin") or {}).get("agentDisplayName") or "")
        for item in message.get("attachments") or []:
            mime = str(item.get("mimeType") or "")
            kind = next((k for k in ("image", "audio", "video") if mime.startswith(k + "/")), "file")
            base["files"].append({
                "kind": kind, "name": str(item.get("filename") or kind), "mime": mime,
                "size": int(item.get("byteSize") or 0), "url": str(item.get("signedUrl") or ""),
                "thumb": str(item.get("thumbUrl") or item.get("screenUrl") or ""),
                "duration": int(item.get("durationMs") or 0),
                "waveform": str(item.get("waveform") or ""),
                "failed": bool(item.get("uploadFailureCode"))})
        return base if base["text"] or base["files"] or base["link"] else None
    error = (event.get("error") or {}).get("message")
    if error:
        return dict(base, kind="error", text=str(error))
    ask = event.get("interaction")
    if ask:
        head = ask.get("question") or ask.get("title") or ask.get("actionSummary") or ""
        body = ask.get("body") or ""
        text = "\n".join(t for t in (str(head), str(body) if body != head else "") if t)
        return dict(base, kind="prompt", text=text,
                    options=_strings(ask.get("options"))) if text else None
    answer = event.get("interactionResponse")
    if answer:
        text = (answer.get("summary") or answer.get("text")
                or ", ".join(_strings(answer.get("selected")))
                or ("✓" if answer.get("approved") else "✗"))
        return dict(base, role="user", kind="answer", text=str(text))
    draft = event.get("draftField")
    if draft:
        text = str(draft.get("userValue") or draft.get("content") or "").strip()
        return dict(base, kind="draft", text=text, who=str(draft.get("label") or "")) if text else None
    return None
