"""Writes a note into data/notes/ and returns the file name."""
from datetime import datetime

NAME = "create_note"
DESCRIPTION = "Save a note to data/notes"
ARGS = {"text": "str"}


def run(context, text: str = "", **_) -> str:
    if not text.strip():
        return "النوت فاضية."
    folder = context.data_dir() / "notes"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    path = folder / f"{stamp}.md"
    path.write_text(text.strip() + "\n", encoding="utf-8")
    return f"حفظت النوت: {path.name}"
