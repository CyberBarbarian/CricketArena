import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from analytics import extract_development_stats
from arena import ROOT, encode, read
from fixtures.exercise import DECKS
from harness import ContestantBroker, prepare, season_fingerprint
from judge import ENGINE
import league
from league import (
    _install_proactor_exception_handler,
    _is_harmless_proactor_reset,
    cli,
    recover,
)
from portal import data


def _init_two_player_season(home: Path, players=("alice", "bob"), *, latency_comp=True) -> dict:
    home.mkdir(parents=True, exist_ok=True)
    cfg = {
        "players": list(players),
        "initial_minutes": 10,
        "revision_minutes": 5,
        "games_per_round": 2,
        "latency_compensation": latency_comp,
    }
    (home / "config.json").write_bytes(encode(cfg))
    cli(home, "init", "--config", home / "config.json")
    for p in players:
        prepare(home, p, 1, [], seats_count=len(players))
    return cli(home, "open")


def _submit_fixture(home: Path, round_num: int, player: str, deck_name: str, marker: str = "") -> dict:
    work = home / "work" / player
    deck_src = ROOT / "src" / "fixtures" / f"{deck_name}.json"
    shutil.copyfile(deck_src, work / "deck.json")
    if marker:
        main_py = work / "bot" / "main.py"
        main_py.write_text(main_py.read_text(encoding="utf-8") + f"\n# {marker}\n", encoding="utf-8")
    receipt = cli(home, "submit", round_num, player, work)
    (work / f"receipt-{round_num}.json").write_bytes(encode(receipt))
    return receipt


def _make_stage_dir(
    runs_dir: Path,
    name: str,
    src_work: Path,
    *,
    player: str,
    round_num: int,
    deadline_unix: float,
    seats_count: int = 2,
    season_tag: str | None = None,
    broker_url: str = "http://127.0.0.1:9",
    broker_token: str = "dead-token",
    receipt: dict | None = None,
) -> Path:
    stage = runs_dir / name
    shutil.copytree(src_work, stage, ignore=shutil.ignore_patterns("__pycache__"))
    win = {
        "player": player,
        "round": round_num,
        "seats_count": seats_count,
        "minutes": 10,
        "deadline_unix": deadline_unix,
        "broker_url": broker_url,
        "broker_token": broker_token,
    }
    if season_tag is not None:
        win["season_tag"] = season_tag
    (stage / "window.json").write_bytes(encode(win))
    if receipt is not None:
        (stage / f"receipt-{round_num}.json").write_bytes(encode(receipt))
    return stage


def _sample_latency_payload(started: float, observed: float = 420.5, tokens_in: int = 1200, tokens_out: int = 300) -> dict:
    return {
        "started_unix": started,
        "observed_until_unix": started + observed,
        "base_deadline_unix": started + 600,
        "deadline_unix": started + 645.0,
        "observed_seconds": observed,
        "effective_seconds": round(observed - 45.0, 3),
        "threshold": 15,
        "per_wait_cap": 120,
        "seat_cap": 450,
        "attempts": 12,
        "retries": 2,
        "eligible_union": 45.0,
        "credited_seconds": 45.0,
        "tokens": {
            "input_tokens": tokens_in,
            "cached_tokens": 800,
            "output_tokens": tokens_out,
            "reasoning_tokens": 90,
            "total_tokens": tokens_in + tokens_out,
            "usage_events": 10,
        },
        "events": [
            {"start": started + 1.0, "end": started + 30.0, "state": "first"},
            {"start": started + 50.0, "end": started + observed, "state": "first"},
        ],
    }


def _fake_play_round_factory(winner_name: str):
    async def _fake_play_round(db_path, number, destination):
        plan = cli(Path(db_path).parent, "plan", number)
        destination = Path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        games_res = {}
        for g in plan["games"]:
            gdir = destination / g["id"]
            gdir.mkdir(parents=True, exist_ok=True)
            loser = next(p for p in g["seats"] if p != winner_name)
            games_res[g["id"]] = {
                "winner": winner_name,
                "public_log": [
                    f"T1 {g['seats'][0]} plays Forest",
                    f"T5 {loser} playerLost (life=0)",
                ],
            }
            (gdir / "timeline.json").write_bytes(encode([{"step": 1, "turn": 1, "life": [40, 40], "board": [[], []]}]))
            (gdir / "trace.jsonl").write_bytes(
                encode({"game": {**g, "plan_id": plan["plan_id"]}}) + b"\n"
            )
        results_path = destination / "results.json"
        results_path.write_bytes(encode({"plan_id": plan["plan_id"], "games": games_res}))
        return {"games": len(plan["games"]), "results": results_path}

    return _fake_play_round


class LeagueRecoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_recover_dry_run_makes_zero_mutations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season"
            runs_dir = root / "ca-runs"
            runs_dir.mkdir()

            window = _init_two_player_season(home)
            sub_a = _submit_fixture(home, 1, "alice", DECKS[0], marker="v1")
            _submit_fixture(home, 1, "bob", DECKS[1], marker="v1")

            round_dir = home / "round-1"
            round_dir.mkdir(exist_ok=True)
            (round_dir / "alice.latency.json").write_bytes(encode(_sample_latency_payload(time.time() - 500)))

            stage_a = _make_stage_dir(
                runs_dir,
                "ca-seat-aaaa11112222333344445555",
                home / "work" / "alice",
                player="alice",
                round_num=1,
                deadline_unix=window["deadline_unix"],
                season_tag=season_fingerprint(home),
                receipt=sub_a,
            )
            rt_a = runs_dir / "ca-rt-aaaa11112222333344445555"
            rt_a.mkdir()
            (round_dir / "alice.stage.json").write_bytes(encode({
                "player": "alice",
                "round": 1,
                "season_tag": season_fingerprint(home),
                "stage_dir": stage_a.name,
                "runtime_dir": rt_a.name,
            }))

            # Add unsynced new file + newer bot edit inside orphan stage.
            (stage_a / "NOTES.md").write_text("unsynced crash notes\n", encoding="utf-8")
            stage_main = stage_a / "bot" / "main.py"
            orig_main = (home / "work" / "alice" / "bot" / "main.py").read_text(encoding="utf-8")
            stage_main.write_text(orig_main + "\n# unsynced edit\n", encoding="utf-8")
            future_t = time.time() + 10
            os.utime(stage_main, (future_t, future_t))

            summary = await recover(home, dry_run=True, ca_runs_dir=runs_dir)

            self.assertTrue(summary["dry_run"])
            self.assertEqual(summary["round"], 1)
            self.assertEqual(summary["state"], "open")
            self.assertEqual(len(summary["orphans_matched"]), 1)
            self.assertTrue(summary["orphans_matched"][0]["would_sync"])
            self.assertEqual(summary["orphans_synced"], [])
            self.assertEqual(summary["orphans_removed"], [])
            self.assertEqual(summary["receipts_action"], "would_rebuild")
            self.assertEqual(summary["receipts_rebuilt_players"], ["alice", "bob"])
            self.assertTrue(summary["ready_to_settle"])
            self.assertFalse(summary["settled"])

            # Verify zero mutations on disk or SQLite.
            self.assertTrue(stage_a.is_dir())
            self.assertTrue(rt_a.is_dir())
            self.assertTrue((round_dir / "alice.stage.json").is_file())
            self.assertFalse((home / "work" / "alice" / "NOTES.md").exists())
            self.assertEqual((home / "work" / "alice" / "bot" / "main.py").read_text(encoding="utf-8"), orig_main)
            self.assertFalse((round_dir / "receipts.json").exists())
            self.assertEqual(cli(home, "status", 1)["state"], "open")

    async def test_recover_orphan_matching_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            season_a = root / "season-a"
            season_b = root / "season-b"
            runs_dir = root / "ca-runs"
            runs_dir.mkdir()

            win_a = _init_two_player_season(season_a)
            _init_two_player_season(season_b)

            # Force season_b to have the EXACT SAME round-1 deadline as season_a to stress isolation!
            with closing(sqlite3.connect(season_b / "season.sqlite")) as conn, conn:
                conn.execute("UPDATE rounds SET deadline=? WHERE id=1", (win_a["deadline_unix"],))

            sub_a_alice = _submit_fixture(season_a, 1, "alice", DECKS[0], marker="a-alice")
            sub_a_bob = _submit_fixture(season_a, 1, "bob", DECKS[1], marker="a-bob")
            sub_b_alice = _submit_fixture(season_b, 1, "alice", DECKS[2], marker="b-alice")

            round_a_dir = season_a / "round-1"
            round_a_dir.mkdir(exist_ok=True)

            # 1. Matched orphan for season_a/alice (season_tag + stage.json + paired ca-rt-*) with newer work.
            stage_a_alice = _make_stage_dir(
                runs_dir,
                "ca-seat-a11111111111111111111111",
                season_a / "work" / "alice",
                player="alice",
                round_num=1,
                deadline_unix=win_a["deadline_unix"],
                season_tag=season_fingerprint(season_a),
                receipt=sub_a_alice,
            )
            rt_a_alice = runs_dir / "ca-rt-a11111111111111111111111"
            rt_a_alice.mkdir()
            (round_a_dir / "alice.stage.json").write_bytes(encode({
                "player": "alice",
                "round": 1,
                "season_tag": season_fingerprint(season_a),
                "stage_dir": stage_a_alice.name,
                "runtime_dir": rt_a_alice.name,
            }))
            (stage_a_alice / "NOTES.md").write_text("alice recovered notes\n", encoding="utf-8")
            alice_stage_main = stage_a_alice / "bot" / "main.py"
            alice_stage_main.write_text(
                alice_stage_main.read_text(encoding="utf-8") + "\n# alice recovered edit\n",
                encoding="utf-8",
            )
            newer_t = time.time() + 15
            os.utime(alice_stage_main, (newer_t, newer_t))

            # 2. Matched legacy orphan for season_a/bob (no season_tag, valid receipt sha)
            #    where persistent work/bob/bot/main.py is ALREADY strictly newer than stage!
            stage_a_bob = _make_stage_dir(
                runs_dir,
                "ca-seat-a22222222222222222222222",
                season_a / "work" / "bob",
                player="bob",
                round_num=1,
                deadline_unix=win_a["deadline_unix"],
                season_tag=None,
                receipt=sub_a_bob,
            )
            older_t = time.time() - 120
            bob_stage_main = stage_a_bob / "bot" / "main.py"
            bob_stage_main.write_text("# stale bob bot\n", encoding="utf-8")
            os.utime(bob_stage_main, (older_t, older_t))
            bob_persist_main = season_a / "work" / "bob" / "bot" / "main.py"
            bob_persist_main.write_text(
                bob_persist_main.read_text(encoding="utf-8") + "\n# newer persistent bob\n",
                encoding="utf-8",
            )
            os.utime(bob_persist_main, (newer_t, newer_t))

            # 3. Unrelated orphan from season_b (DIFFERENT season_tag, IDENTICAL player/round/deadline!).
            stage_b_alice = _make_stage_dir(
                runs_dir,
                "ca-seat-b11111111111111111111111",
                season_b / "work" / "alice",
                player="alice",
                round_num=1,
                deadline_unix=win_a["deadline_unix"],
                season_tag=season_fingerprint(season_b),
                receipt=sub_b_alice,
            )
            (stage_b_alice / "NOTES.md").write_text("season B private notes\n", encoding="utf-8")

            # 4. Unrelated legacy orphan with different deadline_unix.
            stage_diff_deadline = _make_stage_dir(
                runs_dir,
                "ca-seat-c11111111111111111111111",
                season_b / "work" / "bob",
                player="bob",
                round_num=1,
                deadline_unix=win_a["deadline_unix"] + 777,
                season_tag=None,
            )

            # 5. Unrelated legacy orphan with mismatched receipt sha256 (even with same deadline!).
            stage_bad_sha = _make_stage_dir(
                runs_dir,
                "ca-seat-d11111111111111111111111",
                season_b / "work" / "bob",
                player="bob",
                round_num=1,
                deadline_unix=win_a["deadline_unix"],
                season_tag=None,
                receipt={"player": "bob", "round": 1, "sha256": "deadbeef" * 8, "received_unix": int(time.time())},
            )

            # 6. Unrelated orphan with different round.
            stage_diff_round = _make_stage_dir(
                runs_dir,
                "ca-seat-e11111111111111111111111",
                season_a / "work" / "alice",
                player="alice",
                round_num=2,
                deadline_unix=win_a["deadline_unix"],
                season_tag=season_fingerprint(season_a),
            )

            # 7. Unrelated ca-rt-* not referenced by stage.json.
            rt_unrelated = runs_dir / "ca-rt-ffffffffffffffffffffffff"
            rt_unrelated.mkdir()
            (rt_unrelated / "marker.txt").write_text("do not delete", encoding="utf-8")

            summary = await recover(season_a, no_settle=True, ca_runs_dir=runs_dir)

            # Matched & synced assertions.
            self.assertEqual([m["player"] for m in summary["orphans_matched"]], ["alice", "bob"])
            self.assertEqual([s["player"] for s in summary["orphans_synced"]], ["alice"])
            self.assertEqual(set(summary["orphans_removed"]), {stage_a_alice.name, stage_a_bob.name})

            # season_a/alice got synced files; paired ca-rt-* and stage.json cleaned.
            self.assertEqual((season_a / "work" / "alice" / "NOTES.md").read_text(encoding="utf-8"), "alice recovered notes\n")
            self.assertIn("# alice recovered edit", (season_a / "work" / "alice" / "bot" / "main.py").read_text(encoding="utf-8"))
            self.assertFalse(stage_a_alice.exists())
            self.assertFalse(rt_a_alice.exists())
            self.assertFalse((round_a_dir / "alice.stage.json").exists())

            # season_a/bob was NOT overwritten by older stage, and stale matched stage was removed.
            self.assertIn("# newer persistent bob", bob_persist_main.read_text(encoding="utf-8"))
            self.assertNotIn("# stale bob bot", bob_persist_main.read_text(encoding="utf-8"))
            self.assertFalse(stage_a_bob.exists())

            # ALL unrelated dirs must remain completely untouched!
            for preserved in (stage_b_alice, stage_diff_deadline, stage_bad_sha, stage_diff_round, rt_unrelated):
                self.assertTrue(preserved.is_dir(), f"unrelated dir was touched: {preserved.name}")
            self.assertEqual((stage_b_alice / "NOTES.md").read_text(encoding="utf-8"), "season B private notes\n")
            self.assertEqual((rt_unrelated / "marker.txt").read_text(encoding="utf-8"), "do not delete")

            skipped_reasons = {item["dir"]: item["reason"] for item in summary["orphans_skipped"]}
            self.assertEqual(skipped_reasons[stage_b_alice.name], "season_tag_mismatch")
            self.assertEqual(skipped_reasons[stage_diff_deadline.name], "deadline_mismatch")
            self.assertEqual(skipped_reasons[stage_bad_sha.name], "receipt_sha_mismatch")
            self.assertEqual(skipped_reasons[stage_diff_round.name], "round_mismatch")

    async def test_recover_skips_ambiguous_legacy_orphans_and_live_broker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season"
            runs_dir = root / "ca-runs"
            runs_dir.mkdir()

            window = _init_two_player_season(home)
            # Two ambiguous legacy ca-seat-* dirs for alice (no season_tag, no receipt-1.json, same deadline).
            amb_1 = _make_stage_dir(
                runs_dir,
                "ca-seat-111111111111111111111111",
                home / "work" / "alice",
                player="alice",
                round_num=1,
                deadline_unix=window["deadline_unix"],
                season_tag=None,
            )
            amb_2 = _make_stage_dir(
                runs_dir,
                "ca-seat-222222222222222222222222",
                home / "work" / "alice",
                player="alice",
                round_num=1,
                deadline_unix=window["deadline_unix"],
                season_tag=None,
            )
            (amb_1 / "NOTES.md").write_text("from 1", encoding="utf-8")
            (amb_2 / "NOTES.md").write_text("from 2", encoding="utf-8")

            # One live active broker seat for bob -> must be skipped as broker_active!
            live_stage = runs_dir / "ca-seat-333333333333333333333333"
            shutil.copytree(home / "work" / "bob", live_stage, ignore=shutil.ignore_patterns("__pycache__"))
            with ContestantBroker(
                home,
                1,
                "bob",
                2,
                window["deadline_unix"],
                live_stage,
                home / "work" / "bob",
            ) as broker:
                (live_stage / "window.json").write_bytes(encode({
                    "player": "bob",
                    "round": 1,
                    "seats_count": 2,
                    "minutes": 10,
                    "deadline_unix": window["deadline_unix"],
                    "season_tag": season_fingerprint(home),
                    "broker_url": broker.url,
                    "broker_token": broker.token,
                }))
                (live_stage / "NOTES.md").write_text("live work", encoding="utf-8")

                summary = await recover(home, no_settle=True, ca_runs_dir=runs_dir)

            self.assertEqual(summary["orphans_matched"], [])
            self.assertEqual(summary["orphans_removed"], [])
            self.assertTrue(amb_1.is_dir())
            self.assertTrue(amb_2.is_dir())
            self.assertTrue(live_stage.is_dir())
            self.assertFalse((home / "work" / "alice" / "NOTES.md").exists())
            self.assertFalse((home / "work" / "bob" / "NOTES.md").exists())
            reasons = {item["dir"]: item["reason"] for item in summary["orphans_skipped"]}
            self.assertEqual(reasons[amb_1.name], "ambiguous_multiple_matches")
            self.assertEqual(reasons[amb_2.name], "ambiguous_multiple_matches")
            self.assertEqual(reasons[live_stage.name], "broker_active")
            self.assertEqual(summary["active_brokers"], [live_stage.name])
            self.assertEqual(summary["receipts_action"], "skipped_broker_active")
            self.assertFalse((home / "round-1" / "receipts.json").exists())

    async def test_recover_refuses_settle_and_receipts_when_all_submitted_and_broker_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season"
            runs_dir = root / "ca-runs"
            runs_dir.mkdir()

            window = _init_two_player_season(home)
            _submit_fixture(home, 1, "alice", DECKS[0], marker="live-a")
            _submit_fixture(home, 1, "bob", DECKS[1], marker="live-b")

            live_stage = runs_dir / "ca-seat-444444444444444444444444"
            shutil.copytree(home / "work" / "bob", live_stage, ignore=shutil.ignore_patterns("__pycache__"))
            with ContestantBroker(
                home,
                1,
                "bob",
                2,
                window["deadline_unix"],
                live_stage,
                home / "work" / "bob",
            ) as broker:
                (live_stage / "window.json").write_bytes(encode({
                    "player": "bob",
                    "round": 1,
                    "seats_count": 2,
                    "minutes": 10,
                    "deadline_unix": window["deadline_unix"],
                    "season_tag": season_fingerprint(home),
                    "broker_url": broker.url,
                    "broker_token": broker.token,
                }))

                # Even with all players already submitted and no_settle=False,
                # recover() must NOT rebuild receipts.json or freeze/settle a live round.
                summary = await recover(home, no_settle=False, ca_runs_dir=runs_dir)

            self.assertEqual(summary["active_brokers"], [live_stage.name])
            self.assertEqual(summary["receipts_action"], "skipped_broker_active")
            self.assertFalse((home / "round-1" / "receipts.json").exists())
            self.assertFalse(summary["ready_to_settle"])
            self.assertFalse(summary["settled"])
            self.assertEqual(summary["state"], "open")
            self.assertEqual(data(home)["rounds"][-1]["state"], "open")
            self.assertTrue(live_stage.is_dir())

    async def test_recover_receipts_rebuild_preserve_and_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season"
            runs_dir = root / "ca-runs"
            runs_dir.mkdir()

            _init_two_player_season(home)
            sub_a = _submit_fixture(home, 1, "alice", DECKS[0], marker="r-a")
            sub_b = _submit_fixture(home, 1, "bob", DECKS[1], marker="r-b")
            # Remove bob's work/bob/receipt-1.json to test DB fallback!
            (home / "work" / "bob" / "receipt-1.json").unlink()

            round_dir = home / "round-1"
            round_dir.mkdir(exist_ok=True)
            t0 = time.time() - 500
            (round_dir / "alice.latency.json").write_bytes(encode(_sample_latency_payload(t0, 410.25, 2000, 500)))
            (round_dir / "bob.latency.json").write_bytes(encode(_sample_latency_payload(t0, 380.0, 1500, 250)))

            # 1. Missing receipts.json -> rebuilt with recovered=True and full latency/tokens.
            s1 = await recover(home, no_settle=True, ca_runs_dir=runs_dir)
            self.assertEqual(s1["receipts_action"], "rebuilt")
            self.assertEqual(s1["receipts_rebuilt_players"], ["alice", "bob"])

            rebuilt = read(round_dir / "receipts.json")
            self.assertTrue(rebuilt["alice"]["recovered"])
            self.assertTrue(rebuilt["bob"]["recovered"])
            self.assertNotIn("events", rebuilt["alice"]["latency"])
            self.assertEqual(rebuilt["alice"]["last"]["sha256"], sub_a["sha256"])
            self.assertEqual(rebuilt["bob"]["last"]["sha256"], sub_b["sha256"])
            self.assertEqual(rebuilt["alice"]["elapsed"], 410.25)

            dev_a = extract_development_stats(rebuilt, "alice")
            self.assertEqual(dev_a["tokens"], 2500)
            self.assertEqual(dev_a["credited_seconds"], 45.0)
            self.assertEqual(dev_a["attempts"], 12)
            self.assertEqual(dev_a["retries"], 2)
            self.assertEqual(dev_a["token_breakdown"]["reasoning_tokens"], 90)

            # 2. Existing valid complete receipts.json -> preserved verbatim!
            custom_complete = {
                "alice": {"returncode": 0, "elapsed": 111.0, "restarts": 1, "last": sub_a},
                "bob": {"returncode": 0, "elapsed": 222.0, "restarts": 0, "last": sub_b},
            }
            raw_complete = encode(custom_complete)
            (round_dir / "receipts.json").write_bytes(raw_complete)
            s2 = await recover(home, no_settle=True, ca_runs_dir=runs_dir)
            self.assertEqual(s2["receipts_action"], "preserved")
            self.assertEqual(s2["receipts_rebuilt_players"], [])
            self.assertEqual((round_dir / "receipts.json").read_bytes(), raw_complete)

            # 3. Incomplete receipts.json (only alice present) -> preserve alice, repair only bob!
            partial = {"alice": {"returncode": 0, "elapsed": 111.0, "restarts": 1, "last": sub_a}}
            (round_dir / "receipts.json").write_bytes(encode(partial))
            s3 = await recover(home, no_settle=True, ca_runs_dir=runs_dir)
            self.assertEqual(s3["receipts_action"], "repaired")
            self.assertEqual(s3["receipts_rebuilt_players"], ["bob"])
            repaired = read(round_dir / "receipts.json")
            self.assertEqual(repaired["alice"], partial["alice"])
            self.assertNotIn("recovered", repaired["alice"])
            self.assertTrue(repaired["bob"]["recovered"])
            self.assertEqual(repaired["bob"]["last"]["sha256"], sub_b["sha256"])

    async def test_recover_full_settle_expired_round_and_cli_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season"
            runs_dir = root / "ca-runs"
            runs_dir.mkdir()

            window = _init_two_player_season(home)
            sub_a = _submit_fixture(home, 1, "alice", DECKS[0], marker="full-a")
            # Partial submission check first: only alice submitted -> must NOT settle.
            s_partial = await recover(home, ca_runs_dir=runs_dir)
            self.assertFalse(s_partial["ready_to_settle"])
            self.assertFalse(s_partial["settled"])
            self.assertEqual(s_partial["missing_submissions"], ["bob"])
            self.assertEqual(cli(home, "status", 1)["state"], "open")

            # Now bob submits too, and simulate an expired round (deadline in the past).
            sub_b = _submit_fixture(home, 1, "bob", DECKS[1], marker="full-b")
            past_deadline = int(time.time()) - 120
            with closing(sqlite3.connect(home / "season.sqlite")) as conn, conn:
                conn.execute("UPDATE rounds SET deadline=? WHERE id=1", (past_deadline,))
            self.assertEqual(cli(home, "status", 1)["state"], "expired")

            round_dir = home / "round-1"
            (round_dir / "receipts.json").unlink(missing_ok=True)
            t0 = past_deadline - 600
            (round_dir / "alice.latency.json").write_bytes(encode(_sample_latency_payload(t0, 580.0, 3000, 600)))
            (round_dir / "bob.latency.json").write_bytes(encode(_sample_latency_payload(t0, 590.0, 4000, 700)))

            stage_a = _make_stage_dir(
                runs_dir,
                "ca-seat-999999999999999999999999",
                home / "work" / "alice",
                player="alice",
                round_num=1,
                deadline_unix=past_deadline,
                season_tag=season_fingerprint(home),
                receipt=sub_a,
            )
            (stage_a / "NOTES.md").write_text("expired round notes\n", encoding="utf-8")

            with patch.object(league, "play_round", side_effect=_fake_play_round_factory("alice")):
                summary = await recover(home, ca_runs_dir=runs_dir)

            self.assertEqual(summary["initial_state"], "expired")
            self.assertEqual(summary["state"], "review")
            self.assertTrue(summary["settled"])
            self.assertEqual(summary["wins"], {"alice": 2, "bob": 0})
            self.assertFalse(stage_a.exists())
            self.assertEqual((home / "work" / "alice" / "NOTES.md").read_text(encoding="utf-8"), "expired round notes\n")
            self.assertTrue((round_dir / "review.json").is_file())
            self.assertTrue((round_dir / "analytics.json").is_file())
            self.assertTrue((home / "summary.csv").is_file())
            self.assertTrue((home / "CricketArena.html").is_file())

            analytics = read(round_dir / "analytics.json")
            self.assertEqual(analytics["players"]["alice"]["development"]["tokens"], 3600)
            self.assertEqual(analytics["players"]["bob"]["development"]["tokens"], 4700)

            # Re-running recover on an already-settled review round is an idempotent no-op.
            s_again = await recover(home, ca_runs_dir=runs_dir)
            self.assertTrue(s_again["already_complete"])
            self.assertFalse(s_again["settled"])
            self.assertEqual(s_again["state"], "review")

            # CLI subcommand emits clean JSON on stdout.
            proc = subprocess.run(
                [sys.executable, str(ROOT / "src" / "league.py"), "recover", str(home), "--dry-run", "--ca-runs-dir", str(runs_dir)],
                capture_output=True,
                encoding="utf-8",
                check=True,
            )
            cli_out = json.loads(proc.stdout)
            self.assertEqual(cli_out["state"], "review")
            self.assertTrue(cli_out["already_complete"])
            self.assertEqual(sub_b["player"], "bob")

    @unittest.skipUnless(ENGINE.exists(), "build Rust engine first")
    def test_cli_recover_end_to_end_real_settle_produces_valid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season-e2e"
            runs_dir = root / "ca-runs"
            runs_dir.mkdir()

            window = _init_two_player_season(home, players=("elves", "goblins"), latency_comp=False)
            sub_e = _submit_fixture(home, 1, "elves", "elves", marker="cli-e2e")
            _submit_fixture(home, 1, "goblins", "goblins", marker="cli-e2e")
            stage_e = _make_stage_dir(
                runs_dir,
                "ca-seat-eeeeeeeeeeeeeeeeeeeeeeee",
                home / "work" / "elves",
                player="elves",
                round_num=1,
                deadline_unix=window["deadline_unix"],
                season_tag=season_fingerprint(home),
                receipt=sub_e,
            )
            (stage_e / "NOTES.md").write_text("cli recovered notes\n", encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(ROOT / "src" / "league.py"), "recover", str(home), "--ca-runs-dir", str(runs_dir)],
                capture_output=True,
                encoding="utf-8",
                check=True,
            )
            cli_out = json.loads(proc.stdout)
            self.assertTrue(cli_out["settled"])
            self.assertEqual(cli_out["state"], "review")
            self.assertEqual(cli_out["receipts_action"], "rebuilt")
            self.assertEqual(cli_out["orphans_removed"], [stage_e.name])
            self.assertFalse(stage_e.exists())
            self.assertEqual((home / "work" / "elves" / "NOTES.md").read_text(encoding="utf-8"), "cli recovered notes\n")
            self.assertEqual(data(home)["rounds"][0]["state"], "review")


class ProactorExceptionFilterTests(unittest.TestCase):
    @staticmethod
    def _make_winerror_reset(winerror: int | None):
        exc = ConnectionResetError(10054, "forcibly closed")
        exc.winerror = winerror
        return exc

    def test_is_harmless_proactor_reset_narrow_matching(self):
        class _FakeHandle:
            def __init__(self, cb):
                self._callback = cb

        class _ProactorBasePipeTransport:
            def _call_connection_lost(self, exc):
                pass

        def unrelated_callback():
            pass

        proactor_cb = _ProactorBasePipeTransport()._call_connection_lost
        # Matching WinError 10054 on _ProactorBasePipeTransport._call_connection_lost -> True.
        self.assertTrue(_is_harmless_proactor_reset({
            "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
            "exception": self._make_winerror_reset(10054),
            "handle": _FakeHandle(proactor_cb),
        }))
        # Matching message without handle -> True.
        self.assertTrue(_is_harmless_proactor_reset({
            "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
            "exception": self._make_winerror_reset(10054),
        }))
        # Wrong winerror (10053 or None) -> False.
        self.assertFalse(_is_harmless_proactor_reset({
            "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
            "exception": self._make_winerror_reset(10053),
            "handle": _FakeHandle(proactor_cb),
        }))
        self.assertFalse(_is_harmless_proactor_reset({
            "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
            "exception": self._make_winerror_reset(None),
            "handle": _FakeHandle(proactor_cb),
        }))
        # WinError 10054 from an unrelated callback MUST NOT be suppressed even if message mentions the name.
        self.assertFalse(_is_harmless_proactor_reset({
            "message": "_ProactorBasePipeTransport._call_connection_lost",
            "exception": self._make_winerror_reset(10054),
            "handle": _FakeHandle(unrelated_callback),
        }))
        # Non-ConnectionResetError exceptions MUST NOT be suppressed.
        other_os = OSError("reset")
        other_os.winerror = 10054
        for exc in (other_os, BrokenPipeError("pipe"), RuntimeError("boom"), ValueError("bad")):
            self.assertFalse(_is_harmless_proactor_reset({
                "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
                "exception": exc,
                "handle": _FakeHandle(proactor_cb),
            }))

    @unittest.skipUnless(os.name == "nt", "Windows ProactorEventLoop specific")
    def test_install_proactor_handler_suppresses_only_10054_on_real_loop(self):
        import asyncio.proactor_events as pe

        class _FakeHandle:
            def __init__(self, cb):
                self._callback = cb

        loop = asyncio.ProactorEventLoop()
        try:
            surfaced = []
            loop.set_exception_handler(lambda _l, ctx: surfaced.append(ctx))
            self.assertTrue(_install_proactor_exception_handler(loop))
            first_handler = loop.get_exception_handler()
            # Idempotent re-install must keep the same handler without double wrapping.
            self.assertTrue(_install_proactor_exception_handler(loop))
            self.assertIs(loop.get_exception_handler(), first_handler)

            proactor_method = pe._ProactorBasePipeTransport._call_connection_lost

            # 1. Suppressed harmless Proactor WinError 10054.
            loop.call_exception_handler({
                "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
                "exception": self._make_winerror_reset(10054),
                "handle": _FakeHandle(proactor_method),
            })
            self.assertEqual(surfaced, [])

            # 2. Different winerror surfaces.
            loop.call_exception_handler({
                "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
                "exception": self._make_winerror_reset(10053),
                "handle": _FakeHandle(proactor_method),
            })
            # 3. Unrelated callback WinError 10054 surfaces.
            loop.call_exception_handler({
                "message": "Exception in callback user_cb()",
                "exception": self._make_winerror_reset(10054),
                "handle": _FakeHandle(lambda: None),
            })
            # 4. General RuntimeError surfaces.
            loop.call_exception_handler({
                "message": "Unhandled task exception",
                "exception": RuntimeError("real bug"),
            })
            self.assertEqual(len(surfaced), 3)
            self.assertEqual(getattr(surfaced[0]["exception"], "winerror", None), 10053)
            self.assertEqual(getattr(surfaced[1]["exception"], "winerror", None), 10054)
            self.assertIsInstance(surfaced[2]["exception"], RuntimeError)
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
