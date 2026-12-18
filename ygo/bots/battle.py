"""Prefer attacks and normal summons; skip optional chains/effects. Uses protocol v1 SDK."""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if (_HERE / "sdk.py").is_file():
    sys.path.insert(0, str(_HERE))
else:
    sys.path.insert(0, str(_HERE.parent / "starter" / "bot"))
import sdk


PRIORITY = ("attack", "summon", "battle", "finish", "pass", "no", "end", "cancel")


def decide(p: sdk.Prompt) -> dict:
    if p.msg in sdk.DISCRETE_PROMPTS:
        def _rank(i: int) -> tuple[int, bool, int]:
            opt = p.options[i]
            kind = opt.get("kind", "")
            r = PRIORITY.index(kind) if kind in PRIORITY else len(PRIORITY)
            return (r, not opt.get("direct", False), i)

        return sdk.pick(min(range(len(p.options)), key=_rank))
    if p.msg == "select_unselect_card":
        if p.prompt.get("finishable"):
            return sdk.finish()
        if p.prompt.get("cancelable"):
            return sdk.cancel()
        return sdk.pick(0)
    return p.default_reply()


if __name__ == "__main__":
    sdk.run(decide)
