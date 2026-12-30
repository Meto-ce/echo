"""Chat: type in the notch and talk through the notrack.ai dispatch endpoint.

Set NOTRACK_COOKIE in the environment if the service requires authentication.
The model can be selected with the chat_model setting.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from echo import apps
from echo.canvas import fade, text_width
from echo.ui import UI, Confirm, Note, wrap
from echo.view import Box

SUGGESTIONS = ("What can you do?", "Give me a productivity tip", "اشرحلي معلومة مفيدة")
FIELD = "input:chat.say"

SYSTEM = "You are echo, a short-answer assistant living in a Windows notch. Reply briefly."

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _ensure_requests() -> bool:
    """notrack.py talks HTTP through requests; install it once, quietly."""
    try:
        importlib.import_module("requests")
        return True
    except ImportError:
        pass
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet",
                        "--disable-pip-version-check", "requests"],
                       capture_output=True, timeout=180, creationflags=NO_WINDOW)
    except Exception:  # noqa: BLE001 - any failure means we cannot talk to notrack
        return False
    importlib.invalidate_caches()
    try:
        importlib.import_module("requests")
        return True
    except ImportError:
        return False


try:
    from echo.mock import Brain, run_command
except Exception:                      # pragma: no cover - only outside echo
    Brain = None
    run_command = None

NOTRACK_MODULE_NAME = "echo_chat_notrack"
NOTRACK_PATH = Path(__file__).resolve().with_name("notrack.py")
_notrack_module = None


def _load_notrack():
    global _notrack_module
    if _notrack_module is not None:
        return _notrack_module
    spec = importlib.util.spec_from_file_location(NOTRACK_MODULE_NAME, NOTRACK_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load notrack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _notrack_module = module
    return module


def create(ctx):
    return ChatSkill(ctx)


class ChatSkill:
    HISTORY_LIMIT = 500          # lines kept on disk for /find
    VISIBLE = 4                 # messages on screen at once
    def __init__(self, ctx) -> None:
        self.messages = []
        self.pending = False
        self.error = ""
        self.scroll = 0
        self._last_partial = ""
        self.confirm = Confirm()
        self.note = Note()
        self.brain = getattr(ctx.notch, "mock", None)
        if self.brain is None and Brain is not None:
            self.brain = Brain(ctx.notch.data_dir / "mock")
        self.mode = "auto"                 # auto | mock | echo
        if hasattr(self.brain, "ask_echo"):
            self.brain.ask_echo = lambda text: self._ask_model(ctx, text)
        self._lock = threading.Lock()
        self._load(ctx)

    # -- storage ---------------------------------------------------------
    def _path(self, ctx):
        # The data folder, not the app folder: a test or a second profile that
        # points ECHO_DATA somewhere else must not read the real conversation.
        return ctx.notch.data_dir / "chat.json"

    def _load(self, ctx) -> None:
        try:
            stored = json.loads(self._path(ctx).read_text(encoding="utf-8"))
            if isinstance(stored, list):
                self.messages = [m for m in stored if isinstance(m, dict)][-40:]
        except (OSError, json.JSONDecodeError):
            pass

    def _history_path(self, ctx):
        return ctx.notch.data_dir / "chat-history.jsonl"

    def _history_append(self, ctx, role: str, text: str) -> None:
        """One line of everything that was said, kept for /find."""
        text = str(text or "").strip()
        if not text:
            return
        row = {"role": role, "text": text, "at": time.time()}
        try:
            path = self._history_path(ctx)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._trim_history(ctx)
        except OSError:
            pass

    def _trim_history(self, ctx) -> None:
        limit = max(1, int(getattr(self, "HISTORY_LIMIT", 500)))
        try:
            path = self._history_path(ctx)
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        if len(lines) <= limit:
            return
        try:
            path.write_text("\n".join(lines[-limit:]) + "\n", encoding="utf-8")
        except OSError:
            pass

    def _archive(self, ctx, role: str, text: str) -> None:
        """Remember a line: on disk for /find, and on screen."""
        text = str(text or "").strip()
        if not text:
            return
        self._history_append(ctx, role, text)
        with self._lock:
            self.messages.append({"role": role, "text": text})
            self.messages = self.messages[-40:]

    def find(self, ctx, query: str) -> str:
        """The oldest four lines holding the words, said in one line."""
        words = str(query or "").strip().lower()
        if not words:
            return ""
        try:
            lines = self._history_path(ctx).read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        hits = []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            text = str(row.get("text", "")).strip()
            if not text or words not in text.lower():
                continue
            who = "أنا" if row.get("role") == "user" else "echo"
            hits.append(f"{who}: {' '.join(text.split())}")
            if len(hits) == 4:
                break
        return " | ".join(hits)

    def _say(self, ctx, text: str) -> None:
        self._archive(ctx, "assistant", text)
        self._save(ctx)

    def _find(self, ctx, line: str) -> bool:
        text = str(line or "").strip()
        if not text.lower().startswith("/find"):
            return False
        query = text[len("/find"):].strip()
        if not query:
            self._say(ctx, "اكتب الكلمة اللي بتدوّر عليها بعد /find")
            return True
        found = self.find(ctx, query)
        self._say(ctx, found or "مفيش حاجة بالكلمة دي في المحادثة")
        return True

    def _commands(self, ctx, line: str) -> bool:
        """The chat's own commands; True when the line was one."""
        text = str(line or "").strip()
        if not text.startswith("/"):
            return False
        if self._find(ctx, text):
            return True
        word = text.split(None, 1)[0].lower()
        if word == "/clear":
            with self._lock:
                self.messages = []
            self._save(ctx)
            return True
        if word == "/help":
            self._say(ctx, "الأوامر: /find <كلمة> للبحث في المحادثة · /clear لمسح الشاشة · /help للقائمة")
            return True
        return False

    def _save(self, ctx) -> None:
        try:
            path = self._path(ctx)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.messages[-40:], ensure_ascii=False, indent=1),
                            encoding="utf-8")
        except OSError:
            pass

    # -- talking to the model --------------------------------------------
    def _setting(self, ctx, key: str) -> str:
        """This skill's own settings page wins over the app-wide defaults."""
        try:
            store = ctx.skill_settings("chat")
            defaults = ctx.skill_defaults("chat")
            value = store.get(key, defaults.get(key, ""))
        except Exception:                  # noqa: BLE001 - a core without the settings API
            value = ""
        return str(value or "")

    def provider(self, ctx) -> str:
        return self._setting(ctx, "provider") or "notrack"

    def _config(self, ctx) -> str:
        chosen = self._setting(ctx, "model").strip()
        if chosen:
            return chosen
        return str(ctx.settings.get("chat_model", "") or "").strip() or "C"

    def _system(self, ctx) -> str:
        """The rules the user typed sit under the built-in ones."""
        rules = self._setting(ctx, "rules").strip()
        return SYSTEM + ("\n" + rules if rules else "")

    def _remember(self, ctx, reply: str, source: str) -> None:
        """Keep the answer, and remember where it came from."""
        with self._lock:
            if reply:
                self.messages.append({"role": "assistant", "text": reply, "source": source})
                self.messages = self.messages[-40:]
            self.pending = False
        if reply:
            self._history_append(ctx, "assistant", reply)
        self._save(ctx)

    def _prompt(self, ctx) -> str:
        lines = [self._system(ctx)]
        with self._lock:
            history = list(self.messages)
        for message in history:
            role = "You" if message.get("role") == "user" else "echo"
            text = str(message.get("text", "")).strip()
            if text:
                lines.append(f"{role}: {text}")
        return "\n".join(lines)

    def _ask_model(self, ctx, text: str) -> str:
        """The model's answer, used by mock when it does not know one."""
        if not _ensure_requests():
            raise RuntimeError("pip could not install requests")
        return self._request_reply(ctx, prompt_text=text)

    def _request_reply(self, ctx, prompt_text: str = "") -> str:
        prompt = self._prompt(ctx) if not prompt_text else f"{self._system(ctx)}\nYou: {prompt_text}"
        provider = self.provider(ctx)
        if provider == "mock":
            raise RuntimeError("the provider is set to local only")
        if provider == "google":
            return self._google(ctx, prompt)
        if provider == "openai":
            return self._openai(ctx, prompt)
        notrack = _load_notrack()
        reply = notrack.run(prompt, model=self._config(ctx), timeout=45.0)
        if not isinstance(reply, str) or not reply.strip():
            raise RuntimeError("empty notrack reply")
        return reply.strip()

    GOOGLE_BASE = "https://generativelanguage.googleapis.com/v1beta"

    def _google(self, ctx, prompt: str) -> str:
        """Google AI Studio: the Gemini API, straight from the key."""
        import requests
        base = (self._setting(ctx, "base_url").strip().rstrip("/")
                or self.GOOGLE_BASE)
        key = self._setting(ctx, "api_key").strip()
        if not key:
            raise RuntimeError("Google AI Studio needs an API key")
        model = self._setting(ctx, "model").strip()
        if not model or model.upper() == "C":          # "C" belongs to notrack
            model = self._google_model(base, key)
        answer = requests.post(
            f"{base}/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=60)
        if answer.status_code >= 400:
            raise RuntimeError(f"Google answered {answer.status_code}")
        try:
            data = answer.json()
        except ValueError:
            raise RuntimeError("Google did not answer with JSON") from None
        parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
        text = "".join(str(part.get("text") or "") for part in parts).strip()
        if not text:
            raise RuntimeError("empty reply")
        return text

    def _google_model(self, base: str, key: str) -> str:
        """Ask Google which models exist: model names get renamed, so none is hardcoded."""
        cached = getattr(self, "_gemini", "")
        if cached:
            return cached
        import requests
        answer = requests.get(f"{base}/models", params={"key": key}, timeout=30)
        if answer.status_code >= 400:
            raise RuntimeError(f"Google answered {answer.status_code} listing models")
        names = []
        for item in (answer.json().get("models") or []):
            name = str(item.get("name") or "").split("/")[-1]
            methods = item.get("supportedGenerationMethods") or []
            if name and "generateContent" in methods:
                names.append(name)
        if not names:
            raise RuntimeError("no Gemini model can generate content")
        flash = [name for name in names if "flash" in name]
        self._gemini = (flash or names)[0]
        return self._gemini

    def _openai(self, ctx, prompt: str) -> str:
        """Any OpenAI-compatible endpoint: a base URL, a key, a model."""
        import requests
        base = self._setting(ctx, "base_url").strip().rstrip("/")
        if not base:
            raise RuntimeError("no base URL in the chat settings")
        key = self._setting(ctx, "api_key").strip()
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        answer = requests.post(
            base + "/chat/completions",
            json={"model": self._config(ctx), "temperature": 0.6,
                  "messages": [{"role": "user", "content": prompt}]},
            headers=headers, timeout=60)
        if answer.status_code >= 400:
            raise RuntimeError(f"the provider answered {answer.status_code}")
        try:
            data = answer.json()
        except ValueError:
            raise RuntimeError("the provider did not answer with JSON") from None
        text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError("empty reply")
        return text.strip()

    def send(self, ctx, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        if self._commands(ctx, text):
            return
        self._archive(ctx, "user", text)
        self._save(ctx)
        self.error = ""

        brain = self.brain
        if brain is not None:
            brain.settle(text)

        # 1. Something to do, or something mock already knows.
        if self.mode != "echo" and brain is not None:
            thought = brain.think(text) if hasattr(brain, "think") else None
            if thought is None:                       # a bare Brain, no service
                handled, done = run_command(ctx, text) if run_command else (False, "")
                if not handled:
                    done, confidence = brain.answer(text)
                    handled = bool(done)
                    if handled:
                        brain.note(text, done, "mock")
                thought = {"handled": handled, "reply": done, "source": "system" if handled else ""}
            if thought.get("handled"):
                self._remember(ctx, str(thought.get("reply", "")), str(thought.get("source", "mock")))
                return

        # 2. mock talking to itself: it may be told to keep quiet.
        if self.mode == "mock" and brain is not None:
            self._remember(ctx, "مش عارفة أرد على دي من غير الموديل. قوليلي أروح لـ echo؟",
                           "mock")
            return

        # 3. Instinct, then echo's model, then mock - and say which answered.
        self.pending = True
        self._save(ctx)
        chain = getattr(ctx.notch, "chain", None)
        if chain is not None:
            def done(outcome):
                asked_model = outcome.provider == "echo" and outcome.reply
                if asked_model and self.brain is not None and "```" not in outcome.reply:
                    self.brain.learn(text, outcome.reply, "ai")
                self.error = "" if outcome.provider != "none" else "محدش رد"
                self._remember(ctx, "\n".join(filter(None, (outcome.reply, outcome.footer()))),
                               "ai" if asked_model else outcome.provider)

            skip = ("instinct",) if self.mode == "echo" else ()
            chain.submit(text, done, say=lambda line: self._remember(ctx, line, "system"), skip=skip)
            return

        def worker():
            try:
                if not _ensure_requests():
                    raise RuntimeError("pip could not install requests")
                reply = self._request_reply(ctx)
            except Exception as exc:  # noqa: BLE001
                reply = ""
                message = str(exc).strip()
                self.error = f"{message or type(exc).__name__}"[:120]
            if reply and self.brain is not None:
                self.brain.learn(text, reply, "ai")
            self.pending = False
            self._remember(ctx, reply, "ai")

        threading.Thread(target=worker, daemon=True).start()

    # -- data for view.json ----------------------------------------------
    def state(self, ctx) -> dict:
        with self._lock:
            total = len(self.messages)
            end = max(0, total - self.scroll)
            start = max(0, end - self.VISIBLE)
            messages = list(self.messages)[start:end]
        voice = self._voice(ctx)
        listening = bool(voice and voice.listening)
        status = (voice.status if voice and voice.status else
                  "Thinking" if self.pending else
                  "Error" if self.error else "Ready")
        return {
            "messages": [{"who": "You" if m.get("role") == "user" else "Echo",
                          "accent": "accent" if m.get("role") != "user" else "muted",
                          "source": {"mock": "chip", "system": "gear"}.get(m.get("source"), "circle")
                                    if m.get("role") != "user" else "",
                          "text": str(m.get("text", "")).strip()[:600]} for m in messages],
            "status": status,
            "error": self.error,
            "mode": self.mode.capitalize(),
            "mic_fill": "accent" if listening else "card_alt",
            "mic_color": "bg" if listening else "text",
            "mic_visible": bool(voice is not None),
            "empty": "" if messages else "Start a conversation with Echo",
        }

    # -- drawing ------------------------------------------------------------
    def draw(self, ctx, canvas, box) -> bool:
        ui = UI(ctx, canvas, "chat")
        data = self.state(ctx)
        x, y, w, h = box.x, box.y, box.w, box.h
        with self._lock:
            messages = list(self.messages)
        actions = [("mode", data["mode"], "chip", "soft")]
        if messages:
            armed = self.confirm.armed("new")
            actions.append(("new", "Clear all?" if armed else "New chat", "plus",
                            "danger" if armed else "soft"))
        status = self.note.text or data["status"]
        top = ui.header(box, "chat", "Chat", status, actions)

        voice = self._voice(ctx)
        listening = bool(voice and voice.listening)
        input_y = y + h - 36
        bottom = input_y - 8
        if data["error"]:
            bottom -= 24
            ui.label(data["error"], x, bottom + 4, w - 70, 16, 9.5, ui.danger)
            ui.button("retry", x + w - 62, bottom + 1, 62, 22, "Retry", size=9.5)

        if not messages and not self.pending:
            ui.empty(x, top, w, max(60.0, bottom - top), "chat", "Ask me anything")
            if bottom - top >= 116:
                widths = [text_width(t, 9.5, True) + 18 for t in SUGGESTIONS]
                left = x + max(8.0, (w - sum(widths) - 10) / 2)
                ui.chips(left, bottom - 32, [(f"suggest:{i}", t, False)
                                             for i, t in enumerate(SUGGESTIONS)],
                         limit=w - 16)
        else:
            self._draw_bubbles(ui, messages, x, top, w, bottom)

        level = float(getattr(voice, "level", 0.0) or 0.0) if listening else 0.0
        ctx.notch.input_widget(canvas, Box(x, input_y, w - 118, 36), FIELD,
                               "Listening..." if listening else "Ask Echo...", 12)
        ui.button("mic", x + w - 112, input_y, 44, 36, icon="mic",
                  kind="primary" if listening else "soft", radius=10)
        if listening:
            canvas.ring(x + w - 90, input_y + 18, 14 + 8 * min(1.0, level * 2),
                        fade(ui.accent, 0.5), 2)
        ui.button("send", x + w - 62, input_y, 62, 36, "Send", kind="primary", radius=10)
        return True

    def _draw_bubbles(self, ui, messages, x, top, w, bottom) -> None:
        """Newest at the bottom, like any messenger; the wheel walks back."""
        canvas = ui.canvas
        canvas.clip(x, top, w, max(0.0, bottom - top))
        cursor = bottom
        if self.pending:
            cursor -= 28
            canvas.rrect(x, cursor, 54, 26, 13, ui.card_color)
            for dot in range(3):
                lift = max(0.0, 1.0 - abs(((ui.ctx.now * 3.0) % 4.0) - dot))
                canvas.circle(x + 17 + dot * 10, cursor + 13 - 3 * lift, 2.6,
                              fade(ui.muted, 0.6 + 0.4 * lift))
            cursor -= 6
        end = max(0, len(messages) - self.scroll)
        widest = w * 0.80
        for index in range(end - 1, -1, -1):
            if cursor <= top:
                break
            message = messages[index]
            mine = message.get("role") == "user"
            text = str(message.get("text", "")).strip()[:1500]
            lines = wrap(text, widest - 30, 11.5, limit=max(2, int((bottom - top - 16) // 16)))
            width = min(widest, max([text_width(line, 11.5) for line in lines] or [0]) * 1.04 + 28)
            height = 16 * len(lines) + 12
            cursor -= height
            left = x + w - width if mine else x
            ident = "" if mine else f"copy:{index}"
            fill = fade(ui.accent, 0.24) if mine else (
                ui.card_alt if ui.hot(ident) else ui.card_color)
            canvas.rrect(left, cursor, width, height, 12, fill)
            align = "right" if _rtl(text) else "left"
            for row, line in enumerate(lines):
                canvas.text(line, left + 12, cursor + 6 + row * 16, width - 24, 16, 11.5,
                            ui.text_color, align)
            if ident and cursor >= top:
                ui.hit(ident, left, cursor, width, height)
                if ui.hot(ident):
                    ui.icon("copy", left + width + 14, cursor + height / 2, 13, ui.muted)
            cursor -= 6
        canvas.unclip()
        if self.scroll:
            ui.button("latest", x + w / 2 - 46, bottom - 20, 92, 20, "Newest \u2193",
                      kind="primary", size=9)

    def height(self, ctx, width: float) -> float:
        return 290 if (self.messages or self.pending) else 240

    # -- scrolling ---------------------------------------------------------
    def wheel(self, ctx, direction: int) -> bool:
        """Older messages are up: the wheel scrolls the conversation."""
        with self._lock:
            total = len(self.messages)
        furthest = max(0, total - self.VISIBLE)
        before = self.scroll
        self.scroll = max(0, min(furthest, self.scroll + (1 if direction > 0 else -1)))
        return True if (self.scroll != before or furthest) else False

    def retry(self, ctx) -> None:
        """Ask the last question again after a failure."""
        with self._lock:
            if self.pending or not self.messages or self.messages[-1].get("role") != "user":
                self.error = ""
                return
            text = str(self.messages.pop().get("text", ""))
        self.send(ctx, text)

    # -- voice -------------------------------------------------------------
    @staticmethod
    def _voice(ctx):
        """The voice skill, if it is installed and on. It owns the microphone."""
        return ctx.skill("voice")

    def toggle_voice(self, ctx) -> None:
        voice = self._voice(ctx)
        if voice is None:
            self.error = "The voice skill is off, so there is no microphone."
            return
        if voice.listening:
            voice.stop()
            return
        ctx.notch.pinned = True
        ctx.notch.set_open(True)
        voice.start()

    def tick(self, ctx, dt: float) -> None:
        voice = self._voice(ctx)
        if voice is None:
            return
        if voice.listening and voice.partial and voice.partial != self._last_partial:
            self._last_partial = voice.partial
            ctx.notch.set_field_text("input:chat.say", voice.partial)
            ctx.notch.begin_typing("input:chat.say")
        heard = voice.take_final()
        if heard:
            self._last_partial = ""
            ctx.notch.set_field_text("input:chat.say", "")
            self.scroll = 0                  # the new exchange is what you want to see
            self.send(ctx, heard)

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("chat.")
        if ident != "new":
            self.confirm.reset()
        if ident == "new":
            if self.confirm.press("new"):
                with self._lock:
                    self.messages = []
                    self.scroll = 0
                self.error = ""
                self._save(ctx)
            return True
        if ident == "latest":
            self.scroll = 0
            return True
        if ident == "retry":
            self.retry(ctx)
            return True
        if ident.startswith("suggest:"):
            index = int(ident.split(":", 1)[1])
            if 0 <= index < len(SUGGESTIONS):
                self.send(ctx, SUGGESTIONS[index])
            return True
        if ident.startswith("copy:"):
            index = int(ident.split(":", 1)[1])
            with self._lock:
                text = str(self.messages[index].get("text", "")) if 0 <= index < len(
                    self.messages) else ""
            if text and apps._set_clipboard(text):
                self.note.say("Copied")
            return True
        if ident == "mode":
            order = ("auto", "mock", "echo")
            self.mode = order[(order.index(self.mode) + 1) % len(order)] if self.mode in order \
                else "auto"
            return True
        if ident == "mic":
            self.toggle_voice(ctx)
            return True
        if ident in ("send", "say"):
            value = ctx.notch.field_text("input:chat.say", "").strip()
            if value:
                ctx.notch.set_field_text("input:chat.say", "")
                self.scroll = 0
                self.send(ctx, value)
            return True
        return False


def _rtl(text: str) -> bool:
    """Arabic and Hebrew read from the right."""
    for ch in text:
        if "\u0590" <= ch <= "\u08ff" or "\ufb1d" <= ch <= "\ufefc":
            return True
        if ch.isalpha():
            return False
    return False
