"""CricketArena v1. Helpers return raw engine actions. No strategy lives here."""
import json
import sys


class Prompt:
    def __init__(self, request):
        if request["protocol"] != 1:
            raise ValueError("Unsupported protocol")
        self.seat = request["seat"]
        self.view = request["view"]
        self.decision = request["decision"]
        self.kind = self.decision["kind"]
        self.purpose = self.decision.get("purpose")
        self.options = request["options"] if self.kind == "priority" else self.decision.get("options", [])
        self.attacks = request.get("attacks")
        self.blocks = request.get("blocks")

    @property
    def me(self):
        return next(s for s in self.view["seats"] if s["id"] == self.seat)

    def actions(self, kind):
        """Listed priority actions of one kind, including their choices."""
        return [a for a in self.options if a["kind"] == kind] if self.kind == "priority" else []

    def pick(self, indices):
        """Use zero-based positions for all three pick prompts."""
        indices = list(indices)
        if not self.decision["min"] <= len(indices) <= self.decision["max"]:
            raise ValueError("Wrong number of picks")
        if any(i < 0 or i >= len(self.options) for i in indices):
            raise IndexError("Pick outside option list")
        if self.kind == "pickOptions":
            return {"kind": self.kind, "picks": indices}
        field = {"pickCards": "cards", "pickTargets": "targets"}[self.kind]
        return {"kind": self.kind, field: [self.options[i] for i in indices]}


def _norm_keyword(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def keyword_names(card) -> set[str]:
    """Extract normalized keyword variant names from a CardView dict.

    SA-engine serializes unit keywords as PascalCase strings (e.g. "FirstStrike")
    and parameterized keywords as externally-tagged dicts (e.g. {"Protection": "W"}).
    """
    names: set[str] = set()
    if not isinstance(card, dict):
        return names
    for kw in card.get("keywords") or ():
        if isinstance(kw, str):
            if kw:
                names.add(kw)
        elif isinstance(kw, dict):
            for key in kw:
                if isinstance(key, str) and key:
                    names.add(key)
    return names


def has_keyword(card, name: str) -> bool:
    """Case/space/underscore-insensitive keyword check against a CardView."""
    if not isinstance(name, str):
        return False
    target = _norm_keyword(name)
    if not target:
        return False
    return any(_norm_keyword(k) == target for k in keyword_names(card))


def card_map(view) -> dict[int, dict]:
    """Index all visible CardView dicts in a GameView by object id."""
    cards: dict[int, dict] = {}
    if not isinstance(view, dict):
        return cards

    def _add(item):
        if isinstance(item, dict) and "id" in item:
            cards[item["id"]] = item

    for seat in view.get("seats") or ():
        if not isinstance(seat, dict):
            continue
        for zone in ("hand", "command", "graveyard", "exile", "knownHand"):
            for item in seat.get(zone) or ():
                _add(item)
        for entry in seat.get("knownLibrary") or ():
            if isinstance(entry, (list, tuple)) and len(entry) == 2:
                _add(entry[1])
            else:
                _add(entry)
        _add(seat.get("libraryTop"))

    for item in view.get("stack") or ():
        if isinstance(item, dict):
            _add(item.get("source"))

    for item in view.get("battlefield") or ():
        _add(item)

    return cards


def action_targets(action) -> list[dict]:
    """Flatten 2D choices["targets"] from a priority action into a list of Target dicts."""
    if not isinstance(action, dict):
        return []
    choices = action.get("choices")
    if not isinstance(choices, dict):
        return []
    raw = choices.get("targets")
    if not isinstance(raw, list):
        return []
    targets: list[dict] = []
    for group in raw:
        if isinstance(group, list):
            for target in group:
                if isinstance(target, dict):
                    targets.append(target)
        elif isinstance(group, dict):
            targets.append(group)
    return targets


def mulligan(keep, bottom=()):
    return {"kind": "mulligan", "keep": keep, "bottom": list(bottom)}


def exile_hand_card(card):
    return {"kind": "mulliganExile", "card": card}


def attack(pairs):
    return {"kind": "declareAttackers", "attackers": [[a, defender] for a, defender in pairs]}


def block(pairs):
    return {"kind": "declareBlockers", "blocks": [[b, attacker] for b, attacker in pairs]}


def number(n):
    return {"kind": "pickNumber", "n": n}


def arrange(piles):
    return {"kind": "arrange", "piles": [list(pile) for pile in piles]}


def allocate(amounts):
    return {"kind": "allocate", "amounts": list(amounts)}


def name_card(name):
    return {"kind": "nameCard", "name": name}


def run(decide):
    for line in sys.stdin:
        action = decide(Prompt(json.loads(line)))
        print(json.dumps({"action": action}, allow_nan=False), flush=True)
