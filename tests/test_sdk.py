import json
from pathlib import Path
import subprocess
import sys
import unittest

from starter.bot import sdk


def request(kind, **fields):
    d = {"kind": kind, "player": 0, **fields}
    view = {
        "pending": d,
        "seats": [{"id": 0, "life": 40, "lost": False, "command": [{"id": 7}]},
                  {"id": 1, "life": 15, "lost": False},
                  {"id": 2, "life": 10, "lost": False}],
        "battlefield": [{"id": 3, "controller": 0, "toughness": 5, "damage": 0},
                        {"id": 4, "controller": 1, "power": 2}],
    }
    return {"protocol": 1, "seat": 0, "decision": d, "view": view, "options": []}


class StarterTests(unittest.TestCase):
    def test_pick_positions(self):
        for kind, field, options, expected in [
            ("pickOptions", "picks", [{"kind": "no"}, {"kind": "yes"}], [1]),
            ("pickCards", "cards", [7, 32], [32]),
            ("pickTargets", "targets", [{"object": 7}, {"player": 2}], [{"player": 2}]),
        ]:
            p = sdk.Prompt(request(kind, options=options, min=1, max=1))
            self.assertEqual(p.pick([1]), {"kind": kind, field: expected})
            with self.assertRaises(ValueError):
                p.pick([])
            with self.assertRaises(IndexError):
                p.pick([-1])

    def test_keyword_helpers(self):
        card = {
            "id": 14,
            "name": "True-Name Nemesis",
            "keywords": [
                "Flying",
                "FirstStrike",
                "DoubleStrike",
                {"Protection": "W"},
                {"Landwalk": "Swamp"},
                {"Ward": {"mana": {"generic": 2}}},
            ],
        }
        self.assertEqual(
            sdk.keyword_names(card),
            {"Flying", "FirstStrike", "DoubleStrike", "Protection", "Landwalk", "Ward"},
        )
        for query in (
            "flying",
            "FirstStrike",
            "first strike",
            "first_strike",
            "FIRST-STRIKE",
            "double strike",
            "protection",
            "Protection",
            "landwalk",
            "ward",
        ):
            with self.subTest(query=query):
                self.assertTrue(sdk.has_keyword(card, query))
        for missing in ("Trample", "Menace", "", "   "):
            with self.subTest(missing=missing):
                self.assertFalse(sdk.has_keyword(card, missing))
        self.assertEqual(sdk.keyword_names(None), set())
        self.assertEqual(sdk.keyword_names({"id": 1}), set())
        self.assertFalse(sdk.has_keyword(None, "Flying"))

    def test_card_map_all_visible_zones(self):
        view = {
            "battlefield": [{"id": 1, "name": "Sol Ring"}],
            "stack": [{"source": {"id": 2, "name": "Lightning Bolt"}, "isSpell": True, "controller": 1, "targets": []}],
            "seats": [
                {
                    "id": 0,
                    "hand": [{"id": 3, "name": "Plains"}],
                    "command": [{"id": 4, "name": "Isamaru, Hound of Konda"}],
                    "graveyard": [{"id": 5, "name": "Swords to Plowshares"}],
                    "exile": [{"id": 6, "name": "Path to Exile"}],
                    "knownHand": [],
                    "knownLibrary": [[0, {"id": 7, "name": "Steam Vents"}], [4, {"id": 8, "name": "Island"}]],
                    "libraryTop": {"id": 9, "name": "Ponder"},
                },
                {
                    "id": 1,
                    "hand": None,
                    "command": [{"id": 10, "name": "Kraum, Ludevic's Opus"}],
                    "graveyard": [],
                    "exile": [],
                    "knownHand": [{"id": 11, "name": "Force of Will"}],
                    "knownLibrary": [],
                    "libraryTop": None,
                },
            ],
        }
        cmap = sdk.card_map(view)
        self.assertEqual(set(cmap), set(range(1, 12)))
        self.assertEqual(cmap[2]["name"], "Lightning Bolt")
        self.assertEqual(cmap[7]["name"], "Steam Vents")
        self.assertEqual(cmap[9]["name"], "Ponder")
        self.assertEqual(cmap[11]["name"], "Force of Will")
        self.assertEqual(sdk.card_map(None), {})

    def test_action_targets(self):
        cast_2d = {
            "kind": "cast",
            "card": 15,
            "choices": {"targets": [[{"object": 4}], [{"player": 1}, {"object": 9}]]},
        }
        self.assertEqual(sdk.action_targets(cast_2d), [{"object": 4}, {"player": 1}, {"object": 9}])
        self.assertEqual(sdk.action_targets({"kind": "pass"}), [])
        self.assertEqual(sdk.action_targets({"kind": "cast", "card": 15, "choices": {"targets": []}}), [])
        self.assertEqual(sdk.action_targets({"kind": "cast", "card": 15, "choices": {}}), [])
        self.assertEqual(sdk.action_targets(None), [])

    def test_isolated_process(self):
        spell = {"kind": "cast", "card": 7, "choices": {"x": 1}}
        land = {"kind": "playLand", "card": 8}
        other = {"kind": "cast", "card": 9}
        passed = {"kind": "pass"}
        cases = [
            (request("mulligan", hand=[2, 3], bottom=1), {"kind": "mulligan", "keep": True, "bottom": [2]}),
            (request("priority") | {"options": [passed, spell, land]}, land),
            (request("priority") | {"options": [passed, other, spell]}, spell),
            (request("priority") | {"options": [passed]}, passed),
            (request("declareAttackers", candidates=[3], defenders=[{"player": 1}, {"player": 2}])
             | {"attacks": [[3, {"player": 1}]]}, {"kind": "declareAttackers", "attackers": [[3, {"player": 1}]]}),
            (request("declareBlockers", candidates=[3], attackers=[4]) | {"blocks": [[3, 4]]},
             {"kind": "declareBlockers", "blocks": [[3, 4]]}),
            (request("declareBlockers", candidates=[3], attackers=[4]) | {"blocks": []},
             {"kind": "declareBlockers", "blocks": []}),
            (request("pickTargets", purpose="triggerTargets", options=[{"object": 3}, {"object": 4}], min=0, max=1),
             {"kind": "pickTargets", "targets": [{"object": 4}]}),
            (request("pickOptions", purpose="commandZone", options=[{"kind": "no"}, {"kind": "yes"}], min=1, max=1),
             {"kind": "pickOptions", "picks": [1]}),
            (request("pickCards", options=[8, 9], min=1, max=1), {"kind": "pickCards", "cards": [8]}),
            (request("pickCards", purpose="search", options=[10, 11], min=0, max=1),
             {"kind": "pickCards", "cards": [10]}),
            (request("pickCards", purpose="search", options=[], min=0, max=1),
             {"kind": "pickCards", "cards": []}),
            (request("pickCards", purpose="search", options=[10, 11, 12], min=2, max=2),
             {"kind": "pickCards", "cards": [10, 11]}),
            (request("pickCards", purpose="discard", options=[10, 11], min=0, max=1),
             {"kind": "pickCards", "cards": []}),
            (request("pickNumber", min=2, max=3), {"kind": "pickNumber", "n": 2}),
            (request("arrange", cards=[8, 9], piles=["libraryTop", "libraryBottom"]),
             {"kind": "arrange", "piles": [[8, 9], []]}),
            (request("allocate", suggested=[1, 3]), {"kind": "allocate", "amounts": [1, 3]}),
            (request("nameCard", filter=None), {"kind": "nameCard", "name": "Plains"}),
        ]
        result = subprocess.run(
            [sys.executable, "-I", "-u", "-X", "utf8", "main.py"],
            cwd=Path(__file__).resolve().parent.parent / "starter" / "bot",
            input="".join(json.dumps(q) + "\n" for q, _ in cases),
            capture_output=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([json.loads(line) for line in result.stdout.splitlines()],
                         [{"action": a} for _, a in cases])
