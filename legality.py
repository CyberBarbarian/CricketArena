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

GAME_CHANGERS: dict[str, str] = {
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
    "Deadly Rollick": "Disruption",
    "Deflecting Swat": "Disruption",
    "Drannith Magistrate": "Disruption",
    "Farewell": "Disruption",
    "Fierce Guardianship": "Disruption",
    "Force of Negation": "Disruption",
    "Force of Will": "Disruption",
    "Glacial Chasm": "Disruption",
    "Grand Arbiter Augustin IV": "Disruption",
    "Humility": "Disruption",
    "Jin-Gitaxias, Core Augur": "Disruption",
    "Narset, Parter of Veils": "Disruption",
    "Notion Thief": "Disruption",
    "Opposition Agent": "Disruption",
    "Orcish Bowmasters": "Disruption",
    "Static Orb": "Disruption",
    "Sway of the Stars": "Disruption",
    "Teferi's Protection": "Disruption",
    "Tergrid, God of Fright": "Disruption",
    "The Tabernacle at Pendrell Vale": "Disruption",
    "Trinisphere": "Disruption",
    "Vorinclex, Voice of Hunger": "Disruption",
    "Winter Orb": "Disruption",
    # Resource Advantage
    "Bolas's Citadel": "Resource Advantage",
    "Consecrated Sphinx": "Resource Advantage",
    "Expropriate": "Resource Advantage",
    "Field of the Dead": "Resource Advantage",
    "Griselbrand": "Resource Advantage",
    "Jeska's Will": "Resource Advantage",
    "Kinnan, Bonder Prodigy": "Resource Advantage",
    "Mana Drain": "Resource Advantage",
    "Necropotence": "Resource Advantage",
    "Rhystic Study": "Resource Advantage",
    "Seedborn Muse": "Resource Advantage",
    "Smothering Tithe": "Resource Advantage",
    "Sylvan Primordial": "Resource Advantage",
    "The One Ring": "Resource Advantage",
    "Time Warp": "Resource Advantage",
    "Trouble in Pairs": "Resource Advantage",
    "Urza, Lord High Artificer": "Resource Advantage",
    "Winota, Joiner of Forces": "Resource Advantage",
    "Yuriko, the Tiger's Shadow": "Resource Advantage",
    # Combo Pieces
    "Ad Nauseam": "Combo Pieces",
    "Coalition Victory": "Combo Pieces",
    "Displacer Kitten": "Combo Pieces",
    "Food Chain": "Combo Pieces",
    "Panoptic Mirror": "Combo Pieces",
    "Thassa's Oracle": "Combo Pieces",
    "Underworld Breach": "Combo Pieces",
}

MASS_LAND_DENIAL = frozenset({
    "Apocalypse",
    "Armageddon",
    "Back to Basics",
    "Blood Moon",
    "Catastrophe",
    "Contamination",
    "Decree of Annihilation",
    "Hall of Gemstone",
    "Hokori, Dust Drinker",
    "Jokulhaups",
    "Magus of the Moon",
    "Nether Void",
    "Obliterate",
    "Ravages of War",
    "Rising Waters",
    "Ruination",
    "Stasis",
    "Static Orb",
    "Sunder",
    "The Tabernacle at Pendrell Vale",
    "Winter Orb",
})

ONE_CARD_COMBO_ENGINES = frozenset({
    "Hermit Druid",
})

TWO_CARD_COMBOS: tuple[tuple[str, str], ...] = (
    ("Thassa's Oracle", "Demonic Consultation"),
    ("Thassa's Oracle", "Tainted Pact"),
    ("Laboratory Maniac", "Demonic Consultation"),
    ("Laboratory Maniac", "Tainted Pact"),
    ("Jace, Wielder of Mysteries", "Demonic Consultation"),
    ("Jace, Wielder of Mysteries", "Tainted Pact"),
    ("Exquisite Blood", "Sanguine Bond"),
    ("Exquisite Blood", "Vito, Thorn of the Dusk Rose"),
    ("Exquisite Blood", "Marauding Blight-Priest"),
    ("Heliod, Sun-Crowned", "Walking Ballista"),
    ("Heliod, Sun-Crowned", "Triskelion"),
    ("Kiki-Jiki, Mirror Breaker", "Zealous Conscripts"),
    ("Kiki-Jiki, Mirror Breaker", "Pestermite"),
    ("Kiki-Jiki, Mirror Breaker", "Deceiver Exarch"),
    ("Kiki-Jiki, Mirror Breaker", "Village Bell-Ringer"),
    ("Kiki-Jiki, Mirror Breaker", "Felidar Guardian"),
    ("Kiki-Jiki, Mirror Breaker", "Combat Celebrant"),
    ("Splinter Twin", "Zealous Conscripts"),
    ("Splinter Twin", "Pestermite"),
    ("Splinter Twin", "Deceiver Exarch"),
    ("Splinter Twin", "Village Bell-Ringer"),
    ("Splinter Twin", "Felidar Guardian"),
    ("Splinter Twin", "Combat Celebrant"),
    ("Niv-Mizzet, Parun", "Curiosity"),
    ("Niv-Mizzet, Parun", "Ophidian Eye"),
    ("Niv-Mizzet, Parun", "Tandem Lookout"),
    ("Niv-Mizzet, the Firemind", "Curiosity"),
    ("Niv-Mizzet, the Firemind", "Ophidian Eye"),
    ("Niv-Mizzet, the Firemind", "Tandem Lookout"),
    ("Isochron Scepter", "Dramatic Reversal"),
    ("Basalt Monolith", "Rings of Brighthearth"),
    ("Basalt Monolith", "Power Artifact"),
    ("Grim Monolith", "Rings of Brighthearth"),
    ("Grim Monolith", "Power Artifact"),
    ("Devoted Druid", "Swift Reconfiguration"),
    ("Devoted Druid", "Vizier of Remedies"),
    ("Dualcaster Mage", "Twinflame"),
    ("Dualcaster Mage", "Heat Shimmer"),
    ("Dualcaster Mage", "Molten Duplication"),
    ("Witherbloom Apprentice", "Chain of Smog"),
    ("Professor Onyx", "Chain of Smog"),
    ("Godo, Bandit Warlord", "Helm of the Host"),
    ("Time Sieve", "Thopter Assembly"),
    ("Painter's Servant", "Grindstone"),
    ("Helm of Obedience", "Rest in Peace"),
    ("Helm of Obedience", "Leyline of the Void"),
    ("Food Chain", "Squee, the Immortal"),
    ("Food Chain", "Misthollow Griffin"),
    ("Food Chain", "Eternal Scourge"),
    ("Malcolm, Keen-Eyed Navigator", "Glint-Horn Buccaneer"),
    ("Stella Lee, Wild Card", "Cerulean Wisps"),
    ("Stella Lee, Wild Card", "Twisted Fealty"),
)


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
    path = Path(format_path) if format_path is not None else (_SOURCE.parent / "rules" / "format.json")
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
    """Classify a deck's minimum Commander Bracket (2..5) and restricted card breakdown."""
    if not isinstance(deck, dict):
        raise ValueError("invalid deck fields")
    raw_cmd = deck.get("commanders", ())
    raw_main = deck.get("main", {})
    present: set[str] = set()
    if isinstance(raw_cmd, (list, tuple)):
        for name in raw_cmd:
            if isinstance(name, str) and name:
                present.add(name)
    if isinstance(raw_main, dict):
        for name, qty in raw_main.items():
            if isinstance(name, str) and name and type(qty) is int and qty > 0:
                present.add(name)

    game_changers = sorted(name for name in present if name in GAME_CHANGERS)
    fast_mana = sorted(name for name in present if name in PERMANENT_FAST_MANA)
    mld = sorted(name for name in present if name in MASS_LAND_DENIAL)
    two_card_combos = [[a, b] for a, b in TWO_CARD_COMBOS if a in present and b in present]
    one_card_engines = sorted(name for name in present if name in ONE_CARD_COMBO_ENGINES)

    gc_count = len(game_changers)
    fm_count = len(fast_mana)
    has_mld_or_combo = bool(mld or two_card_combos or one_card_engines)

    if gc_count == 0 and fm_count == 0 and not has_mld_or_combo:
        min_bracket = 2
    elif gc_count <= 3 and fm_count == 0 and not has_mld_or_combo:
        min_bracket = 3
    elif gc_count <= 6 and fm_count <= 3:
        min_bracket = 4
    else:
        min_bracket = 5

    return {
        "min_bracket": min_bracket,
        "game_changers": game_changers,
        "fast_mana": fast_mana,
        "mld": mld,
        "two_card_combos": two_card_combos,
        "one_card_engines": one_card_engines,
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
        if bracket <= 3 and info["one_card_engines"]:
            raise ValueError(
                f"Bracket {bracket} forbids one-card combo engines "
                f"({len(info['one_card_engines'])} found): {', '.join(info['one_card_engines'])}"
            )
        if bracket <= 3 and info["two_card_combos"]:
            combos_str = "; ".join(f"{a} + {b}" for a, b in info["two_card_combos"])
            raise ValueError(
                f"Bracket {bracket} forbids two-card combos "
                f"({len(info['two_card_combos'])} found): {combos_str}"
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

