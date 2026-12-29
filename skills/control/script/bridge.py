"""echo's own commands, pressed from a capability.

A capability that is really one of echo's buttons goes through the router, the
same way a click does, so there is one implementation and one log. The tier is
the command's own tier when the catalogue knows it, and confirm when it does
not.
"""
from __future__ import annotations


def _router(ctx):
    return getattr(getattr(ctx, "notch", None), "commands", None)


def command(ctx, guard, ident, text=""):
    """Run one command from echo's catalogue by its id."""
    wanted = str(ident or "").strip()
    if not wanted:
        return {"ok": False, "out": "الخطوة دي من غير command"}
    router = _router(ctx)
    if router is None:
        return {"ok": False, "out": "قايمة الأوامر مش متاحة"}
    ran = router.invoke(wanted, str(text or ""))
    return {"ok": ran, "out": f"{wanted} {'اتنفذ' if ran else 'مش في قايمة الأوامر'}"}


def command_tier(ctx, guard, ident, text=""):
    """The tier of the command behind a capability, confirm when unknown."""
    try:
        from echo.commands import CATALOGUE
    except Exception:                                      # noqa: BLE001 - no router, no catalogue
        return "confirm"
    wanted = str(ident or "").strip()
    found = next((item for item in CATALOGUE if item.ident == wanted), None)
    return found.tier if found is not None else "confirm"
