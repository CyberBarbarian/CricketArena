"""Example strategy for simple creature decks. Edit decide() to play your way."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk


def decide(p: sdk.Prompt):
    d = p.decision
    if p.kind == "mulligan":
        return sdk.mulligan(True, d["hand"][:d["bottom"]])

    if p.kind == "priority":
        lands = p.actions("playLand")
        if lands:
            return lands[0]
        spells = p.actions("cast")
        if spells:
            commanders = {c["id"] for c in p.me["command"]}
            return next((s for s in spells if s["card"] in commanders), spells[0])
        return {"kind": "pass"}

    if p.kind == "declareAttackers":
        life = {s["id"]: s["life"] for s in p.view["seats"] if not s["lost"]}
        pairs = []
        for a in d["candidates"]:
            defenders = d["defenders"] if p.attacks is None else [t for c, t in p.attacks if c == a]
            enemies = [t for t in defenders if t.get("player") in life and t["player"] != p.seat]
            if enemies:
                pairs.append((a, min(enemies, key=lambda t: life[t["player"]])))
        return sdk.attack(pairs)

    if p.kind == "declareBlockers":
        field = {c["id"]: c for c in p.view["battlefield"]}
        remaining = list(d["attackers"])
        pairs = []
        for b in d["candidates"]:
            for a in remaining:
                if p.blocks is not None and [b, a] not in p.blocks:
                    continue
                # Keep attackers for the crack-back unless facing lethal.
                power = field[a]["power"] or 0
                if power < (field[b]["toughness"] or 0) - field[b]["damage"] or power >= p.me["life"]:
                    pairs.append((b, a))
                    remaining.remove(a)
                    break
        return sdk.block(pairs)

    if p.kind in ("pickCards", "pickTargets", "pickOptions"):
        if p.purpose == "commandZone" and p.kind == "pickOptions":
            for i, opt in enumerate(p.options):
                if opt["kind"] == "yes" or (opt["kind"] == "destination" and opt["value"]["zone"] == "command"):
                    return p.pick([i])
        if p.kind == "pickTargets" and p.purpose == "triggerTargets" and d["min"] <= 1 <= d["max"]:
            enemies = {c["id"] for c in p.view["battlefield"] if c["controller"] != p.seat}
            for i, target in enumerate(p.options):
                if target.get("object") in enemies:
                    return p.pick([i])
        if p.kind == "pickCards" and p.purpose == "search" and p.options:
            count = min(len(p.options), d["max"], max(d["min"], 1))
            return p.pick(range(count))
        return p.pick(range(d["min"]))
    if p.kind == "pickNumber":
        return sdk.number(d["min"])
    if p.kind == "arrange":
        return sdk.arrange([d["cards"]] + [[] for _ in d["piles"][1:]])
    if p.kind == "allocate":
        return sdk.allocate(d["suggested"])
    if p.kind == "nameCard":
        return sdk.name_card("Plains")
    raise ValueError(f"Unexpected decision {p.kind}")


if __name__ == "__main__":
    sdk.run(decide)
