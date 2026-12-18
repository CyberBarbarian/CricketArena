"""Sample uniformly across legal choices using deterministic local RNG. Uses protocol v1 SDK."""
from __future__ import annotations

import random
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if (_HERE / "sdk.py").is_file():
    sys.path.insert(0, str(_HERE))
else:
    sys.path.insert(0, str(_HERE.parent / "starter" / "bot"))
import sdk


_RNG = random.Random(0)


def decide(p: sdk.Prompt) -> dict:
    msg = p.msg
    pr = p.prompt
    if msg in sdk.DISCRETE_PROMPTS:
        return sdk.pick(_RNG.randrange(len(p.options)))
    if msg == "select_card":
        if pr.get("cancelable") and _RNG.random() < 0.25:
            return sdk.cancel()
        low, high = int(pr["min"]), min(int(pr["max"]), len(p.pool))
        k = _RNG.randint(low, high)
        return sdk.pick_indices(_RNG.sample(range(len(p.pool)), k))
    if msg == "select_tribute":
        if pr.get("cancelable") and _RNG.random() < 0.25:
            return sdk.cancel()
        order = list(range(len(p.pool)))
        _RNG.shuffle(order)
        return sdk.pick_indices(sdk.solve_tribute(pr, prefer=order))
    if msg == "select_sum":
        order = list(range(len(p.pool)))
        _RNG.shuffle(order)
        return sdk.pick_indices(sdk.solve_sum(pr, prefer=order))
    if msg == "select_unselect_card":
        total = len(pr.get("select_pool", [])) + len(pr.get("unselect_pool", []))
        choices: list[dict] = [sdk.pick(i) for i in range(total)]
        if pr.get("finishable"):
            choices.append(sdk.finish())
        elif pr.get("cancelable"):
            choices.append(sdk.cancel())
        return _RNG.choice(choices)
    if msg in ("select_place", "select_disfield"):
        if int(pr["count"]) == 0 and _RNG.random() < 0.25:
            return sdk.cancel()
        zones = list(pr.get("selectable_zones", []))
        _RNG.shuffle(zones)
        return sdk.pick_zones(sdk.solve_zones(pr, prefer=zones))
    if msg == "select_counter":
        order = list(range(len(p.pool)))
        _RNG.shuffle(order)
        return sdk.pick_counters(sdk.solve_counters(pr, prefer=order))
    if msg == "sort_card":
        order = list(range(len(p.pool)))
        _RNG.shuffle(order)
        return sdk.sort_order(order)
    if msg in ("announce_race", "announce_attrib"):
        bits = _RNG.sample(pr["available_bits"], int(pr["count"]))
        return sdk.declare_mask(sum(bits))
    if msg == "announce_card":
        return sdk.declare_card(_RNG.choice(pr["declarable_codes"]))
    return p.default_reply()


if __name__ == "__main__":
    sdk.run(decide)
