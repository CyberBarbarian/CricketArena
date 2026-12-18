"""Thin CLI/API wrapper over `ygo/judge.py` preserving legacy `duel.py` entry points."""
from __future__ import annotations

from pathlib import Path
import sys

YGO_DIR = Path(__file__).resolve().parent
if str(YGO_DIR) not in sys.path:
    sys.path.insert(0, str(YGO_DIR))

from judge import main, play_duel, run_duel  # noqa: E402, F401


if __name__ == "__main__":
    raise SystemExit(main())
