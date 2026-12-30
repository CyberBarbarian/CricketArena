"""Doctor Doom combo bot for 4-player Commander (mono-black)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk

DEBUG = False

COMMANDER = "Doctor Doom, Unrivaled"
CONSULTATION = "Demonic Consultation"

# Cards that empty the library (win pieces). Consultation is primary.
WIN_PIECES = [CONSULTATION, "Divining Witch", "Inverter of Truth", "Mirror of Fate"]

TUTOR = {
    "Demonic Tutor", "Vampiric Tutor", "Grim Tutor", "Cruel Tutor", "Diabolic Tutor",
    "Beseech the Mirror", "Beseech the Queen", "Demonic Bargain", "Rhystic Tutor",
    "Scheming Symmetry", "Wishclaw Talisman", "Grim Servant", "Insatiable Avarice",
    "Mastermind's Acquisition", "Shred Memory", "Splinter's Technique",
}

HASTE = {"Lightning Greaves", "Swiftfoot Boots", "Thousand-Year Elixir"}

RAMP = {
    "Sol Ring", "Arcane Signet", "Dark Ritual", "Cabal Ritual", "Lotus Petal",
    "Charcoal Diamond", "Coldsteel Heart", "Everflowing Chalice", "Fractured Powerstone",
    "Jet Medallion", "Leaden Myr", "Liquimetal Torque", "Mind Stone", "Ornithopter of Paradise",
    "Prismatic Lens", "Star Compass", "Thought Vessel", "Wayfarer's Bauble", "Blood Pet",
    "The Soul Stone",
}

# One-shot / free acceleration to cast before other ramp.
FAST_MANA = {"Dark Ritual", "Cabal Ritual", "Lotus Petal", "Sol Ring"}

DISCARD = {"Duress", "Thoughtseize", "Inquisition of Kozilek", "Unmask"}

REMOVAL = {
    "Deadly Rollick", "Dismember", "Force of Despair", "Go for the Throat", "Snuff Out",
    "Soul Shatter", "Zuko's Exile",
}

PROTECT = {"Defense Grid", "Imp's Mischief"}

# Opponent cards worth removing (their combo pieces / my hate).
HATE_NAMES = {
    "Doctor Doom, Unrivaled", "Drannith Magistrate", "Pithing Needle",
    "Sorcerous Spyglass", "Phyrexian Revoker", "Linvala, Keeper of Silence",
    "Null Rod", "Collector Ouphe", "Stony Silence", "Aven Mindcensor",
    "Opposition Agent", "Grand Abolisher",
}

# Creatures we never attack/block with (combo pieces stay safe).
KEEP_SAFE = {COMMANDER, "Divining Witch", "Inverter of Truth", "Grim Servant"}

# Lands to hold in hand until we need their one-shot mana.
SAC_LANDS = {"City of Traitors", "Crystal Vein", "Ebon Stronghold", "Peat Bog"}

# Non-basic lands we play only after we already have a couple of Swamps.
UTILITY_LANDS = {
    "Cavern of Souls", "Command Beacon", "Hall of the Bandit Lord",
    "Untaidake, the Cloud Keeper", "Urborg, Tomb of Yawgmoth",
}

# All lands in the deck (for mulligan land counting).
LANDS = {
    "Swamp", "Cavern of Souls", "City of Traitors", "Command Beacon", "Crystal Vein",
    "Ebon Stronghold", "Hall of the Bandit Lord", "Peat Bog",
    "Untaidake, the Cloud Keeper", "Urborg, Tomb of Yawgmoth",
}


def _norm(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def _my_battlefield(p):
    return [c for c in p.view.get("battlefield", []) if c.get("controller") == p.seat]


def _opp_battlefield(p):
    return [c for c in p.view.get("battlefield", []) if c.get("controller") != p.seat]


def _hand_names(p):
    return {c.get("name") for c in (p.me.get("hand") or []) if isinstance(c, dict)}


def _my_card_named(p, name):
    for c in _my_battlefield(p):
        if c.get("name") == name:
            return c
    return None


def _my_doom_on_stack(p):
    for item in p.view.get("stack") or []:
        src = item.get("source") or {}
        if src.get("name") == COMMANDER and item.get("controller") == p.seat:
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


def _cast_ramp(entries):
    for a, nm in entries:
        if nm in FAST_MANA:
            return a
    for a, nm in entries:
        if nm in RAMP:
            return a
    return None


def _pick_land(lands, p):
    # Prefer basic Swamp, then Urborg, then other black/untapped, then tapped,
    # holding one-shot sacrifice lands until later.
    cmap = sdk.card_map(p.view)
    n_swamp = sum(1 for c in _my_battlefield(p) if c.get("name") == "Swamp")

    def rank(a):
        card = cmap.get(a.get("card"))
        name = card.get("name") if isinstance(card, dict) else ""
        if name == "Swamp":
            return 0
        if name == "Urborg, Tomb of Yawgmoth":
            return 1
        if name in SAC_LANDS:
            return 10
        if name in ("Cavern of Souls", "Command Beacon"):
            return 2
        if name in ("Hall of the Bandit Lord", "Untaidake, the Cloud Keeper"):
            return 3
        return 5

    best = None
    best_r = 999
    for a in lands:
        r = rank(a)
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
    s = p * 3 + t
    if name == "Doctor Doom, Unrivaled":
        return 400
    return s


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def decide_priority(p):
    view = p.view
    my_turn = view.get("active") == p.seat

    entries = _cast_entries(p)
    acts = _activate_entries(p)
    hand = _hand_names(p)
    has_consult = CONSULTATION in hand
    lib = _int(p.me.get("libraryCount"))
    life = _int(p.me.get("life"))
    doom_card = _my_card_named(p, COMMANDER)
    doom_on_board = doom_card is not None
    doom_ready = any(nm == COMMANDER for _, nm, _ in acts)
    doom_stack = _my_doom_on_stack(p)
    doom_tapped = bool(doom_card.get("tapped")) if doom_card else False
    # Summoning sick: on board, untapped, but cannot yet activate.
    doom_sick = doom_on_board and (not doom_tapped) and (not doom_ready)

    # --- Combo win (hold priority) ---
    # If our Doom activation is already on the stack, empty the library in
    # response with Demonic Consultation; Doom's ability then resolves and wins.
    if doom_stack:
        consult_a = _find_cast(entries, CONSULTATION)
        if consult_a is not None:
            return consult_a
        # Doom ability is resolving (or we tapped it for value): let it resolve.
        return {"kind": "pass"}

    lands = p.actions("playLand")
    if lands:
        return _pick_land(lands, p)

    # --- Combo setup: tap Doom first, then cast Consultation next priority ---
    if doom_ready:
        # Library has exactly one card: tapping Doom draws it and wins.
        if lib == 1:
            return next(a for a, nm, _ in acts if nm == COMMANDER)
        consult_a = _find_cast(entries, CONSULTATION)
        if consult_a is not None and lib >= 2:
            return next(a for a, nm, _ in acts if nm == COMMANDER)

    # --- Cast the commander ---
    doom_cast = _find_cast(entries, COMMANDER)
    if doom_cast is not None:
        return doom_cast

    # --- Give Doom haste while it is still summoning sick ---
    if doom_sick and not sdk.has_keyword(doom_card, "Haste"):
        for h in HASTE:
            a = _find_cast(entries, h)
            if a is not None:
                return a
        # Equip Greaves/Boots onto Doom (once; haste breaks summoning sickness).
        for a, nm, src in acts:
            if nm in ("Lightning Greaves", "Swiftfoot Boots"):
                return a

    # --- Ramp toward four mana for Doom ---
    if not doom_on_board:
        a = _cast_ramp(entries)
        if a is not None:
            return a

    # --- Tutor for Demonic Consultation ---
    if not has_consult:
        for a, nm in entries:
            if nm in TUTOR:
                return a
        # Activate Wishclaw Talisman to search.
        for a, nm, src in acts:
            if nm == "Wishclaw Talisman":
                return a

    # --- Draw value off Doom when we have nothing better ---
    if doom_ready and life > 1 and lib >= 2:
        return next(a for a, nm, _ in acts if nm == COMMANDER)

    # --- Ramp (still useful with Doom out) ---
    a = _cast_ramp(entries)
    if a is not None:
        return a

    # --- Discard to strip opponent interaction ---
    for a, nm in entries:
        if nm in DISCARD:
            return a

    # --- Protection ---
    for a, nm in entries:
        if nm in PROTECT:
            return a

    # --- Removal for opponent threats ---
    best = None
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
    if best is not None and best_s >= 200:
        return best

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
        if name in LANDS:
            lands += 1
        elif name in RAMP:
            ramp += 1
            if name in ("Sol Ring", "Dark Ritual", "Lotus Petal", "Cabal Ritual"):
                ramp += 1
        if name in TUTOR:
            tutor += 1
        rows.append((hid, name))
    keep = (2 <= lands <= 5) and (ramp >= 1 or tutor >= 1)
    if keep:
        # Bottom the least useful (non-land, non-ramp, non-tutor) cards.
        def score(r):
            _, nm = r
            if nm in LANDS:
                return 2
            if nm in RAMP or nm in TUTOR:
                return 1
            return 0
        rows.sort(key=score)
        bottom = [r[0] for r in rows[: d["bottom"]]]
        return sdk.mulligan(True, bottom)
    return sdk.mulligan(False)


def decide_attackers(p):
    # Combo deck: never attack. Combat taxes (Propaganda etc.) make declaring
    # attackers risky, and our win comes from Doctor Doom, not combat damage.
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
    if p.kind == "pickOptions":
        if p.purpose == "commandZone":
            for i, opt in enumerate(opts):
                if opt.get("kind") == "yes":
                    return p.pick([i])
                if opt.get("kind") == "destination" and (opt.get("value") or {}).get("zone") == "command":
                    return p.pick([i])
        # Cavern of Souls / creature-type choices: prefer Human for Doctor Doom.
        for i, opt in enumerate(opts):
            if isinstance(opt, dict):
                v = opt.get("value")
                if isinstance(v, str) and v.lower() == "human":
                    return p.pick([i])
                if isinstance(v, dict) and str(v.get("subtype", "")).lower() == "human":
                    return p.pick([i])
        count = min(max(lo, 1), hi, n)
        return p.pick(list(range(count)))
    if p.kind == "pickTargets":
        cmap = sdk.card_map(p.view)
        # Prefer equipping onto Doom.
        for i, opt in enumerate(opts):
            if isinstance(opt, dict) and "object" in opt:
                c = cmap.get(opt["object"])
                if isinstance(c, dict) and c.get("name") == COMMANDER:
                    return p.pick([i])
        enemies = {c.get("id") for c in p.view.get("battlefield", []) if c.get("controller") != p.seat}
        for i, opt in enumerate(opts):
            if isinstance(opt, dict) and opt.get("object") in enemies:
                return p.pick([i])
        count = min(max(lo, 1), hi, n)
        return p.pick(list(range(count)))
    # pickCards
    if p.purpose == "search" and n > 0:
        # Hand put-back (e.g. Brainstorm) rarely matters here; library search first.
        hand_ids = {c.get("id") for c in (p.me.get("hand") or []) if isinstance(c, dict)}
        opts_are_hand = all(isinstance(o, int) and o in hand_ids for o in opts)
        if not opts_are_hand:
            for i, opt in enumerate(opts):
                c = _option_card(p, i)
                name = c.get("name") if isinstance(c, dict) else ""
                if name == CONSULTATION:
                    return p.pick([i])
            for i, opt in enumerate(opts):
                c = _option_card(p, i)
                name = c.get("name") if isinstance(c, dict) else ""
                if name in TUTOR:
                    return p.pick([i])
            for i, opt in enumerate(opts):
                c = _option_card(p, i)
                name = c.get("name") if isinstance(c, dict) else ""
                if name in WIN_PIECES:
                    return p.pick([i])
            # Any card when must pick one (min >= 1).
            if lo >= 1:
                return p.pick([0])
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
            return sdk.name_card("Swamp")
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
