"""Tests for rules/catalog.py, rules/cards.json, starter/card_search.py, and starter/README.md."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from rules import catalog
from starter import card_search

ROOT = Path(__file__).resolve().parent.parent
POOL_PATH = ROOT / "rules" / "pool.json"
CARDS_PATH = ROOT / "rules" / "cards.json"


class CatalogParserTests(unittest.TestCase):
    def test_parse_mana_cost(self):
        cases = [
            ("", ("", 0)),
            ("no cost", ("", 0)),
            ("0", ("{0}", 0)),
            ("1", ("{1}", 1)),
            ("1 R", ("{1}{R}", 2)),
            ("2 U U", ("{2}{U}{U}", 4)),
            ("X X", ("{X}{X}", 0)),
            ("X R G", ("{X}{R}{G}", 2)),
            ("C S", ("{C}{S}", 2)),
            ("WU BG", ("{W/U}{B/G}", 2)),
            ("2W 2U 2B 2R 2G", ("{2/W}{2/U}{2/B}{2/R}{2/G}", 10)),
            ("4 BP BP BP", ("{4}{B/P}{B/P}{B/P}", 7)),
            ("2 G GUP U", ("{2}{G}{G/U/P}{U}", 5)),
            ("CW", ("{C/W}", 1)),
            ("2/R W/U", ("{2/R}{W/U}", 3)),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(catalog.parse_mana_cost(raw), expected)
        with self.assertRaises(ValueError):
            catalog.parse_mana_cost("1 Z")

    def test_format_types(self):
        self.assertEqual(
            catalog.format_types("Legendary Creature Time Lord Doctor"),
            "Legendary Creature — Time Lord Doctor",
        )
        self.assertEqual(catalog.format_types("Basic Snow Land Forest"), "Basic Snow Land — Forest")
        self.assertEqual(catalog.format_types("Artifact Land"), "Artifact Land")
        self.assertEqual(
            catalog.format_types("Artifact Creature Assembly-Worker"),
            "Artifact Creature — Assembly-Worker",
        )

    def test_parse_script_layouts(self):
        split_script = (
            "Name:Fire\nManaCost:1 R\nTypes:Instant\nAlternateMode:Split\n"
            "Oracle:Fire deals 2 damage.\nALTERNATE\n"
            "Name:Ice\nManaCost:1 U\nTypes:Instant\n"
            "Oracle:Tap target permanent.\\nDraw a card.\n"
        )
        name, entry = catalog.parse_script(split_script)
        self.assertEqual(name, "Fire // Ice")
        self.assertEqual(entry["mc"], "{1}{R} // {1}{U}")
        self.assertEqual(entry["cmc"], 4)
        self.assertEqual(entry["types"], "Instant // Instant")
        self.assertIn("Fire ({1}{R})\nFire deals 2 damage.", entry["text"])
        self.assertIn("Ice ({1}{U})\nTap target permanent.\nDraw a card.", entry["text"])

        dfc_script = (
            "Name:Delver of Secrets\nManaCost:U\nTypes:Creature Human Wizard\nPT:1/1\n"
            "AlternateMode:DoubleFaced\nOracle:Front text.\nALTERNATE\n"
            "Name:Insectile Aberration\nManaCost:no cost\nTypes:Creature Human Insect\nPT:3/2\n"
            "Oracle:Flying\n"
        )
        name, entry = catalog.parse_script(dfc_script)
        self.assertEqual(name, "Delver of Secrets")
        self.assertEqual(entry["mc"], "{U}")
        self.assertEqual(entry["cmc"], 1)
        self.assertEqual(entry["pt"], "1/1")
        self.assertEqual(entry["types"], "Creature — Human Wizard")
        self.assertIn("// Insectile Aberration (Creature — Human Insect, 3/2)\nFlying", entry["text"])

        vanilla = "Name:Aegis Turtle\nManaCost:U\nTypes:Creature Turtle\nPT:0/5\n"
        name, entry = catalog.parse_script(vanilla)
        self.assertEqual(name, "Aegis Turtle")
        self.assertEqual(entry["text"], "")
        self.assertEqual(entry["pt"], "0/5")


class CatalogParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = json.loads(POOL_PATH.read_text(encoding="utf-8"))
        cls.catalog = json.loads(CARDS_PATH.read_text(encoding="utf-8"))
        cls.cards = cls.catalog["cards"]

    def test_exact_key_parity_and_legality_preservation(self):
        pool_cards = self.pool["cards"]
        self.assertEqual(self.catalog["engine"], self.pool["engine"])
        self.assertEqual(self.catalog["source"], self.pool["source"])
        self.assertEqual(len(self.cards), 32497)
        self.assertEqual(set(self.cards), set(pool_cards))

        for name, pool_meta in pool_cards.items():
            entry = self.cards[name]
            for key, value in pool_meta.items():
                self.assertEqual(entry.get(key), value, f"{name} differed on {key}")
            self.assertIsInstance(entry["mc"], str)
            self.assertIsInstance(entry["cmc"], int)
            self.assertGreaterEqual(entry["cmc"], 0)
            self.assertTrue(isinstance(entry["types"], str) and entry["types"], f"empty types for {name}")
            self.assertIsInstance(entry["text"], str)
            self.assertNotIn("\\n", entry["text"], f"unescaped literal \\n in {name}")

    def test_exceptions_agree_with_types_and_cmc(self):
        for name, card in self.cards.items():
            ex = set(card.get("exceptions", ()))
            words = set(card["types"].split())
            self.assertEqual("Land" in words, "land" in ex, f"land mismatch on {name}")
            self.assertEqual("Basic" in words, "basic" in ex, f"basic mismatch on {name}")
            self.assertEqual(bool(words & {"Instant", "Sorcery"}), "spell" in ex, f"spell mismatch on {name}")
            is_creature = "Creature" in words or name == "Grist, the Hunger Tide"
            self.assertEqual(is_creature and card["cmc"] >= 7, "large" in ex, f"large mismatch on {name}")

    def test_representative_cards(self):
        self.assertEqual(self.cards["Sol Ring"]["mc"], "{1}")
        self.assertEqual(self.cards["Sol Ring"]["cmc"], 1)
        self.assertEqual(self.cards["Sol Ring"]["id"], "")
        self.assertEqual(self.cards["Plains"]["mc"], "")
        self.assertEqual(self.cards["Plains"]["cmc"], 0)
        self.assertEqual(self.cards["Plains"]["max"], 100)
        self.assertEqual(self.cards["Ornithopter"]["mc"], "{0}")
        self.assertEqual(self.cards["Ornithopter"]["cmc"], 0)
        self.assertEqual(self.cards["Ornithopter"]["pt"], "0/2")
        self.assertEqual(self.cards["Fire // Ice"]["mc"], "{1}{R} // {1}{U}")
        self.assertEqual(self.cards["Fire // Ice"]["cmc"], 4)
        self.assertEqual(self.cards["Start // Finish"]["types"], "Instant // Sorcery")
        self.assertEqual(self.cards["Start // Finish"]["cmc"], 6)
        self.assertEqual(self.cards["Funeral Room // Awakening Hall"]["cmc"], 11)
        self.assertEqual(self.cards["Reaper King"]["cmc"], 10)
        self.assertEqual(self.cards["K'rrik, Son of Yawgmoth"]["cmc"], 7)
        self.assertEqual(self.cards["Tamiyo, Compleated Sage"]["cmc"], 5)
        self.assertEqual(self.cards["Tamiyo, Compleated Sage"]["loyalty"], "5")
        self.assertEqual(self.cards["Delver of Secrets"]["cmc"], 1)
        self.assertIn("Insectile Aberration", self.cards["Delver of Secrets"]["text"])
        self.assertEqual(self.cards["Bala Ged Recovery"]["types"], "Sorcery")
        self.assertIn("Bala Ged Sanctuary", self.cards["Bala Ged Recovery"]["text"])
        self.assertEqual(self.cards["Esika, God of the Tree"]["id"], "BGRUW")
        self.assertTrue(self.cards["Esika, God of the Tree"]["leader"])
        self.assertIn("The Prismatic Bridge", self.cards["Esika, God of the Tree"]["text"])
        self.assertEqual(self.cards["Tarmogoyf"]["pt"], "*/1+*")

    def test_compact_utf8_encoding(self):
        raw = CARDS_PATH.read_bytes()
        decoded = raw.decode("utf-8")
        self.assertIn("Nazgûl", decoded)
        self.assertIn("—", decoded)
        self.assertEqual(raw, catalog.serialize_catalog(self.catalog))


class CardSearchFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = card_search.load_catalog(CARDS_PATH)

    def test_color_identity_parsing(self):
        self.assertEqual(card_search.parse_color_identity("RG"), frozenset({"R", "G"}))
        self.assertEqual(card_search.parse_color_identity("g, r"), frozenset({"R", "G"}))
        self.assertEqual(card_search.parse_color_identity("{W}{U}"), frozenset({"W", "U"}))
        self.assertEqual(card_search.parse_color_identity("C"), frozenset())
        self.assertEqual(card_search.parse_color_identity(""), frozenset())
        self.assertEqual(card_search.parse_color_identity("colorless"), frozenset())
        with self.assertRaises(ValueError):
            card_search.parse_color_identity("WUBRGZ")

    def test_ci_subset_and_exact_filtering(self):
        rg_cards = dict(card_search.filter_cards(self.cards, ci="RG"))
        self.assertIn("Sol Ring", rg_cards)
        self.assertIn("Lightning Bolt", rg_cards)
        self.assertIn("Llanowar Elves", rg_cards)
        self.assertNotIn("Plains", rg_cards)
        self.assertNotIn("Counterspell", rg_cards)
        self.assertNotIn("Fire // Ice", rg_cards)
        for name, card in rg_cards.items():
            self.assertTrue(set(card["id"]) <= {"R", "G"}, f"{name} leaked outside RG")

        colorless = dict(card_search.filter_cards(self.cards, ci="C"))
        self.assertIn("Sol Ring", colorless)
        self.assertIn("Wastes", colorless)
        self.assertNotIn("Plains", colorless)
        for name, card in colorless.items():
            self.assertEqual(card["id"], "", f"{name} not colorless")

        exact_rg = dict(card_search.filter_cards(self.cards, ci="RG", exact_ci=True))
        self.assertNotIn("Sol Ring", exact_rg)
        self.assertNotIn("Lightning Bolt", exact_rg)
        for name, card in exact_rg.items():
            self.assertEqual(set(card["id"]), {"R", "G"}, f"{name} not exact RG")

    def test_cmc_and_type_and_text_filters(self):
        orcs = card_search.filter_cards(self.cards, ci="R", types=["Orc"])
        self.assertTrue(orcs)
        for name, card in orcs:
            self.assertNotIn("Sorcery", card["types"], f"Orc filter falsely matched Sorcery {name}")

        rats = card_search.filter_cards(self.cards, ci="B", types=["Rat"])
        self.assertTrue(rats)
        for name, card in rats:
            self.assertNotIn("Pirate", card["types"], f"Rat filter falsely matched Pirate {name}")

        low_spells = dict(
            card_search.filter_cards(
                self.cards,
                ci="UR",
                types=["Instant|Sorcery"],
                cmc_min=4,
                cmc_max=4,
                texts=["Tap target permanent"],
            )
        )
        self.assertIn("Fire // Ice", low_spells)
        for name, card in low_spells.items():
            self.assertEqual(card["cmc"], 4, f"{name} had unexpected CMC")

    def test_commander_and_partner_filters(self):
        ug_commanders = card_search.filter_cards(self.cards, commanders_only=True, ci="UG", cmc_max=3)
        self.assertTrue(ug_commanders)
        names = [n for n, _ in ug_commanders]
        self.assertIn("Thrasios, Triton Hero", names)
        self.assertNotIn("Sol Ring", names)
        self.assertNotIn("Candlekeep Sage", names)
        # Exact UG commanders sort ahead of subset (e.g. mono-U / colorless) commanders.
        self.assertEqual(set(ug_commanders[0][1]["id"]), {"U", "G"})

        partners = dict(card_search.filter_cards(self.cards, commanders_only=True, partner="any"))
        self.assertIn("Thrasios, Triton Hero", partners)
        self.assertIn("Candlekeep Sage", partners)
        self.assertIn("The Tenth Doctor", partners)
        self.assertIn("Clara Oswald", partners)
        self.assertNotIn("Isamaru, Hound of Konda", partners)

        thrasios_partners = dict(
            card_search.filter_cards(self.cards, commanders_only=True, partner="Thrasios, Triton Hero")
        )
        self.assertIn("Tymna the Weaver", thrasios_partners)
        self.assertIn("Rograkh, Son of Rohgahh", thrasios_partners)
        self.assertNotIn("Thrasios, Triton Hero", thrasios_partners)
        self.assertNotIn("Amy Pond", thrasios_partners)
        self.assertNotIn("Candlekeep Sage", thrasios_partners)

        # Regression: non-exact --partner queries must resolve once (O(N), not O(N^2)).
        t0 = time.monotonic()
        lower_partners = dict(
            card_search.filter_cards(self.cards, commanders_only=True, partner="thrasios, triton hero")
        )
        friends_forever = dict(
            card_search.filter_cards(self.cards, commanders_only=True, partner="Friends forever")
        )
        typo_partners = card_search.filter_cards(
            self.cards, commanders_only=True, partner="Thrasios Typo Xyz"
        )
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 2.0, f"non-exact --partner queries regressed to slow scan: {elapsed:.2f}s")
        self.assertEqual(set(lower_partners), set(thrasios_partners))
        self.assertIn("Cecily, Haunted Mage", friends_forever)
        self.assertIn("Sophina, Spearsage Deserter", friends_forever)
        self.assertNotIn("Thrasios, Triton Hero", friends_forever)
        self.assertEqual(typo_partners, [])

    def test_bracket_tags_and_max_bracket_filters(self):
        self.assertIn(
            "[GC: Fast Mana]",
            card_search.format_card_line("Ancient Tomb", self.cards["Ancient Tomb"], show_preview=False),
        )
        self.assertIn(
            "[GC: Tutors]",
            card_search.format_card_line("Demonic Tutor", self.cards["Demonic Tutor"], show_preview=False),
        )
        self.assertIn(
            "[MLD]",
            card_search.format_card_line("Armageddon", self.cards["Armageddon"], show_preview=False),
        )
        winter_line = card_search.format_card_line("Winter Orb", self.cards["Winter Orb"], show_preview=False)
        self.assertIn("[MLD]", winter_line)
        self.assertIn(
            "[GC: Disruption]",
            card_search.format_card_line("Drannith Magistrate", self.cards["Drannith Magistrate"], show_preview=False),
        )
        self.assertIn(
            "[Extra Turn]",
            card_search.format_card_line("Time Warp", self.cards["Time Warp"], show_preview=False),
        )
        self.assertIn(
            "[1-Card Combo]",
            card_search.format_card_line("Doomsday", self.cards["Doomsday"], show_preview=False),
        )
        self.assertNotIn(
            "[GC:",
            card_search.format_card_line("Sol Ring", self.cards["Sol Ring"], show_preview=False),
        )
        self.assertIn(
            "Bracket Tags: [GC: Fast Mana]",
            card_search.format_card_detail("Ancient Tomb", self.cards["Ancient Tomb"]),
        )

        # Bracket 3 excludes Permanent Fast Mana, MLD, and Hermit Druid, but retains regular Game Changers.
        b3_cards = dict(card_search.filter_cards(self.cards, max_bracket=3))
        self.assertIn("Sol Ring", b3_cards)
        self.assertIn("Rhystic Study", b3_cards)
        self.assertIn("Demonic Tutor", b3_cards)
        self.assertNotIn("Ancient Tomb", b3_cards)
        self.assertNotIn("Mana Vault", b3_cards)
        self.assertNotIn("Armageddon", b3_cards)
        self.assertNotIn("Winter Orb", b3_cards)
        self.assertNotIn("Hermit Druid", b3_cards)

        b3_commanders = dict(card_search.filter_cards(self.cards, commanders_only=True, max_bracket=3))
        self.assertIn("Grand Arbiter Augustin IV", b3_commanders)
        self.assertNotIn("Hokori, Dust Drinker", b3_commanders)

        # Bracket 2 additionally excludes all Game Changers.
        b2_cards = dict(card_search.filter_cards(self.cards, max_bracket=2, extra_banned=["Sol Ring"]))
        self.assertNotIn("Sol Ring", b2_cards)
        self.assertNotIn("Rhystic Study", b2_cards)
        self.assertNotIn("Demonic Tutor", b2_cards)
        self.assertIn("Isamaru, Hound of Konda", b2_cards)

        b2_commanders = dict(card_search.filter_cards(self.cards, commanders_only=True, max_bracket=2))
        self.assertNotIn("Grand Arbiter Augustin IV", b2_commanders)
        self.assertIn("Isamaru, Hound of Konda", b2_commanders)


class CardSearchCLITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.ws = Path(cls._tmpdir.name)
        (cls.ws / "rules").mkdir()
        shutil.copyfile(ROOT / "starter" / "card_search.py", cls.ws / "card_search.py")
        shutil.copyfile(ROOT / "src" / "legality.py", cls.ws / "legality.py")
        shutil.copyfile(ROOT / "starter" / "deck.json", cls.ws / "deck.json")
        shutil.copyfile(CARDS_PATH, cls.ws / "rules" / "cards.json")
        shutil.copyfile(POOL_PATH, cls.ws / "rules" / "pool.json")
        shutil.copyfile(ROOT / "rules" / "spellbook_brackets.json.gz", cls.ws / "rules" / "spellbook_brackets.json.gz")

    @classmethod
    def tearDownClass(cls):
        cls._tmpdir.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-I", "card_search.py", *args],
            cwd=self.ws,
            capture_output=True,
            encoding="utf-8",
            timeout=15,
        )

    def test_commanders_cli(self):
        res = self.run_cli("commanders", "--ci", "UG", "--cmc-max", "2", "--partner", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        names = [r["name"] for r in data["results"]]
        self.assertIn("Thrasios, Triton Hero", names)
        for row in data["results"]:
            self.assertLessEqual(row["cmc"], 2)
            self.assertTrue(set(row["id"]) <= {"U", "G"})

        for query, expected_name in (
            ("thrasios, triton hero", "Tymna the Weaver"),
            ("Friends forever", "Cecily, Haunted Mage"),
            ("Thrasios Typo Xyz", None),
        ):
            with self.subTest(partner_query=query):
                t0 = time.monotonic()
                qres = self.run_cli("commanders", "--partner", query, "--json")
                elapsed = time.monotonic() - t0
                self.assertEqual(qres.returncode, 0, qres.stderr)
                self.assertLess(elapsed, 5.0, f"CLI --partner {query!r} took {elapsed:.2f}s")
                qnames = [r["name"] for r in json.loads(qres.stdout)["results"]]
                if expected_name is None:
                    self.assertEqual(qnames, [])
                else:
                    self.assertIn(expected_name, qnames)

    def test_search_cli(self):
        res = self.run_cli(
            "search", "--ci", "R", "--type", "Instant", "--text", "deals 3 damage",
            "--cmc-min", "1", "--cmc-max", "1", "--name", "Lightning", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        names = [r["name"] for r in data["results"]]
        self.assertIn("Lightning Bolt", names)
        for row in data["results"]:
            self.assertEqual(row["cmc"], 1)
            self.assertTrue(set(row["id"]) <= {"R"})

    def test_show_cli_exact_folded_typo_and_banned(self):
        ok = self.run_cli("show", "Sol Ring", "Fire // Ice", "lim-duls vault")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("=== Sol Ring ===", ok.stdout)
        self.assertIn("{T}: Add {C}{C}.", ok.stdout)
        self.assertIn("=== Fire // Ice ===", ok.stdout)
        self.assertIn("=== Lim-Dûl's Vault ===", ok.stdout)

        typo = self.run_cli("show", "Sol Rign")
        self.assertEqual(typo.returncode, 1)
        self.assertIn("Close matches:", typo.stderr)
        self.assertIn("Sol Ring", typo.stderr)

        banned = self.run_cli("show", "Mana Crypt")
        self.assertEqual(banned.returncode, 1)
        self.assertIn("banned in Commander", banned.stderr)

        unavail = self.run_cli("show", "Arcane Savant")
        self.assertEqual(unavail.returncode, 1)
        self.assertIn("unavailable", unavail.stderr)

    def test_deck_cli_legal_and_illegal(self):
        starter_res = self.run_cli("deck")
        self.assertEqual(starter_res.returncode, 0, starter_res.stderr)
        self.assertIn("Status: LEGAL", starter_res.stdout)
        self.assertIn("Commander Color Identity: W", starter_res.stdout)
        self.assertIn("Total Cards: 100/100", starter_res.stdout)
        for label in ("Lands", "Creatures", "Instants", "Sorceries", "Artifacts", "Enchantments", "Planeswalkers"):
            self.assertIn(label, starter_res.stdout)
        self.assertIn("Mana Curve", starter_res.stdout)

        # Custom multi-type, multi-curve legal deck.
        custom = {
            "commanders": ["The Tenth Doctor"],
            "main": {
                "Sol Ring": 1,               # Artifact, CMC 1
                "Ornithopter": 1,            # Artifact Creature, CMC 0
                "Lightning Bolt": 1,         # Instant, CMC 1
                "Fire // Ice": 1,            # Instant // Instant, CMC 4
                "Bala Ged Recovery": 0,      # omitted below
                "Jace, the Mind Sculptor": 1,  # Planeswalker, CMC 4
                "Rhystic Study": 1,          # Enchantment, CMC 3
                "Ponder": 1,                 # Sorcery, CMC 1
                "Blasphemous Act": 1,        # Sorcery, CMC 9 -> bucket 7+
                "Island": 50,
                "Mountain": 41,
            },
        }
        del custom["main"]["Bala Ged Recovery"]
        custom_path = self.ws / "custom_deck.json"
        custom_path.write_text(json.dumps(custom), encoding="utf-8")
        custom_res = self.run_cli("deck", "custom_deck.json", "--json")
        self.assertEqual(custom_res.returncode, 0, custom_res.stderr)
        report = json.loads(custom_res.stdout)
        self.assertTrue(report["legal"])
        self.assertEqual(report["color_identity"], "UR")
        self.assertEqual(report["total_cards"], 100)
        self.assertEqual(report["types"]["Lands"], 91)
        self.assertEqual(report["types"]["Creatures"], 2)  # The Tenth Doctor + Ornithopter
        self.assertEqual(report["types"]["Artifacts"], 2)  # Sol Ring + Ornithopter
        self.assertEqual(report["types"]["Instants"], 2)   # Lightning Bolt + Fire // Ice
        self.assertEqual(report["types"]["Sorceries"], 2)  # Ponder + Blasphemous Act
        self.assertEqual(report["types"]["Enchantments"], 1)
        self.assertEqual(report["types"]["Planeswalkers"], 1)
        self.assertEqual(report["nonland_cards"], 9)
        self.assertEqual(report["mana_curve"]["0"], 1)     # Ornithopter
        self.assertEqual(report["mana_curve"]["1"], 3)     # Sol Ring, Lightning Bolt, Ponder
        self.assertEqual(report["mana_curve"]["3"], 1)     # Rhystic Study
        self.assertEqual(report["mana_curve"]["4"], 2)     # Fire // Ice, Jace
        self.assertEqual(report["mana_curve"]["5"], 1)     # The Tenth Doctor
        self.assertEqual(report["mana_curve"]["7+"], 1)    # Blasphemous Act

        # Illegal deck with typo card name.
        bad_deck = {"commanders": ["Isamaru, Hound of Konda"], "main": {"Sol Rign": 1, "Plains": 98}}
        bad_path = self.ws / "bad_deck.json"
        bad_path.write_text(json.dumps(bad_deck), encoding="utf-8")
        bad_res = self.run_cli("deck", "bad_deck.json")
        self.assertEqual(bad_res.returncode, 1)
        self.assertIn("Status: ILLEGAL", bad_res.stdout)
        self.assertIn("Sol Ring", bad_res.stdout)

    def test_bracket_cli_search_show_and_deck_report(self):
        # JSON annotations on search and show.
        s_json = self.run_cli("search", "--name", "^Ancient Tomb$", "--json")
        self.assertEqual(s_json.returncode, 0, s_json.stderr)
        row = json.loads(s_json.stdout)["results"][0]
        self.assertEqual(row["name"], "Ancient Tomb")
        self.assertIs(row["game_changer"], True)
        self.assertIs(row["fast_mana"], True)
        self.assertIn("[GC: Fast Mana]", row["bracket_tags"])

        s_text = self.run_cli("search", "--name", "^Demonic Tutor$")
        self.assertEqual(s_text.returncode, 0, s_text.stderr)
        self.assertIn("[GC: Tutors]", s_text.stdout)

        show_res = self.run_cli("show", "Armageddon", "--json")
        self.assertEqual(show_res.returncode, 0, show_res.stderr)
        arm = json.loads(show_res.stdout)["found"][0]
        self.assertIs(arm["game_changer"], False)
        self.assertIs(arm["fast_mana"], False)
        self.assertIs(arm["mld"], True)

        # --max-bracket CLI filtering and rules/format.json season defaults.
        fmt_path = self.ws / "rules" / "format.json"
        try:
            fmt_path.write_text(
                json.dumps({"bracket": 3, "extra_banned": ["Sol Ring"]}),
                encoding="utf-8",
            )
            b3_search = self.run_cli("search", "--ci", "U", "--name", "^(Sol Ring|Rhystic Study|Ancient Tomb)$", "--max-bracket", "3", "--json")
            self.assertEqual(b3_search.returncode, 0, b3_search.stderr)
            b3_names = [r["name"] for r in json.loads(b3_search.stdout)["results"]]
            self.assertEqual(b3_names, ["Rhystic Study"])

            b2_search = self.run_cli("search", "--ci", "U", "--name", "^(Sol Ring|Rhystic Study|Counterspell)$", "--max-bracket", "2", "--json")
            self.assertEqual(b2_search.returncode, 0, b2_search.stderr)
            b2_names = [r["name"] for r in json.loads(b2_search.stdout)["results"]]
            self.assertEqual(b2_names, ["Counterspell"])

            b2_cmd = self.run_cli("commanders", "--ci", "WU", "--name", "^Grand Arbiter Augustin IV$", "--max-bracket", "2", "--json")
            self.assertEqual(b2_cmd.returncode, 0, b2_cmd.stderr)
            self.assertEqual(json.loads(b2_cmd.stdout)["results"], [])

            # Deck report with season format.json (bracket 3 + extra_banned Sol Ring) and explicit --bracket override.
            b3_deck = {
                "commanders": ["Talrand, Sky Summoner"],
                "main": {"Rhystic Study": 1, "Mystical Tutor": 1, "Island": 97},
            }
            b3_path = self.ws / "b3_deck.json"
            b3_path.write_text(json.dumps(b3_deck), encoding="utf-8")

            ok_b3 = self.run_cli("deck", "b3_deck.json")
            self.assertEqual(ok_b3.returncode, 0, ok_b3.stderr)
            self.assertIn("Status: LEGAL", ok_b3.stdout)
            self.assertIn("Estimated Bracket: 3 (Target Bracket: 3)", ok_b3.stdout)
            self.assertIn("Game Changers (2): Mystical Tutor, Rhystic Study", ok_b3.stdout)
            self.assertIn("Permanent Fast Mana (0): none", ok_b3.stdout)

            fail_b2 = self.run_cli("deck", "b3_deck.json", "--bracket", "2")
            self.assertEqual(fail_b2.returncode, 1)
            self.assertIn("Status: ILLEGAL (Bracket 2 forbids Game Changers", fail_b2.stdout)
            self.assertNotIn("Did you mean:", fail_b2.stdout)

            banned_sol = {
                "commanders": ["Isamaru, Hound of Konda"],
                "main": {"Sol Ring": 1, "Plains": 98},
            }
            sol_path = self.ws / "sol_deck.json"
            sol_path.write_text(json.dumps(banned_sol), encoding="utf-8")
            fail_sol = self.run_cli("deck", "sol_deck.json", "--json")
            self.assertEqual(fail_sol.returncode, 1)
            sol_rep = json.loads(fail_sol.stdout)
            self.assertFalse(sol_rep["legal"])
            self.assertIn("banned in this season: Sol Ring", sol_rep["error"])
            self.assertEqual(sol_rep["estimated_bracket"], 2)
        finally:
            if fmt_path.exists():
                fmt_path.unlink()

    def test_starter_readme_self_contained(self):
        readme = (ROOT / "starter" / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("workspace\\cricketarena", readme.lower())
        self.assertNotIn("workspace/cricketarena", readme.lower())
        self.assertNotIn("practice.py", readme)
        self.assertNotIn("test_sdk", readme)
        for required in (
            "card_search.py",
            "arena_cli.py",
            "diagnostics.json",
            "stderr",
            "SUBMIT-",
            "protocol: 1",
            "review.json",
            "frozen/round-",
            "seats_count",
            "len(p.view[\"seats\"])",
            "declareAttackers",
            "declareBlockers",
            "nameCard",
            "activateMana",
            "activateManaPool",
            "keyword_names",
            "has_keyword",
            "card_map",
            "action_targets",
            "knownLibrary",
            "Set-Content -Encoding UTF8",
        ):
            self.assertIn(required, readme, f"starter/README.md missing {required!r}")
        self.assertNotIn('"mana", "pass"', readme)


if __name__ == "__main__":
    unittest.main()
