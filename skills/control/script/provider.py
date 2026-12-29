"""Who has been answering: the chain's order and its last few questions."""
from __future__ import annotations


def status(ctx, guard):
    """The provider order, and for each recent question who answered and why."""
    chain = getattr(getattr(ctx, "notch", None), "chain", None)
    if chain is None:
        return {"ok": False, "out": "سلسلة المزودين مش متاحة"}
    return {"ok": True, "out": chain.status()}
