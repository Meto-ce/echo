"""mock: echo's own memory, reading and doing."""
from .brain import Brain
from .commands import run as run_command

__all__ = ["Brain", "run_command"]
