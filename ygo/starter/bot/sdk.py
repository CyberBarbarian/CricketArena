"""CricketArena Yu-Gi-Oh! Bot SDK (protocol v1, Python 3.12 stdlib only).

Self-contained so it runs inside the read-only Linux sandbox (`/bot`).
Helpers construct Hybrid Decision Protocol replies; strategy lives in `main.py`.
"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable, Iterable, Sequence


# Locations (ocgcore common.h)
LOCATION_DECK = 0x01
LOCATION_HAND = 0x02
LOCATION_MZONE = 0x04
LOCATION_SZONE = 0x08
LOCATION_GRAVE = 0x10
LOCATION_REMOVED = 0x20
LOCATION_EXTRA = 0x40
LOCATION_OVERLAY = 0x80
LOCATION_ONFIELD = LOCATION_MZONE | LOCATION_SZONE

# Positions (ocgcore common.h)
POS_FACEUP_ATTACK = 0x1
POS_FACEDOWN_ATTACK = 0x2
POS_FACEUP_DEFENSE = 0x4
POS_FACEDOWN_DEFENSE = 0x8
POS_FACEUP = 0x5
POS_FACEDOWN = 0xA
POS_ATTACK = 0x3
POS_DEFENSE = 0xC

# Phases (ocgcore common.h)
PHASE_DRAW = 0x01
PHASE_STANDBY = 0x02
PHASE_MAIN1 = 0x04
PHASE_BATTLE_START = 0x08
PHASE_BATTLE_STEP = 0x10
PHASE_DAMAGE = 0x20
PHASE_DAMAGE_CAL = 0x40
PHASE_BATTLE = 0x80
PHASE_MAIN2 = 0x100
PHASE_END = 0x200

# Common HINT_SELECTMSG values (script/constant.lua)
HINTMSG_RELEASE = 500
HINTMSG_DISCARD = 501
HINTMSG_DESTROY = 502
HINTMSG_REMOVE = 503
HINTMSG_TOGRAVE = 504
HINTMSG_RTOHAND = 505
HINTMSG_ATOHAND = 506
HINTMSG_TODECK = 507
HINTMSG_SUMMON = 508
HINTMSG_SPSUMMON = 509
HINTMSG_SET = 510
HINTMSG_FMATERIAL = 511
HINTMSG_SMATERIAL = 512
HINTMSG_XMATERIAL = 513
HINTMSG_FACEUP = 514
HINTMSG_FACEDOWN = 515
HINTMSG_ATTACK = 516
HINTMSG_DEFENSE = 517
HINTMSG_EQUIP = 518
HINTMSG_REMOVEXYZ = 519
HINTMSG_CONTROL = 520
HINTMSG_DESREPLACE = 521
HINTMSG_FACEUPATTACK = 522
HINTMSG_FACEUPDEFENSE = 523
HINTMSG_FACEDOWNATTACK = 524
HINTMSG_FACEDOWNDEFENSE = 525
HINTMSG_CONFIRM = 526
HINTMSG_TOFIELD = 527
HINTMSG_POSCHANGE = 528
HINTMSG_SELF = 529
HINTMSG_OPPO = 530
HINTMSG_TRIBUTE = 531
HINTMSG_DEATTACHFROM = 532
HINTMSG_LMATERIAL = 533
HINTMSG_ATTACKTARGET = 549
HINTMSG_EFFECT = 550
HINTMSG_TARGET = 551
HINTMSG_OPTION = 555
HINTMSG_RESOLVEEFFECT = 556
HINTMSG_SELECT = 560
HINTMSG_POSITION = 561
HINTMSG_ATTRIBUTE = 562
HINTMSG_RACE = 563
HINTMSG_CODE = 564
HINTMSG_NUMBER = 565
HINTMSG_ZONE = 569
HINTMSG_DISABLEZONE = 570
HINTMSG_TOZONE = 571
HINTMSG_COUNTER = 572
HINTMSG_DISABLE = 573
HINTMSG_OPERATECARD = 574

DISCRETE_PROMPTS = frozenset({
    "select_idlecmd",
    "select_battlecmd",
    "select_chain",
    "select_effectyn",
    "select_yesno",
    "select_position",
    "select_option",
    "rock_paper_scissors",
    "announce_number",
})


# ---------------------------------------------------------------------------
# Action Constructors
# ---------------------------------------------------------------------------

def pick(index: int) -> dict[str, int]:
    """Reply to any discrete prompt or select_unselect_card by zero-based index."""
    return {"index": int(index)}


def pick_indices(indices: Iterable[int]) -> dict[str, list[int]]:
    """Reply to select_card, select_tribute, or select_sum with pool indices."""
    return {"indices": [int(i) for i in indices]}


def cancel() -> dict[str, bool]:
    """Cancel a cancelable select_card, select_tribute, select_unselect_card, or count=0 select_place."""
    return {"cancel": True}


def finish() -> dict[str, bool]:
    """Finish a finishable select_unselect_card prompt."""
    return {"finish": True}


def pick_zones(zones: Iterable[Sequence[int]]) -> dict[str, list[list[int]]]:
    """Reply to select_place or select_disfield with [[controller, location, sequence], ...]."""
    return {"zones": [[int(z[0]), int(z[1]), int(z[2])] for z in zones]}


def pick_counters(counts: Iterable[int]) -> dict[str, list[int]]:
    """Reply to select_counter with per-card counter allocations."""
    return {"counts": [int(c) for c in counts]}


def sort_order(order: Iterable[int]) -> dict[str, list[int]]:
    """Reply to sort_card with a permutation of 0..len(pool)-1."""
    return {"order": [int(i) for i in order]}


def sort_auto() -> dict[str, bool]:
    """Reply to sort_card letting ocgcore use its default order (0xff)."""
    return {"auto": True}


def declare_mask(mask: int) -> dict[str, int]:
    """Reply to announce_race or announce_attrib with a combined bitmask."""
    return {"mask": int(mask)}


def declare_bits(bits: Iterable[int]) -> dict[str, list[int]]:
    """Reply to announce_race or announce_attrib with individual power-of-two bit values."""
    return {"bits": [int(b) for b in bits]}


def declare_card(code: int) -> dict[str, int]:
    """Reply to announce_card with a legal declarable card code."""
    return {"code": int(code)}


# ---------------------------------------------------------------------------
# Exact Constraint Solvers (match core/playerop.cpp)
# ---------------------------------------------------------------------------

def _sum_pair(card: dict[str, Any]) -> tuple[int, int]:
    if "sum_param" in card:
        raw = int(card["sum_param"])
        op1 = raw & 0xFFFF
        op2 = (raw >> 16) & 0xFFFF
        if op2 & 0x8000:
            return (raw & 0x7FFFFFFF, 0)
        return (op1, op2)
    vals = card.get("values") or ()
    if not vals:
        return (0, 0)
    return (int(vals[0]), int(vals[1]) if len(vals) > 1 else 0)


def select_sum_check1(pairs: Sequence[tuple[int, int]], goal: int) -> bool:
    """Exact replica of ocgcore playerop.cpp::select_sum_check1."""
    size = len(pairs)
    if size == 0:
        return False

    def _rec(index: int, acc: int, opmin: int) -> bool:
        if acc == 0 or index == size:
            return False
        o1, o2 = pairs[index]
        if index == size - 1:
            return (acc == o1 and acc + opmin > o1) or (o2 > 0 and acc == o2 and acc + opmin > o2)
        if acc > o1 and _rec(index + 1, acc - o1, min(o1, opmin)):
            return True
        if o2 > 0 and acc > o2 and _rec(index + 1, acc - o2, min(o2, opmin)):
            return True
        return False

    return _rec(0, goal, 0xFFFF)


def select_sum_check_at_least(pairs: Sequence[tuple[int, int]], goal: int) -> bool:
    """Exact replica of ocgcore playerop.cpp select_with_sum_limit (at_least=True)."""
    if not pairs:
        return False
    total_min = 0
    total_max = 0
    smallest = 0x7FFFFFFF
    for o1, o2 in pairs:
        ms = o2 if (o2 and o2 < o1) else o1
        total_min += ms
        total_max += max(o1, o2)
        if ms < smallest:
            smallest = ms
    return total_max >= goal and (total_min - smallest) < goal


def solve_sum(prompt: dict[str, Any], prefer: Sequence[int] | None = None) -> list[int]:
    """Find a legal list of pool indices for `select_sum` (both exact and at_least modes).

    `prefer`: optional ordering of pool indices (0..len(pool)-1) to try first.
    Raises ValueError if no legal subset exists.
    """
    mandatory = prompt.get("mandatory", [])
    pool = prompt.get("pool", [])
    goal = int(prompt["goal"])
    at_least = bool(prompt["at_least"])
    m_pairs = [_sum_pair(c) for c in mandatory]
    p_pairs = [_sum_pair(c) for c in pool]

    if prefer is None:
        order = list(range(len(pool)))
    else:
        seen = set()
        order = []
        for idx in prefer:
            if 0 <= idx < len(pool) and idx not in seen:
                seen.add(idx)
                order.append(int(idx))
        for idx in range(len(pool)):
            if idx not in seen:
                order.append(idx)

    if at_least:
        if m_pairs and select_sum_check_at_least(m_pairs, goal):
            return []
        # Fast greedy + minimal redundancy pruning
        chosen: list[int] = []
        cur_pairs = list(m_pairs)
        cur_max = sum(max(o1, o2) for o1, o2 in cur_pairs)
        for idx in order:
            if cur_max >= goal:
                break
            o1, o2 = p_pairs[idx]
            if max(o1, o2) <= 0:
                continue
            chosen.append(idx)
            cur_pairs.append((o1, o2))
            cur_max += max(o1, o2)
        if cur_max >= goal:
            # Drop any redundant optional card (smallest first) while keeping max >= goal
            improved = True
            while improved and chosen:
                improved = False
                for pos in sorted(range(len(chosen)), key=lambda k: min(v for v in p_pairs[chosen[k]] if v > 0) if any(v > 0 for v in p_pairs[chosen[k]]) else 0):
                    cand = chosen[:pos] + chosen[pos + 1:]
                    cand_pairs = m_pairs + [p_pairs[i] for i in cand]
                    if sum(max(o1, o2) for o1, o2 in cand_pairs) >= goal:
                        chosen = cand
                        improved = True
                        break
            if select_sum_check_at_least(m_pairs + [p_pairs[i] for i in chosen], goal):
                return chosen

        # Fallback exact bounded DFS (handles tricky dual-value sum_params)
        n = len(order)
        suffix_max = [0] * (n + 1)
        for i in range(n - 1, -1, -1):
            o1, o2 = p_pairs[order[i]]
            suffix_max[i] = suffix_max[i + 1] + max(o1, o2)

        def _dfs_al(pos: int, acc_min: int, acc_max: int, smallest: int, picked: list[int]) -> list[int] | None:
            if acc_max >= goal:
                if (acc_min - smallest) < goal and select_sum_check_at_least(m_pairs + [p_pairs[i] for i in picked], goal):
                    return list(picked)
                return None
            if pos == n or acc_max + suffix_max[pos] < goal:
                return None
            idx = order[pos]
            o1, o2 = p_pairs[idx]
            ms = o2 if (o2 and o2 < o1) else o1
            mx = max(o1, o2)
            if mx > 0:
                picked.append(idx)
                res = _dfs_al(pos + 1, acc_min + ms, acc_max + mx, min(smallest, ms), picked)
                if res is not None:
                    return res
                picked.pop()
            return _dfs_al(pos + 1, acc_min, acc_max, smallest, picked)

        m_min = sum((o2 if (o2 and o2 < o1) else o1) for o1, o2 in m_pairs)
        m_max = sum(max(o1, o2) for o1, o2 in m_pairs)
        m_small = min(((o2 if (o2 and o2 < o1) else o1) for o1, o2 in m_pairs), default=0x7FFFFFFF)
        res = _dfs_al(0, m_min, m_max, m_small, [])
        if res is not None:
            return res
        raise ValueError(f"no valid at_least select_sum subset for goal={goal}")

    # Exact-sum mode (at_least == False)
    low = int(prompt.get("min", 0))
    high = min(int(prompt.get("max", len(pool))), len(pool))
    if low == 0 and m_pairs and select_sum_check1(m_pairs, goal):
        return []

    # Compute valid remaining targets after mandatory cards (every chosen value must be > 0)
    rem_targets: set[int] = {goal}
    for o1, o2 in m_pairs:
        nxt: set[int] = set()
        for acc in rem_targets:
            if o1 > 0 and acc > o1:
                nxt.add(acc - o1)
            if o2 > 0 and acc > o2:
                nxt.add(acc - o2)
        rem_targets = nxt
        if not rem_targets:
            raise ValueError(f"mandatory cards cannot satisfy exact select_sum goal={goal}")

    n = len(order)
    # Precompute positive value options for ordered pool
    ordered_opts: list[tuple[int, ...]] = []
    for idx in order:
        o1, o2 = p_pairs[idx]
        opts = []
        if o1 > 0:
            opts.append(o1)
        if o2 > 0 and o2 != o1:
            opts.append(o2)
        ordered_opts.append(tuple(opts))

    for target_rem in sorted(rem_targets):
        failed: set[tuple[int, int, int]] = set()

        def _dfs_exact(pos: int, k: int, acc: int, picked: list[int]) -> list[int] | None:
            if acc == 0:
                if low <= k <= high and select_sum_check1(m_pairs + [p_pairs[i] for i in picked], goal):
                    return list(picked)
                return None
            if pos == n or k == high:
                return None
            if k + (n - pos) < low:
                return None
            state = (pos, k, acc)
            if state in failed:
                return None

            opts = ordered_opts[pos]
            if opts:
                picked.append(order[pos])
                for val in opts:
                    if val <= acc:
                        res = _dfs_exact(pos + 1, k + 1, acc - val, picked)
                        if res is not None:
                            return res
                picked.pop()

            res = _dfs_exact(pos + 1, k, acc, picked)
            if res is not None:
                return res
            failed.add(state)
            return None

        ans = _dfs_exact(0, 0, target_rem, [])
        if ans is not None:
            return ans

    raise ValueError(f"no valid exact select_sum subset for goal={goal}, min={low}, max={high}")


def solve_tribute(prompt: dict[str, Any], prefer: Sequence[int] | None = None) -> list[int]:
    """Find a legal list of pool indices for `select_tribute`."""
    pool = prompt.get("pool", [])
    low = int(prompt["min"])
    high = min(int(prompt["max"]), len(pool))
    order = list(prefer) if prefer is not None else list(range(len(pool)))
    # Try fewest tributes first, respecting `prefer` order
    chosen: list[int] = []
    total = 0
    for idx in order:
        if len(chosen) >= high:
            break
        t = int(pool[idx].get("tribute", 1))
        if t <= 0:
            continue
        chosen.append(idx)
        total += t
        if total >= low:
            return chosen
    # Fallback: sort by descending tribute value
    best_order = sorted(range(len(pool)), key=lambda i: -int(pool[i].get("tribute", 1)))
    chosen = []
    total = 0
    for idx in best_order:
        if len(chosen) >= high:
            break
        chosen.append(idx)
        total += int(pool[idx].get("tribute", 1))
        if total >= low:
            return chosen
    raise ValueError(f"no valid select_tribute subset for min={low}, max={high}")


def solve_zones(prompt: dict[str, Any], prefer: Sequence[Sequence[int]] | None = None) -> list[list[int]]:
    """Pick `max(1, count)` non-conflicting zones for `select_place` / `select_disfield`."""
    player = int(prompt["player"])
    needed = max(1, int(prompt["count"]))
    avail = [list(z) for z in prompt.get("selectable_zones", [])]
    if prefer:
        pref_set = {tuple(z) for z in prefer}
        ordered = [list(z) for z in prefer if list(z) in avail] + [z for z in avail if tuple(z) not in pref_set]
    else:
        ordered = avail

    def _bit(z: Sequence[int]) -> int:
        p, loc, seq = int(z[0]), int(z[1]), int(z[2])
        return seq + (0 if p == player else 16) + (0 if loc == LOCATION_MZONE else 8)

    def _emz_conflict(b1: int, b2: int) -> bool:
        return (b1 == 5 and b2 == 22) or (b1 == 22 and b2 == 5) or (b1 == 6 and b2 == 21) or (b1 == 21 and b2 == 6)

    picked: list[list[int]] = []
    picked_bits: list[int] = []
    for z in ordered:
        b = _bit(z)
        if b in picked_bits or any(_emz_conflict(b, pb) for pb in picked_bits):
            continue
        picked.append(z)
        picked_bits.append(b)
        if len(picked) == needed:
            return picked
    raise ValueError(f"cannot pick {needed} compatible zones from {avail!r}")


def solve_counters(prompt: dict[str, Any], prefer: Sequence[int] | None = None) -> list[int]:
    """Allocate `count` counters across `pool` within each card's `available` limit."""
    pool = prompt.get("pool", [])
    remaining = int(prompt["count"])
    counts = [0] * len(pool)
    order = list(prefer) if prefer is not None else list(range(len(pool)))
    for idx in order:
        if remaining <= 0:
            break
        take = min(remaining, int(pool[idx]["available"]))
        counts[idx] = take
        remaining -= take
    if remaining != 0:
        raise ValueError(f"cannot allocate {prompt['count']} counters from pool")
    return counts


# ---------------------------------------------------------------------------
# Prompt Wrapper & Runner Loop
# ---------------------------------------------------------------------------

class Prompt:
    """Ergonomic wrapper around a `protocol: 1` decision request."""

    def __init__(self, request: dict[str, Any]):
        if request.get("protocol") != 1:
            raise ValueError(f"Unsupported protocol version: {request.get('protocol')!r}")
        self.raw = request
        self.seat: int = int(request["seat"])
        self.player: int = int(request["player"])
        self.opponent: int = 1 - self.player
        self.step: int = int(request.get("step", 0))
        self.turn: int = int(request.get("turn", 0))
        self.turn_player: int | None = request.get("turn_player")
        self.phase: int | None = request.get("phase")
        self.phase_name: str | None = request.get("phase_name")
        self.lp: list[int] = list(request.get("lp", [8000, 8000]))
        self.select_hint: int | None = request.get("select_hint")
        self.last_hint: dict[str, Any] | None = request.get("last_hint")
        self.current_chain: list[dict[str, Any]] = request.get("current_chain", [])
        self.zones: dict[str, Any] = request.get("zones", {})
        self.prompt: dict[str, Any] = request["prompt"]
        self.msg: str = self.prompt["msg"]
        self.options: list[dict[str, Any]] = self.prompt.get("options", [])
        self.pool: list[dict[str, Any]] = self.prompt.get("pool", [])
        self.recent_events: list[dict[str, Any]] = request.get("recent_events", [])

    @property
    def my_lp(self) -> int:
        return self.lp[self.player]

    @property
    def opp_lp(self) -> int:
        return self.lp[self.opponent]

    @property
    def is_my_turn(self) -> bool:
        return self.turn_player == self.player

    @property
    def me(self) -> dict[str, Any]:
        return self.zones["players"][self.player]

    @property
    def opp(self) -> dict[str, Any]:
        return self.zones["players"][self.opponent]

    def my_monsters(self) -> list[dict[str, Any]]:
        return [c for c in self.me.get("monsters", []) if c]

    def opp_monsters(self) -> list[dict[str, Any]]:
        return [c for c in self.opp.get("monsters", []) if c]

    def my_spells(self) -> list[dict[str, Any]]:
        return [c for c in self.me.get("spells", []) if c]

    def opp_spells(self) -> list[dict[str, Any]]:
        return [c for c in self.opp.get("spells", []) if c]

    def actions(self, kind: str) -> list[tuple[int, dict[str, Any]]]:
        """Return [(index, option), ...] for discrete prompt options matching `kind`."""
        return [(i, opt) for i, opt in enumerate(self.options) if opt.get("kind") == kind]

    def find(self, kind: str, *, code: int | None = None, description: int | None = None) -> int | None:
        """Find the first option index matching kind (and optional code/description)."""
        for i, opt in enumerate(self.options):
            if opt.get("kind") != kind:
                continue
            if code is not None and opt.get("code") != code:
                continue
            if description is not None and opt.get("description") != description:
                continue
            return i
        return None

    def default_reply(self) -> dict[str, Any]:
        """Compute a guaranteed-legal fallback reply for any Hybrid Decision Protocol prompt."""
        msg = self.msg
        pr = self.prompt
        if msg in DISCRETE_PROMPTS:
            return pick(0)
        if msg == "select_card":
            return pick_indices(range(int(pr["min"])))
        if msg == "select_tribute":
            return pick_indices(solve_tribute(pr))
        if msg == "select_sum":
            return pick_indices(solve_sum(pr))
        if msg == "select_unselect_card":
            if pr.get("finishable"):
                return finish()
            if pr.get("select_pool"):
                return pick(0)
            if pr.get("cancelable"):
                return cancel()
            return pick(0)
        if msg in ("select_place", "select_disfield"):
            if int(pr["count"]) == 0 and not pr.get("selectable_zones"):
                return cancel()
            return pick_zones(solve_zones(pr))
        if msg == "select_counter":
            return pick_counters(solve_counters(pr))
        if msg == "sort_card":
            return sort_auto()
        if msg in ("announce_race", "announce_attrib"):
            bits = pr["available_bits"][:int(pr["count"])]
            return declare_mask(sum(bits))
        if msg == "announce_card":
            codes = pr.get("declarable_codes") or []
            if not codes:
                raise ValueError("announce_card has no declarable_codes")
            return declare_card(codes[0])
        raise ValueError(f"unsupported prompt {msg!r}")


def run(decide: Callable[[Prompt], Any]) -> None:
    """JSONL main loop: read one prompt per line from stdin, write {"action": reply} to stdout."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        reply = decide(Prompt(req))
        print(json.dumps({"action": reply}, allow_nan=False, separators=(",", ":")), flush=True)
