"""Offline Commander construction checks for CricketArena's 100-card format."""
import hashlib
import json
from collections import Counter
from pathlib import Path

_SOURCE = Path(__file__)
_POOL_BYTES = (_SOURCE.parent / "rules" / "pool.json").read_bytes()
RULES_ID = "edh-" + hashlib.sha256(
    _SOURCE.read_bytes().replace(b"\r\n", b"\n") + _POOL_BYTES
).hexdigest()
_POOL = json.loads(_POOL_BYTES)
del _POOL_BYTES


def _lookup(name):
    if name in _POOL["banned"]:
        raise ValueError(f"banned in Commander: {name}")
    if name in _POOL["unavailable"]:
        raise ValueError(f"no playable SA-engine script: {name}")
    if name not in _POOL["cards"]:
        raise ValueError(f"unknown or not Commander legal: {name}")
    return _POOL["cards"][name]


def _pair(names, cards):
    for a, b in (names, names[::-1]):
        left, right = cards[a], cards[b]
        if not left.get("leader"):
            continue
        if left.get("choose") and right.get("background"):
            return True
        if not right.get("leader"):
            continue
        if left.get("doctor") and right.get("companion"):
            return True
        if left.get("with") == b and right.get("with") == a:
            return True
        if "partner" in left and left["partner"] == right.get("partner"):
            return True
    return False


def validate_deck(deck):
    """Raise ValueError if the entry cannot be built from the frozen pool."""
    if not isinstance(deck, dict) or set(deck) != {"commanders", "main"}:
        raise ValueError("invalid deck fields")
    names, main = deck["commanders"], deck["main"]
    if not isinstance(names, list) or not 1 <= len(names) <= 2:
        raise ValueError("expected 1-2 commanders")
    if not isinstance(main, dict) or any(type(n) is not int or n <= 0 for n in main.values()):
        raise ValueError("invalid card counts")
    if any(not isinstance(n, str) or not n.strip() for n in [*names, *main]):
        raise ValueError("expected card names")
    if len(set(names)) != len(names):
        raise ValueError("repeated commander")
    if len(names) + sum(main.values()) != 100:
        raise ValueError("expected 100 cards including commanders")

    counts = Counter(main)
    counts.update(names)
    cards = {name: _lookup(name) for name in counts}
    leaders = [cards[n] for n in names]
    if len(names) == 1 and not leaders[0].get("leader"):
        raise ValueError(f"ineligible commander: {names[0]}")
    if len(names) == 2 and not _pair(names, cards):
        raise ValueError(f"incompatible commanders: {names}")

    identity = set().union(*(c["id"] for c in leaders))
    choices = sum(c.get("choice", False) for c in leaders)
    rule = leaders[0].get("rule")
    extra = set()
    for name, count in counts.items():
        card = cards[name]
        limit = card.get("max", 1)
        if count > limit:
            raise ValueError(f"copy limit {limit} exceeded: {name}")
        missing = set(card["id"]) - identity
        if not missing:
            continue
        allowed = card.get("exceptions", ())
        if rule and ("basic" in allowed or (rule in allowed and rule != "spell")):
            continue
        # Pre-game color choices apply to the whole deck, never independently per card.
        extra.update(missing)
        if len(extra) > choices and not (rule == "spell" and "spell" in allowed and len(extra) == 1):
            raise ValueError(f"outside commander color identity: {name}")

