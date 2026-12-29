"""The collector's database writer when something cannot be saved (release 1.47.1).

Why it exists: on 27 Dec 2026 one event of a kind the database did not allow (CLOCK_UNSURE) made the collector undo and
rewrite its whole growing backlog once a second for 3.5 hours. Nothing was saved, about 22 GB went into the recovery
archive, the disk filled and the database stopped. These tests prove: every event kind the code emits is allowed; one
item the database refuses is set aside and reported while everything beside it is saved; an unreachable database is
retried with growing pauses and nothing is lost; the writer thread survives any error.
Must never: need a broker or the network. PostgreSQL tests need COREI_TEST_DATABASE_URL.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from corei_os_mini.md import store as md_store
from corei_os_mini.md.collector import Collector

import test_market_data as tm

NOW = datetime(2026, 12, 27, 22, 1, tzinfo=timezone.utc)
SOURCE = Path(__file__).parents[1] / 'src' / 'corei_os_mini'


def only_own_tests(cls):
    """The fixture class brings its own tests along; they already run where they live."""
    for name in dir(cls):
        if name.startswith('test_') and name not in cls.__dict__:
            setattr(cls, name, None)
    return cls


@only_own_tests
class WriteSafety(tm.MarketData):
    def setUp(self):
        super().setUp()
        _, accounts, _ = self.setup_accounts()
        self.account = accounts[0]['id']
        self.collector = Collector(self.root)

    def rows(self, query, *args):
        with self.connect() as db:
            return db.execute(query, args).fetchall()

    def latest(self, symbol='EURUSD', bid=1.08):
        return {(self.account, symbol): (self.account, symbol, bid, bid + 0.0001, None, NOW, NOW, 1)}

    def event(self, kind, **detail):
        return {'kind': kind, 'severity': 'WARNING', 'detail': detail, 'account_id': self.account, 'broker_symbol': 'EURUSD', 'plan_id': None}

    def spy(self):
        """store.write, counting only the calls that had something to save."""
        real, calls = md_store.write, []

        def write(batch):
            if any(batch.values()):
                calls.append(sorted(k for k, v in batch.items() if v))
            return real(batch)
        return patch('corei_os_mini.md.store.write', write), calls

    def quality(self, minute=NOW, symbol='EURUSD'):
        return {'account_id': self.account, 'broker_symbol': symbol, 'minute': minute, 'ticks': 5, 'latency_p50_ms': 10, 'latency_p95_ms': 20,
                'max_gap_ms': 100, 'spread_avg': 0.0001, 'spread_max': 0.0002, 'frozen_ms': 0, 'spikes': 0, 'deviation_bp': None, 'score': 100}

    def test_every_event_kind_the_code_emits_is_allowed_by_the_database(self):
        allowed = set(re.findall(r"'([A-Z_]+)'", self.rows(
            "SELECT pg_get_constraintdef(c.oid) AS d FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace "
            "WHERE c.conname='md_events_kind_check' AND n.nspname=current_schema()")[0]['d']))
        emitted = set()
        for path in [*(SOURCE / 'md').glob('*.py'), SOURCE / 'infra.py', SOURCE / 'recovery.py']:
            text = path.read_text()
            emitted |= set(re.findall(r"(?:record_event\(db, |\bevent\(|_event\()'([A-Z_]+)'", text))
            emitted |= set(re.findall(r"\{'kind': '([A-Z_]+)', 'severity'", text))
        self.assertIn('CLOCK_UNSURE', emitted, 'the scan must see the kind that caused the outage')
        self.assertEqual(sorted(emitted - allowed), [], 'an event kind the database refuses stops every write beside it')

    def test_the_kind_that_caused_the_outage_is_saved(self):
        self.collector.sink.events.append(self.event('CLOCK_UNSURE', measured_seconds=9900, kept_minutes=120, samples=5))
        self.collector.sink.latest.update(self.latest())
        self.collector.flush()
        self.assertEqual(len(self.rows("SELECT 1 FROM md_events WHERE kind='CLOCK_UNSURE'")), 1)
        self.assertEqual(len(self.rows('SELECT 1 FROM md_latest')), 1)

    def test_an_event_the_database_refuses_is_reported_and_holds_nothing_back(self):
        sink = self.collector.sink
        sink.events.extend([self.event('NOT_A_KIND', why='future code'), self.event('GAP', seconds=61)])
        sink.latest.update(self.latest())
        sink.quality.append(self.quality())
        spy, calls = self.spy()
        with spy:
            self.collector.flush()
            self.collector.flush()
        self.assertEqual(len(calls), 1, 'saved at the first try; the second flush had nothing to write')
        self.assertEqual((len(sink.events), len(sink.quality), len(sink.latest)), (0, 0, 0), 'nothing is kept for a retry')
        self.assertEqual(len(self.rows('SELECT 1 FROM md_latest')), 1)
        self.assertEqual(len(self.rows('SELECT 1 FROM md_quality')), 1)
        self.assertEqual(len(self.rows("SELECT 1 FROM md_events WHERE kind='GAP'")), 1)
        told = self.rows("SELECT severity, detail FROM md_events WHERE kind='ERROR'")
        self.assertEqual(len(told), 1)
        self.assertEqual((told[0]['detail']['refused_kind'], told[0]['detail']['refused_detail']), ('NOT_A_KIND', {'why': 'future code'}))
        self.assertIn('md_events_kind_check', told[0]['detail']['reason'])

    def test_one_refused_row_is_set_aside_and_the_rest_is_saved_without_a_loop(self):
        sink = self.collector.sink
        sink.latest.update(self.latest())
        sink.quality.extend([self.quality(), self.quality(minute=None, symbol='XAUUSD')])   # a row the table can never take
        sink.events.append(self.event('GAP', seconds=61))
        spy, calls = self.spy()
        with spy:
            self.collector.flush()
            tries = len(calls)
            for _ in range(5):
                self.collector.flush()
            self.assertEqual(len(calls), tries, 'the refused row is not tried again')
        self.assertEqual((len(sink.quality), len(sink.latest), len(sink.events)), (0, 0, 0))
        self.assertEqual([r['broker_symbol'] for r in self.rows('SELECT broker_symbol FROM md_quality')], ['EURUSD'])
        self.assertEqual(len(self.rows('SELECT 1 FROM md_latest')), 1)
        self.assertEqual(len(self.rows("SELECT 1 FROM md_events WHERE kind='GAP'")), 1)
        told = self.rows("SELECT severity, detail FROM md_events WHERE kind='ERROR'")
        self.assertEqual([(t['severity'], t['detail']['part'], t['detail']['items']) for t in told], [('CRITICAL', 'quality', 1)])
        files = list((self.root / 'rejected').glob('*quality.jsonl'))
        self.assertEqual(len(files), 1, 'the refused row is kept in a file, not lost')
        self.assertIn('XAUUSD', files[0].read_text())
        self.assertEqual(self.collector.set_aside, 1)

    def test_an_unreachable_database_is_retried_with_growing_pauses_and_loses_nothing(self):
        sink, clock = self.collector.sink, [1000.0]
        down = HTTPException(503, 'Database unreachable (it may be restarting). Try again in a moment.')
        with patch('corei_os_mini.md.collector.time.monotonic', lambda: clock[0]):
            with patch('corei_os_mini.md.store.write', side_effect=down) as write:
                waits = []
                for second in range(600):
                    sink.quality.append(self.quality(symbol=f'S{second}'))
                    before = write.call_count
                    self.collector.flush()
                    if write.call_count > before:
                        waits.append(second)
                    clock[0] += 1.0
            self.assertLessEqual(len(waits), 20, f'600 seconds of outage are a handful of tries, not 600: {waits}')
            self.assertGreaterEqual(waits[-1] - waits[-2], 30, 'the pause grows to about a minute')
            self.assertEqual(len(sink.quality), 600, 'everything waits for the database')
            clock[0] += 120
            self.collector.flush()
        self.assertEqual(len(sink.quality), 0)
        self.assertEqual(len(self.rows('SELECT 1 FROM md_quality')), 600)
        self.assertEqual(self.collector.write_fails, 0)

    def test_the_writer_thread_survives_any_error(self):
        calls = []

        def boom():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('unexpected')
            self.collector.stop_event.set()

        with patch.object(self.collector, 'flush', boom), patch.object(self.collector.stop_event, 'wait', lambda _=None: None):
            thread = threading.Thread(target=self.collector._write_loop)
            thread.start()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertGreaterEqual(len(calls), 2, 'the loop went on after the error')
        self.collector.stop_event.clear()

    def test_a_failed_journal_write_with_the_database_down_does_not_raise(self):
        class Worker:
            account_id = self.account

            def flush_journal(self):
                raise OSError(28, 'No space left on device')

        self.collector.workers['x'] = Worker()
        self.collector.sink.quality.append(self.quality())
        with patch('corei_os_mini.md.store.event', side_effect=HTTPException(503, 'Database unreachable')):
            self.collector.flush()   # 28 Dec 2026: this raised and the writer thread died; nothing was saved until a restart
        self.assertEqual(len(self.collector.sink.quality), 1, 'held back for the next try')
        del self.collector.workers['x']

    def test_pending_events_and_quality_are_bounded(self):
        from corei_os_mini.md import collector as mod
        sink = self.collector.sink
        with patch.object(mod, 'MAX_PENDING_EVENTS', 10), patch.object(mod, 'MAX_PENDING_QUALITY', 20):
            sink.put_back({'ticks': [], 'latest': {}, 'bars': [], 'status': {}, 'events': [self.event('GAP', n=i) for i in range(25)],
                           'quality': [self.quality(symbol=f'S{i}') for i in range(50)]})
        self.assertEqual((len(sink.events), len(sink.quality)), (10, 20))
        self.assertEqual(sink.events[-1]['detail']['n'], 24, 'the newest are kept')
        self.assertEqual(sink.dropped_rows, {'events': 15, 'quality': 30})
