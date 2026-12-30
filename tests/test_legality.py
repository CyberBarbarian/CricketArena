import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import legality
from legality import (
    EXTRA_TURNS,
    GAME_CHANGERS,
    MASS_LAND_DENIAL,
    ONE_CARD_COMBO_ENGINES,
    PERMANENT_FAST_MANA,
    RULES_ID,
    SPELLBOOK_METADATA,
    TWO_CARD_COMBOS,
    classify_deck_bracket,
    load_format_defaults,
    rules_id_for,
    validate_deck,
)


WHITE = "Isamaru, Hound of Konda"
BLACK = "Griselbrand"


def deck(*leaders, land="Wastes", **cards):
    cards[land] = 100 - len(leaders) - sum(cards.values())
    return {"commanders": list(leaders), "main": cards}


class Legality(unittest.TestCase):
    def test_shape(self):
        for entry in (None, deck(), deck(WHITE, WHITE), deck(WHITE, Mountain=True),
                      deck(WHITE, **{"": 1}), dict(deck(WHITE), sideboard=[]),
                      dict(deck(WHITE), main={"Plains": 98})):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                validate_deck(entry)

    def test_eligibility_and_pool(self):
        for name in (WHITE, BLACK, "Grist, the Hunger Tide", "Shorikai, Genesis Engine",
                     "The Seriema", "Teferi, Temporal Archmage", "Ashaya's Enduring Bond"):
            validate_deck(deck(name))
        for name in ("Plains", "Sol Ring", "The Eternity Elevator",
                     "Jace, the Mind Sculptor", "Candlekeep Sage"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "ineligible"):
                validate_deck(deck(name))
        for name, reason in (("Mana Crypt", "banned"), ("Black Lotus", "banned"),
                             ("Arcane Savant", "script"), ("Urza, Planeswalker", "unknown"),
                             ("plains", "unknown"), ("Insectile Aberration", "unknown")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, reason):
                validate_deck(deck(WHITE, **{name: 1}))

    def test_copies(self):
        validate_deck(deck(WHITE, land="Snow-Covered Plains", **{"Hare Apparent": 30}))
        validate_deck(deck("Cid, Timeless Artificer", **{"Cid, Timeless Artificer": 4}))
        validate_deck(deck(BLACK, **{"Nazgûl": 9}))
        for entry in (deck(WHITE, **{WHITE: 1}), deck(WHITE, **{"Sol Ring": 2}),
                      deck(BLACK, **{"Nazgûl": 10})):
            with self.assertRaisesRegex(ValueError, "copy limit"):
                validate_deck(entry)

    def test_pairs(self):
        for pair in [("Thrasios, Triton Hero", "Tymna the Weaver"),
                     ("Amy Pond", "Rory Williams"), ("The Tenth Doctor", "Clara Oswald"),
                     ("Candlekeep Sage", "Abdel Adrian, Gorion's Ward"),
                     ("Cecily, Haunted Mage", "Sophina, Spearsage Deserter")]:
            for order in (pair, pair[::-1]):
                with self.subTest(pair=order):
                    validate_deck(deck(*order, land="Island"))
        for pair in [(WHITE, BLACK), ("Tymna the Weaver", "Cecily, Haunted Mage"),
                     ("Amy Pond", "Will Kenrith"), ("Candlekeep Sage", WHITE),
                     ("Clara Oswald", WHITE), ("The Tenth Doctor", "The Fourth Doctor")]:
            with self.subTest(pair=pair), self.assertRaisesRegex(ValueError, "incompatible"):
                validate_deck(deck(*pair))

    def test_identity(self):
        validate_deck(deck(WHITE, land="Plains", **{"Misty Rainforest": 1}))
        validate_deck(deck("The Tenth Doctor", **{"Fire // Ice": 1, "Delver of Secrets": 1}))
        validate_deck(deck("The Prismatic Piper", land="Island"))
        for entry in (deck(WHITE, land="Island"), deck(WHITE, **{"Tundra": 1}),
                      deck(WHITE, **{"Kitchen Finks": 1}), deck(WHITE, **{"Fire // Ice": 1}),
                      deck("The Prismatic Piper", land="Island", Mountain=1),
                      deck(WHITE, **{"Archangel Avacyn": 1})):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "color identity"):
                validate_deck(entry)

    def test_rulebreakers(self):
        validate_deck(deck("Seluma, Light of Aysen", **{"Mistform Ultimus": 1}))
        validate_deck(deck("Maular, the Next Evolution", land="Plains", Griselbrand=1))
        validate_deck(deck("Tolabow, Loch Rascal", land="Swamp", **{"Lightning Bolt": 1}))
        for entry in (deck("Tolabow, Loch Rascal", **{"Lightning Bolt": 1, "Dark Ritual": 1}),
                      deck("Tolabow, Loch Rascal", Griselbrand=1)):
            with self.assertRaisesRegex(ValueError, "color identity"):
                validate_deck(entry)

    def test_bracket_card_sets_match_pool(self):
        pool_cards = set(legality._POOL["cards"])
        self.assertEqual(len(PERMANENT_FAST_MANA), 12)
        self.assertNotIn("Sol Ring", PERMANENT_FAST_MANA)
        self.assertNotIn("Sol Ring", GAME_CHANGERS)
        self.assertTrue(PERMANENT_FAST_MANA <= pool_cards)
        self.assertTrue(set(GAME_CHANGERS) <= pool_cards)
        self.assertTrue(MASS_LAND_DENIAL <= pool_cards)
        self.assertGreaterEqual(len(MASS_LAND_DENIAL), 100)
        self.assertTrue(EXTRA_TURNS <= pool_cards)
        self.assertGreaterEqual(len(EXTRA_TURNS), 40)
        self.assertTrue(ONE_CARD_COMBO_ENGINES <= pool_cards)
        self.assertIn("Doomsday", ONE_CARD_COMBO_ENGINES)
        self.assertIn("Hermit Druid", ONE_CARD_COMBO_ENGINES)
        self.assertGreaterEqual(SPELLBOOK_METADATA["stats"]["total_combos"], 20000)
        self.assertEqual(
            PERMANENT_FAST_MANA,
            {name for name, cat in GAME_CHANGERS.items() if cat == "Permanent Fast Mana"},
        )
        valid_categories = {
            "Permanent Fast Mana",
            "Tutors",
            "Disruption",
            "Resource Advantage",
            "Combo Pieces",
            "Game Changer",
        }
        self.assertTrue(set(GAME_CHANGERS.values()) <= valid_categories)
        self.assertGreaterEqual(len(TWO_CARD_COMBOS), 2500)
        for card_a, card_b in TWO_CARD_COMBOS:
            self.assertIn(card_a, pool_cards)
            self.assertIn(card_b, pool_cards)

    def test_classify_and_validate_brackets(self):
        # Plain deck + Sol Ring is Bracket 2 (and passes Bracket 1..5).
        b2 = deck(WHITE, land="Plains", **{"Sol Ring": 1})
        info_b2 = classify_deck_bracket(b2)
        self.assertEqual(info_b2["min_bracket"], 2)
        self.assertEqual(info_b2["game_changers"], [])
        self.assertEqual(info_b2["fast_mana"], [])
        for b in (1, 2, 3, 4, 5):
            validate_deck(b2, bracket=b)

        # Up to 3 non-Fast-Mana Game Changers -> Bracket 3.
        b3 = deck(
            WHITE,
            land="Plains",
            **{
                "Smothering Tithe": 1,
                "Enlightened Tutor": 1,
                "Teferi's Protection": 1,
            },
        )
        info_b3 = classify_deck_bracket(b3)
        self.assertEqual(info_b3["min_bracket"], 3)
        self.assertEqual(len(info_b3["game_changers"]), 3)
        with self.assertRaisesRegex(ValueError, "Bracket 2 forbids Game Changers"):
            validate_deck(b3, bracket=2)
        for b in (3, 4, 5):
            validate_deck(b3, bracket=b)

        # 4 non-Fast-Mana Game Changers -> Bracket 4.
        b4_gc = deck(
            WHITE,
            land="Plains",
            **{
                "Smothering Tithe": 1,
                "Enlightened Tutor": 1,
                "Teferi's Protection": 1,
                "Humility": 1,
            },
        )
        self.assertEqual(classify_deck_bracket(b4_gc)["min_bracket"], 4)
        with self.assertRaisesRegex(ValueError, "Bracket 3 allows at most 3 Game Changers"):
            validate_deck(b4_gc, bracket=3)
        validate_deck(b4_gc, bracket=4)

        # Permanent Fast Mana -> forbidden in Bracket <=3, up to 3 allowed in Bracket 4.
        b4_fm = deck(WHITE, land="Plains", **{"Ancient Tomb": 1, "Mana Vault": 1, "Chrome Mox": 1})
        self.assertEqual(classify_deck_bracket(b4_fm)["min_bracket"], 4)
        with self.assertRaisesRegex(ValueError, "Bracket 3 forbids Permanent Fast Mana"):
            validate_deck(b4_fm, bracket=3)
        validate_deck(b4_fm, bracket=4)

        b5_fm = deck(
            WHITE,
            land="Plains",
            **{"Ancient Tomb": 1, "Mana Vault": 1, "Chrome Mox": 1, "Mox Opal": 1},
        )
        self.assertEqual(classify_deck_bracket(b5_fm)["min_bracket"], 5)
        with self.assertRaisesRegex(ValueError, "Bracket 4 allows at most 3 Permanent Fast Mana"):
            validate_deck(b5_fm, bracket=4)
        validate_deck(b5_fm, bracket=5)

        # 7 Game Changers (even with <=3 Fast Mana) -> Bracket 5.
        b5_gc = deck(
            WHITE,
            land="Plains",
            **{
                "Smothering Tithe": 1,
                "Enlightened Tutor": 1,
                "Teferi's Protection": 1,
                "Humility": 1,
                "Drannith Magistrate": 1,
                "Farewell": 1,
                "The One Ring": 1,
            },
        )
        self.assertEqual(classify_deck_bracket(b5_gc)["min_bracket"], 5)
        with self.assertRaisesRegex(ValueError, "Bracket 4 allows at most 6 Game Changers"):
            validate_deck(b5_gc, bracket=4)
        validate_deck(b5_gc, bracket=5)

        # Mass Land Denial, 2-card combos (including commander + 99), and Hermit Druid -> Bracket 4+.
        mld_deck = deck(WHITE, land="Plains", **{"Armageddon": 1})
        self.assertEqual(classify_deck_bracket(mld_deck)["min_bracket"], 4)
        with self.assertRaisesRegex(ValueError, "Bracket 3 forbids Mass Land Denial"):
            validate_deck(mld_deck, bracket=3)
        validate_deck(mld_deck, bracket=4)

        combo_deck = deck("Niv-Mizzet, Parun", land="Island", **{"Curiosity": 1})
        info_combo = classify_deck_bracket(combo_deck)
        self.assertEqual(info_combo["min_bracket"], 4)
        self.assertEqual(info_combo["two_card_combos"], [["Niv-Mizzet, Parun", "Curiosity"]])
        with self.assertRaisesRegex(ValueError, "Bracket 3 forbids two-card combos"):
            validate_deck(combo_deck, bracket=3)
        validate_deck(combo_deck, bracket=4)

        hermit_deck = deck("Marwyn, the Nurturer", land="Forest", **{"Hermit Druid": 1})
        info_hermit = classify_deck_bracket(hermit_deck)
        self.assertEqual(info_hermit["min_bracket"], 4)
        self.assertEqual(info_hermit["one_card_engines"], ["Hermit Druid"])
        with self.assertRaisesRegex(ValueError, "Bracket 3 forbids one-card combo engines"):
            validate_deck(hermit_deck, bracket=3)
        validate_deck(hermit_deck, bracket=4)

        # Doomsday + Thassa's Oracle (Commander Spellbook 1295-3189, tag S) AND Doomsday alone -> Bracket 4+.
        doomsday_oracle = deck(
            "Oloro, Ageless Ascetic",
            land="Swamp",
            **{"Doomsday": 1, "Thassa's Oracle": 1},
        )
        info_dd = classify_deck_bracket(doomsday_oracle)
        self.assertEqual(info_dd["min_bracket"], 4)
        self.assertEqual(info_dd["spellbook_tag"], "S")
        self.assertTrue(any(c["id"] == "1295-3189" for c in info_dd["spellbook_combos"]))
        self.assertIn("Doomsday", info_dd["one_card_engines"])
        with self.assertRaises(ValueError):
            validate_deck(doomsday_oracle, bracket=3)
        validate_deck(doomsday_oracle, bracket=4)

        doomsday_alone = deck("Oloro, Ageless Ascetic", land="Swamp", **{"Doomsday": 1})
        self.assertEqual(classify_deck_bracket(doomsday_alone)["min_bracket"], 4)
        with self.assertRaisesRegex(ValueError, "one-card combo engines"):
            validate_deck(doomsday_alone, bracket=3)

        # Spellbook Powerful (P) 2-card instant kill (Wound Reflection + Rush of Dread) -> forbidden in Bracket 3.
        powerful_combo = deck(
            "Oloro, Ageless Ascetic",
            land="Swamp",
            **{"Wound Reflection": 1, "Rush of Dread": 1},
        )
        info_p = classify_deck_bracket(powerful_combo)
        self.assertEqual(info_p["min_bracket"], 4)
        self.assertEqual(info_p["spellbook_tag"], "P")
        with self.assertRaisesRegex(ValueError, "Bracket 3 forbids two-card combos"):
            validate_deck(powerful_combo, bracket=3)
        validate_deck(powerful_combo, bracket=4)

        # Extra-turn chaining: 1 extra-turn card rejected in Bracket 1, allowed in Bracket 2-3;
        # >= 2 extra-turn cards rejected in Bracket 2-3, allowed in Bracket 4.
        one_et = deck("Aesi, Tyrant of Gyre Strait", land="Island", **{"Time Warp": 1})
        self.assertEqual(classify_deck_bracket(one_et)["extra_turns"], ["Time Warp"])
        self.assertEqual(classify_deck_bracket(one_et)["spellbook_tag"], "C")
        with self.assertRaisesRegex(ValueError, "Bracket 1 forbids extra-turn cards"):
            validate_deck(one_et, bracket=1)
        validate_deck(one_et, bracket=2)
        validate_deck(one_et, bracket=3)

        two_et = deck(
            "Aesi, Tyrant of Gyre Strait",
            land="Island",
            **{"Time Warp": 1, "Temporal Manipulation": 1},
        )
        self.assertEqual(classify_deck_bracket(two_et)["min_bracket"], 4)
        self.assertEqual(classify_deck_bracket(two_et)["spellbook_tag"], "R")
        with self.assertRaisesRegex(ValueError, "forbids chaining extra turns"):
            validate_deck(two_et, bracket=3)
        validate_deck(two_et, bracket=4)

        # Spellbook Oddball (O) 3-card combo -> forbidden in Bracket 2, allowed in Bracket 3.
        oddball_deck = deck(
            "Havi, the All-Father",
            land="Forest",
            **{"Ezri Dax, Newly Joined": 1, "Hajar, Loyal Bodyguard": 1},
        )
        info_o = classify_deck_bracket(oddball_deck)
        self.assertEqual(info_o["min_bracket"], 3)
        self.assertEqual(info_o["spellbook_tag"], "O")
        with self.assertRaisesRegex(ValueError, "Oddball combos"):
            validate_deck(oddball_deck, bracket=2)
        validate_deck(oddball_deck, bracket=3)

    def test_extra_banned_format_defaults_and_rules_id(self):
        sol_deck = deck(WHITE, land="Plains", **{"Sol Ring": 1})
        with self.assertRaisesRegex(ValueError, "banned in this season: Sol Ring"):
            validate_deck(sol_deck, extra_banned=["Sol Ring"])
        with self.assertRaisesRegex(ValueError, f"banned in this season: {WHITE}"):
            validate_deck(sol_deck, extra_banned=[WHITE])

        for bad_bracket in (0, 6, True, False, "3", 3.0):
            with self.subTest(bad_bracket=bad_bracket), self.assertRaises(ValueError):
                validate_deck(sol_deck, bracket=bad_bracket)
        for bad_extra in ("Sol Ring", [""], [" Sol Ring"], [123]):
            with self.subTest(bad_extra=bad_extra), self.assertRaises(ValueError):
                validate_deck(sol_deck, extra_banned=bad_extra)

        self.assertEqual(rules_id_for(), RULES_ID)
        self.assertEqual(rules_id_for(5, ()), RULES_ID)
        self.assertEqual(rules_id_for(5, []), RULES_ID)
        self.assertNotEqual(rules_id_for(3), RULES_ID)
        self.assertNotEqual(rules_id_for(5, ["Sol Ring"]), RULES_ID)
        self.assertEqual(
            rules_id_for(3, ["Sol Ring", "Mana Vault"]),
            rules_id_for(3, ("Mana Vault", "Sol Ring", "Sol Ring")),
        )

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "rules").mkdir()
            self.assertEqual(load_format_defaults(ws / "rules" / "format.json"), (5, ()))
            fmt_path = ws / "rules" / "format.json"
            fmt_path.write_text(
                json.dumps({"bracket": 2, "extra_banned": ["Sol Ring"]}),
                encoding="utf-8",
            )
            self.assertEqual(load_format_defaults(fmt_path), (2, ("Sol Ring",)))
            with patch.object(legality, "_SOURCE", ws / "legality.py"):
                with self.assertRaisesRegex(ValueError, "banned in this season: Sol Ring"):
                    validate_deck(sol_deck)
                with self.assertRaisesRegex(ValueError, "Bracket 2 forbids Game Changers"):
                    validate_deck(deck(WHITE, land="Plains", **{"Smothering Tithe": 1}))
                validate_deck(deck(WHITE, land="Plains"))

