import sys
import tempfile
import time
import unittest
from pathlib import Path

from arena import read
from harness import develop, prepare
from league import cli


class Development(unittest.IsolatedAsyncioTestCase):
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
