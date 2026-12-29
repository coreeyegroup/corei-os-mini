"""Options intelligence and desk — release 1.1.0.

Evidence for: realised volatility and σ in trading time from reads ≥ 5 min apart (the live 47.6% vs 14.9% defect);
NEXT_WEEK on a monthly-only index lands on the first expiry ≥ 7 days away, per-underlying expiry overrides, coverage says
ILLIQUID for a read with no IV; the events calendar (add, CSV import with row errors, remove, audited) feeds an EVENT
regime that holds new trades unless trading through events is on; enforced basket exits (stop on the net value closes
every open leg once through flatten, a manual close, plan checks, a plan on a broker basket is not enforced unless asked);
the model registry (prior always, logistic regression once trained, scikit-learn reported when missing, auto picks the
best holdout Brier); historical CSV import (reads added once, shadow signals and labels at once).
"""
from __future__ import annotations

import importlib
import importlib.util
import math
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from corei_os_mini.fno import calendar as fcal
from corei_os_mini.fno import chain, exits, features, intelligence, models, orders, regime
from corei_os_mini.fno import options_engine as oe

to = importlib.import_module('test_fno_orders') if importlib.util.find_spec('test_fno_orders') else importlib.import_module('tests.test_fno_orders')
tf, NOW, EX = to.tf, to.NOW, to.EX
IST = fcal.IST


class Pure(unittest.TestCase):
    def test_realised_vol_in_trading_time_from_5_min_steps(self):
        t0 = datetime(2026, 12, 2, 5, 0, tzinfo=timezone.utc)
        # 30-second reads whose noise alternates ±0.02 %: every 5 min the index has really moved +0.1 %
        hist = []
        for i in range(121):
            base = 26000 * (1.001 ** (i // 10))
            hist.append({'taken_at': t0 + timedelta(seconds=30 * i), 'spot': base * (1.0002 if i % 2 else 0.9998), 'metrics': {}})
        snap = {'taken_at': hist[-1]['taken_at'], 'spot': hist[-1]['spot'], 'expiry': date(2026, 12, 8), 'intel': {'metrics': {'atm_iv': 14}}}
        f = features.compute(snap, hist)['features']
        self.assertLess(f['rv_intraday'], 5, 'a steady 5-minute drift with 30-second noise is not 40% volatility')
        sig = 26000 * 0.14 * math.sqrt(60 / (252 * 375))
        self.assertAlmostEqual(f['sigma_60'], round(snap['spot'] / 26000 * sig, 2), delta=1)

    def test_event_regime_first(self):
        r = regime.classify({'event_in_horizon': True, 'event_impact': 'HIGH', 'event': 'RBI policy (high)', 'event_minutes': 25.0, 'ret_60_sigma': 2, 'trend_r2': 0.9})
        self.assertEqual((r['regime'], r['confidence']), ('EVENT', 80))
        self.assertIn('RBI policy', r['why'][0])
        self.assertEqual(regime.classify({'event_in_horizon': True, 'event_impact': 'LOW', 'event': 'x', 'event_minutes': 5})['regime'], 'MIXED', 'a low-impact event does not hold')

    def test_optional_packages_reported_never_required(self):
        from unittest import mock
        from corei_os_mini.fno import providers
        real = importlib.util.find_spec

        def missing(name, *a, **k):   # the server has neither google nor scikit-learn
            if name.startswith('google'):
                raise ModuleNotFoundError("No module named 'google'")
            return None if name == 'sklearn' else real(name, *a, **k)
        with mock.patch('importlib.util.find_spec', missing):
            up = next(x for x in providers.catalogue() if x['code'] == 'UPSTOX')
            self.assertFalse(up['optional']['stream_v3']['protobuf_installed'])
            self.assertIn('no protobuf package needed', up['optional']['stream_v3']['note'])   # 1.20.0
            self.assertEqual(models.sklearn_ok()[0], False)

    def test_settings_rule_for(self):
        s = oe.Settings(underlyings=['NIFTY', 'NIFTYNXT50'], expiry_rule='NEXT_WEEK', expiry_overrides={'NIFTYNXT50': 'CURRENT_MONTH'})
        self.assertEqual((s.rule_for('NIFTY'), s.rule_for('NIFTYNXT50')), ('NEXT_WEEK', 'CURRENT_MONTH'))
        with self.assertRaises(Exception):
            oe.Settings(expiry_overrides={'NIFTY': 'LAST_WEEK'})


class Desk(to.Baskets):
    test_paper_basket_buy_first_sliced_filled_and_idempotent = None
    test_refusals_place_nothing = None
    test_broker_margin_is_checked_and_fails_closed = None
    test_incomplete_basket_unwinds_filled_legs = None

    def read(self, acct, spot, at):
        chain.read('test', 'NIFTY', EX, acct, min_age=0, fetch=lambda path, q: tf.payload(spot=spot, now=at, expiry=EX) if path != '/v2/market-quote/ltp' else {}, now=at)

    def test_monthly_only_next_week_overrides_and_illiquid(self):
        acct = self.setup_book()
        today = date(2026, 12, 4)
        with self.connect() as db:
            for e in (date(2026, 12, 29), date(2027, 1, 25)):
                db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike, lot_size, seen_on)
                              VALUES (%s,'UPSTOX','NIFTYNXT50','NSE_INDEX|Nifty Next 50','NSE','NSE_FO','CE',%s,70000,25,%s)""", (f'NSE_FO|NN{e}', e, today))
            r = fcal.resolve(db, 'NIFTYNXT50', 'NEXT_WEEK', today)
            self.assertEqual(r['expiry'], date(2026, 12, 29), 'no weekly: the first expiry at least 7 days away, not the far monthly')
            self.assertEqual(fcal.resolve(db, 'NIFTYNXT50', 'NEXT_WEEK', date(2026, 12, 24))['expiry'], date(2027, 1, 25))
            # 1.47.1: the two fixed expiries above have served their assertions. Left in place, the one dated 29 Dec 2026
            # was "this month's expiry" when the suite ran on that very day, and the coverage below read the wrong contract.
            db.execute("DELETE FROM fno_contracts WHERE underlying='NIFTYNXT50'")
            real = date.today()   # the coverage endpoint resolves on the day the suite runs: a monthly-only index listed from then
            for e in (real + timedelta(days=20), real + timedelta(days=48)):
                db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike, lot_size, seen_on)
                              VALUES (%s,'UPSTOX','NIFTYNXT50','NSE_INDEX|Nifty Next 50','NSE','NSE_FO','PE',%s,70000,25,%s) ON CONFLICT DO NOTHING""", (f'NSE_FO|NR{e}', e, real))
            cur = fcal.resolve(db, 'NIFTYNXT50', 'CURRENT_MONTH', real)['expiry']
            db.execute("""INSERT INTO oc_snapshots(id, underlying, expiry, taken_at, source, spot, rows, metrics, intel, actor)
                          VALUES (gen_random_uuid(),'NIFTYNXT50',%s,now(),'UPSTOX',70000,'[]','{"atm_iv": null, "quality": 20}','{}','t')""", (cur,))
        rows = self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTY,NIFTYNXT50&rule=NEXT_WEEK&overrides=NIFTYNXT50:CURRENT_MONTH'))
        self.assertEqual(rows['NIFTYNXT50']['rule'], 'CURRENT_MONTH')
        self.assertEqual(rows['NIFTYNXT50']['status'], 'NO_WATCH', 'no watch yet; the override is applied')
        self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTYNXT50', 'expiry_rule': 'CURRENT_MONTH', 'account_id': acct, 'every_s': 60}), 201)
        rows = self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTYNXT50&rule=NEXT_WEEK&overrides=NIFTYNXT50:CURRENT_MONTH'))
        self.assertEqual((rows['NIFTYNXT50']['status'], rows['NIFTYNXT50']['quality']), ('ILLIQUID', 20), 'read, but nothing trades in it')
        self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTY&rule=NEXT_WEEK&overrides=NIFTY:LAST'), 422)

    def test_fixed_expiry_date_from_the_list(self):
        """1.2.0: an exact listed expiry (DATE:yyyy-mm-dd) for a desk, a per-underlying override and a scheduled read."""
        acct = self.setup_book()
        with self.connect() as db:
            self.assertEqual(fcal.resolve(db, 'NIFTY', f'DATE:{EX}', date(2026, 12, 2))['expiry'], EX)
            r = fcal.resolve(db, 'NIFTY', 'DATE:2026-12-09', date(2026, 12, 2))
            self.assertIsNone(r['expiry'])
            self.assertIn('not a listed NIFTY expiry', r['reason'])
            self.assertIn('has expired', fcal.resolve(db, 'NIFTY', 'DATE:2026-11-24', date(2026, 12, 2))['reason'])
        s = oe.Settings(underlyings=['NIFTY'], expiry_overrides={'NIFTY': f'DATE:{EX}'})
        self.assertEqual(s.rule_for('NIFTY'), f'DATE:{EX}')
        with self.assertRaises(Exception):
            oe.Settings(expiry_rule='DATE:2026-12')
        w = self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTY', 'expiry_rule': f'DATE:{EX}', 'account_id': acct, 'every_s': 60}), 201)
        self.assertEqual(w['expiry_rule'], f'DATE:{EX}', 'a scheduled read can follow one exact expiry (migration 072)')
        cov = self.ok(self.alice.get(f'/api/oc/coverage?underlyings=NIFTY&rule=NEAREST&overrides=NIFTY:DATE:{EX}'))
        self.assertEqual(cov['NIFTY']['rule'], f'DATE:{EX}')
        self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTY&rule=DATE:2026-1-8'), 422)

    def test_events_calendar_and_event_hold(self):
        acct = self.setup_book()
        at = (NOW + timedelta(minutes=30)).astimezone(IST)
        ev = self.ok(self.alice.post('/api/oc/events', json={'at': at.strftime('%Y-%m-%d %H:%M'), 'name': 'RBI policy', 'kind': 'CENTRAL_BANK', 'impact': 'HIGH'}), 201)
        self.ok(self.alice.post('/api/oc/events', json={'at': at.strftime('%Y-%m-%d %H:%M'), 'name': 'RBI policy', 'kind': 'CENTRAL_BANK', 'impact': 'HIGH'}), 409)
        imp = self.ok(self.alice.post('/api/oc/events/import', json={'csv': 'at,name,kind,impact,underlyings\n2026-12-10,US CPI,INFLATION,MEDIUM,\n'
                                                                        '2026-12-11 14:00,Infosys results,RESULTS,LOW,NIFTY;BANKNIFTY\nbad,x,NOPE,HIGH,\n'}))
        self.assertEqual((imp['added'], len(imp['errors'])), (2, 1))
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM cfg_audit_log WHERE action='FNO_EVENT_ADDED'").fetchone()['n'], 3)
            out = intelligence.evaluate(db, 'NIFTY', oe.Settings(underlyings=['NIFTY']), NOW + timedelta(seconds=30))
        self.assertEqual(out['regime']['regime'], 'EVENT')
        self.assertTrue(any(h.startswith('EVENT: RBI policy') for h in out['trade']['held']), out['trade']['held'])
        self.assertEqual(out['features']['event_minutes'], 30.0)
        with self.connect() as db:
            through = intelligence.evaluate(db, 'NIFTY', oe.Settings(underlyings=['NIFTY'], intel={'trade_through_events': True}), NOW + timedelta(seconds=30))
        self.assertFalse(any(h.startswith('EVENT') for h in through['trade']['held']))
        self.ok(self.alice.delete(f"/api/oc/events/{ev['id']}?reason=moved%20date"))
        with self.connect() as db:
            out = intelligence.evaluate(db, 'NIFTY', oe.Settings(underlyings=['NIFTY']), NOW + timedelta(seconds=30))
        self.assertNotEqual(out['regime']['regime'], 'EVENT')

    def test_enforced_stop_closes_basket_once_and_manual_close(self):
        acct = self.setup_book()
        one = [{'strike': 26000, 'kind': 'CE', 'side': 'BUY', 'lots': 1}]
        pv = orders.preview('alice', self.basket(acct, one), NOW)
        px = Decimal(pv['legs'][0]['ask'])
        plan = exits.ExitPlanIn(debit=True, entry_value=px, stop_value=(px * Decimal('0.8')).quantize(Decimal('0.05')), target_value=px * 2)
        bad = orders.preview('alice', self.basket(acct, one, exit_plan=exits.ExitPlanIn(debit=False, stop_value=px)), NOW)
        self.assertTrue(any('this basket is a debit' in p for p in bad['problems']))
        out = orders.place('alice', self.basket(acct, one, exit_plan=plan, key='exit-stop-1'), NOW)
        b2 = orders.place('alice', self.basket(acct, one, key='exit-manual-1'), NOW)   # a second basket in the same contract, no plan
        st = next(b for b in self.ok(self.alice.get('/api/oc/baskets'))['items'] if b['id'] == out['id'])
        self.assertEqual(st['exit_plan']['stop_value'], str(plan.stop_value))
        self.assertIsNone(st['exit'])
        self.assertEqual(exits.check_all('NIFTY', EX), [], 'no level reached on the entry read')
        self.read(acct, 25700.0, NOW + timedelta(minutes=2))   # the index falls 300: the call loses far more than 20 %
        with self.connect() as db:
            orders.publish_quotes(db, chain.latest(db, 'NIFTY', EX), acct)
            db.execute("UPDATE md_latest SET received_at=now(), source_time=now() WHERE broker_symbol LIKE 'NSE_FO|%%'")
        from unittest import mock
        with mock.patch('corei_os_mini.md.markets.is_open', return_value=False):   # risk rejects the closes: nothing is recorded, retried later
            self.assertEqual(exits.check_all('NIFTY', EX), [])
        with self.connect() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM fno_basket_exits').fetchone(), 'a rejected close is not an exit')
        self.read(acct, 25690.0, NOW + timedelta(minutes=3))   # the next read: a new attempt (one attempt per read, never resent within one)
        with self.connect() as db:
            orders.publish_quotes(db, chain.latest(db, 'NIFTY', EX), acct)
            db.execute("UPDATE md_latest SET received_at=now(), source_time=now() WHERE broker_symbol LIKE 'NSE_FO|%%'")
        with mock.patch('corei_os_mini.md.markets.is_open', return_value=True):   # the market open (independent of the hour the suite runs)
            fired = exits.check_all('NIFTY', EX)
        self.assertEqual([f['why'] for f in fired], ['STOP'])
        self.assertEqual(exits.check_all('NIFTY', EX), [], 'closed once')
        st = next(b for b in self.ok(self.alice.get('/api/oc/baskets'))['items'] if b['id'] == out['id'])
        self.assertEqual(st['exit']['why'], 'STOP')
        with self.connect() as db:
            q = db.execute("SELECT sum(quantity) AS q FROM pf_positions WHERE account_id=%s AND mode='PAPER'", (acct,)).fetchone()['q']
            self.assertEqual(Decimal(q or 0), 65, "the stop closed its own basket's 65, not the other basket's 65 in the same contract")
            self.assertEqual(db.execute("SELECT count(*) AS n FROM cfg_alert_outbox WHERE event='TRADING' AND title LIKE '%%stop exit%%'").fetchone()['n'], 1)
        self.ok(self.alice.post(f"/api/oc/baskets/{out['id']}/close", json={'reason': 'manual close test'}), 409)
        self.ok(self.alice.post(f"/api/oc/baskets/{out['id']}/exit-plan", json={'plan': {'debit': True, 'stop_value': '1'}, 'reason': 'too late now'}), 409)
        # a second basket closed by hand
        mp = mock.patch('corei_os_mini.md.markets.is_open', return_value=True)
        mp.start()
        self.addCleanup(mp.stop)
        self.ok(self.alice.post(f"/api/oc/baskets/{b2['id']}/exit-plan", json={'plan': {'debit': True, 'trail_pct': '25', 'exit_after_min': 30}, 'reason': 'add a trail later'}))
        r = self.ok(self.alice.post(f"/api/oc/baskets/{b2['id']}/close", json={'reason': 'manual close test'}))
        self.assertEqual(r['why'], 'MANUAL')
        with self.connect() as db:
            q = db.execute("SELECT sum(quantity) AS q FROM pf_positions WHERE account_id=%s AND mode='PAPER'", (acct,)).fetchone()['q']
            self.assertEqual(Decimal(q or 0), 0, 'the manual close took the second basket flat')

    def test_time_and_trail_rules(self):
        legs = [{'strike': '26000', 'kind': 'CE', 'side': 'BUY', 'qty': Decimal(65)}]
        t0 = NOW
        reads = [{'taken_at': t0 + timedelta(minutes=m), 'rows': [{'strike': 26000, 'ce': {'bid': str(v - 0.5), 'ask': str(v + 0.5)}}]} for m, v in ((0, 100), (5, 140), (10, 110))]
        tr = exits.evaluate({'debit': True, 'entry_value': '100', 'trail_pct': '20'}, legs, reads, t0)
        self.assertEqual((tr['fire'], float(tr['best'])), ('TRAIL', 140.0), '110 ≤ 140 × 0.8 = 112')
        tm = exits.evaluate({'debit': True, 'exit_after_min': 10}, legs, reads, t0)
        self.assertEqual(tm['fire'], 'TIME')
        cr = exits.evaluate({'debit': False, 'stop_value': '120'}, [{'strike': '26000', 'kind': 'CE', 'side': 'SELL', 'qty': Decimal(65)}], reads[:2], t0)
        self.assertEqual(cr['fire'], 'STOP', 'a sold call costing 140 to close is past its 120 stop')

    def test_models_registry_train_and_pick(self):
        acct = self.setup_book()
        with self.connect() as db:   # 300 labelled signals whose trend input predicts the label
            snap = chain.latest(db, 'NIFTY', EX)
            for i in range(300):
                x = ((i * 37) % 200 - 100) / 50
                up = (x + ((i * 11) % 7 - 3) / 6) > 0
                sid = db.execute("""INSERT INTO fno_signals(id, source, underlying, expiry, snapshot_id, taken_at, horizon_min, spot, model, p_up_raw, p_up, p_momentum, regime,
                                    features, forecast, decision, actor) VALUES (gen_random_uuid(),'SHADOW','NIFTY',%s,gen_random_uuid(),%s,60,26000,'prior-v1',0.5,0.5,0.5,'MIXED','{}',%s,'WAIT','t') RETURNING id""",
                                 (EX, NOW - timedelta(minutes=300 - i), orders.store.Jsonb({'contributions': [{'key': 'trend', 'value': x}], 'models': {'prior-v1': 0.5}}))).fetchone()['id']
                db.execute("INSERT INTO fno_signal_labels(signal_id, label_snapshot_id, label_taken_at, spot_after, up, move_pct) VALUES (%s,%s,%s,26000,%s,0)",
                           (sid, snap['id'], NOW, up))
            cat = {m['id']: m for m in models.catalogue(db, 'NIFTY', 60, 200)}
            self.assertTrue(cat['prior-v1']['available'])
            self.assertTrue(cat['logit-v1']['available'] and cat['logit-v1']['trained_on'] == 300)
            self.assertLess(cat['logit-v1']['holdout_brier'], 0.2)
            if importlib.util.find_spec('sklearn') is None:
                self.assertIn('scikit-learn is not installed', cat['sklearn-gbm']['reason'])
            self.assertIn(models.pick(db, 'NIFTY', 60, 200, 'auto'), ('logit-v1', 'sklearn-gbm'))
            self.assertEqual(models.pick(db, 'NIFTY', 60, 5000, 'logit-v1'), 'prior-v1', 'not trained on enough labels: the prior')
            out = intelligence.evaluate(db, 'NIFTY', oe.Settings(underlyings=['NIFTY'], intel={'model': 'logit-v1'}), NOW + timedelta(seconds=30))
        self.assertEqual(out['forecast']['model_used'], 'logit-v1')
        self.assertEqual(out['forecast']['calibration']['state'], 'MODEL')
        self.assertEqual(set(out['forecast']['models']) >= {'prior-v1', 'logit-v1'}, True)
        api = self.ok(self.alice.get('/api/oc/intel/models?underlying=NIFTY&horizon=60&min_samples=200'))['items']
        self.assertEqual([m['id'] for m in api], ['prior-v1', 'logit-v1', 'sklearn-gbm'])

    def test_history_import_reads_shadow_and_labels(self):
        self.setup_book()
        lines = ['taken_at,underlying,expiry,strike,kind,ltp,bid,ask,oi,volume,spot']
        for t, spot in (('2026-11-24 10:00', 25900), ('2026-11-24 11:05', 25950)):
            for k in range(25700, 26150, 50):
                ce = max(1.0, spot - k) + 60
                pe = max(1.0, k - spot) + 60
                lines.append(f'{t},NIFTY,2026-11-25,{k},CE,{ce:.2f},{ce - 0.5:.2f},{ce + 0.5:.2f},20000,1000,{spot}')
                lines.append(f'{t},NIFTY,2026-11-25,{k},PE,{pe:.2f},{pe - 0.5:.2f},{pe + 0.5:.2f},20000,1000,{spot}')
        lines.append('2026-11-24 11:05,NIFTY,2026-11-25,26100,XX,1,1,1,1,1,25950')
        csv = '\n'.join(lines)
        r = self.ok(self.alice.post('/api/oc/history/import', json={'csv': csv, 'source': 'vendor test'}))
        self.assertEqual((r['reads_added'], r['already_stored'], len(r['errors'])), (2, 0, 1))
        again = self.ok(self.alice.post('/api/oc/history/import', json={'csv': csv, 'source': 'vendor test'}))
        self.assertEqual((again['reads_added'], again['already_stored']), (0, 2), 'never overwritten')
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM oc_snapshots WHERE source='IMPORT:vendor test'").fetchone()['n'], 2)
            n = db.execute("SELECT count(*) AS n FROM fno_signals s JOIN fno_signal_labels l ON l.signal_id=s.id WHERE s.expiry='2026-11-25'").fetchone()['n']
            self.assertEqual(n, 1, 'the 10:00 shadow signal is labelled by the 11:05 read')
