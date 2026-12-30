"""Championship Round 3 Bracket 3 strategy for Doctor Doom, Unrivaled (Singleton Tainted Pact + Marvin/Cauldron Anti-Stax + Instant Reanimation & Anti-Mirror Engine)."""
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

F_LAND         = 1 << 0
F_CREATURE     = 1 << 1
F_ARTIFACT     = 1 << 2
F_ENCHANTMENT  = 1 << 3
F_INSTANT      = 1 << 5
F_SORCERY      = 1 << 6
F_WIPE_DESTROY = 1 << 13
F_WIPE_BYPASS  = 1 << 14
F_COUNTERSPELL = 1 << 15
F_SPOT_REMOVAL = 1 << 16
F_RAMP         = 1 << 18
F_TUTOR        = 1 << 19
F_STAX_CMD     = 1 << 21
F_STAX_SEARCH  = 1 << 22
F_STAX_ACT     = 1 << 24
F_STAX_CAST    = 1 << 25
F_TAPPED_LAND  = 1 << 27

DOOM = "Doctor Doom, Unrivaled"
MARVIN = "Marvin, Murderous Mimic"
CAULDRON = "Agatha's Soul Cauldron"

EMPTY_INSTANTS = frozenset({"Demonic Consultation", "Tainted Pact"})

TUTORS = frozenset({
    "Vampiric Tutor", "Beseech the Mirror", "Beseech the Queen", "Grim Tutor",
    "Cruel Tutor", "Diabolic Tutor", "Grim Servant", "Insatiable Avarice",
    "Mastermind's Acquisition", "Rhystic Tutor", "Wishclaw Talisman",
    "Praetor's Grasp",
})

BOSEIJU_GENERIC_SPELLS: dict[str, int] = {
    "Tainted Pact": 1,
    "Goryo's Vengeance": 1,
    "Shallow Grave": 1,
    "Grim Tutor": 2,
    "Praetor's Grasp": 2,
    "Diabolic Tutor": 2,
    "Cruel Tutor": 2,
    "Mastermind's Acquisition": 2,
    "Beseech the Mirror": 3,
    "Insatiable Avarice": 1,
}

REMOVAL = frozenset({
    "Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember",
    "Go for the Throat", "Feed the Swarm", "Withering Torment",
    "Baleful Mastery", "Fell the Profane", "Zuko's Exile",
})

HASTE_EQUIP = frozenset({"Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots"})
HASTE_PERMS = frozenset({
    "Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots",
    MARVIN, "Thousand-Year Elixir",
})

ROCKS = frozenset({
    "Sol Ring", "Jet Medallion", "The Soul Stone", "Arcane Signet", "Fellwar Stone",
    "Mind Stone", "Liquimetal Torque", "Prismatic Lens",
    "Everflowing Chalice", "Thought Vessel",
    "Leaden Myr", "Ornithopter of Paradise",
})

FETCHLANDS = frozenset({"Polluted Delta", "Bloodstained Mire"})

BOLT_MDFCS = frozenset({
    "Fell the Profane", "Fell Mire",
    "Boggart Trawler", "Boggart Bog",
    "Agadeem's Awakening", "Agadeem, the Undercrypt",
})

HARD_DOOM_LOCKS = frozenset({
    "Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Phyrexian Revoker",
    "Linvala, Keeper of Silence", "Cursed Totem", "Damping Matrix",
    "Clarion Conqueror", "Humility",
})

PRIORITY_KILL_TARGETS = frozenset({
    DOOM, MARVIN, "Divining Witch", "Drannith Magistrate", "Linvala, Keeper of Silence",
    "Phyrexian Revoker", "Sanctum Prelate", "Loran of the Third Path",
    "Ranger-Captain of Eos", "Opposition Agent", "Aven Mindcensor",
    "Grand Abolisher", "Myrel, Shield of Argive", "Voice of Victory",
    "Winota, Joiner of Forces", "Voja, Jaws of the Conclave",
    "Chulane, Teller of Tales", "Aesi, Tyrant of Gyre Strait",
    "Kinnan, Bonder Prodigy", "Consecrated Sphinx",
    "Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Cursed Totem", "Damping Matrix",
    "Defense Grid", "Rhystic Study", "The One Ring",
})

_LAST_DOOM_TAP: tuple[int, str, int] = (-1, "", -1)
_LAST_SEEN_TURN: int = -1
_LAST_SEEN_BF_IDS: set[int] = set()
_OLDER_BF_IDS: set[int] = set()
_CAULDRON_DOOM_ID: int = -1
_LAST_SEARCH_PICKED: str = ""


def cname(card: dict | None) -> str:
    if not card:
        return ""
    return card.get("realName") or card.get("name") or ""


def is_our_doom_tap_on_stack(view: dict, seat: int) -> bool:
    turn = int(view.get("turn", -2))
    step = view.get("step") or ""
    if _LAST_DOOM_TAP[0] != turn or _LAST_DOOM_TAP[1] != step:
        return False
    for it in view.get("stack") or ():
        src = it.get("source") or {}
        if (
            it.get("controller") == seat
            and not it.get("isSpell")
            and src.get("id") == _LAST_DOOM_TAP[2]
        ):
            return True
    return False


def cinfo(name: str) -> tuple[int, int]:
    entry = CATALOG.get(name)
    if entry is None:
        return (3, 0)
    return (entry[0], entry[1])


def get_counter(card: dict, needle: str) -> int:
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
    if cinfo(cname(card))[1] & F_CREATURE:
        return True
    return card.get("power") is not None and card.get("toughness") is not None


def score_kill_target(card: dict, doom_in_cmd: bool) -> float:
    nm = cname(card)
    cmc, fl = cinfo(nm)
    if fl & F_LAND:
        return 0.0
    if nm in ("Linvala, Keeper of Silence", "Phyrexian Revoker", "Cursed Totem", "Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Damping Matrix", "Humility"):
        return 200.0
    if nm == "Drannith Magistrate" and doom_in_cmd:
        return 195.0
    if nm in (DOOM, MARVIN):
        return 190.0
    if nm in ("Divining Witch", "Opposition Agent", "Sanctum Prelate", "Loran of the Third Path", "Ranger-Captain of Eos", "Aven Mindcensor"):
        return 165.0
    if nm in ("Grand Abolisher", "Myrel, Shield of Argive", "Voice of Victory", "Defense Grid"):
        return 145.0
    if nm in ("Winota, Joiner of Forces", "Voja, Jaws of the Conclave", "Chulane, Teller of Tales", "Kinnan, Bonder Prodigy", "Consecrated Sphinx", "The One Ring"):
        return 135.0
    if nm == "Aesi, Tyrant of Gyre Strait":
        return 110.0
    if is_creature(card):
        return 25.0 + float(card.get("power") or 0) * 4.0 + float(cmc) * 2.0
    return 20.0 + float(cmc) * 2.0


def decide_mulligan(p: sdk.Prompt) -> dict:
    d = p.decision
    hand_ids = list(d["hand"])
    bottom_n = int(d.get("bottom", 0))
    taken = int(d.get("taken", 0))
    if bottom_n >= len(hand_ids) or taken >= 4:
        return sdk.mulligan(True, hand_ids[:bottom_n])

    cmap = sdk.card_map(p.view)
    names = [cname(cmap.get(cid)) for cid in hand_ids]
    lands = [n for n in names if is_land_name(n) or n in BOLT_MDFCS]
    fast_mana = [
        n for n in names
        if n in ("Sol Ring", "Dark Ritual", "Cabal Ritual", "Lotus Petal", "Jet Medallion", "The Soul Stone", "Blood Pet", "Arcane Signet", "Fellwar Stone", "Mind Stone", "Liquimetal Torque", "Prismatic Lens")
    ]
    win_or_tutor = [
        n for n in names
        if n in EMPTY_INSTANTS or n in TUTORS or n in ("Divining Witch", "Mirror of Fate", "Shred Memory")
    ]

    keep = False
    if bottom_n == 0 and taken == 0:
        if 2 <= len(lands) <= 4 and len(win_or_tutor) >= 1 and (len(fast_mana) >= 1 or len(lands) >= 3):
            keep = True
        elif 2 <= len(lands) <= 3 and len(fast_mana) >= 2:
            keep = True
    elif taken == 1:
        if 2 <= len(lands) <= 4 and (len(win_or_tutor) >= 1 or len(fast_mana) >= 1):
            keep = True
    elif taken == 2:
        keep = 2 <= len(lands) <= 5
    else:
        keep = len(lands) >= 1

    if not keep:
        return sdk.mulligan(False)
    if bottom_n == 0:
        return sdk.mulligan(True, [])

    scored = []
    l_seen = 0
    for cid, nm in zip(hand_ids, names):
        cmc, fl = cinfo(nm)
        if (fl & F_LAND) or nm in BOLT_MDFCS:
            l_seen += 1
            if nm in ("Cavern of Souls", "Hall of the Bandit Lord", "Urza's Saga", "Urborg, Tomb of Yawgmoth", "Boseiju, Who Shelters All"):
                sc = 112.0 - l_seen * 2.0 if l_seen <= 3 else 18.0
            else:
                sc = 100.0 - l_seen * 4.0 if l_seen <= 3 else 12.0 - l_seen
        elif nm == "Demonic Consultation":
            sc = 125.0
        elif nm == "Tainted Pact":
            sc = 123.0
        elif nm in ("Sol Ring", "Dark Ritual", "Lotus Petal", "Vampiric Tutor", "Beseech the Mirror"):
            sc = 118.0 - cmc
        elif nm in (MARVIN, "Lightning Greaves", "Lavaspur Boots", "Swiftfoot Boots", "Jet Medallion", "The Soul Stone", CAULDRON):
            sc = 107.0 - cmc
        elif nm in TUTORS or nm in ("Divining Witch", "Cabal Ritual"):
            sc = 98.0 - cmc * 2.0
        elif nm in ("Force of Despair", "Deadly Rollick", "Snuff Out", "Withering Boon", "Dismember", "Bitter Triumph", "Goryo's Vengeance", "Shallow Grave"):
            sc = 91.0 - cmc * 2.0
        elif nm in ROCKS:
            sc = 94.0 - cmc * 2.0
        else:
            sc = 62.0 - cmc * 4.0
        scored.append((sc, cid))
    scored.sort(key=lambda x: x[0])
    return sdk.mulligan(True, [cid for _, cid in scored[:bottom_n]])


def count_other_untapped_mana(my_bf: list[dict], exclude_ids: set[int]) -> tuple[int, int]:
    """Return (total_untapped_sources, black_capable_sources) excluding win-tapping permanents."""
    total = 0
    black = 0
    has_urborg = any(cname(c) == "Urborg, Tomb of Yawgmoth" for c in my_bf)
    for c in my_bf:
        if c.get("id") in exclude_ids or c.get("tapped"):
            continue
        nm = cname(c)
        if is_land_name(nm) or nm in BOLT_MDFCS:
            if nm == "Command Beacon":
                continue
            total += 2 if nm in ("City of Traitors", "Crystal Vein", "Peat Bog", "Ebon Stronghold") else 1
            if has_urborg or nm not in (
                "City of Traitors", "Crystal Vein", "Urza's Saga", "Mikokoro, Center of the Sea",
                "Geier Reach Sanitarium", "Blast Zone", "Plaza of Heroes", "Villainous Hideout",
                "Cavern of Souls", "Hall of the Bandit Lord", "Boseiju, Who Shelters All",
                "Phyrexian Tower", "Secluded Courtyard", "Mudflat Village",
            ):
                black += 2 if nm in ("Peat Bog", "Ebon Stronghold") else 1
        elif nm in ROCKS or nm in ("Lotus Petal", "Blood Pet"):
            total += 2 if nm == "Sol Ring" else 1
            if nm in ("The Soul Stone", "Arcane Signet", "Fellwar Stone", "Lotus Petal", "Blood Pet", "Leaden Myr", "Ornithopter of Paradise"):
                black += 1
    return total, black


def get_win_tap_actions(activates: list[dict], my_bf: list[dict], cmap: dict[int, dict]) -> list[dict]:
    """Return legal activations of Doctor Doom's {T} win ability across Doom, Marvin, and Cauldron creatures."""
    my_doom_bf = [c for c in my_bf if cname(c) == DOOM]
    cauldron_active = any(cname(c) == CAULDRON and c["id"] == _CAULDRON_DOOM_ID for c in my_bf)
    direct: list[dict] = []
    marvin: list[dict] = []
    cauldron_acts: list[dict] = []
    for act in activates:
        src = cmap.get(act.get("source"), {})
        sn = cname(src)
        choices = act.get("choices") or {}
        if choices.get("discard") or sdk.action_targets(act):
            continue
        if sn == DOOM:
            direct.append(act)
        elif sn == MARVIN and my_doom_bf:
            marvin.append(act)
        elif cauldron_active and is_creature(src) and sn != "Divining Witch" and get_counter(src, "p1p1") > 0:
            cauldron_acts.append(act)
    return direct + marvin + cauldron_acts


def decide_priority(p: sdk.Prompt) -> dict:
    global _LAST_DOOM_TAP, _LAST_SEEN_TURN, _LAST_SEEN_BF_IDS, _OLDER_BF_IDS, _CAULDRON_DOOM_ID
    cmap = sdk.card_map(p.view)
    bf = p.view.get("battlefield") or []
    cur_turn = int(p.view.get("turn", 0))
    if cur_turn != _LAST_SEEN_TURN:
        if _LAST_SEEN_TURN != -1 and cur_turn > _LAST_SEEN_TURN:
            _OLDER_BF_IDS = set(_LAST_SEEN_BF_IDS)
        else:
            _OLDER_BF_IDS = set()
            _LAST_DOOM_TAP = (-1, "", -1)
            _CAULDRON_DOOM_ID = -1
        _LAST_SEEN_TURN = cur_turn
    _LAST_SEEN_BF_IDS = {c["id"] for c in bf}

    my_bf = [c for c in bf if c.get("controller") == p.seat]
    enemy_bf = [c for c in bf if c.get("controller") != p.seat]
    stack = p.view.get("stack") or []
    active_seat = p.view.get("active")
    is_my_turn = active_seat == p.seat
    step = p.view.get("step") or ""
    in_main = is_my_turn and step in ("main1", "main2")
    my_life = int(p.me.get("life", 40))
    lib_cnt = int(p.me.get("libraryCount", 90))

    spells = p.actions("cast")
    activates = p.actions("activate")
    mana_acts = p.actions("activateMana")
    seats_by_id = {s["id"]: s for s in (p.view.get("seats") or [])}

    by_name: dict[str, list[dict]] = {}
    for act in spells:
        by_name.setdefault(cname(cmap.get(act["card"])), []).append(act)

    my_doom_bf = [c for c in my_bf if cname(c) == DOOM]
    my_doom_ids = {c["id"] for c in my_doom_bf}
    my_vital_ids = {c["id"] for c in my_bf if cname(c) in (DOOM, MARVIN)}
    doom_in_cmd = any(cname(c) == DOOM for c in (p.me.get("command") or []))
    pool_vals = [int(x) for x in (p.me.get("manaPool") or [0, 0, 0, 0, 0, 0])]
    pool_sum = sum(pool_vals)
    pool_b = pool_vals[2] if len(pool_vals) >= 3 else 0

    # =========================================================================
    # 1. STACK INTERACTION: OUR COMBO EXECUTION + ANTI-MIRROR SNIPE + PROTECTION
    # =========================================================================
    my_doom_on_stack = is_our_doom_tap_on_stack(p.view, p.seat)
    my_emptier_on_stack = any(
        it.get("controller") == p.seat and cname(it.get("source")) in ("Demonic Consultation", "Tainted Pact", "Divining Witch", "Mirror of Fate")
        for it in stack
    )

    enemy_draw_trap_ready = any(
        not c.get("tapped") and cname(c) in ("Loran of the Third Path", "Mikokoro, Center of the Sea", "Geier Reach Sanitarium", "Temple Bell")
        for c in enemy_bf
    ) or any(cname(c) == "Manhole Cover" for c in enemy_bf)

    # STEP B of our combo: Our Doom/Marvin/Cauldron {T} is ALREADY on stack -> empty library NOW!
    if my_doom_on_stack and not my_emptier_on_stack and lib_cnt > 0:
        if "Tainted Pact" in by_name and my_life > 5 and pool_sum == 0:
            # Make Tainted Pact UNCOUNTERABLE with Boseiju, Who Shelters All if we have {B} alongside Boseiju!
            for ma in mana_acts:
                if cname(cmap.get(ma["source"])) == "Boseiju, Who Shelters All":
                    _, rem_blk = count_other_untapped_mana(my_bf, {int(ma["source"])})
                    if rem_blk >= 1:
                        return ma
        if "Tainted Pact" in by_name and pool_sum > 0:
            return by_name["Tainted Pact"][0]
        if "Demonic Consultation" in by_name:
            return by_name["Demonic Consultation"][0]
        if "Tainted Pact" in by_name:
            return by_name["Tainted Pact"][0]
        for act in activates:
            if cname(cmap.get(act["source"])) in ("Mirror of Fate", "Divining Witch"):
                return act

    if stack:
        top = stack[-1]
        top_ctrl = top.get("controller")
        src = top.get("source") or {}
        sname = cname(src)
        _, sfl = cinfo(sname)

        if top_ctrl != p.seat:
            top_lib = int((seats_by_id.get(top_ctrl) or {}).get("libraryCount", 99))

            # A. MIRROR INSTANT KILL: Opponent's Doom/Marvin {T} is on top of stack with 0 cards in their library!
            if sname in (DOOM, MARVIN) and not top.get("isSpell") and top_lib == 0:
                for act in activates:
                    if cname(cmap.get(act["source"])) == "Manhole Cover":
                        if any(t.get("player") == top_ctrl for t in sdk.action_targets(act)):
                            return act
                if lib_cnt >= 2:
                    for act in activates:
                        if cname(cmap.get(act["source"])) in ("Mikokoro, Center of the Sea", "Geier Reach Sanitarium"):
                            return act

            # A2. EXILE ENEMY DOOM FROM GRAVEYARD IN RESPONSE TO REANIMATE / GORYO'S VENGEANCE!
            if sname in ("Reanimate", "Goryo's Vengeance", "Shallow Grave", "Animate Dead"):
                for act in activates:
                    if cname(cmap.get(act["source"])) == CAULDRON:
                        for t in sdk.action_targets(act):
                            tc = cmap.get(t.get("object"), {})
                            if tc.get("owner") != p.seat and cname(tc) in (DOOM, "Divining Witch"):
                                _CAULDRON_DOOM_ID = int(act["source"]) if cname(tc) == DOOM else _CAULDRON_DOOM_ID
                                return act

            # B. Counter enemy Doctor Doom or lethal hate bears on the stack with Withering Boon!
            if top.get("isSpell") and "Withering Boon" in by_name and my_life > 5:
                if sname in (
                    DOOM, MARVIN, "Drannith Magistrate", "Linvala, Keeper of Silence",
                    "Phyrexian Revoker", "Opposition Agent", "Loran of the Third Path",
                    "Sanctum Prelate", "Aven Interrupter", "Winota, Joiner of Forces",
                    "Consecrated Sphinx", "Craterhoof Behemoth",
                ):
                    for act in by_name["Withering Boon"]:
                        targs = sdk.action_targets(act)
                        if not targs or any(t.get("object") == src.get("id") for t in targs):
                            return act

            # C. Protect our Doctor Doom / Marvin or our combo spell from removal / countermagic!
            my_stack_ids = {(it.get("source") or {}).get("id") for it in stack[:-1] if it.get("controller") == p.seat}
            targets_my_vital = False
            targets_my_doom = False
            targets_my_spell = False
            for grp in top.get("targets") or []:
                for t in (grp if isinstance(grp, list) else [grp]):
                    if isinstance(t, dict):
                        if t.get("object") in my_doom_ids:
                            targets_my_doom = True
                            targets_my_vital = True
                        elif t.get("object") in my_vital_ids:
                            targets_my_vital = True
                        elif t.get("object") in my_stack_ids:
                            targets_my_spell = True

            if targets_my_vital or targets_my_spell:
                if "Imp's Mischief" in by_name and my_life > 6:
                    for act in by_name["Imp's Mischief"]:
                        targs = sdk.action_targets(act)
                        if not any(t.get("object") in my_vital_ids or t.get("player") == p.seat for t in targs):
                            return act
                if targets_my_doom:
                    for act in activates:
                        if cname(cmap.get(act["source"])) == "Plaza of Heroes":
                            targs = sdk.action_targets(act)
                            if not targs or any(t.get("object") in my_doom_ids for t in targs):
                                return act
                if targets_my_vital:
                    if "Manhole Cover" in by_name and sname not in (
                        "Swords to Plowshares", "Path to Exile", "Deadly Rollick", "Baleful Mastery",
                        "Solitude", "Cyclonic Rift", "Otawara, Soaring City", "Resculpt", "Zuko's Exile",
                    ):
                        for act in by_name["Manhole Cover"]:
                            targs = sdk.action_targets(act)
                            if not targs or any(t.get("object") in my_vital_ids for t in targs):
                                return act

            # D. Wipe protection for Doctor Doom
            if my_doom_ids and (sfl & F_WIPE_DESTROY):
                for act in activates:
                    if cname(cmap.get(act["source"])) == "Plaza of Heroes":
                        return act
                if "Manhole Cover" in by_name:
                    return by_name["Manhole Cover"][0]

        # Never fire proactive spells or duplicate removal onto a non-empty stack!
        return {"kind": "pass"}

    # =========================================================================
    # 2. UPKEEP SPLIT-SECOND LOCK & FREE FORCE OF DESPAIR ON ENEMY TURNS
    # =========================================================================
    if not is_my_turn and "Sudden Spoiling" in by_name:
        active_has_doom = any(c.get("controller") == active_seat and cname(c) in (DOOM, MARVIN) for c in enemy_bf)
        if active_has_doom and step in ("upkeep", "draw"):
            for act in by_name["Sudden Spoiling"]:
                if any(t.get("player") == active_seat for t in sdk.action_targets(act)):
                    return act

    if not is_my_turn and "Force of Despair" in by_name:
        my_vital_entered = any(cname(c) in (DOOM, MARVIN) and c["id"] not in _OLDER_BF_IDS for c in my_bf)
        entered_enemy = [c for c in enemy_bf if is_creature(c) and c["id"] not in _OLDER_BF_IDS]
        if not my_vital_entered and entered_enemy:
            high_val = any(score_kill_target(c, doom_in_cmd) >= 135.0 for c in entered_enemy)
            wide_swarm = len(entered_enemy) >= 4 or sum(max(0, int(c.get("power") or 0)) for c in entered_enemy) >= 10
            if high_val or wide_swarm:
                hand_win_ids = {c["id"] for c in (p.me.get("hand") or []) if cname(c) in EMPTY_INSTANTS}
                best_fod = None
                for act in by_name["Force of Despair"]:
                    ch_txt = json.dumps(act.get("choices") or {}, ensure_ascii=False)
                    pitches_win = any(str(wid) in ch_txt for wid in hand_win_ids)
                    if not pitches_win:
                        best_fod = act
                        break
                if best_fod is not None:
                    return best_fod

    # Instant-speed Agatha's Soul Cauldron snipe on enemy Doctor Doom / Divining Witch in graveyard!
    for act in activates:
        if cname(cmap.get(act["source"])) == CAULDRON:
            for t in sdk.action_targets(act):
                tc = cmap.get(t.get("object"), {})
                tn = cname(tc)
                if tc.get("owner") != p.seat and tn in (DOOM, "Divining Witch", "Uro, Titan of Nature's Wrath"):
                    if tn == DOOM:
                        _CAULDRON_DOOM_ID = int(act["source"])
                    return act

    # =========================================================================
    # 3. STEP A OF OUR COMBO: ACTIVATE DOOM / MARVIN / CAULDRON {T} WHEN WIN IS READY!
    # =========================================================================
    win_tap_acts = get_win_tap_actions(activates, my_bf, cmap)
    tap_src_id = {int(win_tap_acts[0]["source"])} if win_tap_acts else set()
    tot_mana, blk_mana = count_other_untapped_mana(my_bf, tap_src_id)
    eff_tot = tot_mana + pool_sum
    eff_blk = blk_mana + pool_b

    # Kill Loran of the Third Path BEFORE comboing if we hold instant removal + spare mana!
    if win_tap_acts and enemy_draw_trap_ready:
        lorans = {c["id"] for c in enemy_bf if cname(c) == "Loran of the Third Path"}
        if lorans:
            for rnm in ("Deadly Rollick", "Snuff Out", "Dismember", "Go for the Throat", "Bitter Triumph"):
                for act in by_name.get(rnm, ()):
                    if any(t.get("object") in lorans for t in sdk.action_targets(act)):
                        rcmc, _ = cinfo(rnm)
                        cost_est = 0 if rnm in ("Deadly Rollick", "Snuff Out") else rcmc
                        if eff_tot >= cost_est + 2:
                            return act

    if win_tap_acts:
        can_consult = ("Demonic Consultation" in by_name and eff_blk >= 1 and eff_tot >= 1)
        can_pact = ("Tainted Pact" in by_name and eff_blk >= 1 and eff_tot >= 2)
        can_mirror = any(cname(cmap.get(a["source"])) == "Mirror of Fate" for a in activates)
        can_witch = any(cname(cmap.get(a["source"])) == "Divining Witch" for a in activates)
        if lib_cnt <= 1 or can_consult or can_pact or can_mirror or can_witch:
            _LAST_DOOM_TAP = (cur_turn, step, int(win_tap_acts[0]["source"]))
            return win_tap_acts[0]

    # Untap Doctor Doom or Marvin with Thousand-Year Elixir if tapped AND win is ready!
    tapped_vitals = {c["id"] for c in my_bf if cname(c) in (DOOM, MARVIN) and c.get("tapped")}
    if tapped_vitals and my_doom_bf:
        can_consult = ("Demonic Consultation" in by_name and eff_blk >= 1 and eff_tot >= 2)
        can_pact = ("Tainted Pact" in by_name and eff_blk >= 1 and eff_tot >= 3)
        if lib_cnt <= 1 or can_consult or can_pact:
            for act in activates:
                if cname(cmap.get(act["source"])) == "Thousand-Year Elixir":
                    targs = sdk.action_targets(act)
                    if any(t.get("object") in tapped_vitals for t in targs):
                        return act

    # Instant-speed Goryo's Vengeance / Shallow Grave combo kill when Doom is in our graveyard and win is in hand!
    hand_cards = p.me.get("hand") or []
    hand_names = {cname(c) for c in hand_cards}
    has_fast_emptier = (
        ("Demonic Consultation" in hand_names and eff_blk >= 2 and eff_tot >= 3)
        or ("Tainted Pact" in hand_names and eff_blk >= 2 and eff_tot >= 4)
        or any(not c.get("tapped") and cname(c) == "Mirror of Fate" for c in my_bf)
        or lib_cnt <= 1
    )
    if not my_doom_bf and has_fast_emptier and not any(cname(c) in HARD_DOOM_LOCKS for c in enemy_bf):
        if "Goryo's Vengeance" in by_name:
            for act in by_name["Goryo's Vengeance"]:
                if any(cname(cmap.get(t.get("object"))) == DOOM for t in sdk.action_targets(act) if "object" in t):
                    return act
        if "Shallow Grave" in by_name:
            gy_creatures = [c for c in (p.me.get("graveyard") or ()) if is_creature(c)]
            if gy_creatures and cname(gy_creatures[-1]) == DOOM:
                return by_name["Shallow Grave"][0]

    # =========================================================================
    # 4. LAND DROPS & SAFE FETCHLANDS
    # =========================================================================
    lands = p.actions("playLand")
    if lands:
        need_artifact_hate = any(cname(c) in ("Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Cursed Totem") for c in enemy_bf)
        def l_pri(act: dict) -> tuple[int, str]:
            nm = cname(cmap.get(act["card"]))
            if nm in ("Fell the Profane", "Fell Mire"):
                return (9, nm)
            if nm in ("Boggart Trawler", "Boggart Bog", "Agadeem's Awakening", "Agadeem, the Undercrypt"):
                return (5 if my_life > 12 else 8, nm)
            if nm == "Blast Zone" and need_artifact_hate:
                return (0, nm)
            if nm == "Hall of the Bandit Lord" and (doom_in_cmd or DOOM in hand_names) and my_life > 6:
                return (1, nm)
            if nm in ("Cavern of Souls", "Urborg, Tomb of Yawgmoth", "Command Tower"):
                return (2, nm)
            if nm in ("Boseiju, Who Shelters All", "Urza's Saga"):
                return (3, nm)
            if nm in FETCHLANDS and my_life > 3:
                return (3, nm)
            if nm in ("City of Traitors", "Crystal Vein"):
                return (6, nm)
            if cinfo(nm)[1] & F_TAPPED_LAND:
                return (7, nm)
            return (4, nm)

        lands.sort(key=l_pri)
        return lands[0]

    enemy_search_stax = any(cinfo(cname(c))[1] & F_STAX_SEARCH for c in enemy_bf)
    if my_life > 3 and not enemy_search_stax:
        for act in activates:
            if cname(cmap.get(act["source"])) in FETCHLANDS:
                return act

    # Command Beacon rescue if Doctor Doom commander tax got high
    if in_main and doom_in_cmd and eff_tot >= 5:
        for act in activates:
            if cname(cmap.get(act["source"])) == "Command Beacon":
                return act

    # =========================================================================
    # 5. EQUIP HASTE / SHROUD / CONQUEROR'S FLAIL SILENCE IMMEDIATELY
    # =========================================================================
    if in_main:
        my_creatures_now = [c for c in my_bf if is_creature(c)]
        flail_attached = any(cname(c) == "Conqueror's Flail" and c.get("attachedTo") is not None for c in my_bf)
        if my_creatures_now and not flail_attached:
            pref_ids = [c["id"] for c in sorted(my_creatures_now, key=lambda c: (0 if cname(c) not in (DOOM, MARVIN) else 1))]
            for tid in pref_ids:
                for act in activates:
                    src = cmap.get(act["source"], {})
                    if cname(src) == "Conqueror's Flail" and src.get("attachedTo") != tid:
                        targs = sdk.action_targets(act)
                        if len(targs) == 1 and targs[0].get("object") == tid:
                            return act

    if in_main and my_doom_bf:
        did = my_doom_bf[0]["id"]
        already_eq = any(
            c.get("attachedTo") == did and cname(c) in HASTE_EQUIP
            for c in my_bf
        )
        if not already_eq:
            for eq_nm in ("Lightning Greaves", "Lavaspur Boots", "Swiftfoot Boots"):
                for act in activates:
                    src = cmap.get(act["source"], {})
                    if cname(src) == eq_nm and src.get("attachedTo") != did:
                        targs = sdk.action_targets(act)
                        if len(targs) == 1 and targs[0].get("object") == did:
                            return act

    # Use Agatha's Soul Cauldron on our own graveyard Doom if we hold no reanimation spell and control a creature!
    my_creatures = [c for c in my_bf if is_creature(c)]
    if my_creatures and not (hand_names & {"Reanimate", "Goryo's Vengeance", "Shallow Grave"}):
        for act in activates:
            if cname(cmap.get(act["source"])) == CAULDRON:
                for t in sdk.action_targets(act):
                    tc = cmap.get(t.get("object"), {})
                    if tc.get("owner") == p.seat and cname(tc) == DOOM:
                        _CAULDRON_DOOM_ID = int(act["source"])
                        return act

    # =========================================================================
    # 6. DESTROY ANTI-DOOM ARTIFACTS WHEN WE DO NOT ALREADY BYPASS WITH MARVIN!
    # =========================================================================
    enemy_lock_cmcs = {
        cinfo(cname(c))[0]
        for c in enemy_bf
        if cname(c) in HARD_DOOM_LOCKS
    }
    if enemy_lock_cmcs and not win_tap_acts:
        # Group Blast Zone actions by source so we unambiguously distinguish tick vs pop!
        bz_by_src: dict[int, list[dict]] = {}
        for act in activates:
            src = cmap.get(act["source"], {})
            if cname(src) == "Blast Zone":
                bz_by_src.setdefault(src["id"], []).append(act)

        for src_id, bz_acts in bz_by_src.items():
            src = cmap.get(src_id, {})
            cnt = get_counter(src, "charge")
            idx_tick = min(a.get("index", 0) for a in bz_acts)
            idx_pop = idx_tick + 1
            if cnt in enemy_lock_cmcs:
                for a in bz_acts:
                    if a.get("index") == idx_pop:
                        return a
            else:
                higher = [c for c in enemy_lock_cmcs if c > cnt]
                if higher:
                    want_x = min(higher) - cnt
                    for a in bz_acts:
                        if a.get("index") == idx_tick and (a.get("choices") or {}).get("x") == want_x:
                            return a

        for act in activates:
            src = cmap.get(act["source"], {})
            if cname(src) == "The Filigree Sylex":
                cnt = get_counter(src, "oil")
                if cnt in enemy_lock_cmcs and act.get("index") == 1:
                    return act
                if cnt < max(enemy_lock_cmcs) and act.get("index") == 0:
                    return act

    # =========================================================================
    # 7. KILL ENEMY DOCTOR DOOM & ANTI-DOOM HATE BEARS IMMEDIATELY!
    # =========================================================================
    min_kill_thresh = 130.0
    best_rem, best_rem_sc = None, -1.0
    for act in spells:
        nm = cname(cmap.get(act["card"]))
        if nm not in REMOVAL:
            continue
        cmc, fl = cinfo(nm)
        if not in_main and not (fl & F_INSTANT):
            continue
        targs = sdk.action_targets(act)
        if not targs:
            continue
        bad = False
        max_k = 0.0
        for t in targs:
            if "object" in t:
                tc = cmap.get(t["object"], {})
                if tc.get("controller") == p.seat or is_land_name(cname(tc)):
                    bad = True
                    break
                if sdk.has_keyword(tc, "ward") and eff_tot < cmc + 2:
                    bad = True
                    break
                max_k = max(max_k, score_kill_target(tc, doom_in_cmd))
        if bad or max_k < min_kill_thresh:
            continue
        free_bonus = 12.0 if nm in ("Deadly Rollick", "Snuff Out") else (4.0 if nm == "Zuko's Exile" else -cmc * 2.0)
        sc = max_k + free_bonus
        if sc > best_rem_sc:
            best_rem_sc, best_rem = sc, act
    if best_rem is not None:
        return best_rem

    # Activate Wishclaw Talisman ONLY when Doom/Marvin/Cauldron can tap to win THIS EXACT TURN!
    if in_main and not enemy_search_stax and win_tap_acts and eff_tot >= 2 and eff_blk >= 1:
        for act in activates:
            if cname(cmap.get(act["source"])) == "Wishclaw Talisman":
                return act

    # Inverter of Truth win line when Doom/Marvin/Cauldron can tap and graveyard has <= 1 card!
    if in_main and win_tap_acts and len(p.me.get("graveyard") or []) <= 1 and "Inverter of Truth" in by_name:
        return by_name["Inverter of Truth"][0]

    # =========================================================================
    # 8. PROACTIVE MAIN-PHASE ENGINE (RITUALS -> DOOM -> MARVIN -> TUTORS -> ROCKS)
    # =========================================================================
    enemy_doom_seats = {
        s["id"]
        for s in (p.view.get("seats") or [])
        if s["id"] != p.seat and not s.get("lost") and (
            any(isinstance(c, dict) and cname(c) == DOOM for zn in ("command", "graveyard", "exile") for c in (s.get(zn) or ()))
            or any(c.get("controller") == s["id"] and cname(c) == DOOM for c in enemy_bf)
        )
    }
    enemy_doom_in_gy = {
        s["id"]
        for s in (p.view.get("seats") or [])
        if s["id"] != p.seat and not s.get("lost") and any(isinstance(c, dict) and cname(c) == DOOM for c in (s.get("graveyard") or ()))
    }
    has_win_in_hand = (
        bool(hand_names & (EMPTY_INSTANTS | {"Mirror of Fate"}))
        or "Demonic Consultation" in by_name
        or "Tainted Pact" in by_name
        or any(cname(c) in ("Divining Witch", "Mirror of Fate") for c in my_bf)
    )

    # End-step Vampiric Tutor on opponent's end step!
    if not is_my_turn and step == "end" and "Vampiric Tutor" in by_name and not enemy_search_stax and not has_win_in_hand:
        return by_name["Vampiric Tutor"][0]

    best_act, best_sc = None, -1.0
    for act in spells:
        nm = cname(cmap.get(act["card"]))
        if not nm:
            continue
        cmc, fl = cinfo(nm)
        targs = sdk.action_targets(act)

        if nm in EMPTY_INSTANTS or nm in ("Inverter of Truth", "Withering Boon", "Sudden Spoiling", "Imp's Mischief", "Manhole Cover", "Force of Despair"):
            continue
        if nm in REMOVAL:
            continue
        if not in_main and not (fl & F_INSTANT):
            continue

        if nm == "Reanimate":
            if my_doom_bf:
                continue
            if any(cname(cmap.get(t.get("object"))) == DOOM for t in targs if "object" in t) and my_life > 6:
                sc = 138.0
            else:
                continue
        elif nm == "Goryo's Vengeance":
            if my_doom_bf or not in_main:
                continue
            if any(cname(cmap.get(t.get("object"))) == DOOM for t in targs if "object" in t):
                sc = 134.0 if (has_win_in_hand or bool(hand_names & TUTORS)) else 110.0
            else:
                continue
        elif nm == "Shallow Grave":
            if my_doom_bf or not in_main:
                continue
            gy_creatures = [c for c in (p.me.get("graveyard") or ()) if is_creature(c)]
            if gy_creatures and cname(gy_creatures[-1]) == DOOM:
                sc = 133.5 if (has_win_in_hand or bool(hand_names & TUTORS)) else 109.0
            else:
                continue
        elif nm == MARVIN and my_doom_bf and not win_tap_acts:
            #Breaks Pithing Needle / Sorcerous Spyglass AND grants immediate tap!
            sc = 140.0
        elif nm == "The Filigree Sylex" and enemy_lock_cmcs and not win_tap_acts:
            sc = 136.0
        elif nm in ("Defense Grid", "Conqueror's Flail") and in_main and (my_doom_bf or eff_tot >= 4):
            sc = 130.0
        elif nm == "Conqueror's Flail" and in_main:
            sc = 117.0
        elif nm == DOOM:
            if my_doom_bf:
                continue
            sc = 128.0
        elif nm in ("Dark Ritual", "Cabal Ritual", "Lotus Petal"):
            if not in_main:
                continue
            if (not my_doom_bf and (doom_in_cmd or DOOM in hand_names)) or (my_doom_bf and (has_win_in_hand or bool(hand_names & TUTORS))):
                sc = 126.0 - cmc
            else:
                continue
        elif nm == "Mirror of Fate" and my_doom_bf:
            sc = 125.0
        elif nm in ("Sol Ring", "Jet Medallion", "The Soul Stone", CAULDRON) or nm in HASTE_PERMS:
            sc = 119.0 - cmc + (3.0 if nm == CAULDRON and enemy_doom_in_gy else 0.0)
        elif nm == "Boggart Trawler":
            if enemy_doom_in_gy and any(t.get("player") in enemy_doom_in_gy for t in targs if "player" in t):
                sc = 121.0
            else:
                continue
        elif nm == "Divining Witch":
            sc = 114.0
        elif nm in TUTORS:
            if enemy_search_stax:
                continue
            sc = 112.0 - cmc
            if nm == "Insatiable Avarice":
                modes = (act.get("choices") or {}).get("modes") or []
                if any(t.get("player") != p.seat for t in targs if "player" in t) or my_life <= 6:
                    continue
                if modes and 0 not in modes:
                    if my_life <= 14 or has_win_in_hand:
                        continue
                    sc = 96.0
                elif len(modes) == 2:
                    sc += 3.5
            elif nm == "Praetor's Grasp":
                if any(t.get("player") == p.seat for t in targs if "player" in t):
                    continue
                if any(t.get("player") in enemy_doom_seats for t in targs if "player" in t):
                    sc += 6.0
            elif nm == "Beseech the Mirror":
                sacs = (act.get("choices") or {}).get("sacrifice") or []
                if any(cname(cmap.get(sid)) in (DOOM, MARVIN, "Divining Witch") for sid in sacs):
                    continue
        elif nm == "Shred Memory":
            continue
        elif nm == "Everflowing Chalice":
            if eff_tot < 2:
                continue
            sc = 100.0
        elif nm in ROCKS or nm == "Blood Pet":
            sc = 104.0 - cmc * 2.0
        elif nm in ("Thoughtseize", "Inquisition of Kozilek"):
            if any(t.get("player") == p.seat for t in targs if "player" in t):
                continue
            if any(t.get("player") in enemy_doom_seats for t in targs if "player" in t):
                sc = 96.0 - cmc
            else:
                sc = 93.0 - cmc
        else:
            if nm in ("Agadeem's Awakening",):
                continue
            sc = 75.0 - cmc * 2.0

        if sc > best_sc:
            best_sc, best_act = sc, act

    if best_act is not None:
        chosen_nm = cname(cmap.get(best_act["card"]))
        req_b = BOSEIJU_GENERIC_SPELLS.get(chosen_nm)
        if req_b is not None and my_life > 6 and pool_sum == 0:
            for ma in mana_acts:
                if cname(cmap.get(ma["source"])) == "Boseiju, Who Shelters All":
                    rem_tot, rem_blk = count_other_untapped_mana(my_bf, {int(ma["source"])})
                    need_tot = max(req_b, cinfo(chosen_nm)[0] - 1)
                    if rem_blk >= req_b and rem_tot >= need_tot:
                        return ma
        return best_act

    # Transmute Shred Memory ({1}{B}{B}) for Tainted Pact / Marvin / Wishclaw / Divining Witch / Bitter Triumph!
    if in_main and not enemy_search_stax and not has_win_in_hand:
        for act in activates:
            if cname(cmap.get(act["source"])) == "Shred Memory":
                return act

    # End-step value draw with Doctor Doom / Marvin on opponent before our turn!
    if not is_my_turn and step == "end" and win_tap_acts and lib_cnt > 5:
        return win_tap_acts[0]

    return {"kind": "pass"}


def decide_blockers(p: sdk.Prompt) -> dict:
    d = p.decision
    cmap = sdk.card_map(p.view)
    attackers = sorted(list(d.get("attackers") or []), key=lambda a: int(cmap.get(a, {}).get("power") or 0), reverse=True)
    candidates = sorted(
        list(d.get("candidates") or []),
        key=lambda b: 0 if cname(cmap.get(b)) == DOOM else 1,
    )
    if not attackers or not candidates:
        return sdk.block([])
    my_life = int(p.me.get("life", 40))
    inc = sum(
        max(0, int(cmap.get(a, {}).get("power") or 0))
        * (2 if sdk.has_keyword(cmap.get(a, {}), "double strike") else 1)
        for a in attackers
    )
    bf = p.view.get("battlefield") or []
    global_blk_cap = 999
    for c in bf:
        if cname(c) in ("Silent Arbiter", "Dueling Grounds"):
            global_blk_cap = 1
        elif cname(c) == "Caverns of Despair":
            global_blk_cap = min(global_blk_cap, 2)

    used = set()
    pairs = []
    for aid in attackers:
        if len(used) >= global_blk_cap:
            break
        ac = cmap.get(aid, {})
        ap = max(0, int(ac.get("power") or 0)) * (2 if sdk.has_keyword(ac, "double strike") else 1)
        a_dt = sdk.has_keyword(ac, "deathtouch")
        a_inf = sdk.has_keyword(ac, "infect")
        if sdk.has_keyword(ac, "menace"):
            continue
        for bid in candidates:
            if bid in used or (p.blocks is not None and [bid, aid] not in p.blocks):
                continue
            bc = cmap.get(bid, {})
            bn = cname(bc)
            bt = max(1, int(bc.get("toughness") or 0) - int(bc.get("damage") or 0))
            if bn == DOOM:
                if (bt > ap and not a_dt and not a_inf and ap <= 3) or inc >= my_life or (a_inf and ap >= 4):
                    pairs.append((bid, aid))
                    used.add(bid)
                    inc -= ap
                    break
            elif bn not in ("Divining Witch", MARVIN) and (inc >= my_life - 4 or (a_inf and ap >= 3)) and ap >= 2:
                pairs.append((bid, aid))
                used.add(bid)
                inc -= ap
                break
    return sdk.block(pairs)


def decide_picks(p: sdk.Prompt) -> dict:
    global _LAST_SEARCH_PICKED
    d = p.decision
    cmap = sdk.card_map(p.view)
    n = len(p.options)
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    if n == 0 or mx == 0:
        return p.pick([])
    bf = p.view.get("battlefield") or []
    my_bf = [c for c in bf if c.get("controller") == p.seat]
    enemy_bf = [c for c in bf if c.get("controller") != p.seat]
    src_card = cmap.get(d.get("source"), {})
    src_name = cname(src_card)
    my_life = int(p.me.get("life", 40))

    my_doom_on_stack = is_our_doom_tap_on_stack(p.view, p.seat)

    # CRITICAL: Mirror of Fate & Tainted Pact while Doom/Marvin/Cauldron {T} is on stack -> take 0 cards so library hits 0!
    if (src_name in ("Mirror of Fate", "Tainted Pact") or my_doom_on_stack) and p.kind == "pickCards" and mn == 0:
        return p.pick([])
    if (src_name == "Tainted Pact" or my_doom_on_stack) and p.kind == "pickOptions":
        for i, o in enumerate(p.options):
            if o.get("kind") == "no":
                return p.pick([i])

    # Command zone replacement: keep Doom in GRAVEYARD (never in exile!) ONLY when holding fast reanimation!
    if p.purpose == "commandZone" and p.kind == "pickOptions":
        hand_names = {cname(c) for c in (p.me.get("hand") or [])}
        doom_in_gy = any(cname(c) == DOOM for c in (p.me.get("graveyard") or ()))
        enemy_gy_lock = any(cname(c) in ("Dauthi Voidwalker", "Rest in Peace", "Leyline of the Void", "Grafdigger's Cage", CAULDRON) for c in enemy_bf)
        want_gy = doom_in_gy and not enemy_gy_lock and bool(hand_names & {"Reanimate", "Goryo's Vengeance", "Shallow Grave"}) and my_life > 7
        for i, o in enumerate(p.options):
            is_cmd = o.get("kind") == "yes" or (
                o.get("kind") == "destination" and isinstance(o.get("value"), dict) and o["value"].get("zone") == "command"
            )
            if is_cmd != want_gy:
                return p.pick([i])

    if p.kind == "pickOptions":
        # Choose "Human" first so Cavern of Souls & Secluded Courtyard cover BOTH Doctor Doom AND Divining Witch!
        for sub in ("Human", "Villain", "Sorcerer"):
            for i, o in enumerate(p.options):
                if o.get("kind") == "subtype" and o.get("value") == sub:
                    return p.pick([i])
        if src_name == "Bitter Triumph" and my_life > 8:
            for i, o in enumerate(p.options):
                if "life" in json.dumps(o, ensure_ascii=False).lower():
                    return p.pick([i])
        if src_name == "Beseech the Mirror":
            # Never free-cast Demonic Consultation / Tainted Pact / Inverter of Truth without Doom {T} on stack!
            forbid_free_cast = (p.purpose != "payCost") and (_LAST_SEARCH_PICKED in ("Demonic Consultation", "Tainted Pact", "Inverter of Truth"))
            want_kind = "no" if forbid_free_cast else "yes"
            for i, o in enumerate(p.options):
                if o.get("kind") == want_kind:
                    return p.pick([i])
        if p.purpose == "payCost":
            # Bolt MDFC lands: pay 3 life to enter UNTAPPED when healthy!
            if src_name in BOLT_MDFCS and my_life > 9:
                for i, o in enumerate(p.options):
                    if o.get("kind") == "yes":
                        return p.pick([i])
            # Counter enemy Rhystic Tutor for {2} if not mid-combo on our turn!
            if src_name == "Rhystic Tutor" and src_card.get("controller") != p.seat and p.view.get("active") != p.seat:
                for i, o in enumerate(p.options):
                    if o.get("kind") == "yes":
                        return p.pick([i])
            # Pay Ward if we targeted an enemy permanent with our own removal spell on top of stack!
            stack = p.view.get("stack") or []
            if any(it.get("controller") == p.seat and it.get("isSpell") for it in stack):
                if src_name not in ("Rhystic Study", "Mystic Remora", "Esper Sentinel", "Smothering Tithe") and src_name not in BOLT_MDFCS:
                    for i, o in enumerate(p.options):
                        if o.get("kind") == "yes":
                            return p.pick([i])
            for i, o in enumerate(p.options):
                if o.get("kind") == "no":
                    return p.pick([i])
        for i, o in enumerate(p.options):
            if o.get("kind") == "yes":
                return p.pick([i])

    if p.kind == "pickTargets":
        doom_in_cmd = any(cname(c) == DOOM for c in (p.me.get("command") or []))
        want_friendly = src_name in (
            "Manhole Cover", "Lightning Greaves", "Swiftfoot Boots",
            "Lavaspur Boots", "Conqueror's Flail", "Thousand-Year Elixir", "Plaza of Heroes", CAULDRON,
        )
        scored_t = []
        for i, t in enumerate(p.options):
            if isinstance(t, dict) and "object" in t:
                tc = cmap.get(t["object"], {})
                mine = tc.get("controller") == p.seat
                tn = cname(tc)
                if want_friendly:
                    if src_name == CAULDRON:
                        # Put +1/+1 counter on a non-Doom creature first so it becomes Needle-immune Doctor Doom #2!
                        sc = (225.0 if tn in (MARVIN, "Ornithopter of Paradise", "Leaden Myr", "Blood Pet") else (190.0 if tn == DOOM else 120.0)) if mine else -200.0
                    else:
                        sc = (200.0 if tn == DOOM else (175.0 if tn == MARVIN else 50.0)) if mine else -200.0
                else:
                    sc = -250.0 if mine else score_kill_target(tc, doom_in_cmd)
                scored_t.append((sc, i))
            elif isinstance(t, dict) and "player" in t:
                sid = t["player"]
                mine = sid == p.seat
                sc = (100.0 if mine else -100.0) if want_friendly else (-250.0 if mine else 80.0)
                scored_t.append((sc, i))
            else:
                scored_t.append((0.0, i))
        scored_t.sort(key=lambda x: x[0], reverse=True)
        if mn == 0:
            return p.pick([idx for sc, idx in scored_t if sc > 0][:mx])
        return p.pick([idx for _, idx in scored_t[:mn]])

    if p.kind == "pickCards":
        hand_ids = {c["id"] for c in (p.me.get("hand") or [])}
        in_hand = all(oid in hand_ids for oid in p.options)
        if p.purpose in ("search", "dig") and not in_hand:
            hand_names = {cname(c) for c in (p.me.get("hand") or [])}
            has_doom_bf = any(cname(c) == DOOM for c in my_bf)
            has_marvin_bf = any(cname(c) == MARVIN for c in my_bf)
            bypass_needle = (has_doom_bf and has_marvin_bf) or any(cname(c) == CAULDRON and c["id"] == _CAULDRON_DOOM_ID for c in my_bf)
            has_needle_lock = (not bypass_needle) and any(
                cname(c) in ("Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Phyrexian Revoker")
                for c in enemy_bf
            )
            has_global_act_lock = any(
                cname(c) in ("Linvala, Keeper of Silence", "Cursed Totem", "Damping Matrix", "Clarion Conqueror", "Humility")
                for c in enemy_bf
            )
            has_hard_lock = has_needle_lock or has_global_act_lock
            has_creature_lock = (
                (any(cname(c) == "Drannith Magistrate" for c in enemy_bf) and not has_doom_bf)
                or any(cname(c) in ("Linvala, Keeper of Silence", "Opposition Agent") for c in enemy_bf)
                or ((not bypass_needle) and any(cname(c) == "Phyrexian Revoker" for c in enemy_bf))
            )

            def t_score(idx: int) -> float:
                nm = cname(cmap.get(p.options[idx]))
                if is_land_name(nm):
                    return 120.0 if nm in ("Swamp", "Snow-Covered Swamp") else 90.0
                if src_name == "Urza's Saga":
                    if nm == "Lavaspur Boots" and not any(cname(c) in HASTE_EQUIP for c in my_bf):
                        return 195.0
                    if nm == "Sol Ring":
                        return 190.0
                # Against Pithing Needle / Sorcerous Spyglass / Revoker, Marvin ({2}) wins right through ALL of them!
                if has_needle_lock and nm == MARVIN and not has_marvin_bf and MARVIN not in hand_names:
                    return 196.0
                if has_hard_lock and nm in ("Zuko's Exile", "The Filigree Sylex", "Feed the Swarm", "Withering Torment", "Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember"):
                    if nm in ("Zuko's Exile", "The Filigree Sylex") and any(cname(c) in ("Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Cursed Totem") for c in enemy_bf):
                        return 192.0
                    if has_creature_lock and nm in ("Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember", "Feed the Swarm", "Withering Torment", "Zuko's Exile"):
                        return 188.0
                if has_creature_lock and nm in ("Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember", "Force of Despair", "Zuko's Exile"):
                    return 186.0
                if nm == "Demonic Consultation" and "Demonic Consultation" not in hand_names:
                    return 180.0
                if nm == "Tainted Pact" and "Tainted Pact" not in hand_names:
                    return 178.0
                if nm in ("Goryo's Vengeance", "Shallow Grave", "Reanimate") and any(cname(c) == DOOM for c in (p.me.get("graveyard") or ())):
                    return 174.0
                if nm in ("Dark Ritual", "Lotus Petal") and (hand_names & EMPTY_INSTANTS) and not has_doom_bf:
                    return 165.0
                if nm == MARVIN and has_doom_bf and not has_marvin_bf:
                    return 162.0
                if nm == "Divining Witch" and "Divining Witch" not in hand_names:
                    return 155.0
                if nm == "Mirror of Fate":
                    return 150.0
                if nm in ("Force of Despair", "Deadly Rollick", "Withering Boon", "Defense Grid", "Conqueror's Flail", "Lightning Greaves", "Lavaspur Boots", MARVIN):
                    return 140.0
                if nm == "Sol Ring":
                    return 138.0
                return 60.0

            ranked = sorted(range(n), key=t_score, reverse=True)
            chosen = ranked[:min(n, mx, max(mn, 1))]
            if chosen:
                _LAST_SEARCH_PICKED = cname(cmap.get(p.options[chosen[0]]))
            return p.pick(chosen)

        # Thoughtseize / Inquisition of Kozilek picking from an OPPONENT'S hand!
        if not in_hand:
            def opp_discard_score(idx: int) -> float:
                nm = cname(cmap.get(p.options[idx]))
                cmc, fl = cinfo(nm)
                if nm in ("Demonic Consultation", "Tainted Pact", "Mirror of Fate", "Inverter of Truth", "Divining Witch"):
                    return 210.0
                if nm in HARD_DOOM_LOCKS or nm in ("Drannith Magistrate", "Opposition Agent", "Grand Abolisher"):
                    return 195.0
                if (fl & F_COUNTERSPELL) or nm in ("Force of Despair", "Stifle", "Disallow", "Tale's End", "Voidslime", "Wash Away", "Counterspell", "Swan Song", "Dispel", "An Offer You Can't Refuse", "Dovin's Veto", "Arcane Denial", "Delay", "Negate", "Withering Boon"):
                    return 185.0
                if (fl & F_TUTOR) or nm in TUTORS or nm in ("Demonic Tutor", "Reanimate", "Goryo's Vengeance", "Shallow Grave"):
                    return 170.0
                if (fl & F_SPOT_REMOVAL) or nm in ("Swords to Plowshares", "Path to Exile", "Pongify", "Rapid Hybridization", "Resculpt", "Beast Within", "Generous Gift", "Zuko's Exile", "Deadly Rollick", "Snuff Out", "Dismember", "Go for the Throat"):
                    return 155.0
                return 60.0 + float(cmc) * 2.0

            ranked = sorted(range(n), key=opp_discard_score, reverse=True)
            return p.pick(ranked[:min(n, mx, max(mn, 1))])

        # Hand discard or Force of Despair pitch: NEVER discard/exile our combo win instants!
        if in_hand:
            keep_set = EMPTY_INSTANTS | {
                "Mirror of Fate", "Divining Witch", "Vampiric Tutor",
                "Goryo's Vengeance", "Shallow Grave", MARVIN,
                "Deadly Rollick", "Withering Boon", "Sudden Spoiling",
            }
            ranked = sorted(
                range(n),
                key=lambda idx: (
                    2 if cname(cmap.get(p.options[idx])) in EMPTY_INSTANTS else (1 if cname(cmap.get(p.options[idx])) in keep_set else 0),
                    -cinfo(cname(cmap.get(p.options[idx])))[0],
                ),
            )
            return p.pick(ranked[:max(mn, 1) if p.purpose not in ("cleanupDiscard", "discard") else mn])
    return p.pick(list(range(min(mn, n))))


def decide_name_card(p: sdk.Prompt) -> dict:
    """For Demonic Consultation / Divining Witch, name a valid card NOT in our mono-black deck!"""
    flt_raw = p.decision.get("filter")
    flt_txt = json.dumps(flt_raw, ensure_ascii=False).lower() if flt_raw is not None else ""
    forbid_land = (
        "nonland" in flt_txt
        or ("nontype" in flt_txt and '"land"' in flt_txt)
        or ('"land"' in flt_txt and '"not"' in flt_txt)
    )
    want_land = '"land"' in flt_txt and not forbid_land
    if want_land:
        return sdk.name_card("Island")
    return sdk.name_card("Lightning Bolt")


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
        return sdk.name_card("Lightning Bolt")
    return {"kind": "pass"}


def decide(p: sdk.Prompt) -> dict:
    d = p.decision
    try:
        if p.kind == "mulligan":
            return decide_mulligan(p)
        if p.kind == "priority":
            return decide_priority(p)
        if p.kind == "declareAttackers":
            return sdk.attack([])
        if p.kind == "declareBlockers":
            return decide_blockers(p)
        if p.kind in ("pickCards", "pickTargets", "pickOptions"):
            return decide_picks(p)
        if p.kind == "pickNumber":
            cmap = sdk.card_map(p.view)
            if cname(cmap.get(d.get("source"))) == "Everflowing Chalice":
                return sdk.number(max(int(d["min"]), min(int(d["max"]), 1)))
            return sdk.number(int(d["min"]))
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
