"""Unit and integration tests for ygo/native.py and ygo/legality.py.

Run in WSL2 (full native + legality suite):
    wsl.exe -d Ubuntu-24.04 --exec python3 -m unittest -v ygo/test_engine.py

Run on Windows (cross-platform card DB + legality suite):
    python -m unittest -v ygo/test_engine.py
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import shutil
import struct
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ygo import legality, native  # noqa: E402


HAS_NATIVE = sys.platform == "linux" and (native.MYCARD_ROOT / "libocgcore.so").is_file()
SCRATCH_ROOT = REPO_ROOT / ".arena" / "ygo-mycard-test" / "engine-tests"

# Verified Level 4 Normal Monsters (not on !2026.10 banlist)
VANILLA_2000 = [
    4148264,   # G战队 黑亮
    14575467,  # 僵尸男孩
    18108166,  # 幻壳龙
    24639891,  # 舍利军贯
    43096270,  # 紫翠玉龙
    47226949,  # 骑狮机兽
    47894537,  # 街头眼艺幻术师
    69247929,  # 基因狼人
    74852097,  # 幻之狮鹫
]
VANILLA_1900 = [
    11091375,  # 蓝宝石龙
    14898066,  # 血腥魔兽人
    35052053,  # 甲虫装甲骑士
    37265642,  # 剑角龙
    49881766,  # 恶魔士兵
    69140098,  # 双生精灵
]

MST_CODE = 5318639          # 旋风 (Quick-Play Spell)
MIRROR_FORCE_CODE = 44095762  # 神圣防护罩 -反射镜力- (Normal Trap)
CROSSOUT_CODE = 65681983    # 抹杀之指名者
POT_OF_DESIRES = 35261759   # 强欲而贪欲之壶
BLUE_EYES_CODE = 89631139   # 青眼白龙
BLUE_EYES_ALT = 89631140    # 青眼白龙 (alt art)
MARCH_HARE_CODE = 20938824  # 码丽丝<兵卒>三月兔
HABAKIRI_CODE = 13332685    # 天羽羽斩之巳剑
MITSURUGI_SAJI = 18176525   # 巳剑之尊 佐士 (0x1c3, Lv4 Effect Monster)
LINK_SAMPLE = 146746        # 机关重联 愤怒钩舌 (Link Monster)
SYNCHRO_SAMPLE = 40908371   # 苍眼银龙 (Synchro Monster)
TOKEN_SAMPLE = 176393       # 核成衍生物 (Token)
FORBIDDEN_SCYTHE = 20292186 # 古遗物-死镰 (Forbidden in !2026.10)
SEMI_ASH = 14558127         # 灰流丽 (Semi-Limited in !2026.10)


def _make_legal_main(prefix: list[int] | None = None, size: int = 40) -> list[int]:
    deck = list(prefix or [])
    pool = VANILLA_2000 + VANILLA_1900
    idx = 0
    while len(deck) < size:
        card = pool[idx % len(pool)]
        if deck.count(card) < 3:
            deck.append(card)
        idx += 1
    return deck


def _iter_messages(data: bytes):
    """Minimal self-contained ocgcore message decoder for engine unit tests."""
    n = len(data)
    pos = 0

    def take(sz: int) -> bytes:
        nonlocal pos
        if pos + sz > n:
            raise AssertionError(f"Truncated message at {pos}, need {sz} of {n}")
        chunk = data[pos : pos + sz]
        pos += sz
        return chunk

    def u8() -> int:
        return take(1)[0]

    def u16() -> int:
        return struct.unpack("<H", take(2))[0]

    def u32() -> int:
        return struct.unpack("<I", take(4))[0]

    def read_card(extra: bool = False) -> dict:
        code = u32() & 0x7FFFFFFF
        ctrl, loc, seq = u8(), u8(), u8()
        out = {"code": code, "controller": ctrl, "location": loc, "sequence": seq}
        if extra:
            out["position"] = u8()
        return out

    while pos < n:
        msg = u8()
        if msg == native.MSG_RETRY:
            yield {"msg": msg}
        elif msg == native.MSG_WIN:
            yield {"msg": msg, "player": u8(), "reason": u8()}
        elif msg == native.MSG_HINT:
            yield {"msg": msg, "type": u8(), "player": u8(), "data": u32()}
        elif msg == native.MSG_NEW_TURN:
            yield {"msg": msg, "player": u8()}
        elif msg == native.MSG_NEW_PHASE:
            yield {"msg": msg, "phase": u16()}
        elif msg == native.MSG_SELECT_IDLECMD:
            player = u8()
            summon = [read_card() for _ in range(u8())]
            spsummon = [read_card() for _ in range(u8())]
            reposition = [read_card() for _ in range(u8())]
            mset = [read_card() for _ in range(u8())]
            sset = [read_card() for _ in range(u8())]
            activate = [dict(read_card(), desc=u32()) for _ in range(u8())]
            to_bp, to_ep, can_shuffle = bool(u8()), bool(u8()), bool(u8())
            yield {
                "msg": msg,
                "player": player,
                "summon": summon,
                "spsummon": spsummon,
                "reposition": reposition,
                "mset": mset,
                "sset": sset,
                "activate": activate,
                "to_bp": to_bp,
                "to_ep": to_ep,
                "can_shuffle": can_shuffle,
            }
        elif msg == native.MSG_SELECT_BATTLECMD:
            player = u8()
            activate = [dict(read_card(), desc=u32()) for _ in range(u8())]
            attack = [dict(read_card(), direct=bool(u8())) for _ in range(u8())]
            to_m2, to_ep = bool(u8()), bool(u8())
            yield {
                "msg": msg,
                "player": player,
                "activate": activate,
                "attack": attack,
                "to_m2": to_m2,
                "to_ep": to_ep,
            }
        elif msg == native.MSG_SELECT_CHAIN:
            player = u8()
            cnt = u8()
            spe_count = u8()
            take(8)  # hint_timing[0], hint_timing[1]
            chains = []
            for _ in range(cnt):
                flag, forced = u8(), bool(u8())
                card = read_card(extra=True)
                desc = u32()
                chains.append(dict(card, flag=flag, forced=forced, desc=desc))
            yield {"msg": msg, "player": player, "chains": chains, "spe_count": spe_count}
        elif msg == native.MSG_SELECT_CARD:
            player = u8()
            cancelable = bool(u8())
            lo, hi = u8(), u8()
            pool = [read_card(extra=True) for _ in range(u8())]
            yield {
                "msg": msg,
                "player": player,
                "cancelable": cancelable,
                "min": lo,
                "max": hi,
                "pool": pool,
            }
        elif msg == native.MSG_SELECT_PLACE or msg == native.MSG_SELECT_DISFIELD:
            player = u8()
            count = u8()
            mask = u32()
            yield {"msg": msg, "player": player, "count": count, "mask": mask}
        elif msg == native.MSG_SELECT_POSITION:
            player = u8()
            code = u32()
            mask = u8()
            yield {"msg": msg, "player": player, "code": code, "mask": mask}
        elif msg == native.MSG_SELECT_EFFECTYN:
            player = u8()
            card = read_card(extra=True)
            desc = u32()
            yield {"msg": msg, "player": player, "card": card, "desc": desc}
        elif msg == native.MSG_SELECT_YESNO:
            player = u8()
            desc = u32()
            yield {"msg": msg, "player": player, "desc": desc}
        elif msg == native.MSG_SELECT_OPTION:
            player = u8()
            options = [u32() for _ in range(u8())]
            yield {"msg": msg, "player": player, "options": options}
        elif msg == native.MSG_ANNOUNCE_CARD:
            player = u8()
            opcodes = [u32() for _ in range(u8())]
            yield {"msg": msg, "player": player, "opcodes": opcodes}
        elif msg == native.MSG_DRAW:
            player = u8()
            codes = [u32() & 0x7FFFFFFF for _ in range(u8())]
            yield {"msg": msg, "player": player, "codes": codes}
        elif msg == native.MSG_MOVE:
            code = u32()
            prev_loc = u32()
            curr_loc = u32()
            reason = u32()
            yield {"msg": msg, "code": code, "prev": prev_loc, "curr": curr_loc, "reason": reason}
        elif msg == native.MSG_PAY_LPCOST or msg == native.MSG_DAMAGE or msg == native.MSG_RECOVER:
            yield {"msg": msg, "player": u8(), "amount": u32()}
        elif msg in native._FIXED_MSG_SIZES:
            take(native._FIXED_MSG_SIZES[msg])
            yield {"msg": msg}
        elif msg in (native.MSG_CONFIRM_DECKTOP, native.MSG_CONFIRM_EXTRATOP):
            u8()
            take(u8() * 7)
            yield {"msg": msg}
        elif msg == native.MSG_CONFIRM_CARDS:
            take(2)
            take(u8() * 7)
            yield {"msg": msg}
        elif msg in (native.MSG_SHUFFLE_HAND, native.MSG_SHUFFLE_EXTRA):
            u8()
            take(u8() * 4)
            yield {"msg": msg}
        elif msg == native.MSG_SHUFFLE_SET_CARD:
            u8()
            take(u8() * 8)
            yield {"msg": msg}
        elif msg in (native.MSG_CARD_SELECTED, native.MSG_RANDOM_SELECTED):
            u8()
            take(u8() * 4)
            yield {"msg": msg}
        elif msg == native.MSG_BECOME_TARGET:
            take(u8() * 4)
            yield {"msg": msg}
        elif msg in (native.MSG_TOSS_COIN, native.MSG_TOSS_DICE):
            u8()
            take(u8())
            yield {"msg": msg}
        else:
            raise AssertionError(f"Unhandled message {msg} in test decoder")


def _first_open_place(player: int, mask: int, count: int) -> bytes:
    """Pick the first valid open zone(s) for MSG_SELECT_PLACE."""
    chosen: list[int] = []
    for bit in range(32):
        if bit % 16 == 7:
            continue
        if not (mask & (1 << bit)):
            chosen.append(bit)
            if len(chosen) == max(1, count):
                break
    out = bytearray()
    for bit in chosen:
        p = player ^ (bit // 16)
        loc = native.LOCATION_SZONE if (bit & 8) else native.LOCATION_MZONE
        seq = bit % 8
        out.extend((p, loc, seq))
    return bytes(out)


class TestCardDatabaseAndLegality(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cards = native.load_cards()
        cls.lf_name, cls.lflist = legality.load_lflist()

    def test_card_data_struct_size_is_80(self) -> None:
        self.assertEqual(ctypes.sizeof(native.CardData), 80)

    def test_load_cards_count_and_fields(self) -> None:
        self.assertEqual(len(self.cards), 15250)

        # Standard card vs alt-art (is_alternative offset < 20)
        be = self.cards[BLUE_EYES_CODE]
        be_alt = self.cards[BLUE_EYES_ALT]
        self.assertEqual(be["alias"], 0)
        self.assertEqual(be["rule_code"], 0)
        self.assertEqual(be_alt["alias"], BLUE_EYES_CODE)
        self.assertEqual(be_alt["rule_code"], 0)
        self.assertEqual(len(be["strings"]), 16)
        self.assertTrue(be["name"])

        # Harpie Lady rule_code normalization (data_manager.cpp lines 68-71)
        harpie = self.cards[76812113]
        harpie2 = self.cards[27927359]
        cyber_harpie = self.cards[80316585]
        self.assertEqual(harpie["rule_code"], 0)
        self.assertEqual(harpie2["rule_code"], 76812113)
        self.assertEqual(harpie2["alias"], 0)
        self.assertEqual(cyber_harpie["rule_code"], 76812113)
        self.assertEqual(cyber_harpie["alias"], 0)

        # Special-case 5405695 (data_manager.cpp lines 64-67)
        bls_normal = self.cards[5405695]
        self.assertEqual(bls_normal["rule_code"], 5405694)
        self.assertEqual(bls_normal["alias"], 0)

        # Second-pass rule_code propagation onto alt-art (data_manager.cpp lines 89-97)
        alt_rule = self.cards[6218705]
        self.assertEqual(alt_rule["alias"], 6218704)
        self.assertEqual(alt_rule["rule_code"], 13331639)

        # Extra setcode override (data_manager.cpp lines 26-29, 98-107)
        expected_extra_sc = (0x8F, 0x54, 0x59, 0x82, 0x13A)
        self.assertEqual(self.cards[8512558]["setcode"], expected_extra_sc)
        self.assertEqual(self.cards[55088578]["setcode"], expected_extra_sc)

        # Link monster: defense == 0, link_marker != 0
        link_card = self.cards[LINK_SAMPLE]
        self.assertTrue(link_card["type"] & native.TYPE_LINK)
        self.assertEqual(link_card["defense"], 0)
        self.assertNotEqual(link_card["link_marker"], 0)

        # Pendulum monster: lscale, rscale, masked level
        pend_card = self.cards[41546]  # DD 魔导贤者 托马斯
        self.assertTrue(pend_card["type"] & native.TYPE_PENDULUM)
        self.assertEqual(pend_card["level"], 8)
        self.assertEqual(pend_card["lscale"], 6)
        self.assertEqual(pend_card["rscale"], 6)

    def test_seed_sequence_deterministic(self) -> None:
        s1 = native.seed_sequence_from_int(42)
        s2 = native.seed_sequence_from_int(42)
        s3 = native.seed_sequence_from_int(43)
        self.assertEqual(len(s1), 8)
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)
        self.assertEqual(native.seed_sequence_from_int(s1), s1)

    def test_lflist_and_ydk_parsing(self) -> None:
        self.assertEqual(self.lf_name, "!2026.10")
        self.assertEqual(self.lflist[FORBIDDEN_SCYTHE], 0)
        self.assertEqual(self.lflist[CROSSOUT_CODE], 1)
        self.assertEqual(self.lflist[SEMI_ASH], 2)

        ydk_text = "#created by test\n#main\n89631139\n05318639\n#extra\n02978414\n!side\n14558127\n"
        parsed = legality.parse_ydk(ydk_text)
        self.assertEqual(parsed["main"], [89631139, 5318639])
        self.assertEqual(parsed["extra"], [2978414])
        self.assertEqual(parsed["side"], [14558127])

        with self.assertRaises(ValueError):
            legality.parse_ydk("#main\nnot_a_number\n")

    def test_validate_deck_rules(self) -> None:
        # 1) Valid 40-main + 2-extra + 2-side deck under !2026.10
        valid_deck = {
            "main": _make_legal_main([CROSSOUT_CODE, SEMI_ASH, SEMI_ASH], size=40),
            "extra": [LINK_SAMPLE, SYNCHRO_SAMPLE],
            "side": [MST_CODE, MIRROR_FORCE_CODE],
        }
        res = legality.validate_deck(valid_deck, cards=self.cards, lflist=(self.lf_name, self.lflist))
        self.assertTrue(res["valid"], res["errors"])
        self.assertEqual(res["banlist"], "!2026.10")

        # 2) Deck size violations
        too_small = {"main": _make_legal_main(size=39), "extra": [], "side": []}
        self.assertFalse(legality.validate_deck(too_small, cards=self.cards)["valid"])

        too_large = {"main": _make_legal_main(size=40) + _make_legal_main(size=21), "extra": [], "side": []}
        self.assertFalse(legality.validate_deck(too_large, cards=self.cards)["valid"])

        too_many_extra = {"main": _make_legal_main(size=40), "extra": [LINK_SAMPLE] * 16, "side": []}
        self.assertFalse(legality.validate_deck(too_many_extra, cards=self.cards)["valid"])

        too_many_side = {"main": _make_legal_main(size=40), "extra": [], "side": [MST_CODE] * 16}
        self.assertFalse(legality.validate_deck(too_many_side, cards=self.cards)["valid"])

        # 3) Unknown card ID
        unknown_deck = {"main": _make_legal_main([999999991], size=40), "extra": [], "side": []}
        res_unk = legality.validate_deck(unknown_deck, cards=self.cards)
        self.assertFalse(res_unk["valid"])
        self.assertTrue(any("Unknown card ID" in e for e in res_unk["errors"]))

        # 4) Token rejected
        token_deck = {"main": _make_legal_main([TOKEN_SAMPLE], size=40), "extra": [], "side": []}
        res_tok = legality.validate_deck(token_deck, cards=self.cards)
        self.assertFalse(res_tok["valid"])
        self.assertTrue(any("Token" in e for e in res_tok["errors"]))

        # 5) Main / Extra zone misplacement rejected
        extra_in_main = {"main": _make_legal_main([LINK_SAMPLE], size=40), "extra": [], "side": []}
        res_em = legality.validate_deck(extra_in_main, cards=self.cards)
        self.assertFalse(res_em["valid"])
        self.assertTrue(any("Extra Deck monster" in e for e in res_em["errors"]))

        main_in_extra = {"main": _make_legal_main(size=40), "extra": [MST_CODE], "side": []}
        res_me = legality.validate_deck(main_in_extra, cards=self.cards)
        self.assertFalse(res_me["valid"])
        self.assertTrue(any("Main Deck card" in e for e in res_me["errors"]))

        # 6) >3 copies across alias (Blue-Eyes + alt art) & across rule_code (Harpie Lady + Harpie Lady 2)
        alt_over = {
            "main": _make_legal_main([BLUE_EYES_CODE, BLUE_EYES_CODE, BLUE_EYES_ALT, BLUE_EYES_ALT], size=40),
            "extra": [],
            "side": [],
        }
        res_alt = legality.validate_deck(alt_over, cards=self.cards)
        self.assertFalse(res_alt["valid"])
        self.assertTrue(any("Too many copies" in e for e in res_alt["errors"]))

        rule_over = {
            "main": _make_legal_main([76812113, 76812113, 27927359, 80316585], size=40),
            "extra": [],
            "side": [],
        }
        res_rule = legality.validate_deck(rule_over, cards=self.cards)
        self.assertFalse(res_rule["valid"])
        self.assertTrue(any("76812113" in e and "Too many copies" in e for e in res_rule["errors"]))

        # 7) Banlist violations: Forbidden (0), Limited (1 across alt art), Semi-Limited (2)
        forbid_deck = {"main": _make_legal_main([FORBIDDEN_SCYTHE], size=40), "extra": [], "side": []}
        self.assertFalse(legality.validate_deck(forbid_deck, cards=self.cards, enforce_banlist=True)["valid"])
        self.assertTrue(legality.validate_deck(forbid_deck, cards=self.cards, enforce_banlist=False)["valid"])

        # Crossout Designator (Limited 1): 1x 65681983 + 1x alt-art 65681984 = 2 > 1
        limited_alt = {"main": _make_legal_main([CROSSOUT_CODE, 65681984], size=40), "extra": [], "side": []}
        res_lim = legality.validate_deck(limited_alt, cards=self.cards, enforce_banlist=True)
        self.assertFalse(res_lim["valid"])
        self.assertTrue(any("Limited (1)" in e for e in res_lim["errors"]))
        self.assertTrue(legality.validate_deck(limited_alt, cards=self.cards, enforce_banlist=False)["valid"])

        # Ash Blossom (Semi-Limited 2): 2 in main + 1 in side = 3 > 2
        semi_over = {"main": _make_legal_main([SEMI_ASH, SEMI_ASH], size=40), "extra": [], "side": [SEMI_ASH]}
        res_semi = legality.validate_deck(semi_over, cards=self.cards, enforce_banlist=True)
        self.assertFalse(res_semi["valid"])
        self.assertTrue(any("Semi-Limited (2)" in e for e in res_semi["errors"]))

    def test_legality_standalone_workspace_cli(self) -> None:
        """Verify legality.py runs standalone when copied with rules/{cards.cdb,lflist.conf}."""
        import subprocess

        ws = SCRATCH_ROOT / "engine-standalone-ws"
        if ws.exists():
            shutil.rmtree(ws)
        (ws / "rules").mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(REPO_ROOT / "ygo" / "legality.py", ws / "legality.py")
            db_src = legality.find_mycard_file("cards.cdb")
            lf_src = legality.find_mycard_file("lflist.conf")
            shutil.copy2(db_src, ws / "rules" / "cards.cdb")
            shutil.copy2(lf_src, ws / "rules" / "lflist.conf")

            deck_path = ws / "sample.ydk"
            deck_path.write_text(
                "#main\n" + "\n".join(map(str, _make_legal_main(size=40))) + "\n#extra\n!side\n",
                encoding="utf-8",
            )
            env = {k: v for k, v in os.environ.items() if not k.startswith("CRICKETARENA_")}
            proc = subprocess.run(
                [sys.executable, "-I", str(ws / "legality.py"), str(deck_path), "--json"],
                cwd=str(ws),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
            import json
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["valid"])
            self.assertEqual(payload["banlist"], "!2026.10")
        finally:
            shutil.rmtree(ws, ignore_errors=True)


@unittest.skipUnless(HAS_NATIVE, "Native libocgcore.so tests require WSL2/Linux MyCard snapshot")
class TestNativeEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cards = native.load_cards()
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)

    def test_draw_order_main0_drawn_first(self) -> None:
        hand0 = [4148264, 14575467, 18108166, 24639891, 43096270]
        hand1 = [11091375, 14898066, 35052053, 37265642, 49881766]
        deck0 = _make_legal_main(hand0, size=40)
        deck1 = _make_legal_main(hand1, size=40)

        with native.Duel(self.cards, 7, [(deck0, []), (deck1, [])], no_shuffle=True) as duel:
            # Advance through start_duel draws for both players until Turn 1 Main Phase 1.
            reached_idle = False
            for _ in range(20):
                data = duel.process()
                self.assertTrue(data)
                if any(ev["msg"] == native.MSG_SELECT_IDLECMD for ev in _iter_messages(data)):
                    reached_idle = True
                    break
            self.assertTrue(reached_idle)
            v0 = duel.view(0)
            v1 = duel.view(1)
            # Master Rule 2020: Turn 1 player does NOT draw in Draw Phase (both start with 5).
            p0_hand = [c["code"] for c in v0["players"][0]["hand"]]
            p1_hand = [c["code"] for c in v1["players"][1]["hand"]]
            self.assertEqual(p0_hand, hand0)
            self.assertEqual(p1_hand, hand1)
            self.assertEqual(v0["players"][0]["deck_count"], 35)
            self.assertEqual(v0["players"][1]["deck_count"], 35)
            self.assertEqual(duel.lua_errors, [])

    def test_duel_to_win_privacy_mask_and_yrp2_roundtrip(self) -> None:
        # Player 0 gets 2000 ATK beatsticks + MST + Mirror Force; Player 1 gets monsters + Extra Deck.
        deck0 = _make_legal_main([4148264, MST_CODE, MIRROR_FORCE_CODE, 14575467, 18108166], size=40)
        deck1 = _make_legal_main([11091375, 14898066, 35052053, 37265642, 49881766], size=40)
        extra0 = [LINK_SAMPLE, SYNCHRO_SAMPLE]
        extra1 = [SYNCHRO_SAMPLE, LINK_SAMPLE]

        privacy_checked = False
        winner_info: tuple[int, int] | None = None
        steps = 0
        set_spell_done = False
        set_monster_done = False
        p0_turn = 0

        yrp_path = SCRATCH_ROOT / "engine-beatdown.yrp2"

        with native.Duel(
            self.cards,
            42,
            [(deck0, extra0), (deck1, extra1)],
            no_shuffle=True,
        ) as duel:
            while data := duel.process():
                for ev in _iter_messages(data):
                    msg = ev["msg"]
                    if msg == native.MSG_RETRY:
                        self.fail("Engine returned MSG_RETRY in beatdown test")
                    if msg == native.MSG_NEW_TURN and ev["player"] == 0:
                        p0_turn += 1
                    if msg == native.MSG_WIN:
                        winner_info = (ev["player"], ev["reason"])
                        break
                    if msg == native.MSG_SELECT_IDLECMD:
                        steps += 1
                        p = ev["player"]
                        if p == 0:
                            # Turn 1: Normal Summon a 2000 ATK monster and Set 1 Spell/Trap
                            if ev["summon"] and p0_turn in (1, 2):
                                duel.respond((0 << 16) | 0)  # summon[0]
                            elif ev["sset"] and not set_spell_done:
                                set_spell_done = True
                                duel.respond((0 << 16) | 4)  # sset[0]
                            elif ev["mset"] and p0_turn == 3 and not set_monster_done:
                                set_monster_done = True
                                duel.respond((0 << 16) | 3)  # mset[0]
                            else:
                                # Check strict privacy masking once Player 0 has face-up monster + set S/T + set monster
                                if set_spell_done and set_monster_done and not privacy_checked:
                                    v0 = duel.view(0)
                                    v1 = duel.view(1)
                                    vpub = duel.view(None)

                                    # Opponent hand MUST be masked (code == 0, hidden == True)
                                    self.assertGreater(len(v0["players"][1]["hand"]), 0)
                                    for c in v0["players"][1]["hand"]:
                                        self.assertEqual(c["code"], 0)
                                        self.assertEqual(c["attack"], 0)
                                        self.assertEqual(c["type"], 0)
                                        self.assertTrue(c["hidden"])
                                    for c in v1["players"][0]["hand"]:
                                        self.assertEqual(c["code"], 0)
                                        self.assertTrue(c["hidden"])

                                    # Own hand MUST be visible
                                    self.assertTrue(all(c["code"] > 0 and not c["hidden"] for c in v0["players"][0]["hand"]))
                                    self.assertTrue(all(c["code"] > 0 and not c["hidden"] for c in v1["players"][1]["hand"]))

                                    # Face-down Spell/Trap of Player 0: visible to P0, masked to P1 & spectator
                                    p0_set_spells_self = [c for c in v0["players"][0]["spells"] if c is not None]
                                    p0_set_spells_opp = [c for c in v1["players"][0]["spells"] if c is not None]
                                    p0_set_spells_pub = [c for c in vpub["players"][0]["spells"] if c is not None]
                                    self.assertEqual(len(p0_set_spells_self), 1)
                                    self.assertGreater(p0_set_spells_self[0]["code"], 0)
                                    self.assertFalse(p0_set_spells_self[0]["hidden"])
                                    self.assertEqual(p0_set_spells_opp[0]["code"], 0)
                                    self.assertTrue(p0_set_spells_opp[0]["hidden"])
                                    self.assertEqual(p0_set_spells_pub[0]["code"], 0)
                                    self.assertTrue(p0_set_spells_pub[0]["hidden"])

                                    # Player 0 monsters: face-up visible to P1, face-down masked to P1
                                    p0_m_self = [c for c in v0["players"][0]["monsters"] if c is not None]
                                    p0_m_opp = [c for c in v1["players"][0]["monsters"] if c is not None]
                                    fu_opp = [c for c in p0_m_opp if c["position"] & native.POS_FACEUP]
                                    fd_opp = [c for c in p0_m_opp if c["position"] & native.POS_FACEDOWN]
                                    fd_self = [c for c in p0_m_self if c["position"] & native.POS_FACEDOWN]
                                    self.assertGreaterEqual(len(fu_opp), 1)
                                    self.assertGreater(fu_opp[0]["code"], 0)
                                    self.assertEqual(fu_opp[0]["attack"], 2000)
                                    self.assertEqual(len(fd_self), 1)
                                    self.assertGreater(fd_self[0]["code"], 0)
                                    self.assertEqual(len(fd_opp), 1)
                                    self.assertEqual(fd_opp[0]["code"], 0)
                                    self.assertEqual(fd_opp[0]["attack"], 0)
                                    self.assertEqual(fd_opp[0]["defense"], 0)
                                    self.assertTrue(fd_opp[0]["hidden"])

                                    # Face-down Extra Deck: visible to owner, masked to opponent
                                    self.assertEqual(len(v0["players"][1]["extra"]), 2)
                                    self.assertTrue(all(c["code"] == 0 and c["hidden"] for c in v0["players"][1]["extra"]))
                                    self.assertTrue(all(c["code"] > 0 and not c["hidden"] for c in v1["players"][1]["extra"]))
                                    privacy_checked = True

                                if ev["to_bp"]:
                                    duel.respond(6)  # enter Battle Phase
                                else:
                                    duel.respond(7)  # End Phase
                        else:
                            # Player 1 passes immediately so Player 0 wins via direct attacks
                            duel.respond(7)
                    elif msg == native.MSG_SELECT_BATTLECMD:
                        steps += 1
                        if ev["attack"]:
                            duel.respond((0 << 16) | 1)  # attack[0]
                        else:
                            duel.respond(3)  # End Phase
                    elif msg == native.MSG_SELECT_CHAIN:
                        steps += 1
                        duel.respond(-1)
                    elif msg == native.MSG_SELECT_CARD:
                        steps += 1
                        # Discard on End Phase if hand > 6
                        lo = ev["min"]
                        duel.respond(bytes([lo]) + bytes(range(lo)))
                    elif msg in (native.MSG_SELECT_PLACE, native.MSG_SELECT_DISFIELD):
                        steps += 1
                        duel.respond(_first_open_place(ev["player"], ev["mask"], ev["count"]))
                if winner_info is not None:
                    break

            self.assertEqual(duel.lua_errors, [])
            duel.write_yrp2(yrp_path, names=("EngineSeat1", "EngineSeat2"))

        self.assertTrue(privacy_checked, "Privacy mask assertions never triggered")
        self.assertEqual(winner_info, (0, 1))  # Player 0 won via LP 0

        parsed = native.parse_yrp2(yrp_path)
        self.assertEqual(parsed["id"], native.REPLAY_ID_YRP2)
        self.assertEqual(parsed["flag"], native.REPLAY_UNIFORM)
        self.assertEqual(parsed["props"][7], native.SHUFFLE_VERSION_NONE)
        self.assertEqual(parsed["header_version"], 1)
        self.assertEqual(parsed["names"], ("EngineSeat1", "EngineSeat2"))

        v_res1 = native.verify_yrp2(yrp_path, cards=self.cards)
        v_res2 = native.verify_yrp2(yrp_path, cards=self.cards)
        self.assertEqual(v_res1["winner"], 1)
        self.assertEqual(v_res1["win_reason"], 1)
        self.assertEqual(v_res1["steps"], steps)
        self.assertEqual(v_res1["lua_errors"], [])
        self.assertEqual(v_res1, v_res2)

    def test_crossout_designator_announce_card_and_banish(self) -> None:
        """Reproduce fixed-hand Crossout Designator (65681983) -> MSG_ANNOUNCE_CARD (142)."""
        # Seat 1 opening hand (5 cards): Crossout + 4 beatsticks; remaining deck starts with Blue-Eyes (index 5).
        deck0 = _make_legal_main(
            [CROSSOUT_CODE, 4148264, 14575467, 18108166, 24639891, BLUE_EYES_CODE],
            size=40,
        )
        deck1 = _make_legal_main([11091375, 14898066, 35052053, 37265642, 49881766], size=40)

        announced = False
        crossout_activated = False
        banished_verified = False
        winner_info: tuple[int, int] | None = None
        steps = 0
        yrp_path = SCRATCH_ROOT / "engine-crossout.yrp2"

        with native.Duel(self.cards, 42, [(deck0, []), (deck1, [])], no_shuffle=True) as duel:
            deck_before_crossout: int | None = None
            while data := duel.process():
                for ev in _iter_messages(data):
                    msg = ev["msg"]
                    if msg == native.MSG_RETRY:
                        self.fail("Engine returned MSG_RETRY during Crossout Designator test")
                    if msg == native.MSG_WIN:
                        winner_info = (ev["player"], ev["reason"])
                        break
                    if msg == native.MSG_ANNOUNCE_CARD:
                        steps += 1
                        self.assertEqual(ev["player"], 0)
                        self.assertIn(BLUE_EYES_CODE, ev["opcodes"])
                        announced = True
                        duel.respond(BLUE_EYES_CODE)
                    elif msg == native.MSG_SELECT_IDLECMD:
                        steps += 1
                        p = ev["player"]
                        if p == 0:
                            if not crossout_activated:
                                act_idx = next(
                                    (i for i, c in enumerate(ev["activate"]) if c["code"] == CROSSOUT_CODE),
                                    None,
                                )
                                self.assertIsNotNone(act_idx, "Crossout Designator not activatable")
                                deck_before_crossout = duel.view(0)["players"][0]["deck_count"]
                                crossout_activated = True
                                duel.respond((act_idx << 16) | 5)  # activate Crossout
                            else:
                                # After Crossout resolves, verify Blue-Eyes is banished & deck shrunk
                                if announced and not banished_verified:
                                    v0 = duel.view(0)
                                    v1 = duel.view(1)
                                    banished_codes_p0 = [c["code"] for c in v0["players"][0]["banished"]]
                                    banished_codes_p1 = [c["code"] for c in v1["players"][0]["banished"]]
                                    self.assertIn(BLUE_EYES_CODE, banished_codes_p0)
                                    # Face-up banished card MUST also be visible to opponent!
                                    self.assertIn(BLUE_EYES_CODE, banished_codes_p1)
                                    self.assertFalse(v1["players"][0]["banished"][0]["hidden"])
                                    self.assertEqual(
                                        v0["players"][0]["deck_count"],
                                        (deck_before_crossout or 0) - 1,
                                    )
                                    banished_verified = True
                                if ev["summon"]:
                                    duel.respond((0 << 16) | 0)
                                elif ev["to_bp"]:
                                    duel.respond(6)
                                else:
                                    duel.respond(7)
                        else:
                            duel.respond(7)
                    elif msg == native.MSG_SELECT_BATTLECMD:
                        steps += 1
                        if ev["attack"]:
                            duel.respond((0 << 16) | 1)
                        else:
                            duel.respond(3)
                    elif msg == native.MSG_SELECT_CHAIN:
                        steps += 1
                        duel.respond(-1)
                    elif msg == native.MSG_SELECT_CARD:
                        steps += 1
                        # Select the declared Blue-Eyes from deck to banish (or End Phase discard)
                        be_idx = next(
                            (i for i, c in enumerate(ev["pool"]) if c["code"] == BLUE_EYES_CODE),
                            0,
                        )
                        lo = ev["min"]
                        if lo == 1:
                            duel.respond(bytes([1, be_idx]))
                        else:
                            duel.respond(bytes([lo]) + bytes(range(lo)))
                    elif msg in (native.MSG_SELECT_PLACE, native.MSG_SELECT_DISFIELD):
                        steps += 1
                        duel.respond(_first_open_place(ev["player"], ev["mask"], ev["count"]))
                if winner_info is not None:
                    break

            self.assertEqual(duel.lua_errors, [])
            duel.write_yrp2(yrp_path, names=("CrossoutP0", "CrossoutP1"))

        self.assertTrue(announced, "MSG_ANNOUNCE_CARD (142) did not trigger")
        self.assertTrue(banished_verified, "Declared card was not banished from deck")
        self.assertEqual(winner_info, (0, 1))

        verified = native.verify_yrp2(yrp_path, cards=self.cards)
        self.assertEqual(verified["winner"], 1)
        self.assertEqual(verified["steps"], steps)
        self.assertEqual(verified["lua_errors"], [])

    def test_modern_card_march_hare_lua_activation_and_resolution(self) -> None:
        """Verify 码丽丝<兵卒>三月兔 (20938824) activates e1 (banish + SS) and e3 (300 LP -> recycle)."""
        deck0 = _make_legal_main([MARCH_HARE_CODE, MARCH_HARE_CODE, 4148264, 14575467, 18108166], size=40)
        deck1 = _make_legal_main([11091375, 14898066, 35052053, 37265642, 49881766], size=40)

        e1_activated = False
        e3_activated = False
        resolved_ok = False

        with native.Duel(self.cards, 101, [(deck0, []), (deck1, [])], no_shuffle=True) as duel:
            for _ in range(100):
                data = duel.process()
                if not data:
                    break
                for ev in _iter_messages(data):
                    msg = ev["msg"]
                    if msg == native.MSG_RETRY:
                        self.fail("MSG_RETRY during March Hare test")
                    if msg == native.MSG_SELECT_IDLECMD and ev["player"] == 0:
                        if not e1_activated:
                            act_idx = next(
                                (i for i, c in enumerate(ev["activate"]) if c["code"] == MARCH_HARE_CODE),
                                None,
                            )
                            self.assertIsNotNone(act_idx, "March Hare e1 not activatable from hand")
                            e1_activated = True
                            duel.respond((act_idx << 16) | 5)
                        else:
                            v0 = duel.view(0)
                            field_codes = [c["code"] for c in v0["players"][0]["monsters"] if c is not None]
                            hand_codes = [c["code"] for c in v0["players"][0]["hand"]]
                            banished_codes = [c["code"] for c in v0["players"][0]["banished"]]
                            self.assertIn(MARCH_HARE_CODE, field_codes)
                            self.assertIn(MARCH_HARE_CODE, hand_codes)
                            self.assertEqual(banished_codes, [])
                            self.assertEqual(v0["players"][0]["lp"], 7700)  # Paid 300 LP for e3
                            resolved_ok = True
                            break
                    elif msg == native.MSG_SELECT_EFFECTYN:
                        # Banished March Hare triggers e3 (pay 300 LP -> add banished M∀LICE to hand)
                        if ev["player"] == 0 and ev["card"]["code"] == MARCH_HARE_CODE:
                            e3_activated = True
                            duel.respond(1)
                        else:
                            duel.respond(0)
                    elif msg == native.MSG_SELECT_CHAIN:
                        if ev["player"] == 0 and not e3_activated:
                            e3_idx = next(
                                (
                                    i
                                    for i, c in enumerate(ev["chains"])
                                    if c["code"] == MARCH_HARE_CODE
                                    and c["desc"] == ((MARCH_HARE_CODE << 4) + 2)
                                ),
                                None,
                            )
                            if e3_idx is not None:
                                e3_activated = True
                                duel.respond(e3_idx)
                                continue
                        duel.respond(-1)
                    elif msg == native.MSG_SELECT_CARD:
                        # Select the other March Hare to banish (e1) or target in banished (e3)
                        idx = next(
                            (i for i, c in enumerate(ev["pool"]) if c["code"] == MARCH_HARE_CODE),
                            0,
                        )
                        duel.respond(bytes([1, idx]))
                    elif msg == native.MSG_SELECT_POSITION:
                        # Choose POS_FACEUP_ATTACK (1)
                        duel.respond(native.POS_FACEUP_ATTACK)
                    elif msg in (native.MSG_SELECT_PLACE, native.MSG_SELECT_DISFIELD):
                        duel.respond(_first_open_place(ev["player"], ev["mask"], ev["count"]))
                if resolved_ok:
                    break

            self.assertEqual(duel.lua_errors, [])
        self.assertTrue(e1_activated)
        self.assertTrue(e3_activated)
        self.assertTrue(resolved_ok)

    def test_modern_card_habakiri_mitsurugi_lua_activation_and_resolution(self) -> None:
        """Verify 天羽羽斩之巳剑 (13332685) activates e1: SS Mitsurugi from Deck + Tribute."""
        # Put Habakiri in opening hand (5 cards), Mitsurugi Saji in remaining deck (index 5)
        deck0 = _make_legal_main(
            [HABAKIRI_CODE, 4148264, 14575467, 18108166, 24639891, MITSURUGI_SAJI],
            size=40,
        )
        deck1 = _make_legal_main([11091375, 14898066, 35052053, 37265642, 49881766], size=40)

        activated = False
        resolved_ok = False
        deck_before: int | None = None

        with native.Duel(self.cards, 202, [(deck0, []), (deck1, [])], no_shuffle=True) as duel:
            for _ in range(100):
                data = duel.process()
                if not data:
                    break
                for ev in _iter_messages(data):
                    msg = ev["msg"]
                    if msg == native.MSG_RETRY:
                        self.fail("MSG_RETRY during Habakiri test")
                    if msg == native.MSG_SELECT_IDLECMD and ev["player"] == 0:
                        if not activated:
                            act_idx = next(
                                (i for i, c in enumerate(ev["activate"]) if c["code"] == HABAKIRI_CODE),
                                None,
                            )
                            self.assertIsNotNone(act_idx, "Habakiri e1 not activatable from hand")
                            deck_before = duel.view(0)["players"][0]["deck_count"]
                            activated = True
                            duel.respond((act_idx << 16) | 5)
                        else:
                            v0 = duel.view(0)
                            grave_codes = [c["code"] for c in v0["players"][0]["grave"]]
                            self.assertIn(MITSURUGI_SAJI, grave_codes)
                            self.assertEqual(v0["players"][0]["deck_count"], (deck_before or 0) - 1)
                            resolved_ok = True
                            break
                    elif msg == native.MSG_SELECT_CHAIN:
                        duel.respond(-1)
                    elif msg == native.MSG_SELECT_CARD:
                        # 1st prompt: SS Saji from Deck; 2nd prompt: Tribute Saji on field
                        idx = next(
                            (i for i, c in enumerate(ev["pool"]) if c["code"] == MITSURUGI_SAJI),
                            0,
                        )
                        duel.respond(bytes([1, idx]))
                    elif msg == native.MSG_SELECT_POSITION:
                        duel.respond(native.POS_FACEUP_ATTACK)
                    elif msg in (native.MSG_SELECT_PLACE, native.MSG_SELECT_DISFIELD):
                        duel.respond(_first_open_place(ev["player"], ev["mask"], ev["count"]))
                if resolved_ok:
                    break

            self.assertEqual(duel.lua_errors, [])
        self.assertTrue(activated)
        self.assertTrue(resolved_ok)

    def test_lua_error_captured_and_raises(self) -> None:
        """Verify message_handler captures Lua errors into lua_errors and process() raises LuaError."""
        err_root = SCRATCH_ROOT / "engine-lua-err-sandbox"
        if err_root.exists():
            shutil.rmtree(err_root)
        err_root.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(native.MYCARD_ROOT / "libocgcore.so", err_root / "libocgcore.so")
            os.symlink(native.MYCARD_ROOT / "script", err_root / "script")
            (err_root / "broken.lua").write_text("function oops(\n", encoding="utf-8")

            deck0 = _make_legal_main(size=40)
            deck1 = _make_legal_main(size=40)
            with native.Duel(
                self.cards,
                99,
                [(deck0, []), (deck1, [])],
                no_shuffle=True,
                mycard_root=err_root,
            ) as duel:
                res = duel._lib.preload_script(duel._pduel, b"./broken.lua")
                self.assertEqual(res, 0)
                self.assertTrue(duel.lua_errors, "Expected Lua syntax error to be captured")
                self.assertTrue(any("broken.lua" in e for e in duel.lua_errors))
                with self.assertRaises(native.LuaError):
                    duel.process()
        finally:
            shutil.rmtree(err_root, ignore_errors=True)

    def test_facedown_banished_privacy_mask(self) -> None:
        """Verify Pot of Desires (35261759) face-down banished cards are hidden from opponent."""
        deck0 = _make_legal_main([POT_OF_DESIRES, 4148264, 14575467, 18108166, 24639891], size=40)
        deck1 = _make_legal_main([11091375, 14898066, 35052053, 37265642, 49881766], size=40)
        activated = False
        checked = False

        with native.Duel(self.cards, 303, [(deck0, []), (deck1, [])], no_shuffle=True) as duel:
            for _ in range(60):
                data = duel.process()
                if not data:
                    break
                for ev in _iter_messages(data):
                    msg = ev["msg"]
                    if msg == native.MSG_RETRY:
                        self.fail("MSG_RETRY during Pot of Desires test")
                    if msg == native.MSG_SELECT_IDLECMD and ev["player"] == 0:
                        if not activated:
                            idx = next(
                                (i for i, c in enumerate(ev["activate"]) if c["code"] == POT_OF_DESIRES),
                                None,
                            )
                            self.assertIsNotNone(idx)
                            activated = True
                            duel.respond((idx << 16) | 5)
                        else:
                            v0 = duel.view(0)
                            v1 = duel.view(1)
                            vpub = duel.view(None)
                            b_self = v0["players"][0]["banished"]
                            b_opp = v1["players"][0]["banished"]
                            b_pub = vpub["players"][0]["banished"]
                            self.assertEqual(len(b_self), 10)
                            self.assertEqual(len(b_opp), 10)
                            self.assertTrue(all(c["code"] > 0 and not c["hidden"] for c in b_self))
                            self.assertTrue(
                                all(
                                    c["code"] == 0 and c["attack"] == 0 and c["type"] == 0 and c["hidden"]
                                    for c in b_opp
                                )
                            )
                            self.assertTrue(all(c["code"] == 0 and c["hidden"] for c in b_pub))
                            checked = True
                            break
                    elif msg == native.MSG_SELECT_CHAIN:
                        duel.respond(-1)
                    elif msg in (native.MSG_SELECT_PLACE, native.MSG_SELECT_DISFIELD):
                        duel.respond(_first_open_place(ev["player"], ev["mask"], ev["count"]))
                if checked:
                    break
            self.assertEqual(duel.lua_errors, [])
        self.assertTrue(checked)

    def test_msg_retry_removes_rejected_response_from_yrp2(self) -> None:
        """Verify an invalid response triggers MSG_RETRY, is popped, and replay stays valid."""
        deck0 = _make_legal_main([4148264, 14575467, 18108166, 24639891, 43096270], size=40)
        deck1 = _make_legal_main([11091375, 14898066, 35052053, 37265642, 49881766], size=40)
        injected_bad = False
        saw_retry = False
        valid_steps = 0
        yrp_path = SCRATCH_ROOT / "engine-retry-recovery.yrp2"

        with native.Duel(self.cards, 404, [(deck0, []), (deck1, [])], no_shuffle=True) as duel:
            while data := duel.process():
                done = False
                for ev in _iter_messages(data):
                    msg = ev["msg"]
                    if msg == native.MSG_RETRY:
                        saw_retry = True
                        # Recover with legal End Phase (7)
                        valid_steps += 1
                        duel.respond(7)
                    elif msg == native.MSG_WIN:
                        done = True
                        break
                    elif msg == native.MSG_SELECT_IDLECMD:
                        if not injected_bad:
                            injected_bad = True
                            duel.respond(999999)  # Deliberately invalid -> triggers MSG_RETRY
                        elif ev["player"] == 0:
                            valid_steps += 1
                            if ev["summon"]:
                                duel.respond((0 << 16) | 0)
                            elif ev["to_bp"]:
                                duel.respond(6)
                            else:
                                duel.respond(7)
                        else:
                            valid_steps += 1
                            duel.respond(7)
                    elif msg == native.MSG_SELECT_BATTLECMD:
                        valid_steps += 1
                        if ev["attack"]:
                            duel.respond((0 << 16) | 1)
                        else:
                            duel.respond(3)
                    elif msg == native.MSG_SELECT_CHAIN:
                        valid_steps += 1
                        duel.respond(-1)
                    elif msg == native.MSG_SELECT_CARD:
                        valid_steps += 1
                        lo = ev["min"]
                        duel.respond(bytes([lo]) + bytes(range(lo)))
                    elif msg in (native.MSG_SELECT_PLACE, native.MSG_SELECT_DISFIELD):
                        valid_steps += 1
                        duel.respond(_first_open_place(ev["player"], ev["mask"], ev["count"]))
                if done:
                    break
            duel.write_yrp2(yrp_path, names=("RetryP0", "RetryP1"))

        self.assertTrue(saw_retry)
        verified = native.verify_yrp2(yrp_path, cards=self.cards)
        self.assertEqual(verified["winner"], 1)
        self.assertEqual(verified["steps"], valid_steps)
        self.assertEqual(verified["lua_errors"], [])


if __name__ == "__main__":
    unittest.main()
