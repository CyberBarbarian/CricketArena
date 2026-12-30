"""Tests for 2-seat (1v1) Commander support and candidate-only practice diagnostics."""
import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arena import ROOT, encode, main as arena, package, read
from fixtures.exercise import DECKS, stage_fixture
from judge import ENGINE, digest, play, play_round, public_lines, replay, snapshot
from portal import data as portal_data, export as portal_export
from practice import practice
from sandbox import isolated


def _make_candidate(dest: Path, fixture_deck: str = "elves", bot_code: str | None = None):
    shutil.copytree(ROOT / "starter", dest, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(ROOT / "src" / "fixtures" / f"{fixture_deck}.json", dest / "deck.json")
    if bot_code is not None:
        (dest / "bot" / "main.py").write_text(bot_code, encoding="utf-8")
    return dest


class TwoSeatArenaTests(unittest.TestCase):
    def test_2seat_init_void_and_freeze_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "season.sqlite"
            cfg_path = root / "season.json"

            # Reject invalid player count (3) and games_per_round not divisible by 2.
            cfg_path.write_text(json.dumps({
                "players": ["a", "b", "c"],
                "initial_minutes": 30,
                "revision_minutes": 10,
                "games_per_round": 6,
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                arena(["--db", str(db), "init", "--config", str(cfg_path)], errors=True)

            cfg_path.write_text(json.dumps({
                "players": ["alpha", "beta"],
                "initial_minutes": 30,
                "revision_minutes": 10,
                "games_per_round": 3,
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                arena(["--db", str(db), "init", "--config", str(cfg_path)], errors=True)

            # Valid 2-player season with 4 games per round (2 full rotation cycles).
            cfg_path.write_text(json.dumps({
                "players": ["alpha", "beta"],
                "initial_minutes": 30,
                "revision_minutes": 10,
                "games_per_round": 4,
            }), encoding="utf-8")
            cfg = arena(["--db", str(db), "init", "--config", str(cfg_path)], errors=True)
            self.assertEqual(cfg["players"], ["alpha", "beta"])

            deadline = arena(["--db", str(db), "open"], errors=True)["deadline_unix"]
            cand_a = _make_candidate(root / "a", "elves")
            cand_b = _make_candidate(root / "b", "goblins")

            arena(["--db", str(db), "submit", "1", "alpha", str(cand_a)], errors=True)
            with self.assertRaisesRegex(ValueError, "need two"):
                arena(["--db", str(db), "freeze", "1", "--early"], errors=True)

            # Void incomplete expired 2-player round.
            with patch("arena.time.time", return_value=deadline):
                voided = arena(["--db", str(db), "void", "1"], errors=True)
            self.assertEqual(voided["state"], "void")
            self.assertEqual(voided["missing"], ["beta"])

            # Open round 2, submit both players, freeze, verify seat swaps every pair of games.
            arena(["--db", str(db), "open"], errors=True)
            arena(["--db", str(db), "submit", "2", "alpha", str(cand_a)], errors=True)
            arena(["--db", str(db), "submit", "2", "beta", str(cand_b)], errors=True)
            plan = arena(["--db", str(db), "freeze", "2", "--early"], errors=True)
            self.assertEqual(len(plan["games"]), 4)
            for block in (plan["games"][0:2], plan["games"][2:4]):
                self.assertEqual(len(block[0]["seats"]), 2)
                self.assertEqual(len(block[1]["seats"]), 2)
                self.assertEqual(block[0]["seats"][::-1], block[1]["seats"])


@unittest.skipUnless(ENGINE.exists(), "build Rust engine first")
class OneVOneAndDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_1v1_play_round_replay_and_portal(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            db = home / "season.sqlite"
            cfg_path = home / "config.json"
            cfg_path.write_text(json.dumps({
                "title": "1v1 Mirror Trial",
                "players": ["alpha", "beta"],
                "initial_minutes": 30,
                "revision_minutes": 10,
                "games_per_round": 2,
            }), encoding="utf-8")
            arena(["--db", str(db), "init", "--config", str(cfg_path)], errors=True)
            arena(["--db", str(db), "open"], errors=True)
            cand_a = _make_candidate(home / "cand_a", "elves")
            cand_b = _make_candidate(home / "cand_b", "goblins")
            arena(["--db", str(db), "submit", "1", "alpha", str(cand_a)], errors=True)
            arena(["--db", str(db), "submit", "1", "beta", str(cand_b)], errors=True)
            plan = arena(["--db", str(db), "freeze", "1", "--early"], errors=True)
            self.assertEqual(plan["games"][0]["seats"][::-1], plan["games"][1]["seats"])

            round_dir = home / "round-1"
            verdict = await play_round(db, 1, round_dir, competition=True)
            self.assertEqual(verdict["games"], 2)
            report = arena(["--db", str(db), "publish", "1", verdict["results"]], errors=True)
            self.assertEqual(set(report["wins"]), {"alpha", "beta"})
            self.assertEqual(sum(report["wins"].values()) + report["draws"], 2)

            for g in plan["games"]:
                gdir = round_dir / g["id"]
                self.assertFalse((gdir / "diagnostics.json").exists())
                timeline = read(gdir / "timeline.json")
                self.assertTrue(timeline)
                for frame in timeline:
                    self.assertEqual(len(frame["life"]), 2)
                    self.assertEqual(len(frame["board"]), 2)
                verified = await replay(gdir / "trace.jsonl")
                self.assertGreater(verified["verified_steps"], 0)

            exported = portal_data(home)
            self.assertEqual(exported["players"], ["alpha", "beta"])
            self.assertEqual(len(exported["rounds"][0]["timelines"]), 2)
            index_html = portal_export(home)
            self.assertTrue(index_html.is_file())
            self.assertTrue((home / "CricketArena.html").is_file())
            data_js = (index_html.parent / "data.js").read_bytes()
            self.assertIn(b'"alpha"', data_js)
            self.assertIn(b'"beta"', data_js)
            self.assertNotIn(b"main.py", data_js)

    async def test_1v1_practice_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cand = _make_candidate(root / "cand", "elves")

            with self.assertRaises(ValueError):
                await practice(cand, root / "bad-seat", seed=42, seat=2, seats=2)
            with self.assertRaises(ValueError):
                await practice(cand, root / "bad-count", seed=42, seat=0, seats=3)

            res = await practice(cand, root / "out-1v1", seed=42, seat=1, seats=2)
            diag_path = root / "out-1v1" / "diagnostics.json"
            self.assertTrue(diag_path.is_file())
            diag = read(diag_path)
            self.assertEqual(res["diagnostics"], diag)
            self.assertEqual(diag["seat"], 1)
            self.assertEqual(diag["seats_count"], 2)
            self.assertFalse(diag["forfeited"])
            self.assertIsNone(diag["fault"])
            self.assertIn(res["winner"], ("candidate", DECKS[0], None))
            replayed = await replay(root / "out-1v1" / "trace.jsonl")
            self.assertEqual(replayed["verified_steps"], res["steps"])

    async def test_keep_stderr_preserves_sandbox_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            bot = Path(tmp)
            (bot / "main.py").write_text("""
import json, os, socket, sys
def denied(fn):
    try:
        fn()
    except (OSError, MemoryError):
        return True
    return False

print("SANDBOX_STDERR_OK", file=sys.stderr, flush=True)
for line in sys.stdin:
    print(json.dumps([os.getcwd(), os.getpid(),
                      denied(socket.socket), denied(lambda: open('/etc/passwd')),
                      denied(lambda: open('temp', 'w')), denied(lambda: bytearray(280 << 20))]), flush=True)
    break
""", encoding="utf-8")
            async with isolated(bot, keep_stderr=True) as proc:
                proc.stdin.write(b"{}\n")
                await proc.stdin.drain()
                reply = await asyncio.wait_for(proc.stdout.readline(), timeout=5)
                self.assertEqual(reply, b'["/bot", 1, true, true, true, true]\n')
                err = await asyncio.wait_for(proc.stderr.read(), timeout=5)
                self.assertIn(b"SANDBOX_STDERR_OK", err)

            async with isolated(bot, keep_stderr=False) as proc:
                proc.stdin.write(b"{}\n")
                await proc.stdin.drain()
                reply = await asyncio.wait_for(proc.stdout.readline(), timeout=5)
                self.assertEqual(reply, b'["/bot", 1, true, true, true, true]\n')
                err = await asyncio.wait_for(proc.stderr.read(), timeout=5)
                self.assertEqual(err, b"")

    async def test_diagnostics_illegal_action_stderr_and_no_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cand = _make_candidate(root / "bad-action", "elves", bot_code="""
import json, sys
print("CANDIDATE_DIAG_STDERR_LINE", file=sys.stderr, flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req["decision"]["kind"] == "mulligan":
        print(json.dumps({"action": {"kind": "mulligan", "keep": True, "bottom": []}}), flush=True)
    else:
        print("ATTEMPTING_BOGUS_CAST", file=sys.stderr, flush=True)
        print(json.dumps({"action": {"kind": "cast", "card": 999999}}), flush=True)
""")
            out = root / "out-illegal"
            res = await practice(cand, out, seed=42, seat=0, seats=2)
            diag = read(out / "diagnostics.json")
            self.assertEqual(res["diagnostics"], diag)
            self.assertTrue(diag["forfeited"])
            self.assertEqual(diag["seat"], 0)
            self.assertEqual(diag["seats_count"], 2)
            self.assertEqual(res["winner"], DECKS[1])
            self.assertIn("CANDIDATE_DIAG_STDERR_LINE", diag["stderr"])
            self.assertIn("ATTEMPTING_BOGUS_CAST", diag["stderr"])

            fault = diag["fault"]
            self.assertIsNotNone(fault)
            self.assertEqual(fault["fault"], "illegalAction")
            self.assertTrue(fault["engine_error"])
            self.assertEqual(fault["attempted_action"], {"kind": "cast", "card": 999999})
            self.assertIn("999999", fault["attempted_raw"])
            self.assertEqual(fault["prompt"]["seat"], 0)
            self.assertEqual(fault["prompt"]["decision"]["kind"], "priority")
            self.assertGreater(fault["prompt"]["options_count"], 0)
            self.assertTrue(fault["prompt"]["options_sample"])

            # Verify zero leakage of raw events, seed, full view, or opponent hidden info.
            self.assertNotIn("seed", diag)
            self.assertNotIn("seed", fault)
            self.assertNotIn("seed", fault["prompt"])
            self.assertNotIn("events", fault)
            self.assertNotIn("events", fault["prompt"])
            self.assertNotIn("view", fault["prompt"])
            diag_text = (out / "diagnostics.json").read_text(encoding="utf-8")
            self.assertNotIn("Krenko, Mob Boss", diag_text)
            self.assertNotIn("lookedAtHand", diag_text)

    async def test_diagnostics_crash_traceback_and_bounded_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Case 1: Runtime exception crash captures Python traceback.
            crash_cand = _make_candidate(root / "crash", "elves", bot_code="""
import sys
print("PRE_CRASH_NOTE", file=sys.stderr, flush=True)
raise RuntimeError("boom_candidate_crash_42")
""")
            res1 = await practice(crash_cand, root / "out-crash", seed=42, seat=0, seats=2)
            diag1 = res1["diagnostics"]
            self.assertTrue(diag1["forfeited"])
            self.assertIn(diag1["fault"]["fault"], ("ValueError", "BrokenPipeError", "ConnectionResetError"))
            self.assertIn("PRE_CRASH_NOTE", diag1["stderr"])
            self.assertIn("RuntimeError: boom_candidate_crash_42", diag1["stderr"])

            # Case 2: Huge stderr output never deadlocks and is bounded to 32 KiB.
            spam_cand = _make_candidate(root / "spam", "elves", bot_code="""
import sys
sys.stdin.readline()
sys.stderr.write("Z" * 150000 + "\\n")
sys.stderr.flush()
print("not-json", flush=True)
""")
            res2 = await practice(spam_cand, root / "out-spam", seed=42, seat=0, seats=2)
            diag2 = res2["diagnostics"]
            self.assertTrue(diag2["forfeited"])
            self.assertEqual(diag2["fault"]["fault"], "JSONDecodeError")
            self.assertEqual(diag2["fault"]["attempted_raw"], "not-json")
            self.assertLessEqual(len(diag2["stderr"].encode("utf-8")), 32 * 1024)
            self.assertIn("[stderr truncated]", diag2["stderr"])

            # Case 3: Bad action shape captures attempted_action and error message.
            shape_cand = _make_candidate(root / "shape", "elves", bot_code="""
import sys
sys.stdin.readline()
print('{"action": "not-a-dict"}', flush=True)
""")
            res3 = await practice(shape_cand, root / "out-shape", seed=42, seat=0, seats=2)
            diag3 = res3["diagnostics"]
            self.assertTrue(diag3["forfeited"])
            self.assertEqual(diag3["fault"]["fault"], "ValueError")
            self.assertEqual(diag3["fault"]["engine_error"], "bad action")
            self.assertEqual(diag3["fault"]["attempted_action"], "not-a-dict")

    async def test_practice_positional_compat_and_cli(self):
        import subprocess, sys
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cand = _make_candidate(root / "cand", "elves")
            # Backward-compatible 4-arg positional call defaults to 4 seats.
            res4 = await practice(cand, root / "out-4", 42, 0)
            self.assertEqual(res4["diagnostics"]["seats_count"], 4)
            self.assertEqual(res4["diagnostics"]["seat"], 0)
            self.assertFalse(res4["diagnostics"]["forfeited"])

            # CLI rejects --seat 2 when --seats 2.
            bad = subprocess.run(
                [sys.executable, str(ROOT / "src" / "practice.py"), str(cand), str(root / "cli-bad"),
                 "--seats", "2", "--seat", "2"],
                capture_output=True, text=True, timeout=15,
            )
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("--seat", bad.stderr)

    async def test_stage_fixture_4seat_and_2seat(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            s2 = root / "s2"
            stage_fixture(s2, 7, seats=2)
            self.assertEqual(read(s2 / "game.json")["seats"], list(DECKS[:2]))
            self.assertEqual(len(read(s2 / "decks.json")), 2)

            s4 = root / "s4"
            stage_fixture(s4, 7)
            self.assertEqual(read(s4 / "game.json")["seats"], list(DECKS))
            self.assertEqual(len(read(s4 / "decks.json")), 4)

            with self.assertRaises(ValueError):
                stage_fixture(root / "bad", 7, seat=2, seats=2)

    async def test_enriched_public_log_commander_damage_and_candidate_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) Candidate actions vs table-wide actions in 2-seat practice.
            cand = _make_candidate(root / "cand", "elves")
            out = root / "out-cand"
            res = await practice(cand, out, seed=42, seat=0, seats=2)
            diag = read(out / "diagnostics.json")
            self.assertEqual(res["diagnostics"], diag)
            self.assertIn("actions_by_seat", res)
            self.assertEqual(set(res["actions_by_seat"]), {"candidate", DECKS[1]})
            self.assertEqual(diag["candidate_actions"], res["actions_by_seat"]["candidate"])
            self.assertEqual(diag["candidate_actions"]["mulligan"], 1)
            self.assertEqual(res["actions"]["mulligan"], 2)
            for kind, total in res["actions"].items():
                seat_sum = sum(m.get(kind, 0) for m in res["actions_by_seat"].values())
                self.assertEqual(seat_sum, total, f"mismatch for action kind {kind}")

            public_log = read(out / "result.json")["games"]["practice"]["public_log"]
            self.assertTrue(any("landPlayed Forest" in line or "landPlayed Mountain" in line for line in public_log))
            self.assertTrue(any("spellCast " in line for line in public_log))
            self.assertTrue(any("attacks x" in line and "[" in line for line in public_log))
            self.assertTrue(any("playerLost (" in line for line in public_log))

            # 2) Real engine game ending via 21 commander damage at positive life (19).
            stage = root / "cmd-stage"
            seat0 = stage / "0"
            seat1 = stage / "1"
            shutil.copytree(ROOT / "starter" / "bot", seat0 / "bot", ignore=shutil.ignore_patterns("__pycache__"))
            (seat0 / "deck.json").write_bytes(encode({
                "commanders": ["Kalakscion, Hunger Tyrant"],
                "main": {"Swamp": 99},
            }))
            (seat1 / "bot").mkdir(parents=True)
            (seat1 / "bot" / "main.py").write_text("""
import json, sys
for line in sys.stdin:
    d = json.loads(line)["decision"]
    k = d["kind"]
    if k == "mulligan":
        act = {"kind": "mulligan", "keep": True, "bottom": []}
    elif k == "declareAttackers":
        act = {"kind": "declareAttackers", "attackers": []}
    elif k == "declareBlockers":
        act = {"kind": "declareBlockers", "blocks": []}
    elif k == "pickCards":
        act = {"kind": "pickCards", "cards": d["options"][:d["min"]]}
    else:
        act = {"kind": "pass"}
    print(json.dumps({"action": act}), flush=True)
""", encoding="utf-8")
            (seat1 / "deck.json").write_bytes(encode({
                "commanders": ["Isamaru, Hound of Konda"],
                "main": {"Plains": 99},
            }))
            decks = [read(seat0 / "deck.json"), read(seat1 / "deck.json")]
            entries = {"kalak": digest(package(seat0)), "goldfish": digest(package(seat1))}
            game = {"id": "cmd-kill", "seed": 11, "seats": ["kalak", "goldfish"], "entries": entries}
            (stage / "game.json").write_bytes(encode({**game, "plan_id": digest(encode(game))}))
            (stage / "decks.json").write_bytes(encode(decks))

            cmd_out = root / "cmd-out"
            info = snapshot(stage)
            cmd_res = await play(stage, cmd_out, competition=False)
            self.assertEqual(cmd_res["winner"], "kalak")
            cmd_log = read(cmd_out / "result.json")["games"]["cmd-kill"]["public_log"]
            self.assertTrue(any("spellCast Kalakscion, Hunger Tyrant" in l for l in cmd_log), cmd_log)
            self.assertTrue(any("attacks x1 [Kalakscion, Hunger Tyrant -> goldfish]" in l for l in cmd_log), cmd_log)
            lost_lines = [l for l in cmd_log if "goldfish playerLost" in l]
            self.assertEqual(len(lost_lines), 1, cmd_log)
            self.assertIn("cmd_dmg=21 Kalakscion, Hunger Tyrant", lost_lines[0])
            self.assertIn("life=19", lost_lines[0])
            # Replay must produce the exact same public_log deterministically.
            verified = await replay(cmd_out / "trace.jsonl", info)
            self.assertEqual(verified["public_log"], cmd_log)


class PublicLogVisibilityTests(unittest.TestCase):
    def test_public_names_and_zero_private_or_facedown_leak(self):
        players = ["alpha", "beta"]
        known = {}
        state = {
            "turn": 4,
            "active": 0,
            "seats": [
                {"seat": 0, "life": 40, "lost": False, "drew_from_empty": False, "poison": 0, "commander_damage": []},
                {"seat": 1, "life": 9, "lost": True, "drew_from_empty": False, "poison": 0,
                 "commander_damage": [{"commander": "Kalakscion, Hunger Tyrant", "damage": 21}]},
            ],
            "view": {
                "viewer": 0,
                "battlefield": [
                    {"id": 10, "name": "Swamp", "faceDown": False},
                    {"id": 11, "name": "Kalakscion, Hunger Tyrant", "faceDown": False},
                    {"id": 12, "name": "", "faceDown": True, "realName": "Secret Morph Creature"},
                    {"id": 13, "name": "Kraum, Ludevic's Opus", "faceDown": False},
                ],
                "stack": [
                    {"source": {"id": 20, "name": "Lightning Bolt", "faceDown": False}, "isSpell": True, "controller": 0},
                    {"source": {"id": 21, "name": "", "faceDown": True, "realName": "Secret FaceDown Spell"}, "isSpell": True, "controller": 0},
                ],
                "seats": [
                    {
                        "id": 0,
                        "life": 40,
                        "hand": [{"id": 90, "name": "Private Hand Card", "faceDown": False}],
                        "knownHand": [{"id": 91, "name": "Peeked Hand Card", "faceDown": False}],
                        "knownLibrary": [[0, {"id": 92, "name": "Scryed Library Card", "faceDown": False}]],
                        "libraryTop": {"id": 93, "name": "Hidden Top Card", "faceDown": False},
                        "graveyard": [{"id": 30, "name": "Polluted Delta", "faceDown": False}],
                        "exile": [{"id": 31, "name": "", "faceDown": True, "realName": "Secret Foretold Card"}],
                        "command": [],
                    },
                    {"id": 1, "life": 9, "graveyard": [], "exile": [], "command": []},
                ],
            },
            "events": [
                {"type": "landPlayed", "player": 0, "card": 10},
                {"type": "spellCast", "player": 0, "card": 20, "targets": [[{"object": 13}]]},
                {"type": "spellCast", "player": 0, "card": 21, "targets": []},
                {"type": "spellCast", "player": 0, "card": 90, "targets": [[{"object": 91}]]},
                {"type": "abilityActivated", "player": 0, "source": 12},
                {"type": "abilityActivated", "player": 0, "source": 31},
                {"type": "abilityActivated", "player": 0, "source": 92},
                {"type": "abilityActivated", "player": 0, "source": 93},
                {"type": "attackersDeclared", "attackers": [[11, {"player": 1}], [12, {"player": 1}]]},
                {"type": "blockersDeclared", "player": 1, "blocks": [[13, 11]]},
                {"type": "playerLost", "player": 1},
            ],
        }
        lines = list(public_lines(state, players, known))
        joined = "\n".join(lines)

        self.assertIn("T4 alpha landPlayed Swamp", lines)
        self.assertIn("T4 alpha spellCast Lightning Bolt -> Kraum, Ludevic's Opus", lines)
        self.assertIn("T4 alpha spellCast Face down", lines)
        # Private-zone IDs 90/91/92/93 must NEVER resolve to their card names!
        self.assertIn("T4 alpha spellCast", lines)
        self.assertIn("T4 alpha abilityActivated Face down", lines)
        self.assertIn("T4 alpha abilityActivated", lines)
        self.assertIn("T4 alpha attacks x2 [Kalakscion, Hunger Tyrant -> beta; Face down -> beta]", lines)
        self.assertIn("T4 beta blocks x1 [Kraum, Ludevic's Opus -> Kalakscion, Hunger Tyrant]", lines)
        self.assertIn("T4 beta playerLost (cmd_dmg=21 Kalakscion, Hunger Tyrant; life=9)", lines)

        for secret in ("Secret Morph Creature", "Secret FaceDown Spell", "Secret Foretold Card",
                       "Private Hand Card", "Peeked Hand Card", "Scryed Library Card", "Hidden Top Card"):
            self.assertNotIn(secret, joined)

        # Follow-up terminal step without view still resolves previously-public object 10 and loss causes.
        terminal = {
            "turn": 5,
            "active": 0,
            "seats": [
                {"seat": 0, "life": 25, "lost": True, "drew_from_empty": True, "poison": 0, "commander_damage": []},
                {"seat": 1, "life": 32, "lost": True, "drew_from_empty": False, "poison": 10, "commander_damage": []},
            ],
            "events": [
                {"type": "abilityActivated", "player": 0, "source": 10},
                {"type": "playerLost", "player": 0},
                {"type": "playerLost", "player": 1},
            ],
        }
        tlines = list(public_lines(terminal, players, known))
        self.assertEqual(tlines, [
            "T5 alpha abilityActivated Swamp",
            "T5 alpha playerLost (empty_library; life=25)",
            "T5 beta playerLost (poison=10; life=32)",
        ])


if __name__ == "__main__":
    unittest.main()
