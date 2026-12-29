"""A song's name, resolved on YouTube Music without opening anything.

This is how a step checks whether the track it is about to play is the one he
meant, instead of guessing from the search order.
"""
from __future__ import annotations


def find(ctx, guard, name):
    """Look a track up and report what it found, or why it could not."""
    from echo import music
    wanted = " ".join(str(name or "").split())
    if not wanted:
        return {"ok": False, "out": "الخطوة دي من غير اسم أغنية"}
    if not music.meaningful(wanted):
        return {"ok": False, "out": music.ASK}
    if not music.available():
        return {"ok": False, "have_library": False,
                "out": "مكتبة ytmusicapi مش موجودة — سطّبها بـ {\"op\": \"pip\", "
                       "\"package\": \"ytmusicapi\"}"}
    try:
        track = music.resolve(wanted)
    except Exception as exc:                               # noqa: BLE001 - report, never raise
        return {"ok": False, "have_library": True,
                "out": f"البحث وقع: {type(exc).__name__}: {exc}"}
    if not track:
        return {"ok": False, "have_library": True, "out": f"ملقيتش «{wanted}»"}
    artist = f" — {track['artist']}" if track.get("artist") else ""
    return {"ok": True, "have_library": True,
            "out": f"{track['title']}{artist}\n{track.get('url', '')}", "track": track}
