"""The login window: Instinct's own page, in a small window inside echo.

    python instinct_login.py <session-out> <status-file> <profile-folder>

The session cookie belongs to api.instinct.com while the login page lives on
app.instinct.com, and a WebView2 window only reports the cookies of the address
it is showing. So a second, hidden window sits on the API's address and reads
the cookie from the shared browser profile. A cookie is accepted only after the
API agrees it is signed in, then it is written encrypted and both windows close.

Status words, one per file write: installing, open, done, closed, timeout,
no-webview, no-runtime, no-cookie, error:<text>
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import instinct_api as api          # noqa: E402
import instinct_store as store      # noqa: E402

URL = "https://app.instinct.com/login"
PROBE = "https://api.instinct.com/"
TITLE = "Instinct — تسجيل الدخول"
LIMIT = 15 * 60


def cookie_pairs(jar) -> list:
    """(name, value) out of whatever get_cookies() returned.

    pywebview gives a list of http.cookies.SimpleCookie (a dict of name ->
    Morsel); other versions gave dicts or objects. All three are read.
    """
    pairs = []
    for item in jar or []:
        if hasattr(item, "name") and hasattr(item, "value"):
            pairs.append((str(item.name), str(item.value or "")))
        elif isinstance(item, dict) and "name" in item and "value" in item:
            pairs.append((str(item["name"]), str(item["value"] or "")))
        elif isinstance(item, dict):
            for name, morsel in item.items():
                pairs.append((str(name), str(getattr(morsel, "value", morsel) or "")))
    return pairs


def signed_in(cookie: str, gated: str) -> bool:
    """False only when the API says this cookie is not a session."""
    try:
        api.Client(cookie, gated).whoami()
    except api.ApiError as exc:
        return exc.code != "expired"
    except Exception:                        # noqa: BLE001 - let echo check it
        return True
    return True


def main(argv) -> int:
    session, status, profile = Path(argv[1]), Path(argv[2]), Path(argv[3])

    def say(word: str) -> None:
        try:
            store.atomic_write(status, word.encode("utf-8"))
        except OSError:
            pass

    say("installing")
    if not api.ensure("webview", "pywebview"):
        say("no-webview")
        return 2
    api.ensure("curl_cffi")
    import webview

    try:
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False   # sign-in popups stay here
    except Exception:                        # noqa: BLE001 - an older pywebview
        pass
    try:
        window = webview.create_window(TITLE, URL, width=460, height=760, min_size=(360, 560))
        probe = webview.create_window("echo", PROBE, hidden=True)
    except Exception:                        # noqa: BLE001
        say("no-runtime")
        return 3

    finished = threading.Event()
    result = {"word": "closed"}

    def close_all() -> None:
        finished.set()
        for target in (probe, window):
            try:
                target.destroy()
            except Exception:                # noqa: BLE001 - already gone
                pass

    def window_closed() -> None:
        # Without this the hidden window would keep the process alive.
        finished.set()
        try:
            probe.destroy()
        except Exception:                    # noqa: BLE001
            pass

    window.events.closed += window_closed

    def watch() -> None:
        if str(getattr(webview, "renderer", "edgechromium")) != "edgechromium":
            result["word"] = "no-runtime"    # the old engine cannot report cookies
            close_all()
            return
        say("open")
        deadline = time.monotonic() + LIMIT
        rejected = set()
        probe_read = False
        blind_after = time.monotonic() + 90      # the hidden window has this long to load
        while time.monotonic() < deadline and not finished.is_set():
            found = {}
            for target in (probe, window):
                try:
                    pairs = cookie_pairs(target.get_cookies())
                    probe_read = probe_read or target is probe
                except Exception:            # noqa: BLE001 - not loaded yet
                    continue
                for name, value in pairs:
                    if value:
                        found.setdefault(name, value)
            if not probe_read and time.monotonic() > blind_after:
                result["word"] = "no-cookie"
                break
            cookie = found.get(api.COOKIE, "")
            gated = found.get(api.GATED, "")
            if cookie and cookie not in rejected:
                if signed_in(cookie, gated):
                    store.write_session(session, cookie, gated)
                    result["word"] = "done"
                    break
                rejected.add(cookie)         # a visitor cookie: wait for the real one
            finished.wait(1.0)
        else:
            if not finished.is_set():
                result["word"] = "timeout"
        close_all()

    try:
        profile.mkdir(parents=True, exist_ok=True)
        webview.start(watch, gui="edgechromium", private_mode=False, storage_path=str(profile))
    except Exception:                        # noqa: BLE001
        say("no-runtime")
        return 3
    say("done" if session.exists() else result["word"])
    return 0


if __name__ == "__main__":
    try:
        code = main(sys.argv)
    except Exception as exc:                 # noqa: BLE001 - echo reads the status file
        try:
            Path(sys.argv[2]).write_text(f"error:{type(exc).__name__}: {exc}"[:200], encoding="utf-8")
        except OSError:
            pass
        code = 4
    raise SystemExit(code)
