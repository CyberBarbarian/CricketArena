import unittest

from legality import validate_deck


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

