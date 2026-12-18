"""Always pick the first legal option / fallback reply. Uses protocol v1 SDK."""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if (_HERE / "sdk.py").is_file():
    sys.path.insert(0, str(_HERE))
else:
    sys.path.insert(0, str(_HERE.parent / "starter" / "bot"))
import sdk


def decide(p: sdk.Prompt) -> dict:
    return p.default_reply()


if __name__ == "__main__":
    sdk.run(decide)
