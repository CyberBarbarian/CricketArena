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
Path("huge_junk.bin").write_bytes(b"X" * (5 * 1024 * 1024))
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

            # Contestant files synced back; oversized junk and platform tamper rejected.
            self.assertEqual((persistent / "NOTES.md").read_text(encoding="utf-8"), "round 1 notes\n")
            self.assertEqual((persistent / "drafts/idea.txt").read_text(encoding="utf-8"), "elfball idea")
            self.assertEqual((persistent / "bot/helper.py").read_text(encoding="utf-8"), "VALUE = 42\n")
            self.assertEqual(read(persistent / "receipt-1.json"), result["last"])
            self.assertFalse((persistent / "huge_junk.bin").exists())
            self.assertNotEqual((persistent / "TASK.md").read_text(encoding="utf-8"), "TAMPERED")

            # Verify bot/ file deletions persist across runs.
            del_result = await develop(
                home,
                window,
                player,
                [sys.executable, "-c", "from pathlib import Path; Path('bot/helper.py').unlink()"],
                seats_count=2,
            )
            self.assertEqual(del_result["returncode"], 0)
            self.assertFalse((persistent / "bot/helper.py").exists())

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

            # Round 2 workspaces received review.json with non-empty public timelines AND frozen/round-1 snapshots.
            for p in info["players"]:
                work = home / "work" / p
                review = read(work / "review.json")
                self.assertEqual(len(review), 1)
                self.assertIn("timelines", review[0])
                self.assertEqual(set(review[0]["timelines"].keys()), {"r1-g1", "r1-g2"})
                self.assertTrue(all(len(frames) > 0 for frames in review[0]["timelines"].values()))
                self.assertTrue((work / "frozen/round-1/deck.json").is_file())
                self.assertTrue((work / "frozen/round-1/bot/main.py").is_file())
                self.assertEqual(read(work / "frozen/round-1/deck.json"), info["rounds"][0]["decks"][p])
                self.assertNotIn(str(ROOT).lower(), (work / "TASK.md").read_text(encoding="utf-8").lower())

            self.assertTrue((home / "CricketArena.html").is_file())


if __name__ == "__main__":
    unittest.main()
