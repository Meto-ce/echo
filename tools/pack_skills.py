"""Pack every skill as <id>-<version>.zip for the release.

echo updates each skill from its own zip in the app's releases: the skill
manager asks the release feed for `<id>-<version>.zip`, so those files have to
exist as release assets. `python/echo/skillstore.py` does the packing.

    py tools/pack_skills.py              write dist/skills/*.zip
    py tools/pack_skills.py --list       say what it would write
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import skillstore  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Pack the skills for a release.")
    parser.add_argument("--out", default=str(ROOT / "dist" / "skills"))
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)

    out = Path(args.out)
    folders = sorted(path for path in (ROOT / "skills").iterdir()
                     if path.is_dir() and (path / skillstore.MANIFEST).is_file())
    if not folders:
        print("no skills found")
        return 1
    for folder in folders:
        if args.list:
            import json
            manifest = json.loads((folder / skillstore.MANIFEST).read_text(encoding="utf-8"))
            print(f"{manifest.get('id') or folder.name}-{manifest.get('version') or '0.0.0'}.zip")
            continue
        print(skillstore.export_package(folder, out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
