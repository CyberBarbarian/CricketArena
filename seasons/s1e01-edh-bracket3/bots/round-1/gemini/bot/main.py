"""Championship Bracket 3 strategy for Winota, Joiner of Forces (4-seat Commander)."""
import gzip
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk

_HERE = Path(__file__).resolve().parent
_CAT_PATH = _HERE / "catalog.json.gz"
CATALOG: dict[str, list[int]] = (
    json.loads(gzip.decompress(_CAT_PATH.read_bytes()).decode("utf-8"))
    if _CAT_PATH.is_file()
    else {}
)

# Precomputed 32-bit functional flags across all 32,497 playable cards
F_LAND         = 1 << 0
F_CREATURE     = 1 << 1
F_ARTIFACT     = 1 << 2
F_ENCHANTMENT  = 1 << 3
F_PLANESWALKER = 1 << 4
F_INSTANT      = 1 << 5
F_SORCERY      = 1 << 6
F_LEGENDARY    = 1 << 7
F_ELF          = 1 << 8
F_WOLF         = 1 << 9
F_HUMAN        = 1 << 10
F_NINJA        = 1 << 11
F_CHANGELING   = 1 << 12
F_WIPE_DESTROY = 1 << 13
F_WIPE_BYPASS  = 1 << 14
F_COUNTERSPELL = 1 << 15
F_SPOT_REMOVAL = 1 << 16
F_DRAW_ENGINE  = 1 << 17
F_RAMP         = 1 << 18
F_TUTOR        = 1 << 19
F_GC           = 1 << 20
F_STAX_CMD     = 1 << 21
F_STAX_SEARCH  = 1 << 22
F_STAX_ETB_LIB = 1 << 23
F_STAX_ACT     = 1 << 24
F_STAX_CAST    = 1 << 25
F_STAX_DRAW    = 1 << 26
F_TAPPED_LAND  = 1 << 27
F_MUST_ATK     = 1 << 28
F_GOAD_SRC     = 1 << 29
F_ATK_TAX      = 1 << 30
F_LURE         = 1 << 31

COMMANDER_NAME = "Winota, Joiner of Forces"

ROCKS = frozenset({
    "Sol Ring", "Arcane Signet", "Boros Signet", "Talisman of Conviction",
    "Fellwar Stone", "Mind Stone", "Liquimetal Torque", "Ornithopter of Paradise",
})

ZERO_DROPS = frozenset({
    "Rograkh, Son of Rohgahh", "Ornithopter", "Memnite", "Phyrexian Walker",
})

TOKEN_HUMANS = frozenset({
    "Loyal Apprentice", "Voice of Victory", "Anim Pakal, Thousandth Moon", "Seasoned Pyromancer",
})

FETCHLANDS = frozenset({
    "Arid Mesa", "Windswept Heath", "Wooded Foothills", "Flooded Strand",
    "Bloodstained Mire", "Scalding Tarn", "Marsh Flats",
})

ALL_PROTECTION = frozenset({
    "Teferi's Protection", "Clever Concealment", "Flawless Maneuver",
    "Flare of Fortitude", "Deflecting Swat",
})

SPOT_REMOVAL = frozenset({
    "Swords to Plowshares", "Path to Exile", "Generous Gift",
})

EXILE_OR_BOUNCE = frozenset({
    "Swords to Plowshares", "Path to Exile", "Resculpt", "Cyclonic Rift",
    "Otawara, Soaring City", "Farewell", "Anguished Unmaking", "Void Rend",
    "Despark", "Winds of Abandon", "Toxic Deluge", "Sink into Stupor",
    "Reality Shift", "Chain of Vapor", "Solitude", "Skyclave Apparition",
})

_LAST_ANIMATE_TURN = -1


def cinfo(name: str) -> tuple[int, int, int]:
    entry = CATALOG.get(name)
    if entry is None:
        return (3, 0, 0)
    return (entry[0], entry[1], entry[2] if len(entry) > 2 else 0)


def get_counter(card: dict, needle: str) -> int:
    """Safely sum matching counters even when SA-engine uses dict counter keys."""
    total = 0
    target = needle.lower()
    for entry in card.get("counters") or ():
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            k, v = entry[0], entry[1]
            ks = json.dumps(k, ensure_ascii=False).lower() if isinstance(k, dict) else str(k).lower()
            if target in ks:
                try:
                    total += int(v)
                except (TypeError, ValueError):
                    pass
    return total


def is_land_name(name: str) -> bool:
    return bool(cinfo(name)[1] & F_LAND)


def is_creature(card: dict) -> bool:
    if cinfo(card.get("name") or "")[1] & F_CREATURE:
        return True
    return card.get("power") is not None and card.get("toughness") is not None


def is_human(card: dict) -> bool:
    name = card.get("name") or ""
    if cinfo(name)[1] & F_HUMAN:
        return True
    return "human" in name.lower()


def score_enemy_threat(card: dict, stax_flags: int = 0) -> float:
    name = card.get("name") or ""
    cmc, fl, _ = cinfo(name)
    if fl & F_LAND:
        return 55.0 if name in ("Glacial Chasm", "The Tabernacle at Pendrell Vale") else 0.0
    if card.get("token") and is_creature(card):
        p_tok = float(card.get("power") or 0)
        return p_tok * 1.5
    sc = float(cmc) * 1.8 + 4.0
    if fl & stax_flags:
        sc += 80.0
    if fl & (F_STAX_CMD | F_STAX_ETB_LIB | F_ATK_TAX | F_STAX_ACT):
        sc += 38.0
    if fl & F_GC:
        sc += 26.0
    if fl & F_DRAW_ENGINE:
        sc += 16.0
    if name in (
        "Voja, Jaws of the Conclave", "Winota, Joiner of Forces",
        "Kinnan, Bonder Prodigy", "Yuriko, the Tiger's Shadow",
        "Tivit, Seller of Secrets", "Seedborn Muse", "Consecrated Sphinx",
        "Drannith Magistrate", "Containment Priest", "Grafdigger's Cage",
        "Humility", "Propaganda", "Ghostly Prison", "Bolas's Citadel",
        "Rhystic Study", "Smothering Tithe", "Korvold, Fae-Cursed King",
        "Jodah, the Unifier", "Najeela, the Blade-Blossom",
    ):
        sc += 38.0
    if is_creature(card):
        sc += float(card.get("power") or 0) * 2.0 + float(card.get("toughness") or 0) * 0.8
    return sc


def decide_mulligan(p: sdk.Prompt) -> dict:
    d = p.decision
    hand_ids = list(d["hand"])
    bottom_n = int(d.get("bottom", 0))
    taken = int(d.get("taken", 0))
    if bottom_n >= len(hand_ids) or taken >= 4:
        return sdk.mulligan(True, hand_ids[:bottom_n])

    cmap = sdk.card_map(p.view)
    names = [cmap.get(cid, {}).get("name", "") for cid in hand_ids]
    lands = [n for n in names if is_land_name(n)]
    rocks = [n for n in names if n in ROCKS]
    non_humans = [
        n for n in names
        if not is_land_name(n)
        and (
            ((cinfo(n)[1] & F_CREATURE) and not (cinfo(n)[1] & F_HUMAN) and cinfo(n)[0] <= 2)
            or n in TOKEN_HUMANS
        )
    ]

    keep = False
    if bottom_n == 0 and taken == 0:
        if 2 <= len(lands) <= 4 and len(non_humans) >= 1 and (len(rocks) >= 1 or len(lands) >= 3 or len(non_humans) >= 2):
            keep = True
    elif taken == 1:
        if 2 <= len(lands) <= 4 and (len(non_humans) + len(rocks) >= 1):
            keep = True
        elif len(lands) == 5 and len(non_humans) >= 1:
            keep = True
    elif taken == 2:
        keep = 2 <= len(lands) <= 5
    else:
        keep = len(lands) >= 1

    if not keep:
        return sdk.mulligan(False)
    if bottom_n == 0:
        return sdk.mulligan(True, [])

    # Bottom 4-7 CMC Human flip payoffs so they stay in library for Winota to cheat into play for free!
    scored = []
    l_seen = 0
    for cid, nm in zip(hand_ids, names):
        cmc, fl, _ = cinfo(nm)
        if fl & F_LAND:
            l_seen += 1
            sc = 105.0 - l_seen * 4.0 if l_seen <= 3 else 12.0 - l_seen
        elif nm in ROCKS:
            sc = 102.0 - cmc * 3.0
        elif nm in ZERO_DROPS or (cmc <= 2 and (fl & F_CREATURE) and not (fl & F_HUMAN)):
            sc = 98.0 - cmc * 3.0
        elif nm in TOKEN_HUMANS or nm == "Drannith Magistrate":
            sc = 86.0 - cmc * 2.0
        elif (fl & F_HUMAN) and cmc >= 4:
            sc = 5.0 - cmc
        elif nm in ALL_PROTECTION:
            sc = 55.0
        else:
            sc = 60.0 - cmc * 4.0
        scored.append((sc, cid))
    scored.sort(key=lambda x: x[0])
    return sdk.mulligan(True, [cid for _, cid in scored[:bottom_n]])


def handle_stack_emergency(
    p: sdk.Prompt,
    cmap: dict[int, dict],
    my_bf: list[dict],
    spells: list[dict],
    activates: list[dict],
) -> dict | None:
    stack = p.view.get("stack") or []
    if not stack:
        return None
    top = stack[-1]
    if top.get("controller") == p.seat:
        return None
    src = top.get("source") or {}
    sname = src.get("name") or ""
    _, sfl, _ = cinfo(sname)

    my_bf_ids = {c["id"] for c in my_bf}
    my_creatures = [c for c in my_bf if is_creature(c)]
    winota_ids = {c["id"] for c in my_bf if c.get("name") == COMMANDER_NAME}
    my_stack_ids = {(it.get("source") or {}).get("id") for it in stack[:-1] if it.get("controller") == p.seat}

    targets_winota = False
    targets_my_spell = False
    targets_me = False
    for grp in top.get("targets") or []:
        for t in (grp if isinstance(grp, list) else [grp]):
            if isinstance(t, dict):
                if t.get("object") in winota_ids:
                    targets_winota = True
                elif t.get("object") in my_stack_ids:
                    targets_my_spell = True
                if t.get("player") == p.seat:
                    targets_me = True

    worth = bool(winota_ids) or len(my_creatures) >= 4
    wipe_bypass = bool(sfl & F_WIPE_BYPASS) and worth
    wipe_destroy = bool(sfl & F_WIPE_DESTROY) and worth
    is_exile = sname in EXILE_OR_BOUNCE or bool(sfl & F_WIPE_BYPASS)

    by_name: dict[str, list[dict]] = {}
    for act in spells:
        by_name.setdefault(cmap.get(act["card"], {}).get("name", ""), []).append(act)

    # Sort Flare of Fortitude options so we NEVER sacrifice Winota or core multipliers!
    def flare_sac_cost(act: dict) -> int:
        sacs = (act.get("choices") or {}).get("sacrifice") or []
        if not sacs:
            return 0  # Paid with mana!
        cost = 0
        for sid in sacs:
            snm = cmap.get(sid, {}).get("name", "")
            if snm == COMMANDER_NAME:
                cost += 1000
            elif snm in ("Angrath's Marauders", "Blade Historian", "Greymond, Avacyn's Stalwart", "Myrel, Shield of Argive", "Drannith Magistrate", "Goldnight Commander"):
                cost += 200
            elif snm in ("Lena, Selfless Champion", "Grand Abolisher", "Silverwing Squadron"):
                cost += 80
            else:
                cost += 10
        return cost

    safe_flares = sorted(by_name.get("Flare of Fortitude", []), key=flare_sac_cost)
    non_winota_flares = [a for a in safe_flares if flare_sac_cost(a) < 1000]

    if targets_winota or targets_my_spell:
        if "Deflecting Swat" in by_name:
            for act in by_name["Deflecting Swat"]:
                targs = sdk.action_targets(act)
                if not any(t.get("object") in my_bf_ids or t.get("player") == p.seat for t in targs):
                    return act
            return by_name["Deflecting Swat"][0]
        if targets_winota:
            for act in activates:
                sn = cmap.get(act["source"], {}).get("name", "")
                if sn in ("Giver of Runes", "Skrelv, Defector Mite"):
                    targs = sdk.action_targets(act)
                    if any(t.get("object") in winota_ids for t in targs):
                        return act

    if wipe_bypass:
        for sh in ("Clever Concealment", "Teferi's Protection"):
            if sh in by_name:
                return by_name[sh][0]
        if non_winota_flares and sname not in ("Cyclonic Rift", "Farewell", "Toxic Deluge", "Winds of Abandon", "Sunfall"):
            return non_winota_flares[0]
        return None

    if wipe_destroy:
        if "Flawless Maneuver" in by_name:
            return by_name["Flawless Maneuver"][0]
        if non_winota_flares:
            return non_winota_flares[0]
        for act in activates:
            if cmap.get(act["source"], {}).get("name") in ("Selfless Spirit", "Boromir, Warden of the Tower", "Lena, Selfless Champion"):
                return act
        for sh in ("Clever Concealment", "Teferi's Protection"):
            if sh in by_name:
                return by_name[sh][0]

    if targets_winota:
        if non_winota_flares:
            return non_winota_flares[0]
        if not is_exile:
            if "Flawless Maneuver" in by_name:
                return by_name["Flawless Maneuver"][0]
            for act in activates:
                if cmap.get(act["source"], {}).get("name") in ("Selfless Spirit", "Boromir, Warden of the Tower", "Lena, Selfless Champion"):
                    return act
        for sh in ("Clever Concealment", "Teferi's Protection"):
            if sh in by_name:
                return by_name[sh][0]

    if targets_me and int(p.me.get("life", 40)) <= 10 and sname not in ("Deep Analysis", "Compulsive Research", "Sign in Blood"):
        if "Teferi's Protection" in by_name:
            return by_name["Teferi's Protection"][0]
        if non_winota_flares and int(p.me.get("life", 40)) <= 7:
            return non_winota_flares[0]
    return None


def decide_priority(p: sdk.Prompt) -> dict:
    global _LAST_ANIMATE_TURN
    cmap = sdk.card_map(p.view)
    bf = p.view.get("battlefield") or []
    my_bf = [c for c in bf if c.get("controller") == p.seat]
    enemy_bf = [c for c in bf if c.get("controller") != p.seat]
    my_life = int(p.me.get("life", 40))
    turn = int(p.view.get("turn", 1))
    step = p.view.get("step") or ""
    is_my_turn = p.view.get("active") == p.seat
    in_main1 = is_my_turn and step == "main1"
    in_main2 = is_my_turn and step == "main2"
    in_any_main = in_main1 or in_main2

    spells = p.actions("cast")
    activates = p.actions("activate")

    em = handle_stack_emergency(p, cmap, my_bf, spells, activates)
    if em is not None:
        return em

    winota_on_bf = [c for c in my_bf if c.get("name") == COMMANDER_NAME]
    winota_in_cmd = any(c.get("name") == COMMANDER_NAME for c in (p.me.get("command") or []))
    enemy_search_stax = any(cinfo(c.get("name", ""))[1] & F_STAX_SEARCH for c in enemy_bf)
    stax_flags = F_STAX_ETB_LIB | F_ATK_TAX | (F_STAX_CMD if winota_in_cmd else 0)

    # 1. Land drops
    lands = p.actions("playLand")
    if lands:
        def l_pri(act: dict) -> tuple[int, str]:
            nm = cmap.get(act["card"], {}).get("name", "")
            if nm == "Cavern of Souls":
                return (0, nm)
            if nm == "Command Tower":
                return (1, nm)
            if nm in FETCHLANDS and not enemy_search_stax and my_life > 2:
                return (2, nm)
            if nm in ("Mutavault", "Blinkmoth Nexus"):
                return (4, nm)
            if not (cinfo(nm)[1] & F_TAPPED_LAND):
                return (3, nm)
            return (5, nm)

        lands.sort(key=l_pri)
        return lands[0]

    # 2. Safe fetchland cracking (never suicide at low life, never feed Opposition Agent!)
    if my_life > 2 and not enemy_search_stax:
        for act in activates:
            if cmap.get(act["source"], {}).get("name", "") in FETCHLANDS:
                return act

    # 3. Equip Lightning Greaves to Winota immediately
    if in_any_main and winota_on_bf:
        wid = winota_on_bf[0]["id"]
        for act in activates:
            src = cmap.get(act["source"], {})
            if src.get("name") == "Lightning Greaves" and src.get("attachedTo") != wid:
                targs = sdk.action_targets(act)
                if len(targs) == 1 and targs[0].get("object") == wid:
                    return act

    # 4. Cast proactive & interactive spells FIRST before spending leftover mana on manlands!
    best_spell = None
    best_sc = -1.0
    for act in spells:
        card = cmap.get(act["card"], {})
        name = card.get("name", "")
        cmc, fl, _ = cinfo(name)
        targs = sdk.action_targets(act)

        if name in ALL_PROTECTION:
            continue

        if name in SPOT_REMOVAL:
            if is_my_turn and not in_any_main:
                continue
            if not targs:
                continue
            bad = False
            max_t = 0.0
            hits_stax = False
            for t in targs:
                oid = t.get("object")
                tc = cmap.get(oid, {})
                if oid is None or tc.get("controller") == p.seat or is_land_name(tc.get("name", "")):
                    bad = True
                    break
                if cinfo(tc.get("name", ""))[1] & stax_flags:
                    hits_stax = True
                # Do not throw away removal into Ward unless we have spare mana!
                if sdk.has_keyword(tc, "ward"):
                    untapped_srcs = sum(
                        1 for c in my_bf
                        if not c.get("tapped") and (is_land_name(c.get("name", "")) or c.get("name") in ROCKS)
                    )
                    if untapped_srcs < cmc + 2:
                        bad = True
                        break
                max_t = max(max_t, score_enemy_threat(tc, stax_flags))
            if bad:
                continue
            if hits_stax:
                sc = 130.0
            elif not is_my_turn and max_t >= 38.0:
                sc = 78.0 + min(30.0, max_t * 0.4)
            elif is_my_turn and max_t >= 58.0:
                sc = 70.0 + min(25.0, max_t * 0.3)
            else:
                continue
            if sc > best_sc:
                best_sc, best_spell = sc, act
            continue

        if name in ("Skyclave Apparition", "Witch Enchanter"):
            if any(cmap.get(t.get("object"), {}).get("controller") == p.seat for t in targs if "object" in t):
                continue

        # Winota in main1 is TOP PRIORITY!
        if name == COMMANDER_NAME:
            sc = 120.0 if in_main1 else 112.0
        elif name in ("Drannith Magistrate", "Grand Abolisher", "Voice of Victory", "Myrel, Shield of Argive", "Sol Ring"):
            sc = 115.0 - cmc
        elif name in ROCKS:
            sc = 106.0 - cmc * 2.0
        elif name in ZERO_DROPS or name in TOKEN_HUMANS or ((fl & F_CREATURE) and not (fl & F_HUMAN) and cmc <= 3):
            sc = 102.0 - cmc * 1.5
        elif name in ("The One Ring", "Lightning Greaves", "Esper Sentinel"):
            sc = 96.0 - cmc
        else:
            sc = 78.0 - cmc * 1.5

        if sc > best_sc:
            best_sc, best_spell = sc, act

    if best_spell is not None:
        return best_spell

    # 5. Animate Blinkmoth Nexus / Mutavault ONLY after main1 spells are cast AND >= 2 untapped mana sources exist (so manland stays untapped to attack!)
    if in_main1 and winota_on_bf and not (p.view.get("stack") or []) and _LAST_ANIMATE_TURN != turn:
        untapped_srcs = sum(
            1 for c in my_bf
            if not c.get("tapped") and (is_land_name(c.get("name", "")) or c.get("name") in ROCKS)
        )
        if untapped_srcs >= 2:
            for act in activates:
                src = cmap.get(act["source"], {})
                if src.get("name") in ("Blinkmoth Nexus", "Mutavault") and not is_creature(src) and not src.get("tapped"):
                    _LAST_ANIMATE_TURN = turn
                    return act

    # 6. Value activations: The One Ring, Knight-Captain of Eos fog, Sunbaked Canyon late draw
    for act in activates:
        src = cmap.get(act["source"], {})
        sname = src.get("name", "")
        if sname == "The One Ring":
            if not src.get("tapped") and (get_counter(src, "burden") <= 3 or my_life >= 18):
                return act
        if sname == "Knight-Captain of Eos" and not is_my_turn and step in ("declareAttackers", "declareBlockers"):
            enemy_atk_pow = sum(max(0, int(c.get("power") or 0)) for c in enemy_bf if is_creature(c) and c.get("tapped"))
            if enemy_atk_pow >= max(14, my_life - 4):
                return act
        if sname == "Sunbaked Canyon":
            my_lands_cnt = sum(1 for c in my_bf if is_land_name(c.get("name", "")))
            if my_lands_cnt >= 6 and my_life >= 16 and len(p.me.get("hand") or []) <= 1 and (not is_my_turn or in_main2):
                return act

    return {"kind": "pass"}


def decide_attackers(p: sdk.Prompt) -> dict:
    d = p.decision
    cmap = sdk.card_map(p.view)
    bf = p.view.get("battlefield") or []
    seats = {s["id"]: s for s in (p.view.get("seats") or []) if not s.get("lost") and s["id"] != p.seat}
    if not seats:
        return sdk.attack([])
    candidates = list(d.get("candidates") or [])
    if not candidates:
        return sdk.attack([])

    my_bf = [c for c in bf if c.get("controller") == p.seat]
    has_winota = any(c.get("name") == COMMANDER_NAME for c in my_bf)
    has_historian = any(c.get("name") == "Blade Historian" for c in my_bf)
    has_marauders = any(c.get("name") == "Angrath's Marauders" for c in my_bf)

    goad_possible = any(
        c.get("owner") != p.seat and c.get("controller") != p.seat and (cinfo(c.get("name", ""))[1] & F_GOAD_SRC)
        for c in cmap.values()
    )
    taxed_opps = {
        sid for sid in seats
        if any(c.get("controller") == sid and (cinfo(c.get("name", ""))[1] & F_ATK_TAX) for c in bf)
    }
    opp_blockers = {
        sid: [c for c in bf if c.get("controller") == sid and is_creature(c) and not c.get("tapped")]
        for sid in seats
    }
    opp_blk_pow_sum = {
        sid: sum(max(0, int(b.get("power") or 0)) for b in opp_blockers[sid])
        for sid in seats
    }
    opp_blk_tgh_sum = {
        sid: sum(max(1, int(b.get("toughness") or 0) - int(b.get("damage") or 0)) for b in opp_blockers[sid])
        for sid in seats
    }

    def eff_dmg(cid: int) -> int:
        c = cmap.get(cid, {})
        pw = max(0, int(c.get("power") or 0))
        mult = (2 if (has_historian or sdk.has_keyword(c, "double strike")) else 1) * (2 if has_marauders else 1)
        return pw * mult

    def opp_pri(sid: int) -> tuple[int, float]:
        untaxed = 0 if sid in taxed_opps else 1
        life = float(seats[sid].get("life", 40))
        threat = sum(score_enemy_threat(c) for c in bf if c.get("controller") == sid)
        return (untaxed, threat * 1.2 - life * 1.5 - opp_blk_pow_sum[sid] * 0.6)

    candidates.sort(key=lambda cid: (0 if is_human(cmap.get(cid, {})) else 1, eff_dmg(cid)), reverse=True)
    assigned_dmg = {sid: 0.0 for sid in seats}
    pairs = []

    for cid in candidates:
        c = cmap.get(cid, {})
        cname = c.get("name", "")
        _, fl, _ = cinfo(cname)
        human = is_human(c)
        dmg = eff_dmg(cid)
        tgh = max(1, int(c.get("toughness") or 0) - int(c.get("damage") or 0))
        must_atk = goad_possible or bool(fl & F_MUST_ATK) or sdk.has_keyword(c, "goad") or sdk.has_keyword(c, "must attack")

        legal = d.get("defenders") or [] if p.attacks is None else [t for a, t in p.attacks if a == cid]
        ptmap = {t["player"]: t for t in legal if isinstance(t, dict) and t.get("player") in seats}
        if not ptmap:
            continue

        def target_order(sid: int) -> tuple[int, int, int, float]:
            untaxed = 0 if sid in taxed_opps else 1
            need = float(seats[sid].get("life", 40)) * 1.2 + float(opp_blk_tgh_sum[sid]) + 4.0
            not_dead = 1 if assigned_dmg[sid] < need else 0
            safe_swing = 1 if (len(opp_blockers[sid]) == 0 or tgh > opp_blk_pow_sum[sid]) else 0
            return (untaxed, not_dead, safe_swing, opp_pri(sid)[1])

        ordered = sorted(ptmap.keys(), key=target_order, reverse=True)
        chosen = None
        for sid in ordered:
            if sid in taxed_opps and any(o not in taxed_opps for o in ordered):
                continue
            blks = opp_blockers[sid]
            sum_bp = opp_blk_pow_sum[sid]
            evasive = (
                sdk.has_keyword(c, "indestructible")
                or sdk.has_keyword(c, "protection")
                or (sdk.has_keyword(c, "flying") and not any(sdk.has_keyword(b, "flying") or sdk.has_keyword(b, "reach") for b in blks))
            )

            if must_atk:
                chosen = sid
                break
            # NEVER risk Winota herself into lethal multi-blockers (she is Human and doesn't trigger herself!)
            if cname == COMMANDER_NAME:
                if sum_bp < tgh:
                    chosen = sid
                    break
                continue
            # All non-Humans attack when Winota is out to trigger Winota!
            if has_winota and not human:
                if cname in ("Giver of Runes", "Skrelv, Defector Mite") and sum_bp >= tgh and len(pairs) >= 4:
                    continue
                chosen = sid
                break
            if cname in ("Drannith Magistrate", "Grand Abolisher", "Myrel, Shield of Argive", "Boromir, Warden of the Tower", "Blade Historian", "Angrath's Marauders"):
                if sum_bp < tgh or evasive or dmg >= seats[sid].get("life", 40):
                    chosen = sid
                    break
                continue
            if evasive or sum_bp < tgh or len(blks) == 0 or dmg >= 6:
                chosen = sid
                break

        if chosen is None and must_atk:
            untaxed_opts = [s for s in ordered if s not in taxed_opps]
            if untaxed_opts:
                chosen = untaxed_opts[0]

        if chosen is not None:
            pairs.append((cid, ptmap[chosen]))
            assigned_dmg[chosen] += float(dmg) + (4.0 if (has_winota and not human) else 0.0)

    return sdk.attack(pairs)


def decide_blockers(p: sdk.Prompt) -> dict:
    d = p.decision
    cmap = sdk.card_map(p.view)
    attackers = list(d.get("attackers") or [])
    candidates = list(d.get("candidates") or [])
    if not attackers or not candidates:
        return sdk.block([])
    my_life = int(p.me.get("life", 40))
    total_inc = sum(
        max(0, int(cmap.get(a, {}).get("power") or 0))
        * (2 if sdk.has_keyword(cmap.get(a, {}), "double strike") else 1)
        for a in attackers
    )
    must_survive = total_inc >= my_life - 8
    my_creature_cnt = sum(1 for c in (p.view.get("battlefield") or []) if c.get("controller") == p.seat and is_creature(c))

    # Respect Lure ("all creatures able to block do so")
    lure_attackers = [aid for aid in attackers if cinfo(cmap.get(aid, {}).get("name", ""))[1] & F_LURE]
    if lure_attackers:
        aid = lure_attackers[0]
        legal_b = [b for b in candidates if p.blocks is None or [b, aid] in p.blocks]
        if sdk.has_keyword(cmap.get(aid, {}), "menace") and len(legal_b) == 1:
            return sdk.block([])
        return sdk.block([(b, aid) for b in legal_b])

    # Sort non-trample heavy hitters before tramplers of similar power so 1/1 chump tokens prevent maximum damage!
    attackers.sort(
        key=lambda a: (
            int(cmap.get(a, {}).get("power") or 0)
            * (2 if sdk.has_keyword(cmap.get(a, {}), "double strike") else 1)
            - (2 if sdk.has_keyword(cmap.get(a, {}), "trample") else 0)
        ),
        reverse=True,
    )
    used: set[int] = set()
    assigned: dict[int, list[int]] = {}
    for aid in attackers:
        ac = cmap.get(aid, {})
        ap = max(0, int(ac.get("power") or 0)) * (2 if sdk.has_keyword(ac, "double strike") else 1)
        at = max(1, int(ac.get("toughness") or 0) - int(ac.get("damage") or 0))
        a_trample = sdk.has_keyword(ac, "trample")
        a_dt = sdk.has_keyword(ac, "deathtouch")
        is_menace = sdk.has_keyword(ac, "menace")
        legal_b = [
            bid for bid in candidates
            if bid not in used and (p.blocks is None or [bid, aid] in p.blocks)
        ]
        if not legal_b or (is_menace and len(legal_b) < 2):
            continue

        if not is_menace:
            best_b, best_v, best_prev = None, -1e9, 0
            for bid in legal_b:
                bc = cmap.get(bid, {})
                bn = bc.get("name", "")
                bp = max(0, int(bc.get("power") or 0))
                bt = max(1, int(bc.get("toughness") or 0) - int(bc.get("damage") or 0))
                surv = sdk.has_keyword(bc, "indestructible") or (bt > ap and not a_dt)
                kills = bp >= at or sdk.has_keyword(bc, "deathtouch")
                prevented = ap if not a_trample else min(ap, 1 if a_dt else bt)
                vip = bn in (COMMANDER_NAME, "Drannith Magistrate", "Grand Abolisher", "Myrel, Shield of Argive", "Blade Historian", "Angrath's Marauders")
                cheap_token = bool(bc.get("token")) and bp <= 1 and bt <= 1

                if surv and kills:
                    v = 120.0 + prevented * 3.0
                elif surv and prevented >= 2:
                    v = 70.0 + prevented * 2.0
                elif kills and ap >= 6 and not vip:
                    v = 55.0 + prevented * 2.0
                elif cheap_token and my_creature_cnt >= 6 and not a_trample and prevented >= 6:
                    v = 48.0 + prevented * 2.0
                elif must_survive and prevented >= 3 and (bn != COMMANDER_NAME or total_inc >= my_life):
                    v = 30.0 + prevented * 2.5 - (45.0 if vip else 0.0) + (18.0 if bc.get("token") else 0.0)
                else:
                    continue
                if v > best_v:
                    best_v, best_b, best_prev = v, bid, prevented
            if best_b is not None:
                assigned[aid] = [best_b]
                used.add(best_b)
                total_inc -= best_prev
                must_survive = total_inc >= my_life - 8
        else:
            if must_survive and ap >= 4 and len(legal_b) >= 2:
                legal_b.sort(
                    key=lambda bid: (
                        1 if cmap.get(bid, {}).get("name") == COMMANDER_NAME else 0,
                        0 if cmap.get(bid, {}).get("token") else 1,
                        int(cmap.get(bid, {}).get("power") or 0),
                    )
                )
                picks = legal_b[:2]
                prev_m = ap if not a_trample else min(ap, sum(max(1, int(cmap.get(x, {}).get("toughness") or 0) - int(cmap.get(x, {}).get("damage") or 0)) for x in picks))
                if prev_m >= 3:
                    assigned[aid] = picks
                    used.update(picks)
                    total_inc -= prev_m
                    must_survive = total_inc >= my_life - 8

    return sdk.block([(bid, aid) for aid, bids in assigned.items() for bid in bids])


def score_winota_dig_or_tutor(name: str, my_bf: list[dict], enemy_bf: list[dict], my_life: int, purpose: str) -> float:
    cmc, fl, _ = cinfo(name)
    if fl & F_LAND:
        if my_life <= 3:
            return 110.0 if name in ("Plains", "Mountain") else 30.0
        if name == "Sacred Foundry":
            return 115.0
        return 95.0

    my_names = {c.get("name", "") for c in my_bf}
    my_creatures = [c for c in my_bf if is_creature(c)]
    non_human_cnt = sum(1 for c in my_creatures if not is_human(c))

    # Recruiter search puts card into HAND (prefer cheap castable lock/enablers!)
    if purpose == "search":
        if name == "Drannith Magistrate" and "Drannith Magistrate" not in my_names:
            return 148.0
        if name in ("Grand Abolisher", "Voice of Victory") and not (my_names & {"Grand Abolisher", "Myrel, Shield of Argive", "Voice of Victory"}):
            return 145.0
        if name in ("Loyal Apprentice", "Krenko, Tin Street Kingpin", "Selfless Spirit", "Giver of Runes", "Skyclave Apparition"):
            return 142.0 - cmc
        if name == "Blade Historian":
            return 136.0
        if name in ("Rograkh, Son of Rohgahh", "Ornithopter"):
            return 134.0

    # Winota dig puts Human directly onto BATTLEFIELD tapped, attacking, and indestructible!
    if name == "Angrath's Marauders":
        return 155.0 if len(my_creatures) >= 4 else 128.0
    if name == "Blade Historian":
        return 152.0 if "Blade Historian" not in my_names else 95.0
    if name == "Greymond, Avacyn's Stalwart":
        return 150.0
    if name == "Lena, Selfless Champion":
        return 149.0
    if name == "Goldnight Commander":
        return 147.0
    if name == "Myrel, Shield of Argive":
        return 146.0
    if name == "Drannith Magistrate":
        return 145.0 if "Drannith Magistrate" not in my_names else 60.0
    if name == "Evangel of Heliod":
        return 144.0 if non_human_cnt <= 5 else 132.0
    if name == "Silverwing Squadron":
        return 141.0
    if name == "Geist-Honored Monk":
        return 139.0
    if name == "Grand Abolisher":
        return 138.0 if not (my_names & {"Grand Abolisher", "Myrel, Shield of Argive", "Voice of Victory"}) else 85.0
    if name == "Boromir, Warden of the Tower":
        return 136.0
    if name == "Adriana, Captain of the Guard":
        return 135.0
    if name == "Neyali, Suns' Vanguard":
        return 133.0
    if name in ("Knight-Captain of Eos", "Seasoned Pyromancer", "Blade Splicer", "Anim Pakal, Thousandth Moon", "Voice of Victory"):
        return 130.0
    if name == "Witch Enchanter":
        has_t = any(cinfo(c.get("name", ""))[1] & (F_ARTIFACT | F_ENCHANTMENT) for c in enemy_bf)
        return 137.0 if has_t else 90.0
    if name in ("Imperial Recruiter", "Recruiter of the Guard", "Professional Face-Breaker", "Thalia, Heretic Cathar"):
        return 125.0
    return 75.0 + cmc * 3.0


def decide_picks(p: sdk.Prompt) -> dict:
    d = p.decision
    cmap = sdk.card_map(p.view)
    n = len(p.options)
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    if n == 0 or mx == 0:
        return p.pick([])
    bf = p.view.get("battlefield") or []
    my_bf = [c for c in bf if c.get("controller") == p.seat]
    enemy_bf = [c for c in bf if c.get("controller") != p.seat]
    my_life = int(p.me.get("life", 40))
    src_card = cmap.get(d.get("source"), {})

    if p.purpose == "commandZone" and p.kind == "pickOptions":
        for i, o in enumerate(p.options):
            if o.get("kind") == "yes" or (
                o.get("kind") == "destination"
                and isinstance(o.get("value"), dict)
                and o["value"].get("zone") == "command"
            ):
                return p.pick([i])

    if p.kind == "pickOptions":
        for i, o in enumerate(p.options):
            if o.get("kind") == "subtype" and o.get("value") == "Human":
                return p.pick([i])
        if p.purpose == "payCost":
            d_txt = json.dumps(d, ensure_ascii=False).lower()
            if "life" in d_txt or (p.view.get("active") == p.seat and p.view.get("step") == "main1"):
                for i, o in enumerate(p.options):
                    if o.get("kind") == "no":
                        return p.pick([i])
        if mn <= 1 <= mx:
            d_txt = json.dumps(d, ensure_ascii=False).lower()
            bad_yes = any(w in d_txt for w in ("sacrifice", "pay ", "discard")) and src_card.get("controller") != p.seat
            target_kind = "no" if bad_yes else "yes"
            for i, o in enumerate(p.options):
                if o.get("kind") == target_kind:
                    return p.pick([i])

    if p.kind == "pickTargets":
        seats = {s["id"]: s for s in (p.view.get("seats") or []) if not s.get("lost") and s["id"] != p.seat}
        if p.purpose == "attackDefender":
            scored_def = []
            for i, t in enumerate(p.options):
                sid = t.get("player") if isinstance(t, dict) else None
                if sid in seats:
                    taxed = any(c.get("controller") == sid and (cinfo(c.get("name", ""))[1] & F_ATK_TAX) for c in bf)
                    sc = (0.0 if taxed else 100.0) - float(seats[sid].get("life", 40))
                else:
                    sc = 10.0
                scored_def.append((sc, i))
            scored_def.sort(key=lambda x: x[0], reverse=True)
            return p.pick([idx for _, idx in scored_def[:max(1, mn)]])

        d_txt = json.dumps(d, ensure_ascii=False).lower()
        want_friendly = (
            src_card.get("name") not in ("Skyclave Apparition", "Witch Enchanter")
            and any(w in d_txt for w in ("protection", "hexproof", "gains", "+1/+1", "counter on"))
        )
        scored_t = []
        for i, t in enumerate(p.options):
            if isinstance(t, dict) and "object" in t:
                tc = cmap.get(t["object"], {})
                mine = tc.get("controller") == p.seat
                if want_friendly:
                    sc = (150.0 if tc.get("name") == COMMANDER_NAME else 70.0) if mine else -100.0
                else:
                    sc = -200.0 if mine else score_enemy_threat(tc)
                scored_t.append((sc, i))
            elif isinstance(t, dict) and "player" in t:
                sid = t["player"]
                mine = sid == p.seat
                sc = (80.0 if mine else -100.0) if want_friendly else (-200.0 if mine else (100.0 - float(seats.get(sid, {}).get("life", 40))))
                scored_t.append((sc, i))
            else:
                scored_t.append((0.0, i))
        scored_t.sort(key=lambda x: x[0], reverse=True)
        if mn == 0:
            return p.pick([idx for sc, idx in scored_t if sc > 0][:mx])
        return p.pick([idx for _, idx in scored_t[:mn]])

    if p.kind == "pickCards":
        hand_ids = {c["id"] for c in (p.me.get("hand") or [])}
        my_bf_ids = {c["id"] for c in my_bf}
        in_hand = all(oid in hand_ids for oid in p.options)
        on_my_bf = all(oid in my_bf_ids for oid in p.options)
        if p.purpose in ("search", "dig") and not in_hand and not on_my_bf:
            ranked = sorted(
                range(n),
                key=lambda idx: score_winota_dig_or_tutor(
                    cmap.get(p.options[idx], {}).get("name", ""), my_bf, enemy_bf, my_life, p.purpose or "dig"
                ),
                reverse=True,
            )
            cnt = min(n, mx, max(mn, 1))
            return p.pick(ranked[:cnt])
        if p.purpose in ("cleanupDiscard", "discard"):
            # Discard 5-7 CMC Human flip targets before cheap enablers/protection!
            ranked = sorted(
                range(n),
                key=lambda idx: (
                    1 if cmap.get(p.options[idx], {}).get("name") in ALL_PROTECTION else 0,
                    -cinfo(cmap.get(p.options[idx], {}).get("name", ""))[0],
                ),
            )
            return p.pick(ranked[:mn])
        if p.purpose == "sacrifice" or on_my_bf:
            ranked = sorted(
                range(n),
                key=lambda idx: (
                    1 if cmap.get(p.options[idx], {}).get("name") in (COMMANDER_NAME, "Drannith Magistrate", "Blade Historian", "Angrath's Marauders") else 0,
                    0 if cmap.get(p.options[idx], {}).get("token") else 1,
                    int(cmap.get(p.options[idx], {}).get("power") or 0),
                ),
            )
            return p.pick(ranked[:mn])
    return p.pick(list(range(min(mn, n))))


def decide_name_card(p: sdk.Prompt) -> dict:
    flt_raw = p.decision.get("filter")
    flt_txt = json.dumps(flt_raw, ensure_ascii=False).lower() if flt_raw is not None else ""
    want_land = '"land"' in flt_txt and "nonland" not in flt_txt and '"not"' not in flt_txt
    forbid_land = "nonland" in flt_txt or ('"land"' in flt_txt and "not" in flt_txt)
    want_creature = '"creature"' in flt_txt and "noncreature" not in flt_txt

    cmap = sdk.card_map(p.view)
    enemy_candidates = [
        c.get("name", "")
        for c in cmap.values()
        if c.get("owner") != p.seat and c.get("name") in CATALOG
    ]
    pool_names = enemy_candidates + [
        "Kinnan, Bonder Prodigy", "The One Ring", "Shorikai, Genesis Engine",
        "Sol Ring", "Rhystic Study", "Llanowar Elves", "Command Tower", "Plains",
    ]
    for nm in pool_names:
        if not nm or nm not in CATALOG:
            continue
        _, fl, _ = cinfo(nm)
        if forbid_land and (fl & F_LAND):
            continue
        if want_land and not (fl & F_LAND):
            continue
        if want_creature and not (fl & F_CREATURE):
            continue
        return sdk.name_card(nm)
    return sdk.name_card("Sol Ring" if not want_land else "Command Tower")


def emergency_fallback(p: sdk.Prompt) -> dict:
    d = p.decision
    if p.kind == "mulligan":
        return sdk.mulligan(True, list(d["hand"])[: int(d.get("bottom", 0))])
    if p.kind == "priority":
        return {"kind": "pass"}
    if p.kind == "declareAttackers":
        return sdk.attack([])
    if p.kind == "declareBlockers":
        return sdk.block([])
    if p.kind in ("pickCards", "pickTargets", "pickOptions"):
        return p.pick(list(range(min(len(p.options), int(d.get("min", 0))))))
    if p.kind == "pickNumber":
        return sdk.number(int(d["min"]))
    if p.kind == "arrange":
        return sdk.arrange([d["cards"]] + [[] for _ in d["piles"][1:]])
    if p.kind == "allocate":
        return sdk.allocate(d["suggested"])
    if p.kind == "nameCard":
        return sdk.name_card("Sol Ring")
    return {"kind": "pass"}


def decide(p: sdk.Prompt) -> dict:
    d = p.decision
    try:
        if p.kind == "mulligan":
            return decide_mulligan(p)
        if p.kind == "priority":
            return decide_priority(p)
        if p.kind == "declareAttackers":
            return decide_attackers(p)
        if p.kind == "declareBlockers":
            return decide_blockers(p)
        if p.kind in ("pickCards", "pickTargets", "pickOptions"):
            return decide_picks(p)
        if p.kind == "pickNumber":
            cmap = sdk.card_map(p.view)
            sname = cmap.get(d.get("source"), {}).get("name", "")
            if sname in ("Talion, the Kindly Lord", "Sanctum Prelate"):
                return sdk.number(min(int(d["max"]), max(int(d["min"]), 3)))
            if p.purpose == "payLife":
                return sdk.number(int(d["min"]))
            return sdk.number(int(d["max"]))
        if p.kind == "arrange":
            return sdk.arrange([d["cards"]] + [[] for _ in d["piles"][1:]])
        if p.kind == "allocate":
            return sdk.allocate(d["suggested"])
        if p.kind == "nameCard":
            return decide_name_card(p)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return emergency_fallback(p)
    return emergency_fallback(p)


if __name__ == "__main__":
    sdk.run(decide)
