"""Options desk (India) — release 0.91.0.

Evidence for: the exchange expiry calendar (NIFTY weekly Tuesday, SENSEX weekly Thursday, other indices monthly only, NSE
last Tuesday / BSE last Thursday, a holiday moves the expiry to the previous trading day) and its check against the broker
list; providers (Upstox built, other Indian brokers declared and refused plainly, no fall-back); strikes written as the
exchange writes them; the near future and basis read with the chain; scheduled reads (due only while the segment is open,
errors recorded, never fatal); pruning of old per-strike rows only; intraday series; the options engine (volatility view,
structure matrix, defined risk only, strikes by offset / delta / premium / wall, exact sizing by max loss, unlimited loss
refused, gates); plans recorded append-only with the read they used; the OPTIONS desk template with its settings.
"""
from __future__ import annotations

import importlib
import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException

from corei_os_mini.fno import calendar as fcal
from corei_os_mini.fno import chain, options_engine as oe, providers, scheduler

tf = importlib.import_module('test_fno') if importlib.util.find_spec('test_fno') else importlib.import_module('tests.test_fno')
tmd = tf.tmd
UTC, IST = timezone.utc, timezone(timedelta(hours=5, minutes=30))


class Pure(unittest.TestCase):
    def test_providers_and_strike_text(self):
        self.assertEqual([providers.code_for(u) for u in ('https://api.upstox.com', 'https://api.kite.trade', 'https://apiconnect.angelone.in', 'https://api.dhan.co', 'https://x.example')],
                         ['UPSTOX', 'ZERODHA', 'ANGELONE', 'DHAN', None])
        cat = {p['code']: p for p in providers.catalogue()}
        self.assertEqual(cat['UPSTOX']['status'], 'BUILT')
        self.assertTrue({'ZERODHA', 'ANGELONE', 'DHAN', 'FYERS'} <= {c for c, p in cat.items() if p['status'] == 'PLANNED'})
        self.assertEqual([chain._strike_text(v) for v in (25050.0, '25062.5', 100, '22050.00')], ['25050', '25062.5', '100', '22050'])
        up = providers.Upstox(lambda p, q: {'NSE_INDEX:India VIX': {'last_price': 12.5, 'instrument_token': 'NSE_INDEX|India VIX'},
                                            'NSE_FO:NIFTY26DECFUT': {'last_price': 26090.5, 'instrument_token': 'NSE_FO|1'}})
        self.assertEqual(up.ltp(['NSE_INDEX|India VIX', 'NSE_FO|1']), {'NSE_INDEX|India VIX': 12.5, 'NSE_FO|1': 26090.5})

    def setUp(self):
        self.rows, self.spot = chain.normalize_upstox(tf.payload())
        self.meta = chain.enrich(self.rows, self.spot, tf.EXPIRY, tf.NOW, r=0.0)

    def snap(self, **metrics):
        from corei_os_mini.fno import oc_intel
        intel = oc_intel.analyse(self.rows, self.spot, self.meta, tf.EXPIRY, tf.NOW, spec={'lot_size': 65})
        intel['metrics'].update(metrics)
        intel['quality']['score'] = 95
        return {'id': uuid4(), 'underlying': 'NIFTY', 'expiry': tf.EXPIRY, 'taken_at': tf.NOW, 'spot': self.spot, 'forward': self.meta['forward'],
                'rows': self.rows, 'intel': intel}

    def test_vol_view_direction_structure(self):
        s = oe.Settings()
        self.assertEqual(oe.vol_view({'iv_rank': 70, 'vrp': 3, 'gamma_regime': 'DAMPENING'}, s)[0], 'SELL')
        self.assertEqual(oe.vol_view({'iv_rank': 20, 'vrp': -2, 'gamma_regime': 'AMPLIFYING'}, s)[0], 'BUY')
        self.assertEqual(oe.vol_view({'iv_rank': 70, 'gamma_regime': 'AMPLIFYING'}, s)[0], 'NEUTRAL', 'one vote each way: no view')
        self.assertEqual(oe.direction({'score': 35}, None, s)[0], 'BULL')
        self.assertEqual(oe.direction({'score': 35}, -60, oe.Settings(direction_from='BOTH'))[0], 'NEUTRAL')
        self.assertEqual(oe.structure('BULL', 'SELL', s)[0], 'BULL_PUT_SPREAD')
        self.assertEqual(oe.structure('NEUTRAL', 'SELL', s)[0], 'IRON_CONDOR')
        self.assertIsNone(oe.structure('NEUTRAL', 'SELL', oe.Settings(allowed=['SHORT_STRANGLE']))[0], 'naked selling needs defined_risk_only off')
        self.assertEqual(oe.structure('NEUTRAL', 'SELL', oe.Settings(allowed=['SHORT_STRANGLE'], defined_risk_only=False))[0], 'SHORT_STRANGLE')
        self.assertIsNone(oe.structure('NEUTRAL', 'NEUTRAL', s)[0])

    def test_strike_rules(self):
        lv = {'call_wall': 26300.0, 'put_wall': 25700.0}
        self.assertEqual(oe.pick_strike(self.rows, 'CE', oe.StrikeRule(offset=2), 26000.0, lv), 26100.0)
        self.assertEqual(oe.pick_strike(self.rows, 'PE', oe.StrikeRule(offset=2), 26000.0, lv), 25900.0)
        self.assertEqual(oe.pick_strike(self.rows, 'CE', oe.StrikeRule(mode='WALL'), 26000.0, lv), 26300.0)
        d = oe.pick_strike(self.rows, 'CE', oe.StrikeRule(mode='DELTA', delta=0.25), 26000.0, lv)
        delta = next(r['ce']['corei']['delta'] for r in self.rows if r['strike'] == d)
        self.assertLess(abs(abs(delta) - 0.25), 0.06)
        p = oe.pick_strike(self.rows, 'PE', oe.StrikeRule(mode='PREMIUM', premium=Decimal('50')), 26000.0, lv)
        mids = {r['strike']: oe._mid(r['pe']) for r in self.rows}
        self.assertEqual(p, min(mids, key=lambda k: abs(mids[k] - 50)), 'the put whose premium is nearest ₹50')

    def test_plan_sizes_by_exact_max_loss_and_refuses_unlimited(self):
        s = oe.Settings(max_loss=Decimal('20000'), no_entry_first_min=0, max_read_age_s=3600)
        snap = self.snap(iv_rank=70, vrp=3, gamma_regime='DAMPENING')
        snap['intel']['score'] = 0
        p = oe.plan(snap, {'lot_size': Decimal('65')}, s, tf.NOW)
        self.assertEqual((p['decision'], p['structure'], p['vol_view']), ('PLAN', 'IRON_CONDOR', 'SELL'), p.get('held'))
        self.assertEqual(len(p['legs']), 4)
        per = Decimal(p['per_lot_max_loss'])
        self.assertEqual(p['lots'], min(10, int(Decimal('20000') // per)))
        self.assertLessEqual(-Decimal(p['max_loss']), Decimal('20000'), 'the whole position stays inside the budget')
        self.assertEqual(-Decimal(p['max_loss']), per * p['lots'])
        self.assertTrue(p['exits']['stop_loss_rupees'] and p['exits']['time_exit_ist'] == '15:10')
        naked = oe.plan(snap, {'lot_size': Decimal('65')}, oe.Settings(allowed=['SHORT_STRANGLE'], defined_risk_only=False, no_entry_first_min=0, max_read_age_s=3600), tf.NOW)
        self.assertEqual(naked['decision'], 'WAIT')
        self.assertTrue(any(h.startswith('UNLIMITED_LOSS') for h in naked['held']))
        tight = oe.plan(snap, {'lot_size': Decimal('65')}, oe.Settings(max_loss=Decimal('100'), no_entry_first_min=0, max_read_age_s=3600), tf.NOW)
        self.assertTrue(any(h.startswith('BUDGET') for h in tight['held']))
        again = oe.plan(snap, {'lot_size': Decimal('65')}, s, tf.NOW)
        self.assertEqual((again['legs'], again['lots'], again['max_loss']), (p['legs'], p['lots'], p['max_loss']), 'same read, same settings: same plan')

    def test_gates(self):
        snap = self.snap(iv_rank=20, vrp=-2, gamma_regime='AMPLIFYING')
        snap['intel']['score'] = 50
        late = dict(snap, taken_at=datetime(2026, 12, 1, 9, 30, tzinfo=UTC))      # 15:00 IST
        p = oe.plan(late, {'lot_size': Decimal('65')}, oe.Settings(max_read_age_s=60, max_loss=Decimal('100000')), late['taken_at'] + timedelta(minutes=10))
        self.assertEqual(p['decision'], 'HOLD')
        self.assertTrue(any(h.startswith('STALE_READ') for h in p['held']) and any(h.startswith('NO_ENTRY_AFTER') for h in p['held']), p['held'])
        early = dict(snap, taken_at=datetime(2026, 12, 1, 3, 50, tzinfo=UTC))     # 09:20 IST
        self.assertTrue(any(h.startswith('OPENING_MINUTES') for h in oe.plan(early, {'lot_size': Decimal('65')}, oe.Settings(max_read_age_s=3600), early['taken_at'])['held']))


class Desk(tmd.MarketData):
    def holiday(self, d: date, ex='NSE'):
        with self.connect() as db:
            db.execute("""INSERT INTO intel_events(id, at, currency, impact, title, source, created_by) VALUES (%s,%s,%s,'HOLIDAY','holiday','MANUAL','t')""",
                       (uuid4(), datetime.combine(d, datetime.min.time(), IST).astimezone(UTC), ex))

    def test_calendar_rules_holidays_and_check(self):
        self.holiday(date(2026, 11, 24))
        with self.connect() as db:
            nifty = fcal.expiries(db, 'NIFTY', date(2026, 11, 2), weeks=4, months=1)
            self.assertEqual([(c['expiry'], c['kind']) for c in nifty][:4],
                             [(date(2026, 11, 3), 'WEEKLY'), (date(2026, 11, 10), 'WEEKLY'), (date(2026, 11, 17), 'WEEKLY'), (date(2026, 11, 23), 'MONTHLY')])
            self.assertTrue(next(c for c in nifty if c['expiry'] == date(2026, 11, 23))['shifted'], 'Tuesday 24 Nov is a holiday: Monday 23 Nov')
            sensex = fcal.expiries(db, 'SENSEX', date(2026, 11, 2), weeks=2, months=1)
            self.assertEqual([c['expiry'].isoweekday() for c in sensex if c['kind'] == 'WEEKLY'], [4, 4])
            self.assertEqual(max(c['expiry'] for c in sensex if c['kind'] == 'MONTHLY' and c['expiry'].month == 11), date(2026, 11, 26))
            bank = fcal.expiries(db, 'BANKNIFTY', date(2026, 11, 2), weeks=4, months=1)
            self.assertEqual({c['kind'] for c in bank}, {'MONTHLY'}, 'BANKNIFTY has no weekly series since Nov 2024')
            self.assertEqual(fcal.check(db, 'NIFTY', date(2026, 11, 2))['status'], 'NOT_SYNCED')
            r = fcal.resolve(db, 'NIFTY', 'NEXT_WEEK', date(2026, 11, 2))
            self.assertEqual((r['expiry'], r['source']), (date(2026, 11, 10), 'exchange calendar (no contracts synced)'))
            db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike, lot_size, seen_on)
                          VALUES ('NSE_FO|X1','TEST','NIFTY','NSE_INDEX|Nifty 50','NSE','NSE_FO','CE','2026-11-03',26000,65,'2026-11-02'),
                                 ('NSE_FO|X2','TEST','NIFTY','NSE_INDEX|Nifty 50','NSE','NSE_FO','CE','2026-11-11',26000,65,'2026-11-02')""")
            c = fcal.check(db, 'NIFTY', date(2026, 11, 2))
            self.assertEqual((c['status'], c['only_broker'], c['only_calendar'][:1]), ('MISMATCH', [date(2026, 11, 11)], [date(2026, 11, 10)]))
            # 0.97.0: fixed national holidays count before the year's list is imported (live: NIFTYNXT50 Jan 2027 is Mon 25 Jan)
            nxt = fcal.expiries(db, 'NIFTYNXT50', date(2026, 12, 4), weeks=0, months=2)
            self.assertIn(date(2027, 1, 25), [x['expiry'] for x in nxt], 'Tue 26 Jan (Republic Day) moves the monthly to Mon 25 Jan')
            self.assertNotIn(date(2027, 1, 26), [x['expiry'] for x in nxt])
            self.assertIn(date(2027, 1, 26), fcal.holidays(db, 'NSE', date(2027, 1, 1), date(2027, 1, 31)))
            self.assertNotIn(date(2027, 1, 26), fcal.holidays(db, 'NSE', date(2027, 1, 1), date(2027, 1, 31), fixed=False), 'imported-only list stays honest')
            self.assertEqual(fcal.resolve(db, 'NIFTY', 'NEXT_WEEK', date(2026, 11, 2))['source'], 'contract master', 'the broker list wins')
        cal = self.ok(self.alice.get('/api/oc/calendar?underlying=NIFTY'))
        self.assertIn('NEAREST', cal['rules'])
        self.ok(self.alice.post('/api/oc/rules', json={'exchange': 'NSE', 'underlying': 'BANKNIFTY', 'field': 'WEEKLY_SERIES', 'value': '2',
                                                        'effective_from': '2027-01-01', 'source': 'test'}), 422)

    def test_watches_scheduler_future_basis_prune_intraday_and_plan(self):
        items = [{'segment': 'NSE_FO', 'exchange': 'NSE', 'expiry': (date.today() + timedelta(days=20)).isoformat(), 'instrument_key': 'NSE_FO|FUT1', 'lot_size': 65,
                  'instrument_type': 'FUT', 'freeze_quantity': 1800, 'underlying_key': 'NSE_INDEX|Nifty 50', 'underlying_symbol': 'NIFTY', 'tick_size': 10}]
        from corei_os_mini.fno import rules
        rules.sync_contracts('alice', None, 'NIFTY', fetch=lambda p, q: items)
        prov, conn, acct = uuid4(), uuid4(), str(uuid4())
        with self.connect() as db:
            db.execute("INSERT INTO cfg_providers (id, code, name, kind) VALUES (%s,'UPX','Upstox','BROKER')", (prov,))
            db.execute("""INSERT INTO cfg_connections (id,provider_id,code,name,platform,environment,purpose,settings)
                          VALUES (%s,%s,'UPC','Upstox','REST_API','LIVE','BOTH','{"api_base_url":"https://api.upstox.com"}')""", (conn, prov))
            db.execute("INSERT INTO cfg_accounts (id,connection_id,code,name,external_account_id,base_currency) VALUES (%s,%s,'UP1','UP1','UP1','INR')", (acct, conn))
        w = self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTY', 'expiry_rule': 'NEAREST', 'account_id': acct, 'every_s': 60}), 201)
        self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTY', 'expiry_rule': 'NEAREST', 'account_id': acct, 'every_s': 60}), 409)
        self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTY', 'expiry_rule': 'WEEKLY', 'account_id': acct}), 422)
        sat = datetime(2026, 12, 5, 6, 0, tzinfo=UTC)
        tue = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)     # 10:30 IST, market open
        with self.connect() as db:
            self.assertEqual(scheduler.due(db, sat), [], 'closed on Saturday: nothing is read')
            self.assertEqual([str(x['id']) for x in scheduler.due(db, tue)], [w['id']], 'open on a Tuesday morning')
        now = datetime.now(UTC)
        ex = date.today() + timedelta(days=6)
        fut_px = {'NSE_FO:NIFTYFUT': {'last_price': 26050.0, 'instrument_token': 'NSE_FO|FUT1'}, 'NSE_INDEX:India VIX': {'last_price': 13.1, 'instrument_token': 'NSE_INDEX|India VIX'}}
        fetch = lambda p, q: fut_px if p == '/v2/market-quote/ltp' else tf.payload(now=now, expiry=ex)   # noqa: E731
        with self.connect() as db:
            db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike, lot_size, seen_on)
                          VALUES ('NSE_FO|OPT1','TEST','NIFTY','NSE_INDEX|Nifty 50','NSE','NSE_FO','CE',%s,26000,65,%s)""", (ex, date.today()))
        bad = scheduler.run_one({'id': w['id'], 'underlying': 'NIFTY', 'expiry_rule': 'NEAREST', 'account_id': acct, 'every_s': 60}, now,
                                fetch=lambda p, q: (_ for _ in ()).throw(RuntimeError('boom')))
        self.assertIn('boom', bad['error'])
        good = scheduler.run_one({'id': w['id'], 'underlying': 'NIFTY', 'expiry_rule': 'NEAREST', 'account_id': acct, 'every_s': 60}, now + timedelta(seconds=1), fetch=fetch)
        self.assertIsNone(good['error'])
        self.assertEqual(good['expiry'], ex)
        ws = self.ok(self.alice.get('/api/oc/watches'))['items']
        self.assertEqual((ws[0]['runs'], ws[0]['last_error']), (2, None))
        snap = self.ok(self.alice.get(f'/api/oc/chain?underlying=NIFTY&expiry={ex.isoformat()}'))
        m = snap['intel']['metrics']
        self.assertEqual((m['future'], m['basis'], m['vix'], m['provider']), (26050.0, 50.0, 13.1, 'UPSTOX'))
        self.assertEqual(snap['rows'][10]['strike_text'], '26000')
        intr = self.ok(self.alice.get(f'/api/oc/intraday?underlying=NIFTY&expiry={ex.isoformat()}&strikes=26000,26100'))['items']
        self.assertEqual(len(intr), 1)
        self.assertEqual(set(intr[0]['strikes']), {'26000.0', '26100.0'})
        self.assertIsNotNone(intr[0]['straddle'])
        # the plan from the stored read, recorded append-only
        settings = {'no_entry_first_min': 0, 'no_entry_after': '23:59', 'max_read_age_s': 3600, 'min_quality': 0, 'direction_threshold': 1}
        p = self.ok(self.alice.post('/api/oc/plan', json={'underlying': 'NIFTY', 'settings': settings, 'record': True}))
        # 0.92.1: the ribbon's figures come from the same read; the session flag is the exchange's (NSE_FO, holidays)
        self.assertEqual(set(p['market']), {'pcr', 'atm_iv', 'iv_rank', 'vix', 'max_pain', 'days_to_expiry'})
        self.assertIsInstance(p['market_open'], bool)
        self.assertIn(p['decision'], ('PLAN', 'WAIT', 'HOLD'))
        self.assertEqual(p['snapshot_id'], snap['id'])
        self.assertTrue(p['plan_id'])
        self.assertEqual(self.ok(self.alice.get('/api/oc/plans'))['items'][0]['id'], p['plan_id'])
        with self.connect() as db:
            with self.assertRaises(Exception):
                db.execute('DELETE FROM oc_plans')
        self.ok(self.alice.post('/api/oc/plan', json={'underlying': 'BANKNIFTY', 'settings': {}}), 409)
        # 0.93.0: the contract selector on the same stored read — a call for a bull engine score, recorded, never an order
        sel = {**settings, 'direction_from': 'ENGINE', 'selector': {'min_volume': 0, 'min_oi': 0, 'min_premium': '1', 'max_spread_pct': 20, 'avoid_rich_iv': False}}
        c = self.ok(self.alice.post('/api/oc/select', json={'underlying': 'NIFTY', 'settings': sel, 'engine_score': 60, 'record': True}))
        self.assertEqual((c['kind'], c['snapshot_id'], c['kind_of_plan']), ('CE', snap['id'], 'SELECT'))
        self.assertTrue(c['candidates'] and c['chosen'] and c['plan_id'])
        self.assertLess(float(c['chosen']['stop']), float(c['chosen']['entry']))
        rec = self.ok(self.alice.get('/api/oc/plans'))['items'][0]
        self.assertEqual((rec['id'], rec['structure'], rec['plan']['kind_of_plan']), (c['plan_id'], 'LONG_CALL', 'SELECT'))
        put = self.ok(self.alice.post('/api/oc/select', json={'underlying': 'NIFTY', 'settings': sel, 'engine_score': -60}))
        self.assertEqual(put['kind'], 'PE')
        self.assertNotIn('plan_id', put, 'not recorded unless asked')
        self.ok(self.alice.post('/api/oc/select', json={'underlying': 'NIFTY', 'settings': {**sel, 'selector': {'weights': {'edge': -1}}}}), 422)
        # pruning: only old, unreferenced reads lose their rows; everything else of a read stays
        with self.connect() as db:
            old_id = uuid4()
            db.execute("""INSERT INTO oc_snapshots(id, underlying, expiry, taken_at, source, spot, rows, metrics, intel, actor)
                          VALUES (%s,'NIFTY',%s,%s,'TEST',26000,'[{"strike": 1}]','{"pcr_oi": 1}','{"score": 1}','t')""", (old_id, ex, now - timedelta(days=40)))
            self.assertEqual(chain.prune(db, 30, now), 1)
            r = db.execute('SELECT rows, rows_pruned, metrics FROM oc_snapshots WHERE id=%s', (old_id,)).fetchone()
            self.assertEqual((r['rows'], r['rows_pruned'], r['metrics']), ([], True, {'pcr_oi': 1}))
            self.assertEqual(chain.prune(db, 30, now), 0, 'once')
            with self.assertRaises(Exception):
                db.execute("UPDATE oc_snapshots SET metrics='{}' WHERE id=%s", (old_id,))
        self.ok(self.alice.delete(f"/api/oc/watches/{w['id']}"), 204)

    def test_options_desk_template_and_providers_api(self):
        body = {'name': 'Options desk', 'template': 'OPTIONS', 'config': {'processing': {'options': {'underlyings': ['NIFTY', 'SENSEX'], 'expiry_rule': 'CURRENT_WEEK'}}}}
        d = self.ok(self.alice.post('/api/trading/desks', json=body), 201)
        self.assertEqual(d['template'], 'OPTIONS')
        self.assertEqual(d['config']['processing']['options']['underlyings'], ['NIFTY', 'SENSEX'])
        self.assertEqual(d['config']['processing']['options']['defined_risk_only'], True, 'safe defaults filled in')
        self.ok(self.alice.post('/api/trading/desks', json={**body, 'config': {'processing': {'options': {'expiry_rule': 'SOMETIME'}}}}), 422)
        cat = self.ok(self.alice.get('/api/oc/providers'))['items']
        self.assertEqual(next(p for p in cat if p['code'] == 'UPSTOX')['status'], 'BUILT')
