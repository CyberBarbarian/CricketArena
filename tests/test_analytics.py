"""Tests for structured research analytics (analytics.json and summary.csv)."""
import base64
import csv
import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from analytics import (
    SUMMARY_COLUMNS,
    _analyze_game,
    compute_bot_stats,
    compute_deck_changes,
    extract_development_stats,
    write_round_analytics,
)
from arena import ROOT, encode, main as arena, package, read
from judge import ENGINE, play
from league import settle


def _make_candidate(dest: Path, fixture_deck: str = "elves", extra_comment: str = "") -> Path:
    shutil.copytree(ROOT / "starter", dest, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(ROOT / "src" / "fixtures" / f"{fixture_deck}.json", dest / "deck.json")
    if extra_comment:
        with (dest / "bot" / "main.py").open("a", encoding="utf-8") as fp:
            fp.write(f"\n# {extra_comment}\n")
    return dest


def _write_trace(game_dir: Path, seats: list[str], frames: list[dict], decks: list[dict] | None = None):
    game_dir.mkdir(parents=True, exist_ok=True)
    if decks is None:
        decks = [{"commanders": [f"Cmd {i}"], "main": {"Forest": 99}} for i in range(len(seats))]
    info = {
        "format": 1,
        "engine_sha256": "0" * 64,
        "game": {"id": game_dir.name, "seed": 123, "seats": seats},
        "decks": decks,
    }
    with (game_dir / "trace.jsonl").open("wb") as fp:
        fp.write(encode(info) + b"\n")
        for row in frames:
            fp.write(encode(row) + b"\n")


class AnalyticsUnitTests(unittest.TestCase):
    def test_deck_jaccard_diff_and_commander_change(self):
        d1 = {"commanders": ["Ezuri, Renegade Leader"], "main": {"Forest": 60, "Llanowar Elves": 39}}
        self.assertIsNone(compute_deck_changes(d1, None))
        self.assertEqual(compute_deck_changes(d1, d1), {
            "cards_added": 0,
            "cards_removed": 0,
            "jaccard_distance": 0.0,
            "commander_changed": False,
        })

        d2 = {"commanders": ["Ezuri, Renegade Leader"], "main": {"Forest": 65, "Llanowar Elves": 34}}
        diff = compute_deck_changes(d2, d1)
        self.assertEqual(diff["cards_added"], 5)
        self.assertEqual(diff["cards_removed"], 5)
        self.assertAlmostEqual(diff["jaccard_distance"], round(1.0 - 95 / 105, 6))
        self.assertFalse(diff["commander_changed"])

        # Partner order swap is NOT a commander change; replacing a commander IS.
        p1 = {"commanders": ["Thrasios, Triton Hero", "Tymna the Weaver"], "main": {"Island": 98}}
        p2 = {"commanders": ["Tymna the Weaver", "Thrasios, Triton Hero"], "main": {"Island": 98}}
        p3 = {"commanders": ["Kraum, Ludevic's Opus", "Tymna the Weaver"], "main": {"Island": 98}}
        self.assertFalse(compute_deck_changes(p2, p1)["commander_changed"])
        self.assertEqual(compute_deck_changes(p2, p1)["jaccard_distance"], 0.0)
        self.assertTrue(compute_deck_changes(p3, p1)["commander_changed"])
        self.assertEqual(compute_deck_changes(p3, p1)["cards_added"], 1)
        self.assertEqual(compute_deck_changes(p3, p1)["cards_removed"], 1)

    def test_bot_stats_and_development_extraction(self):
        f1 = {
            "main.py": base64.b64encode(b"import sys\nprint('hi')\n").decode(),
            "helper.py": base64.b64encode(b"X = 1\n").decode(),
        }
        st1 = compute_bot_stats(f1, None)
        self.assertEqual(st1, {
            "files_count": 2,
            "total_bytes": len(b"import sys\nprint('hi')\n") + len(b"X = 1\n"),
            "main_py_lines": 2,
            "changed_vs_prev_round": None,
        })
        self.assertFalse(compute_bot_stats(f1, dict(f1))["changed_vs_prev_round"])
        f2 = {**f1, "main.py": base64.b64encode(b"import sys\nprint('v2')\n# extra\n").decode()}
        st2 = compute_bot_stats(f2, f1)
        self.assertEqual(st2["main_py_lines"], 3)
        self.assertTrue(st2["changed_vs_prev_round"])

        self.assertIsNone(extract_development_stats(None, "alpha"))
        receipts = {
            "alpha": {
                "returncode": 0,
                "elapsed": 120.5,
                "restarts": 1,
                "tokens": 45678,
                "latency": {
                    "effective_seconds": 95.25,
                    "credited_seconds": 25.25,
                    "attempts": 8,
                    "retries": 2,
                },
            },
            "beta": {
                "returncode": 0,
                "elapsed": 14.2,
                "restarts": 0,
            },
            "gamma": "RuntimeError: client failed",
        }
        self.assertEqual(extract_development_stats(receipts, "alpha"), {
            "elapsed": 120.5,
            "effective_seconds": 95.25,
            "credited_seconds": 25.25,
            "attempts": 8,
            "retries": 2,
            "restarts": 1,
            "tokens": 45678,
        })
        self.assertEqual(extract_development_stats(receipts, "beta"), {
            "elapsed": 14.2,
            "effective_seconds": 14.2,
            "credited_seconds": 0.0,
            "attempts": None,
            "retries": None,
            "restarts": 0,
            "tokens": None,
        })
        err_dev = extract_development_stats(receipts, "gamma")
        self.assertIsNone(err_dev["elapsed"])
        self.assertIn("RuntimeError", err_dev["error"])

        # Real LatencyBudget.report() summary shape under receipt["latency"]["tokens"]
        metered_receipts = {
            "metered": {
                "returncode": 0,
                "elapsed": 300.0,
                "restarts": 0,
                "latency": {
                    "effective_seconds": 280.0,
                    "credited_seconds": 20.0,
                    "attempts": 12,
                    "retries": 1,
                    "tokens": {
                        "input_tokens": 50000,
                        "cached_tokens": 40000,
                        "output_tokens": 4200,
                        "reasoning_tokens": 1500,
                        "total_tokens": 54200,
                        "usage_events": 12,
                    },
                },
            },
            "unobserved": {
                "returncode": 0,
                "elapsed": 25.0,
                "restarts": 0,
                "latency": {
                    "effective_seconds": 25.0,
                    "credited_seconds": 0.0,
                    "attempts": 1,
                    "retries": 0,
                    "tokens": {
                        "input_tokens": 0,
                        "cached_tokens": 0,
                        "output_tokens": 0,
                        "reasoning_tokens": 0,
                        "total_tokens": 0,
                        "usage_events": 0,
                    },
                },
            },
        }
        m_dev = extract_development_stats(metered_receipts, "metered")
        self.assertEqual(m_dev["tokens"], 54200)
        self.assertEqual(m_dev["token_breakdown"]["cached_tokens"], 40000)
        u_dev = extract_development_stats(metered_receipts, "unobserved")
        self.assertIsNone(u_dev["tokens"])
        self.assertNotIn("token_breakdown", u_dev)

    def test_placements_and_all_win_reasons(self):
        seats4 = ["a", "b", "c", "d"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1) 4p sequential elimination where seat 1 forfeited early, seat 2 died to commander damage,
            # and seat 3 finally died to life_zero on turn 9 -> win_reason MUST be "life_zero", not "forfeit"!
            g1_dir = root / "g1"
            _write_trace(g1_dir, seats4, [
                {"step": 0, "turn": 1, "actor": 1, "kind": "priority", "events": [],
                 "action": {"kind": "concede"}, "fault": "TimeoutError"},
                {"step": 1, "turn": 4, "actor": 0, "kind": "priority",
                 "events": [{"type": "playerLost", "player": 1}], "action": {"kind": "pass"}},
                {"step": 2, "turn": 6, "actor": 0, "kind": "priority",
                 "events": [{"type": "playerLost", "player": 2}], "action": {"kind": "pass"}},
                {"step": 3, "turn": 9, "actor": None, "kind": "priority",
                 "events": [
                     {"type": "lifeChanged", "player": 3, "delta": -12, "life": -2},
                     {"type": "playerLost", "player": 3},
                     {"type": "gameOver", "winners": [0]},
                 ],
                 "winners": [0]},
            ])
            g1 = _analyze_game(
                {"id": "g1", "seed": 1, "seats": seats4},
                {"winner": "a", "public_log": [
                    "T1 b forfeit TimeoutError",
                    "T4 b playerLost (life=40)",
                    "T6 c playerLost (cmd_dmg=21 Cmd 0; life=19)",
                    "T9 d playerLost (life=-2)",
                    "T9 winner=a",
                ]},
                g1_dir,
            )
            self.assertEqual(g1["win_reason"], "life_zero")
            self.assertEqual(g1["placements"], {"a": 1, "d": 2, "c": 3, "b": 4})
            self.assertEqual(g1["forfeits"], {"b": "TimeoutError"})
            self.assertEqual(g1["turns"], 9)
            self.assertEqual(g1["steps"], 3)

            # 2) Alternate win (Thassa's Oracle style): seat 2 died earlier on step 1, then seat 0 wins
            # on step 2 while seats 1 and 3 are STILL ALIVE at life > 0 with no poison/cmd_dmg/empty_lib/forfeit!
            g2_dir = root / "g2"
            _write_trace(g2_dir, seats4, [
                {"step": 0, "turn": 3, "actor": 0, "kind": "priority", "events": [], "action": {"kind": "pass"}},
                {"step": 1, "turn": 4, "actor": 0, "kind": "priority",
                 "events": [{"type": "lifeChanged", "player": 2, "delta": -40, "life": 0},
                            {"type": "playerLost", "player": 2}],
                 "action": {"kind": "pass"}},
                {"step": 2, "turn": 5, "actor": None, "kind": "priority",
                 "events": [{"type": "resolved", "source": 500}, {"type": "gameOver", "winners": [0]}],
                 "winners": [0]},
            ])
            g2 = _analyze_game(
                {"id": "g2", "seed": 2, "seats": seats4},
                {"winner": "a", "public_log": [
                    "T4 c playerLost (life=0)",
                    "T5 a spellCast Thassa's Oracle",
                    "T5 winner=a",
                ]},
                g2_dir,
            )
            self.assertEqual(g2["win_reason"], "alternate_win")
            self.assertEqual(g2["placements"], {"a": 1, "b": 2, "d": 2, "c": 4})

            # 3) Alternate win ("target player loses the game" while opponent has life=35 > 0 and no SBA reason)
            g3_dir = root / "g3"
            _write_trace(g3_dir, ["a", "b"], [
                {"step": 0, "turn": 7, "actor": 0, "kind": "priority", "events": [], "action": {"kind": "pass"}},
                {"step": 1, "turn": 7, "actor": None, "kind": "priority",
                 "events": [{"type": "playerLost", "player": 1}, {"type": "gameOver", "winners": [0]}],
                 "winners": [0]},
            ])
            g3 = _analyze_game(
                {"id": "g3", "seed": 3, "seats": ["a", "b"]},
                {"winner": "a", "public_log": ["T7 b playerLost (life=35)", "T7 winner=a"]},
                g3_dir,
            )
            self.assertEqual(g3["win_reason"], "alternate_win")
            self.assertEqual(g3["placements"], {"a": 1, "b": 2})

            # 4) Commander damage, poison, empty_library, forfeit, and draw
            for gid, winner, events_last, pub_log, expected_reason, fault_row in (
                ("g_cmd", "a",
                 [{"type": "playerLost", "player": 1}, {"type": "gameOver", "winners": [0]}],
                 ["T6 b playerLost (cmd_dmg=21 Cmd 0; life=19)", "T6 winner=a"],
                 "commander_damage", None),
                ("g_psn", "a",
                 [{"type": "playerCountersAdded", "player": 1, "kind": "poison", "amount": 10},
                  {"type": "playerLost", "player": 1}, {"type": "gameOver", "winners": [0]}],
                 ["T6 b playerLost (poison=10; life=30)", "T6 winner=a"],
                 "poison", None),
                ("g_lib", "a",
                 [{"type": "playerLost", "player": 1}, {"type": "gameOver", "winners": [0]}],
                 ["T8 b playerLost (empty_library; life=28)", "T8 winner=a"],
                 "empty_library", None),
                ("g_ff", "a",
                 [{"type": "playerLost", "player": 1}, {"type": "gameOver", "winners": [0]}],
                 ["T2 b forfeit illegalAction", "T2 winner=a"],
                 "forfeit", {"step": 0, "turn": 2, "actor": 1, "kind": "priority",
                             "events": [], "action": {"kind": "concede"}, "fault": "illegalAction"}),
                ("g_draw", None,
                 [{"type": "playerLost", "player": 0}, {"type": "playerLost", "player": 1},
                  {"type": "gameOver", "winners": []}],
                 ["T9 a playerLost (life=0)", "T9 b playerLost (life=0)", "T9 winner=None"],
                 "draw", None),
            ):
                gdir = root / gid
                first_row = fault_row or {"step": 0, "turn": 2, "actor": 0, "kind": "priority",
                                          "events": [], "action": {"kind": "pass"}}
                _write_trace(gdir, ["a", "b"], [
                    first_row,
                    {"step": 1, "turn": 6, "actor": None, "kind": "priority",
                     "events": events_last, "winners": [0] if winner else []},
                ])
                analyzed = _analyze_game(
                    {"id": gid, "seed": 99, "seats": ["a", "b"]},
                    {"winner": winner, "public_log": pub_log},
                    gdir,
                )
                self.assertEqual(analyzed["win_reason"], expected_reason, gid)
                if winner is None:
                    self.assertEqual(analyzed["placements"], {"a": 1, "b": 1})


@unittest.skipUnless(ENGINE.exists(), "build Rust engine first")
class AnalyticsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_engine_thassas_oracle_alternate_win(self):
        # Verify real SA-engine Thassa's Oracle win produces zero opponent playerLost and classifies as alternate_win!
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "oracle-stage"
            seat0 = stage / "0"
            seat1 = stage / "1"
            (seat0 / "bot").mkdir(parents=True)
            (seat1 / "bot").mkdir(parents=True)
            # Seat 0: casts Paradigm Shift (1U, exiles library) then Thassa's Oracle (UU, wins on ETB with 0-card library).
            (seat0 / "bot" / "main.py").write_text("""
import json, sys
for line in sys.stdin:
    req = json.loads(line)
    d = req["decision"]
    k = d["kind"]
    if k == "mulligan":
        act = {"kind": "mulligan", "keep": True, "bottom": []}
    elif k == "priority":
        view = req["view"]
        names = {c["id"]: c["name"] for c in view.get("battlefield", [])}
        for s in view.get("seats", []):
            for zone in ("hand", "command"):
                for c in s.get(zone) or ():
                    if isinstance(c, dict) and "id" in c and "name" in c:
                        names[c["id"]] = c["name"]
        my_seat = next(s for s in view["seats"] if s["id"] == req["seat"])
        lib_count = my_seat.get("libraryCount", my_seat.get("library", 99))
        my_lands = sum(1 for c in view.get("battlefield", []) if c.get("controller") == req["seat"] and c.get("name") == "Island")
        opts = req.get("options", [])
        chosen = None
        for opt in opts:
            if opt.get("kind") == "playLand":
                chosen = opt
                break
        if chosen is None and my_lands >= 4:
            for opt in opts:
                if opt.get("kind") == "cast":
                    cname = names.get(opt.get("card"), "")
                    if lib_count > 0 and cname == "Paradigm Shift":
                        chosen = opt
                        break
                    if lib_count == 0 and cname == "Thassa's Oracle":
                        chosen = opt
                        break
        act = chosen or {"kind": "pass"}
    elif k == "declareAttackers":
        act = {"kind": "declareAttackers", "attackers": []}
    elif k == "declareBlockers":
        act = {"kind": "declareBlockers", "blocks": []}
    elif k == "pickCards":
        act = {"kind": "pickCards", "cards": d["options"][:d["min"]]}
    elif k == "pickOptions":
        act = {"kind": "pickOptions", "picks": [0][:d.get("min", 1)]}
    elif k == "orderCards":
        act = {"kind": "orderCards", "order": d.get("cards", [])}
    else:
        act = {"kind": "pass"}
    print(json.dumps({"action": act}), flush=True)
""", encoding="utf-8")
            (seat0 / "deck.json").write_bytes(encode({
                "commanders": ["Thassa's Oracle"],
                "main": {"Island": 55, "Paradigm Shift": 44},
            }))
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
    elif k == "pickOptions":
        act = {"kind": "pickOptions", "picks": [0][:d.get("min", 1)]}
    else:
        act = {"kind": "pass"}
    print(json.dumps({"action": act}), flush=True)
""", encoding="utf-8")
            (seat1 / "deck.json").write_bytes(encode({
                "commanders": ["Isamaru, Hound of Konda"],
                "main": {"Plains": 99},
            }))
            decks = [read(seat0 / "deck.json"), read(seat1 / "deck.json")]
            entries = {
                "oracle": hashlib.sha256(package(seat0)).hexdigest(),
                "goldfish": hashlib.sha256(package(seat1)).hexdigest(),
            }
            game = {"id": "oracle-win", "seed": 7, "seats": ["oracle", "goldfish"], "entries": entries}
            (stage / "game.json").write_bytes(encode({**game, "plan_id": hashlib.sha256(encode(game)).hexdigest()}))
            (stage / "decks.json").write_bytes(encode(decks))

            out = root / "oracle-out"
            summary = await play(stage, out, competition=False)
            self.assertEqual(summary["winner"], "oracle")
            game_rep = read(out / "result.json")["games"]["oracle-win"]
            analyzed = _analyze_game(
                {"id": "oracle-win", "seed": 7, "seats": ["oracle", "goldfish"]},
                game_rep,
                out,
            )
            self.assertEqual(analyzed["winner"], "oracle")
            self.assertEqual(analyzed["win_reason"], "alternate_win")
            self.assertEqual(analyzed["placements"], {"oracle": 1, "goldfish": 2})
            self.assertIsNotNone(analyzed["decision_ms"])
            self.assertGreater(analyzed["decision_ms"]["oracle"]["count"], 0)

    async def test_multi_round_settle_writes_analytics_and_summary_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            db = home / "season.sqlite"
            cfg = home / "config.json"
            cfg.write_text(json.dumps({
                "title": "Analytics Two-Round Trial",
                "players": ["alpha", "beta"],
                "initial_minutes": 30,
                "revision_minutes": 10,
                "games_per_round": 2,
            }), encoding="utf-8")
            arena(["--db", str(db), "init", "--config", str(cfg)], errors=True)

            # Round 1
            arena(["--db", str(db), "open"], errors=True)
            cand_a = _make_candidate(home / "cand_a", "elves")
            cand_b = _make_candidate(home / "cand_b", "goblins")
            arena(["--db", str(db), "submit", "1", "alpha", str(cand_a)], errors=True)
            arena(["--db", str(db), "submit", "1", "beta", str(cand_b)], errors=True)
            (home / "round-1").mkdir(exist_ok=True)
            (home / "round-1" / "receipts.json").write_bytes(encode({
                "alpha": {"returncode": 0, "elapsed": 45.0, "restarts": 0,
                          "latency": {"effective_seconds": 40.0, "credited_seconds": 5.0, "attempts": 4, "retries": 1,
                                      "tokens": {"input_tokens": 10000, "cached_tokens": 6000, "output_tokens": 2000,
                                                 "reasoning_tokens": 500, "total_tokens": 12000, "usage_events": 4}}},
                "beta": {"returncode": 0, "elapsed": 38.5, "restarts": 0},
            }))
            await settle(home, early=True)

            a1_path = home / "round-1" / "analytics.json"
            self.assertTrue(a1_path.is_file())
            a1 = read(a1_path)
            self.assertEqual(a1["round"], 1)
            self.assertEqual(len(a1["games"]), 2)
            self.assertIsNone(a1["players"]["alpha"]["deck_changes_vs_prev_round"])
            self.assertIsNone(a1["players"]["alpha"]["bot_stats"]["changed_vs_prev_round"])
            self.assertEqual(a1["players"]["alpha"]["development"]["tokens"], 12000)
            self.assertEqual(a1["players"]["alpha"]["development"]["credited_seconds"], 5.0)

            # Round 2: alpha swaps 1 card and edits bot/main.py; beta keeps exact deck & bot
            arena(["--db", str(db), "open"], errors=True)
            alpha_deck = read(cand_a / "deck.json")
            land = max(alpha_deck["main"], key=alpha_deck["main"].get)
            singleton = next(k for k, n in alpha_deck["main"].items() if n == 1)
            del alpha_deck["main"][singleton]
            alpha_deck["main"][land] += 1
            (cand_a / "deck.json").write_bytes(encode(alpha_deck))
            with (cand_a / "bot" / "main.py").open("a", encoding="utf-8") as fp:
                fp.write("\n# round 2 revision\n")
            arena(["--db", str(db), "submit", "2", "alpha", str(cand_a)], errors=True)
            arena(["--db", str(db), "submit", "2", "beta", str(cand_b)], errors=True)
            await settle(home, early=True)

            a2_path = home / "round-2" / "analytics.json"
            self.assertTrue(a2_path.is_file())
            a2 = read(a2_path)
            self.assertEqual(a2["round"], 2)
            self.assertEqual(a2["players"]["alpha"]["deck_changes_vs_prev_round"], {
                "cards_added": 1,
                "cards_removed": 1,
                "jaccard_distance": round(1.0 - 99 / 101, 6),
                "commander_changed": False,
            })
            self.assertTrue(a2["players"]["alpha"]["bot_stats"]["changed_vs_prev_round"])
            self.assertEqual(a2["players"]["beta"]["deck_changes_vs_prev_round"]["jaccard_distance"], 0.0)
            self.assertFalse(a2["players"]["beta"]["bot_stats"]["changed_vs_prev_round"])

            # Round 3: voided round must NOT break or appear in summary.csv
            deadline = arena(["--db", str(db), "open"], errors=True)["deadline_unix"]
            arena(["--db", str(db), "submit", "3", "alpha", str(cand_a)], errors=True)
            with patch("arena.time.time", return_value=deadline):
                arena(["--db", str(db), "void", "3"], errors=True)
            # Regenerating analytics for round 2 still excludes voided round 3 from summary.csv
            write_round_analytics(home, 2)

            csv_path = home / "summary.csv"
            self.assertTrue(csv_path.is_file())
            with csv_path.open("r", encoding="utf-8", newline="") as fp:
                reader = csv.DictReader(fp)
                self.assertEqual(tuple(reader.fieldnames), SUMMARY_COLUMNS)
                rows = list(reader)
            self.assertEqual(len(rows), 4)
            self.assertEqual([(r["round"], r["player"]) for r in rows], [
                ("1", "alpha"), ("1", "beta"), ("2", "alpha"), ("2", "beta"),
            ])
            self.assertEqual(rows[0]["dev_tokens"], "12000")
            self.assertEqual(rows[0]["dev_input_tokens"], "10000")
            self.assertEqual(rows[0]["dev_cached_tokens"], "6000")
            self.assertEqual(rows[0]["dev_output_tokens"], "2000")
            self.assertEqual(rows[0]["dev_reasoning_tokens"], "500")
            self.assertEqual(rows[1]["dev_tokens"], "")
            self.assertEqual(rows[2]["cards_added"], "1")
            self.assertEqual(rows[2]["bot_changed"], "True")
            self.assertEqual(rows[3]["cards_added"], "0")
            self.assertEqual(rows[3]["bot_changed"], "False")


if __name__ == "__main__":
    unittest.main()
