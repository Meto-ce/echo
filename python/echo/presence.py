"""Where and how the notch should appear.

The host only reports facts (is something full screen, which program is it) and
obeys the answer. Every decision is made here, so it can be tested without
Windows.
"""
from __future__ import annotations

GAME_FOLDERS = (
    "\\steamapps\\common\\", "\\epic games\\", "\\riot games\\", "\\xboxgames\\",
    "\\gog galaxy\\games\\", "\\gog games\\", "\\ubisoft game launcher\\games\\",
    "\\ea games\\", "\\origin games\\", "\\rockstar games\\", "\\hoyoplay\\games\\",
)
# Launchers and tools that live in those folders but are not games.
NOT_GAMES = ("epicgameslauncher.exe", "wallpaper32.exe", "wallpaper64.exe")


def exe_name(path: str) -> str:
    return path.replace("/", "\\").rsplit("\\", 1)[-1].lower()


def is_game(full: str, process: str, extra=()) -> bool:
    """``full`` is the host's report: none, window, d3d or present."""
    if full == "d3d":
        return True
    if full != "window" or not process:
        return False
    name = exe_name(process)
    if name in {str(item).lower() for item in extra}:
        return True
    lowered = process.replace("/", "\\").lower()
    return name not in NOT_GAMES and any(folder in lowered for folder in GAME_FOLDERS)


def decide(settings, env: dict, busy: bool = False) -> dict:
    """``busy``: the user has the settings window open, so never hide it."""
    full = str(env.get("full", "none"))
    mode = settings.get("game_mode", "auto")
    game = mode == "on" or (mode == "auto" and is_game(
        full, str(env.get("process", "")), settings.get("game_apps", [])))

    action = "show"
    if game:
        action = settings.get("game_action", "hide")
    elif full != "none":
        action = settings.get("fullscreen_mode", "edge")
        if full == "present" and action != "show":
            action = "hide"          # nothing may pop up over a presentation
    if busy or env.get("forced"):          # settings open, or the user asked to see it
        action = "show"
    revealed = action == "edge" and bool(env.get("revealed"))

    return {
        "game": game,
        "hide": action in ("hide", "edge") and not revealed,
        "reveal": action == "edge",
        "mini": action == "mini",
        "through": action == "mini",
    }
