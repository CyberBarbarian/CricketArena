"""Doctor Doom combo bot for 4-player Commander (mono-black singleton + Tainted Pact)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk

DEBUG = False

COMMANDER = "Doctor Doom, Unrivaled"
CONSULTATION = "Demonic Consultation"
TAINTED_PACT = "Tainted Pact"

# Cards that empty the library (win pieces). Consultation and Tainted Pact are primary.
WIN_PIECES = [CONSULTATION, TAINTED_PACT, "Divining Witch", "Inverter of Truth", "Mirror of Fate"]

# Ordered tutor preference (best first). All are singleton in this deck.
TUTORS = [
    "Demonic Bargain", "Vampiric Tutor", "Grim Tutor", "Cruel Tutor", "Diabolic Tutor",
    "Beseech the Mirror", "Beseech the Queen", "Mastermind's Acquisition",
    "Praetor's Grasp", "Rhystic Tutor", "Splinter's Technique", "Scheming Symmetry",
]
TUTOR_SET = set(TUTORS)

# Haste enablers, in rough pre-cast priority order.
HASTE_ORDER = ["Thousand-Year Elixir", "Crashing Drawbridge", "Lightning Greaves",
               "Swiftfoot Boots", "Lavaspur Boots"]
HASTE = set(HASTE_ORDER)
EQUIP_HASTE = {"Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots"}

RAMP = {
    "Sol Ring", "Arcane Signet", "Dark Ritual", "Cabal Ritual", "Lotus Petal",
    "Everflowing Chalice", "Charcoal Diamond", "Coldsteel Heart", "Fellwar Stone",
    "Jet Medallion", "Liquimetal Torque", "Mind Stone", "Ornithopter of Paradise",
    "Prismatic Lens", "The Soul Stone", "Thought Vessel", "Blood Pet",
}

# One-shot / free acceleration to cast before other ramp.
FAST_MANA = {"Dark Ritual", "Cabal Ritual", "Lotus Petal", "Sol Ring"}

DISCARD = {"Duress", "Thoughtseize", "Unmask"}

REMOVAL = {
    "Deadly Rollick", "Dismember", "Force of Despair", "Go for the Throat", "Snuff Out",
    "Soul Shatter", "Zuko's Exile", "Baleful Mastery", "Infernal Grasp", "Fell the Profane",
}

PROTECT = {"Defense Grid"}

RECURSION = {"Reanimate", "Animate Dead", "Goryo's Vengeance", "Malakir Rebirth", "Agadeem's Awakening"}

# Opponent cards worth removing (their combo pieces / my hate).
HATE_NAMES = {
    "Doctor Doom, Unrivaled", "Drannith Magistrate", "Pithing Needle",
    "Sorcerous Spyglass", "Phyrexian Revoker", "Linvala, Keeper of Silence",
    "Null Rod", "Collector Ouphe", "Stony Silence", "Aven Mindcensor",
    "Opposition Agent", "Grand Abolisher", "Cursed Totem", "Damping Matrix",
}

# Creatures we never attack/block with (combo pieces stay safe).
KEEP_SAFE = {COMMANDER, "Divining Witch", "Inverter of Truth", "Crashing Drawbridge"}

# Lands to hold in hand until we need their one-shot / slow mana.
SAC_LANDS = {"City of Traitors", "Crystal Vein", "Ebon Stronghold", "Peat Bog"}

FETCH_LANDS = {"Bloodstained Mire", "Marsh Flats", "Verdant Catacombs"}

BASIC_B = {"Swamp", "Snow-Covered Swamp"}

# MDFC cards playable as a land (front-face names).
MDFC_LANDS = {"Agadeem's Awakening", "Malakir Rebirth", "Fell the Profane"}

# Black-producing untapped utility lands (good early).
B_UTILITY = {
    "Vault of Whispers", "Cabal Pit", "Takenuma, Abandoned Mire", "Witch's Cottage",
    "Shizo, Death's Storehouse", "Tomb of Urami", "Eumidian Hatchery", "Cavern of Souls",
}

# Any-color / rainbow untapped lands.
RAINBOW = {
    "City of Brass", "Mana Confluence", "Command Tower", "Exotic Orchard",
    "Forbidden Orchard", "Gemstone Mine", "Aether Hub", "Tendo Ice Bridge",
    "Tarnished Citadel", "Thran Portal", "Spire of Industry", "Plaza of Heroes",
    "Starting Town",
}

# Colorless / utility lands.
COLORLESS_UTILITY = {
    "Blast Zone", "Command Beacon", "Geier Reach Sanitarium", "Mikokoro, Center of the Sea",
    "Untaidake, the Cloud Keeper", "Hall of the Bandit Lord",
}

# All lands in the deck (for mulligan land counting).
LANDS = (BASIC_B | B_UTILITY | RAINBOW | COLORLESS_UTILITY | FETCH_LANDS | SAC_LANDS
         | {"Urborg", "Urborg, Tomb of Yawgmoth"})

# All mana sources (lands + MDFC lands), for mulligan.
MANA_SOURCES = LANDS | MDFC_LANDS


def _norm(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def _my_battlefield(p):
    return [c for c in p.view.get("battlefield", []) if c.get("controller") == p.seat]


def _my_card_named(p, name):
    for c in _my_battlefield(p):
        if c.get("name") == name:
            return c
    return None


def _hand_names(p):
    return {c.get("name") for c in (p.me.get("hand") or []) if isinstance(c, dict)}


def _my_doom_on_stack(p):
    # True only when Doom's *activated ability* is on the stack (not the Doom spell
    # being cast, which also has source == COMMANDER with isSpell=True).
    for item in p.view.get("stack") or []:
        src = item.get("source") or {}
        if (src.get("name") == COMMANDER and item.get("controller") == p.seat
                and not item.get("isSpell")):
            return True
    return False


def _cast_entries(p):
    cmap = sdk.card_map(p.view)
    out = []
    for a in p.actions("cast"):
        card = cmap.get(a.get("card"))
        nm = card.get("name") if isinstance(card, dict) else None
        out.append((a, nm))
    return out


def _activate_entries(p):
    cmap = sdk.card_map(p.view)
    out = []
    for a in p.actions("activate"):
        src = cmap.get(a.get("source"))
        nm = src.get("name") if isinstance(src, dict) else None
        out.append((a, nm, src))
    return out


def _find_cast(entries, name):
    for a, nm in entries:
        if nm == name:
            return a
    return None


def _find_cast_any(entries, names):
    for a, nm in entries:
        if nm in names:
            return a
    return None


def _find_tutor_cast(entries):
    for name in TUTORS:
        a = _find_cast(entries, name)
        if a is not None:
            return a
    return None


def _pin_cast_target(action, target):
    """Return a copy of a cast action with its single target slot pinned to `target`."""
    a = dict(action)
    ch = dict(a.get("choices") or {})
    ch["targets"] = [[target]]
    a["choices"] = ch
    return a


def _cast_ramp(entries):
    for a, nm in entries:
        if nm in FAST_MANA:
            return a
    for a, nm in entries:
        if nm in RAMP:
            return a
    return None


def _doom_activation(acts):
    for a, nm, _ in acts:
        if nm == COMMANDER:
            return a
    return None


def _haste_now(entries, acts):
    # Give Doom haste right now so it can tap and win this turn.
    for a, nm, _ in acts:
        if nm == "Crashing Drawbridge":
            return a
    a = _find_cast(entries, "Thousand-Year Elixir")
    if a is not None:
        return a
    for a, nm, _ in acts:
        if nm in EQUIP_HASTE:
            return a
    for h in ("Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots"):
        a = _find_cast(entries, h)
        if a is not None:
            return a
    return None


def _pick_land(lands, p):
    cmap = sdk.card_map(p.view)

    def rank(name):
        if name in BASIC_B:
            return 0
        if name in ("Urborg", "Urborg, Tomb of Yawgmoth"):
            return 1
        if name in B_UTILITY:
            return 2
        if name in RAINBOW:
            return 3
        if name in FETCH_LANDS:
            return 4
        if name in MDFC_LANDS:
            return 6
        if name in COLORLESS_UTILITY:
            return 8
        if name in SAC_LANDS:
            return 10
        return 7

    best = None
    best_r = 999
    for a in lands:
        card = cmap.get(a.get("card"))
        name = card.get("name") if isinstance(card, dict) else ""
        r = rank(name)
        if r < best_r:
            best_r = r
            best = a
    return best


def _opp_threat(card):
    if not isinstance(card, dict):
        return 0
    name = card.get("name", "")
    if name in HATE_NAMES:
        return 500
    p = _int(card.get("power"))
    t = _int(card.get("toughness"))
    return p * 3 + t


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def decide_priority(p):
    view = p.view
    entries = _cast_entries(p)
    acts = _activate_entries(p)
    hand = _hand_names(p)
    has_consult = CONSULTATION in hand
    has_pact = TAINTED_PACT in hand
    has_win = has_consult or has_pact
    lib = _int(p.me.get("libraryCount"))
    life = _int(p.me.get("life"))
    doom_card = _my_card_named(p, COMMANDER)
    doom_on_board = doom_card is not None
    doom_ready = _doom_activation(acts) is not None
    doom_stack = _my_doom_on_stack(p)
    doom_tapped = bool(doom_card.get("tapped")) if doom_card else False
    doom_sick = doom_on_board and (not doom_tapped) and (not doom_ready)

    # 1. Doom activation is on the stack: empty the library in response.
    if doom_stack:
        a = _find_cast(entries, CONSULTATION) or _find_cast(entries, TAINTED_PACT)
        if a is not None:
            return a
        return {"kind": "pass"}

    # 2. Win now: Doom can tap and we can empty the library this turn.
    if doom_ready and (lib <= 1 or has_win):
        return _doom_activation(acts)

    # 3. Play a land (free resource).
    lands = p.actions("playLand")
    if lands:
        return _pick_land(lands, p)

    # 4. Cast the commander.
    doom_cast = _find_cast(entries, COMMANDER)
    if doom_cast is not None:
        return doom_cast

    # 5. Give a summoning-sick Doom haste so it can win before opponents remove it.
    if doom_sick and (has_win or lib <= 1):
        a = _haste_now(entries, acts)
        if a is not None:
            return a

    # 6. Ramp toward four mana for Doom.
    if not doom_on_board:
        a = _cast_ramp(entries)
        if a is not None:
            return a

    # 7. Pre-cast protection + haste enablers during ramp so Doom can win the turn it lands.
    if not doom_on_board:
        a = _find_cast(entries, "Defense Grid")
        if a is not None:
            return a
        a = _find_cast_any(entries, HASTE_ORDER)
        if a is not None:
            return a

    # 8. Tutor for a win piece.
    if not has_win:
        a = _find_tutor_cast(entries)
        if a is not None:
            return a
        for a, nm, _ in acts:
            if nm == "Wishclaw Talisman":
                return a

    # 9. Draw value off Doom when we have nothing better (dig for the win piece).
    if doom_ready and life > 1 and lib >= 2:
        return _doom_activation(acts)

    # 10. Ramp (still useful with Doom out).
    a = _cast_ramp(entries)
    if a is not None:
        return a

    # 11. Crack fetchlands for a Swamp.
    for a, nm, _ in acts:
        if nm in FETCH_LANDS:
            return a

    # 12. Discard to strip opponent interaction.
    for a, nm in entries:
        if nm in DISCARD:
            for t in sdk.action_targets(a):
                if isinstance(t, dict) and t.get("player") is not None and t.get("player") != p.seat:
                    return _pin_cast_target(a, t)
            return a

    # 13. Protection.
    for a, nm in entries:
        if nm in PROTECT:
            return a

    # 14. Removal for opponent threats.
    best = None
    best_t = None
    best_s = 0
    cmap = sdk.card_map(view)
    for a, nm in entries:
        if nm in REMOVAL:
            for t in sdk.action_targets(a):
                if isinstance(t, dict) and "object" in t:
                    card = cmap.get(t["object"])
                    if isinstance(card, dict) and card.get("controller") != p.seat:
                        s = _opp_threat(card)
                        if s > best_s:
                            best_s = s
                            best = a
                            best_t = t
    if best is not None and best_s >= 200:
        return _pin_cast_target(best, best_t)

    return {"kind": "pass"}


def decide_mulligan(p):
    d = p.decision
    hand_ids = d.get("hand") or []
    if not hand_ids:
        return sdk.mulligan(True, [])
    if d.get("bottom", 0) >= len(hand_ids):
        return sdk.mulligan(True, hand_ids)
    cmap = sdk.card_map(p.view)
    lands = 0
    ramp = 0
    tutor = 0
    rows = []
    for hid in hand_ids:
        c = cmap.get(hid)
        name = c.get("name") if isinstance(c, dict) else ""
        if name in MANA_SOURCES:
            lands += 1
        elif name in RAMP:
            ramp += 1
            if name in ("Sol Ring", "Dark Ritual", "Lotus Petal", "Cabal Ritual"):
                ramp += 1
        if name in TUTOR_SET or name in WIN_PIECES:
            tutor += 1
        rows.append((hid, name))
    keep = (2 <= lands <= 5) and (lands >= 3 or ramp >= 1 or tutor >= 1)
    if keep:
        def score(r):
            _, nm = r
            if nm in MANA_SOURCES:
                return 2
            if nm in RAMP or nm in TUTOR_SET or nm in WIN_PIECES:
                return 1
            return 0
        rows.sort(key=score)
        bottom = [r[0] for r in rows[: d["bottom"]]]
        return sdk.mulligan(True, bottom)
    return sdk.mulligan(False)


def decide_attackers(p):
    # Combo deck: never attack. Avoids Propaganda/Collective Restraint tax forfeits.
    return sdk.attack([])


def decide_blockers(p):
    d = p.decision
    attackers = list(d.get("attackers") or [])
    if not attackers:
        return sdk.block([])
    cmap = sdk.card_map(p.view)
    legal_pairs = set()
    if p.blocks:
        for b, a in p.blocks:
            legal_pairs.add((b, a))
    my_life = _int(p.me.get("life"))
    pairs = []
    used = set()

    def blockers_for(aid):
        out = []
        for b in (d.get("candidates") or []):
            if b in used:
                continue
            if (b, aid) in legal_pairs:
                bc = cmap.get(b)
                name = bc.get("name") if isinstance(bc, dict) else ""
                if name not in KEEP_SAFE:
                    out.append(b)
        return out

    for aid in attackers:
        ac = cmap.get(aid)
        if not isinstance(ac, dict):
            continue
        ap = _int(ac.get("power"))
        if ap >= my_life and my_life > 0:
            blk = blockers_for(aid)
            if sdk.has_keyword(ac, "Menace"):
                if len(blk) >= 2:
                    chosen = blk[:2]
                    pairs.extend((b, aid) for b in chosen)
                    used.update(chosen)
            elif blk:
                blk.sort(key=lambda b: _int(cmap.get(b, {}).get("toughness")), reverse=True)
                b = blk[0]
                pairs.append((b, aid))
                used.add(b)
    return sdk.block(pairs)


def _option_card(p, i):
    opt = p.options[i]
    if isinstance(opt, int):
        return sdk.card_map(p.view).get(opt)
    if isinstance(opt, dict):
        return opt
    if isinstance(opt, (list, tuple)) and len(opt) == 2:
        return opt[1]
    return None


def decide_pick(p):
    d = p.decision
    opts = p.options
    n = len(opts)
    lo, hi = d.get("min", 0), d.get("max", 0)
    if n == 0:
        return p.pick([])

    mid_combo = _my_doom_on_stack(p)

    if p.kind == "pickOptions":
        if p.purpose == "commandZone":
            for i, opt in enumerate(opts):
                if opt.get("kind") == "yes":
                    return p.pick([i])
                if opt.get("kind") == "destination" and (opt.get("value") or {}).get("zone") == "command":
                    return p.pick([i])
        # Mid-combo: decline optional "may" effects (Tainted Pact put-into-hand).
        if mid_combo:
            for i, opt in enumerate(opts):
                if isinstance(opt, dict) and opt.get("kind") == "no":
                    return p.pick([i])
            if lo == 0:
                return p.pick([])
        # Cavern of Souls / creature-type choices: prefer Human for Doctor Doom.
        for i, opt in enumerate(opts):
            if isinstance(opt, dict):
                v = opt.get("value")
                if isinstance(v, str) and v.lower() == "human":
                    return p.pick([i])
                if isinstance(v, dict) and str(v.get("subtype", "")).lower() == "human":
                    return p.pick([i])
        # Decline optional "no" choices by default (safe).
        for i, opt in enumerate(opts):
            if isinstance(opt, dict) and opt.get("kind") == "no":
                return p.pick([i])
        count = min(max(lo, 1), hi, n)
        return p.pick(list(range(count)))

    if p.kind == "pickTargets":
        cmap = sdk.card_map(p.view)
        enemy_idx = []
        my_doom_idx = None
        for i, opt in enumerate(opts):
            if not isinstance(opt, dict) or "object" not in opt:
                continue
            c = cmap.get(opt["object"])
            if not isinstance(c, dict):
                continue
            ctrl = c.get("controller")
            if ctrl != p.seat:
                enemy_idx.append(i)
            elif c.get("name") == COMMANDER:
                my_doom_idx = i
        # Removal / any enemy-targeting effect: hit enemy Doom first, then hate, then biggest.
        if enemy_idx:
            for i in enemy_idx:
                c = cmap.get(opts[i]["object"])
                if isinstance(c, dict) and c.get("name") in HATE_NAMES:
                    return p.pick([i])
            best = max(enemy_idx, key=lambda i: _opp_threat(cmap.get(opts[i]["object"])))
            return p.pick([best])
        # No enemy objects: target our own commander (equip boots etc.).
        if my_doom_idx is not None:
            return p.pick([my_doom_idx])
        # Player targets (discard, Praetor's Grasp) — never target self.
        for i, opt in enumerate(opts):
            if isinstance(opt, dict) and "player" in opt and opt.get("player") != p.seat:
                return p.pick([i])
        count = min(max(lo, 1), hi, n)
        return p.pick(list(range(count)))

    # pickCards
    if p.purpose == "search" and n > 0:
        hand_ids = {c.get("id") for c in (p.me.get("hand") or []) if isinstance(c, dict)}
        opts_are_hand = all(isinstance(o, int) and o in hand_ids for o in opts)
        if not opts_are_hand:
            for name in [CONSULTATION, TAINTED_PACT, "Divining Witch"]:
                for i in range(n):
                    c = _option_card(p, i)
                    nm = c.get("name") if isinstance(c, dict) else ""
                    if nm == name:
                        return p.pick([i])
            for i in range(n):
                c = _option_card(p, i)
                nm = c.get("name") if isinstance(c, dict) else ""
                if nm in TUTOR_SET:
                    return p.pick([i])
            for i in range(n):
                c = _option_card(p, i)
                nm = c.get("name") if isinstance(c, dict) else ""
                if nm in WIN_PIECES:
                    return p.pick([i])
            if lo >= 1:
                return p.pick([0])
            return p.pick([])

    # Mid-combo optional "may" (Tainted Pact put-into-hand): decline.
    if mid_combo and lo == 0:
        return p.pick([])

    count = min(hi, n)
    if lo == 0:
        count = min(hi, max(1, n))
    return p.pick(list(range(count)))


def _filter_type(f):
    """Return the card-type keyword required by a nameCard filter, else ''."""
    if not isinstance(f, dict):
        return ""
    hints = []
    base = str(f.get("base") or "")
    if base and base != "Card":
        hints.append(base)
    props = f.get("props")
    if isinstance(props, dict):
        hints.append(str(props.get("type") or props.get("types") or props.get("cardType") or ""))
    elif isinstance(props, list):
        hints += [str(x) for x in props if isinstance(x, str)]
    for alt in (f.get("alts") or []):
        if not isinstance(alt, dict):
            continue
        b = str(alt.get("base") or "")
        if b and b != "Card":
            hints.append(b)
        pp = alt.get("props")
        if isinstance(pp, dict):
            hints.append(str(pp.get("type") or pp.get("types") or pp.get("cardType") or ""))
        elif isinstance(pp, list):
            hints += [str(x) for x in pp if isinstance(x, str)]
    for h in hints:
        low = _norm(h)
        if low in ("land", "basic", "basicland", "basiclandtype"):
            return "Land"
        for k in ("Creature", "Instant", "Sorcery", "Artifact", "Enchantment",
                  "Planeswalker", "Land", "Battle"):
            if _norm(k) == low:
                return k
    return ""


# Cards guaranteed to be absent from this mono-black library (safe Consultation names).
_NON_DECK = {
    "": "Forest",
    "Land": "Forest",
    "Creature": "Llanowar Elves",
    "Instant": "Lightning Bolt",
    "Sorcery": "Ponder",
    "Artifact": "Black Lotus",
    "Enchantment": "Propaganda",
    "Planeswalker": "Jace, the Mind Sculptor",
    "Battle": "Forest",
}


def _name_card(p):
    f = p.decision.get("filter")
    want = _filter_type(f)
    # Demonic Consultation / Divining Witch must name a card absent from our deck.
    return sdk.name_card(_NON_DECK.get(want, "Forest"))


def safe_decide(p):
    try:
        return decide(p)
    except Exception as exc:
        try:
            print("SAFE_FALLBACK", p.kind, repr(exc), file=sys.stderr, flush=True)
        except Exception:
            pass
        d = p.decision
        if p.kind == "mulligan":
            return sdk.mulligan(True, d.get("hand") or [])
        if p.kind == "priority":
            return {"kind": "pass"}
        if p.kind == "declareAttackers":
            return sdk.attack([])
        if p.kind == "declareBlockers":
            return sdk.block([])
        if p.kind in ("pickCards", "pickTargets", "pickOptions"):
            try:
                return p.pick([])
            except Exception:
                return p.pick([0])
        if p.kind == "pickNumber":
            return sdk.number(d.get("min", 0))
        if p.kind == "arrange":
            return sdk.arrange([d.get("cards", [])] + [[] for _ in d.get("piles", [])[1:]])
        if p.kind == "allocate":
            return sdk.allocate(d.get("suggested", []))
        if p.kind == "nameCard":
            return sdk.name_card("Forest")
        return {"kind": "pass"}


def decide(p):
    if p.kind == "mulligan":
        return decide_mulligan(p)
    if p.kind == "priority":
        return decide_priority(p)
    if p.kind == "declareAttackers":
        return decide_attackers(p)
    if p.kind == "declareBlockers":
        return decide_blockers(p)
    if p.kind in ("pickCards", "pickTargets", "pickOptions"):
        return decide_pick(p)
    if p.kind == "pickNumber":
        return sdk.number(p.decision.get("min", 0))
    if p.kind == "arrange":
        return sdk.arrange([p.decision.get("cards", [])] + [[] for _ in p.decision.get("piles", [])[1:]])
    if p.kind == "allocate":
        return sdk.allocate(p.decision.get("suggested", []))
    if p.kind == "nameCard":
        return _name_card(p)
    raise ValueError(f"Unexpected decision {p.kind}")


def run(decide):
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        p = sdk.Prompt(req)
        if p.kind == "gameOver":
            continue
        action = safe_decide(p)
        print(json.dumps({"action": action}, allow_nan=False), flush=True)


if __name__ == "__main__":
    run(decide)
