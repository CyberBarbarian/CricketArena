"""Harmless integration checks against an actual installed sandbox."""
import ast
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import judge
from sandbox import isolated


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    def test_runner_limits_cover_match_timeout(self):
        runner = Path(__file__).resolve().parent.parent / "src" / "isolation" / "runner.py"
        tree = ast.parse(runner.read_text(encoding="utf-8"))
        constants = {
            node.targets[0].id: ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        }
        self.assertGreater(constants["WALL_TIMEOUT_MS"], judge.MATCH_TIMEOUT_SEC * 1000)
        self.assertGreaterEqual(constants["CPU_LIMIT_SEC"], 120)

    async def test_starter(self):
        request = {"protocol": 1, "seat": 0, "view": {},
                   "decision": {"kind": "pickNumber", "min": 0}}
        async with isolated(Path(__file__).resolve().parent.parent / "starter" / "bot") as proc:
            for n in (2, 7):
                request["decision"]["min"] = n
                proc.stdin.write(json.dumps(request).encode() + b"\n")
                await proc.stdin.drain()
                reply = await asyncio.wait_for(proc.stdout.readline(), timeout=3)
                self.assertEqual(json.loads(reply), {"action": {"kind": "pickNumber", "n": n}})

    async def test_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            bot = Path(directory)
            (bot / "main.py").write_text("""
import json, os, socket, sys, time
def denied(fn):
    try:
        fn()
    except (OSError, MemoryError):
        return True
    return False

for line in sys.stdin:
    print(json.dumps([json.loads(line), os.getcwd(), os.getpid(),
                      denied(socket.socket), denied(lambda: open('/etc/passwd')),
                      denied(lambda: open('temp','w')), denied(lambda: bytearray(280 << 20))]))
    time.sleep(60)
""", encoding="utf-8")
            async with isolated(bot) as proc:
                proc.stdin.write(b"123\n")
                await proc.stdin.drain()
                reply = await asyncio.wait_for(proc.stdout.readline(), timeout=3)
                self.assertEqual(reply, b'[123, "/bot", 1, true, true, true, true]\n')
            self.assertIsNotNone(proc.returncode)

    async def test_no_fallback(self):
        with patch("sandbox._command", return_value=["unavailable-arena-runtime"]):
            with self.assertRaises(RuntimeError):
                async with isolated(Path("starter/bot")):
                    self.fail("unexpected execution")
