"""Offline Commander construction checks for CricketArena's 100-card format.

Bracket classification (Brackets 1-5) is backed by an offline snapshot of the
authoritative Commander Spellbook combo database (`SpaceCowMedia/commander-spellbook-backend`)
and official Scryfall card tags (`is:gamechanger`, `otag:mass-land-denial`, `otag:extra-turn`),
synced into `rules/spellbook_brackets.json.gz` via `tools/sync_spellbook.py`.
"""
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

_SOURCE = Path(__file__)


def _rules_dir() -> Path:
    here = _SOURCE.parent / "rules"
    return here if here.is_dir() else (_SOURCE.parent.parent / "rules")


_POOL_BYTES = (_rules_dir() / "pool.json").read_bytes()
_SPELLBOOK_PATH = _rules_dir() / "spellbook_brackets.json.gz"
_SPELLBOOK_BYTES = _SPELLBOOK_PATH.read_bytes()
RULES_ID = "edh-" + hashlib.sha256(
    _SOURCE.read_bytes().replace(b"\r\n", b"\n") + _POOL_BYTES + _SPELLBOOK_BYTES
).hexdigest()
_POOL = json.loads(_POOL_BYTES)
_SPELLBOOK = json.loads(gzip.decompress(_SPELLBOOK_BYTES).decode("utf-8"))
del _POOL_BYTES
del _SPELLBOOK_BYTES

PERMANENT_FAST_MANA = frozenset({
    "Ancient Tomb",
    "Chrome Mox",
    "Gaea's Cradle",
    "Gemstone Caverns",
    "Grim Monolith",
    "Lion's Eye Diamond",
    "Mana Vault",
    "Mishra's Workshop",
    "Mox Amber",
    "Mox Diamond",
    "Mox Opal",
    "Serra's Sanctum",
})

_GC_CATEGORY_HINTS: dict[str, str] = {
    **{name: "Permanent Fast Mana" for name in sorted(PERMANENT_FAST_MANA)},
    # Tutors
    "Crop Rotation": "Tutors",
    "Demonic Consultation": "Tutors",
    "Demonic Tutor": "Tutors",
    "Enlightened Tutor": "Tutors",
    "Entomb": "Tutors",
    "Gamble": "Tutors",
    "Gifts Ungiven": "Tutors",
    "Imperial Seal": "Tutors",
    "Intuition": "Tutors",
    "Mystical Tutor": "Tutors",
    "Natural Order": "Tutors",
    "Survival of the Fittest": "Tutors",
    "Tainted Pact": "Tutors",
    "Vampiric Tutor": "Tutors",
    "Worldly Tutor": "Tutors",
    # Disruption
    "Aura Shards": "Disruption",
    "Braids, Cabal Minion": "Disruption",
    "Cyclonic Rift": "Disruption",
    "Drannith Magistrate": "Disruption",
    "Farewell": "Disruption",
    "Fierce Guardianship": "Disruption",
    "Force of Will": "Disruption",
    "Glacial Chasm": "Disruption",
    "Grand Arbiter Augustin IV": "Disruption",
    "Humility": "Disruption",
    "Narset, Parter of Veils": "Disruption",
    "Notion Thief": "Disruption",
    "Opposition Agent": "Disruption",
    "Orcish Bowmasters": "Disruption",
    "Teferi's Protection": "Disruption",
    "Tergrid, God of Fright": "Disruption",
    "The Tabernacle at Pendrell Vale": "Disruption",
    # Resource Advantage
    "Bolas's Citadel": "Resource Advantage",
    "Field of the Dead": "Resource Advantage",
    "Griselbrand": "Resource Advantage",
    "Jeska's Will": "Resource Advantage",
    "Mana Drain": "Resource Advantage",
    "Necropotence": "Resource Advantage",
    "Rhystic Study": "Resource Advantage",
    "Seedborn Muse": "Resource Advantage",
    "Smothering Tithe": "Resource Advantage",
    "Sylvan Primordial": "Resource Advantage",
    "The One Ring": "Resource Advantage",
    # Combo Pieces
    "Ad Nauseam": "Combo Pieces",
    "Displacer Kitten": "Combo Pieces",
    "Thassa's Oracle": "Combo Pieces",
    "Underworld Breach": "Combo Pieces",
}

GAME_CHANGERS: dict[str, str] = {
    name: _GC_CATEGORY_HINTS.get(name, "Game Changer")
    for name in sorted(set(_SPELLBOOK["game_changers"]) | PERMANENT_FAST_MANA)
}

MASS_LAND_DENIAL = frozenset(_SPELLBOOK["mass_land_denial"])
EXTRA_TURNS = frozenset(_SPELLBOOK["extra_turns"])

# Single-card library-emptying combo engines forbidden in Brackets 1-3 even if
# paired with an uncataloged pile.
ONE_CARD_COMBO_ENGINES = frozenset({
    "Doomsday",
    "Hermit Druid",
})

SPELLBOOK_METADATA: dict = {
    "source": _SPELLBOOK.get("source"),
    "timestamp": _SPELLBOOK.get("spellbook_timestamp"),
    "version": _SPELLBOOK.get("spellbook_version"),
    "stats": _SPELLBOOK.get("stats"),
}

_TAG_SEVERITY = {"R": 4, "S": 3, "P": 2, "O": 1}
_SB_CARDS: tuple[str, ...] = tuple(_SPELLBOOK["cards"])
_SB_NAME_TO_IDX: dict[str, int] = {name: idx for idx, name in enumerate(_SB_CARDS)}
_SB_INDEX: dict[int, list[tuple[str, str, tuple[int, ...], int]]] = defaultdict(list)

for _tag in ("R", "S", "P", "O"):
    for _vid, _idxs, _cmd_mask in _SPELLBOOK["combos"].get(_tag, ()):
        _idx_tuple = tuple(_idxs)
        if _idx_tuple:
            _SB_INDEX[_idx_tuple[0]].append((_tag, _vid, _idx_tuple, int(_cmd_mask)))

# Backwards-compatible exported tuple of 2-card combos from the synced Spellbook R/S/P tiers.
TWO_CARD_COMBOS: tuple[tuple[str, str], ...] = tuple(
    sorted(
        {
            tuple(sorted((_SB_CARDS[i], _SB_CARDS[j])))
            for _tag in ("R", "S", "P")
            for _, _idxs, _ in _SPELLBOOK["combos"].get(_tag, ())
            if len(_idxs) == 2
            for i, j in ((_idxs[0], _idxs[1]),)
        }
    )
)


def _find_spellbook_combos(present: set[str], commanders: set[str]) -> list[dict]:
    """Match all Commander Spellbook R/S/P/O combos present in the 100-card deck."""
    present_ids = {_SB_NAME_TO_IDX[n] for n in present if n in _SB_NAME_TO_IDX}
    cmd_ids = {_SB_NAME_TO_IDX[n] for n in commanders if n in _SB_NAME_TO_IDX}
    hits: list[dict] = []
    for trigger_id in present_ids:
        bucket = _SB_INDEX.get(trigger_id)
        if not bucket:
            continue
        for tag, vid, idxs, cmd_mask in bucket:
            matched = True
            for bit, cid in enumerate(idxs):
                if cmd_mask & (1 << bit):
                    if cid not in cmd_ids:
                        matched = False
                        break
                elif cid not in present_ids:
                    matched = False
                    break
            if matched:
                # Put commanders first, then alphabetical, for clean deterministic display.
                names = sorted(
                    (_SB_CARDS[cid] for cid in idxs),
                    key=lambda n: (0 if n in commanders else 1, n),
                )
                hits.append({
                    "id": vid,
                    "bracket_tag": tag,
                    "cards": names,
                })
    hits.sort(key=lambda c: (-_TAG_SEVERITY[c["bracket_tag"]], len(c["cards"]), c["cards"], c["id"]))
    return hits


def _validate_bracket(bracket) -> int:
    if type(bracket) is not int or not 1 <= bracket <= 5:
        raise ValueError(f"invalid Commander bracket: {bracket!r} (expected integer 1..5)")
    return bracket


def _normalize_extra_banned(extra_banned) -> tuple[str, ...]:
    if not isinstance(extra_banned, (list, tuple, set, frozenset)):
        raise ValueError("expected extra_banned sequence of card names")
    cleaned: set[str] = set()
    for item in extra_banned:
        if not isinstance(item, str) or not item.strip() or item.strip() != item:
            raise ValueError(f"invalid card name in extra_banned: {item!r}")
        cleaned.add(item)
    return tuple(sorted(cleaned))


def load_format_defaults(format_path=None) -> tuple[int, tuple[str, ...]]:
    """Read season bracket and extra_banned defaults from rules/format.json if present."""
    path = Path(format_path) if format_path is not None else (_rules_dir() / "format.json")
    if not path.is_file():
        return 5, ()
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("invalid rules/format.json object")
    bracket = _validate_bracket(data.get("bracket", 5))
    extra_banned = _normalize_extra_banned(data.get("extra_banned", ()))
    return bracket, extra_banned


def rules_id_for(bracket=5, extra_banned=()) -> str:
    """Return RULES_ID for unrestricted Bracket 5, or append a deterministic format hash."""
    bracket = _validate_bracket(bracket)
    norm_banned = _normalize_extra_banned(extra_banned)
    if bracket == 5 and not norm_banned:
        return RULES_ID
    payload = json.dumps(
        {"bracket": bracket, "extra_banned": list(norm_banned)},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"{RULES_ID}-{hashlib.sha256(payload).hexdigest()[:16]}"


def classify_deck_bracket(deck) -> dict:
    """Classify a deck's minimum Commander Bracket (2..5) using Commander Spellbook & Scryfall tags."""
    if not isinstance(deck, dict):
        raise ValueError("invalid deck fields")
    raw_cmd = deck.get("commanders", ())
    raw_main = deck.get("main", {})
    commanders: set[str] = set()
    present: set[str] = set()
    if isinstance(raw_cmd, (list, tuple)):
        for name in raw_cmd:
            if isinstance(name, str) and name:
                commanders.add(name)
                present.add(name)
    if isinstance(raw_main, dict):
        for name, qty in raw_main.items():
            if isinstance(name, str) and name and type(qty) is int and qty > 0:
                present.add(name)

    game_changers = sorted(name for name in present if name in GAME_CHANGERS)
    fast_mana = sorted(name for name in present if name in PERMANENT_FAST_MANA)
    mld = sorted(name for name in present if name in MASS_LAND_DENIAL)
    extra_turns = sorted(name for name in present if name in EXTRA_TURNS)
    one_card_engines = sorted(name for name in present if name in ONE_CARD_COMBO_ENGINES)

    all_combos = _find_spellbook_combos(present, commanders)
    b4_combos = [c for c in all_combos if c["bracket_tag"] in ("R", "S", "P")]
    oddball_combos = [c for c in all_combos if c["bracket_tag"] == "O"]
    two_card_combos = [list(c["cards"]) for c in b4_combos if len(c["cards"]) == 2]

    tags_present = {c["bracket_tag"] for c in all_combos}
    if len(game_changers) > 3 or len(extra_turns) >= 2 or mld or "R" in tags_present:
        spellbook_tag = "R"
    elif "S" in tags_present or one_card_engines:
        spellbook_tag = "S"
    elif "P" in tags_present or game_changers:
        spellbook_tag = "P"
    elif "O" in tags_present:
        spellbook_tag = "O"
    elif extra_turns:
        spellbook_tag = "C"
    else:
        spellbook_tag = "E"

    gc_count = len(game_changers)
    fm_count = len(fast_mana)
    has_b4_restriction = bool(mld or one_card_engines or b4_combos or len(extra_turns) >= 2)
    has_b3_restriction = bool(oddball_combos)

    if gc_count > 6 or fm_count > 3:
        min_bracket = 5
    elif gc_count > 3 or fm_count > 0 or has_b4_restriction:
        min_bracket = 4
    elif gc_count > 0 or has_b3_restriction:
        min_bracket = 3
    else:
        min_bracket = 2

    return {
        "min_bracket": min_bracket,
        "spellbook_tag": spellbook_tag,
        "game_changers": game_changers,
        "fast_mana": fast_mana,
        "mld": mld,
        "extra_turns": extra_turns,
        "two_card_combos": two_card_combos,
        "one_card_engines": one_card_engines,
        "spellbook_combos": b4_combos,
        "oddball_combos": oddball_combos,
    }


def _lookup(name, season_banned=()):
    if name in _POOL["banned"]:
        raise ValueError(f"banned in Commander: {name}")
    if name in season_banned:
        raise ValueError(f"banned in this season: {name}")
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


def _format_combos(combos: list[dict], limit: int = 5) -> str:
    shown = [f"{' + '.join(c['cards'])} [{c['bracket_tag']}:{c['id']}]" for c in combos[:limit]]
    if len(combos) > limit:
        shown.append(f"... (+{len(combos) - limit} more)")
    return "; ".join(shown)


def validate_deck(deck, *, bracket=None, extra_banned=None):
    """Raise ValueError if the entry cannot be built from the frozen pool or season bracket."""
    if bracket is None or extra_banned is None:
        default_bracket, default_extra = load_format_defaults()
        if bracket is None:
            bracket = default_bracket
        if extra_banned is None:
            extra_banned = default_extra
    bracket = _validate_bracket(bracket)
    season_banned = frozenset(_normalize_extra_banned(extra_banned))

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
    cards = {name: _lookup(name, season_banned) for name in [*names, *main]}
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

    if bracket < 5:
        info = classify_deck_bracket(deck)
        if bracket <= 3 and info["fast_mana"]:
            raise ValueError(
                f"Bracket {bracket} forbids Permanent Fast Mana "
                f"({len(info['fast_mana'])} found): {', '.join(info['fast_mana'])}"
            )
        if bracket <= 2 and info["game_changers"]:
            raise ValueError(
                f"Bracket {bracket} forbids Game Changers "
                f"({len(info['game_changers'])} found): {', '.join(info['game_changers'])}"
            )
        if bracket == 3 and len(info["game_changers"]) > 3:
            raise ValueError(
                f"Bracket 3 allows at most 3 Game Changers "
                f"({len(info['game_changers'])} found): {', '.join(info['game_changers'])}"
            )
        if bracket <= 3 and info["mld"]:
            raise ValueError(
                f"Bracket {bracket} forbids Mass Land Denial "
                f"({len(info['mld'])} found): {', '.join(info['mld'])}"
            )
        if bracket == 1 and info["extra_turns"]:
            raise ValueError(
                f"Bracket 1 forbids extra-turn cards "
                f"({len(info['extra_turns'])} found): {', '.join(info['extra_turns'])}"
            )
        if bracket in (2, 3) and len(info["extra_turns"]) >= 2:
            raise ValueError(
                f"Bracket {bracket} forbids chaining extra turns (at most 1 extra-turn card; "
                f"{len(info['extra_turns'])} found): {', '.join(info['extra_turns'])}"
            )
        if bracket <= 3 and info["one_card_engines"]:
            raise ValueError(
                f"Bracket {bracket} forbids one-card combo engines "
                f"({len(info['one_card_engines'])} found): {', '.join(info['one_card_engines'])}"
            )
        if bracket <= 3 and info["spellbook_combos"]:
            label = "two-card combos" if info["two_card_combos"] else "Commander Spellbook R/S/P combos"
            raise ValueError(
                f"Bracket {bracket} forbids {label} "
                f"({len(info['spellbook_combos'])} found): {_format_combos(info['spellbook_combos'])}"
            )
        if bracket <= 2 and info["oddball_combos"]:
            raise ValueError(
                f"Bracket {bracket} forbids Commander Spellbook Oddball combos "
                f"({len(info['oddball_combos'])} found): {_format_combos(info['oddball_combos'])}"
            )
        if bracket == 4 and len(info["fast_mana"]) > 3:
            raise ValueError(
                f"Bracket 4 allows at most 3 Permanent Fast Mana cards "
                f"({len(info['fast_mana'])} found): {', '.join(info['fast_mana'])}"
            )
        if bracket == 4 and len(info["game_changers"]) > 6:
            raise ValueError(
                f"Bracket 4 allows at most 6 Game Changers "
                f"({len(info['game_changers'])} found): {', '.join(info['game_changers'])}"
            )
