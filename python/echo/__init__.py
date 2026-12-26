"""Echo Notch - the Python half.

The C++ host owns the window and the pixels; everything else lives here:
state, layout, skills, settings and the media/system readers.
"""

from pathlib import Path

_version_file = Path(__file__).resolve().parent.parent.parent / "VERSION"
__version__ = _version_file.read_text(encoding="utf-8").strip() if _version_file.is_file() else "2.9.0"
