"""Build the local coaching-library index.

    python tools/build_index.py

Validates every unit in library/ and indexes the approved ones into
library/.index/index.json. Re-run it after approving or editing a unit
(the app also rebuilds it on start when a unit changed, and the Library tab
has a Rebuild button).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from coach.config import load_config  # noqa: E402
from coach.library import build_index  # noqa: E402


def main() -> int:
    report = build_index(load_config())
    print(f"Indexed {report['indexed']} approved unit(s) -> {report['path']}")
    print(f"Not retrievable: {report['draft']} draft, {report['retired']} retired")
    if report["invalid"]:
        print(f"\n{len(report['invalid'])} unit(s) need fixing (skipped):")
        for u in report["invalid"]:
            print(f"  {u['path']} ({u['id']}): " + "; ".join(u["errors"]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
