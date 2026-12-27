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

try:
    from echo.canvas import fade
    from echo.view import Box
except Exception:  # pragma: no cover - only outside echo
    fade = None
    Box = None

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
    VISIBLE = 4                 # messages on screen at once
    def __init__(self, ctx) -> None:
        self.messages = []
        self.pending = False
        self.error = ""
        self.scroll = 0
        self._last_partial = ""
        self.brain = getattr(ctx.notch, "mock", None)
        if self.brain is None and Brain is not None:
            self.brain = Brain(ctx.notch.data_dir / "mock")
        self.mode = "auto"                 # auto | mock | echo
        if hasattr(self.brain, "ask_echo"):
            self.brain.ask_echo = lambda text: self._ask_model(ctx, text)
        self._lock = threading.Lock()
        self._load(ctx)

    # -- storage ---------------------------------------------------------
    # -- storage ---------------------------------------------------------
    HISTORY_LIMIT = 4000        # lines kept in the long-term history

    def _history_path(self, ctx):
        return ctx.notch.data_dir / "chat-history.jsonl"

    def _archive(self, ctx, role: str, text: str) -> None:
        """Keep every message, not just the 40 on screen, so /find can look back."""
        body = str(text or "").strip()
        if not body:
            return
        path = self._history_path(ctx)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"ts": time.time(), "role": role, "text": body},
                                        ensure_ascii=False) + "\n")
        except OSError:
            return
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            if len(lines) > self.HISTORY_LIMIT:
                path.write_text("\n".join(lines[-(self.HISTORY_LIMIT // 2):]) + "\n",
                                encoding="utf-8")
        except OSError:
            pass

    def find(self, ctx, query: str) -> str:
        """What was said about something, oldest first, four at most, one line."""
        needle = str(query or "").strip().lower()
        if not needle:
            return ""
        try:
            lines = self._history_path(ctx).read_text(encoding="utf-8").splitlines()
        except OSError:
            return ""
        hits = []
        for line in reversed(lines):
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            text = str(item.get("text", ""))
            if needle not in text.lower():
                continue
            try:
                stamp = time.strftime("%d/%m %H:%M", time.localtime(float(item.get("ts", 0))))
            except (TypeError, ValueError, OSError):
                stamp = ""
            who = "أنا" if item.get("role") == "user" else "echo"
            hits.append(f"{stamp} · {who}: {' '.join(text.split())[:90]}")
            if len(hits) == 4:
                break
        # One line: the chat bubble wraps it, and a text op never gets a newline.
        return " | ".join(reversed(hits))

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
        if reply:
            self._archive(ctx, "assistant", reply)
        with self._lock:
            if reply:
                self.messages.append({"role": "assistant", "text": reply, "source": source})
                self.messages = self.messages[-40:]
            self.pending = False
        self._save(ctx)
        self._speak(ctx, reply)

    def _speak(self, ctx, reply: str) -> None:
        """Hand the answer to the voice skill, off the drawing thread."""
        if not str(reply or "").strip():
            return
        get_skill = getattr(ctx, "skill", None)
        if get_skill is None:
            return
        voice = get_skill("voice")
        if voice is None or not hasattr(voice, "say"):
            return

        def worker():
            try:
                voice.say(ctx, reply)
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=worker, daemon=True).start()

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

    HELP = ("/search كلام — يدوّر في الويب | /find كلام — يدوّر في الشات | "
            "/دور كلام — زي /find | /clear — يفضّي الشات (الكلام القديم بيفضل محفوظ) | "
            "/help — الأوامر دي")
    FIND_PREFIXES = ("/find ", "/دور ")
    SEARCH_PREFIXES = ("/search ", "/بحث ")

    def _commands(self, ctx, text: str) -> bool:
        """/help and /clear: the two that are about the chat itself."""
        lowered = text.strip().lower()
        if lowered in ("/help", "/مساعدة", "/اوامر", "/أوامر"):
            self._remember(ctx, self.HELP, "help")
            return True
        if lowered in ("/clear", "/مسح"):
            with self._lock:
                self.messages = []
            self._save(ctx)
            self._remember(ctx, "الشات اتفضى. اللي اتقال قبل كده لسه محفوظ، دوّر عليه بـ /find.",
                          "help")
            return True
        return False

    def _find(self, ctx, text: str) -> bool:
        """`/find something` looks back through everything that was said."""
        lowered = text.lower()
        for prefix in self.FIND_PREFIXES:
            if lowered.startswith(prefix):
                query = text[len(prefix):].strip()
                if not query:
                    self._remember(ctx, "اكتب اللي بتدوّر عليه بعد /find.", "history")
                    return True
                found = self.find(ctx, query)
                self._remember(ctx, found or f"مفيش حاجة في الشات عن «{query}».", "history")
                return True
        return False

    def _search(self, ctx, text: str) -> bool:
        """`/search something` hands the words to the search skill and shows it."""
        lowered = text.lower()
        for prefix in self.SEARCH_PREFIXES:
            if lowered.startswith(prefix):
                query = text[len(prefix):].strip()
                search = ctx.skill("search")
                if search is None:
                    self.error = "The search skill is off."
                    return True
                ctx.open_skill("search")
                ctx.notch.pinned = True
                ctx.notch.set_open(True)
                search.start(ctx, query)
                return True
        return False

    def send(self, ctx, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        if self._commands(ctx, text):
            return
        if self._find(ctx, text):
            return
        if self._search(ctx, text):
            return
        self._archive(ctx, "user", text)
        with self._lock:
            self.messages.append({"role": "user", "text": text})
            self.messages = self.messages[-40:]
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

        # 3. Ask the model, and keep what it says.
        self.pending = True
        self._save(ctx)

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

    # -- scrolling ---------------------------------------------------------
    def wheel(self, ctx, direction: int) -> bool:
        """Older messages are up: the wheel scrolls the conversation."""
        with self._lock:
            total = len(self.messages)
        furthest = max(0, total - self.VISIBLE)
        before = self.scroll
        self.scroll = max(0, min(furthest, self.scroll + (1 if direction > 0 else -1)))
        return True if (self.scroll != before or furthest) else False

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
                self.send(ctx, value)
            return True
        return False
