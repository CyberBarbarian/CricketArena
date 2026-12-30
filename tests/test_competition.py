import json
import tempfile
import unittest
from pathlib import Path

from arena import read, package, encode
from fixtures.exercise import stage_fixture, DECKS
from judge import ENGINE, digest, play, replay


@unittest.skipUnless(ENGINE.exists(), "build Rust engine first")
class Adjudication(unittest.IsolatedAsyncioTestCase):
    async def test_bad_bot_isolated(self):
        with tempfile.TemporaryDirectory() as temp:
            stage, out = Path(temp) / "game", Path(temp) / "out"
            stage_fixture(stage, 42)
            game = read(stage / "game.json")
            codes = ["print('not-json')", "print('{\"action\":{\"kind\":\"invalid\"}}')",
                     "import time; time.sleep(20)"]
            for i, code in enumerate(codes):
                seat = stage / str(i)
                (seat / "bot/main.py").write_text("input()\n" + code, encoding="utf-8")
                game["entries"][DECKS[i]] = digest(package(seat))
            (stage / "game.json").write_bytes(encode(game))
            result = await play(stage, out, competition=True)
            self.assertEqual(result["winner"], DECKS[3])
            trace = out / "trace.jsonl"
            faults = [r["fault"] for r in map(json.loads, trace.read_bytes().splitlines()) if "fault" in r]
            self.assertEqual(faults, ["JSONDecodeError", "illegalAction", "TimeoutError"])
            metrics = read(out / "metrics.json")
            self.assertEqual(
                [metrics["per_seat"][DECKS[i]]["fault"] for i in range(4)],
                ["JSONDecodeError", "illegalAction", "TimeoutError", None],
            )
            self.assertGreaterEqual(metrics["per_seat"][DECKS[2]]["decision_ms_max"], 9000.0)
            self.assertEqual((await replay(trace))["winners"], [DECKS[3]])
