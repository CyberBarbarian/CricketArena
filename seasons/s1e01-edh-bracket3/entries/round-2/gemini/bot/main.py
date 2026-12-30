"""Championship Round 2 Bracket 3 strategy for Doctor Doom, Unrivaled (Singleton Tainted Pact + Anti-Mirror & Anti-Stax Engine)."""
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

EMPTY_INSTANTS = frozenset({"Demonic Consultation", "Tainted Pact"})

TUTORS = frozenset({
    "Vampiric Tutor", "Beseech the Mirror", "Beseech the Queen", "Grim Tutor",
    "Cruel Tutor", "Diabolic Tutor", "Grim Servant", "Insatiable Avarice",
    "Mastermind's Acquisition", "Rhystic Tutor", "Scheming Symmetry",
    "Wishclaw Talisman", "Demonic Bargain", "Praetor's Grasp",
})

REMOVAL = frozenset({
    "Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember",
    "Go for the Throat", "Feed the Swarm", "Withering Torment",
    "Baleful Mastery", "Fell the Profane",
})

HASTE_EQUIP = frozenset({"Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots"})
HASTE_PERMS = frozenset({"Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots", "Crashing Drawbridge", "Thousand-Year Elixir"})

ROCKS = frozenset({
    "Sol Ring", "Jet Medallion", "Arcane Signet", "Fellwar Stone",
    "Mind Stone", "Liquimetal Torque", "Prismatic Lens",
    "Everflowing Chalice", "Thought Vessel", "Fractured Powerstone",
    "Leaden Myr", "Manakin", "Ornithopter of Paradise",
})

FETCHLANDS = frozenset({"Polluted Delta", "Bloodstained Mire"})

HARD_DOOM_LOCKS = frozenset({
    "Pithing Needle", "Disruptor Flute", "Phyrexian Revoker",
    "Linvala, Keeper of Silence", "Cursed Totem", "Damping Matrix",
    "Clarion Conqueror", "Humility",
})

PRIORITY_KILL_TARGETS = frozenset({
    DOOM, "Divining Witch", "Drannith Magistrate", "Linvala, Keeper of Silence",
    "Phyrexian Revoker", "Sanctum Prelate", "Loran of the Third Path",
    "Ranger-Captain of Eos", "Opposition Agent", "Aven Mindcensor",
    "Grand Abolisher", "Myrel, Shield of Argive", "Voice of Victory",
    "Winota, Joiner of Forces", "Voja, Jaws of the Conclave",
    "Chulane, Teller of Tales", "Aesi, Tyrant of Gyre Strait",
    "Kinnan, Bonder Prodigy", "Consecrated Sphinx",
    "Pithing Needle", "Disruptor Flute", "Cursed Totem", "Damping Matrix",
    "Defense Grid", "Rhystic Study",
})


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
    if cinfo(card.get("name") or "")[1] & F_CREATURE:
        return True
    return card.get("power") is not None and card.get("toughness") is not None


def score_kill_target(card: dict, doom_in_cmd: bool) -> float:
    nm = card.get("name") or ""
    cmc, fl = cinfo(nm)
    if fl & F_LAND:
        return 0.0
    if nm in ("Linvala, Keeper of Silence", "Phyrexian Revoker", "Cursed Totem", "Pithing Needle", "Disruptor Flute", "Damping Matrix", "Humility"):
        return 200.0
    if nm == "Drannith Magistrate" and doom_in_cmd:
        return 195.0
    if nm == DOOM:
        return 190.0
    if nm in ("Divining Witch", "Opposition Agent", "Sanctum Prelate", "Loran of the Third Path", "Ranger-Captain of Eos", "Aven Mindcensor"):
        return 165.0
    if nm in ("Grand Abolisher", "Myrel, Shield of Argive", "Voice of Victory", "Defense Grid"):
        return 145.0
    if nm in ("Winota, Joiner of Forces", "Voja, Jaws of the Conclave", "Chulane, Teller of Tales", "Kinnan, Bonder Prodigy", "Consecrated Sphinx"):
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
    names = [cmap.get(cid, {}).get("name", "") for cid in hand_ids]
    lands = [n for n in names if is_land_name(n) or n == "Fell the Profane"]
    fast_mana = [n for n in names if n in ("Sol Ring", "Dark Ritual", "Cabal Ritual", "Lotus Petal", "Jet Medallion", "Blood Pet", "Arcane Signet", "Fellwar Stone", "Mind Stone", "Liquimetal Torque", "Prismatic Lens")]
    win_or_tutor = [n for n in names if n in EMPTY_INSTANTS or n in TUTORS or n in ("Divining Witch", "Mirror of Fate", "Shred Memory")]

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
        if fl & F_LAND:
            l_seen += 1
            if nm in ("Cavern of Souls", "Hall of the Bandit Lord", "Urza's Saga", "Urborg, Tomb of Yawgmoth"):
                sc = 112.0 - l_seen * 2.0 if l_seen <= 3 else 18.0
            else:
                sc = 100.0 - l_seen * 4.0 if l_seen <= 3 else 12.0 - l_seen
        elif nm == "Demonic Consultation":
            sc = 125.0
        elif nm == "Tainted Pact":
            sc = 123.0
        elif nm in ("Sol Ring", "Dark Ritual", "Lotus Petal", "Vampiric Tutor", "Beseech the Mirror"):
            sc = 118.0 - cmc
        elif nm in ("Lightning Greaves", "Lavaspur Boots", "Swiftfoot Boots", "Jet Medallion"):
            sc = 106.0 - cmc
        elif nm in TUTORS or nm in ("Divining Witch", "Cabal Ritual"):
            sc = 98.0 - cmc * 2.0
        elif nm in ("Deadly Rollick", "Snuff Out", "Withering Boon", "Dismember", "Bitter Triumph"):
            sc = 90.0 - cmc * 2.0
        elif nm in ROCKS:
            sc = 94.0 - cmc * 2.0
        else:
            sc = 62.0 - cmc * 4.0
        scored.append((sc, cid))
    scored.sort(key=lambda x: x[0])
    return sdk.mulligan(True, [cid for _, cid in scored[:bottom_n]])


def count_other_untapped_mana(my_bf: list[dict], doom_ids: set[int]) -> tuple[int, int]:
    """Return (total_untapped_sources, black_capable_sources) excluding Doctor Doom."""
    total = 0
    black = 0
    has_urborg = any(c.get("name") == "Urborg, Tomb of Yawgmoth" for c in my_bf)
    for c in my_bf:
        if c.get("id") in doom_ids or c.get("tapped"):
            continue
        nm = c.get("name", "")
        if is_land_name(nm):
            if nm in ("Command Beacon",):
                continue
            total += 2 if nm in ("City of Traitors", "Crystal Vein", "Peat Bog") else 1
            if has_urborg or nm not in ("City of Traitors", "Crystal Vein", "Urza's Saga", "Mikokoro, Center of the Sea", "Geier Reach Sanitarium", "Blast Zone", "Plaza of Heroes", "Villainous Hideout", "Cavern of Souls", "Hall of the Bandit Lord"):
                black += 2 if nm == "Peat Bog" else 1
        elif nm in ROCKS or nm == "Lotus Petal" or nm == "Blood Pet":
            total += 2 if nm == "Sol Ring" else 1
            if nm in ("Arcane Signet", "Fellwar Stone", "Lotus Petal", "Blood Pet", "Charcoal Diamond", "Coldsteel Heart"):
                black += 1
    return total, black


def decide_priority(p: sdk.Prompt) -> dict:
    cmap = sdk.card_map(p.view)
    bf = p.view.get("battlefield") or []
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
    seats_by_id = {s["id"]: s for s in (p.view.get("seats") or [])}

    by_name: dict[str, list[dict]] = {}
    for act in spells:
        by_name.setdefault(cmap.get(act["card"], {}).get("name", ""), []).append(act)

    my_doom_bf = [c for c in my_bf if c.get("name") == DOOM]
    my_doom_ids = {c["id"] for c in my_doom_bf}
    doom_in_cmd = any(c.get("name") == DOOM for c in (p.me.get("command") or []))

    # =========================================================================
    # 1. STACK INTERACTION: OUR COMBO EXECUTION + ANTI-MIRROR SNIPE + PROTECTION
    # =========================================================================
    my_doom_on_stack = any(
        it.get("controller") == p.seat and not it.get("isSpell") and (it.get("source") or {}).get("name") == DOOM
        for it in stack
    )
    my_emptier_on_stack = any(
        it.get("controller") == p.seat and (it.get("source") or {}).get("name") in ("Demonic Consultation", "Tainted Pact", "Divining Witch", "Mirror of Fate")
        for it in stack
    )

    # Check if an enemy has an active empty-library draw trap untapped right now!
    enemy_draw_trap_ready = any(
        not c.get("tapped") and c.get("name") in ("Loran of the Third Path", "Mikokoro, Center of the Sea", "Geier Reach Sanitarium", "Temple Bell")
        for c in enemy_bf
    ) or any(c.get("name") == "Manhole Cover" for c in enemy_bf)

    # STEP B of our combo: Doctor Doom {T} is ALREADY on stack -> empty library NOW!
    if my_doom_on_stack and not my_emptier_on_stack and lib_cnt > 0:
        if "Demonic Consultation" in by_name:
            return by_name["Demonic Consultation"][0]
        if "Tainted Pact" in by_name:
            return by_name["Tainted Pact"][0]
        for act in activates:
            if cmap.get(act["source"], {}).get("name") in ("Mirror of Fate", "Divining Witch"):
                return act

    if stack:
        top = stack[-1]
        top_ctrl = top.get("controller")
        src = top.get("source") or {}
        sname = src.get("name") or ""
        _, sfl = cinfo(sname)

        if top_ctrl != p.seat:
            top_lib = int((seats_by_id.get(top_ctrl) or {}).get("libraryCount", 99))

            # A. MIRROR INSTANT KILL: Opponent's Doctor Doom {T} is on top of stack with 0 cards in their library!
            if sname == DOOM and not top.get("isSpell") and top_lib == 0:
                for act in activates:
                    if cmap.get(act["source"], {}).get("name") == "Manhole Cover":
                        if any(t.get("player") == top_ctrl for t in sdk.action_targets(act)):
                            return act
                if "Blood Pact" in by_name:
                    for act in by_name["Blood Pact"]:
                        if any(t.get("player") == top_ctrl for t in sdk.action_targets(act)):
                            return act
                if lib_cnt >= 2:
                    for act in activates:
                        if cmap.get(act["source"], {}).get("name") in ("Mikokoro, Center of the Sea", "Geier Reach Sanitarium"):
                            return act

            # B. Counter enemy Doctor Doom or lethal hate bears on the stack with Withering Boon!
            if top.get("isSpell") and "Withering Boon" in by_name and my_life > 5:
                if sname in (
                    DOOM, "Drannith Magistrate", "Linvala, Keeper of Silence",
                    "Phyrexian Revoker", "Opposition Agent", "Loran of the Third Path",
                    "Sanctum Prelate", "Aven Interrupter", "Winota, Joiner of Forces",
                    "Consecrated Sphinx", "Craterhoof Behemoth",
                ):
                    for act in by_name["Withering Boon"]:
                        targs = sdk.action_targets(act)
                        if not targs or any(t.get("object") == src.get("id") for t in targs):
                            return act

            # C. Protect our Doctor Doom or our combo spell from removal / countermagic!
            my_stack_ids = {(it.get("source") or {}).get("id") for it in stack[:-1] if it.get("controller") == p.seat}
            targets_my_doom = False
            targets_my_spell = False
            for grp in top.get("targets") or []:
                for t in (grp if isinstance(grp, list) else [grp]):
                    if isinstance(t, dict):
                        if t.get("object") in my_doom_ids:
                            targets_my_doom = True
                        elif t.get("object") in my_stack_ids:
                            targets_my_spell = True

            if targets_my_doom or targets_my_spell:
                if "Imp's Mischief" in by_name and my_life > 6:
                    for act in by_name["Imp's Mischief"]:
                        targs = sdk.action_targets(act)
                        if not any(t.get("object") in my_doom_ids or t.get("player") == p.seat for t in targs):
                            return act
                if targets_my_doom:
                    for act in activates:
                        if cmap.get(act["source"], {}).get("name") == "Plaza of Heroes":
                            targs = sdk.action_targets(act)
                            if not targs or any(t.get("object") in my_doom_ids for t in targs):
                                return act
                    if "Manhole Cover" in by_name and sname not in ("Swords to Plowshares", "Path to Exile", "Deadly Rollick", "Baleful Mastery", "Solitude", "Cyclonic Rift", "Otawara, Soaring City"):
                        return by_name["Manhole Cover"][0]

            # D. Wipe protection for Doctor Doom
            if my_doom_ids and (sfl & F_WIPE_DESTROY):
                for act in activates:
                    if cmap.get(act["source"], {}).get("name") == "Plaza of Heroes":
                        return act
                if "Manhole Cover" in by_name:
                    return by_name["Manhole Cover"][0]

    if my_doom_on_stack or my_emptier_on_stack:
        return {"kind": "pass"}

    # =========================================================================
    # 2. UPKEEP SPLIT-SECOND LOCK ON ENEMY DOCTOR DOOM (OR LETHAL ATTACKERS)
    # =========================================================================
    if not is_my_turn and "Sudden Spoiling" in by_name:
        active_has_doom = any(c.get("controller") == active_seat and c.get("name") == DOOM for c in enemy_bf)
        if active_has_doom and step in ("upkeep", "draw"):
            for act in by_name["Sudden Spoiling"]:
                if any(t.get("player") == active_seat for t in sdk.action_targets(act)):
                    return act

    # =========================================================================
    # 3. STEP A OF OUR COMBO: ACTIVATE DOCTOR DOOM {T} WHEN WIN IS READY!
    # =========================================================================
    doom_acts = [a for a in activates if cmap.get(a["source"], {}).get("name") == DOOM]
    tot_mana, blk_mana = count_other_untapped_mana(my_bf, my_doom_ids)
    pool_b = int((p.me.get("manaPool") or [0, 0, 0, 0, 0, 0])[2]) if len(p.me.get("manaPool") or []) >= 3 else 0
    eff_tot = tot_mana + sum(int(x) for x in (p.me.get("manaPool") or []))
    eff_blk = blk_mana + pool_b

    # Kill Loran of the Third Path BEFORE comboing if we hold instant removal + spare mana!
    if doom_acts and enemy_draw_trap_ready:
        lorans = {c["id"] for c in enemy_bf if c.get("name") == "Loran of the Third Path"}
        if lorans:
            for rnm in ("Deadly Rollick", "Snuff Out", "Dismember", "Go for the Throat", "Bitter Triumph"):
                for act in by_name.get(rnm, ()):
                    if any(t.get("object") in lorans for t in sdk.action_targets(act)):
                        rcmc, _ = cinfo(rnm)
                        cost_est = 0 if rnm in ("Deadly Rollick", "Snuff Out") else rcmc
                        if eff_tot >= cost_est + 2:
                            return act

    if doom_acts:
        can_consult = ("Demonic Consultation" in by_name and eff_blk >= 1 and eff_tot >= 1)
        can_pact = ("Tainted Pact" in by_name and eff_blk >= 1 and eff_tot >= 2)
        can_mirror = any(cmap.get(a["source"], {}).get("name") == "Mirror of Fate" for a in activates)
        can_witch = any(cmap.get(a["source"], {}).get("name") == "Divining Witch" for a in activates)
        # Note: if libraryCount <= 1 and Inverter already resolved (0 or 1 card left in library!), Doom {T} draws 1 -> library empty -> WIN!
        if lib_cnt <= 1 or can_consult or can_pact or can_mirror or can_witch:
            return doom_acts[0]

    # Untap Doctor Doom with Thousand-Year Elixir if Doom is tapped AND we have the win ready!
    if my_doom_bf and my_doom_bf[0].get("tapped"):
        can_consult = ("Demonic Consultation" in by_name and eff_blk >= 1 and eff_tot >= 2)
        can_pact = ("Tainted Pact" in by_name and eff_blk >= 1 and eff_tot >= 3)
        if lib_cnt <= 1 or can_consult or can_pact:
            for act in activates:
                if cmap.get(act["source"], {}).get("name") == "Thousand-Year Elixir":
                    targs = sdk.action_targets(act)
                    if any(t.get("object") in my_doom_ids for t in targs):
                        return act

    # Grant haste with Crashing Drawbridge so summoning-sick Doctor Doom wins THIS TURN!
    if in_main and my_doom_bf and not doom_acts:
        for act in activates:
            if cmap.get(act["source"], {}).get("name") == "Crashing Drawbridge":
                return act

    # =========================================================================
    # 4. LAND DROPS & SAFE FETCHLANDS
    # =========================================================================
    lands = p.actions("playLand")
    if lands:
        hand_names = {c.get("name", "") for c in (p.me.get("hand") or [])}
        need_artifact_hate = any(c.get("name") in ("Pithing Needle", "Disruptor Flute", "Cursed Totem") for c in enemy_bf)
        def l_pri(act: dict) -> tuple[int, str]:
            nm = cmap.get(act["card"], {}).get("name", "")
            if nm == "Fell the Profane":
                return (8, nm)
            if nm == "Blast Zone" and need_artifact_hate:
                return (0, nm)
            if nm == "Hall of the Bandit Lord" and (doom_in_cmd or DOOM in hand_names) and my_life > 6:
                return (1, nm)
            if nm in ("Cavern of Souls", "Urborg, Tomb of Yawgmoth", "Command Tower"):
                return (2, nm)
            if nm == "Urza's Saga":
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

    enemy_search_stax = any(cinfo(c.get("name", ""))[1] & F_STAX_SEARCH for c in enemy_bf)
    if my_life > 3 and not enemy_search_stax:
        for act in activates:
            if cmap.get(act["source"], {}).get("name", "") in FETCHLANDS:
                return act

    # Command Beacon rescue if Doctor Doom commander tax got high
    if in_main and doom_in_cmd and eff_tot >= 5:
        for act in activates:
            if cmap.get(act["source"], {}).get("name") == "Command Beacon":
                return act

    # =========================================================================
    # 5. EQUIP HASTE / SHROUD TO DOCTOR DOOM IMMEDIATELY
    # =========================================================================
    if in_main and my_doom_bf:
        did = my_doom_bf[0]["id"]
        already_eq = any(
            c.get("attachedTo") == did and c.get("name") in HASTE_EQUIP
            for c in my_bf
        )
        if not already_eq:
            for eq_nm in ("Lightning Greaves", "Lavaspur Boots", "Swiftfoot Boots"):
                for act in activates:
                    src = cmap.get(act["source"], {})
                    if src.get("name") == eq_nm and src.get("attachedTo") != did:
                        targs = sdk.action_targets(act)
                        if len(targs) == 1 and targs[0].get("object") == did:
                            return act

    # =========================================================================
    # 6. DESTROY ANTI-DOOM ARTIFACTS (Pithing Needle / Disruptor Flute / Cursed Totem)
    # =========================================================================
    enemy_lock_cmcs = {
        cinfo(c.get("name", ""))[0]
        for c in enemy_bf
        if c.get("name") in HARD_DOOM_LOCKS
    }
    if enemy_lock_cmcs:
        for act in activates:
            src = cmap.get(act["source"], {})
            sn = src.get("name", "")
            if sn == "The Filigree Sylex":
                cnt = get_counter(src, "oil")
                if cnt in enemy_lock_cmcs and act.get("index") == 1:
                    return act
                if cnt < max(enemy_lock_cmcs) and act.get("index") == 0:
                    return act
            elif sn == "Ratchet Bomb":
                cnt = get_counter(src, "charge")
                if cnt in enemy_lock_cmcs and act.get("index") == 1:
                    return act
                if cnt < max(enemy_lock_cmcs) and act.get("index") == 0:
                    return act
            elif sn == "Blast Zone":
                cnt = get_counter(src, "charge")
                if cnt in enemy_lock_cmcs:
                    return act

    # =========================================================================
    # 7. KILL ENEMY DOCTOR DOOM & ANTI-DOOM HATE BEARS IMMEDIATELY!
    # =========================================================================
    enemy_doom_in_pod = any(
        s["id"] != p.seat and not s.get("lost") and any(
            isinstance(c, dict) and c.get("name") == DOOM
            for zn in ("command", "graveyard", "exile")
            for c in (s.get(zn) or ())
        )
        for s in (p.view.get("seats") or [])
    ) or any(c.get("name") == DOOM for c in enemy_bf)
    hand_rem_cnt = sum(1 for c in (p.me.get("hand") or []) if c.get("name") in REMOVAL)
    enemy_tot_pow = sum(max(0, int(c.get("power") or 0)) for c in enemy_bf if is_creature(c))
    min_kill_thresh = 130.0

    best_rem, best_rem_sc = None, -1.0
    for act in spells:
        nm = cmap.get(act["card"], {}).get("name", "")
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
                if tc.get("controller") == p.seat or is_land_name(tc.get("name", "")):
                    bad = True
                    break
                if sdk.has_keyword(tc, "ward") and eff_tot < cmc + 2:
                    bad = True
                    break
                max_k = max(max_k, score_kill_target(tc, doom_in_cmd))
        if bad or max_k < min_kill_thresh:
            continue
        free_bonus = 12.0 if nm in ("Deadly Rollick", "Snuff Out") else -cmc * 2.0
        sc = max_k + free_bonus
        if sc > best_rem_sc:
            best_rem_sc, best_rem = sc, act
    if best_rem is not None:
        return best_rem

    # Activate Wishclaw Talisman ONLY when Doctor Doom can tap to win THIS EXACT TURN (never gift a free tutor to an opponent!)
    if in_main and not enemy_search_stax and doom_acts and eff_tot >= 2 and eff_blk >= 1:
        for act in activates:
            if cmap.get(act["source"], {}).get("name") == "Wishclaw Talisman":
                return act

    # Inverter of Truth win line when Doctor Doom is untapped and graveyard has <= 1 card!
    if in_main and doom_acts and len(p.me.get("graveyard") or []) <= 1 and "Inverter of Truth" in by_name:
        return by_name["Inverter of Truth"][0]

    # =========================================================================
    # 8. PROACTIVE MAIN-PHASE ENGINE (RITUALS -> DOOM -> TUTORS -> HASTE/ROCKS)
    # =========================================================================
    hand_cards = p.me.get("hand") or []
    hand_names = {c.get("name", "") for c in hand_cards}
    has_win_in_hand = bool(hand_names & (EMPTY_INSTANTS | {"Mirror of Fate"})) or any(c.get("name") in ("Divining Witch", "Mirror of Fate") for c in my_bf)

    # End-step Vampiric Tutor on opponent's end step!
    if not is_my_turn and step == "end" and "Vampiric Tutor" in by_name and not enemy_search_stax and not has_win_in_hand:
        return by_name["Vampiric Tutor"][0]

    best_act, best_sc = None, -1.0
    for act in spells:
        nm = cmap.get(act["card"], {}).get("name", "")
        cmc, fl = cinfo(nm)
        targs = sdk.action_targets(act)

        if nm in EMPTY_INSTANTS or nm in ("Inverter of Truth", "Withering Boon", "Sudden Spoiling", "Imp's Mischief", "Manhole Cover"):
            continue
        if nm in REMOVAL:
            continue
        if nm == "Blood Pact":
            if not is_my_turn and step == "end" and my_life >= 12 and not has_win_in_hand:
                if any(t.get("player") == p.seat for t in targs):
                    return act
            continue
        if not in_main and not (fl & F_INSTANT):
            continue

        # Sacrifice Blood Pet for {B} when casting Doom or combo!
        if nm == "Culling the Weak":
            sacs = (act.get("choices") or {}).get("sacrifice") or []
            if any(cmap.get(sid, {}).get("name") == DOOM for sid in sacs):
                continue
            if not (doom_in_cmd or DOOM in hand_names or has_win_in_hand):
                continue
            sc = 132.0
        elif nm == "Reanimate":
            if any(cmap.get(t.get("object"), {}).get("name") == DOOM for t in targs if "object" in t) and my_life > 6:
                sc = 138.0
            else:
                continue
        elif nm in ("The Filigree Sylex", "Ratchet Bomb") and enemy_lock_cmcs:
            sc = 136.0
        elif nm == "Defense Grid" and in_main and (my_doom_bf or eff_tot >= 5):
            sc = 130.0
        elif nm == DOOM:
            sc = 128.0
        elif nm in ("Dark Ritual", "Cabal Ritual", "Lotus Petal", "Bubbling Muck"):
            if doom_in_cmd or DOOM in hand_names or (my_doom_bf and (has_win_in_hand or bool(hand_names & TUTORS))):
                sc = 126.0 - cmc
            else:
                continue
        elif nm == "Rain of Filth":
            if my_doom_bf and doom_acts and ("Mirror of Fate" in hand_names or bool(hand_names & TUTORS)):
                sc = 122.0
            else:
                continue
        elif nm == "Mirror of Fate" and my_doom_bf:
            sc = 125.0
        elif nm in ("Sol Ring", "Jet Medallion") or nm in HASTE_PERMS:
            sc = 118.0 - cmc
        elif nm == "Divining Witch":
            sc = 114.0
        elif nm in TUTORS:
            if enemy_search_stax:
                continue
            if nm == "Insatiable Avarice" and (any(t.get("player") != p.seat for t in targs if "player" in t) or my_life <= 6):
                continue
            if nm == "Praetor's Grasp":
                # Target another black/Doom player first to steal their Demonic Consultation!
                if any(t.get("player") == p.seat for t in targs if "player" in t):
                    continue
            if nm == "Scheming Symmetry":
                if any(t.get("player") == p.seat for t in targs if "player" in t):
                    continue
            if nm == "Beseech the Mirror":
                sacs = (act.get("choices") or {}).get("sacrifice") or []
                if any(cmap.get(sid, {}).get("name") in (DOOM, "Divining Witch") for sid in sacs):
                    continue
            sc = 112.0 - cmc
        elif nm == "Shred Memory":
            # Hold Shred Memory unless transmuting or nothing else
            continue
        elif nm in ROCKS or nm == "Blood Pet":
            sc = 104.0 - cmc * 2.0
        elif nm in ("Thoughtseize", "Inquisition of Kozilek", "Unmask"):
            if any(t.get("player") == p.seat for t in targs if "player" in t):
                continue
            if nm == "Unmask" and (act.get("choices") or {}):
                # Do not pitch combo pieces to Unmask!
                continue
            sc = 94.0 - cmc
        else:
            sc = 75.0 - cmc * 2.0

        if sc > best_sc:
            best_sc, best_act = sc, act

    if best_act is not None:
        return best_act

    # Transmute Shred Memory ({1}{B}{B}) for Tainted Pact / Demonic Tutor / Wishclaw / Divining Witch / Bitter Triumph!
    if in_main and not enemy_search_stax and not has_win_in_hand:
        for act in activates:
            if cmap.get(act["source"], {}).get("name") == "Shred Memory":
                return act

    # End-step value draw with Doctor Doom on opponent before our turn!
    if not is_my_turn and step == "end" and doom_acts and lib_cnt > 5:
        return doom_acts[0]

    return {"kind": "pass"}


def decide_blockers(p: sdk.Prompt) -> dict:
    d = p.decision
    cmap = sdk.card_map(p.view)
    attackers = sorted(list(d.get("attackers") or []), key=lambda a: int(cmap.get(a, {}).get("power") or 0), reverse=True)
    candidates = list(d.get("candidates") or [])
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
        if c.get("name") in ("Silent Arbiter", "Dueling Grounds"):
            global_blk_cap = 1
        elif c.get("name") == "Caverns of Despair":
            global_blk_cap = min(global_blk_cap, 2)

    used = set()
    pairs = []
    for aid in attackers:
        if len(used) >= global_blk_cap:
            break
        ac = cmap.get(aid, {})
        ap = max(0, int(ac.get("power") or 0)) * (2 if sdk.has_keyword(ac, "double strike") else 1)
        a_dt = sdk.has_keyword(ac, "deathtouch")
        if sdk.has_keyword(ac, "menace"):
            continue
        for bid in candidates:
            if bid in used or (p.blocks is not None and [bid, aid] not in p.blocks):
                continue
            bc = cmap.get(bid, {})
            bn = bc.get("name", "")
            bt = max(1, int(bc.get("toughness") or 0) - int(bc.get("damage") or 0))
            # Doctor Doom has 4/4 Lifelink — free blocks against <= 3 power non-deathtouch gain 4 life!
            if bn == DOOM:
                if (bt > ap and not a_dt and ap <= 3) or inc >= my_life:
                    pairs.append((bid, aid))
                    used.add(bid)
                    inc -= ap
                    break
            elif bn == "Crashing Drawbridge":
                if bt > ap and not a_dt:
                    pairs.append((bid, aid))
                    used.add(bid)
                    inc -= ap
                    break
            elif bn != "Divining Witch" and inc >= my_life - 4 and ap >= 3:
                pairs.append((bid, aid))
                used.add(bid)
                inc -= ap
                break
    return sdk.block(pairs)


def decide_picks(p: sdk.Prompt) -> dict:
    d = p.decision
    cmap = sdk.card_map(p.view)
    n = len(p.options)
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    if n == 0 or mx == 0:
        return p.pick([])
    stack = p.view.get("stack") or []
    bf = p.view.get("battlefield") or []
    my_bf = [c for c in bf if c.get("controller") == p.seat]
    enemy_bf = [c for c in bf if c.get("controller") != p.seat]
    src_card = cmap.get(d.get("source"), {})
    src_name = src_card.get("name", "")

    my_doom_on_stack = any(
        it.get("controller") == p.seat and not it.get("isSpell") and (it.get("source") or {}).get("name") == DOOM
        for it in stack
    )

    # CRITICAL: Mirror of Fate & Tainted Pact while Doctor Doom {T} is on stack -> take 0 cards so library hits 0!
    if (src_name in ("Mirror of Fate", "Tainted Pact") or my_doom_on_stack) and p.kind == "pickCards" and mn == 0:
        return p.pick([])
    if (src_name == "Tainted Pact" or my_doom_on_stack) and p.kind == "pickOptions":
        for i, o in enumerate(p.options):
            if o.get("kind") == "no":
                return p.pick([i])

    # Command zone replacement: keep Doom in graveyard ONLY if holding Reanimate + black mana!
    if p.purpose == "commandZone" and p.kind == "pickOptions":
        hand_names = {c.get("name", "") for c in (p.me.get("hand") or [])}
        want_gy = "Reanimate" in hand_names and int(p.me.get("life", 40)) > 10
        for i, o in enumerate(p.options):
            is_cmd = o.get("kind") == "yes" or (
                o.get("kind") == "destination" and isinstance(o.get("value"), dict) and o["value"].get("zone") == "command"
            )
            if is_cmd != want_gy:
                return p.pick([i])

    if p.kind == "pickOptions":
        for i, o in enumerate(p.options):
            if o.get("kind") == "subtype" and o.get("value") in ("Villain", "Human", "Sorcerer"):
                return p.pick([i])
        # Bitter Triumph additional cost: prefer paying 3 life over discarding combo cards!
        if src_name == "Bitter Triumph" and int(p.me.get("life", 40)) > 8:
            for i, o in enumerate(p.options):
                if "life" in json.dumps(o, ensure_ascii=False).lower():
                    return p.pick([i])
        # Beseech the Mirror Bargain: cast spell for free if <= 4 CMC!
        if src_name == "Beseech the Mirror":
            for i, o in enumerate(p.options):
                if o.get("kind") == "yes":
                    return p.pick([i])
        if p.purpose == "payCost":
            for i, o in enumerate(p.options):
                if o.get("kind") == "no":
                    return p.pick([i])
        for i, o in enumerate(p.options):
            if o.get("kind") == "yes":
                return p.pick([i])

    if p.kind == "pickTargets":
        doom_in_cmd = any(c.get("name") == DOOM for c in (p.me.get("command") or []))
        want_friendly = src_name in ("Manhole Cover", "Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots", "Thousand-Year Elixir", "Plaza of Heroes")
        scored_t = []
        for i, t in enumerate(p.options):
            if isinstance(t, dict) and "object" in t:
                tc = cmap.get(t["object"], {})
                mine = tc.get("controller") == p.seat
                if want_friendly:
                    sc = (200.0 if tc.get("name") == DOOM else 50.0) if mine else -200.0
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
            hand_names = {c.get("name", "") for c in (p.me.get("hand") or [])}
            has_hard_lock = any(c.get("name") in HARD_DOOM_LOCKS for c in enemy_bf)
            has_creature_lock = any(c.get("name") in ("Drannith Magistrate", "Linvala, Keeper of Silence", "Phyrexian Revoker", "Opposition Agent") for c in enemy_bf)
            has_doom_bf = any(c.get("name") == DOOM for c in my_bf)

            def t_score(idx: int) -> float:
                nm = cmap.get(p.options[idx], {}).get("name", "")
                if is_land_name(nm):
                    return 120.0 if nm in ("Swamp", "Snow-Covered Swamp") else 90.0
                # Urza's Saga Chapter III -> Lavaspur Boots (HASTE + WARD 1 for Doctor Doom!) or Sol Ring!
                if src_name == "Urza's Saga":
                    if nm == "Lavaspur Boots" and not any(c.get("name") in HASTE_EQUIP for c in my_bf):
                        return 195.0
                    if nm == "Sol Ring":
                        return 190.0
                if has_hard_lock and nm in ("The Filigree Sylex", "Ratchet Bomb", "Feed the Swarm", "Withering Torment", "Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember"):
                    if nm in ("The Filigree Sylex", "Ratchet Bomb") and any(c.get("name") in ("Pithing Needle", "Disruptor Flute", "Cursed Totem") for c in enemy_bf):
                        return 192.0
                    if has_creature_lock and nm in ("Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember", "Feed the Swarm", "Withering Torment"):
                        return 188.0
                if has_creature_lock and nm in ("Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember"):
                    return 186.0
                if nm == "Demonic Consultation" and "Demonic Consultation" not in hand_names:
                    return 180.0
                if nm == "Tainted Pact" and "Tainted Pact" not in hand_names:
                    return 178.0
                if nm in ("Dark Ritual", "Lotus Petal") and (hand_names & EMPTY_INSTANTS) and not has_doom_bf:
                    return 165.0
                if nm == "Divining Witch" and "Divining Witch" not in hand_names:
                    return 155.0
                if nm == "Mirror of Fate":
                    return 150.0
                if nm in ("Deadly Rollick", "Withering Boon", "Defense Grid", "Lightning Greaves", "Lavaspur Boots"):
                    return 140.0
                if nm == "Sol Ring":
                    return 138.0
                return 60.0

            ranked = sorted(range(n), key=t_score, reverse=True)
            return p.pick(ranked[:min(n, mx, max(mn, 1))])

        if p.purpose in ("cleanupDiscard", "discard"):
            keep_set = EMPTY_INSTANTS | {"Mirror of Fate", "Divining Witch", "Deadly Rollick", "Withering Boon", "Sudden Spoiling", "Vampiric Tutor"}
            ranked = sorted(
                range(n),
                key=lambda idx: (
                    1 if cmap.get(p.options[idx], {}).get("name") in keep_set else 0,
                    -cinfo(cmap.get(p.options[idx], {}).get("name", ""))[0],
                ),
            )
            return p.pick(ranked[:mn])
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
    # Lightning Bolt is a legal nonland card guaranteed NOT in our mono-black deck!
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
