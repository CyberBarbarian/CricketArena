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
