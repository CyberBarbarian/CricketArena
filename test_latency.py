import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from latency import LatencyBudget
from league import cli
from harness import prepare, develop
from portal import data


class BudgetTest(unittest.TestCase):
    def test_live_limits_and_overlap(self):
        b = LatencyBudget(0,900)
        b.begin(1,at=0)
        self.assertEqual(b.report(15)["credited_seconds"],0)
        self.assertEqual(b.report(131)["credited_seconds"],116)
        b.begin(2,at=100)
        b.first(1,at=140)
        b.first(2,at=150)
        self.assertEqual(b.report(150)["credited_seconds"],135)
        for i in range(3):
            start = 200 + i*200
            b.begin(i,at=start)
            b.first(i,at=start+180)
        self.assertEqual(b.report(900)["credited_seconds"],450)
        self.assertEqual(b.report(900)["deadline_unix"],1350)

    def test_retry_backoff_and_cutoff(self):
        b = LatencyBudget(0,900)
        b.begin(1,at=0)
        b.fail(1,True,at=2)
        b.retry(1,at=5)
        b.first(1,at=26)
        b.end(1,at=40)
        self.assertEqual(b.report(26)["credited_seconds"],11)
        b.begin(2,at=30)
        b.end(2,at=60)
        self.assertEqual(b.report(50)["credited_seconds"],16)

    def test_late_retry_does_not_move_credit(self):
        b = LatencyBudget(0,900)
        b.begin(1,at=0)
        b.begin(2,at=15)
        b.first(1,at=30)
        b.fail(2,True,at=150)
        self.assertEqual(b.report(150)["credited_seconds"],135)
        b.retry(2,at=155)
        self.assertEqual(b.report(155)["credited_seconds"],135)

    def test_token_usage_cumulative_after_first_and_retry(self):
        b = LatencyBudget(0, 900)
        empty = b.report(0)
        self.assertEqual(empty["tokens"], dict(
            input_tokens=0, cached_tokens=0, output_tokens=0,
            reasoning_tokens=0, total_tokens=0, usage_events=0,
        ))
        self.assertEqual(
            set(empty),
            {
                "started_unix", "observed_until_unix", "base_deadline_unix",
                "deadline_unix", "observed_seconds", "effective_seconds",
                "threshold", "per_wait_cap", "seat_cap", "attempts",
                "retries", "eligible_union", "credited_seconds", "tokens", "events",
            },
        )

        # Request 1 fails (no usage), retries, emits first token, then streams usage chunks.
        b.begin("req-1", at=0)
        b.fail("req-1", True, at=5)
        b.retry("req-1", at=10)
        first_ev = b.first("req-1", at=12)
        # Simulated cumulative SSE updates after `first()` already moved event to `_events`.
        b.usage("req-1", input_tokens=150, cached_tokens=100, output_tokens=1)
        b.usage("req-1", input_tokens=150, cached_tokens=100, output_tokens=45, reasoning_tokens=20)
        b.usage(first_ev, output_tokens=60, reasoning_tokens=25)

        # Request 2 had no usage fields (and rejects non-numeric/boolean values cleanly).
        b.begin("req-2", at=20)
        b.usage("req-2", input_tokens="SECRET_PROMPT_CANARY", cached_tokens=True)
        b.end("req-2", at=22)

        # Request 3 updates usage while still active before `first()`.
        b.begin("req-3", at=30)
        b.usage("req-3", input_tokens="200", cached_tokens=50, output_tokens=80, reasoning_tokens=30)
        b.first("req-3", at=35)

        rep = b.report(40)
        self.assertEqual(rep["attempts"], 4)
        self.assertEqual(rep["retries"], 1)
        self.assertNotIn("usage", rep["events"][0])
        self.assertNotIn("usage", rep["events"][2])
        self.assertEqual(rep["events"][1]["usage"], dict(
            input_tokens=150, cached_tokens=100, output_tokens=60, reasoning_tokens=25,
        ))
        self.assertEqual(rep["events"][3]["usage"], dict(
            input_tokens=200, cached_tokens=50, output_tokens=80, reasoning_tokens=30,
        ))
        for ev in rep["events"]:
            self.assertFalse(any(k.startswith("_") for k in ev))
        self.assertEqual(rep["tokens"], dict(
            input_tokens=350,
            cached_tokens=150,
            output_tokens=140,
            reasoning_tokens=55,
            total_tokens=490,
            usage_events=2,
        ))
        self.assertNotIn("SECRET_PROMPT_CANARY", json.dumps(rep))


class LiveDeadlineTest(unittest.IsolatedAsyncioTestCase):
    async def test_actual_submission_after_base_deadline(self):
        class ClockMeter:
            def __init__(self,budget,spec):
                self.budget=budget

            async def start(self):
                self.budget.begin(1)
                return 'http://127.0.0.1:1'

            async def close(self):
                self.budget.end(1)

        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            cfg=home/'config.json'
            cfg.write_text(json.dumps(dict(players=['alice','bob'],initial_minutes=1,
                revision_minutes=1,games_per_round=2,latency_compensation=True)))
            cli(home,'init','--config',cfg)
            prepare(home,'alice',1,[],seats_count=2)
            window=cli(home,'open')
            base=window['deadline_unix']=time.time()+2
            with closing(sqlite3.connect(home/'season.sqlite')) as db, db:
                db.execute('UPDATE rounds SET deadline=?',(base,))
            cmd=[sys.executable,'-c',"""import time,subprocess,sys
time.sleep(2.3)
subprocess.run([sys.executable,'arena_cli.py','submit'],check=True)
"""]
            original = Path.replace
            blocked = []
            def locked_once(path, target):
                if path.name == 'alice.latency.tmp' and not blocked and target.exists():
                    blocked.append(True)
                    raise PermissionError("Windows sharing conflict")
                return original(path,target)
            with patch('relay_meter.RelayMeter',ClockMeter), patch('latency.FREE',0.1), \
                    patch.object(Path,'replace',locked_once):
                result=await develop(home,window,'alice',cmd,
                    spec=dict(client='claude',base_url='https://example.invalid'),seats_count=2)
            self.assertEqual(result['returncode'],0)
            self.assertEqual(result['latency']['audit_write_failures'],1)
            self.assertFalse(result['latency']['audit_pending'])
            audit=json.loads((home/'round-1/alice.latency.json').read_bytes())
            self.assertEqual(audit['credited_seconds'],result['latency']['credited_seconds'])
            status=cli(home,'status',1)
            self.assertIn('alice',status['entries'])
            self.assertEqual(status['seat_deadlines']['bob'],base)
            self.assertAlmostEqual(status['seat_deadlines']['alice']-base,
                                   result['latency']['credited_seconds'],places=3)
            self.assertEqual(data(home)['rounds'][0]['state'],'open')
