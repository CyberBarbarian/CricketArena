import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stderr
from unittest.mock import patch

from arena import ROOT, main, read


class Season(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "submission"
        shutil.copytree(ROOT / "starter", self.folder)
        self.players = self.cli("init")["players"]
        self.deadline = self.cli("open")["deadline_unix"]

    def cli(self, *args):
        return main(["--db", str(self.root / "test.sqlite"), *map(str, args)])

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
