"""MyCard ocgcore binary message decoder, Hybrid Decision Protocol encoder, and privacy filter.

Message layouts and validation rules match:
- core/common.h
- core/playerop.cpp
- core/card.cpp / core/card_data.h / core/field.cpp
- client/gframe/single_duel.cpp / client/gframe/replay_mode.cpp
"""
from __future__ import annotations

import copy
from numbers import Integral
from struct import pack
from typing import Any


# Locations (core/common.h)
LOCATION_DECK = 0x01
LOCATION_HAND = 0x02
LOCATION_MZONE = 0x04
LOCATION_SZONE = 0x08
LOCATION_GRAVE = 0x10
LOCATION_REMOVED = 0x20
LOCATION_EXTRA = 0x40
LOCATION_OVERLAY = 0x80
LOCATION_ONFIELD = LOCATION_MZONE | LOCATION_SZONE

# Positions (core/common.h)
POS_FACEUP_ATTACK = 0x1
POS_FACEDOWN_ATTACK = 0x2
POS_FACEUP_DEFENSE = 0x4
POS_FACEDOWN_DEFENSE = 0x8
POS_FACEUP = 0x5
POS_FACEDOWN = 0xA
POS_ATTACK = 0x3
POS_DEFENSE = 0xC
POS_REVEAL = 0x80

# Card types needed for AnnounceCard
TYPE_TOKEN = 0x4000

# Hints (core/common.h)
HINT_EVENT = 1
HINT_MESSAGE = 2
HINT_SELECTMSG = 3
HINT_OPSELECTED = 4
HINT_EFFECT = 5
HINT_RACE = 6
HINT_ATTRIB = 7
HINT_CODE = 8
HINT_NUMBER = 9
HINT_CARD = 10
HINT_ZONE = 11

# Phases (core/common.h)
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

PHASE_NAMES: dict[int, str] = {
    PHASE_DRAW: "draw",
    PHASE_STANDBY: "standby",
    PHASE_MAIN1: "main1",
    PHASE_BATTLE_START: "battle_start",
    PHASE_BATTLE_STEP: "battle_step",
    PHASE_DAMAGE: "damage",
    PHASE_DAMAGE_CAL: "damage_cal",
    PHASE_BATTLE: "battle",
    PHASE_MAIN2: "main2",
    PHASE_END: "end",
}

RACES_COUNT = 26
ATTRIBUTES_COUNT = 7
RACE_ALL_MASK = (1 << RACES_COUNT) - 1
ATTRIB_ALL_MASK = (1 << ATTRIBUTES_COUNT) - 1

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

STRUCTURED_PROMPTS = frozenset({
    "select_card",
    "select_tribute",
    "select_sum",
    "select_unselect_card",
    "select_place",
    "select_disfield",
    "select_counter",
    "sort_card",
    "announce_race",
    "announce_attrib",
    "announce_card",
})

PROMPT_MESSAGES = DISCRETE_PROMPTS | STRUCTURED_PROMPTS

_IDLE_GROUPS = (
    "summon",
    "sp_summon",
    "reposition",
    "monster_set",
    "spell_set",
    "activate",
)
_IDLE_FLAGS = ("battle", "end", "shuffle")
_BATTLE_GROUPS = ("activate", "attack")
_BATTLE_FLAGS = ("main2", "end")

# Double-name cards exempted from rule_code filtering in playerop.cpp / card_data.h
_DOUBLE_NAMES = frozenset({78734254, 13857930, 1784686, 11082056, 46232525})

# Fixed payload size in bytes, excluding the 1-byte message ID. None means variable.
_MESSAGES: dict[int, tuple[str, int | None]] = {
    1: ("retry", 0),
    2: ("hint", 6),
    5: ("win", 2),
    10: ("select_battlecmd", None),
    11: ("select_idlecmd", None),
    12: ("select_effectyn", None),
    13: ("select_yesno", None),
    14: ("select_option", None),
    15: ("select_card", None),
    16: ("select_chain", None),
    18: ("select_place", None),
    19: ("select_position", None),
    20: ("select_tribute", None),
    22: ("select_counter", None),
    23: ("select_sum", None),
    24: ("select_disfield", None),
    25: ("sort_card", None),
    26: ("select_unselect_card", None),
    30: ("confirm_decktop", None),
    31: ("confirm_cards", None),
    32: ("shuffle_deck", 1),
    33: ("shuffle_hand", None),
    34: ("refresh_deck", 1),
    35: ("swap_grave_deck", 1),
    36: ("shuffle_set_card", None),
    37: ("reverse_deck", 0),
    38: ("deck_top", 6),
    39: ("shuffle_extra", None),
    40: ("new_turn", 1),
    41: ("new_phase", 2),
    42: ("confirm_extratop", None),
    50: ("move", 16),
    53: ("pos_change", 9),
    54: ("set", 8),
    55: ("swap", 16),
    56: ("field_disabled", 4),
    60: ("summoning", 8),
    61: ("summoned", 0),
    62: ("spsummoning", 8),
    63: ("spsummoned", 0),
    64: ("flipsummoning", 8),
    65: ("flipsummoned", 0),
    70: ("chaining", 16),
    71: ("chained", 1),
    72: ("chain_solving", 1),
    73: ("chain_solved", 1),
    74: ("chain_end", 0),
    75: ("chain_negated", 1),
    76: ("chain_disabled", 1),
    80: ("card_selected", None),
    81: ("random_selected", None),
    83: ("become_target", None),
    90: ("draw", None),
    91: ("damage", 5),
    92: ("recover", 5),
    93: ("equip", 8),
    94: ("lpupdate", 5),
    95: ("unequip", 4),
    96: ("card_target", 8),
    97: ("cancel_target", 8),
    100: ("pay_lpcost", 5),
    101: ("add_counter", 7),
    102: ("remove_counter", 7),
    110: ("attack", 8),
    111: ("battle", 26),
    112: ("attack_disabled", 0),
    113: ("damage_step_start", 0),
    114: ("damage_step_end", 0),
    120: ("missed_effect", 8),
    130: ("toss_coin", None),
    131: ("toss_dice", None),
    132: ("rock_paper_scissors", None),
    133: ("hand_res", 1),
    140: ("announce_race", None),
    141: ("announce_attrib", None),
    142: ("announce_card", None),
    143: ("announce_number", None),
    160: ("card_hint", 9),
    161: ("tag_swap", None),
    162: ("reload_field", None),
    163: ("ai_name", None),
    164: ("show_hint", None),
    165: ("player_hint", 6),
    170: ("match_kill", 4),
}


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def take(self, size: int) -> bytes:
        start = self.offset
        if start + size > len(self.data):
            raise ValueError(f"truncated ocgcore message at byte {start}, need {size}")
        self.offset += size
        return self.data[start:self.offset]

    def uint(self, size: int = 1) -> int:
        return int.from_bytes(self.take(size), "little")

    def info_loc(self) -> dict[str, int]:
        return {
            "controller": self.uint(),
            "location": self.uint(),
            "sequence": self.uint(),
            "position": self.uint(),
        }

    def card(self, extra: str | None = None) -> dict[str, int]:
        info: dict[str, int] = {
            "code": self.uint(4) & 0x7FFFFFFF,
            "controller": self.uint(),
            "location": self.uint(),
            "sequence": self.uint(),
        }
        if extra is not None:
            info[extra] = self.uint()
        return info


def _u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 4], "little")


def _u16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 2], "little")


def _info_from_bytes(data: bytes, offset: int) -> dict[str, int]:
    return {
        "controller": data[offset],
        "location": data[offset + 1],
        "sequence": data[offset + 2],
        "position": data[offset + 3],
    }


def _signed32(n: int) -> int:
    return ((n + (1 << 31)) % (1 << 32)) - (1 << 31)


def _c_div(lhs: int, rhs: int) -> int:
    if rhs == 0:
        return 0
    q = abs(lhs) // abs(rhs)
    return -q if (lhs < 0) ^ (rhs < 0) else q


def _check_setcode(setcode: int, value: int) -> bool:
    settype = value & 0x0FFF
    setsubtype = value & 0xF000
    return bool(setcode) and (setcode & 0x0FFF) == settype and (setcode & setsubtype) == setsubtype


def _matches_set(value: Any, target: int) -> bool:
    if isinstance(value, int):
        codes = [(value >> shift) & 0xFFFF for shift in range(0, 64, 16)]
    else:
        codes = value or ()
    for code in codes:
        if not code:
            if not isinstance(value, int):
                return False
            continue
        if _check_setcode(int(code), target):
            return True
    return False


def is_declarable(code: int, card: dict[str, Any], program: list[int]) -> bool:
    """Evaluate the postfix filter sent by Duel.AnnounceCard (playerop.cpp:is_declarable)."""
    if card.get("alias"):
        return False
    stack: list[int] = []
    for word in program:
        op = (word & 0xFFFFFFFF) - 0x40000000
        if op == 0:  # OPCODE_ADD
            if len(stack) >= 2:
                rhs = stack.pop()
                stack[-1] = _signed32(stack[-1] + rhs)
        elif op == 1:  # OPCODE_SUB
            if len(stack) >= 2:
                rhs = stack.pop()
                stack[-1] = _signed32(stack[-1] - rhs)
        elif op == 2:  # OPCODE_MUL
            if len(stack) >= 2:
                rhs = stack.pop()
                stack[-1] = _signed32(stack[-1] * rhs)
        elif op == 3:  # OPCODE_DIV
            if len(stack) >= 2:
                rhs = stack.pop()
                stack[-1] = _signed32(_c_div(stack[-1], rhs))
        elif op == 4:  # OPCODE_AND
            if len(stack) >= 2:
                rhs = stack.pop()
                stack[-1] = int(bool(stack[-1] and rhs))
        elif op == 5:  # OPCODE_OR
            if len(stack) >= 2:
                rhs = stack.pop()
                stack[-1] = int(bool(stack[-1] or rhs))
        elif op == 6:  # OPCODE_NEG
            if stack:
                stack[-1] = _signed32(-stack[-1])
        elif op == 7:  # OPCODE_NOT
            if stack:
                stack[-1] = int(not stack[-1])
        elif op == 0x100:  # OPCODE_ISCODE
            if stack:
                stack[-1] = int(code == stack[-1])
        elif op == 0x101:  # OPCODE_ISSETCARD
            if stack:
                stack[-1] = int(_matches_set(card.get("setcode", ()), stack[-1]))
        elif op == 0x102:  # OPCODE_ISTYPE
            if stack:
                stack[-1] = _signed32(card.get("type", 0) & stack[-1])
        elif op == 0x103:  # OPCODE_ISRACE
            if stack:
                stack[-1] = _signed32(card.get("race", 0) & stack[-1])
        elif op == 0x104:  # OPCODE_ISATTRIBUTE
            if stack:
                stack[-1] = _signed32(card.get("attribute", 0) & stack[-1])
        else:
            stack.append(_signed32(word))
    if len(stack) != 1 or stack[0] == 0:
        return False
    if code not in _DOUBLE_NAMES and (card.get("rule_code") or (card.get("type", 0) & TYPE_TOKEN)):
        return False
    return True


# Backward-compatible alias
_declarable = is_declarable


def sum_params(raw: int) -> tuple[int, int]:
    """Decode ocgcore sum_param into (op1, op2) matching field::get_sum_params."""
    op1 = raw & 0xFFFF
    op2 = (raw >> 16) & 0xFFFF
    if op2 & 0x8000:
        return (raw & 0x7FFFFFFF, 0)
    return (op1, op2)


def sum_values(raw: int) -> list[int]:
    op1, op2 = sum_params(raw)
    return [op1, op2] if op2 else [op1]


def _card_sum_pair(card: dict[str, Any]) -> tuple[int, int]:
    if "sum_param" in card:
        return sum_params(int(card["sum_param"]))
    vals = card.get("values") or []
    if not vals:
        return (0, 0)
    return (int(vals[0]), int(vals[1]) if len(vals) > 1 else 0)


def select_sum_check1(pairs: list[tuple[int, int]], goal: int) -> bool:
    """Exact replica of playerop.cpp::select_sum_check1 for exact-sum mode (at_least=False)."""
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


def select_sum_check_at_least(pairs: list[tuple[int, int]], goal: int) -> bool:
    """Exact replica of playerop.cpp select_with_sum_limit (max == 0 / at_least=True)."""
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


def selectable_zones_from_mask(player: int, mask: int) -> list[list[int]]:
    """Return all valid [controller, location, sequence] triples allowed by select_place mask."""
    zones: list[list[int]] = []
    for bit in range(32):
        # Bits 7 and 23 correspond to non-existent MZONE sequence 7.
        if bit % 16 == 7:
            continue
        if mask & (1 << bit):
            continue
        controller = player if bit < 16 else (1 - player)
        location = LOCATION_SZONE if (bit & 8) else LOCATION_MZONE
        sequence = bit & 7
        zones.append([controller, location, sequence])
    return zones


def _zone_bit(player: int, controller: int, location: int, sequence: int) -> int:
    if controller not in (0, 1):
        raise ValueError(f"invalid zone controller {controller!r}")
    if location not in (LOCATION_MZONE, LOCATION_SZONE):
        raise ValueError(f"invalid zone location {location!r}")
    max_seq = 6 if location == LOCATION_MZONE else 7
    if not (0 <= sequence <= max_seq):
        raise ValueError(f"invalid zone sequence {sequence!r} for location {location}")
    return sequence + (0 if controller == player else 16) + (0 if location == LOCATION_MZONE else 8)


def _decode_commands(reader: _Reader, battle: bool) -> list[dict[str, Any]]:
    groups = _BATTLE_GROUPS if battle else _IDLE_GROUPS
    options: list[dict[str, Any]] = []
    for kind in groups:
        count = reader.uint()
        for cmd_index in range(count):
            raw_code = reader.uint(4)
            info: dict[str, Any] = {
                "kind": kind,
                "cmd_index": cmd_index,
                "code": raw_code & 0x7FFFFFFF,
                "controller": reader.uint(),
                "location": reader.uint(),
                "sequence": reader.uint(),
            }
            if kind == "activate":
                info["description"] = reader.uint(4)
                if raw_code & 0x80000000:
                    info["field_only"] = True
            elif kind == "attack":
                info["direct"] = bool(reader.uint())
            options.append(info)
    flags = _BATTLE_FLAGS if battle else _IDLE_FLAGS
    for kind in flags:
        if reader.uint():
            options.append({"kind": kind})
    return options


def _decode_prompt(reader: _Reader, event: dict[str, Any], cards: dict[int, dict[str, Any]] | None) -> None:
    msg = event["msg"]
    u = reader.uint
    if msg == "select_sum":
        event["at_least"] = bool(u())
    player = u()
    event["player"] = player

    if msg in ("select_idlecmd", "select_battlecmd"):
        event["options"] = _decode_commands(reader, msg == "select_battlecmd")
        return

    if msg == "select_effectyn":
        card = reader.card("position")
        desc = u(4)
        event.update(card, description=desc)
        event["options"] = [
            {"kind": "yes", **card, "description": desc},
            {"kind": "no", **card, "description": desc},
        ]
        return

    if msg == "select_yesno":
        desc = u(4)
        event["description"] = desc
        event["options"] = [
            {"kind": "yes", "description": desc},
            {"kind": "no", "description": desc},
        ]
        return

    if msg == "select_option":
        count = u()
        event["options"] = [{"kind": "option", "description": u(4)} for _ in range(count)]
        return

    if msg == "select_chain":
        count = u()
        event["special_count"] = u()
        event["timing"] = [u(4), u(4)]
        options: list[dict[str, Any]] = []
        any_forced = False
        for i in range(count):
            flag = u()
            forced = bool(u())
            if forced:
                any_forced = True
            info = reader.card("position")
            options.append({
                "kind": "activate",
                "chain_index": i,
                "flag": flag,
                "forced": forced,
                **info,
                "description": u(4),
            })
        event["forced"] = any_forced
        if not any_forced:
            options.append({"kind": "pass"})
        event["options"] = options
        return

    if msg == "select_position":
        code = u(4) & 0x7FFFFFFF
        mask = u()
        event["code"] = code
        event["mask"] = mask
        event["options"] = [
            {"kind": "position", "code": code, "position": p}
            for p in (POS_FACEUP_ATTACK, POS_FACEDOWN_ATTACK, POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE)
            if mask & p
        ]
        return

    if msg == "rock_paper_scissors":
        event["options"] = [
            {"kind": "hand", "hand": 1, "name": "scissors"},
            {"kind": "hand", "hand": 2, "name": "rock"},
            {"kind": "hand", "hand": 3, "name": "paper"},
        ]
        return

    if msg == "announce_number":
        count = u()
        event["options"] = [{"kind": "number", "number": u(4)} for _ in range(count)]
        return

    if msg == "select_card":
        event["cancelable"] = bool(u())
        event["min"] = u()
        event["max"] = u()
        event["pool"] = [reader.card("position") for _ in range(u())]
        return

    if msg == "select_tribute":
        event["cancelable"] = bool(u())
        event["min"] = u()
        event["max"] = u()
        event["pool"] = [reader.card("tribute") for _ in range(u())]
        return

    if msg == "select_sum":
        event["goal"] = u(4)
        event["min"] = u()
        event["max"] = u()
        mandatory = []
        for _ in range(u()):
            c = reader.card()
            sp = u(4)
            c["sum_param"] = sp
            c["values"] = sum_values(sp)
            mandatory.append(c)
        pool = []
        for _ in range(u()):
            c = reader.card()
            sp = u(4)
            c["sum_param"] = sp
            c["values"] = sum_values(sp)
            pool.append(c)
        event["mandatory"] = mandatory
        event["pool"] = pool
        return

    if msg == "select_unselect_card":
        event["finishable"] = bool(u())
        event["cancelable"] = bool(u())
        event["min"] = u()
        event["max"] = u()
        event["select_pool"] = [reader.card("position") for _ in range(u())]
        event["unselect_pool"] = [reader.card("position") for _ in range(u())]
        return

    if msg in ("select_place", "select_disfield"):
        count = u()
        mask = u(4)
        event["count"] = count
        event["mask"] = mask
        event["selectable_zones"] = selectable_zones_from_mask(player, mask)
        return

    if msg == "select_counter":
        event["counter_type"] = u(2)
        event["count"] = u(2)
        pool = []
        for _ in range(u()):
            c = reader.card()
            c["available"] = u(2)
            pool.append(c)
        event["pool"] = pool
        return

    if msg == "sort_card":
        event["pool"] = [reader.card() for _ in range(u())]
        return

    if msg in ("announce_race", "announce_attrib"):
        count = u()
        mask = u(4)
        limit = RACES_COUNT if msg == "announce_race" else ATTRIBUTES_COUNT
        valid_mask = mask & ((1 << limit) - 1)
        event["count"] = count
        event["available_mask"] = valid_mask
        event["available_bits"] = [1 << i for i in range(limit) if valid_mask & (1 << i)]
        return

    if msg == "announce_card":
        program = [u(4) for _ in range(u())]
        event["opcodes"] = program
        if cards is not None:
            event["declarable_codes"] = sorted(
                code for code, card in cards.items() if is_declarable(code, card, program)
            )
        else:
            event["declarable_codes"] = []
        return

    raise ValueError(f"unsupported prompt {msg}")


def _decode_reload_field(reader: _Reader, event: dict[str, Any]) -> None:
    u = reader.uint
    event["duel_rule"] = u()
    players = []
    for _ in range(2):
        lp = u(4)
        mzone = []
        for _ in range(7):
            present = u()
            if present:
                mzone.append({"position": u(), "overlay_count": u()})
            else:
                mzone.append(None)
        szone = []
        for _ in range(8):
            present = u()
            if present:
                szone.append({"position": u()})
            else:
                szone.append(None)
        players.append({
            "lp": lp,
            "mzone": mzone,
            "szone": szone,
            "deck_count": u(),
            "hand_count": u(),
            "grave_count": u(),
            "banished_count": u(),
            "extra_count": u(),
            "extra_faceup_count": u(),
        })
    chains = []
    for _ in range(u()):
        code = u(4) & 0x7FFFFFFF
        handler = reader.info_loc()
        chains.append({
            "code": code,
            "handler_controller": handler["controller"],
            "handler_location": handler["location"],
            "handler_sequence": handler["sequence"],
            "handler_position": handler["position"],
            "controller": u(),
            "location": u(),
            "sequence": u(),
            "description": u(4),
        })
    event["players"] = players
    event["chains"] = chains


def parse(data: bytes, cards: dict[int, dict[str, Any]] | None = None):
    """Yield decoded ocgcore events and Hybrid Decision Protocol prompts."""
    reader = _Reader(data)
    u = reader.uint
    while reader.offset < len(data):
        opcode = u()
        if opcode not in _MESSAGES:
            raise ValueError(f"unsupported ocgcore message {opcode} at byte {reader.offset - 1}")
        msg, size = _MESSAGES[opcode]
        event: dict[str, Any] = {"msg": msg}

        if size is not None:
            payload = reader.take(size)
            if msg == "win":
                event.update(player=payload[0], reason=payload[1])
            elif msg == "hint":
                event.update(hint_type=payload[0], player=payload[1], value=_u32(payload, 2))
            elif msg in ("damage", "recover", "lpupdate", "pay_lpcost"):
                event.update(player=payload[0], amount=_u32(payload, 1))
            elif msg in ("new_turn", "shuffle_deck", "refresh_deck", "swap_grave_deck"):
                event["player"] = payload[0]
            elif msg == "new_phase":
                phase = _u16(payload, 0)
                event["phase"] = phase
                event["phase_name"] = PHASE_NAMES.get(phase, f"phase_{phase}")
            elif msg == "deck_top":
                raw = _u32(payload, 2)
                event.update(
                    player=payload[0],
                    count=payload[1],
                    code=raw & 0x7FFFFFFF,
                    revealed=bool(raw & 0x80000000),
                )
            elif msg == "move":
                prev = _info_from_bytes(payload, 4)
                curr = _info_from_bytes(payload, 8)
                event.update(
                    code=_u32(payload, 0) & 0x7FFFFFFF,
                    prev_controller=prev["controller"],
                    prev_location=prev["location"],
                    prev_sequence=prev["sequence"],
                    prev_position=prev["position"],
                    controller=curr["controller"],
                    location=curr["location"],
                    sequence=curr["sequence"],
                    position=curr["position"],
                    reason=_u32(payload, 12),
                )
            elif msg == "pos_change":
                event.update(
                    code=_u32(payload, 0) & 0x7FFFFFFF,
                    controller=payload[4],
                    location=payload[5],
                    sequence=payload[6],
                    prev_position=payload[7],
                    position=payload[8],
                )
            elif msg in ("set", "summoning", "spsummoning", "flipsummoning"):
                info = _info_from_bytes(payload, 4)
                event.update(code=_u32(payload, 0) & 0x7FFFFFFF, **info)
            elif msg == "swap":
                info1 = _info_from_bytes(payload, 4)
                info2 = _info_from_bytes(payload, 12)
                event["card1"] = {"code": _u32(payload, 0) & 0x7FFFFFFF, **info1}
                event["card2"] = {"code": _u32(payload, 8) & 0x7FFFFFFF, **info2}
            elif msg == "field_disabled":
                event["mask"] = _u32(payload, 0)
            elif msg == "chaining":
                handler = _info_from_bytes(payload, 4)
                event.update(
                    code=_u32(payload, 0) & 0x7FFFFFFF,
                    handler_controller=handler["controller"],
                    handler_location=handler["location"],
                    handler_sequence=handler["sequence"],
                    handler_position=handler["position"],
                    controller=payload[8],
                    location=payload[9],
                    sequence=payload[10],
                    description=_u32(payload, 11),
                    link=payload[15],
                )
            elif msg in ("chained", "chain_solving", "chain_solved", "chain_negated", "chain_disabled"):
                event["link"] = payload[0]
            elif msg in ("equip", "card_target", "cancel_target"):
                event["card"] = _info_from_bytes(payload, 0)
                event["target"] = _info_from_bytes(payload, 4)
            elif msg == "unequip":
                event["card"] = _info_from_bytes(payload, 0)
            elif msg in ("add_counter", "remove_counter"):
                event.update(
                    counter_type=_u16(payload, 0),
                    controller=payload[2],
                    location=payload[3],
                    sequence=payload[4],
                    count=_u16(payload, 5),
                )
            elif msg == "attack":
                event["attacker"] = _info_from_bytes(payload, 0)
                target_raw = _u32(payload, 4)
                event["target"] = _info_from_bytes(payload, 4) if target_raw else None
            elif msg == "battle":
                event["attacker"] = _info_from_bytes(payload, 0)
                event["attacker_atk"] = _u32(payload, 4)
                event["attacker_def"] = _u32(payload, 8)
                event["attacker_destroyed"] = bool(payload[12])
                defender_raw = _u32(payload, 13)
                event["defender"] = _info_from_bytes(payload, 13) if defender_raw else None
                event["defender_atk"] = _u32(payload, 17)
                event["defender_def"] = _u32(payload, 21)
                event["defender_destroyed"] = bool(payload[25])
            elif msg == "missed_effect":
                info = _info_from_bytes(payload, 0)
                event.update(**info, code=_u32(payload, 4) & 0x7FFFFFFF)
            elif msg == "hand_res":
                res = payload[0]
                event.update(result=res, hand0=res & 3, hand1=(res >> 2) & 3)
            elif msg == "card_hint":
                info = _info_from_bytes(payload, 0)
                event.update(**info, hint_type=payload[4], value=_u32(payload, 5))
            elif msg == "player_hint":
                event.update(player=payload[0], hint_type=payload[1], value=_u32(payload, 2))
            elif msg == "match_kill":
                event["code"] = _u32(payload, 0) & 0x7FFFFFFF
            elif size:
                event["payload"] = payload.hex()

        elif msg == "draw":
            player = u()
            count = u()
            codes = []
            revealed = []
            for _ in range(count):
                raw = u(4)
                codes.append(raw & 0x7FFFFFFF)
                revealed.append(bool(raw & 0x80000000))
            event.update(player=player, codes=codes, revealed=revealed)
        elif msg in ("shuffle_hand", "shuffle_extra"):
            event.update(player=u(), codes=[u(4) & 0x7FFFFFFF for _ in range(u())])
        elif msg in ("confirm_decktop", "confirm_extratop", "confirm_cards"):
            event["player"] = u()
            if msg == "confirm_cards":
                event["skip_panel"] = bool(u())
            event["cards"] = [reader.card() for _ in range(u())]
        elif msg in ("toss_coin", "toss_dice"):
            event.update(player=u(), results=list(reader.take(u())))
        elif msg == "card_selected":
            event["player"] = u()
            event["cards"] = [reader.info_loc() for _ in range(u())]
        elif msg == "random_selected":
            event["player"] = u()
            event["cards"] = [reader.info_loc() for _ in range(u())]
        elif msg == "become_target":
            event["cards"] = [reader.info_loc() for _ in range(u())]
        elif msg == "shuffle_set_card":
            event["location"] = u()
            moves = []
            for _ in range(u()):
                moves.append({"from": reader.info_loc(), "to": reader.info_loc()})
            event["moves"] = moves
        elif msg == "tag_swap":
            player = u()
            mcount = u()
            ecount = u()
            pcount = u()
            hcount = u()
            topcode = u(4) & 0x7FFFFFFF
            hand_codes = [u(4) & 0x7FFFFFFF for _ in range(hcount)]
            extra_codes = [u(4) & 0x7FFFFFFF for _ in range(ecount)]
            event.update(
                player=player,
                main_count=mcount,
                extra_count=ecount,
                pendulum_count=pcount,
                hand_count=hcount,
                top_code=topcode,
                hand_codes=hand_codes,
                extra_codes=extra_codes,
            )
        elif msg == "reload_field":
            _decode_reload_field(reader, event)
        elif msg in ("ai_name", "show_hint"):
            length = u(2)
            raw_text = reader.take(length)
            reader.take(1)  # trailing NUL byte
            event["text"] = raw_text.decode("utf-8", errors="replace")
        elif msg in PROMPT_MESSAGES:
            _decode_prompt(reader, event, cards)
        else:
            raise ValueError(f"unhandled variable-length ocgcore message {msg} ({opcode})")

        yield event


# ---------------------------------------------------------------------------
# Strict Privacy Sanitization
# ---------------------------------------------------------------------------

def _should_hide_facedown(position: int) -> bool:
    return bool((position & POS_FACEDOWN) and not (position & POS_REVEAL))


def _lookup_zone_code(zones: dict[str, Any] | None, controller: int, location: int, sequence: int) -> int | None:
    """Return the visible code in `zones` if located, or None if not found/unknown."""
    if not zones or not isinstance(zones, dict):
        return None
    players = zones.get("players")
    if not isinstance(players, list) or not (0 <= controller < len(players)):
        return None
    pview = players[controller]
    if not isinstance(pview, dict):
        return None
    if location & LOCATION_OVERLAY:
        base_loc = location & ~LOCATION_OVERLAY
        zone_key = "monsters" if base_loc == LOCATION_MZONE else ("spells" if base_loc == LOCATION_SZONE else None)
        if not zone_key:
            return 0
        slots = pview.get(zone_key) or []
        if 0 <= sequence < len(slots):
            host = slots[sequence]
            if isinstance(host, dict) and host.get("code", 0) == 0:
                return 0
        return None
    if location == LOCATION_MZONE:
        slots = pview.get("monsters") or []
        if 0 <= sequence < len(slots) and isinstance(slots[sequence], dict):
            return int(slots[sequence].get("code", 0))
    elif location == LOCATION_SZONE:
        slots = pview.get("spells") or []
        if 0 <= sequence < len(slots) and isinstance(slots[sequence], dict):
            return int(slots[sequence].get("code", 0))
    elif location == LOCATION_HAND:
        hand = pview.get("hand") or []
        if 0 <= sequence < len(hand) and isinstance(hand[sequence], dict):
            return int(hand[sequence].get("code", 0))
    elif location == LOCATION_GRAVE:
        grave = pview.get("grave") or []
        if 0 <= sequence < len(grave) and isinstance(grave[sequence], dict):
            return int(grave[sequence].get("code", 0))
    elif location == LOCATION_REMOVED:
        banished = pview.get("banished") or []
        if 0 <= sequence < len(banished) and isinstance(banished[sequence], dict):
            return int(banished[sequence].get("code", 0))
    elif location == LOCATION_EXTRA:
        extra = pview.get("extra") or []
        if 0 <= sequence < len(extra) and isinstance(extra[sequence], dict):
            return int(extra[sequence].get("code", 0))
    elif location == LOCATION_DECK:
        return 0
    return None


def _sanitize_card_entry(
    card: dict[str, Any],
    viewer: int | None,
    zones: dict[str, Any] | None = None,
    *,
    has_position: bool = True,
) -> dict[str, Any]:
    out = dict(card)
    controller = out.get("controller")
    location = out.get("location", 0)
    sequence = out.get("sequence", 0)
    is_overlay = bool(location & LOCATION_OVERLAY)

    if has_position and "position" in out and not is_overlay:
        raw_pos = int(out["position"])
        out["position"] = raw_pos & ~POS_REVEAL
    else:
        raw_pos = None

    if viewer is not None and controller == viewer:
        return out

    # Opponent card (or public spectator view where viewer is None)
    if location == LOCATION_GRAVE:
        return out

    if is_overlay:
        if zones is not None and _lookup_zone_code(zones, controller, location, sequence) == 0:
            out["code"] = 0
        return out

    if has_position and raw_pos is not None:
        if location == LOCATION_HAND:
            if not (raw_pos & POS_FACEUP):
                out["code"] = 0
        elif location == LOCATION_DECK:
            if not (raw_pos & POS_FACEUP):
                out["code"] = 0
        elif location in (LOCATION_MZONE, LOCATION_SZONE, LOCATION_REMOVED, LOCATION_EXTRA):
            if _should_hide_facedown(raw_pos):
                out["code"] = 0
        else:
            out["code"] = 0
        # Cross-check with zones when available so hidden zone entries can never leak
        if out.get("code", 0) != 0 and zones is not None:
            zcode = _lookup_zone_code(zones, controller, location, sequence)
            if zcode == 0:
                out["code"] = 0
        return out

    # No position byte in prompt (e.g. select_tribute, select_sum, sort_card)
    if zones is not None:
        zcode = _lookup_zone_code(zones, controller, location, sequence)
        out["code"] = zcode if zcode is not None else 0
    else:
        out["code"] = 0
    return out


def sanitize_prompt(
    prompt: dict[str, Any],
    viewer: int,
    zones: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a deep-copied prompt with opponent hidden card codes strictly masked to 0."""
    out = copy.deepcopy(prompt)
    msg = out["msg"]

    if msg == "select_card":
        out["pool"] = [_sanitize_card_entry(c, viewer, zones, has_position=True) for c in out["pool"]]
    elif msg == "select_tribute":
        out["pool"] = [_sanitize_card_entry(c, viewer, zones, has_position=False) for c in out["pool"]]
    elif msg == "select_sum":
        out["mandatory"] = [_sanitize_card_entry(c, viewer, zones, has_position=False) for c in out["mandatory"]]
        out["pool"] = [_sanitize_card_entry(c, viewer, zones, has_position=False) for c in out["pool"]]
    elif msg == "select_unselect_card":
        out["select_pool"] = [_sanitize_card_entry(c, viewer, zones, has_position=True) for c in out["select_pool"]]
        out["unselect_pool"] = [_sanitize_card_entry(c, viewer, zones, has_position=True) for c in out["unselect_pool"]]
    elif msg == "sort_card":
        out["pool"] = [_sanitize_card_entry(c, viewer, zones, has_position=False) for c in out["pool"]]
    elif msg == "select_chain":
        sanitized_opts = []
        for opt in out["options"]:
            if opt["kind"] == "activate":
                sanitized_opts.append(_sanitize_card_entry(opt, viewer, zones, has_position=True))
            else:
                sanitized_opts.append(opt)
        out["options"] = sanitized_opts
    elif msg == "select_effectyn":
        base = _sanitize_card_entry(out, viewer, zones, has_position=True)
        out["code"] = base["code"]
        out["position"] = base["position"]
        for opt in out["options"]:
            opt["code"] = base["code"]
            opt["position"] = base["position"]
    return out


def sanitize_event(event: dict[str, Any], viewer: int | None) -> dict[str, Any] | None:
    """Sanitize a non-prompt event for `viewer` (0 or 1), or `None` for public spectator log.

    Returns None when the event is strictly private to the other player and must not be delivered.
    """
    msg = event["msg"]

    if msg == "card_selected":
        return None

    if msg == "missed_effect":
        if viewer is None or event["controller"] != viewer:
            return None
        return copy.deepcopy(event)

    if msg == "hint":
        htype = event["hint_type"]
        if htype in (HINT_EVENT, HINT_MESSAGE, HINT_SELECTMSG, HINT_EFFECT):
            if viewer is None or event["player"] != viewer:
                return None
        return copy.deepcopy(event)

    out = copy.deepcopy(event)

    if msg == "draw":
        if viewer is None or out["player"] != viewer:
            out["codes"] = [
                code if rev else 0
                for code, rev in zip(out["codes"], out.get("revealed", [False] * len(out["codes"])))
            ]
        return out

    if msg in ("shuffle_hand", "shuffle_extra"):
        if viewer is None or out["player"] != viewer:
            out["codes"] = [0] * len(out["codes"])
        return out

    if msg == "move":
        cc = out["controller"]
        cl = out["location"]
        cp = out["position"]
        hide_code = _should_hide_facedown(cp)
        if cl & LOCATION_ONFIELD:
            out["position"] = cp & ~POS_REVEAL
        if viewer is None or viewer != cc:
            if not (cl & (LOCATION_GRAVE | LOCATION_OVERLAY)) and (
                (cl & (LOCATION_DECK | LOCATION_HAND)) or hide_code or cl == 0
            ):
                out["code"] = 0
        return out

    if msg == "set":
        if viewer is None or viewer != out["controller"]:
            out["code"] = 0
        return out

    if msg == "spsummoning":
        cp = out["position"]
        hide_code = _should_hide_facedown(cp)
        out["position"] = cp & ~POS_REVEAL
        if (viewer is None or viewer != out["controller"]) and hide_code:
            out["code"] = 0
        return out

    if msg == "pos_change":
        if (
            (viewer is None or viewer != out["controller"])
            and (out["position"] & POS_FACEDOWN)
            and (out["prev_position"] & POS_FACEDOWN)
        ):
            out["code"] = 0
        return out

    if msg == "swap":
        for key in ("card1", "card2"):
            c = out[key]
            if (viewer is None or viewer != c["controller"]) and _should_hide_facedown(c["position"]):
                c["code"] = 0
        return out

    if msg == "confirm_cards":
        cards_list = out.get("cards") or []
        from_deck = bool(cards_list) and cards_list[0].get("location") == LOCATION_DECK
        if from_deck:
            if viewer is None or viewer != out["player"]:
                return None
        elif viewer is None:
            # In spectator public logs, hide privately confirmed hand cards unless on field/grave.
            for c in cards_list:
                if c.get("location") in (LOCATION_HAND, LOCATION_DECK, LOCATION_EXTRA):
                    c["code"] = 0
        return out

    if msg == "tag_swap":
        if viewer is None or viewer != out["player"]:
            out["hand_codes"] = [0] * len(out["hand_codes"])
            out["extra_codes"] = [0] * len(out["extra_codes"])
        return out

    return out


# ---------------------------------------------------------------------------
# Hybrid Decision Protocol Response Encoder & Validator
# ---------------------------------------------------------------------------

def _is_strict_int(value: Any) -> bool:
    return isinstance(value, Integral) and not isinstance(value, bool)


def _extract_index(reply: Any, count: int) -> int:
    if _is_strict_int(reply):
        idx = int(reply)
    elif isinstance(reply, dict):
        kind = reply.get("kind")
        if kind is not None and kind != "pick":
            raise ValueError(f"expected pick/index reply, got kind={kind!r}")
        if "index" not in reply or not _is_strict_int(reply["index"]):
            raise ValueError(f"missing integer 'index' in reply {reply!r}")
        idx = int(reply["index"])
    else:
        raise ValueError(f"expected int or {{'index': i}} reply, got {reply!r}")
    if not (0 <= idx < count):
        raise ValueError(f"index {idx} outside [0, {count})")
    return idx


def _extract_distinct_indices(reply: dict[str, Any], pool_len: int) -> list[int]:
    if "indices" not in reply or not isinstance(reply["indices"], list):
        raise ValueError(f"expected list 'indices' in reply {reply!r}")
    indices: list[int] = []
    seen: set[int] = set()
    for raw in reply["indices"]:
        if not _is_strict_int(raw):
            raise ValueError(f"non-integer index {raw!r} in indices")
        idx = int(raw)
        if not (0 <= idx < pool_len):
            raise ValueError(f"index {idx} outside [0, {pool_len})")
        if idx in seen:
            raise ValueError(f"duplicate index {idx}")
        seen.add(idx)
        indices.append(idx)
    return indices


def encode_response(
    prompt: dict[str, Any],
    reply: Any,
    cards: dict[int, dict[str, Any]] | None = None,
) -> int | bytes:
    """Validate a Bot's Hybrid Decision Protocol reply and encode it for ocgcore respond()."""
    msg = prompt["msg"]

    if msg in ("select_idlecmd", "select_battlecmd"):
        options = prompt["options"]
        idx = _extract_index(reply, len(options))
        opt = options[idx]
        groups = _BATTLE_GROUPS if msg == "select_battlecmd" else _IDLE_GROUPS
        flags = _BATTLE_FLAGS if msg == "select_battlecmd" else _IDLE_FLAGS
        kind = opt["kind"]
        if kind in groups:
            action_code = groups.index(kind)
            cmd_index = opt.get("cmd_index")
            if cmd_index is None:
                cmd_index = sum(1 for prev in options[:idx] if prev["kind"] == kind)
            return (int(cmd_index) << 16) | action_code
        if kind in flags:
            return len(groups) + flags.index(kind)
        raise ValueError(f"unknown {msg} option kind {kind!r}")

    if msg == "select_chain":
        options = prompt["options"]
        idx = _extract_index(reply, len(options))
        opt = options[idx]
        if opt["kind"] == "pass":
            if prompt.get("forced"):
                raise ValueError("cannot pass a forced chain prompt")
            return -1
        return int(opt.get("chain_index", idx))

    if msg in ("select_effectyn", "select_yesno"):
        options = prompt["options"]
        idx = _extract_index(reply, len(options))
        kind = options[idx]["kind"]
        if kind == "yes":
            return 1
        if kind == "no":
            return 0
        raise ValueError(f"unexpected {msg} option kind {kind!r}")

    if msg == "select_option":
        options = prompt["options"]
        return _extract_index(reply, len(options))

    if msg == "select_position":
        options = prompt["options"]
        idx = _extract_index(reply, len(options))
        pos = int(options[idx]["position"])
        if pos not in (POS_FACEUP_ATTACK, POS_FACEDOWN_ATTACK, POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE):
            raise ValueError(f"invalid position {pos}")
        return pos

    if msg == "rock_paper_scissors":
        options = prompt["options"]
        idx = _extract_index(reply, len(options))
        hand = int(options[idx]["hand"])
        if hand not in (1, 2, 3):
            raise ValueError(f"invalid RPS hand {hand}")
        return hand

    if msg == "announce_number":
        options = prompt["options"]
        return _extract_index(reply, len(options))

    if msg == "select_card":
        if not isinstance(reply, dict):
            raise ValueError(f"select_card expects dict reply, got {reply!r}")
        if reply.get("cancel"):
            if not prompt.get("cancelable"):
                raise ValueError("select_card is not cancelable")
            return -1
        pool = prompt["pool"]
        indices = _extract_distinct_indices(reply, len(pool))
        low, high = int(prompt["min"]), int(prompt["max"])
        if not (low <= len(indices) <= high):
            raise ValueError(f"select_card count {len(indices)} outside [{low}, {high}]")
        return bytes([len(indices), *indices])

    if msg == "select_tribute":
        if not isinstance(reply, dict):
            raise ValueError(f"select_tribute expects dict reply, got {reply!r}")
        if reply.get("cancel"):
            if not prompt.get("cancelable"):
                raise ValueError("select_tribute is not cancelable")
            return -1
        pool = prompt["pool"]
        indices = _extract_distinct_indices(reply, len(pool))
        low, high = int(prompt["min"]), int(prompt["max"])
        if len(indices) > high:
            raise ValueError(f"select_tribute count {len(indices)} exceeds max {high}")
        total_tribute = sum(int(pool[i]["tribute"]) for i in indices)
        if total_tribute < low:
            raise ValueError(f"select_tribute sum {total_tribute} < min {low}")
        return bytes([len(indices), *indices])

    if msg == "select_sum":
        if not isinstance(reply, dict):
            raise ValueError(f"select_sum expects dict reply, got {reply!r}")
        mandatory = prompt["mandatory"]
        pool = prompt["pool"]
        indices = _extract_distinct_indices(reply, len(pool))
        mcount = len(mandatory)
        total_count = mcount + len(indices)
        if total_count > 255:
            raise ValueError(f"select_sum total count {total_count} exceeds 255")
        pairs = [_card_sum_pair(c) for c in mandatory] + [_card_sum_pair(pool[i]) for i in indices]
        goal = int(prompt["goal"])
        if prompt["at_least"]:
            if not select_sum_check_at_least(pairs, goal):
                raise ValueError(f"select_sum (at_least) indices {indices} do not satisfy goal {goal}")
        else:
            low, high = int(prompt["min"]), int(prompt["max"])
            if not (low <= len(indices) <= high):
                raise ValueError(f"select_sum count {len(indices)} outside [{low}, {high}]")
            if not select_sum_check1(pairs, goal):
                raise ValueError(f"select_sum (exact) indices {indices} do not satisfy goal {goal}")
        return bytes([total_count]) + bytes(mcount) + bytes(indices)

    if msg == "select_unselect_card":
        total = len(prompt["select_pool"]) + len(prompt["unselect_pool"])
        if isinstance(reply, dict):
            if reply.get("finish"):
                if not prompt.get("finishable"):
                    raise ValueError("select_unselect_card is not finishable")
                return -1
            if reply.get("cancel"):
                if not prompt.get("cancelable"):
                    raise ValueError("select_unselect_card is not cancelable")
                return -1
        idx = _extract_index(reply, total)
        return bytes([1, idx])

    if msg in ("select_place", "select_disfield"):
        if not isinstance(reply, dict):
            raise ValueError(f"{msg} expects dict reply, got {reply!r}")
        player = int(prompt["player"])
        count = int(prompt["count"])
        mask = int(prompt["mask"])
        if reply.get("cancel"):
            if count != 0:
                raise ValueError(f"{msg} is only cancelable when count == 0")
            return bytes([player, 0, 0])
        zones = reply.get("zones")
        if not isinstance(zones, list):
            raise ValueError(f"{msg} expects 'zones' list, got {reply!r}")
        needed = max(1, count)
        if len(zones) != needed:
            raise ValueError(f"{msg} expects {needed} zone(s), got {len(zones)}")
        selected_bits = 0
        encoded = bytearray()
        for zone in zones:
            if not isinstance(zone, (list, tuple)) or len(zone) != 3 or not all(_is_strict_int(x) for x in zone):
                raise ValueError(f"invalid zone triple {zone!r}")
            p, loc, seq = int(zone[0]), int(zone[1]), int(zone[2])
            bit = _zone_bit(player, p, loc, seq)
            sel = 1 << bit
            if sel & mask:
                raise ValueError(f"zone {[p, loc, seq]} is not selectable (blocked by mask)")
            if sel & selected_bits:
                raise ValueError(f"zone {[p, loc, seq]} already selected or cross-locked EMZ")
            # Enforce EMZ cross-lock in both directions: (5 <-> 22) and (6 <-> 21)
            if bit == 5:
                sel |= 1 << 22
            elif bit == 22:
                sel |= 1 << 5
            elif bit == 6:
                sel |= 1 << 21
            elif bit == 21:
                sel |= 1 << 6
            selected_bits |= sel
            encoded.extend((p, loc, seq))
        return bytes(encoded)

    if msg == "select_counter":
        if not isinstance(reply, dict) or not isinstance(reply.get("counts"), list):
            raise ValueError(f"select_counter expects {{'counts': [...]}} reply, got {reply!r}")
        pool = prompt["pool"]
        counts = reply["counts"]
        if len(counts) != len(pool):
            raise ValueError(f"select_counter counts len {len(counts)} != pool len {len(pool)}")
        parsed: list[int] = []
        for raw, card in zip(counts, pool):
            if not _is_strict_int(raw):
                raise ValueError(f"non-integer counter amount {raw!r}")
            val = int(raw)
            if not (0 <= val <= int(card["available"])) or val > 0x7FFF:
                raise ValueError(f"counter amount {val} outside [0, {card['available']}]")
            parsed.append(val)
        if sum(parsed) != int(prompt["count"]):
            raise ValueError(f"counter sum {sum(parsed)} != required {prompt['count']}")
        return pack(f"<{len(pool)}H", *parsed)

    if msg == "sort_card":
        if not isinstance(reply, dict):
            raise ValueError(f"sort_card expects dict reply, got {reply!r}")
        if reply.get("auto"):
            return b"\xff"
        pool_len = len(prompt["pool"])
        order = reply.get("order")
        if not isinstance(order, list) or len(order) != pool_len:
            raise ValueError(f"sort_card expects 'order' permutation of length {pool_len}")
        parsed = []
        for raw in order:
            if not _is_strict_int(raw):
                raise ValueError(f"non-integer sort index {raw!r}")
            parsed.append(int(raw))
        if sorted(parsed) != list(range(pool_len)):
            raise ValueError(f"sort_card order {parsed!r} is not a permutation of 0..{pool_len - 1}")
        return bytes(parsed)

    if msg in ("announce_race", "announce_attrib"):
        if not isinstance(reply, dict):
            raise ValueError(f"{msg} expects dict reply, got {reply!r}")
        avail_mask = int(prompt["available_mask"])
        count = int(prompt["count"])
        limit_mask = RACE_ALL_MASK if msg == "announce_race" else ATTRIB_ALL_MASK
        if "mask" in reply:
            if not _is_strict_int(reply["mask"]):
                raise ValueError(f"invalid mask {reply['mask']!r}")
            chosen = int(reply["mask"])
        elif "bits" in reply:
            bits = reply["bits"]
            if not isinstance(bits, list):
                raise ValueError(f"invalid bits {bits!r}")
            chosen = 0
            for raw in bits:
                if not _is_strict_int(raw):
                    raise ValueError(f"invalid bit {raw!r}")
                b = int(raw)
                if b <= 0 or (b & (b - 1)) != 0:
                    raise ValueError(f"{b} is not a single bit")
                if chosen & b:
                    raise ValueError(f"duplicate bit {b}")
                chosen |= b
        else:
            raise ValueError(f"{msg} requires 'mask' or 'bits' in reply")
        if chosen < 0 or (chosen & ~limit_mask) or (chosen & ~avail_mask):
            raise ValueError(f"{msg} mask {chosen:#x} contains unavailable bits (avail={avail_mask:#x})")
        if chosen.bit_count() != count:
            raise ValueError(f"{msg} requires {count} bit(s), got {chosen.bit_count()}")
        return chosen

    if msg == "announce_card":
        if not isinstance(reply, dict) or "code" not in reply or not _is_strict_int(reply["code"]):
            raise ValueError(f"announce_card expects {{'code': int}}, got {reply!r}")
        code = int(reply["code"])
        if cards is not None:
            card = cards.get(code)
            if card is None or not is_declarable(code, card, prompt["opcodes"]):
                raise ValueError(f"card {code} is not declarable for opcodes {prompt['opcodes']!r}")
        else:
            declarable = prompt.get("declarable_codes")
            if declarable is not None and code not in declarable:
                raise ValueError(f"card {code} is not in declarable_codes")
        return code

    raise ValueError(f"unsupported prompt message {msg!r}")


# ---------------------------------------------------------------------------
# Duel Tactical State, Chain, Hint, and Public Log Tracker
# ---------------------------------------------------------------------------

class DuelTracker:
    """Tracks match state, active chain, per-player hints/events, and spectator-safe public logs."""

    def __init__(self, cards: dict[int, dict[str, Any]] | None = None, *, lp: int = 8000, max_recent: int = 64):
        self.cards = cards or {}
        self.max_recent = max_recent
        self.turn = 0
        self.turn_player: int | None = None
        self.phase: int | None = None
        self.phase_name: str | None = None
        self.lp: list[int] = [lp, lp]
        self.current_chain: list[dict[str, Any]] = []
        self.select_hint: list[int | None] = [None, None]
        self.last_hint: list[dict[str, int] | None] = [None, None]
        self.recent_events: list[list[dict[str, Any]]] = [[], []]
        self.public_events: list[dict[str, Any]] = []

    def _card_label(self, code: int) -> str:
        if not code:
            return "face-down card"
        row = self.cards.get(code)
        if row and row.get("name"):
            return f"{row['name']} ({code})"
        return str(code)

    def _public_summary(self, pub: dict[str, Any]) -> str | None:
        msg = pub["msg"]
        if msg == "new_turn":
            return f"T{self.turn} Seat {pub['player'] + 1} turn"
        if msg == "new_phase":
            return f"T{self.turn} phase={pub['phase_name']}"
        if msg == "draw":
            return f"T{self.turn} Seat {pub['player'] + 1} draws {len(pub['codes'])}"
        if msg == "summoning":
            return f"T{self.turn} Seat {pub['controller'] + 1} summons {self._card_label(pub['code'])}"
        if msg == "spsummoning":
            return f"T{self.turn} Seat {pub['controller'] + 1} special summons {self._card_label(pub['code'])}"
        if msg == "flipsummoning":
            return f"T{self.turn} Seat {pub['controller'] + 1} flip summons {self._card_label(pub['code'])}"
        if msg == "set":
            loc = "MZONE" if pub["location"] == LOCATION_MZONE else "SZONE"
            return f"T{self.turn} Seat {pub['controller'] + 1} sets card in {loc}[{pub['sequence']}]"
        if msg == "chaining":
            return f"T{self.turn} Chain {pub['link']}: Seat {pub['controller'] + 1} activates {self._card_label(pub['code'])}"
        if msg == "chain_negated":
            return f"T{self.turn} Chain {pub['link']} negated"
        if msg == "chain_disabled":
            return f"T{self.turn} Chain {pub['link']} disabled"
        if msg == "attack":
            a = pub["attacker"]
            t = pub["target"]
            if t is None:
                return f"T{self.turn} Seat {a['controller'] + 1} MZONE[{a['sequence']}] attacks directly"
            return f"T{self.turn} Seat {a['controller'] + 1} MZONE[{a['sequence']}] attacks Seat {t['controller'] + 1} MZONE[{t['sequence']}]"
        if msg in ("damage", "recover", "lpupdate", "pay_lpcost"):
            p = pub["player"]
            return f"T{self.turn} Seat {p + 1} {msg} {pub['amount']} -> LP={self.lp[p]}"
        if msg == "win":
            w = pub["player"] + 1 if pub["player"] in (0, 1) else None
            return f"T{self.turn} win seat={w} reason={pub['reason']}"
        return None

    def apply(self, event: dict[str, Any]) -> None:
        msg = event["msg"]

        # 1. Core state updates
        if msg == "new_turn":
            self.turn += 1
            self.turn_player = event["player"]
            self.select_hint = [None, None]
        elif msg == "new_phase":
            self.phase = event["phase"]
            self.phase_name = event.get("phase_name") or PHASE_NAMES.get(self.phase, f"phase_{self.phase}")
        elif msg in ("damage", "recover", "lpupdate", "pay_lpcost"):
            p = event["player"]
            amt = event["amount"]
            if p in (0, 1):
                if msg == "lpupdate":
                    self.lp[p] = amt
                elif msg == "recover":
                    self.lp[p] += amt
                else:
                    self.lp[p] = max(0, self.lp[p] - amt)
        elif msg == "hint":
            htype = event["hint_type"]
            p = event["player"]
            val = event["value"]
            hint_obj = {"type": htype, "player": p, "value": val}
            if htype in (HINT_EVENT, HINT_MESSAGE, HINT_SELECTMSG, HINT_EFFECT):
                if p in (0, 1):
                    self.last_hint[p] = hint_obj
                    if htype == HINT_SELECTMSG:
                        self.select_hint[p] = val
            else:
                self.last_hint[0] = dict(hint_obj)
                self.last_hint[1] = dict(hint_obj)

        # 2. Chain tracking
        elif msg == "chaining":
            self.current_chain.append({
                "link": event["link"],
                "code": event["code"],
                "controller": event["controller"],
                "location": event["location"],
                "sequence": event["sequence"],
                "handler_controller": event["handler_controller"],
                "handler_location": event["handler_location"],
                "handler_sequence": event["handler_sequence"],
                "handler_position": event["handler_position"],
                "description": event["description"],
                "targets": [],
                "negated": False,
                "disabled": False,
                "solving": False,
                "solved": False,
            })
        elif msg == "become_target":
            if self.current_chain and not self.current_chain[-1]["solving"] and not self.current_chain[-1]["solved"]:
                self.current_chain[-1]["targets"].extend(copy.deepcopy(event["cards"]))
        elif msg == "chain_negated":
            idx = event["link"] - 1
            if 0 <= idx < len(self.current_chain):
                self.current_chain[idx]["negated"] = True
        elif msg == "chain_disabled":
            idx = event["link"] - 1
            if 0 <= idx < len(self.current_chain):
                self.current_chain[idx]["disabled"] = True
        elif msg == "chain_solving":
            idx = event["link"] - 1
            if 0 <= idx < len(self.current_chain):
                self.current_chain[idx]["solving"] = True
        elif msg == "chain_solved":
            idx = event["link"] - 1
            if 0 <= idx < len(self.current_chain):
                self.current_chain[idx]["solving"] = False
                self.current_chain[idx]["solved"] = True
        elif msg == "chain_end":
            self.current_chain.clear()

        # 3. Per-viewer sanitized recent_events
        for viewer in (0, 1):
            san = sanitize_event(event, viewer)
            if san is not None:
                bucket = self.recent_events[viewer]
                bucket.append(san)
                if len(bucket) > self.max_recent:
                    del bucket[:-self.max_recent]

        # 4. Spectator-safe public_events
        pub = sanitize_event(event, None)
        if pub is not None:
            summary = self._public_summary(pub)
            if summary is not None:
                self.public_events.append({
                    "turn": self.turn,
                    "phase": self.phase_name,
                    "summary": summary,
                    "event": pub,
                })

    def build_request(
        self,
        prompt: dict[str, Any],
        zones: dict[str, Any],
        step: int,
    ) -> dict[str, Any]:
        viewer = int(prompt["player"])
        if viewer not in (0, 1):
            raise ValueError(f"invalid prompt player {viewer!r}")
        sanitized_prompt = sanitize_prompt(prompt, viewer, zones=zones)
        recent = self.recent_events[viewer]
        self.recent_events[viewer] = []
        sel_hint = self.select_hint[viewer]
        self.select_hint[viewer] = None
        last_h = copy.deepcopy(self.last_hint[viewer])
        return {
            "protocol": 1,
            "seat": viewer + 1,
            "player": viewer,
            "step": step,
            "turn": self.turn,
            "turn_player": self.turn_player,
            "phase": self.phase,
            "phase_name": self.phase_name,
            "lp": list(self.lp),
            "select_hint": sel_hint,
            "last_hint": last_h,
            "current_chain": copy.deepcopy(self.current_chain),
            "zones": zones,
            "prompt": sanitized_prompt,
            "recent_events": recent,
        }
