import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from arena import read
from harness import TASK, develop, prepare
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
                },
            )
            self.assertEqual(result["restarts"], 1)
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
            fixture = Path(__file__).parent / "fixtures/local_client.py"
            new = await develop(home, window, p, [sys.executable, str(fixture), "elves"])
            self.assertNotEqual(initial, new["last"]["sha256"])
            self.assertEqual(read(folder / "receipt-1.json"), new["last"])
