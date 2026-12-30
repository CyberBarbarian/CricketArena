"""Tests for native Antigravity CLI (`agy`) metering, isolation, and continuation."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

import agy_meter
import harness
from latency import LatencyBudget
from league import cli


class TestAgyMeter(unittest.TestCase):
    def test_step_updates_and_cumulative_result_no_double_count(self):
        budget = LatencyBudget(1000.0, 2000.0)
        meter = agy_meter.AgyStreamMeter(budget)

        lines = [
            json.dumps({"event": "init", "conversation_id": "conv-123", "init": {"model": "gemini-4-carbon-high"}}),
            json.dumps({
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-123",
                    "step_index": 1,
                    "state": "ACTIVE",
                    "step_type": "agent_response",
                    "text_delta": "hi",
                },
            }),
            json.dumps({
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-123",
                    "step_index": 1,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "duration_seconds": 2.15,
                    "usage": {
                        "input_tokens": 16273,
                        "output_tokens": 22,
                        "thinking_tokens": 20,
                        "cache_read_tokens": 0,
                        "total_tokens": 16295,
                    },
                },
            }),
            # Cumulative result line after turn 1 must NOT double count.
            json.dumps({
                "event": "result",
                "result": {
                    "conversation_id": "conv-123",
                    "status": "SUCCESS",
                    "usage": {
                        "input_tokens": 16273,
                        "output_tokens": 22,
                        "thinking_tokens": 20,
                        "cache_read_tokens": 0,
                    },
                },
            }),
            # Continuation turn 2: step 4 and step 6 with cache hits
            json.dumps({
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-123",
                    "step_index": 4,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "duration_seconds": 3.87,
                    "usage": {
                        "input_tokens": 2430,
                        "output_tokens": 60,
                        "thinking_tokens": 20,
                        "cache_read_tokens": 14079,
                    },
                },
            }),
            # Duplicate delivery of step 4 must be ignored
            json.dumps({
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-123",
                    "step_index": 4,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "duration_seconds": 3.87,
                    "usage": {
                        "input_tokens": 2430,
                        "output_tokens": 60,
                        "thinking_tokens": 20,
                        "cache_read_tokens": 14079,
                    },
                },
            }),
            json.dumps({
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-123",
                    "step_index": 6,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "duration_seconds": 1.63,
                    "usage": {
                        "input_tokens": 2143,
                        "output_tokens": 7,
                        "thinking_tokens": 5,
                        "cache_read_tokens": 14460,
                    },
                },
            }),
            json.dumps({
                "event": "result",
                "result": {
                    "conversation_id": "conv-123",
                    "status": "SUCCESS",
                    "usage": {
                        "input_tokens": 20846,
                        "output_tokens": 89,
                        "thinking_tokens": 45,
                        "cache_read_tokens": 28539,
                    },
                },
            }),
        ]
        for idx, line in enumerate(lines):
            meter.feed_line(line.encode("utf-8"), now=1010.0 + idx)

        self.assertEqual(meter.conversation_id, "conv-123")
        report = budget.report(1050.0)
        self.assertEqual(report["attempts"], 3)
        self.assertEqual(report["credited_seconds"], 0.0)
        tok = report["tokens"]
        # input_tokens = sum(uncached + cache_read) = 16273 + (2430+14079) + (2143+14460) = 49385
        self.assertEqual(tok["input_tokens"], 49385)
        self.assertEqual(tok["cached_tokens"], 28539)
        self.assertEqual(tok["output_tokens"], 89)
        self.assertEqual(tok["reasoning_tokens"], 45)
        self.assertEqual(tok["total_tokens"], 49385 + 89)
        self.assertEqual(tok["usage_events"], 3)

    def test_result_fallback_delta_when_no_step_usage(self):
        budget = LatencyBudget(1000.0, 2000.0)
        meter = agy_meter.AgyStreamMeter(budget)
        meter.feed_line(
            json.dumps({
                "event": "result",
                "result": {
                    "conversation_id": "conv-fb",
                    "usage": {"input_tokens": 1000, "cache_read_tokens": 0, "output_tokens": 50, "thinking_tokens": 10},
                },
            }).encode("utf-8"),
            now=1005.0,
        )
        meter.feed_line(
            json.dumps({
                "event": "result",
                "result": {
                    "conversation_id": "conv-fb",
                    "usage": {"input_tokens": 1200, "cache_read_tokens": 900, "output_tokens": 80, "thinking_tokens": 25},
                },
            }).encode("utf-8"),
            now=1010.0,
        )
        tok = budget.report(1015.0)["tokens"]
        # Turn 1: in=1000, cache=0, out=50, think=10
        # Turn 2 delta: raw_in=200, cache=900 -> total_in=1100, out=30, think=15
        self.assertEqual(tok["input_tokens"], 2100)
        self.assertEqual(tok["cached_tokens"], 900)
        self.assertEqual(tok["output_tokens"], 80)
        self.assertEqual(tok["reasoning_tokens"], 25)
        self.assertEqual(tok["usage_events"], 2)

    def test_prepare_argv_and_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = agy_meter.write_agy_settings(Path(tmp))
            data = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertFalse(data["allowNonWorkspaceAccess"])
            self.assertTrue(data["enableTerminalSandbox"])
            self.assertTrue(data["disableSlashCommands"])
            self.assertEqual(data["permissions"]["deny"], ["mcp(*)"])

            base = ["agy.exe", "--model", "gemini-4-carbon-high", "--sandbox", "-p", harness.TASK]
            prepared = agy_meter.prepare_agy_argv(base, settings_path=cfg)
            self.assertEqual(
                prepared,
                [
                    "agy.exe", "--model", "gemini-4-carbon-high", "--sandbox",
                    "--output-format", "stream-json", "--settings", str(cfg),
                    "-p", harness.TASK,
                ],
            )
            # Idempotent
            self.assertEqual(agy_meter.prepare_agy_argv(prepared, settings_path=cfg), prepared)

            cont = harness._continuation_argv(
                prepared,
                {"client": "agy"},
                "NEXT PROMPT",
                agy_conversation_id="conv-abc",
            )
            self.assertEqual(
                cont,
                [
                    "agy.exe", "--model", "gemini-4-carbon-high", "--sandbox",
                    "--output-format", "stream-json", "--settings", str(cfg),
                    "--conversation", "conv-abc", "-p", "NEXT PROMPT",
                ],
            )

    def test_develop_native_agy_metering_isolation_and_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "season"
            player = cli(home, "init")["players"][0]
            harness.prepare(home, player, 1, [])
            window = dict(cli(home, "open"), latency_compensation=True)

            # Fake agy CLI script that records argv + settings JSON, submits on turn 1,
            # emits stream-json events, and verifies --conversation on turn 2.
            fake_cli = Path(tmp) / "fake_agy.py"
            trace_out = Path(tmp) / "invocations.jsonl"
            fake_cli.write_text(
                "\n".join([
                    "import json, pathlib, subprocess, sys",
                    "args = sys.argv[1:]",
                    f"out = pathlib.Path({str(trace_out)!r})",
                    "cfg_data = None",
                    "if '--settings' in args:",
                    "    cfg_data = json.loads(pathlib.Path(args[args.index('--settings') + 1]).read_text(encoding='utf-8'))",
                    "with out.open('a', encoding='utf-8') as fh:",
                    "    fh.write(json.dumps({'args': args, 'settings': cfg_data}) + '\\n')",
                    "is_cont = '--conversation' in args",
                    "if not is_cont:",
                    "    subprocess.run([sys.executable, 'arena_cli.py', 'submit'], check=True)",
                    "    print(json.dumps({'event': 'init', 'conversation_id': 'conv-live-1', 'init': {'model': 'gemini-4-carbon-high'}}), flush=True)",
                    "    print(json.dumps({'event': 'step_update', 'step_update': {'conversation_id': 'conv-live-1', 'step_index': 1, 'state': 'DONE', 'step_type': 'agent_response', 'duration_seconds': 1.5, 'usage': {'input_tokens': 5000, 'cache_read_tokens': 0, 'output_tokens': 100, 'thinking_tokens': 40}}}), flush=True)",
                    "    print(json.dumps({'event': 'result', 'result': {'conversation_id': 'conv-live-1', 'status': 'SUCCESS', 'usage': {'input_tokens': 5000, 'cache_read_tokens': 0, 'output_tokens': 100, 'thinking_tokens': 40}}}), flush=True)",
                    "else:",
                    "    print(json.dumps({'event': 'step_update', 'step_update': {'conversation_id': 'conv-live-1', 'step_index': 3, 'state': 'DONE', 'step_type': 'agent_response', 'duration_seconds': 0.9, 'usage': {'input_tokens': 600, 'cache_read_tokens': 4800, 'output_tokens': 50, 'thinking_tokens': 15}}}), flush=True)",
                    "    print(json.dumps({'event': 'result', 'result': {'conversation_id': 'conv-live-1', 'status': 'SUCCESS', 'usage': {'input_tokens': 5600, 'cache_read_tokens': 4800, 'output_tokens': 150, 'thinking_tokens': 55}}}), flush=True)",
                ]),
                encoding="utf-8",
            )

            spec = {
                "client": "agy",
                "model": "gemini-4-carbon-high",
                "min_continue_seconds": 1.0,
                "max_continuations": 2,
                "idle_continue_stop_seconds": 90.0,
            }
            argv = [sys.executable, str(fake_cli), "--model", "gemini-4-carbon-high", "--sandbox", "-p", harness.TASK]
            res = asyncio.run(harness.develop(home, window, player, argv, spec=spec, seats_count=4))

            self.assertEqual(res["returncode"], 0)
            self.assertEqual(res["continuations"], 1)
            self.assertIn("sha256", res["last"])
            self.assertNotIn("error", res["last"])

            invocations = [json.loads(line) for line in trace_out.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(invocations), 2)
            # Turn 1 had stream-json and isolated settings denying mcp(*)
            self.assertIn("--output-format", invocations[0]["args"])
            self.assertIn("stream-json", invocations[0]["args"])
            self.assertEqual(invocations[0]["settings"]["permissions"]["deny"], ["mcp(*)"])
            self.assertFalse(invocations[0]["settings"]["allowNonWorkspaceAccess"])
            # Turn 2 resumed the exact conversation_id
            idx_conv = invocations[1]["args"].index("--conversation")
            self.assertEqual(invocations[1]["args"][idx_conv + 1], "conv-live-1")

            # Verify latency.json captured both turns' tokens without double counting
            lat = json.loads((home / "round-1" / f"{player}.latency.json").read_text(encoding="utf-8"))
            self.assertEqual(lat["attempts"], 2)
            self.assertEqual(lat["credited_seconds"], 0.0)
            tok = lat["tokens"]
            self.assertEqual(tok["input_tokens"], 5000 + 600 + 4800)
            self.assertEqual(tok["cached_tokens"], 4800)
            self.assertEqual(tok["output_tokens"], 150)
            self.assertEqual(tok["reasoning_tokens"], 55)
            self.assertEqual(tok["usage_events"], 2)


if __name__ == "__main__":
    unittest.main()
