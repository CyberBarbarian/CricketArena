import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from arena import encode, read
from harness import (
    TASK,
    _continuation_argv,
    _parse_dsh_session_id_line,
    build_client_env,
    command,
    compact_review_rounds,
    develop,
    prepare,
)
from league import cli


class Development(unittest.IsolatedAsyncioTestCase):
    async def test_interrupted_gemini_stream_resumes_once(self):
        from relay_meter import RelayMeter

        async def truncate(reader, writer):
            try:
                await reader.readuntil(b"\r\n\r\n")
                await reader.readexactly(2)
                frame = b'data: {"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}\n\n'
                writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
                             + b"%x\r\n" % len(frame) + frame + b"\r\n")
                await writer.drain()
            finally:
                writer.close()  # No zero-length chunk, as in a truncated SSE response.

        server = await asyncio.start_server(truncate, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            window = dict(cli(home, "open"), latency_compensation=True)
            script = """
from pathlib import Path
import os, sys, urllib.request, http.client
f = Path('progress')
if f.exists():
    assert f.read_bytes() == Path('window.json').read_bytes()
    assert Path('incomplete').read_text() == 'once'
    assert 'Continue' in sys.argv[-1]
    Path('SUBMIT-1').touch()
    sys.exit(0)
f.write_bytes(Path('window.json').read_bytes())
try:
    urllib.request.urlopen(os.environ['GOOGLE_GEMINI_BASE_URL']+'/models/x:streamGenerateContent', b'{}').read()
except http.client.IncompleteRead:
    Path('incomplete').write_text('once')
    sys.exit(1)
sys.exit(2)
"""
            with patch.object(RelayMeter, "_connect", lambda _: asyncio.open_connection(*server.sockets[0].getsockname())):
                result = await develop(home, window, p, [sys.executable, "-c", script, TASK],
                                       spec=dict(client="gemini", base_url="https://example.invalid"))
            self.assertEqual(result["stream_restarts"], 1)
            self.assertEqual(result["returncode"], 0)
            self.assertIn(p, cli(home, "status", 1)["entries"])

    async def test_unsigned_tool_history_stops_after_two_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            window = cli(home, "open")
            code = "print('Function call is missing a thought_signature in functionCall parts. (Status: 400)'); raise SystemExit(1)"
            result = await develop(home, window, p, [sys.executable, "-c", code, TASK],
                                   spec={"client": "gemini"})
            self.assertEqual(result["restarts"], 2)
            self.assertEqual(result["returncode"], 1)
            self.assertFalse(cli(home, "status", 1)["entries"])

    async def test_provider_restart_keeps_workspace_and_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            window = cli(home, "open")
            keyfile = home / "seat.env"
            keyfile.write_text("ANTHROPIC_AUTH_TOKEN=first\nSEAT_ALT=second\n")
            script = """
from pathlib import Path
import os, sys
f = Path('progress')
assert 'SEAT_ALT' not in os.environ
assert os.environ['ANTHROPIC_AUTH_TOKEN'] == ('second' if f.exists() else 'first')
if not f.exists():
    f.write_bytes(Path('window.json').read_bytes())
    print('API Error: 400 Invalid `signature` in `thinking` block')
    sys.exit(1)
assert f.read_bytes() == Path('window.json').read_bytes()
assert 'Continue' in sys.argv[-1]
Path('SUBMIT-1').touch()
"""
            result = await develop(home, window, p, [sys.executable, "-c", script, TASK],
                                   spec={"client": "claude", "env_file": str(keyfile),
                                         "api_key_env": "ANTHROPIC_AUTH_TOKEN",
                                         "alternate_key_env": "SEAT_ALT"})
            self.assertEqual(result["restarts"], 1)
            self.assertEqual(result["returncode"], 0)
            self.assertIn(p, cli(home, "status", 1)["entries"])

    async def test_orphan_child_holding_stdout_does_not_wedge_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            window = cli(home, "open")
            script = """
from pathlib import Path
import subprocess, sys, time
f = Path('progress')
if not f.exists():
    time.sleep(0.15)
    c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    f.write_text(str(c.pid))
    print('Invalid thought signature', flush=True)
    sys.exit(1)
Path('SUBMIT-1').touch()
"""
            t0 = time.time()
            result = await develop(home, window, p, [sys.executable, "-c", script, TASK],
                                   spec={"client": "gemini"})
            self.assertLess(time.time() - t0, 15)
            self.assertEqual(result["restarts"], 1)
            self.assertEqual(result["returncode"], 0)
            self.assertIn(p, cli(home, "status", 1)["entries"])
            self.assertTrue((home / "work" / p / "progress").is_file())

    async def test_premature_zero_exit_without_submission_or_edits_restarts_live_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            window = cli(home, "open")
            keyfile = home / "seat.env"
            keyfile.write_text("GEMINI_RELAY_API_KEY=first\nSEAT_ALT=second\n")
            script = """
from pathlib import Path
import os, sys
if os.environ['GEMINI_API_KEY'] == 'first':
    # Simulate upstream gateway dropping tool declarations and returning plain text STOP (rc=0, zero edits).
    print('No tools declared in this session.')
    sys.exit(0)
assert 'without modifying or submitting' in sys.argv[-1]
Path('SUBMIT-1').touch()
"""
            result = await develop(
                home,
                window,
                p,
                [sys.executable, "-c", script, TASK],
                spec={
                    "client": "gemini",
                    "env_file": str(keyfile),
                    "api_key_env": "GEMINI_RELAY_API_KEY",
                    "alternate_key_env": "SEAT_ALT",
                    "auto_continue": False,
                },
            )
            self.assertEqual(result["restarts"], 1)
            self.assertEqual(result["continuations"], 0)
            self.assertEqual(result["returncode"], 0)
            self.assertIn(p, cli(home, "status", 1)["entries"])

    async def test_time_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            (home / "round-1").mkdir()
            window = cli(home, "open")
            window["deadline_unix"] = time.time() + 1
            result = await develop(home, window, p, [sys.executable, "-c", "import time; time.sleep(20)"])
            self.assertLess(result["elapsed"], 8)
            self.assertNotEqual(result["returncode"], 0)
            self.assertFalse(cli(home, "status", 1)["entries"])

    async def test_no_implicit_baseline_and_explicit_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            folder = prepare(home, p, 1, [])
            (home / "round-1").mkdir()
            window = cli(home, "open")
            async def run(code):
                return await develop(home, window, p, [sys.executable, "-c", code])
            result = await run("print('no edits')")
            self.assertIn("error", result["last"])
            self.assertFalse(cli(home, "status", 1)["entries"])
            entry = await run("from pathlib import Path; Path('SUBMIT-1').touch()")
            initial = entry["last"]["sha256"]
            fixture = Path(__file__).resolve().parent.parent / "src/fixtures/local_client.py"
            new = await develop(home, window, p, [sys.executable, str(fixture), "elves"])
            self.assertNotEqual(initial, new["last"]["sha256"])
            self.assertEqual(read(folder / "receipt-1.json"), new["last"])

    def test_claude_config_dir_isolation_and_command_persistence_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt_a, rt_b, rt_c, rt_d = (root / f"rt-{tag}" for tag in ("a", "b", "c", "d"))
            for rt in (rt_a, rt_b, rt_c, rt_d):
                (rt / "tmp").mkdir(parents=True)

            host_override = str(root / "host-claude")
            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": host_override}, clear=False):
                env_a = build_client_env(rt_a / "tmp", rt_a, spec={"client": "claude"})
                env_b = build_client_env(rt_b / "tmp", rt_b, spec={"client": "claude"})

                custom_dir = root / "explicit-claude-cfg"
                env_c = build_client_env(
                    rt_c / "tmp",
                    rt_c,
                    spec={"client": "claude", "env": {"CLAUDE_CONFIG_DIR": str(custom_dir)}},
                )

                env_file = root / "seat-claude.env"
                file_cfg_dir = root / "file-claude-cfg"
                env_file.write_text(f"CLAUDE_CONFIG_DIR={file_cfg_dir}\n", encoding="utf-8")
                env_d = build_client_env(
                    rt_d / "tmp",
                    rt_d,
                    spec={"client": "claude", "env_file": str(env_file)},
                )

            self.assertEqual(env_a["CLAUDE_CONFIG_DIR"], str(rt_a / "claude-config"))
            self.assertEqual(env_b["CLAUDE_CONFIG_DIR"], str(rt_b / "claude-config"))
            self.assertTrue((rt_a / "claude-config").is_dir())
            self.assertTrue((rt_b / "claude-config").is_dir())
            self.assertNotEqual(env_a["CLAUDE_CONFIG_DIR"], env_b["CLAUDE_CONFIG_DIR"])
            self.assertNotEqual(env_a["CLAUDE_CONFIG_DIR"], host_override)
            self.assertEqual(env_c["CLAUDE_CONFIG_DIR"], str(custom_dir))
            self.assertFalse((rt_c / "claude-config").exists())
            self.assertEqual(env_d["CLAUDE_CONFIG_DIR"], str(file_cfg_dir))
            self.assertFalse((rt_d / "claude-config").exists())

        exe = sys.executable
        _, default_flags = command({"client": "claude", "executable": exe})
        self.assertNotIn("--no-session-persistence", default_flags)
        self.assertEqual(default_flags[-2:], ["-p", TASK])

        _, disabled_flags = command({"client": "claude", "executable": exe, "session_persistence": False})
        self.assertIn("--no-session-persistence", disabled_flags)

        base_claude = [exe, *default_flags]
        cont_claude = _continuation_argv(base_claude, {"client": "claude"}, "NEXT")
        self.assertEqual(cont_claude, [*base_claude[:-2], "--continue", "-p", "NEXT"])

        base_no_persist = [exe, *disabled_flags]
        cont_no_persist = _continuation_argv(
            base_no_persist,
            {"client": "claude", "session_persistence": False},
            "NEXT",
        )
        self.assertNotIn("--continue", cont_no_persist)
        self.assertEqual(cont_no_persist, [*base_no_persist[:-1], "NEXT"])

        base_dsh = [exe, "--profile", "headless", "--json", TASK]
        self.assertEqual(
            _continuation_argv(base_dsh, {"client": "dsh"}, "NEXT", dsh_session_id="sess-42"),
            [*base_dsh[:-1], "--session-id", "sess-42", "NEXT"],
        )
        self.assertEqual(
            _continuation_argv(base_dsh, {"client": "dsh"}, "NEXT", dsh_session_id=None),
            [*base_dsh[:-1], "NEXT"],
        )
        self.assertEqual(_parse_dsh_session_id_line(b'{"type":"session","sessionId":"abc-123"}'), "abc-123")
        self.assertEqual(_parse_dsh_session_id_line(b'{"session_id":"snake-456"}'), "snake-456")
        self.assertIsNone(_parse_dsh_session_id_line(b"dsh: reasoning: plain text"))
        self.assertIsNone(_parse_dsh_session_id_line(b'{"sessionId":"--bad-flag"}'))

        base_codex = [exe, "exec", "-c", "otel.log_user_prompt=false", "--model", "gpt-5.4", TASK]
        self.assertEqual(
            _continuation_argv(base_codex, {"client": "codex"}, "NEXT"),
            [*base_codex[:-1], "NEXT"],
        )
        base_gemini = [exe, "--yolo", "-p", TASK]
        self.assertEqual(
            _continuation_argv(base_gemini, {"client": "gemini"}, "NEXT"),
            [*base_gemini[:-1], "NEXT"],
        )

    async def test_claude_auto_continue_injects_continue_preserves_key_and_stops_on_idle(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            window = cli(home, "open")
            keyfile = home / "seat.env"
            keyfile.write_text("ANTHROPIC_AUTH_TOKEN=first\nSEAT_ALT=second\n", encoding="utf-8")
            trace_file = home / "claude_trace.jsonl"
            fake_claude = home / "fake_claude.py"
            fake_claude.write_text(
                f"""import json, os, subprocess, sys
from pathlib import Path

trace = Path({str(trace_file)!r})
count_file = Path("turn_count.txt")
turn = int(count_file.read_text(encoding="utf-8")) + 1 if count_file.exists() else 1
count_file.write_text(str(turn), encoding="utf-8")

record = {{
    "turn": turn,
    "argv": sys.argv[1:],
    "token": os.environ.get("ANTHROPIC_AUTH_TOKEN"),
    "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
}}
with trace.open("a", encoding="utf-8") as fp:
    fp.write(json.dumps(record) + "\\n")

if turn == 1:
    src = Path("bot/main.py").read_text(encoding="utf-8")
    Path("bot/main.py").write_text(src + "\\n# v1 submission\\n", encoding="utf-8")
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
elif turn == 2:
    src = Path("bot/main.py").read_text(encoding="utf-8")
    Path("bot/main.py").write_text(src + "\\n# v2 continuation improvement\\n", encoding="utf-8")
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
else:
    # Turn 3 (2nd continuation): verify no edits triggers anti-nag early-stop cleanly.
    pass
""",
                encoding="utf-8",
            )
            base_argv = [
                sys.executable,
                str(fake_claude),
                "--permission-mode",
                "acceptEdits",
                "--safe-mode",
                "-p",
                TASK,
            ]
            result = await develop(
                home,
                window,
                p,
                base_argv,
                spec={
                    "client": "claude",
                    "env_file": str(keyfile),
                    "api_key_env": "ANTHROPIC_AUTH_TOKEN",
                    "alternate_key_env": "SEAT_ALT",
                },
            )
            self.assertEqual(result["returncode"], 0)
            self.assertEqual(result["restarts"], 0)
            self.assertEqual(result["continuations"], 2)
            self.assertIn("sha256", result["last"])
            self.assertEqual(cli(home, "status", 1)["entries"][p], result["last"]["sha256"])

            rows = [json.loads(line) for line in trace_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 3)
            self.assertNotIn("--continue", rows[0]["argv"])
            self.assertEqual(rows[1]["argv"][-3:-1], ["--continue", "-p"])
            self.assertEqual(rows[2]["argv"][-3:-1], ["--continue", "-p"])
            self.assertIn("safely locked in", rows[1]["argv"][-1])
            self.assertIn("0..3", rows[1]["argv"][-1])
            self.assertIn(result["last"]["sha256"], rows[2]["argv"][-1])
            # Credential and isolated CLAUDE_CONFIG_DIR must never rotate across continuations.
            self.assertEqual([r["token"] for r in rows], ["first", "first", "first"])
            self.assertEqual(len({r["config_dir"] for r in rows}), 1)
            self.assertEqual(Path(rows[0]["config_dir"]).name, "claude-config")
            # v2 edits synced back to persistent workspace.
            self.assertIn("# v2 continuation improvement", (home / "work" / p / "bot/main.py").read_text(encoding="utf-8"))

    async def test_dsh_auto_continue_parses_session_id_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            prepare(home, p, 1, [])
            window = cli(home, "open")
            trace_with_id = home / "dsh_with_id.jsonl"
            script_with_id = f"""import json, subprocess, sys
from pathlib import Path
turn_file = Path("dsh_turn.txt")
turn = int(turn_file.read_text(encoding="utf-8")) + 1 if turn_file.exists() else 1
turn_file.write_text(str(turn), encoding="utf-8")
with Path({str(trace_with_id)!r}).open("a", encoding="utf-8") as fp:
    fp.write(json.dumps({{"turn": turn, "argv": sys.argv[1:]}}) + "\\n")
print("dsh: reasoning: checking board", flush=True)
print(json.dumps({{"type": "session", "sessionId": "dsh-sess-789", "cwd": "."}}), flush=True)
if turn == 1:
    src = Path("bot/main.py").read_text(encoding="utf-8")
    Path("bot/main.py").write_text(src + "\\n# dsh v1\\n", encoding="utf-8")
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
elif turn == 2:
    src = Path("bot/main.py").read_text(encoding="utf-8")
    Path("bot/main.py").write_text(src + "\\n# dsh v2\\n", encoding="utf-8")
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
"""
            res_with = await develop(
                home,
                window,
                p,
                [sys.executable, "-c", script_with_id, TASK],
                spec={"client": "dsh"},
            )
            self.assertEqual(res_with["returncode"], 0)
            self.assertEqual(res_with["restarts"], 0)
            self.assertEqual(res_with["continuations"], 2)
            rows = [json.loads(line) for line in trace_with_id.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 3)
            self.assertNotIn("--session-id", rows[0]["argv"])
            self.assertEqual(rows[1]["argv"][-3:-1], ["--session-id", "dsh-sess-789"])
            self.assertEqual(rows[2]["argv"][-3:-1], ["--session-id", "dsh-sess-789"])

            # Fallback when no JSON sessionId is emitted.
            p2 = cli(home, "status", 1)["entries"]
            self.assertIn(p, p2)
            p_other = read(home / "config.json")["players"][1] if (home / "config.json").is_file() else "gemini"
            prepare(home, p_other, 1, [])
            trace_no_id = home / "dsh_no_id.jsonl"
            script_no_id = f"""import json, subprocess, sys
from pathlib import Path
turn_file = Path("dsh_turn2.txt")
turn = int(turn_file.read_text(encoding="utf-8")) + 1 if turn_file.exists() else 1
turn_file.write_text(str(turn), encoding="utf-8")
with Path({str(trace_no_id)!r}).open("a", encoding="utf-8") as fp:
    fp.write(json.dumps({{"turn": turn, "argv": sys.argv[1:]}}) + "\\n")
print("plain output without session json", flush=True)
if turn == 1:
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
"""
            res_without = await develop(
                home,
                window,
                p_other,
                [sys.executable, "-c", script_no_id, TASK],
                spec={"client": "dsh", "json": False},
            )
            self.assertEqual(res_without["returncode"], 0)
            self.assertEqual(res_without["continuations"], 1)
            rows_no_id = [json.loads(line) for line in trace_no_id.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows_no_id), 2)
            self.assertNotIn("--session-id", rows_no_id[1]["argv"])

    async def test_auto_continue_guards_and_codex_meter_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            players = cli(home, "init")["players"]
            p = players[0]
            prepare(home, p, 1, [])
            window = cli(home, "open")

            def make_counter_script(log_path: Path, *, always_edit: bool = False):
                return f"""import subprocess, sys
from pathlib import Path
log = Path({str(log_path)!r})
n = int(log.read_text(encoding="utf-8")) + 1 if log.exists() else 1
log.write_text(str(n), encoding="utf-8")
if n == 1 or {always_edit!r}:
    src = Path("bot/main.py").read_text(encoding="utf-8")
    Path("bot/main.py").write_text(src + f"\\n# rev {{n}}\\n", encoding="utf-8")
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
"""

            # 1. spec=None never continues even when argv[-1] == TASK and ample time remains.
            c1 = home / "count_none.txt"
            res_none = await develop(
                home, window, p, [sys.executable, "-c", make_counter_script(c1), TASK], spec=None
            )
            self.assertEqual(res_none["continuations"], 0)
            self.assertEqual(int(c1.read_text(encoding="utf-8")), 1)

            # 2. Insufficient remaining time (< min_continue_seconds=180s) does not continue.
            c2 = home / "count_short.txt"
            short_window = dict(window, deadline_unix=time.time() + 30)
            res_short = await develop(
                home,
                short_window,
                p,
                [sys.executable, "-c", make_counter_script(c2), TASK],
                spec={"client": "gemini"},
            )
            self.assertEqual(res_short["continuations"], 0)
            self.assertEqual(int(c2.read_text(encoding="utf-8")), 1)

            # 3. max_continuations caps continuation turns even when every turn submits a new version.
            c3 = home / "count_cap.txt"
            res_cap = await develop(
                home,
                window,
                p,
                [sys.executable, "-c", make_counter_script(c3, always_edit=True), TASK],
                spec={"client": "gemini", "max_continuations": 1},
            )
            self.assertEqual(res_cap["continuations"], 1)
            self.assertEqual(res_cap["restarts"], 0)
            self.assertEqual(int(c3.read_text(encoding="utf-8")), 2)

            # 3b. argv[-1] != TASK and auto_continue=False do not continue.
            c_non_task = home / "count_non_task.txt"
            res_non_task = await develop(
                home,
                window,
                p,
                [sys.executable, "-c", make_counter_script(c_non_task)],
                spec={"client": "gemini"},
            )
            self.assertEqual(res_non_task["continuations"], 0)
            self.assertEqual(int(c_non_task.read_text(encoding="utf-8")), 1)

            c_disabled = home / "count_disabled.txt"
            res_disabled = await develop(
                home,
                window,
                p,
                [sys.executable, "-c", make_counter_script(c_disabled), TASK],
                spec={"client": "gemini", "auto_continue": False},
            )
            self.assertEqual(res_disabled["continuations"], 0)
            self.assertEqual(int(c_disabled.read_text(encoding="utf-8")), 1)

            # 3c. Non-idle unchanged continuation (elapsed >= idle_continue_stop_seconds) continues up to max_continuations.
            c_non_idle = home / "count_non_idle.txt"
            res_non_idle = await develop(
                home,
                window,
                p,
                [sys.executable, "-c", make_counter_script(c_non_idle), TASK],
                spec={"client": "gemini", "max_continuations": 2, "idle_continue_stop_seconds": 0.0},
            )
            self.assertEqual(res_non_idle["continuations"], 2)
            self.assertEqual(int(c_non_idle.read_text(encoding="utf-8")), 3)

            # 4. CodexMeter OTLP -c flags and live endpoint are preserved across continuation launches.
            codex_trace = home / "codex_trace.jsonl"
            fake_codex = home / "fake_codex.py"
            fake_codex.write_text(
                f"""import json, re, subprocess, sys, urllib.request
from pathlib import Path
turn_file = Path("codex_turn.txt")
turn = int(turn_file.read_text(encoding="utf-8")) + 1 if turn_file.exists() else 1
turn_file.write_text(str(turn), encoding="utf-8")
endpoint = None
for a in sys.argv[1:]:
    m = re.search(r'endpoint="([^"]+/v1/logs)"', a)
    if m:
        endpoint = m.group(1)
        break
assert endpoint is not None, f"missing CodexMeter OTLP flag in {{sys.argv}}"
req = urllib.request.Request(
    endpoint,
    data=b'{{"resourceLogs":[]}}',
    headers={{"Content-Type": "application/json"}},
    method="POST",
)
with urllib.request.urlopen(req, timeout=5) as resp:
    status = resp.status
with Path({str(codex_trace)!r}).open("a", encoding="utf-8") as fp:
    fp.write(json.dumps({{"turn": turn, "endpoint": endpoint, "status": status, "prompt": sys.argv[-1]}}) + "\\n")
if turn == 1:
    src = Path("bot/main.py").read_text(encoding="utf-8")
    Path("bot/main.py").write_text(src + "\\n# codex v1\\n", encoding="utf-8")
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
""",
                encoding="utf-8",
            )
            comp_window = dict(window, latency_compensation=True)
            res_codex = await develop(
                home,
                comp_window,
                p,
                [sys.executable, str(fake_codex), "exec", "--sandbox", "workspace-write", TASK],
                spec={"client": "codex"},
            )
            self.assertEqual(res_codex["returncode"], 0)
            self.assertEqual(res_codex["continuations"], 1)
            self.assertEqual(res_codex["restarts"], 0)
            codex_rows = [json.loads(line) for line in codex_trace.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(codex_rows), 2)
            self.assertEqual(codex_rows[0]["endpoint"], codex_rows[1]["endpoint"])
            self.assertEqual([r["status"] for r in codex_rows], [200, 200])
            self.assertIn("safely locked in", codex_rows[1]["prompt"])

            # 5. RelayMeter proxy URL and latency accounting stay alive across continuation turns.
            from relay_meter import RelayMeter

            async def ok_relay(reader, writer):
                try:
                    header = await reader.readuntil(b"\r\n\r\n")
                    length = 0
                    for line in header.decode("latin1").splitlines():
                        if line.lower().startswith("content-length:"):
                            length = int(line.split(":", 1)[1].strip())
                    if length:
                        await reader.readexactly(length)
                    body = b'{"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}'
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                        b"Connection: close\r\nContent-Length: "
                        + str(len(body)).encode()
                        + b"\r\n\r\n"
                        + body
                    )
                    await writer.drain()
                finally:
                    writer.close()

            relay_srv = await asyncio.start_server(ok_relay, "127.0.0.1", 0)
            self.addAsyncCleanup(relay_srv.wait_closed)
            self.addCleanup(relay_srv.close)
            relay_trace = home / "relay_trace.jsonl"
            relay_script = f"""import json, os, subprocess, sys, urllib.request
from pathlib import Path
turn_file = Path("relay_turn.txt")
turn = int(turn_file.read_text(encoding="utf-8")) + 1 if turn_file.exists() else 1
turn_file.write_text(str(turn), encoding="utf-8")
url = os.environ["GOOGLE_GEMINI_BASE_URL"] + "/models/x:generateContent"
with urllib.request.urlopen(url, b"{{}}", timeout=5) as resp:
    status = resp.status
with Path({str(relay_trace)!r}).open("a", encoding="utf-8") as fp:
    fp.write(json.dumps({{"turn": turn, "url": os.environ["GOOGLE_GEMINI_BASE_URL"], "status": status}}) + "\\n")
if turn == 1:
    src = Path("bot/main.py").read_text(encoding="utf-8")
    Path("bot/main.py").write_text(src + "\\n# relay v1\\n", encoding="utf-8")
    subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
"""
            with patch.object(
                RelayMeter,
                "_connect",
                lambda _: asyncio.open_connection(*relay_srv.sockets[0].getsockname()),
            ):
                res_relay = await develop(
                    home,
                    comp_window,
                    p,
                    [sys.executable, "-c", relay_script, TASK],
                    spec={"client": "gemini", "base_url": "https://example.invalid"},
                )
            self.assertEqual(res_relay["returncode"], 0)
            self.assertEqual(res_relay["continuations"], 1)
            self.assertEqual(res_relay["restarts"], 0)
            relay_rows = [json.loads(line) for line in relay_trace.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(relay_rows), 2)
            self.assertEqual(relay_rows[0]["url"], relay_rows[1]["url"])
            self.assertEqual([r["status"] for r in relay_rows], [200, 200])
            self.assertGreaterEqual(res_relay["latency"]["attempts"], 2)

    def test_prepare_writes_compact_review_without_timelines_and_attaches_analytics(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            players = cli(home, "init")["players"]
            p = players[0]
            plan_id = "plan-hash-r1"
            (home / "round-1").mkdir(parents=True)
            (home / "round-1" / "analytics.json").write_bytes(encode({
                "round": 1,
                "plan_id": plan_id,
                "wins": {players[0]: 3, players[1]: 1, players[2]: 0, players[3]: 0},
                "draws": 0,
                "win_reasons": {"life_zero": 3, "commander_damage": 1},
                "players": {
                    players[0]: {
                        "wins": 3,
                        "mean_placement": 1.25,
                        "forfeits_count": 0,
                        "bot_stats": {"total_bytes": 99999},
                        "development": {"tokens": 1234567, "elapsed": 1800.0},
                        "decision_ms": {"count": 50, "mean": 12.3, "max": 80.0},
                    },
                    players[1]: {
                        "wins": 1,
                        "mean_placement": 2.25,
                        "forfeits_count": 0,
                        "development": {"tokens": 999999},
                    },
                    players[2]: {"wins": 0, "mean_placement": 3.0, "forfeits_count": 1},
                    players[3]: {"wins": 0, "mean_placement": 3.5, "forfeits_count": 0},
                },
            }))

            heavy_frames = [
                {"step": i, "turn": i // 5 + 1, "life": [40, 40, 40, 40], "board": [["Card " + "x" * 120] * 10] * 4}
                for i in range(400)
            ]
            raw_round = {
                "round": 1,
                "state": "review",
                "plan_id": plan_id,
                "wins": {players[0]: 3, players[1]: 1, players[2]: 0, players[3]: 0},
                "draws": 0,
                "entries": {pl: f"sha-{pl}" for pl in players},
                "decks": {pl: {"commanders": ["Sol Ring"], "main": {"Forest": 99}} for pl in players},
                "games": [{"id": "r1-g1", "seats": players, "seed": 42}],
                "results": {"r1-g1": {"winner": players[0], "public_log": ["T1 start", "T10 win"]}},
                "timelines": {"r1-g1": heavy_frames},
            }
            raw_size = len(encode([raw_round]))
            self.assertGreater(raw_size, 1_500_000)

            folder = prepare(home, p, 2, [raw_round])
            # Caller's dict must not be mutated (portal/dashboard keeps timelines intact).
            self.assertIn("timelines", raw_round)

            review_bytes = (folder / "review.json").read_bytes()
            self.assertLess(len(review_bytes), 10_000)
            review = read(folder / "review.json")
            self.assertEqual(len(review), 1)
            r0 = review[0]
            self.assertNotIn("timelines", r0)
            self.assertEqual(r0["round"], 1)
            self.assertEqual(r0["state"], "review")
            self.assertEqual(r0["wins"], raw_round["wins"])
            self.assertEqual(r0["draws"], 0)
            self.assertEqual(r0["decks"], raw_round["decks"])
            self.assertEqual(r0["results"], raw_round["results"])
            self.assertEqual(r0["games"], raw_round["games"])
            self.assertEqual(r0["entries"], raw_round["entries"])
            self.assertEqual(r0["analytics_summary"], {
                "wins": {players[0]: 3, players[1]: 1, players[2]: 0, players[3]: 0},
                "mean_placement": {players[0]: 1.25, players[1]: 2.25, players[2]: 3.0, players[3]: 3.5},
                "forfeits_count": {players[0]: 0, players[1]: 0, players[2]: 1, players[3]: 0},
                "win_reasons": {"life_zero": 3, "commander_damage": 1},
            })
            # Private telemetry from analytics.json must never leak into contestant review.json.
            review_text = review_bytes.decode("utf-8")
            self.assertNotIn("bot_stats", review_text)
            self.assertNotIn("development", review_text)
            self.assertNotIn("decision_ms", review_text)
            self.assertNotIn("1234567", review_text)

            # TASK.md for Round 2+ reflects compact review.json (no stale timelines promise).
            task_md = (folder / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("analytics_summary", task_md)
            self.assertNotIn("`timelines`", task_md)

            # Mismatched plan_id in analytics.json must not attach stale analytics_summary.
            stale_round = dict(raw_round, plan_id="different-plan-id")
            compacted_stale = compact_review_rounds(home, [stale_round])
            self.assertNotIn("timelines", compacted_stale[0])
            self.assertNotIn("analytics_summary", compacted_stale[0])

    def test_thinking_capture_flags_settings_and_transcript_archival(self):
        from harness import _archive_seat_transcripts

        exe = sys.executable
        # Claude defaults to stream-json + verbose before -p, and writes showThinkingSummaries setting.
        _, claude_flags = command({"client": "claude", "executable": exe})
        self.assertIn("--output-format", claude_flags)
        self.assertIn("stream-json", claude_flags)
        self.assertIn("--verbose", claude_flags)
        self.assertEqual(claude_flags[-2:], ["-p", TASK])
        _, claude_plain = command({"client": "claude", "executable": exe, "stream_json": False})
        self.assertNotIn("--output-format", claude_plain)

        # Codex supports optional reasoning effort, reasoning summary, and --json flags.
        _, codex_flags = command({
            "client": "codex",
            "executable": exe,
            "model": "gpt-6.3-astra",
            "codex_reasoning_effort": "high",
            "codex_reasoning_summary": "detailed",
            "json": True,
        })
        self.assertIn('model_reasoning_effort="high"', codex_flags)
        self.assertIn('model_reasoning_summary="detailed"', codex_flags)
        self.assertIn("--json", codex_flags)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "season"
            rt = root / "rt"
            (rt / "tmp").mkdir(parents=True)
            env = build_client_env(rt / "tmp", rt, spec={"client": "claude"})
            settings_path = Path(env["CLAUDE_CONFIG_DIR"]) / "settings.json"
            self.assertTrue(settings_path.is_file())
            self.assertEqual(json.loads(settings_path.read_text(encoding="utf-8")), {"showThinkingSummaries": True})

            # Populate a fake Claude project session JSONL and archive it.
            proj_dir = Path(env["CLAUDE_CONFIG_DIR"]) / "projects" / "ws-test"
            proj_dir.mkdir(parents=True)
            (proj_dir / "sess-1.jsonl").write_text('{"type":"assistant","thinking":"hello"}\n', encoding="utf-8")
            copied_cc = _archive_seat_transcripts(home, 1, "claude-code", rt, {"client": "claude"})
            self.assertEqual(len(copied_cc), 1)
            self.assertTrue(copied_cc[0].is_file())
            self.assertIn('"hello"', copied_cc[0].read_text(encoding="utf-8"))

            # Populate a fake agy brain transcript_full.jsonl and archive it.
            brain_root = root / "agy-brain"
            logs_dir = brain_root / "conv-abc-123" / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            (logs_dir / "transcript_full.jsonl").write_text('{"thinking":"deep thought"}\n', encoding="utf-8")
            (logs_dir / "transcript.jsonl").write_text('{"thinking":"compact"}\n', encoding="utf-8")
            copied_agy = _archive_seat_transcripts(
                home, 1, "gemini", rt, {"client": "agy"}, ("conv-abc-123", "../escape"),
                agy_brain_root=brain_root,
            )
            self.assertEqual(len(copied_agy), 2)
            names = {p.name for p in copied_agy}
            self.assertEqual(names, {"agy-conv-abc-123-transcript_full.jsonl", "agy-conv-abc-123-transcript.jsonl"})
