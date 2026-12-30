import io
import itertools
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stderr
from unittest.mock import patch

from arena import ROOT, main, read, set_extension
from legality import RULES_ID, rules_id_for


class Season(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "submission"
        shutil.copytree(ROOT / "starter", self.folder)
        self.db = self.root / "season.sqlite"
        self.players = self.cli("init")["players"]
        self.deadline = self.cli("open")["deadline_unix"]

    def compensated(self):
        self.root = self.root / "compensated"
        self.root.mkdir()
        self.db = self.root / "season.sqlite"
        path = self.root / "config.json"
        cfg = dict(read(ROOT / "configs" / "season.json"), latency_compensation=True)
        path.write_text(json.dumps(cfg), encoding="utf-8")
        self.players = self.cli("init", "--config", path)["players"]
        window = self.cli("open")
        self.assertIs(window["latency_compensation"], True)
        self.deadline = window["deadline_unix"]

    def cli(self, *args):
        return main(["--db", str(self.db), *map(str, args)])

    def reject(self, reason, *args):
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            self.cli(*args)
        self.assertIn(reason, err.getvalue())

    def test_deadline_and_shape(self):
        self.reject("need four", "freeze", 1, "--early")
        submit = ("submit", 1, self.players[0], self.folder)
        with patch("arena.time.time", return_value=self.deadline):
            self.reject("deadline passed", *submit)
        (self.folder / "deck.json").write_text('{"commanders":["X"],"main":{"Y":98}}')
        self.reject("100 cards", *submit)
        (self.folder / "deck.json").write_text('{"commanders":["X"],"main":{"Y":98,"Y":99}}')
        self.reject("duplicate JSON", *submit)

    def test_compensation_scope_and_expiry(self):
        me, other = self.players[:2]
        with self.assertRaisesRegex(ValueError, "disabled"):
            set_extension(self.root, 1, me, 1)
        self.compensated()
        for invalid in (-1, 451, True, float("nan"), "1"):
            with self.assertRaisesRegex(ValueError, "invalid extension"):
                set_extension(self.root, 1, me, invalid)
        with self.assertRaisesRegex(ValueError, "unknown player"):
            set_extension(self.root, 1, "outsider", 1)
        for total in (0, 2.5, 2.5, 1):
            set_extension(self.root, 1, me, total)
        with patch("arena.time.time", return_value=self.deadline + 2.25):
            status = self.cli("status", 1)
            self.assertEqual(status["deadline_unix"], self.deadline)
            self.assertEqual(status["state"], "open")
            self.assertEqual(status["seat_deadlines"][me], self.deadline + 2.5)
            self.reject("deadline passed", "submit", 1, other, self.folder)
            self.cli("submit", 1, me, self.folder)
            self.reject("only incomplete", "void", 1)
        with patch("arena.time.time", return_value=self.deadline + 2.5):
            self.reject("deadline passed", "submit", 1, me, self.folder)
            self.assertEqual(self.cli("status", 1)["state"], "expired")
            self.cli("void", 1)
            with self.assertRaisesRegex(ValueError, "closed"):
                set_extension(self.root, 1, me, 3)
            base = self.cli("open")["deadline_unix"]
            self.assertEqual(self.cli("status", 2)["seat_deadlines"][me], base)
            with self.assertRaisesRegex(ValueError, "wrong round"):
                set_extension(self.root, 1, me, 3)

    def test_compensated_freeze(self):
        self.compensated()
        me = self.players[0]
        set_extension(self.root, 1, me, 450)
        for player in self.players:
            self.cli("submit", 1, player, self.folder)
        with patch("arena.time.time", return_value=self.deadline):
            self.reject("deadline pending", "freeze", 1)
            self.cli("freeze", 1, "--early")
            with self.assertRaisesRegex(ValueError, "closed"):
                set_extension(self.root, 1, me, 450)

    def test_missing_submission_recovery(self):
        self.cli("submit", 1, self.players[0], self.folder)
        self.reject("only incomplete", "void", 1)
        with patch("arena.time.time", return_value=self.deadline):
            report = self.cli("void", 1)
            self.assertEqual(report["missing"], sorted(self.players[1:]))
            self.assertEqual(self.cli("status", 1)["state"], "void")
            self.assertEqual(self.cli("open")["minutes"], 60)
            self.assertEqual(self.cli("review", 1), report)

    def test_two_rounds(self):
        for p in self.players:
            self.cli("submit", 1, p, self.folder)
        self.reject("deadline pending", "freeze", 1)
        bot = self.folder / "bot/main.py"
        bot.write_text("# private v2")
        me = self.players[0]
        revised = self.cli("submit", 1, me, self.folder)
        with patch("arena.time.time", return_value=self.deadline):
            plan = self.cli("freeze", 1)
        self.assertEqual(plan["entries"][me], revised["sha256"])
        self.reject("closed", "submit", 1, me, self.folder)
        self.reject("previous round", "open")
        self.reject("not yet available", "review", 1)
        for p in self.players:
            self.assertEqual(sorted(g["seats"].index(p) for g in plan["games"]), list(range(4)))
        result = {"plan_id": plan["plan_id"], "games": {}}
        path = self.root / "result.json"
        path.write_text(json.dumps(result))
        self.reject("missing", "publish", 1, path)
        for g in plan["games"]:
            result["games"][g["id"]] = {"winner": me, "public_log": ["synthetic"]}
        path.write_text(json.dumps(result))
        report = self.cli("publish", 1, path)
        self.assertEqual(report["wins"][me], 4)
        self.assertNotIn("files", json.dumps(report))
        self.assertEqual(self.cli("open")["round"], 2)
        bot.write_text("# v3")
        (self.folder / "deck.json").write_text('{"commanders":["Krenko, Mob Boss"],"main":{"Mountain":99}}')
        for p in self.players:
            self.cli("submit", 2, p, self.folder)
        second = self.cli("freeze", 2, "--early")
        self.assertNotEqual(second["decks"][me], plan["decks"][me])
        self.assertEqual(report, self.cli("review", 1))
        stage = self.root / "stage"
        game = self.cli("stage", 1, "r1-g1", stage)
        seat = stage / str(game["seats"].index(me))
        self.assertEqual((seat / "bot/main.py").read_text(), "# private v2")
        self.assertEqual(read(seat / "deck.json"), plan["decks"][me])
        self.assertEqual(read(stage / "decks.json"), [plan["decks"][p] for p in game["seats"]])
        result["plan_id"] = plan["plan_id"]
        self.reject("wrong plan", "publish", 2, path)

    def test_season_bracket_and_extra_banned(self):
        base_cfg = read(ROOT / "configs" / "season.json")
        for bad_patch, reason in (
            ({"bracket": 0}, "bracket 1..5"),
            ({"bracket": 6}, "bracket 1..5"),
            ({"bracket": True}, "bracket 1..5"),
            ({"bracket": "3"}, "bracket 1..5"),
            ({"extra_banned": "Sol Ring"}, "extra_banned"),
            ({"extra_banned": [""]}, "extra_banned"),
            ({"extra_banned": [" Sol Ring "]}, "extra_banned"),
        ):
            bad_db = self.root / f"bad-{ abs(hash(json.dumps(bad_patch))) }.sqlite"
            bad_cfg = self.root / "bad_cfg.json"
            bad_cfg.write_text(json.dumps({**base_cfg, **bad_patch}), encoding="utf-8")
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                main(["--db", str(bad_db), "init", "--config", str(bad_cfg)])
            self.assertIn(reason, err.getvalue())

        b3_root = self.root / "b3"
        b3_root.mkdir()
        self.db = b3_root / "season.sqlite"
        cfg_path = b3_root / "season.json"
        cfg = {**base_cfg, "bracket": 3, "extra_banned": ["Sol Ring"]}
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        self.cli("init", "--config", cfg_path)
        self.cli("open")

        # Reject extra_banned card (Sol Ring) and Bracket-3-illegal cards (Ancient Tomb, Armageddon).
        for bad_cards, expected_err in (
            ({"Sol Ring": 1, "Plains": 98}, "banned in this season: Sol Ring"),
            ({"Ancient Tomb": 1, "Plains": 98}, "Bracket 3 forbids Permanent Fast Mana"),
            ({"Armageddon": 1, "Plains": 98}, "Bracket 3 forbids Mass Land Denial"),
        ):
            (self.folder / "deck.json").write_text(
                json.dumps({"commanders": ["Isamaru, Hound of Konda"], "main": bad_cards}),
                encoding="utf-8",
            )
            self.reject(expected_err, "submit", 1, self.players[0], self.folder)

        # Legal Bracket 3 deck (2 non-Fast-Mana Game Changers, no Sol Ring) succeeds and freezes cleanly.
        (self.folder / "deck.json").write_text(
            json.dumps({
                "commanders": ["Isamaru, Hound of Konda"],
                "main": {"Smothering Tithe": 1, "Enlightened Tutor": 1, "Plains": 97},
            }),
            encoding="utf-8",
        )
        for p in self.players:
            self.cli("submit", 1, p, self.folder)
        plan = self.cli("freeze", 1, "--early")
        self.assertEqual(plan["bracket"], 3)
        self.assertEqual(plan["extra_banned"], ["Sol Ring"])
        self.assertEqual(plan["rules_id"], rules_id_for(3, ["Sol Ring"]))
        self.assertNotEqual(plan["rules_id"], RULES_ID)

    def test_balanced_24_permutation_seat_rotation(self):
        base_cfg = read(ROOT / "configs" / "season.json")
        rot_root = self.root / "rot24"
        rot_root.mkdir()
        self.db = rot_root / "season.sqlite"
        cfg_path = rot_root / "season.json"
        cfg_path.write_text(json.dumps({**base_cfg, "games_per_round": 24}), encoding="utf-8")
        players = self.cli("init", "--config", cfg_path)["players"]
        self.cli("open")
        for p in players:
            self.cli("submit", 1, p, self.folder)
        plan = self.cli("freeze", 1, "--early")
        self.assertEqual(len(plan["games"]), 24)
        self.assertEqual(plan["rules_id"], RULES_ID)
        self.assertNotIn("bracket", plan)

        # All 4! = 24 permutations appear once each across the 24 games.
        seatings = [tuple(g["seats"]) for g in plan["games"]]
        self.assertEqual(len(set(seatings)), 24)
        self.assertEqual(set(seatings), set(itertools.permutations(players)))

        # Every 4-game block gives every player seats 0, 1, 2, 3 once each, and uses a distinct cyclic necklace.
        p0 = players[0]
        block_necklaces = []
        for block in range(6):
            chunk = plan["games"][block * 4 : (block + 1) * 4]
            for p in players:
                self.assertEqual(sorted(g["seats"].index(p) for g in chunk), [0, 1, 2, 3])
            canonical_orders = set()
            for g in chunk:
                seats = g["seats"]
                idx = seats.index(p0)
                canonical_orders.add(tuple(seats[idx:] + seats[:idx]))
            self.assertEqual(len(canonical_orders), 1)
            block_necklaces.append(next(iter(canonical_orders)))
        self.assertEqual(len(set(block_necklaces)), 6)
