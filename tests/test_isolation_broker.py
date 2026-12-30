import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from arena import ROOT, encode, package, read
from harness import (
    ContestantBroker,
    TASK,
    _make_ephemeral_dir,
    _rmtree_retry,
    _sync_back,
    build_client_env,
    command,
    develop,
    prepare,
)
from judge import ENGINE
from league import cli, conduct
from portal import data


def _http_json(url: str, *, method: str = "GET", headers: dict | None = None, payload=None, timeout: int = 30):
    hdrs = dict(headers or {})
    body = None
    if payload is not None:
        hdrs.setdefault("Content-Type", "application/json")
        body = encode(payload)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        exc.close()
        return exc.code, json.loads(raw.decode("utf-8"))


def _starter_payload():
    deck = read(ROOT / "starter/deck.json")
    files = {}
    bot_dir = ROOT / "starter/bot"
    for p in sorted(bot_dir.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            files[p.relative_to(bot_dir).as_posix()] = base64.b64encode(p.read_bytes()).decode("ascii")
    return {"deck": deck, "files": files}


def _init_2p_season(home: Path, players=("seat-a", "seat-b"), games_per_round=2):
    cfg = {
        "players": list(players),
        "initial_minutes": 10,
        "revision_minutes": 5,
        "games_per_round": games_per_round,
    }
    cfg_path = home / "season-2p.json"
    cfg_path.write_bytes(encode(cfg))
    return cli(home, "init", "--config", cfg_path)


class IsolationAndBrokerTests(unittest.IsolatedAsyncioTestCase):
    async def test_ephemeral_staging_env_scrubbing_and_sync_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            player = _init_2p_season(home, players=("alpha-player", "beta-player"))["players"][0]
            persistent = prepare(home, player, 1, [], seats_count=2)
            window = cli(home, "open")
            window["seats_count"] = 2

            # Verify TASK.md has zero organizer paths, reflects 2-seat format, live opponents, and BOM note.
            task_text = (persistent / "TASK.md").read_text(encoding="utf-8")
            self.assertNotIn(str(ROOT).lower(), task_text.lower())
            self.assertNotIn(str(home).lower(), task_text.lower())
            self.assertIn("seats_count = 2", task_text)
            self.assertIn("arena_cli.py", task_text)
            self.assertIn("card_search.py", task_text)
            self.assertIn("bundled tribal fixture bots", task_text)
            self.assertIn("other live contestant(s)", task_text)
            self.assertIn("UTF-8 BOM", task_text)

            probe_out = home / "probe.json"
            probe_script = f"""import json, os, subprocess, sys
from pathlib import Path
cwd = Path.cwd().resolve()
win = json.loads(Path("window.json").read_text(encoding="utf-8"))
info = {{
    "cwd": str(cwd),
    "parents": [str(p) for p in cwd.parents],
    "temp": os.environ.get("TEMP"),
    "tmp": os.environ.get("TMP"),
    "path": os.environ.get("PATH", ""),
    "env_keys": sorted(os.environ.keys()),
    "window_keys": sorted(win.keys()),
    "window_text": Path("window.json").read_text(encoding="utf-8"),
}}
Path({str(probe_out)!r}).write_text(json.dumps(info), encoding="utf-8")
# Edit contestant files + drafts + oversized junk + platform tamper attempt.
Path("NOTES.md").write_text("round 1 notes\\n", encoding="utf-8")
Path("drafts").mkdir(exist_ok=True)
Path("drafts/idea.txt").write_text("elfball idea", encoding="utf-8")
Path("bot/helper.py").write_text("VALUE = 42\\n", encoding="utf-8")
Path("bot/table.bin").write_bytes(b"T" * (5 * 1024 * 1024))
Path("huge_junk.bin").write_bytes(b"X" * (9 * 1024 * 1024))
Path("TASK.md").write_text("TAMPERED", encoding="utf-8")
subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
"""
            injected_env = {
                "ARENA_HOST_SECRET": "do-not-leak",
                "OPENAI_API_KEY": "sk-fake-openai",
                "ANTHROPIC_API_KEY": "sk-fake-anthropic",
                "DEEPSEEK_API_KEY": "sk-fake-deepseek",
                "PYTHONPATH": str(ROOT),
            }
            with patch.dict(os.environ, injected_env, clear=False):
                result = await develop(
                    home,
                    window,
                    player,
                    [sys.executable, "-c", probe_script],
                    seats_count=2,
                )

            self.assertEqual(result["returncode"], 0)
            self.assertIn("sha256", result["last"])

            info = read(probe_out)
            stage_cwd = Path(info["cwd"])
            temp_dir = Path(info["temp"])

            # Ephemeral staging dir must be outside ROOT and outside home, unguessable, and deleted after develop().
            self.assertFalse(stage_cwd.is_relative_to(ROOT.resolve()))
            self.assertFalse(stage_cwd.is_relative_to(home.resolve()))
            self.assertRegex(stage_cwd.name, r"^ca-seat-[0-9a-f]{24}$")
            self.assertNotIn(player, stage_cwd.name)
            for parent in info["parents"]:
                self.assertNotEqual(Path(parent).resolve(), ROOT.resolve())
                self.assertFalse((Path(parent) / "season.sqlite").exists())
            self.assertFalse(stage_cwd.exists(), "ephemeral stage_dir must be deleted after develop()")
            self.assertFalse(temp_dir.exists(), "ephemeral seat TEMP dir must be deleted after develop()")

            # TEMP must be disjoint from cwd and outside ROOT.
            self.assertNotEqual(temp_dir.resolve(), stage_cwd.resolve())
            self.assertFalse(temp_dir.resolve().is_relative_to(stage_cwd.resolve()))
            self.assertFalse(temp_dir.resolve().is_relative_to(ROOT.resolve()))

            # Scrubbed env must not leak host secrets, API keys, PYTHONPATH, or ROOT in PATH.
            env_keys_upper = {k.upper() for k in info["env_keys"]}
            for forbidden in ("ARENA_HOST_SECRET", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "PYTHONPATH"):
                self.assertNotIn(forbidden, env_keys_upper)
            for path_entry in info["path"].split(os.pathsep):
                if path_entry:
                    self.assertFalse(Path(path_entry).resolve().is_relative_to(ROOT.resolve()))

            # window.json must have zero organizer paths and must NOT persist broker_token back to persistent dir.
            self.assertNotIn(str(ROOT).lower(), info["window_text"].lower())
            self.assertNotIn(str(home).lower(), info["window_text"].lower())
            self.assertFalse((persistent / "window.json").exists())

            # Contestant files synced back (including valid 5 MiB bot/ asset <= 8 MiB arena.LIMIT);
            # oversized (>8 MiB) junk and platform tamper rejected.
            self.assertEqual((persistent / "NOTES.md").read_text(encoding="utf-8"), "round 1 notes\n")
            self.assertEqual((persistent / "drafts/idea.txt").read_text(encoding="utf-8"), "elfball idea")
            self.assertEqual((persistent / "bot/helper.py").read_text(encoding="utf-8"), "VALUE = 42\n")
            self.assertTrue((persistent / "bot/table.bin").is_file())
            self.assertEqual((persistent / "bot/table.bin").stat().st_size, 5 * 1024 * 1024)
            self.assertEqual(read(persistent / "receipt-1.json"), result["last"])
            self.assertFalse((persistent / "huge_junk.bin").exists())
            self.assertNotEqual((persistent / "TASK.md").read_text(encoding="utf-8"), "TAMPERED")

            # Verify bot/ file deletions persist across runs.
            del_result = await develop(
                home,
                window,
                player,
                [sys.executable, "-c", "from pathlib import Path; Path('bot/helper.py').unlink(); Path('bot/table.bin').unlink()"],
                seats_count=2,
            )
            self.assertEqual(del_result["returncode"], 0)
            self.assertFalse((persistent / "bot/helper.py").exists())
            self.assertFalse((persistent / "bot/table.bin").exists())

    def test_sync_back_skips_windows_junction_or_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            persistent = root / "persistent"
            secret_target = root / "secret_dir"
            stage.mkdir()
            persistent.mkdir()
            secret_target.mkdir()
            (secret_target / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")
            (stage / "bot").mkdir()
            (stage / "bot/main.py").write_text("# clean\n", encoding="utf-8")
            link_path = stage / "escaped_link"
            if os.name == "nt":
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link_path), str(secret_target)],
                    check=True,
                    capture_output=True,
                )
            else:
                os.symlink(secret_target, link_path)
            _sync_back(stage, persistent)
            self.assertFalse((persistent / "escaped_link").exists())
            self.assertTrue((persistent / "bot/main.py").is_file())

    def test_broker_auth_cross_seat_rejection_and_status_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p_a, p_b = _init_2p_season(home)["players"]
            dir_a = prepare(home, p_a, 1, [], seats_count=2)
            dir_b = prepare(home, p_b, 1, [], seats_count=2)
            window = cli(home, "open")
            stage_a = home / "stage-a"
            stage_b = home / "stage-b"
            stage_a.mkdir()
            stage_b.mkdir()

            with (
                ContestantBroker(home, 1, p_a, 2, window["deadline_unix"], stage_a, dir_a) as broker_a,
                ContestantBroker(home, 1, p_b, 2, window["deadline_unix"], stage_b, dir_b) as broker_b,
            ):
                # Missing token -> 401
                code, body = _http_json(broker_a.url + "/status")
                self.assertEqual(code, 401)
                self.assertFalse(body["ok"])

                # Bogus token -> 403
                code, body = _http_json(broker_a.url + "/status", headers={"Authorization": "Bearer bogus"})
                self.assertEqual(code, 403)

                # Cross-seat token (Seat B's token against Seat A's broker) -> 403
                code, body = _http_json(broker_a.url + "/status", headers={"Authorization": f"Bearer {broker_b.token}"})
                self.assertEqual(code, 403)

                # Cross-seat token (Seat A's token against Seat B's broker) -> 403
                code, body = _http_json(broker_b.url + "/status", headers={"Authorization": f"Bearer {broker_a.token}"})
                self.assertEqual(code, 403)

                # Origin header rejected -> 403
                code, _ = _http_json(
                    broker_a.url + "/status",
                    headers={"Authorization": f"Bearer {broker_a.token}", "Origin": "http://evil.example"},
                )
                self.assertEqual(code, 403)

                # Spoofed player in body rejected -> 403
                payload = _starter_payload()
                code, _ = _http_json(
                    broker_a.url + "/check",
                    method="POST",
                    headers={"Authorization": f"Bearer {broker_a.token}"},
                    payload={**payload, "player": p_b},
                )
                self.assertEqual(code, 403)

                # Seat B submits; Seat A's /status must NOT expose Seat B's digest.
                code, sub_b = _http_json(
                    broker_b.url + "/submit",
                    method="POST",
                    headers={"Authorization": f"Bearer {broker_b.token}"},
                    payload=payload,
                )
                self.assertEqual(code, 200)
                self.assertTrue(sub_b["ok"])

                code, status_a = _http_json(
                    broker_a.url + "/status",
                    headers={"Authorization": f"Bearer {broker_a.token}"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(status_a["ok"])
                self.assertEqual(status_a["player"], p_a)
                self.assertEqual(status_a["seats_count"], 2)
                self.assertIsNone(status_a["sha256"])
                self.assertNotIn(sub_b["sha256"], json.dumps(status_a))

    def test_broker_check_and_practice_serialization(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p_a = _init_2p_season(home)["players"][0]
            dir_a = prepare(home, p_a, 1, [], seats_count=2)
            window = cli(home, "open")
            stage_a = home / "stage-a"
            stage_a.mkdir()

            active = 0
            max_active = 0
            guard = threading.Lock()
            seen_seats = []

            async def fake_practice(cand_dir, out_dir, seed=42, seat=0, seats=4):
                nonlocal active, max_active
                with guard:
                    active += 1
                    max_active = max(max_active, active)
                    seen_seats.append((seat, seats, seed))
                try:
                    await asyncio.sleep(0.15)
                    out_dir.mkdir(parents=True, exist_ok=False)
                    (out_dir / "trace.jsonl").write_text('{"secret_opponent_hand":["Black Lotus"]}\n', encoding="utf-8")
                    (out_dir / "result.json").write_bytes(encode({
                        "plan_id": "p",
                        "games": {"practice": {"winner": "candidate", "public_log": ["T1 candidate landPlayed"]}},
                    }))
                    diag = {
                        "seat": seat,
                        "seats_count": seats,
                        "winner": "candidate",
                        "turn": 5,
                        "steps": 12,
                        "forfeited": False,
                        "fault": None,
                        "stderr": "hello diag",
                        "candidate_actions": {"pass": 5, "playLand": 2},
                    }
                    (out_dir / "diagnostics.json").write_bytes(encode(diag))
                    return {"winner": "candidate", "turn": 5, "steps": 12, "actions": {"pass": 10},
                            "directory": str(out_dir), "diagnostics": diag}
                finally:
                    with guard:
                        active -= 1

            with ContestantBroker(
                home, 1, p_a, 2, window["deadline_unix"], stage_a, dir_a, practice_fn=fake_practice
            ) as broker:
                hdrs = {"Authorization": f"Bearer {broker.token}"}
                payload = _starter_payload()

                # Valid check passes
                code, res = _http_json(broker.url + "/check", method="POST", headers=hdrs, payload=payload)
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])

                # Helper .py syntax error caught by /check
                bad_syntax = {
                    "deck": payload["deck"],
                    "files": {**payload["files"], "broken.py": base64.b64encode(b"def oops(:\n").decode("ascii")},
                }
                code, res = _http_json(broker.url + "/check", method="POST", headers=hdrs, payload=bad_syntax)
                self.assertEqual(code, 400)
                self.assertFalse(res["ok"])
                self.assertIn("broken.py", res["error"])

                # Out-of-range seat rejected for 2-seat game
                code, res = _http_json(
                    broker.url + "/practice",
                    method="POST",
                    headers=hdrs,
                    payload={**payload, "seed": 7, "seat": 2},
                )
                self.assertEqual(code, 400)
                self.assertIn("0..1", res["error"])

                # 3 concurrent practice calls serialize strictly (max_active == 1) and never leak trace.jsonl or directory.
                results = []
                def _call(seed):
                    results.append(_http_json(
                        broker.url + "/practice",
                        method="POST",
                        headers=hdrs,
                        payload={**payload, "seed": seed, "seat": 1},
                    ))
                threads = [threading.Thread(target=_call, args=(s,)) for s in (11, 12, 13)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                self.assertEqual(len(results), 3)
                self.assertEqual(max_active, 1)
                for code, body in results:
                    self.assertEqual(code, 200)
                    self.assertTrue(body["ok"])
                    self.assertEqual(body["winner"], "candidate")
                    self.assertEqual(body["diagnostics"]["stderr"], "hello diag")
                    self.assertNotIn("directory", body)
                    self.assertNotIn("trace", body)
                    self.assertNotIn("secret_opponent_hand", json.dumps(body))
                self.assertEqual(len(seen_seats), 3)
                self.assertTrue(all(seat == 1 and seats == 2 for seat, seats, _ in seen_seats))

                # Verify arena_cli.py practice prints candidate_actions separately from all-seat actions.
                cli_ws = home / "cli-ws"
                cli_ws.mkdir()
                (cli_ws / "deck.json").write_bytes(encode(payload["deck"]))
                (cli_ws / "bot").mkdir()
                for rel, b64 in payload["files"].items():
                    (cli_ws / "bot" / rel).write_bytes(base64.b64decode(b64))
                (cli_ws / "window.json").write_bytes(encode({
                    "player": p_a,
                    "round": 1,
                    "seats_count": 2,
                    "deadline_unix": window["deadline_unix"],
                    "broker_url": broker.url,
                    "broker_token": broker.token,
                }))
                run = subprocess.run(
                    [sys.executable, str(ROOT / "starter/arena_cli.py"), "--workspace", str(cli_ws), "practice", "--seed", "9", "--seat", "0"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=True,
                )
                self.assertIn("Candidate actions (your seat only): pass=5, playLand=2", run.stdout)
                self.assertIn("Table actions (all seats): pass=10", run.stdout)

                # Verify HTTP 429 wording when > 4 concurrent practice requests flood one contestant.
                flood = []
                threads = [
                    threading.Thread(
                        target=lambda s=s: flood.append(_http_json(
                            broker.url + "/practice",
                            method="POST",
                            headers=hdrs,
                            payload={**payload, "seed": s, "seat": 0},
                        ))
                    )
                    for s in range(20, 27)
                ]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                codes_429 = [body["error"] for code, body in flood if code == 429]
                self.assertTrue(codes_429, f"expected at least one 429 from 7 concurrent requests, got {[c for c, _ in flood]}")
                self.assertIn("for this contestant (practice runs sequentially)", codes_429[0])

    async def test_pre_deadline_grace_auto_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p_a, p_b = _init_2p_season(home)["players"]
            dir_a = prepare(home, p_a, 1, [], seats_count=2)
            dir_b = prepare(home, p_b, 1, [], seats_count=2)
            window = cli(home, "open")
            window["seats_count"] = 2

            # Case 1: Unchanged stage + sleeping past deadline -> MUST NOT auto-submit.
            w_unchanged = dict(window, deadline_unix=time.time() + 1.5)
            res_unchanged = await develop(
                home,
                w_unchanged,
                p_b,
                [sys.executable, "-c", "import time; time.sleep(20)"],
                seats_count=2,
            )
            self.assertNotEqual(res_unchanged["returncode"], 0)
            self.assertNotIn(p_b, cli(home, "status", 1)["entries"])

            # Case 2: Valid edits made on stage + sleeping past deadline -> grace checkpoint auto-submits!
            w_changed = dict(window, deadline_unix=time.time() + 2.2)
            edit_and_hang = (
                "import time; from pathlib import Path; "
                "Path('bot/main.py').write_text(Path('bot/main.py').read_text(encoding='utf-8') + '\\n# grace edit\\n', encoding='utf-8'); "
                "time.sleep(20)"
            )
            res_changed = await develop(
                home,
                w_changed,
                p_a,
                [sys.executable, "-c", edit_and_hang],
                seats_count=2,
            )
            self.assertNotEqual(res_changed["returncode"], 0)
            self.assertIn("sha256", res_changed["last"])
            saved_sha = res_changed["last"]["sha256"]
            self.assertEqual(cli(home, "status", 1)["entries"][p_a], saved_sha)
            self.assertEqual(read(dir_a / "receipt-1.json")["sha256"], saved_sha)

            # Case 3: Valid submission already accepted via broker, then mid-edit broken deck + hang -> preserves prior valid receipt!
            w_corrupt = dict(window, deadline_unix=time.time() + 2.2)
            submit_then_break = (
                "import subprocess, sys, time; from pathlib import Path; "
                "Path('bot/main.py').write_text(Path('bot/main.py').read_text(encoding='utf-8') + '\\n# v2 valid\\n', encoding='utf-8'); "
                "subprocess.run([sys.executable, 'arena_cli.py', 'submit'], check=True); "
                "Path('deck.json').write_text('{broken json', encoding='utf-8'); "
                "time.sleep(20)"
            )
            res_corrupt = await develop(
                home,
                w_corrupt,
                p_a,
                [sys.executable, "-c", submit_then_break],
                seats_count=2,
            )
            self.assertNotEqual(res_corrupt["returncode"], 0)
            self.assertIn("sha256", res_corrupt["last"])
            self.assertNotEqual(res_corrupt["last"]["sha256"], saved_sha)
            self.assertEqual(cli(home, "status", 1)["entries"][p_a], res_corrupt["last"]["sha256"])
            self.assertEqual(read(dir_a / "receipt-1.json")["sha256"], res_corrupt["last"]["sha256"])

            # Case 4: Valid submission already accepted, then SyntaxError in bot/helper.py + hang ->
            # submit_from_stage compiles all bot/*.py and preserves prior valid entry!
            valid_sha = res_corrupt["last"]["sha256"]
            w_bad_helper = dict(window, deadline_unix=time.time() + 2.2)
            submit_then_bad_helper = (
                "import subprocess, sys, time; from pathlib import Path; "
                "Path('deck.json').write_bytes(Path('frozen').parent.joinpath('deck.json').read_bytes()) if False else None; "
                "Path('bot/helper.py').write_text('OK = 1\\n', encoding='utf-8'); "
                "subprocess.run([sys.executable, 'arena_cli.py', 'submit'], check=True); "
                "Path('bot/helper.py').write_text('def broken(:\\n', encoding='utf-8'); "
                "time.sleep(20)"
            )
            # Restore valid starter deck.json on disk before Case 4 (Case 3 broke deck.json in stage).
            (dir_a / "deck.json").write_bytes((ROOT / "starter/deck.json").read_bytes())
            res_helper = await develop(
                home,
                w_bad_helper,
                p_a,
                [sys.executable, "-c", submit_then_bad_helper],
                seats_count=2,
            )
            self.assertNotEqual(res_helper["returncode"], 0)
            self.assertIn("sha256", res_helper["last"])
            self.assertNotEqual(res_helper["last"]["sha256"], valid_sha)
            self.assertEqual(cli(home, "status", 1)["entries"][p_a], res_helper["last"]["sha256"])
            self.assertEqual(read(dir_a / "receipt-1.json")["sha256"], res_helper["last"]["sha256"])

    async def test_in_flight_practice_cancelled_before_develop_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p_a = _init_2p_season(home)["players"][0]
            prepare(home, p_a, 1, [], seats_count=2)
            window = cli(home, "open")
            window["seats_count"] = 2

            # Subtest A: Client fires POST /practice and exits 0.25s later ->
            # broker.close() must cancel and join the in-flight practice before develop() returns.
            started = threading.Event()
            cleaned = threading.Event()

            async def slow_practice(cand_dir, out_dir, seed=42, seat=0, seats=2):
                started.set()
                try:
                    await asyncio.sleep(30)
                finally:
                    cleaned.set()

            fire_and_exit = """import base64, json, threading, time, urllib.request
from pathlib import Path
win = json.loads(Path("window.json").read_text(encoding="utf-8"))
payload = {
    "deck": json.loads(Path("deck.json").read_text(encoding="utf-8")),
    "files": {
        "main.py": base64.b64encode(Path("bot/main.py").read_bytes()).decode("ascii"),
        "sdk.py": base64.b64encode(Path("bot/sdk.py").read_bytes()).decode("ascii"),
    },
    "seed": 42,
    "seat": 0,
}
def send():
    req = urllib.request.Request(
        win["broker_url"] + "/practice",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + win["broker_token"], "Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30).read()
    except Exception:
        pass
t = threading.Thread(target=send, daemon=True)
t.start()
time.sleep(0.35)
"""
            res_early = await develop(
                home,
                window,
                p_a,
                [sys.executable, "-c", fire_and_exit],
                seats_count=2,
                practice_fn=slow_practice,
            )
            self.assertTrue(started.is_set(), "practice_fn should have started before early exit")
            self.assertTrue(cleaned.is_set(), "in-flight practice MUST be cancelled and cleaned up before develop() returns")
            self.assertLess(res_early["elapsed"], 5.0)

            # Subtest B: Client fires POST /practice ~0.8s before deadline and hangs ->
            # practice timeout clamps strictly to deadline (no +5s overhang) and cleans up before develop() returns.
            started_b = threading.Event()
            cleaned_b = threading.Event()

            async def slow_practice_b(cand_dir, out_dir, seed=42, seat=0, seats=2):
                started_b.set()
                try:
                    await asyncio.sleep(30)
                finally:
                    cleaned_b.set()

            fire_and_hang = fire_and_exit.replace("time.sleep(0.35)", "time.sleep(20)")
            w_short = dict(window, deadline_unix=time.time() + 1.2)
            t0 = time.time()
            await develop(
                home,
                w_short,
                p_a,
                [sys.executable, "-c", fire_and_hang],
                seats_count=2,
                practice_fn=slow_practice_b,
            )
            wall = time.time() - t0
            self.assertTrue(started_b.is_set(), "practice_fn should have started before deadline")
            self.assertTrue(cleaned_b.is_set(), "in-flight practice MUST be cancelled before develop() returns on deadline")
            self.assertLess(wall, 4.5, f"develop() hung past deadline ({wall:.2f}s)")

    def test_broker_close_cancels_active_practice_task_at_most_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p_a = _init_2p_season(home)["players"][0]
            dir_a = prepare(home, p_a, 1, [], seats_count=2)
            window = cli(home, "open")
            stage_a = home / "stage-a"
            stage_a.mkdir()

            def _run_case(*, deadline: float, wait_for_cleanup_entry: bool, stay_past_deadline: bool):
                started = threading.Event()
                cleanup_entered = threading.Event()
                cancel_count = 0
                cleanup_completed = False

                async def slow_cleanup_practice(cand_dir, out_dir, seed=42, seat=0, seats=2):
                    nonlocal cancel_count, cleanup_completed
                    started.set()
                    try:
                        await asyncio.sleep(30)
                    finally:
                        cleanup_entered.set()
                        try:
                            sleep_sec = 0.25
                            if stay_past_deadline:
                                sleep_sec = max(0.25, deadline - time.time() + 0.15)
                            await asyncio.sleep(sleep_sec)
                            cleanup_completed = True
                        finally:
                            task = asyncio.current_task()
                            if task is not None:
                                cancel_count = task.cancelling()

                broker = ContestantBroker(
                    home,
                    1,
                    p_a,
                    2,
                    deadline,
                    stage_a,
                    dir_a,
                    practice_fn=slow_cleanup_practice,
                ).start()
                response = []

                def send_practice():
                    try:
                        response.append(
                            _http_json(
                                broker.url + "/practice",
                                method="POST",
                                headers={"Authorization": f"Bearer {broker.token}"},
                                payload={**_starter_payload(), "seed": 7, "seat": 0},
                                timeout=15,
                            )
                        )
                    except Exception as exc:
                        response.append((None, str(exc)))

                req_thread = threading.Thread(target=send_practice, daemon=True)
                req_thread.start()
                try:
                    self.assertTrue(started.wait(timeout=5), "practice_fn did not start in time")
                    if wait_for_cleanup_entry:
                        # Wait until deadline timeout triggers cancellation and task enters finally:,
                        # then call broker.close() during its 0.25s async cleanup.
                        self.assertTrue(cleanup_entered.wait(timeout=5), "deadline timeout did not enter finally: in time")
                    broker.close()
                finally:
                    broker.close()
                    req_thread.join(timeout=5)
                return cancel_count, cleanup_completed

            # Case 1: Repeated broker.close() with ample deadline cancels active task once.
            cancel_count, cleanup_completed = _run_case(
                deadline=window["deadline_unix"],
                wait_for_cleanup_entry=False,
                stay_past_deadline=False,
            )
            self.assertEqual(cancel_count, 1, f"expected active practice task to be cancelled exactly once, got {cancel_count}")
            self.assertTrue(cleanup_completed, "finally: async cleanup was interrupted by a duplicate cancellation")

            # Case 2: Deadline timeout triggers cancellation first, then broker.close() overlaps during 0.25s finally:.
            cancel_count, cleanup_completed = _run_case(
                deadline=time.time() + 0.7,
                wait_for_cleanup_entry=True,
                stay_past_deadline=False,
            )
            self.assertEqual(cancel_count, 1, f"deadline-then-close overlap cancelled task {cancel_count} times")
            self.assertTrue(cleanup_completed, "deadline-then-close overlap interrupted finally: async cleanup")

            # Case 3: broker.close() cancels first right before deadline, then deadline expires during finally:.
            cancel_count, cleanup_completed = _run_case(
                deadline=time.time() + 0.7,
                wait_for_cleanup_entry=False,
                stay_past_deadline=True,
            )
            self.assertEqual(cancel_count, 1, f"close-then-deadline overlap cancelled task {cancel_count} times")
            self.assertTrue(cleanup_completed, "close-then-deadline overlap interrupted finally: async cleanup")

    async def test_submit_from_stage_uses_immutable_snapshot(self):
        import hashlib
        import sqlite3
        import harness as harness_mod

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p_a = _init_2p_season(home)["players"][0]
            prepare(home, p_a, 1, [], seats_count=2)
            window = cli(home, "open")
            window["seats_count"] = 2

            cwd_file = home / "stage_cwd.txt"
            orig_compile = harness_mod._compile_all_python
            compiled_dirs = []

            def mutate_stage_after_snapshot(bot_dir):
                compiled_dirs.append(bot_dir)
                orig_compile(bot_dir)
                stage_path = Path(cwd_file.read_text(encoding="utf-8"))
                # Mutate live stage_dir AFTER package(stage_dir) snapshot and BEFORE arena.py submit.
                (stage_path / "bot/main.py").write_text("def broken_after_snapshot(:\n", encoding="utf-8")

            client_code = f"""import sys, time
from pathlib import Path
Path({str(cwd_file)!r}).write_text(str(Path.cwd().resolve()), encoding="utf-8")
orig = Path("bot/main.py").read_text(encoding="utf-8")
Path("bot/main.py").write_text(orig + "\\n# atomic snapshot marker\\n", encoding="utf-8")
Path("SUBMIT-1").touch()
for _ in range(100):
    if Path("receipt-1.json").is_file():
        break
    time.sleep(0.05)
sys.exit(2)
"""
            with patch.object(harness_mod, "_compile_all_python", side_effect=mutate_stage_after_snapshot):
                res = await develop(
                    home,
                    window,
                    p_a,
                    [sys.executable, "-c", client_code],
                    seats_count=2,
                )

            self.assertIn("sha256", res["last"])
            self.assertEqual(len(compiled_dirs), 1)
            stage_path = Path(cwd_file.read_text(encoding="utf-8")).resolve()
            self.assertNotEqual(compiled_dirs[0].resolve(), (stage_path / "bot").resolve())
            self.assertIn("ca-stage-sub-", compiled_dirs[0].parent.name)
            self.assertEqual(cli(home, "status", 1)["entries"][p_a], res["last"]["sha256"])

            conn = sqlite3.connect(home / "season.sqlite")
            try:
                blob = conn.execute(
                    "SELECT payload FROM entries WHERE round=1 AND player=? ORDER BY id DESC LIMIT 1",
                    (p_a,),
                ).fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(hashlib.sha256(blob).hexdigest(), res["last"]["sha256"])
            stored_main = base64.b64decode(json.loads(blob)["files"]["main.py"]).decode("utf-8")
            self.assertIn("# atomic snapshot marker", stored_main)
            self.assertNotIn("broken_after_snapshot", stored_main)

    @unittest.skipUnless(ENGINE.exists(), "build Rust engine first")
    async def test_arena_cli_real_practice_fault_diagnostics_and_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            player = _init_2p_season(home)["players"][0]
            prepare(home, player, 1, [], seats_count=2)
            window = cli(home, "open")
            window["seats_count"] = 2

            # Contestant script tests check, practice with stderr + illegal action, then fixes bot and submits.
            out_log = home / "cli_out.json"
            client_code = f"""import json, subprocess, sys
from pathlib import Path

def run_cli(*args):
    return subprocess.run([sys.executable, "arena_cli.py", *args], capture_output=True, text=True, encoding="utf-8")

st = run_cli("status", "--json")
assert st.returncode == 0, st.stderr
chk = run_cli("check")
assert chk.returncode == 0, chk.stderr

# Inject stderr + illegal engine action into bot/main.py
orig_main = Path("bot/main.py").read_text(encoding="utf-8")
bad_main = '''import json, sys
for line in sys.stdin:
    req = json.loads(line)
    print("DIAG_STDERR_MARKER_XYZ", file=sys.stderr, flush=True)
    if req["decision"]["kind"] == "mulligan":
        print(json.dumps({{"action": {{"kind": "mulligan", "keep": True, "bottom": []}}}}), flush=True)
    else:
        print(json.dumps({{"action": {{"kind": "cast", "card": 999999}}}}), flush=True)
'''
Path("bot/main.py").write_text(bad_main, encoding="utf-8")
prac = run_cli("practice", "--seed", "42", "--seat", "0", "--save", "practice-result.json")
assert prac.returncode == 0, prac.stderr
saved = json.loads(Path("practice-result.json").read_text(encoding="utf-8"))

# Restore working bot and submit via arena_cli.py submit
Path("bot/main.py").write_text(orig_main + "\\n# verified\\n", encoding="utf-8")
sub = run_cli("submit", "--json")
assert sub.returncode == 0, sub.stderr
Path({str(out_log)!r}).write_text(json.dumps({{
    "prac_stdout": prac.stdout,
    "saved": saved,
    "submit": json.loads(sub.stdout),
}}), encoding="utf-8")
"""
            res = await develop(
                home,
                window,
                player,
                [sys.executable, "-c", client_code],
                seats_count=2,
            )
            self.assertEqual(res["returncode"], 0, (home / "round-1" / f"{player}.log").read_text(encoding="utf-8", errors="replace"))
            payload = read(out_log)
            prac_out = payload["prac_stdout"]
            saved = payload["saved"]
            diag = saved["diagnostics"]

            self.assertTrue(saved["ok"])
            self.assertEqual(saved["seats_count"], 2)
            self.assertTrue(diag["forfeited"])
            self.assertIn("DIAG_STDERR_MARKER_XYZ", diag["stderr"])
            self.assertIn("DIAG_STDERR_MARKER_XYZ", prac_out)
            self.assertEqual(diag["fault"]["fault"], "illegalAction")
            self.assertTrue(diag["fault"]["engine_error"])
            self.assertIn(diag["fault"]["engine_error"], prac_out)
            self.assertNotIn("trace", saved)
            self.assertNotIn("directory", saved)
            self.assertTrue(payload["submit"]["ok"])
            self.assertEqual(res["last"]["sha256"], payload["submit"]["sha256"])

    @unittest.skipUnless(os.name == "nt", "Windows DACL check only")
    def test_windows_ephemeral_dir_inherits_clean_dacl(self):
        # Regression test: Python 3.13+/3.14 mkdir(mode=0o700) on Windows writes OWNER RIGHTS
        # and strips explicit user SID, breaking dsh's Low-integrity workspace-write ACL sandbox.
        d = _make_ephemeral_dir("ca-acl")
        try:
            acl = subprocess.check_output(["icacls", str(d)], text=True, encoding="utf-8", errors="replace")
            self.assertNotIn("OWNER RIGHTS", acl.upper())
            self.assertNotIn("S-1-15-", acl.upper())
            self.assertNotIn("ALL APPLICATION PACKAGES", acl.upper())
        finally:
            _rmtree_retry(d)

    def test_dsh_dual_seat_relay_provisioning_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_file = tmp_path / "relay.env"
            env_file.write_text("RELAY_KEY_A=secret-alpha-123\nRELAY_KEY_B=secret-beta-456\n", encoding="utf-8")

            spec_a = {
                "client": "dsh",
                "model": "deepseek-v3.2",
                "base_url": "https://relay.example.test/v1",
                "api_key_env": "RELAY_KEY_A",
                "env_file": str(env_file),
            }
            spec_b = {
                "client": "dsh",
                "model": "deepseek-v3.2",
                "base_url": "https://relay.example.test/v1",
                "api_key_env": "RELAY_KEY_B",
                "env_file": str(env_file),
            }

            if (ROOT / ".cache/clients/node_modules/@deepseek-ai/dsh/lib/bin.js").is_file():
                _, flags = command(spec_a)
                self.assertEqual(
                    flags[:7],
                    ["--profile", "headless", "--permission-mode", "workspace-write", "--approval-policy", "never", "--json"],
                )
                _, flags_no_json = command({**spec_a, "json": False})
                self.assertNotIn("--json", flags_no_json)

            rt_a, rt_b = tmp_path / "rt-a", tmp_path / "rt-b"
            tmp_a, tmp_b = rt_a / "tmp", rt_b / "tmp"
            tmp_a.mkdir(parents=True)
            tmp_b.mkdir(parents=True)

            with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-must-not-leak", "ANTHROPIC_API_KEY": "sk-no"}, clear=False):
                env_a = build_client_env(tmp_a, rt_a, spec=spec_a)
                env_b = build_client_env(tmp_b, rt_b, spec=spec_b)

            self.assertNotEqual(env_a["DSH_HOME"], env_b["DSH_HOME"])
            self.assertNotEqual(env_a["DSH_AGENTS_HOME"], env_b["DSH_AGENTS_HOME"])
            self.assertNotEqual(env_a["TEMP"], env_b["TEMP"])
            self.assertEqual(env_a["DSH_TELEMETRY_DISABLED"], "1")
            self.assertEqual(env_a["RELAY_KEY_A"], "secret-alpha-123")
            self.assertNotIn("RELAY_KEY_B", env_a)
            self.assertEqual(env_b["RELAY_KEY_B"], "secret-beta-456")
            self.assertNotIn("RELAY_KEY_A", env_b)
            self.assertNotIn("OPENAI_API_KEY", env_a)
            self.assertNotIn("ANTHROPIC_API_KEY", env_a)
            self.assertIn("127.0.0.1", env_a["NO_PROXY"])

            patch_a = (Path(env_a["DSH_HOME"]) / "cordis.patch.yml").read_text(encoding="utf-8")
            self.assertIn("llm-pi-ai", patch_a)
            self.assertIn("openai-completions", patch_a)
            self.assertIn("https://relay.example.test/v1", patch_a)
            self.assertIn("deepseek-v3.2", patch_a)
            self.assertIn("RELAY_KEY_A", patch_a)
            self.assertIn("session-title-llm", patch_a)
            # Secret value must NEVER be written into cordis.patch.yml.
            self.assertNotIn("secret-alpha-123", patch_a)

    def test_gemini_local_command_and_model(self):
        with tempfile.TemporaryDirectory() as tmp, patch("harness.CLIENTS", Path(tmp)):
            local = Path(tmp) / "node_modules"
            node = local / "node-win-x64/bin/node.exe"
            cli_path = local / "@google/gemini-cli/bundle/gemini.js"
            for path in (node, cli_path):
                path.parent.mkdir(parents=True)
                path.touch()
            with patch("harness.shutil.which", return_value=sys.executable):
                prefix, flags = command({"client": "gemini"})
            self.assertEqual(prefix, [str(node), str(cli_path)])
            self.assertEqual(flags, ["--yolo", "-p", TASK])
            spec = {"client": "gemini", "base_url": "https://relay.example.invalid"}
            prefix, _ = command(spec)
            self.assertEqual(prefix[0:2], [str(node), "--require"])
            self.assertEqual(Path(prefix[2]).name, "gemini_trace.cjs")
            self.assertEqual(prefix[3], str(cli_path))
            env = build_client_env(Path(tmp), Path(tmp), spec)
            self.assertEqual(env["GEMINI_API_HEADERS_TIMEOUT_MS"], "120000")
            self.assertNotIn("ARENA_GEMINI_TRACE", env)
            relay_file = Path(tmp) / "relay.env"
            relay_file.write_text("GOOGLE_GEMINI_BASE_URL=https://relay.example.invalid\n", encoding="utf-8")
            via_file = {"client": "gemini", "env_file": str(relay_file)}
            self.assertEqual(command(via_file)[0], prefix)
            with patch.dict("os.environ", {"MY_RELAY": "https://relay.example.invalid"}):
                self.assertEqual(command({"client": "gemini", "base_url_env": "MY_RELAY"})[0], prefix)
            prefix, flags = command({"client": "gemini", "model": "test-model", "executable": sys.executable})
            self.assertEqual(prefix, [sys.executable])
            self.assertEqual(flags, ["--model", "test-model", "--yolo", "-p", TASK])

    def test_gemini_seat_settings_and_relay_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_file = root / "clients.env"
            env_file.write_text(
                "GEMINI_API_KEY=seat-a-key\nGOOGLE_GEMINI_BASE_URL=https://a.test\n"
                "CUSTOM_KEY=seat-b-key\nCUSTOM_URL=https://b.test\n"
                "GOOGLE_API_KEY=other-key\nCODEX_API_KEY=other-key\n",
                encoding="utf-8",
            )
            spec = {"client": "gemini", "env_file": str(env_file)}
            custom = dict(spec, api_key_env="CUSTOM_KEY", base_url_env="CUSTOM_URL")
            a, b = root / "a", root / "b"
            host = {"GEMINI_CLI_HOME": "host", "USERPROFILE": "host", "GOOGLE_GEMINI_BASE_URL": "https://host.test"}
            with patch.dict(os.environ, host, clear=True):
                env_a = build_client_env(a / "tmp", a, spec)
                env_b = build_client_env(b / "tmp", b, custom)
                explicit = build_client_env(b / "tmp", b, dict(custom, base_url="https://explicit.test"))
            self.assertEqual(env_a["GEMINI_API_KEY"], "seat-a-key")
            self.assertNotIn("CUSTOM_KEY", env_a)
            self.assertEqual(env_b["CUSTOM_KEY"], "seat-b-key")
            self.assertEqual(env_b["GEMINI_API_KEY"], "seat-b-key")
            self.assertEqual(env_a["GOOGLE_GEMINI_BASE_URL"], "https://a.test")
            self.assertEqual(env_b["GOOGLE_GEMINI_BASE_URL"], "https://b.test")
            self.assertEqual(explicit["GOOGLE_GEMINI_BASE_URL"], "https://explicit.test")
            for seat, env in ((a, env_a), (b, env_b)):
                self.assertNotIn("GOOGLE_API_KEY", env)
                self.assertNotIn("CODEX_API_KEY", env)
                for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "GEMINI_CLI_HOME"):
                    self.assertTrue(Path(env[key]).is_relative_to(seat))
                self.assertEqual(env["GEMINI_CLI_TRUST_WORKSPACE"], "true")
                self.assertEqual(env["GEMINI_CLI_NO_RELAUNCH"], "1")
                settings = Path(env["GEMINI_CLI_HOME"]) / ".gemini/settings.json"
                self.assertEqual(json.loads(settings.read_text(encoding="utf-8")),
                                 {"security": {"auth": {"selectedType": "gemini-api-key"}}})

            loop = dict(custom, model="gemini-4-carbon", gemini_loop_model="gemini-3.8-flash")
            build_client_env(b / "tmp", b, loop)
            aliases = json.loads(settings.read_text(encoding="utf-8"))["modelConfigs"]["customAliases"]
            self.assertEqual({k: v["modelConfig"]["model"] for k, v in aliases.items()},
                             {"loop-detection": "gemini-3.8-flash",
                              "loop-detection-double-check": "gemini-4-carbon"})

    def test_command_argv_for_all_four_clients(self):
        exe = sys.executable

        # 1. dsh
        prefix, flags = command({"client": "dsh", "executable": exe})
        self.assertEqual(prefix, [exe])
        self.assertEqual(
            flags,
            ["--profile", "headless", "--permission-mode", "workspace-write", "--approval-policy", "never", "--json", TASK],
        )
        _, flags_dsh_custom = command({
            "client": "dsh",
            "executable": exe,
            "profile": "fast",
            "json": False,
            "model": "deepseek-v3.2",
        })
        self.assertEqual(
            flags_dsh_custom,
            ["--profile", "fast", "--permission-mode", "workspace-write", "--approval-policy", "never", TASK],
        )

        # 2. agy
        prefix, flags = command({"client": "agy", "executable": exe})
        self.assertEqual(prefix, [exe])
        self.assertEqual(
            flags,
            ["--sandbox", "--dangerously-skip-permissions", "--disable-slash-commands", "-p", TASK],
        )
        _, flags_agy_model = command({"client": "agy", "executable": exe, "model": "gemini-4-neon-low"})
        self.assertEqual(
            flags_agy_model,
            ["--model", "gemini-4-neon-low", "--sandbox", "--dangerously-skip-permissions", "--disable-slash-commands", "-p", TASK],
        )

        # 3. claude
        prefix, flags = command({"client": "claude", "executable": exe})
        self.assertEqual(prefix, [exe])
        self.assertEqual(
            flags,
            [
                "--permission-mode",
                "acceptEdits",
                "--allowedTools",
                "Bash,Read,Edit,Write,Glob,Grep,WebSearch,WebFetch",
                "--safe-mode",
                "--output-format",
                "stream-json",
                "--verbose",
                "-p",
                TASK,
            ],
        )
        _, flags_claude_no_persist = command({
            "client": "claude",
            "executable": exe,
            "session_persistence": False,
        })
        self.assertEqual(
            flags_claude_no_persist,
            [
                "--permission-mode",
                "acceptEdits",
                "--allowedTools",
                "Bash,Read,Edit,Write,Glob,Grep,WebSearch,WebFetch",
                "--no-session-persistence",
                "--safe-mode",
                "--output-format",
                "stream-json",
                "--verbose",
                "-p",
                TASK,
            ],
        )
        _, flags_claude_model = command({"client": "claude", "executable": exe, "model": "claude-sonnet-4-6"})
        self.assertEqual(
            flags_claude_model,
            [
                "--model",
                "claude-sonnet-4-6",
                "--permission-mode",
                "acceptEdits",
                "--allowedTools",
                "Bash,Read,Edit,Write,Glob,Grep,WebSearch,WebFetch",
                "--safe-mode",
                "--output-format",
                "stream-json",
                "--verbose",
                "-p",
                TASK,
            ],
        )

        # 4. codex
        expected_codex_base = [
            "exec",
            "--ignore-user-config",
            "--ephemeral",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--sandbox",
            "workspace-write",
            "-c",
            'approval_policy="never"',
            "-c",
            "sandbox_workspace_write.network_access=true",
            "-c",
            'web_search="live"',
            *(["-c", 'windows.sandbox="unelevated"'] if os.name == "nt" else []),
        ]
        prefix, flags = command({"client": "codex", "executable": exe})
        self.assertEqual(prefix, [exe])
        self.assertEqual(flags, [*expected_codex_base, TASK])
        _, flags_codex_model = command({"client": "codex", "executable": exe, "model": "gpt-5.4"})
        self.assertEqual(flags_codex_model, [*expected_codex_base, "--model", "gpt-5.4", TASK])
        if os.name == "nt":
            self.assertEqual(flags[-3:-1], ["-c", 'windows.sandbox="unelevated"'])
            self.assertEqual(flags_codex_model[-5:-1], ["-c", 'windows.sandbox="unelevated"', "--model", "gpt-5.4"])

    def test_build_client_env_all_four_clients_env_file_and_isolation(self):
        cleared = {
            "CODEX_API_KEY",
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "CODEX_HOME",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_BASE_URL",
            "ANTHROPIC_AUTH_TOKEN",
            "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX",
            "CLAUDE_CONFIG_DIR",
            "CLAUDE_CODE_GIT_BASH_PATH",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "DEEPSEEK_API_KEY",
            "DEEPSEEK_BASE_URL",
            "DEEPSEEK_MODEL",
            "DS_RELAY_KEY",
            "DS_RELAY_URL",
            "CUSTOM_CODEX_KEY",
            "CUSTOM_OPENAI_URL",
            "CUSTOM_CLAUDE_KEY",
            "CUSTOM_ANTHROPIC_URL",
            "CUSTOM_GEMINI_KEY",
        }
        clean_env = {k: v for k, v in os.environ.items() if k.upper() not in cleared}

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_file = tmp_path / "clients.env"
            env_file.write_text(
                "\n".join([
                    "CODEX_API_KEY=codex-from-file",
                    "OPENAI_API_KEY=openai-from-file",
                    "OPENAI_BASE_URL=https://openai.envfile.test/v1",
                    "CUSTOM_CODEX_KEY=custom-codex-999",
                    "CUSTOM_OPENAI_URL=https://custom-openai.test/v1",
                    "ANTHROPIC_API_KEY=anthropic-from-file",
                    "ANTHROPIC_BASE_URL=https://anthropic.envfile.test",
                    "ANTHROPIC_AUTH_TOKEN=auth-tok-from-file",
                    "CLAUDE_CODE_GIT_BASH_PATH=C:\\CustomGit\\bin\\bash.exe",
                    "CUSTOM_CLAUDE_KEY=custom-claude-888",
                    "CUSTOM_ANTHROPIC_URL=https://custom-anthropic.test",
                    "GEMINI_API_KEY=gemini-from-file",
                    "GOOGLE_API_KEY=google-from-file",
                    "CUSTOM_GEMINI_KEY=custom-gemini-777",
                    "DS_RELAY_KEY=ds-relay-secret",
                    "DS_RELAY_URL=https://ds.envfile.test/v1",
                    "DEEPSEEK_MODEL=deepseek-from-env-file",
                ]) + "\n",
                encoding="utf-8",
            )
            auth_only_file = tmp_path / "claude-auth-only.env"
            auth_only_file.write_text(
                "ANTHROPIC_AUTH_TOKEN=bearer-only-tok\nCLAUDE_CODE_GIT_BASH_PATH=C:\\CustomGit\\bin\\bash.exe\n",
                encoding="utf-8",
            )

            def _rt(tag: str):
                rt = tmp_path / f"rt-{tag}"
                st = rt / "tmp"
                st.mkdir(parents=True, exist_ok=True)
                return st, rt

            with patch.dict(os.environ, clean_env, clear=True):
                # 1. dsh: resolves DEEPSEEK_MODEL from env_file in _render_dsh_patch_yaml()
                st, rt = _rt("dsh")
                env_dsh = build_client_env(st, rt, spec={
                    "client": "dsh",
                    "api_key_env": "DS_RELAY_KEY",
                    "base_url_env": "DS_RELAY_URL",
                    "env_file": str(env_file),
                })
                self.assertEqual(env_dsh["DS_RELAY_KEY"], "ds-relay-secret")
                self.assertNotIn("CODEX_API_KEY", env_dsh)
                self.assertNotIn("ANTHROPIC_API_KEY", env_dsh)
                self.assertNotIn("GEMINI_API_KEY", env_dsh)
                patch_yml = (Path(env_dsh["DSH_HOME"]) / "cordis.patch.yml").read_text(encoding="utf-8")
                self.assertIn("https://ds.envfile.test/v1", patch_yml)
                self.assertIn("deepseek-from-env-file", patch_yml)
                self.assertNotIn("ds-relay-secret", patch_yml)

                # 2. codex: direct env_file allowlist (including CODEX_API_KEY)
                st, rt = _rt("codex-direct")
                env_codex = build_client_env(st, rt, spec={"client": "codex", "env_file": str(env_file)})
                self.assertEqual(env_codex["CODEX_API_KEY"], "codex-from-file")
                self.assertEqual(env_codex["OPENAI_API_KEY"], "openai-from-file")
                self.assertEqual(env_codex["OPENAI_BASE_URL"], "https://openai.envfile.test/v1")
                self.assertNotIn("ANTHROPIC_API_KEY", env_codex)
                self.assertNotIn("GEMINI_API_KEY", env_codex)
                self.assertNotIn("CLAUDE_CODE_GIT_BASH_PATH", env_codex)

                # 3. codex: custom api_key_env mirrors to CODEX_API_KEY + OPENAI_API_KEY; base_url_env & base_url override
                st, rt = _rt("codex-custom")
                env_codex_custom = build_client_env(st, rt, spec={
                    "client": "codex",
                    "api_key_env": "CUSTOM_CODEX_KEY",
                    "base_url_env": "CUSTOM_OPENAI_URL",
                    "env_file": str(env_file),
                })
                self.assertEqual(env_codex_custom["CUSTOM_CODEX_KEY"], "custom-codex-999")
                self.assertEqual(env_codex_custom["CODEX_API_KEY"], "custom-codex-999")
                self.assertEqual(env_codex_custom["OPENAI_API_KEY"], "custom-codex-999")
                self.assertEqual(env_codex_custom["OPENAI_BASE_URL"], "https://custom-openai.test/v1")

                env_codex_explicit_url = build_client_env(st, rt, spec={
                    "client": "codex",
                    "base_url": "https://explicit-openai.test/v1",
                    "base_url_env": "CUSTOM_OPENAI_URL",
                    "env_file": str(env_file),
                })
                self.assertEqual(env_codex_explicit_url["OPENAI_BASE_URL"], "https://explicit-openai.test/v1")

                # 4. claude: direct env_file allowlist (including CLAUDE_CODE_GIT_BASH_PATH)
                st, rt = _rt("claude-direct")
                env_claude = build_client_env(st, rt, spec={"client": "claude", "env_file": str(env_file)})
                self.assertEqual(env_claude["ANTHROPIC_API_KEY"], "anthropic-from-file")
                self.assertEqual(env_claude["ANTHROPIC_BASE_URL"], "https://anthropic.envfile.test")
                self.assertEqual(env_claude["CLAUDE_CODE_GIT_BASH_PATH"], r"C:\CustomGit\bin\bash.exe")
                self.assertNotIn("CODEX_API_KEY", env_claude)
                self.assertNotIn("OPENAI_API_KEY", env_claude)
                self.assertNotIn("GEMINI_API_KEY", env_claude)

                # 5. claude: custom api_key_env mirrors into ANTHROPIC_API_KEY + base_url_env
                st, rt = _rt("claude-custom")
                env_claude_custom = build_client_env(st, rt, spec={
                    "client": "claude",
                    "api_key_env": "CUSTOM_CLAUDE_KEY",
                    "base_url_env": "CUSTOM_ANTHROPIC_URL",
                    "env_file": str(env_file),
                })
                self.assertEqual(env_claude_custom["CUSTOM_CLAUDE_KEY"], "custom-claude-888")
                self.assertEqual(env_claude_custom["ANTHROPIC_API_KEY"], "custom-claude-888")
                self.assertEqual(env_claude_custom["ANTHROPIC_BASE_URL"], "https://custom-anthropic.test")

                # 6. claude: api_key_env == ANTHROPIC_AUTH_TOKEN does NOT mirror into ANTHROPIC_API_KEY
                st, rt = _rt("claude-auth-tok")
                env_claude_tok = build_client_env(st, rt, spec={
                    "client": "claude",
                    "api_key_env": "ANTHROPIC_AUTH_TOKEN",
                    "env_file": str(auth_only_file),
                })
                self.assertEqual(env_claude_tok["ANTHROPIC_AUTH_TOKEN"], "bearer-only-tok")
                self.assertNotIn("ANTHROPIC_API_KEY", env_claude_tok)

                # 7. agy: direct env_file allowlist + custom api_key_env mirrors into GEMINI_API_KEY
                st, rt = _rt("agy-direct")
                env_agy = build_client_env(st, rt, spec={"client": "agy", "env_file": str(env_file)})
                self.assertEqual(env_agy["GEMINI_API_KEY"], "gemini-from-file")
                self.assertEqual(env_agy["GOOGLE_API_KEY"], "google-from-file")
                self.assertNotIn("CODEX_API_KEY", env_agy)
                self.assertNotIn("ANTHROPIC_API_KEY", env_agy)

                st, rt = _rt("agy-custom")
                env_agy_custom = build_client_env(st, rt, spec={
                    "client": "agy",
                    "api_key_env": "CUSTOM_GEMINI_KEY",
                    "env_file": str(env_file),
                })
                self.assertEqual(env_agy_custom["CUSTOM_GEMINI_KEY"], "custom-gemini-777")
                self.assertEqual(env_agy_custom["GEMINI_API_KEY"], "custom-gemini-777")

    @unittest.skipUnless(os.name == "nt", "Windows Git Bash discovery only")
    def test_claude_windows_git_bash_auto_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_git_root = tmp_path / "PortableGit"
            (fake_git_root / "cmd").mkdir(parents=True)
            (fake_git_root / "bin").mkdir(parents=True)
            fake_git = fake_git_root / "cmd" / "git.exe"
            fake_bash = fake_git_root / "bin" / "bash.exe"
            fake_git.write_bytes(b"")
            fake_bash.write_bytes(b"")

            rt = tmp_path / "rt"
            st = rt / "tmp"
            st.mkdir(parents=True)

            clean_env = {k: v for k, v in os.environ.items() if k.upper() != "CLAUDE_CODE_GIT_BASH_PATH"}
            seen_which: list[str] = []

            def fake_which(name: str):
                seen_which.append(name)
                return str(fake_git) if name == "git.exe" else None

            # Case 1: unset -> auto-discovers via git.exe -> ../bin/bash.exe, never calling which("bash.exe").
            with patch.dict(os.environ, clean_env, clear=True), patch("harness.shutil.which", side_effect=fake_which):
                env = build_client_env(st, rt, spec={"client": "claude"})
            self.assertEqual(Path(env["CLAUDE_CODE_GIT_BASH_PATH"]).resolve(), fake_bash.resolve())
            self.assertEqual(seen_which, ["git.exe"])

            # Case 2: already set in os.environ -> preserved without calling shutil.which.
            seen_which.clear()
            preset = r"C:\PresetGit\bin\bash.exe"
            with patch.dict(os.environ, {**clean_env, "CLAUDE_CODE_GIT_BASH_PATH": preset}, clear=True), \
                    patch("harness.shutil.which", side_effect=fake_which):
                env_preset = build_client_env(st, rt, spec={"client": "claude"})
            self.assertEqual(env_preset["CLAUDE_CODE_GIT_BASH_PATH"], preset)
            self.assertEqual(seen_which, [])

            # Case 3: git.exe not on PATH -> falls back to C:\Program Files\Git\bin\bash.exe if present.
            default_git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
            with patch.dict(os.environ, clean_env, clear=True), patch("harness.shutil.which", return_value=None):
                env_fallback = build_client_env(st, rt, spec={"client": "claude"})
            if default_git_bash.is_file():
                self.assertEqual(env_fallback.get("CLAUDE_CODE_GIT_BASH_PATH"), str(default_git_bash))
            else:
                self.assertNotIn("CLAUDE_CODE_GIT_BASH_PATH", env_fallback)

    def test_prepare_preserves_bot_edits_and_extracts_frozen_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p_a, p_b = _init_2p_season(home)["players"]
            dir_a = prepare(home, p_a, 1, [], seats_count=2)
            dir_b = prepare(home, p_b, 1, [], seats_count=2)
            cli(home, "open")

            # Contestant customizes bot/sdk.py and submits Round 1 version.
            (dir_a / "bot/sdk.py").write_text("# custom sdk v1\n", encoding="utf-8")
            (dir_a / "bot/main.py").write_text("# frozen r1 bot\n", encoding="utf-8")
            sub_a = cli(home, "submit", 1, p_a, dir_a)
            cli(home, "submit", 1, p_b, dir_b)
            plan = cli(home, "freeze", 1, "--early")
            self.assertEqual(plan["entries"][p_a], sub_a["sha256"])

            # Contestant modifies disk after freeze (unsaved draft).
            (dir_a / "bot/main.py").write_text("# modified disk draft after freeze\n", encoding="utf-8")

            # Prepare Round 2.
            prepare(home, p_a, 2, [], seats_count=2)

            # Custom bot edits preserved; sdk_reference.py refreshed; frozen/round-1/ has exact Round 1 snapshot!
            self.assertEqual((dir_a / "bot/sdk.py").read_text(encoding="utf-8"), "# custom sdk v1\n")
            self.assertEqual((dir_a / "bot/main.py").read_text(encoding="utf-8"), "# modified disk draft after freeze\n")
            self.assertTrue((dir_a / "sdk_reference.py").is_file())
            self.assertEqual((dir_a / "frozen/round-1/bot/main.py").read_text(encoding="utf-8"), "# frozen r1 bot\n")
            self.assertEqual((dir_a / "frozen/round-1/bot/sdk.py").read_text(encoding="utf-8"), "# custom sdk v1\n")
            self.assertEqual(read(dir_a / "frozen/round-1/deck.json"), plan["decks"][p_a])
            self.assertEqual(read(dir_a / "frozen/round-1/manifest.json")["sha256"], sub_a["sha256"])
            self.assertIn("frozen/round-1/", (dir_a / "TASK.md").read_text(encoding="utf-8"))

    @unittest.skipUnless(ENGINE.exists(), "build Rust engine first")
    async def test_two_round_1v1_offline_rehearsal_with_timelines_and_frozen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season-1v1"
            season_cfg = root / "season-2p.json"
            season_cfg.write_bytes(encode({
                "players": ["deepseek-a", "deepseek-b"],
                "initial_minutes": 10,
                "revision_minutes": 5,
                "games_per_round": 2,
            }))
            await conduct(home, rounds=2, specs=None, season_config=season_cfg)

            info = data(home)
            self.assertEqual(info["players"], ["elves", "goblins"])
            self.assertEqual(len(info["rounds"]), 2)
            for rnd in info["rounds"]:
                self.assertEqual(rnd["state"], "review")
                self.assertEqual(len(rnd["games"]), 2)
                # Seat rotation swaps seat 0 and seat 1 across the 2 games.
                seats = [g["seats"] for g in rnd["games"]]
                self.assertEqual(seats[0][0], seats[1][1])
                self.assertEqual(seats[0][1], seats[1][0])

            # Dashboard portal data still preserves non-empty public timelines for all games.
            for rnd in info["rounds"]:
                self.assertIn("timelines", rnd)
                self.assertEqual(set(rnd["timelines"].keys()), {g["id"] for g in rnd["games"]})
                self.assertTrue(all(len(frames) > 0 for frames in rnd["timelines"].values()))

            # Round 2 workspaces received compact review.json (timelines stripped, public results + analytics_summary kept)
            # AND frozen/round-1 snapshots.
            for p in info["players"]:
                work = home / "work" / p
                review = read(work / "review.json")
                self.assertEqual(len(review), 1)
                self.assertNotIn("timelines", review[0])
                self.assertEqual(set(review[0]["results"].keys()), {"r1-g1", "r1-g2"})
                self.assertEqual(set(review[0]["decks"].keys()), set(info["players"]))
                self.assertEqual(review[0]["wins"], info["rounds"][0]["wins"])
                self.assertIn("analytics_summary", review[0])
                summary = review[0]["analytics_summary"]
                self.assertEqual(summary["wins"], info["rounds"][0]["wins"])
                self.assertEqual(set(summary["mean_placement"].keys()), set(info["players"]))
                self.assertEqual(set(summary["forfeits_count"].keys()), set(info["players"]))
                self.assertTrue(isinstance(summary["win_reasons"], dict) and bool(summary["win_reasons"]))
                self.assertTrue((work / "frozen/round-1/deck.json").is_file())
                self.assertTrue((work / "frozen/round-1/bot/main.py").is_file())
                self.assertEqual(read(work / "frozen/round-1/deck.json"), info["rounds"][0]["decks"][p])
                self.assertNotIn(str(ROOT).lower(), (work / "TASK.md").read_text(encoding="utf-8").lower())

            self.assertTrue((home / "CricketArena.html").is_file())

    def test_custom_practice_opponents_inside_workspace_and_traversal_blocked(self):
        import shutil
        from starter import arena_cli

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season"
            outside_opp = root / "outside-opp"
            shutil.copytree(ROOT / "starter", outside_opp, ignore=shutil.ignore_patterns("__pycache__"))
            cli(home, "init")
            work = prepare(home, "codex", 1, [])
            window = cli(home, "open")

            spar = work / "sparring" / "opp1"
            spar.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(ROOT / "starter", spar, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copyfile(ROOT / "src/fixtures/goblins.json", spar / "deck.json")

            seen = {}

            async def fake_practice(cand_dir, out_dir, seed=42, seat=0, seats=4, opponents=None, **kw):
                seen["seed"] = seed
                seen["seat"] = seat
                seen["seats"] = seats
                seen["opponents"] = [read(Path(p) / "deck.json")["commanders"] for p in (opponents or ())]
                return {
                    "winner": "candidate",
                    "turn": 9,
                    "steps": 120,
                    "actions": {"pass": 100},
                    "public_log": ["T9 winner=candidate"],
                    "diagnostics": {
                        "seat": seat,
                        "seats_count": seats,
                        "winner": "candidate",
                        "turn": 9,
                        "steps": 120,
                        "forfeited": False,
                        "fault": None,
                        "stderr": "",
                        "candidate_actions": {"pass": 25},
                    },
                }

            with ContestantBroker(
                home, 1, "codex", 4, window["deadline_unix"], work, work, practice_fn=fake_practice
            ) as broker:
                (work / "window.json").write_bytes(encode({
                    "player": "codex",
                    "round": 1,
                    "seats_count": 4,
                    "minutes": 60,
                    "deadline_unix": window["deadline_unix"],
                    "broker_url": broker.url,
                    "broker_token": broker.token,
                }))
                # 1. Path outside workspace must be rejected immediately.
                rc_bad = arena_cli.main([
                    "--workspace", str(work), "practice", "--opponents", str(outside_opp), "--json"
                ])
                self.assertEqual(rc_bad, 1)
                self.assertFalse(seen)

                # 2. Too many opponents (> seats_count - 1 = 3) must be rejected.
                rc_many = arena_cli.main([
                    "--workspace", str(work), "practice",
                    "--opponents", "sparring/opp1", "sparring/opp1", "sparring/opp1", "sparring/opp1", "--json"
                ])
                self.assertEqual(rc_many, 1)

                # 3. Valid workspace opponent directory succeeds and stages opponent deck.
                rc_ok = arena_cli.main([
                    "--workspace", str(work), "practice", "--seed", "77", "--seat", "2",
                    "--opponents", "sparring/opp1", "--json"
                ])
                self.assertEqual(rc_ok, 0)
                self.assertEqual(seen["seed"], 77)
                self.assertEqual(seen["seat"], 2)
                self.assertEqual(seen["opponents"], [read(ROOT / "src/fixtures/goblins.json")["commanders"]])


if __name__ == "__main__":
    unittest.main()
