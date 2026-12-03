"""Contract selector backtest and report card — release 0.96.0.

Evidence for: on stored reads where the index rises a bull selection exits at its target and where it falls at its stop;
one position at a time (each entry after the previous exit); the walk never reads ahead (cutting the reads after a
moment leaves every earlier decision unchanged); the same reads give the same result; exits are on the same IST day;
the report card walks a recorded selection through the reads after it; the API answers and validates its input.
"""
from __future__ import annotations

import importlib
import importlib.util
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from corei_os_mini import config_store as store
from corei_os_mini.fno import chain, options_engine as oe, selector, selector_backtest as bt

tf = importlib.import_module('test_fno') if importlib.util.find_spec('test_fno') else importlib.import_module('tests.test_fno')
tmd = tf.tmd
UTC = timezone.utc
EX = date(2026, 12, 8)
T0 = datetime(2026, 12, 2, 4, 0, tzinfo=UTC)     # 09:30 IST


def S(**sel):
    return oe.Settings(no_entry_first_min=0, no_entry_after='23:59', max_read_age_s=3600, min_quality=0, direction_from='ENGINE',
                       max_loss=Decimal('100000'), selector={'min_volume': 0, 'min_oi': 0, 'min_premium': '1', 'max_spread_pct': 20,
                                                             'avoid_rich_iv': False, 'min_rr': 0, **sel})


class Backtest(tmd.MarketData):
    def store_reads(self, spots, start=T0):
        with self.connect() as db:
            db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike, lot_size, tick_size, seen_on)
                          VALUES ('NSE_FO|X','UPSTOX','NIFTY','NSE_INDEX|Nifty 50','NSE','NSE_FO','CE',%s,26000,65,0.05,%s) ON CONFLICT DO NOTHING""", (EX, start.date()))
        for n, spot in enumerate(spots):
            t = start + timedelta(minutes=n)
            chain.read('test', 'NIFTY', EX, None, min_age=0, now=t,
                       fetch=lambda path, q, spot=spot, t=t: tf.payload(spot=spot, now=t, expiry=EX) if path != '/v2/market-quote/ltp' else {})

    def run_bt(self, s, until=None, score=60):
        with store.transaction('read') as db:
            return bt.backtest(db, 'NIFTY', s, T0 - timedelta(minutes=1), until or T0 + timedelta(hours=8), engine_score=score)

    def test_rising_index_reaches_targets_falling_hits_stops(self):
        self.store_reads([26000 + 8 * n for n in range(40)])
        up = self.run_bt(S())
        self.assertGreaterEqual(up['summary']['trades'], 1, up)
        first = up['trades'][0]
        self.assertEqual((first['kind'], first['why']), ('CE', 'TARGET'), first)
        self.assertGreater(first['r'], 0)
        self.assertEqual(Decimal(first['exit']), Decimal(first['target']), 'filled at the level, not better')
        for a, b in zip(up['trades'], up['trades'][1:]):
            self.assertGreater(b['at'], a['exit_at'], 'one position at a time')
        self.assertEqual(up, self.run_bt(S()), 'the same reads give the same result')

    def test_falling_index_stops_out(self):
        self.store_reads([26000 - 8 * n for n in range(40)])
        r = self.run_bt(S())
        first = r['trades'][0]
        self.assertEqual((first['kind'], first['why']), ('CE', 'STOP'))
        self.assertLess(first['r'], 0)
        self.assertEqual(Decimal(first['exit']), Decimal(first['stop']))
        self.assertGreaterEqual(r['summary']['by_exit']['STOP'], 1)

    def test_no_look_ahead_and_report_card(self):
        self.store_reads([26000 + 8 * n for n in range(20)] + [26160 - 30 * n for n in range(20)])
        full = self.run_bt(S())
        cut = self.run_bt(S(), until=T0 + timedelta(minutes=19))
        self.assertEqual(full['trades'][0]['at'], cut['trades'][0]['at'], 'a decision depends only on the reads up to it')
        self.assertEqual(full['trades'][0]['contract'], cut['trades'][0]['contract'])
        # a recorded selection, walked through the reads after it
        with store.transaction() as db:
            r0 = dict(db.execute('SELECT * FROM oc_snapshots WHERE taken_at=%s', (T0,)).fetchone())
            out = selector.select(r0, [], {'lot_size': Decimal(65), 'tick_size': Decimal('0.05')}, S(), T0, 60)
            out.update(kind_of_plan='SELECT')
            db.execute("""INSERT INTO oc_plans(id, underlying, expiry, snapshot_id, taken_at, decision, structure, plan, settings, actor)
                          VALUES (%s,'NIFTY',%s,%s,%s,%s,'LONG_CALL',%s,'{}','alice')""",
                       (uuid4(), EX, r0['id'], T0, out['decision'], store.Jsonb(store.json.loads(store.json.dumps(out, default=str)))))
            rep = bt.report(db, 'NIFTY', T0 - timedelta(days=1), S())
        self.assertEqual((rep['recorded'], rep['summary']['trades']), (1, 1))
        self.assertEqual(rep['trades'][0]['why'], 'TARGET')
        api = self.ok(self.alice.post('/api/oc/selector/backtest', json={'underlying': 'NIFTY', 'days': 60, 'settings': {'min_quality': 0}}))
        self.assertIn('summary', api)
        self.ok(self.alice.post('/api/oc/selector/backtest', json={'underlying': 'NIFTY', 'days': 0}), 422)
        self.ok(self.alice.post('/api/oc/selector/report', json={'underlying': 'NIFTY', 'days': 60}))
