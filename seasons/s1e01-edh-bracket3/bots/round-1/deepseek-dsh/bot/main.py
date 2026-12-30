"""Chulane value-engine bot for 4-player Commander."""
import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk

DEBUG = False
_DBG = 0


def _norm(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def _load_meta():
    try:
        p = Path(__file__).resolve().parent / "meta.json.gz"
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


META = _load_meta()

RAMP = {
    "Sol Ring", "Arcane Signet", "Birds of Paradise", "Noble Hierarch",
    "Avacyn's Pilgrim", "Llanowar Elves", "Elvish Mystic", "Fyndhorn Elves",
    "Arbor Elf", "Paradise Druid", "Elvish Rejuvenator",
    "Wild Growth", "Utopia Sprawl", "Three Visits", "Nature's Lore",
    "Cultivate", "Kodama's Reach", "Growth Spiral", "Explore",
}
REMOVAL = {
    "Swords to Plowshares", "Path to Exile", "Generous Gift", "Beast Within",
    "Cyclonic Rift",
}
COUNTER = {"Counterspell", "Swan Song"}
DEFENSE = {"Ghostly Prison", "Propaganda", "Authority of the Consuls"}
WIPE = {"Wrath of God", "Supreme Verdict", "Fumigate", "Day of Judgment", "Shatter the Sky"}
FINISHER = {
    "Craterhoof Behemoth", "End-Raze Forerunners", "Finale of Devastation",
    "Overwhelming Stampede", "Triumph of the Hordes",
}
PROTECT = set()
COMMANDER = "Chulane, Teller of Tales"


def role_of(name):
    if name == COMMANDER:
        return "commander"
    if name in RAMP:
        return "ramp"
    if name in REMOVAL:
        return "removal"
    if name in COUNTER:
        return "counter"
    if name in DEFENSE:
        return "defense"
    if name in WIPE:
        return "wipe"
    if name in FINISHER:
        return "finisher"
    if name in PROTECT:
        return "protect"
    return "value"


def card_cmc(name):
    m = META.get(name)
    return m["cmc"] if m else 0


def card_kind(name):
    m = META.get(name)
    if not m:
        return ""
    t = m.get("types", "").split("\u2014")[0].strip()
    words = set(t.split())
    for k in ("Creature", "Planeswalker", "Instant", "Sorcery", "Artifact",
              "Enchantment", "Land", "Battle"):
        if k in words:
            return k
    return t


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


# Land color production and tap behaviour: (colors, tap)
# tap: 0 = enters untapped, 1 = check land (maybe tapped), 2 = always tapped
LAND_INFO = {
    "Forest": ("G", 0), "Island": ("U", 0), "Plains": ("W", 0),
    "Command Tower": ("WUG", 0), "Exotic Orchard": ("WUG", 0),
    "Reflecting Pool": ("WUG", 0), "City of Brass": ("WUG", 0),
    "Mana Confluence": ("WUG", 0),
    "Breeding Pool": ("GU", 0), "Hallowed Fountain": ("WU", 0),
    "Temple Garden": ("GW", 0),
    "Yavimaya Coast": ("GU", 0), "Adarkar Wastes": ("WU", 0),
    "Brushland": ("GW", 0),
    "Rejuvenating Springs": ("GU", 0), "Sea of Clouds": ("WU", 0),
    "Bountiful Promenade": ("GW", 0),
    "Otawara, Soaring City": ("U", 0), "Boseiju, Who Endures": ("G", 0),
    "Eiganjo, Seat of the Empire": ("W", 0),
    "Hinterland Harbor": ("GU", 1), "Glacial Fortress": ("WU", 1),
    "Sunpetal Grove": ("GW", 1),
    "Spara's Headquarters": ("WUG", 2),
}


def _pick_land(lands, p):
    cmap = sdk.card_map(p.view)
    have = set()
    for c in p.view.get("battlefield", []):
        if c.get("controller") == p.seat and not c.get("tapped"):
            info = LAND_INFO.get(c.get("name"))
            if info:
                have.update(info[0])
    best = None
    best_score = -100
    for a in lands:
        card = cmap.get(a.get("card"))
        name = card.get("name") if isinstance(card, dict) else ""
        info = LAND_INFO.get(name)
        if info is None:
            score = 0
        else:
            colors, tap = info
            score = -tap * 3
            for ch in colors:
                if ch not in have:
                    score += 2
            if "G" in colors:
                score += 1
        if score > best_score:
            best_score = score
            best = a
    return best


def _my_creatures(p):
    return [c for c in p.view.get("battlefield", []) if c.get("controller") == p.seat]


def _opp_creatures(p):
    return [c for c in p.view.get("battlefield", []) if c.get("controller") != p.seat]


def _threat_score(card):
    if not isinstance(card, dict):
        return 0
    name = card.get("name", "")
    kind = card_kind(name)
    if kind == "Planeswalker":
        return 1000 + _int(card.get("loyalty"))
    if kind == "Creature":
        p = _int(card.get("power"))
        t = _int(card.get("toughness"))
        s = p * 3 + t
        if p >= 4:
            s += 8
        kws = {_norm(k) for k in sdk.keyword_names(card)}
        for kw in ("Flying", "Trample", "Deathtouch", "Menace", "DoubleStrike",
                   "FirstStrike", "Infect", "Annihilator", "Indestructible", "Lifelink"):
            if _norm(kw) in kws:
                s += 10
        return s
    if kind == "Land":
        return 2
    if kind in ("Instant", "Sorcery"):
        return 60 + card_cmc(name) * 2
    return 20 + card_cmc(name) * 2


def _cast_entries(p):
    cmap = sdk.card_map(p.view)
    entries = []
    for a in p.actions("cast"):
        card = cmap.get(a.get("card"))
        name = card.get("name") if isinstance(card, dict) else None
        entries.append((a, name, role_of(name) if name else "value"))
    return entries


def _best_removal(entries, p):
    cmap = sdk.card_map(p.view)
    best = None
    best_score = 0
    for a, name, role in entries:
        if role != "removal":
            continue
        for t in sdk.action_targets(a):
            if isinstance(t, dict) and "object" in t:
                card = cmap.get(t["object"])
                if isinstance(card, dict) and card.get("controller") != p.seat:
                    s = _threat_score(card)
                    if s > best_score:
                        best_score = s
                        best = a
    return best


def _top_opp_threat(entries, p):
    cmap = sdk.card_map(p.view)
    best = 0
    for a, name, role in entries:
        if role != "removal":
            continue
        for t in sdk.action_targets(a):
            if isinstance(t, dict) and "object" in t:
                card = cmap.get(t["object"])
                if isinstance(card, dict) and card.get("controller") != p.seat:
                    best = max(best, _threat_score(card))
    return best


def decide_priority(p):
    global _DBG
    view = p.view
    my_turn = view.get("active") == p.seat
    step = view.get("step")
    if DEBUG and my_turn and step in ("main1", "main2") and _DBG < 12:
        _DBG += 1
        bf = [{"n": c.get("name"), "t": c.get("tapped")} for c in view.get("battlefield", []) if c.get("controller") == p.seat]
        print(json.dumps({"t": view.get("turn"), "step": step,
                          "hand": sorted(c.get("name") for c in (p.me.get("hand") or []) if isinstance(c, dict)),
                          "bf": bf,
                          "pool": p.me.get("manaPool"),
                          "n_land": len(p.actions("playLand")),
                          "n_cast": len(p.actions("cast")),
                          "cast": sorted({sdk.card_map(view).get(a.get("card"), {}).get("name") for a in p.actions("cast")})},
                         ensure_ascii=False), file=sys.stderr, flush=True)
    lands = p.actions("playLand")
    if lands:
        return _pick_land(lands, p)

    entries = _cast_entries(p)
    if not entries:
        return {"kind": "pass"}

    stack = view.get("stack") or []
    opp_spell = next(
        (it for it in stack if it.get("isSpell") and it.get("controller") != p.seat),
        None,
    )

    # 1) Counter opponent's meaningful spells.
    if opp_spell is not None:
        counters = [e for e in entries if e[2] == "counter"]
        if counters:
            src = opp_spell.get("source") or {}
            nm = src.get("name", "")
            if card_cmc(nm) >= 4 or card_kind(nm) == "Planeswalker":
                return counters[0][0]

    my_creatures = _my_creatures(p)

    if not my_turn:
        # On opponents' turns, remove serious threats, otherwise hold.
        removals = [e for e in entries if e[2] == "removal"]
        if removals and _top_opp_threat(removals, p) >= 20:
            pick = _best_removal(removals, p)
            if pick is not None:
                return pick
        return {"kind": "pass"}

    # --- My main phase ---
    for a, name, role in entries:
        if role == "commander":
            return a

    for a, name, role in entries:
        if role == "ramp":
            return a

    # Tax enchantments early to deter being focused down.
    for a, name, role in entries:
        if role == "defense":
            return a

    # Pump finisher when we already have a board.
    fins = [e for e in entries if e[2] == "finisher"]
    if fins and len(my_creatures) >= 2:
        best = None
        best_score = -1
        for a, name, role in fins:
            if name == "Finale of Devastation":
                x = _int((a.get("choices") or {}).get("x"))
                score = 40 + x
            else:
                score = {"Craterhoof Behemoth": 95, "Triumph of the Hordes": 92,
                         "End-Raze Forerunners": 88, "Overwhelming Stampede": 82}.get(name, 50)
            if score > best_score:
                best_score = score
                best = a
        if best is not None:
            return best

    # Value creatures (build the board / trigger Chulane).
    for a, name, role in entries:
        if role == "value":
            return a

    # Removal on real threats.
    removals = [e for e in entries if e[2] == "removal"]
    if removals and _top_opp_threat(removals, p) >= 14:
        pick = _best_removal(removals, p)
        if pick is not None:
            return pick

    # Board wipe only when clearly behind.
    wipes = [e for e in entries if e[2] == "wipe"]
    if wipes:
        my_p = sum(_int(c.get("power")) for c in my_creatures)
        opp_p = sum(_int(c.get("power")) for c in _opp_creatures(p))
        per = defaultdict(int)
        for c in _opp_creatures(p):
            per[c.get("controller")] += _int(c.get("power"))
        biggest = max(per.values(), default=0)
        if opp_p > my_p + 3 or biggest >= 8:
            return wipes[0][0]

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
    creatures = 0
    rows = []
    for hid in hand_ids:
        c = cmap.get(hid)
        name = c.get("name") if isinstance(c, dict) else ""
        kind = card_kind(name)
        cmc = card_cmc(name)
        if kind == "Land":
            lands += 1
        elif name in RAMP:
            ramp += 1
        elif kind == "Creature" and cmc <= 4:
            creatures += 1
        rows.append((hid, cmc, name))
    keep = (2 <= lands <= 5) and (ramp >= 1 or creatures >= 2)
    if keep:
        rows.sort(key=lambda r: -r[1])
        bottom = [r[0] for r in rows[: d["bottom"]]]
        return sdk.mulligan(True, bottom)
    return sdk.mulligan(False)


def _should_attack(card):
    # Goad / "must attack" is not exposed in CardView, so attack with every
    # eligible creature to avoid an illegal-declaration forfeit.
    return True


def decide_attackers(p):
    global _DBG
    d = p.decision
    candidates = d.get("candidates") or []
    if not candidates:
        return sdk.attack([])
    if DEBUG and _DBG < 20:
        _DBG += 1
        print(json.dumps({"LA": p.view.get("legalActions"),
                          "BF": [c for c in p.view.get("battlefield", [])],
                          "d": d}, ensure_ascii=False, default=str)[:6000],
              file=sys.stderr, flush=True)
    life = {s["id"]: s["life"] for s in p.view.get("seats", []) if not s.get("lost")}
    enemies = [sid for sid in life if sid != p.seat]
    if not enemies:
        return sdk.attack([])
    target = min(enemies, key=lambda sid: life[sid])
    cmap = sdk.card_map(p.view)
    legal = {}
    if p.attacks is not None:
        for c, t in p.attacks:
            legal.setdefault(c, []).append(t)
    pairs = []
    for cid in candidates:
        card = cmap.get(cid)
        if not isinstance(card, dict):
            continue
        if not _should_attack(card):
            continue
        defenders = legal.get(cid) or d.get("defenders") or []
        enemy_t = [t for t in defenders if isinstance(t, dict)
                   and t.get("player") in enemies]
        if not enemy_t:
            continue
        chosen = None
        for t in enemy_t:
            if t.get("player") == target:
                chosen = t
                break
        if chosen is None:
            chosen = enemy_t[0]
        pairs.append((cid, chosen))
    return sdk.attack(pairs)


def decide_blockers(p):
    d = p.decision
    attackers = list(d.get("attackers") or [])
    if not attackers:
        return sdk.block([])
    cmap = sdk.card_map(p.view)
    legal = {}
    if p.blocks is not None:
        for b, a in p.blocks:
            legal.setdefault(b, []).append(a)
    my_life = p.me.get("life", 0)
    pairs = []
    used = set()

    def _blockers_for(aid):
        cands = d.get("candidates") or []
        out = []
        for b in cands:
            if b in used:
                continue
            if legal.get(b) is not None and aid not in legal.get(b, []):
                continue
            out.append(b)
        return out

    # Block lethal attackers first.
    for aid in attackers:
        ac = cmap.get(aid)
        if not isinstance(ac, dict):
            continue
        ap = _int(ac.get("power"))
        if ap >= my_life and my_life > 0:
            blockers = _blockers_for(aid)
            if sdk.has_keyword(ac, "Menace"):
                if len(blockers) >= 2:
                    chosen = blockers[:2]
                    pairs.extend((b, aid) for b in chosen)
                    used.update(chosen)
            elif blockers:
                blockers.sort(key=lambda b: _int(cmap.get(b, {}).get("toughness")), reverse=True)
                b = blockers[0]
                pairs.append((b, aid))
                used.add(b)

    # Then value trades where our blocker survives.
    for aid in attackers:
        ac = cmap.get(aid)
        if not isinstance(ac, dict):
            continue
        ap = _int(ac.get("power"))
        for b in _blockers_for(aid):
            bc = cmap.get(b)
            if not isinstance(bc, dict):
                continue
            bt = _int(bc.get("toughness")) - _int(bc.get("damage"))
            if bt > ap:
                pairs.append((b, aid))
                used.add(b)
                break
    return sdk.block(pairs)


def _option_card(p, i):
    opt = p.options[i]
    if isinstance(opt, int):
        return sdk.card_map(p.view).get(opt)
    if isinstance(opt, dict):
        return opt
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
        count = min(max(lo, 1), hi, n)
        return p.pick(list(range(count)))
    if p.kind == "pickTargets":
        cmap = sdk.card_map(p.view)
        enemies = {c.get("id") for c in p.view.get("battlefield", []) if c.get("controller") != p.seat}
        for i, opt in enumerate(opts):
            if isinstance(opt, dict) and opt.get("object") in enemies:
                return p.pick([i])
        count = min(max(lo, 1), hi, n)
        return p.pick(list(range(count)))
    # pickCards
    if p.purpose == "search" and n > 0:
        # Prefer tutoring a finisher (Finale of Devastation / Recruiter).
        for i, opt in enumerate(opts):
            c = _option_card(p, i)
            name = c.get("name") if isinstance(c, dict) else ""
            if name in FINISHER:
                return p.pick([i])
        # Otherwise prefer the biggest creature.
        best_i = None
        best_p = -1
        for i, opt in enumerate(opts):
            c = _option_card(p, i)
            if isinstance(c, dict):
                pw = _int(c.get("power"))
                if pw > best_p:
                    best_p = pw
                    best_i = i
        if best_i is not None and lo >= 1:
            return p.pick([best_i])
    count = min(hi, n)
    if lo == 0:
        count = min(hi, max(1, n))
    return p.pick(list(range(count)))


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


def _name_card(p):
    f = p.decision.get("filter")
    if f is None:
        return sdk.name_card("Forest")
    want_type = ""
    if isinstance(f, dict):
        base = str(f.get("base") or "")
        props = f.get("props")
        hints = []
        if isinstance(props, dict):
            hints.append(str(props.get("type") or props.get("types") or props.get("cardType") or ""))
        elif isinstance(props, list):
            hints += [str(x) for x in props if isinstance(x, str)]
        if base and base != "Card":
            hints.append(base)
        for alt in (f.get("alts") or []):
            if not isinstance(alt, dict):
                continue
            b = str(alt.get("base") or "")
            if b and b != "Card":
                hints.append(b)
            pp = alt.get("props")
            if isinstance(pp, list):
                hints += [str(x) for x in pp if isinstance(x, str)]
        for h in hints:
            low = _norm(h)
            if low in ("land", "basic", "basicland", "basiclandtype"):
                return sdk.name_card("Forest")
            for k in ("Creature", "Instant", "Sorcery", "Artifact",
                      "Enchantment", "Planeswalker", "Land", "Battle"):
                if _norm(k) == low:
                    want_type = k
                    break
            if want_type:
                break
    if want_type:
        for nm in META.keys():
            if _norm(want_type) not in _norm(card_kind(nm)):
                continue
            return sdk.name_card(nm)
    return sdk.name_card("Counterspell")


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
