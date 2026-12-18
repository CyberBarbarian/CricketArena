"""Unit and WSL2 integration tests for ygo/protocol.py, ygo/starter/bot/sdk.py, and ygo/judge.py."""
from __future__ import annotations

import json
import os
from pathlib import Path
from struct import pack
import sys
import tempfile
import unittest

YGO_DIR = Path(__file__).resolve().parent
REPO_ROOT = YGO_DIR.parent
STARTER_BOT = YGO_DIR / "starter" / "bot"
for _p in (str(YGO_DIR), str(STARTER_BOT)):
    if _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))

import protocol  # noqa: E402
import sdk  # noqa: E402


def _u8(v: int) -> bytes:
    return bytes([v & 0xFF])


def _u16(v: int) -> bytes:
    return pack("<H", v)


def _u32(v: int) -> bytes:
    return pack("<I", v & 0xFFFFFFFF)


def _info(c: int, l: int, s: int, p: int) -> bytes:
    return bytes([c, l, s, p])


def _card_info(code: int, c: int, l: int, s: int, p: int | None = None) -> bytes:
    base = _u32(code) + bytes([c, l, s])
    return base + (bytes([p]) if p is not None else b"")


class TestProtocolDecodeAndEncode(unittest.TestCase):
    def test_new_opcodes_decode(self):
        # MSG_UNEQUIP (95)
        unequip_buf = _u8(95) + _info(0, protocol.LOCATION_SZONE, 2, protocol.POS_FACEUP)
        # MSG_AI_NAME (163)
        name_bytes = "TestAI".encode("utf-8")
        ai_name_buf = _u8(163) + _u16(len(name_bytes)) + name_bytes + b"\x00"
        # MSG_SHOW_HINT (164)
        hint_bytes = "Hint text".encode("utf-8")
        show_hint_buf = _u8(164) + _u16(len(hint_bytes)) + hint_bytes + b"\x00"
        # MSG_TAG_SWAP (161): player=1, mcount=30, ecount=2, pcount=0, hcount=1, top=89631139, hand=[14558127], extra=[84013237, 29301450]
        tag_swap_buf = (
            _u8(161)
            + bytes([1, 30, 2, 0, 1])
            + _u32(89631139)
            + _u32(14558127)
            + _u32(84013237)
            + _u32(29301450)
        )
        # MSG_RELOAD_FIELD (162) with 1 monster on p0 slot 0 (2 overlays), 1 spell on p1 slot 1, and 1 chain link
        reload_buf = bytearray([162, 5])  # duel_rule=5
        # player 0
        reload_buf.extend(_u32(8000))
        reload_buf.extend(bytes([1, protocol.POS_FACEUP_ATTACK, 2]))  # mzone[0]
        reload_buf.extend(bytes(6))  # mzone[1..6] empty
        reload_buf.extend(bytes(8))  # szone[0..7] empty
        reload_buf.extend(bytes([35, 5, 2, 1, 14, 0]))
        # player 1
        reload_buf.extend(_u32(7200))
        reload_buf.extend(bytes(7))  # mzone empty
        reload_buf.extend(bytes([0, 1, protocol.POS_FACEDOWN, 0, 0, 0, 0, 0, 0]))  # szone[1] set
        reload_buf.extend(bytes([34, 4, 0, 0, 15, 0]))
        # 1 chain link
        reload_buf.append(1)
        reload_buf.extend(_u32(5318639) + _info(0, 8, 0, 1) + bytes([0, 8, 0]) + _u32(0))

        events = list(protocol.parse(unequip_buf + ai_name_buf + show_hint_buf + tag_swap_buf + bytes(reload_buf)))
        self.assertEqual([e["msg"] for e in events], ["unequip", "ai_name", "show_hint", "tag_swap", "reload_field"])
        self.assertEqual(events[0]["card"], {"controller": 0, "location": 8, "sequence": 2, "position": 5})
        self.assertEqual(events[1]["text"], "TestAI")
        self.assertEqual(events[2]["text"], "Hint text")
        self.assertEqual(events[3]["hand_codes"], [14558127])
        self.assertEqual(events[3]["extra_codes"], [84013237, 29301450])
        self.assertEqual(events[4]["duel_rule"], 5)
        self.assertEqual(events[4]["players"][0]["lp"], 8000)
        self.assertEqual(events[4]["players"][0]["mzone"][0], {"position": 1, "overlay_count": 2})
        self.assertEqual(events[4]["players"][1]["szone"][1], {"position": 10})
        self.assertEqual(len(events[4]["chains"]), 1)
        self.assertEqual(events[4]["chains"][0]["code"], 5318639)

    def test_discrete_prompts_and_reply_variants(self):
        # select_idlecmd: 1 summon, 0 sp, 0 pos, 0 mset, 1 sset, 1 activate, battle=1, end=1, shuffle=0
        buf = (
            _u8(11) + _u8(0)
            + _u8(1) + _card_info(55010259, 0, 2, 0)
            + _u8(0) + _u8(0) + _u8(0)
            + _u8(1) + _card_info(10045474, 0, 2, 1)
            + _u8(1) + _card_info(12580477, 0, 2, 2) + _u32(100)
            + bytes([1, 1, 0])
        )
        ev = next(protocol.parse(buf))
        self.assertEqual(ev["msg"], "select_idlecmd")
        self.assertEqual([o["kind"] for o in ev["options"]], ["summon", "spell_set", "activate", "battle", "end"])
        # Test all 3 reply styles: {"index": i}, int, {"kind": "pick", "index": i}
        self.assertEqual(protocol.encode_response(ev, {"index": 0}), 0)
        self.assertEqual(protocol.encode_response(ev, 1), 4)  # spell_set is group 4, cmd_index 0
        self.assertEqual(protocol.encode_response(ev, {"kind": "pick", "index": 2}), 5)  # activate is group 5
        self.assertEqual(protocol.encode_response(ev, {"index": 3}), 6)  # battle
        self.assertEqual(protocol.encode_response(ev, {"index": 4}), 7)  # end
        # Reject bools and out-of-range
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, True)
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"index": False})
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"index": 5})

    def test_select_chain_forced_vs_optional(self):
        # Optional chain
        buf_opt = (
            _u8(16) + _u8(1) + _u8(1) + _u8(0) + _u32(0) + _u32(0)
            + _u8(0) + _u8(0) + _card_info(14558127, 1, 2, 0, 8) + _u32(0)
        )
        ev_opt = next(protocol.parse(buf_opt))
        self.assertFalse(ev_opt["forced"])
        self.assertEqual([o["kind"] for o in ev_opt["options"]], ["activate", "pass"])
        self.assertEqual(protocol.encode_response(ev_opt, {"index": 0}), 0)
        self.assertEqual(protocol.encode_response(ev_opt, {"index": 1}), -1)

        # Forced chain
        buf_forced = (
            _u8(16) + _u8(1) + _u8(1) + _u8(0) + _u32(0) + _u32(0)
            + _u8(0) + _u8(1) + _card_info(86445415, 1, 4, 0, 1) + _u32(0)
        )
        ev_forced = next(protocol.parse(buf_forced))
        self.assertTrue(ev_forced["forced"])
        self.assertEqual([o["kind"] for o in ev_forced["options"]], ["activate"])
        self.assertEqual(protocol.encode_response(ev_forced, {"index": 0}), 0)
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_forced, {"index": 1})

    def test_select_card_no_combinatorial_explosion(self):
        # 25 cards, pick 10 -> C(25, 10) = 3,268,760; must decode instantaneously with structured pool!
        pool_bytes = b"".join(_card_info(1000 + i, 0, 1, i, 8) for i in range(25))
        buf = _u8(15) + _u8(0) + _u8(1) + _u8(10) + _u8(10) + _u8(25) + pool_bytes
        ev = next(protocol.parse(buf))
        self.assertEqual(len(ev["pool"]), 25)
        self.assertNotIn("options", ev)
        indices = list(range(5, 15))
        self.assertEqual(protocol.encode_response(ev, {"indices": indices}), bytes([10, *indices]))
        self.assertEqual(protocol.encode_response(ev, {"cancel": True}), -1)
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"indices": [0, 0, 1, 2, 3, 4, 5, 6, 7, 8]})  # duplicate
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"indices": [0, 1]})  # too few

    def test_select_tribute(self):
        buf = (
            _u8(20) + _u8(0) + _u8(0) + _u8(2) + _u8(2) + _u8(3)
            + _card_info(100, 0, 4, 0, 1)
            + _card_info(200, 0, 4, 1, 2)  # double tribute monster
            + _card_info(300, 0, 4, 2, 1)
        )
        ev = next(protocol.parse(buf))
        self.assertEqual(protocol.encode_response(ev, {"indices": [1]}), bytes([1, 1]))
        self.assertEqual(protocol.encode_response(ev, {"indices": [0, 2]}), bytes([2, 0, 2]))
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"indices": [0]})  # sum 1 < min 2
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"cancel": True})  # cancelable=False

    def test_select_sum_exact_and_at_least_with_sdk_solver(self):
        # 1) Exact Synchro sum: mandatory Lv3 Tuner + pool of dual-value & normal monsters, goal=8, min=1, max=3
        # Raw sum_param: dual value (2 or 5) -> (5 << 16) | 2; normal Lv4 -> 4; normal Lv1 -> 1; zero-value -> 0
        buf_exact = (
            _u8(23) + _u8(0) + _u8(0) + _u32(8) + _u8(1) + _u8(3)
            + _u8(1) + _card_info(14558127, 0, 4, 0) + _u32(3)
            + _u8(4)
            + _card_info(1001, 0, 4, 1) + _u32(0)  # 0 value cannot be used
            + _card_info(1002, 0, 4, 2) + _u32(4)
            + _card_info(1003, 0, 4, 3) + _u32((5 << 16) | 2)
            + _card_info(1004, 0, 4, 4) + _u32(1)
        )
        ev = next(protocol.parse(buf_exact))
        self.assertFalse(ev["at_least"])
        self.assertEqual(ev["pool"][2]["values"], [2, 5])
        # Mandatory (3) + [2] (val 5) = 8 -> bytes([2, 0, 2])
        self.assertEqual(protocol.encode_response(ev, {"indices": [2]}), bytes([2, 0, 2]))
        # Mandatory (3) + [1] (4) + [3] (1) = 8 -> bytes([3, 0, 1, 3])
        self.assertEqual(protocol.encode_response(ev, {"indices": [1, 3]}), bytes([3, 0, 1, 3]))
        # Including 0-value card fails select_sum_check1!
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"indices": [0, 2]})
        # SDK solver must produce a valid encoded answer
        sol = sdk.solve_sum(ev)
        encoded = protocol.encode_response(ev, {"indices": sol})
        self.assertEqual(encoded[0], 1 + len(sol))
        self.assertEqual(encoded[1], 0)

        # 2) At-least sum (Ritual / Machina Fortress): goal=8, pool=[3, 4, 4]
        buf_al = (
            _u8(23) + _u8(1) + _u8(0) + _u32(8) + _u8(1) + _u8(1)
            + _u8(0)
            + _u8(3)
            + _card_info(2001, 0, 2, 0) + _u32(3)
            + _card_info(2002, 0, 2, 1) + _u32(4)
            + _card_info(2003, 0, 2, 2) + _u32(4)
        )
        ev_al = next(protocol.parse(buf_al))
        self.assertTrue(ev_al["at_least"])
        # Overshoot [0, 1, 2] (3+4+4=11, 11-3=8 >= 8) MUST be rejected!
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_al, {"indices": [0, 1, 2]})
        # Minimal [1, 2] (4+4=8, 8-4=4 < 8) is valid!
        self.assertEqual(protocol.encode_response(ev_al, {"indices": [1, 2]}), bytes([2, 1, 2]))
        sol_al = sdk.solve_sum(ev_al)
        self.assertEqual(sol_al, [1, 2])
        protocol.encode_response(ev_al, {"indices": sol_al})

        # 3) Bit-31 large value (e.g., ATK 1000 = 0x800003e8)
        self.assertEqual(protocol.sum_values(0x800003E8), [1000])

    def test_select_place_emz_cross_lock_and_cancel(self):
        # Allow EMZs (bits 5, 6 for player 0 and bits 21, 22 for player 1) + MZONE 0 (bit 0)
        allow = (1 << 0) | (1 << 5) | (1 << 6) | (1 << 21) | (1 << 22)
        mask = (~allow) & 0xFFFFFFFF
        buf = _u8(18) + _u8(0) + _u8(2) + _u32(mask)
        ev = next(protocol.parse(buf))
        # EMZ cross-lock: (0, MZONE, 5) <-> (1, MZONE, 6) MUST be rejected in both orders
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"zones": [[0, 4, 5], [1, 4, 6]]})
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"zones": [[1, 4, 6], [0, 4, 5]]})
        # Compatible pair works
        self.assertEqual(
            protocol.encode_response(ev, {"zones": [[0, 4, 5], [0, 4, 0]]}),
            bytes([0, 4, 5, 0, 4, 0]),
        )
        # SDK solver respects EMZ cross-lock
        zones_sol = sdk.solve_zones(ev, prefer=[[0, 4, 5], [1, 4, 6], [0, 4, 0]])
        self.assertEqual(zones_sol, [[0, 4, 5], [0, 4, 0]])
        protocol.encode_response(ev, {"zones": zones_sol})

        # count=0 allows cancel -> bytes([player, 0, 0])
        buf_c0 = _u8(18) + _u8(1) + _u8(0) + _u32(mask)
        ev_c0 = next(protocol.parse(buf_c0))
        self.assertEqual(protocol.encode_response(ev_c0, {"cancel": True}), bytes([1, 0, 0]))
        with self.assertRaises(ValueError):
            protocol.encode_response(ev, {"cancel": True})  # count=2 not cancelable

    def test_select_unselect_counter_sort_announce(self):
        # select_unselect_card
        buf_u = (
            _u8(26) + _u8(0) + _u8(1) + _u8(0) + _u8(1) + _u8(2)
            + _u8(2) + _card_info(10, 0, 4, 0, 1) + _card_info(20, 0, 4, 1, 1)
            + _u8(1) + _card_info(30, 0, 4, 2, 1)
        )
        ev_u = next(protocol.parse(buf_u))
        self.assertEqual(protocol.encode_response(ev_u, {"index": 2}), bytes([1, 2]))
        self.assertEqual(protocol.encode_response(ev_u, {"finish": True}), -1)
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_u, {"cancel": True})

        # select_counter
        buf_cnt = (
            _u8(22) + _u8(0) + _u16(0x1) + _u16(3) + _u8(2)
            + _card_info(10, 0, 4, 0) + _u16(2)
            + _card_info(20, 0, 8, 0) + _u16(2)
        )
        ev_cnt = next(protocol.parse(buf_cnt))
        self.assertEqual(protocol.encode_response(ev_cnt, {"counts": [2, 1]}), pack("<2H", 2, 1))
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_cnt, {"counts": [3, 0]})

        # sort_card
        buf_sort = _u8(25) + _u8(0) + _u8(3) + _card_info(1, 0, 1, 0) + _card_info(2, 0, 1, 1) + _card_info(3, 0, 1, 2)
        ev_sort = next(protocol.parse(buf_sort))
        self.assertEqual(protocol.encode_response(ev_sort, {"auto": True}), b"\xff")
        self.assertEqual(protocol.encode_response(ev_sort, {"order": [2, 0, 1]}), bytes([2, 0, 1]))
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_sort, {"order": [0, 0, 1]})

        # announce_race & announce_attrib
        buf_race = _u8(140) + _u8(0) + _u8(2) + _u32(0x7)  # Warrior|Spellcaster|Fairy
        ev_race = next(protocol.parse(buf_race))
        self.assertEqual(protocol.encode_response(ev_race, {"bits": [0x1, 0x4]}), 0x5)
        self.assertEqual(protocol.encode_response(ev_race, {"mask": 0x6}), 0x6)
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_race, {"mask": 0x1})  # only 1 bit

        # announce_card
        fake_cards = {
            89631139: {"code": 89631139, "alias": 0, "rule_code": 0, "type": 0x11, "setcode": (0xDD,), "race": 0x2000, "attribute": 0x10},
            89631140: {"code": 89631140, "alias": 89631139, "rule_code": 0, "type": 0x11, "setcode": (0xDD,), "race": 0x2000, "attribute": 0x10},  # alt-art alias
            99999999: {"code": 99999999, "alias": 0, "rule_code": 0, "type": 0x4011, "setcode": (), "race": 0x2000, "attribute": 0x10},  # token
            78734254: {"code": 78734254, "alias": 0, "rule_code": 17955766, "type": 0x21, "setcode": (), "race": 0x40, "attribute": 0x2},  # double name exempt!
            76812113: {"code": 76812113, "alias": 0, "rule_code": 76812113, "type": 0x21, "setcode": (), "race": 0x200, "attribute": 0x8},  # non-exempt rule_code
        }
        # Program: 1 (TRUE -> all declarable cards)
        buf_ac = _u8(142) + _u8(0) + _u8(1) + _u32(1)
        ev_ac = next(protocol.parse(buf_ac, fake_cards))
        self.assertEqual(ev_ac["declarable_codes"], [78734254, 89631139])
        self.assertEqual(protocol.encode_response(ev_ac, {"code": 89631139}, fake_cards), 89631139)
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_ac, {"code": 89631140}, fake_cards)
        with self.assertRaises(ValueError):
            protocol.encode_response(ev_ac, {"code": 99999999}, fake_cards)


class TestPrivacyAndChainTracking(unittest.TestCase):
    def test_sanitize_prompt_hides_opponent_facedown_keeps_faceup(self):
        # Player 0 targets among:
        # [0] opponent set S/T (controller=1, SZONE=8, pos=POS_FACEDOWN_DEFENSE=8) -> MUST be 0
        # [1] opponent face-up monster (controller=1, MZONE=4, pos=POS_FACEUP_ATTACK=1) -> KEEP code
        # [2] opponent hand card (controller=1, HAND=2, pos=POS_FACEDOWN_ATTACK=2) -> MUST be 0
        # [3] opponent GY card (controller=1, GRAVE=16, pos=POS_FACEUP=5) -> KEEP code
        # [4] opponent face-down banished (controller=1, REMOVED=32, pos=POS_FACEDOWN=8) -> MUST be 0
        # [5] own set S/T (controller=0, SZONE=8, pos=POS_FACEDOWN_DEFENSE=8) -> KEEP code
        buf = (
            _u8(15) + _u8(0) + _u8(0) + _u8(1) + _u8(1) + _u8(6)
            + _card_info(44095762, 1, protocol.LOCATION_SZONE, 0, protocol.POS_FACEDOWN_DEFENSE)
            + _card_info(89631139, 1, protocol.LOCATION_MZONE, 0, protocol.POS_FACEUP_ATTACK)
            + _card_info(14558127, 1, protocol.LOCATION_HAND, 0, protocol.POS_FACEDOWN_ATTACK)
            + _card_info(5318639, 1, protocol.LOCATION_GRAVE, 0, protocol.POS_FACEUP)
            + _card_info(10045474, 1, protocol.LOCATION_REMOVED, 0, protocol.POS_FACEDOWN_DEFENSE)
            + _card_info(40605147, 0, protocol.LOCATION_SZONE, 0, protocol.POS_FACEDOWN_DEFENSE)
        )
        ev = next(protocol.parse(buf))
        san = protocol.sanitize_prompt(ev, viewer=0)
        codes = [c["code"] for c in san["pool"]]
        self.assertEqual(codes, [0, 89631139, 0, 5318639, 0, 40605147])

    def test_tracker_hints_chain_targets_and_event_privacy(self):
        tracker = protocol.DuelTracker(cards={5318639: {"name": "旋风"}})
        # Turn 1, Main 1
        tracker.apply({"msg": "new_turn", "player": 0})
        tracker.apply({"msg": "new_phase", "phase": 4, "phase_name": "main1"})
        # Player 1 draws 2 unrevealed cards + 1 revealed card
        tracker.apply({"msg": "draw", "player": 1, "codes": [14558127, 44095762, 89631139], "revealed": [False, False, True]})
        # Player 1 sets a trap
        tracker.apply({"msg": "set", "code": 44095762, "controller": 1, "location": 8, "sequence": 0, "position": 8})
        # Player 0 activates MST (Link 1) targeting Player 1's set S/T
        tracker.apply({
            "msg": "chaining",
            "code": 5318639,
            "handler_controller": 0,
            "handler_location": 8,
            "handler_sequence": 0,
            "handler_position": 1,
            "controller": 0,
            "location": 8,
            "sequence": 0,
            "description": 0,
            "link": 1,
        })
        tracker.apply({"msg": "become_target", "cards": [{"controller": 1, "location": 8, "sequence": 0, "position": 8}]})
        # Private HINT_SELECTMSG for player 0 ONLY
        tracker.apply({"msg": "hint", "hint_type": protocol.HINT_SELECTMSG, "player": 0, "value": 502})

        # Build request for Player 1 (select_chain)
        prompt_p1 = {"msg": "select_chain", "player": 1, "forced": False, "options": [{"kind": "pass"}]}
        req1 = tracker.build_request(prompt_p1, {"viewer": 1, "players": [{}, {}]}, step=1)
        # Player 1 MUST NOT see Player 0's private select_hint!
        self.assertIsNone(req1["select_hint"])
        self.assertIsNone(req1["last_hint"])
        # Player 1 sees Chain Link 1 + its target!
        self.assertEqual(len(req1["current_chain"]), 1)
        self.assertEqual(req1["current_chain"][0]["code"], 5318639)
        self.assertEqual(req1["current_chain"][0]["targets"], [{"controller": 1, "location": 8, "sequence": 0, "position": 8}])
        # Player 1 sees its own drawn codes in recent_events
        draw_ev1 = next(e for e in req1["recent_events"] if e["msg"] == "draw")
        self.assertEqual(draw_ev1["codes"], [14558127, 44095762, 89631139])

        # Build request for Player 0 (select_card)
        prompt_p0 = {"msg": "select_card", "player": 0, "cancelable": False, "min": 1, "max": 1, "pool": []}
        req0 = tracker.build_request(prompt_p0, {"viewer": 0, "players": [{}, {}]}, step=2)
        # Player 0 DOES receive select_hint=502, and it clears after consumption!
        self.assertEqual(req0["select_hint"], 502)
        req0_next = tracker.build_request(prompt_p0, {"viewer": 0, "players": [{}, {}]}, step=3)
        self.assertIsNone(req0_next["select_hint"])
        # Player 0 MUST NOT see Player 1's unrevealed drawn cards or set trap code!
        draw_ev0 = next(e for e in req0["recent_events"] if e["msg"] == "draw")
        self.assertEqual(draw_ev0["codes"], [0, 0, 89631139])
        set_ev0 = next(e for e in req0["recent_events"] if e["msg"] == "set")
        self.assertEqual(set_ev0["code"], 0)
        # Public log MUST NOT leak unrevealed drawn codes or set card codes!
        pub_dump = json.dumps(tracker.public_events)
        self.assertNotIn("14558127", pub_dump)
        self.assertNotIn("44095762", pub_dump)

        # Chain end clears current_chain
        tracker.apply({"msg": "chain_end"})
        self.assertEqual(tracker.current_chain, [])


@unittest.skipUnless(
    sys.platform == "linux" and (Path.home() / ".local/share/cricketarena-mycard/current/libocgcore.so").is_file(),
    "Live ocgcore + Linux sandbox integration tests run inside WSL2 Ubuntu-24.04",
)
class TestLiveJudgeAndSandbox(unittest.TestCase):
    def setUp(self):
        import judge
        import legality
        import native
        self.judge = judge
        self.legality = legality
        self.native = native
        self.starter_deck = YGO_DIR / "starter" / "deck.ydk"
        self.starter_bot = YGO_DIR / "starter" / "bot"

    def test_starter_deck_legal_under_2026_10(self):
        res = self.legality.validate_deck(self.starter_deck, enforce_banlist=True)
        self.assertTrue(res["valid"], f"Starter deck failed !2026.10 legality: {res['errors']}")
        self.assertEqual(res["banlist"], "!2026.10")
        self.assertEqual(len(res["main"]), 40)
        self.assertEqual(len(res["extra"]), 10)

    def test_sandbox_full_duel_and_yrp2_verify(self):
        with tempfile.TemporaryDirectory(prefix="ygo_proto_full_") as tmp:
            out = Path(tmp) / "match"
            res = self.judge.run_duel(
                self.starter_deck,
                self.starter_bot,
                self.starter_deck,
                self.starter_bot,
                out,
                seed=42,
                sandbox=True,
            )
            self.assertEqual(res["status"], "finished")
            self.assertIn(res["winner"], (1, 2))
            self.assertTrue(res["replay_verified"])
            self.assertIsNone(res["fault"])
            self.assertTrue((out / "replay.yrp").is_file())
            self.assertTrue((out / "public_log.json").is_file())
            self.assertTrue((out / "decisions.jsonl").is_file())
            self.assertTrue((out / "seat1.ydk").is_file())
            self.assertTrue((out / "seat2.ydk").is_file())

            # Verify both .yrp and legacy .yrp2 extensions pass verify_yrp / verify_yrp2
            legacy_copy = out / "legacy_copy.yrp2"
            legacy_copy.write_bytes((out / "replay.yrp").read_bytes())
            ver_yrp = self.native.verify_yrp(out / "replay.yrp")
            ver_yrp2 = self.native.verify_yrp2(legacy_copy)
            self.assertEqual(ver_yrp["winner"], res["winner"])
            self.assertEqual(ver_yrp2["winner"], res["winner"])

            # Check public_log contains no unrevealed draw codes
            pub = json.loads((out / "public_log.json").read_text(encoding="utf-8"))
            for item in pub["events"]:
                ev = item["event"]
                if ev["msg"] == "draw":
                    for code, rev in zip(ev["codes"], ev.get("revealed", [])):
                        if not rev:
                            self.assertEqual(code, 0)
                elif ev["msg"] == "set":
                    self.assertEqual(ev["code"], 0)

            # Different seed must shuffle into a distinct game; same seed must be deterministic
            res_same = self.judge.run_duel(
                self.starter_deck,
                self.starter_bot,
                self.starter_deck,
                self.starter_bot,
                Path(tmp) / "match_same",
                seed=42,
                sandbox=True,
            )
            res_other = self.judge.run_duel(
                self.starter_deck,
                self.starter_bot,
                self.starter_deck,
                self.starter_bot,
                Path(tmp) / "match_other",
                seed=1,
                sandbox=True,
            )
            self.assertEqual((res["winner"], res["turns"], res["steps"], res["lp"]),
                             (res_same["winner"], res_same["turns"], res_same["steps"], res_same["lp"]))
            self.assertNotEqual((res["winner"], res["turns"], res["steps"], res["lp"]),
                                (res_other["winner"], res_other["turns"], res_other["steps"], res_other["lp"]))

    def test_sandbox_standalone_script_bots(self):
        with tempfile.TemporaryDirectory(prefix="ygo_proto_scripts_") as tmp:
            out1 = Path(tmp) / "match_battle_first"
            res1 = self.judge.run_duel(
                self.starter_deck,
                YGO_DIR / "bots" / "battle.py",
                self.starter_deck,
                YGO_DIR / "bots" / "first.py",
                out1,
                seed=7,
                sandbox=True,
            )
            self.assertEqual(res1["status"], "finished")
            self.assertIn(res1["winner"], (1, 2))
            self.assertTrue(res1["replay_verified"])

            out2 = Path(tmp) / "match_uniform"
            res2 = self.judge.run_duel(
                self.starter_deck,
                YGO_DIR / "bots" / "uniform.py",
                self.starter_deck,
                YGO_DIR / "bots" / "battle.py",
                out2,
                seed=11,
                sandbox=True,
            )
            self.assertEqual(res2["status"], "finished")
            self.assertIn(res2["winner"], (1, 2))
            self.assertTrue(res2["replay_verified"])

    def test_msg_retry_forfeit_adjudication(self):
        # Monkeypatch protocol.encode_response to return an out-of-range raw response on step 1
        # so ocgcore itself emits MSG_RETRY and judge.py adjudicates forfeit:engine_retry!
        orig_encode = protocol.encode_response

        def _force_bad_raw(prompt, reply, cards=None):
            return 0x7FFF  # illegal idlecmd type -> triggers ocgcore MSG_RETRY

        with tempfile.TemporaryDirectory(prefix="ygo_proto_retry_") as tmp:
            protocol.encode_response = _force_bad_raw
            try:
                res = self.judge.run_duel(
                    self.starter_deck,
                    self.starter_bot,
                    self.starter_deck,
                    self.starter_bot,
                    Path(tmp) / "out_retry",
                    seed=42,
                    sandbox=False,
                )
            finally:
                protocol.encode_response = orig_encode
            self.assertEqual(res["status"], "finished")
            self.assertEqual(res["winner"], 2)
            self.assertEqual(res["win_reason"], "forfeit:engine_retry")
            self.assertEqual(res["fault"]["seat"], 1)

    def test_sandbox_forfeit_illegal_crash_timeout(self):
        with tempfile.TemporaryDirectory(prefix="ygo_proto_faults_") as tmp:
            tpath = Path(tmp)

            # (a) Illegal action bot
            bad_bot = tpath / "bad_bot.py"
            bad_bot.write_text(
                "import json, sys\nfor line in sys.stdin:\n    print(json.dumps({'action': {'index': 99999}}), flush=True)\n",
                encoding="utf-8",
            )
            res_bad = self.judge.run_duel(
                self.starter_deck, bad_bot, self.starter_deck, self.starter_bot, tpath / "out_bad", seed=42, sandbox=True
            )
            self.assertEqual(res_bad["status"], "finished")
            self.assertEqual(res_bad["winner"], 2)
            self.assertEqual(res_bad["win_reason"], "forfeit:illegal_action")
            self.assertEqual(res_bad["fault"]["seat"], 1)

            # (b) Crashing bot
            crash_bot = tpath / "crash_bot.py"
            crash_bot.write_text("import sys\nsys.exit(2)\n", encoding="utf-8")
            res_crash = self.judge.run_duel(
                self.starter_deck, crash_bot, self.starter_deck, self.starter_bot, tpath / "out_crash", seed=42, sandbox=True
            )
            self.assertEqual(res_crash["status"], "finished")
            self.assertEqual(res_crash["winner"], 2)
            self.assertEqual(res_crash["win_reason"], "forfeit:crash_or_eof")
            self.assertEqual(res_crash["fault"]["seat"], 1)

            # (c) Sleeping / timeout bot
            sleep_bot = tpath / "sleep_bot.py"
            sleep_bot.write_text(
                "import sys, time\nfor line in sys.stdin:\n    time.sleep(5)\n",
                encoding="utf-8",
            )
            res_sleep = self.judge.run_duel(
                self.starter_deck,
                sleep_bot,
                self.starter_deck,
                self.starter_bot,
                tpath / "out_sleep",
                seed=42,
                sandbox=True,
                step_timeout=0.8,
            )
            self.assertEqual(res_sleep["status"], "finished")
            self.assertEqual(res_sleep["winner"], 2)
            self.assertEqual(res_sleep["win_reason"], "forfeit:timeout")
            self.assertEqual(res_sleep["fault"]["seat"], 1)

    def test_live_mst_targeting_opponent_set_trap_privacy(self):
        # Fixed hands (no_shuffle=True):
        # Seat 1 (player 0): Mirror Force (44095762) + 39 Normal Monsters (Blue-Eyes 89631139) -> sets Mirror Force T1, ends turn
        # Seat 2 (player 1): MST (5318639) + 39 Blue-Eyes -> T2 activates MST targeting Seat 1's face-down Mirror Force!
        cards = self.native.load_cards()
        deck0 = ([44095762] + [89631139] * 39, [])
        deck1 = ([5318639] + [89631139] * 39, [])
        tracker = protocol.DuelTracker(cards=cards)

        saw_select_card_on_opp_set = False
        saw_chain_and_hint = False
        step = 0

        with self.native.Duel(cards, 1, [deck0, deck1], no_shuffle=True) as game:
            while data := game.process():
                for ev in protocol.parse(data, cards):
                    msg = ev["msg"]
                    if msg not in protocol.PROMPT_MESSAGES:
                        tracker.apply(ev)
                        continue
                    step += 1
                    player = ev["player"]
                    zones = game.view(player)
                    req = tracker.build_request(ev, zones, step)

                    if player == 0 and msg == "select_idlecmd":
                        # Set Mirror Force on T1, then end turn
                        set_idx = next((i for i, o in enumerate(ev["options"]) if o["kind"] == "spell_set"), None)
                        end_idx = next(i for i, o in enumerate(ev["options"]) if o["kind"] == "end")
                        reply = {"index": set_idx if set_idx is not None else end_idx}
                    elif player == 1 and msg == "select_idlecmd":
                        # Activate MST on T2
                        act_idx = next((i for i, o in enumerate(ev["options"]) if o["kind"] == "activate" and o["code"] == 5318639), None)
                        if act_idx is not None:
                            reply = {"index": act_idx}
                        else:
                            reply = {"index": next(i for i, o in enumerate(ev["options"]) if o["kind"] == "end")}
                    elif player == 1 and msg == "select_card":
                        # MST target selection! Verify opponent's set Mirror Force (44095762) is MASKED to 0!
                        opp_pool = [c for c in req["prompt"]["pool"] if c["controller"] == 0]
                        self.assertTrue(opp_pool, "Expected opponent's set card in MST target pool")
                        for c in opp_pool:
                            self.assertEqual(c["code"], 0, f"Opponent set card leaked in prompt: {c}")
                        # Verify zones ALSO hides Mirror Force (44095762)
                        opp_spells = [s for s in zones["players"][0]["spells"] if s]
                        self.assertEqual(len(opp_spells), 1)
                        self.assertEqual(opp_spells[0]["code"], 0, f"Opponent set card leaked in view(): {opp_spells[0]}")
                        # Verify tactical context: select_hint and current_chain populated!
                        self.assertIsNotNone(req["select_hint"], "Expected HINT_SELECTMSG on MST target selection")
                        self.assertTrue(req["current_chain"], "Expected MST Link 1 in current_chain")
                        self.assertEqual(req["current_chain"][0]["code"], 5318639)
                        # Verify recent_events & public_events never leaked 44095762!
                        self.assertNotIn("44095762", json.dumps(req["recent_events"]))
                        self.assertNotIn("44095762", json.dumps(tracker.public_events))
                        saw_select_card_on_opp_set = True
                        saw_chain_and_hint = True
                        reply = {"indices": [0]}
                    else:
                        reply = sdk.Prompt(req).default_reply()

                    game.respond(protocol.encode_response(ev, reply, cards=cards))
                    if saw_select_card_on_opp_set and step > 6:
                        break
                if saw_select_card_on_opp_set and step > 6:
                    break

        self.assertTrue(saw_select_card_on_opp_set, "Did not reach MST targeting opponent set trap")
        self.assertTrue(saw_chain_and_hint)

    def test_per_turn_seat_step_limit_forfeits_looping_bot(self):
        # Fixed hand where Seat 1 has ROTA (32807846) + Lv4 Warriors (55010259) — wait, ROTA is not cancelable!
        # Even simpler: with max_turn_steps_per_seat=3, Seat 1 making >3 legal decisions in Turn 1
        # (e.g. starter combo activating Gadget -> Gear Gigant X in Turn 1) triggers forfeit:step_limit on Seat 1
        # and awards the win to Seat 2 instead of returning an unattributed winner=None draw!
        with tempfile.TemporaryDirectory(prefix="ygo_proto_turn_loop_") as tmp:
            out = Path(tmp) / "out_loop"
            res = self.judge.run_duel(
                self.starter_deck,
                self.starter_bot,
                self.starter_deck,
                self.starter_bot,
                out,
                seed=42,
                sandbox=True,
                max_turn_steps_per_seat=2,
            )
            self.assertEqual(res["status"], "finished")
            self.assertIn(res["winner"], (1, 2))
            self.assertEqual(res["win_reason"], "forfeit:step_limit")
            self.assertIsNotNone(res["fault"])
            stalling_seat = res["fault"]["seat"]
            self.assertEqual(res["winner"], 3 - stalling_seat)
            self.assertEqual(res["fault"]["kind"], "step_limit")

    def test_practice_stderr_diagnostics_and_public_log_sanitization(self):
        with tempfile.TemporaryDirectory(prefix="ygo_proto_diag_") as tmp:
            tpath = Path(tmp)
            noisy_crash_bot = tpath / "noisy_crash.py"
            noisy_crash_bot.write_text(
                "import sys\n"
                "sys.stderr.write('SECRET_TRACE_HEADER\\n' + ('X' * 6000) + '\\n')\n"
                "sys.stderr.flush()\n"
                "raise RuntimeError('SECRET_HAND_CODE_89631139')\n",
                encoding="utf-8",
            )
            # 1) Practice mode (diagnostic_seat=1): captures truncated <=4KiB stderr + Traceback in diagnostics.json,
            #    while public_log.json NEVER contains stderr, raw_reply, or exception detail!
            out_prac = tpath / "prac"
            res_prac = self.judge.run_duel(
                self.starter_deck,
                noisy_crash_bot,
                self.starter_deck,
                self.starter_bot,
                out_prac,
                seed=42,
                sandbox=True,
                diagnostic_seat=1,
                stderr_limit=4096,
            )
            self.assertEqual(res_prac["status"], "finished")
            self.assertEqual(res_prac["winner"], 2)
            self.assertEqual(res_prac["win_reason"], "forfeit:crash_or_eof")
            self.assertTrue((out_prac / "diagnostics.json").is_file())
            diag = json.loads((out_prac / "diagnostics.json").read_text(encoding="utf-8"))
            self.assertTrue(diag["forfeited"])
            self.assertEqual(diag["seat"], 1)
            self.assertIn("SECRET_TRACE_HEADER", diag["stderr"])
            self.assertIn("...[stderr truncated]", diag["stderr"])
            self.assertLessEqual(len(diag["stderr"].encode("utf-8")), 4096)

            pub_prac_raw = (out_prac / "public_log.json").read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TRACE_HEADER", pub_prac_raw)
            self.assertNotIn("SECRET_HAND_CODE_89631139", pub_prac_raw)
            pub_prac = json.loads(pub_prac_raw)
            self.assertEqual(set(pub_prac["fault"].keys()), {"seat", "kind", "prompt_msg"})

            # 2) Formal match mode (diagnostic_seat=None): no diagnostics.json written and stderr suppressed
            out_formal = tpath / "formal"
            res_formal = self.judge.run_duel(
                self.starter_deck,
                noisy_crash_bot,
                self.starter_deck,
                self.starter_bot,
                out_formal,
                seed=42,
                sandbox=True,
            )
            self.assertEqual(res_formal["winner"], 2)
            self.assertFalse((out_formal / "diagnostics.json").exists())
            self.assertNotIn("diagnostics", res_formal)
            pub_formal_raw = (out_formal / "public_log.json").read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TRACE_HEADER", pub_formal_raw)
            self.assertNotIn("SECRET_HAND_CODE_89631139", pub_formal_raw)


class TestOfflineScriptsZipCatalog(unittest.TestCase):
    def test_scripts_zip_offline_lua_lookup(self):
        import cards_tool
        import zipfile

        db_candidate = REPO_ROOT / ".cache/mycard/cards.cdb"
        if not db_candidate.is_file():
            try:
                db_candidate = cards_tool.discover_db_path()
            except FileNotFoundError:
                self.skipTest("cards.cdb not present")

        with tempfile.TemporaryDirectory(prefix="ygo_zip_lua_") as tmp:
            zpath = Path(tmp) / "scripts.zip"
            with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("c65681983.lua", "-- Crossout Designator offline zip test\nfunction c65681983.initial_effect(c) end\n")
            cat = cards_tool.CardCatalog(
                db_path=db_candidate,
                script_dir=Path(tmp) / "nonexistent_dir",
                script_zip=zpath,
                allow_wsl_lua=False,
            )
            fname, lua_src = cat.get_lua(65681983)
            self.assertEqual(fname, "c65681983.lua")
            self.assertIn("Crossout Designator offline zip test", lua_src)
            self.assertEqual(cat.get_lua(99999991), (None, None))


if __name__ == "__main__":
    unittest.main()
