"""Local time, no AI needed."""
from datetime import datetime

NAME = "clock"
DESCRIPTION = "Current local time and date"
ARGS = {}


def run(context, **_) -> str:
    now = datetime.now()
    return now.strftime("%H:%M - %A %d %B")
