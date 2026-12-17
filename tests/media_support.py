"""Shared helpers for the media tests.

The bar ladder reads the machine: first the playing app's peak meter, then a loopback capture
device, and only then the clock animation. A build runner has no audio device at all, and a
developer's machine has levels that depend on whatever happens to be playing, so a test that
hopes for levels from the first two tiers fails for reasons that have nothing to do with the
code it is testing. These tests therefore drive the meter through the tier that always works.
"""
from __future__ import annotations


def clock_only(widget) -> None:
    """Make this island's meter deterministic: the clock tier, and nothing that reads the machine.

    Call it straight after the island is built and before any media arrives, so the meter
    starts on the tier we chose rather than on whatever the ladder finds first.
    """
    widget.meter.tiers = (widget.meter._run_clock,)
