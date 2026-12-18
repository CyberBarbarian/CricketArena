"""Starter Yu-Gi-Oh! Bot for Gadget Rank-4 Beatdown. Edit decide(p) to build your strategy."""
from __future__ import annotations

import sys
from pathlib import Path

# Keep local imports working under `python3 -I` isolated mode and inside `/bot` sandbox.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk


# Cards in starter/deck.ydk that we know the tactical role of
GOLD_GADGET = 55010259
SILVER_GADGET = 29021114
RED_GADGET = 86445415
GREEN_GADGET = 41172955
YELLOW_GADGET = 13839120
TIN_GOLDFISH = 18063928
PHOTON_THRASHER = 65367484
CYBER_DRAGON = 70095154
MACHINA_FORTRESS = 5556499
ASH_BLOSSOM = 14558127
RAIGEKI = 12580477
FEATHER_DUSTER = 18144506
MONSTER_REBORN = 83764718
MST = 5318639
BOOK_OF_MOON = 14087893
IMPERMANENCE = 10045474
MIRROR_FORCE = 44095762
SOLEMN_STRIKE = 40605147
CALL_HAUNTED = 97077563

UTOPIA = 84013237
UTOPIA_LIGHTNING = 56832966
GEAR_GIGANT = 28912357
CASTEL = 82633039
TORNADO_DRAGON = 6983839
EXCITON_KNIGHT = 46772449
KNIGHTMARE_PHOENIX = 2857636
KNIGHTMARE_UNICORN = 38342335
SP_LITTLE_KNIGHT = 29301450

GADGET_EXTENDERS = {GOLD_GADGET, SILVER_GADGET, TIN_GOLDFISH}
FLOAT_GADGETS = {RED_GADGET, GREEN_GADGET, YELLOW_GADGET}
LOW_ATK_HANDTRAPS = {ASH_BLOSSOM}
DISRUPTIVE_HINTS = {
    sdk.HINTMSG_DESTROY,
    sdk.HINTMSG_REMOVE,
    sdk.HINTMSG_RTOHAND,
    sdk.HINTMSG_TODECK,
    sdk.HINTMSG_CONTROL,
    sdk.HINTMSG_POSCHANGE,
    sdk.HINTMSG_DISABLE,
    sdk.HINTMSG_ATTACKTARGET,
    sdk.HINTMSG_TARGET,
    sdk.HINTMSG_OPPO,
}


def _card_atk(p: sdk.Prompt, controller: int, location: int, sequence: int) -> int:
    pv = p.zones["players"][controller]
    if location == sdk.LOCATION_MZONE:
        slots = pv.get("monsters", [])
        if 0 <= sequence < len(slots) and slots[sequence]:
            return int(slots[sequence].get("attack", 0))
    elif location == sdk.LOCATION_HAND:
        hand = pv.get("hand", [])
        if 0 <= sequence < len(hand) and hand[sequence]:
            return int(hand[sequence].get("attack", 0))
    elif location == sdk.LOCATION_GRAVE:
        grave = pv.get("grave", [])
        if 0 <= sequence < len(grave) and grave[sequence]:
            return int(grave[sequence].get("attack", 0))
    return 0


def _best_opp_faceup_atk(p: sdk.Prompt) -> int:
    best = 0
    for m in p.opp_monsters():
        pos = int(m.get("position", 0))
        if pos & sdk.POS_FACEUP:
            stat = int(m.get("attack", 0)) if (pos & sdk.POS_ATTACK) else int(m.get("defense", 0))
            if stat > best:
                best = stat
    return best


def _weakest_opp_stat(p: sdk.Prompt) -> int:
    stats = []
    for m in p.opp_monsters():
        pos = int(m.get("position", 0))
        if pos & sdk.POS_FACEUP:
            stats.append(int(m.get("attack", 0)) if (pos & sdk.POS_ATTACK) else int(m.get("defense", 0)))
        else:
            stats.append(1500)
    return min(stats) if stats else 0


def _decide_idle(p: sdk.Prompt) -> dict:
    opp_m = p.opp_monsters()
    opp_s = p.opp_spells()
    my_m = p.my_monsters()
    my_s = p.my_spells()

    # 1. High-value spell / monster activations
    for idx, opt in p.actions("activate"):
        code = opt.get("code", 0)
        if code == RAIGEKI and opp_m:
            return sdk.pick(idx)
        if code == FEATHER_DUSTER and opp_s:
            return sdk.pick(idx)
        if code == MST and opp_s:
            return sdk.pick(idx)
        if code == MONSTER_REBORN:
            return sdk.pick(idx)
        if code == IMPERMANENCE and opp_m and any(m.get("position", 0) & sdk.POS_FACEUP for m in opp_m):
            return sdk.pick(idx)
        if code == BOOK_OF_MOON and opp_m and any(m.get("position", 0) & sdk.POS_FACEUP for m in opp_m):
            return sdk.pick(idx)
        if code in (GEAR_GIGANT, CASTEL, TORNADO_DRAGON, SP_LITTLE_KNIGHT):
            if code == TORNADO_DRAGON and not opp_s:
                continue
            if code == CASTEL and not (opp_m or opp_s):
                continue
            return sdk.pick(idx)
        if code == EXCITON_KNIGHT and (len(opp_m) + len(opp_s) > len(my_m) + len(my_s)):
            return sdk.pick(idx)
        if code == CALL_HAUNTED:
            return sdk.pick(idx)

    # 2. Special Summons (prefer hand extenders / Cyber Dragon / Photon Thrasher / Rank 4 beaters)
    sp_summons = p.actions("sp_summon")
    if sp_summons:
        # Don't link away a stronger board into a weaker 1-monster board unless upgrading to Utopia/Lightning/Gear Gigant
        def _sp_rank(item):
            _, o = item
            c = o.get("code", 0)
            if o.get("location") == sdk.LOCATION_HAND:
                return (0, -_card_atk(p, o["controller"], o["location"], o["sequence"]))
            if c == UTOPIA_LIGHTNING:
                return (1, -5000)
            if c in (UTOPIA, GEAR_GIGANT):
                return (2, -2500)
            if c in (CASTEL, TORNADO_DRAGON) and (opp_m or opp_s):
                return (3, -2100)
            if c == SP_LITTLE_KNIGHT and (opp_m or opp_s):
                return (4, -1600)
            return (9, 0)

        sp_summons.sort(key=_sp_rank)
        best_idx, best_opt = sp_summons[0]
        if _sp_rank((best_idx, best_opt))[0] <= 4:
            return sdk.pick(best_idx)

    # 3. Normal Summon: prefer extenders (Gold/Silver Gadget, Tin Goldfish) or highest-ATK non-handtrap
    summons = p.actions("summon")
    if summons:
        def _ns_rank(item):
            _, o = item
            c = o.get("code", 0)
            atk = _card_atk(p, o["controller"], o["location"], o["sequence"])
            if c in LOW_ATK_HANDTRAPS:
                return (3, -atk)
            if c in GADGET_EXTENDERS:
                return (0, -atk)
            if c in FLOAT_GADGETS:
                return (1, -atk)
            return (2, -atk)

        summons.sort(key=_ns_rank)
        best_idx, best_opt = summons[0]
        if best_opt.get("code") not in LOW_ATK_HANDTRAPS or (not my_m and not opp_m):
            return sdk.pick(best_idx)

    # 4. Change defense monsters to attack in Main Phase 1 if we can attack
    if p.phase == sdk.PHASE_MAIN1:
        for idx, opt in p.actions("reposition"):
            slots = p.me.get("monsters", [])
            seq = opt["sequence"]
            if 0 <= seq < len(slots) and slots[seq]:
                m = slots[seq]
                if (m.get("position", 0) & sdk.POS_DEFENSE) and int(m.get("attack", 0)) >= 1200:
                    return sdk.pick(idx)

    # 5. Enter Battle Phase in Main 1 when we have an attacker that can make progress
    battle_idx = p.find("battle")
    if battle_idx is not None and my_m:
        attackers = [m for m in my_m if (m.get("position", 0) & sdk.POS_FACEUP_ATTACK) and int(m.get("attack", 0)) > 0]
        if attackers:
            max_atk = max(int(m.get("attack", 0)) for m in attackers)
            if not opp_m or max_atk >= _weakest_opp_stat(p):
                return sdk.pick(battle_idx)

    # 6. Set traps / quick-plays if backrow has room (up to 3 set cards)
    if len(my_s) < 3:
        for idx, opt in p.actions("spell_set"):
            code = opt.get("code", 0)
            if code in (MIRROR_FORCE, SOLEMN_STRIKE, IMPERMANENCE, CALL_HAUNTED, BOOK_OF_MOON, MST):
                return sdk.pick(idx)

    # 7. Fallback: end turn
    end_idx = p.find("end")
    if end_idx is not None:
        return sdk.pick(end_idx)
    return sdk.pick(0)


def _decide_battle(p: sdk.Prompt) -> dict:
    # Activate Utopia the Lightning boost if offered
    for idx, opt in p.actions("activate"):
        if opt.get("code") == UTOPIA_LIGHTNING:
            return sdk.pick(idx)

    attacks = p.actions("attack")
    if attacks:
        opp_m = p.opp_monsters()
        weakest_opp = _weakest_opp_stat(p)
        # Prefer direct attacks, then highest-ATK attackers that can beat an opponent monster
        scored = []
        for idx, opt in attacks:
            atk = _card_atk(p, opt["controller"], opt["location"], opt["sequence"])
            direct = bool(opt.get("direct"))
            if direct or not opp_m:
                scored.append((0, -atk, idx))
            elif atk >= weakest_opp:
                scored.append((1, -atk, idx))
            elif opt.get("code") == UTOPIA_LIGHTNING:
                scored.append((1, -5000, idx))
        if scored:
            scored.sort()
            return sdk.pick(scored[0][2])

    main2_idx = p.find("main2")
    if main2_idx is not None and len(p.my_spells()) < 3:
        return sdk.pick(main2_idx)
    end_idx = p.find("end")
    if end_idx is not None:
        return sdk.pick(end_idx)
    return sdk.pick(0)


def _decide_chain(p: sdk.Prompt) -> dict:
    pass_idx = p.find("pass")
    last_chain = p.current_chain[-1] if p.current_chain else None
    opp_chaining = last_chain is not None and last_chain.get("controller") == p.opponent

    for idx, opt in p.actions("activate"):
        code = opt.get("code", 0)
        if opt.get("forced"):
            return sdk.pick(idx)
        # Always trigger own floating / search / Utopia Lightning effects
        if code in (GOLD_GADGET, SILVER_GADGET, RED_GADGET, GREEN_GADGET, YELLOW_GADGET, TIN_GOLDFISH, UTOPIA_LIGHTNING):
            return sdk.pick(idx)
        # Use negates / Mirror Force / Solemn Strike against opponent plays only
        if code in (ASH_BLOSSOM, SOLEMN_STRIKE) and opp_chaining:
            return sdk.pick(idx)
        if code == MIRROR_FORCE and not p.is_my_turn:
            return sdk.pick(idx)
        if code == IMPERMANENCE and not p.is_my_turn and p.opp_monsters():
            return sdk.pick(idx)
        if code == MST and p.opp_spells() and not p.is_my_turn:
            return sdk.pick(idx)
        if code == CALL_HAUNTED and not p.is_my_turn:
            return sdk.pick(idx)
        if code == BOOK_OF_MOON and not p.is_my_turn and p.opp_monsters():
            return sdk.pick(idx)
        if code == UTOPIA and not p.is_my_turn:
            return sdk.pick(idx)

    if pass_idx is not None:
        return sdk.pick(pass_idx)
    return sdk.pick(0)


def _decide_select_card(p: sdk.Prompt) -> dict:
    pool = p.pool
    low = int(p.prompt["min"])
    hint = p.select_hint

    def _score(i: int) -> tuple:
        c = pool[i]
        is_opp = c.get("controller") == p.opponent
        atk = _card_atk(p, c["controller"], c["location"], c["sequence"])
        code = c.get("code", 0)
        if hint == sdk.HINTMSG_ATTACKTARGET:
            # Prefer face-up weakest monster we can destroy, or face-down
            pos = int(c.get("position", 0))
            return (0 if (pos & sdk.POS_FACEUP) else 1, atk, i)
        if hint in DISRUPTIVE_HINTS:
            # Prefer targeting opponent cards, highest ATK first
            return (0 if is_opp else 1, -atk, i)
        if hint in (sdk.HINTMSG_DISCARD, sdk.HINTMSG_RELEASE, sdk.HINTMSG_TOGRAVE, sdk.HINTMSG_REMOVEXYZ):
            # Prefer discarding/detaching lowest-value own card
            return (0 if not is_opp else 1, 0 if code in FLOAT_GADGETS else 1, atk, i)
        # Default (search / summon / material): prefer own high-ATK or extenders
        return (0 if not is_opp else 1, 0 if code in GADGET_EXTENDERS else 1, -atk, i)

    ranked = sorted(range(len(pool)), key=_score)
    return sdk.pick_indices(ranked[:low])


def decide(p: sdk.Prompt) -> dict:
    msg = p.msg
    if msg == "select_idlecmd":
        return _decide_idle(p)
    if msg == "select_battlecmd":
        return _decide_battle(p)
    if msg == "select_chain":
        return _decide_chain(p)
    if msg == "select_card":
        return _decide_select_card(p)
    if msg == "select_effectyn":
        code = p.prompt.get("code", 0)
        no_idx = p.find("no")
        if code == UTOPIA and p.is_my_turn and no_idx is not None:
            return sdk.pick(no_idx)
        if code in (GOLD_GADGET, SILVER_GADGET, RED_GADGET, GREEN_GADGET, YELLOW_GADGET, TIN_GOLDFISH, UTOPIA_LIGHTNING):
            return sdk.pick(0)
        if code == UTOPIA and not p.is_my_turn:
            return sdk.pick(0)
        return sdk.pick(0)
    if msg == "select_yesno":
        return sdk.pick(0)
    if msg == "select_position":
        code = p.prompt.get("code", 0)
        want = sdk.POS_FACEUP_DEFENSE if code in LOW_ATK_HANDTRAPS else sdk.POS_FACEUP_ATTACK
        for i, opt in enumerate(p.options):
            if opt.get("position") == want:
                return sdk.pick(i)
        return sdk.pick(0)
    if msg == "select_sum":
        return sdk.pick_indices(sdk.solve_sum(p.prompt))
    if msg == "select_tribute":
        return sdk.pick_indices(sdk.solve_tribute(p.prompt))
    if msg in ("select_place", "select_disfield"):
        return sdk.pick_zones(sdk.solve_zones(p.prompt))
    if msg == "select_counter":
        return sdk.pick_counters(sdk.solve_counters(p.prompt))
    return p.default_reply()


if __name__ == "__main__":
    sdk.run(decide)
