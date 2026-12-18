"""Offline checks with isolated accounts. No provider credentials required."""
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import token_meter as meter
import research_memory as store


class MeterTests(unittest.TestCase):
    def setUp(self):
        scope=ExitStack()
        self.addCleanup(scope.close)
        temp=scope.enter_context(tempfile.TemporaryDirectory())
        scope.enter_context(patch.object(store,'DB',Path(temp)/'users.db'))
        self.t=datetime(2026,12,18,9,0,tzinfo=meter.TZ)
        scope.enter_context(patch.object(meter,'now',side_effect=lambda:self.t))
        with store.connect() as c:
            for name in ['host','a','b']:
                c.execute('INSERT INTO users VALUES(?,?,?,?,?)',(name,name,'','','{}'))
            c.execute("INSERT INTO console_owner VALUES(1,'host')")
        meter.bind('a','/api/research/chat')
        self.addCleanup(meter.CURRENT.set,None)

    def row(self,owner='a',days=1):
        return next(r for r in meter.report('host',days)['users'] if r['policy']['owner']==owner)

    def policy(self,**changes):
        p=self.row()['policy']
        return meter.update('host',{**p,'paused':bool(p['paused']),**changes})

    def call(self,usage):
        with meter.charge('test',{'input':'must-not-persist'}) as receipt:
            receipt.update(usage=usage,choices=['private output'])

    def test_aggregation_by_owner_and_operation(self):
        self.call(dict(prompt_tokens=100,completion_tokens=10,total_tokens=110,prompt_cache_hit_tokens=25))
        meter.bind('a','/api/weekly/review')
        self.call(dict(input_tokens=5,output_tokens=6))
        meter.bind('b','/api/research/papers/summarize')
        self.call(dict(total_tokens=7))
        row=self.row()
        self.assertEqual((row['incoming'],row['outgoing'],row['total'],row['calls']),(105,16,121,2))
        self.assertEqual(len(row['features']),2)
        self.assertEqual(self.row('b')['total'],7)
        self.assertEqual(self.row('host')['calls'],0)
        with store.connect() as c:
            dump=str([tuple(r) for r in c.execute('SELECT * FROM token_events')])
        self.assertNotIn('must-not-persist',dump)
        self.assertNotIn('private output',dump)

    def test_daily_limit_warning_and_midnight(self):
        self.policy(daily=100)
        self.call(dict(total_tokens=80))
        self.assertIn('额度预警',self.row()['flags'])
        self.call(dict(total_tokens=25))
        with self.assertRaises(meter.LimitError):self.call({})
        self.assertEqual(self.row()['blocked'],1)
        self.t+=timedelta(days=1)
        self.call(dict(total_tokens=20))
        self.assertEqual(self.row()['total'],20)
        self.assertEqual(self.row(days=7)['total'],125)

    def test_rate_pause_restore(self):
        self.policy(rpm=1)
        self.call(dict(total_tokens=6))
        with self.assertRaises(meter.LimitError):self.call({})
        self.assertIn('高频调用',self.row()['flags'])
        self.t+=timedelta(seconds=61)
        self.policy(paused=True)
        with self.assertRaises(meter.LimitError):self.call({})
        self.policy(paused=False)
        self.call(dict(total_tokens=8))
        self.assertEqual((self.row()['calls'],self.row()['blocked']),(2,2))

    def test_only_admin_and_no_stale_changes(self):
        with self.assertRaises(store.ConsoleDenied):meter.report('a')
        with self.assertRaises(store.ConsoleDenied):meter.update('a',{})
        self.policy(daily=120)
        with self.assertRaises(ValueError):self.policy(revision=0)
        with self.assertRaises(ValueError):self.policy(daily=-1)
        with self.assertRaises(ValueError):self.policy(rpm=True)

    def test_unreported_failure_and_anomaly(self):
        for _ in range(3):
            self.call(dict(total_tokens=2200))
            self.t+=timedelta(days=1)
        self.call(dict(total_tokens=10760))
        self.call(None)
        with self.assertRaises(TimeoutError):
            with meter.charge('test',{}):raise TimeoutError()
        r=self.row()
        self.assertEqual((r['total'],r['failed'],r['missing']),(10760,1,1))
        self.assertIn('今日突增',r['flags'])
        self.assertGreater(r['used'],r['total'])
        self.assertEqual(r['baseline'],2200)

if __name__=='__main__':unittest.main()
