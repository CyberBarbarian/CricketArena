import json
import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from arena import ROOT, encode, main as arena, read
from fixtures.exercise import stage_fixture
from judge import (
    ARCANE_CACHE_DIR,
    ENGINE,
    Rejected,
    digest,
    play,
    play_round,
    process,
    public_lines,
    replay,
    request,
    validate_mulligan,
)


class Visibility(unittest.TestCase):
    def test_engine_default_and_arcane_cache_dir(self):
        exe = "cricket-engine.exe" if os.name == "nt" else "cricket-engine"
        release_bin = ROOT / "engine/target/release" / exe
        if release_bin.exists():
            self.assertEqual(ENGINE, release_bin)
        self.assertEqual(ARCANE_CACHE_DIR, ROOT / ".cache" / "arcane")

    def test_opening_hand_boundary_uses_bottom_not_redraw_count(self):
        hand = list(range(7))
        redraw = dict(kind="mulligan", keep=False, bottom=[])
        for free in (0, 1):
            d = dict(kind="mulligan", hand=hand, taken=6 + free, bottom=6)
            validate_mulligan(d, redraw)
            d.update(taken=7 + free, bottom=7)
            with self.assertRaisesRegex(Rejected, "zero opening hand"):
                validate_mulligan(d, redraw)
            validate_mulligan(d, dict(kind="mulligan", keep=True, bottom=hand))

    def test_controller_data_not_forwarded(self):
        d = {"kind": "priority", "player": 1}
        state = {"actor": 1, "view": {"viewer": 1, "pending": d},
                 "decision": {"private": True}, "seed": 77, "turn": 8,
                 "events": [{"type": "lookedAtHand", "viewer": 2, "cards": [171]},
                            {"type": "zoneChanged", "card": "hidden card"},
                            {"type": "spellCast", "player": 2, "card": 91}]}
        self.assertEqual(request(state), {"seat": 1, "view": state["view"], "protocol": 1,
                                          "decision": d, "options": []})
        self.assertEqual(list(public_lines(state, ["a", "b", "c", "d"])), ["T8 c spellCast"])
        state["actor"] = 0
        with self.assertRaisesRegex(ValueError, "wrong player view"):
            request(state)

    def test_enriched_public_lines_and_zero_zone_change_leakage(self):
        players = ["alpha", "beta"]
        known = {}
        step1 = {
            "turn": 3,
            "active": 0,
            "view": {
                "viewer": 0,
                "battlefield": [
                    {"id": 101, "name": "Sol Ring", "faceDown": False},
                    {"id": 102, "name": "", "faceDown": True, "realName": "Hidden Morph"},
                    {"id": 103, "name": "Llanowar Elves", "faceDown": False},
                ],
                "stack": [
                    {"source": {"id": 201, "name": "Counterspell", "faceDown": False}, "isSpell": True, "controller": 0},
                    {"source": {"id": 202, "name": "Abrupt Decay", "faceDown": False}, "isSpell": True, "controller": 1},
                ],
                "seats": [
                    {
                        "id": 0,
                        "hand": [{"id": 901, "name": "Secret Hand Bomb", "faceDown": False}],
                        "knownHand": [{"id": 902, "name": "Peeked Bomb", "faceDown": False}],
                        "knownLibrary": [[0, {"id": 903, "name": "Topdeck Secret", "faceDown": False}]],
                        "libraryTop": {"id": 904, "name": "Future Sight Secret", "faceDown": False},
                        "graveyard": [{"id": 301, "name": "Wrath of God", "faceDown": False}],
                        "exile": [
                            {"id": 302, "name": "Swords to Plowshares", "faceDown": False},
                            {"id": 303, "name": "", "faceDown": True, "realName": "Foretold Secret"},
                        ],
                        "command": [{"id": 401, "name": "Atraxa, Praetors' Voice", "faceDown": False}],
                    },
                    {"id": 1, "graveyard": [], "exile": [], "command": []},
                ],
            },
            "events": [
                {"type": "zoneChanged", "from": 50, "to": 101, "card": "Sol Ring",
                 "from_zone": "stack", "to_zone": "battlefield"},
                # Entering battlefield face-down MUST NOT leak event["card"] or emit "Face down"
                {"type": "zoneChanged", "from": 51, "to": 102, "card": "Hidden Morph",
                 "from_zone": "stack", "to_zone": "battlefield"},
                # Private zone transitions MUST NOT leak event["card"]
                {"type": "zoneChanged", "from": 800, "to": 901, "card": "Secret Hand Bomb",
                 "from_zone": "library", "to_zone": "hand"},
                {"type": "zoneChanged", "from": 901, "to": 303, "card": "Foretold Secret",
                 "from_zone": "hand", "to_zone": "exile"},
                {"type": "countered", "card": 301},
                {"type": "countered", "card": 901},
                {"type": "abilityCountered", "source": 101},
                {"type": "abilityCountered", "source": 902},
                {"type": "counterFailed", "card": 202},
                {"type": "counterFailed", "card": 903},
                {"type": "fizzled", "source": 201},
                {"type": "fizzled", "source": 904},
                {"type": "tokenCreated", "card": 500, "name": "Beast"},
            ],
        }
        lines1 = list(public_lines(step1, players, known))
        self.assertEqual(lines1, [
            "T3 enteredBattlefield Sol Ring",
            "T3 countered Wrath of God",
            "T3 abilityCountered Sol Ring",
            "T3 counterFailed Abrupt Decay",
            "T3 fizzled Counterspell",
            "T3 tokenCreated Beast",
        ])

        # Step 2: objects leave battlefield to graveyard, exile, command, hand, or face-down exile.
        step2 = {
            "turn": 4,
            "active": 1,
            "view": {
                "viewer": 1,
                "battlefield": [],
                "stack": [],
                "seats": [
                    {"id": 0, "graveyard": [], "exile": [{"id": 602, "name": "", "faceDown": True}], "command": []},
                    {"id": 1, "graveyard": [], "exile": [], "command": []},
                ],
            },
            "events": [
                {"type": "zoneChanged", "from": 103, "to": 601, "card": "Llanowar Elves",
                 "from_zone": "battlefield", "to_zone": "graveyard"},
                {"type": "zoneChanged", "from": 101, "to": 603, "card": "Sol Ring",
                 "from_zone": "battlefield", "to_zone": "exile"},
                {"type": "zoneChanged", "from": 401, "to": 604, "card": "Atraxa, Praetors' Voice",
                 "from_zone": "battlefield", "to_zone": "command"},
                # Face-down permanent leaving battlefield MUST NOT leak event["card"]
                {"type": "zoneChanged", "from": 102, "to": 602, "card": "Hidden Morph",
                 "from_zone": "battlefield", "to_zone": "exile"},
                # Leaving battlefield to hidden zone (hand/library) produces no leftBattlefield line
                {"type": "zoneChanged", "from": 101, "to": 605, "card": "Sol Ring",
                 "from_zone": "battlefield", "to_zone": "hand"},
                # Unknown object ID claiming from_zone == battlefield MUST NOT trust event["card"]
                {"type": "zoneChanged", "from": 9999, "to": 9998, "card": "Forged Secret Name",
                 "from_zone": "battlefield", "to_zone": "graveyard"},
            ],
        }
        lines2 = list(public_lines(step2, players, known))
        self.assertEqual(lines2, [
            "T4 leftBattlefield Llanowar Elves -> graveyard",
            "T4 leftBattlefield Sol Ring -> exile",
            "T4 leftBattlefield Atraxa, Praetors' Voice -> command",
        ])
        combined = "\n".join(lines1 + lines2)
        for secret in ("Hidden Morph", "Secret Hand Bomb", "Peeked Bomb", "Topdeck Secret",
                       "Future Sight Secret", "Foretold Secret", "Forged Secret Name"):
            self.assertNotIn(secret, combined)


@unittest.skipUnless(ENGINE.exists(), "build the Rust adapter first")
class Trace(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_step_rejected(self):
        # No Bot required. Deliberately wrong digest on the opening engine prompt.
        info = {"format": 1, "engine_sha256": digest(ENGINE.read_bytes()),
                "game": {"seed": 42, "seats": ["a", "b", "c", "d"]},
                "decks": read(ROOT / "engine/example.json")}
        with TemporaryDirectory() as temp:
            trace = Path(temp) / "trace.jsonl"
            row = {"step": 0, "actor": 0, "turn": 1, "kind": "mulligan", "events": [],
                   "state_sha256": "0" * 64, "action": {"kind": "mulligan", "keep": True, "bottom": []}}
            trace.write_bytes(encode(info) + b"\n" + encode(row) + b"\n")
            with self.assertRaisesRegex(ValueError, "replay mismatch at step 0"):
                await replay(trace)

    async def test_process_sets_arcane_cache_and_play_writes_metrics(self):
        async with process(ENGINE, "smoke", str(ROOT / "engine/example.json"), "42") as proc:
            line = await proc.stdout.readline()
            payload = json.loads(line)
            self.assertEqual(payload["steps"], 1)
        self.assertTrue(ARCANE_CACHE_DIR.is_dir())
        self.assertTrue(any(ARCANE_CACHE_DIR.glob("arcane-card-index-*.json")))

        with TemporaryDirectory() as temp:
            root = Path(temp)
            stage = root / "stage"
            out = root / "out"
            stage_fixture(stage, 17, seats=2)
            summary = await play(stage, out, competition=False)
            result_obj = read(out / "result.json")
            self.assertEqual(set(result_obj), {"plan_id", "games"})
            only_game = next(iter(result_obj["games"].values()))
            self.assertEqual(set(only_game), {"winner", "public_log"})

            metrics = read(out / "metrics.json")
            self.assertEqual(metrics["winner"], summary["winner"])
            self.assertEqual(metrics["steps"], summary["steps"])
            self.assertEqual(metrics["turn"], summary["turn"])
            self.assertEqual(len(metrics["seats"]), 2)
            total_decisions = sum(m["decision_count"] for m in metrics["per_seat"].values())
            self.assertEqual(total_decisions, summary["steps"])
            for seat_name in metrics["seats"]:
                m = metrics["per_seat"][seat_name]
                self.assertGreater(m["decision_count"], 0)
                self.assertGreaterEqual(m["decision_ms_total"], m["decision_ms_max"])
                self.assertIsNone(m["fault"])

    async def test_parallel_play_round_ordering_and_resume(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            db = home / "season.sqlite"
            cfg = home / "config.json"
            cfg.write_text(json.dumps({
                "players": ["alpha", "beta"],
                "initial_minutes": 30,
                "revision_minutes": 10,
                "games_per_round": 4,
            }), encoding="utf-8")
            arena(["--db", str(db), "init", "--config", str(cfg)], errors=True)
            arena(["--db", str(db), "open"], errors=True)
            for name, deck in (("alpha", "elves"), ("beta", "goblins")):
                cand = home / f"cand-{name}"
                shutil.copytree(ROOT / "starter", cand, ignore=shutil.ignore_patterns("__pycache__"))
                shutil.copyfile(ROOT / "src" / "fixtures" / f"{deck}.json", cand / "deck.json")
                arena(["--db", str(db), "submit", "1", name, str(cand)], errors=True)
            plan = arena(["--db", str(db), "freeze", "1", "--early"], errors=True)
            expected_ids = [g["id"] for g in plan["games"]]

            round_dir = home / "round-1"
            verdict = await play_round(db, 1, round_dir, competition=False, concurrency=4)
            self.assertEqual(verdict["games"], 4)
            results_raw = json.loads((round_dir / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(list(results_raw["games"].keys()), expected_ids)
            for gid in expected_ids:
                self.assertTrue((round_dir / gid / "metrics.json").is_file())
                self.assertTrue((round_dir / gid / "timeline.json").is_file())

            # Resume path: remove results.json and one timeline.json, verify play_round re-verifies
            # existing traces without failing on existing game directories.
            (round_dir / "results.json").unlink()
            (round_dir / expected_ids[0] / "timeline.json").unlink()
            # Also leave an incomplete game directory (partial 1-line trace.jsonl, no result.json)
            # as produced by an interrupted WSL run, and verify play_round cleans and reruns it.
            broken_dir = round_dir / expected_ids[1]
            shutil.rmtree(broken_dir)
            broken_dir.mkdir()
            (broken_dir / "trace.jsonl").write_bytes(b'{"partial": true}\n')
            verdict_resumed = await play_round(db, 1, round_dir, competition=False, concurrency=2)
            self.assertEqual(verdict_resumed["games"], 4)
            self.assertEqual(read(round_dir / "results.json"), results_raw)
            self.assertTrue((broken_dir / "result.json").is_file())
            report = arena(["--db", str(db), "publish", "1", verdict_resumed["results"]], errors=True)
            self.assertEqual(sum(report["wins"].values()) + report["draws"], 4)

    async def test_play_round_retries_transient_sandbox_supervisor_error(self):
        import judge
        from unittest.mock import patch

        with TemporaryDirectory() as temp:
            home = Path(temp)
            db = home / "season.sqlite"
            cfg = home / "config.json"
            cfg.write_text(json.dumps({
                "players": ["alpha", "beta"],
                "initial_minutes": 30,
                "revision_minutes": 10,
                "games_per_round": 2,
            }), encoding="utf-8")
            arena(["--db", str(db), "init", "--config", str(cfg)], errors=True)
            arena(["--db", str(db), "open"], errors=True)
            for name, deck in (("alpha", "elves"), ("beta", "goblins")):
                cand = home / f"cand-{name}"
                shutil.copytree(ROOT / "starter", cand, ignore=shutil.ignore_patterns("__pycache__"))
                shutil.copyfile(ROOT / "src" / "fixtures" / f"{deck}.json", cand / "deck.json")
                arena(["--db", str(db), "submit", "1", name, str(cand)], errors=True)
            arena(["--db", str(db), "freeze", "1", "--early"], errors=True)

            real_play = judge.play
            calls = {"n": 0}

            async def flaky_play(stage, out, *, competition=True):
                calls["n"] += 1
                if calls["n"] == 1:
                    out.mkdir(parents=True, exist_ok=True)
                    (out / "trace.jsonl").write_bytes(b'{"partial": true}\n')
                    raise RuntimeError("sandbox supervisor did not shut down")
                return await real_play(stage, out, competition=competition)

            with patch.object(judge, "play", side_effect=flaky_play):
                verdict = await play_round(db, 1, home / "round-1", competition=False, concurrency=1)
            self.assertEqual(calls["n"], 3)
            self.assertEqual(verdict["games"], 2)


if __name__ == "__main__":
    unittest.main()
