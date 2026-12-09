"""Options intelligence — release 1.0.0.

Evidence for: Indian option charges by date (STT 0.1% → 0.15% from 1 Apr 2026, NSE and BSE exchange rates, SEBI, stamp,
GST on the right base, no rate before the table); the regime rules (trend, range, pin, volatility expansion, mixed with
the missing inputs said); the forecast is capped while it is a prior, moves with its inputs, and its move distribution's
median sits where p(up) says; isotonic calibration is monotone; with a neutral forecast and fair IV no trade has an edge
after spread and costs (WAIT, never a forced trade); a rising index read every 10 minutes gives TREND_UP, p(up) > 0.5
and a bullish best trade, valued with costs and sized to the budget; a desk signal and a shadow signal are stored once
per read, labelled from the first read after the horizon, and the report says there are not enough labels yet.
"""
from __future__ import annotations

from unittest.mock import patch

import importlib
import importlib.util
import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal

from corei_os_mini.fno import chain, costs, ev, intelligence, regime, signals
from corei_os_mini.fno import forecast as ff
from corei_os_mini.fno import options_engine as oe

to = importlib.import_module('test_fno_orders') if importlib.util.find_spec('test_fno_orders') else importlib.import_module('tests.test_fno_orders')
tf = to.tf


class Pure(unittest.TestCase):
    def test_costs_by_date_and_exchange(self):
        c = costs.charges(Decimal('0'), Decimal('10000'), 1, 'NSE', 'NIFTY', date(2026, 12, 4))
        self.assertEqual((c['stt'], c['exchange'], c['ipft'], c['sebi'], c['stamp'], c['brokerage']), ('15.00', '3.50', '0.05', '0.01', '0.00', '20.00'))
        self.assertEqual(c['gst'], '4.24', '18% of brokerage + exchange + SEBI + IPFT (23.56)')
        self.assertEqual(c['total'], '42.80')
        self.assertEqual(costs.charges(Decimal('0'), Decimal('10000'), 0, 'NSE', 'NIFTY', date(2026, 3, 31))['stt'], '10.00', 'STT 0.1% before 1 Apr 2026')
        b = costs.charges(Decimal('10000'), Decimal('0'), 0, 'BSE', 'SENSEX', date(2026, 12, 4))
        self.assertEqual((b['stt'], b['exchange'], b['stamp']), ('0.00', '3.25', '0.30'), 'BSE index options ₹3,250 per crore; stamp on the buy side')
        with self.assertRaises(ValueError):
            costs.charges(Decimal(1), Decimal(1), 1, 'NSE', 'NIFTY', date(2015, 1, 1))

    def test_regime_rules(self):
        base = {'spot': 26000, 'sigma_60': 40, 'atm_iv': 14, 'rv_intraday': 12, 'iv_chg_30': 0.1, 'trend_r2': 0.8,
                'to_call_wall_sigma': 3, 'to_put_wall_sigma': 3, 'gamma_regime': 'AMPLIFYING', 'min_to_close': 300}
        self.assertEqual(regime.classify({**base, 'ret_60_sigma': 1.2, 'ret_30_sigma': 0.6})['regime'], 'TREND_UP')
        self.assertEqual(regime.classify({**base, 'ret_60_sigma': -1.0, 'ret_30_sigma': -0.4})['regime'], 'TREND_DOWN')
        r = regime.classify({**base, 'ret_60_sigma': 0.1, 'gamma_regime': 'DAMPENING'})
        self.assertEqual(r['regime'], 'RANGE')
        self.assertIn('sell premium inside the walls', r['playbook'])
        v = regime.classify({**base, 'ret_60_sigma': 0.1, 'iv_chg_30': 1.5})
        self.assertEqual(v['regime'], 'VOL_EXPANSION')
        self.assertEqual((v['general_regime'], v['general_volatility']), ('TRANSITION', 'HIGH'), 'CR-37: one vocabulary across instruments')
        self.assertEqual(r['general_regime'], 'RANGE')
        self.assertEqual(set(regime.GENERAL), set(regime.PLAYBOOK), 'every options regime is mapped')
        self.assertEqual(regime.classify({**base, 'expiry_day': True, 'pin': 26000, 'min_to_close': 90, 'ret_60_sigma': 0.1})['regime'], 'PIN')
        self.assertEqual(regime.classify({**base, 'ret_60_sigma': 0.1, 'rv_intraday': 7, 'to_call_wall_sigma': 0.2})['regime'], 'BREAKOUT_PENDING')
        m = regime.classify({'spot': 26000})
        self.assertEqual(m['regime'], 'MIXED')
        self.assertIn('ret_60_sigma', m['missing'])

    def test_forecast_prior_capped_monotone_and_distribution(self):
        f = {'spot': 26000.0, 'atm_iv': 14.0, 'rv_intraday': None, 'ret_30_sigma': 0.0, 'oc_score': 0.0}
        reg = {'regime': 'MIXED'}
        lo = ff.forecast({**f, 'oc_score': -100}, reg, 60)['p_up']
        mid = ff.forecast(f, reg, 60)
        hi = ff.forecast({**f, 'oc_score': 100, 'buildup': 100, 'wall_room': 1, 'ret_30_sigma': 3}, {'regime': 'TREND_UP'}, 60, engine_score=100)
        self.assertTrue(0.35 <= lo < mid['p_up'] < hi['p_up'] <= 0.65, (lo, mid['p_up'], hi['p_up']))
        self.assertEqual(hi['p_up'], 0.65, 'an uncalibrated prior never claims more than 65%')
        self.assertEqual(mid['calibration']['state'], 'PRIOR')
        q = hi['distribution']['quantiles']
        self.assertGreater(q['50'], 26000, 'p(up) 0.8: the median is above the spot')
        self.assertAlmostEqual(mid['distribution']['quantiles']['50'], 26000, delta=0.01)
        self.assertEqual(hi['contributions'][0]['key'], 'trend', 'the largest contribution first')
        steps = ff.isotonic([(0.3, 0), (0.35, 1), (0.4, 0), (0.6, 1), (0.7, 1), (0.65, 0)])
        ys = [y for _, y in steps]
        self.assertEqual(ys, sorted(ys), 'isotonic: observed rates never fall as p rises')
        self.assertLessEqual(ff.apply_calibration(0.3, steps), ff.apply_calibration(0.7, steps))


class Intel(to.Baskets):
    test_paper_basket_buy_first_sliced_filled_and_idempotent = None
    test_refusals_place_nothing = None
    test_broker_margin_is_checked_and_fails_closed = None
    test_incomplete_basket_unwinds_filled_legs = None

    OI_CE = {k: (90000 if k == 26500 else 20000) for k in range(25500, 26550, 50)}   # walls: 26500 CE, 25700 PE (room above the trend)
    OI_PE = {k: (90000 if k == 25700 else 20000) for k in range(25500, 26550, 50)}

    def pay(self, sp, t, pe_grow=0.0):
        return tf.payload(spot=sp, now=t, expiry=to.EX, oi_ce=self.OI_CE, oi_pe={k: int(v * (1 + pe_grow)) for k, v in self.OI_PE.items()})

    def reads(self, acct, spots, step_min=10, pe_grow=0.0):
        """pe_grow: put open interest added on each read (put writing: a bullish chain)."""
        t = to.NOW
        for i, sp in enumerate(spots):
            chain.read('test', 'NIFTY', to.EX, acct, min_age=0, fetch=lambda path, q, sp=sp, t=t, g=pe_grow * i: self.pay(sp, t, g) if path != '/v2/market-quote/ltp' else {}, now=t)
            last = t
            t += timedelta(minutes=step_min)
        return last

    def test_neutral_forecast_finds_no_edge_after_costs(self):
        acct = self.setup_book()
        self.OI_CE = {k: (90000 if k == 26300 else 20000) for k in range(25500, 26550, 50)}   # walls symmetric around the spot
        last = self.reads(acct, [26000.0] * 7)
        s = oe.Settings(underlyings=['NIFTY'], defined_risk_only=False)
        with self.connect() as db:
            out = intelligence.evaluate(db, 'NIFTY', s, last + timedelta(seconds=30))
        self.assertEqual(out['regime']['regime'], 'RANGE', out['regime'])
        self.assertAlmostEqual(out['forecast']['p_up'], 0.5, delta=0.05)
        t = out['trade']
        self.assertGreater(t['evaluated'], 20, 'singles, spreads, straddle, strangles and condors valued')
        self.assertEqual(t['decision'], 'WAIT', t['held'])
        self.assertTrue(any(h.startswith('NO_EDGE') for h in t['held']), t['held'])
        self.assertTrue(all(Decimal(c['ev_lot']) < 0 for c in t['candidates']), 'a fair price minus spread and costs has no edge')
        c0 = t['candidates'][0]
        self.assertTrue(Decimal(c0['costs_lot']['total']) > 0 and c0['costs_lot']['stt'])

    def test_rising_index_trend_bullish_trade_signal_label_and_report(self):
        acct = self.setup_book()
        last = self.reads(acct, [26000.0 + 30 * i for i in range(8)], pe_grow=0.15)   # +210 pts in 70 min (σ60 in trading time ≈ 92 pts) with put writing
        s = oe.Settings(underlyings=['NIFTY'], max_loss=Decimal('50000'))
        with self.connect() as db:
            out = intelligence.evaluate(db, 'NIFTY', s, last + timedelta(seconds=30))
        self.assertEqual(out['regime']['regime'], 'TREND_UP', out['regime'])
        self.assertGreater(out['forecast']['p_up'], 0.55)
        self.assertGreater(out['features']['ret_60_sigma'], 1.5)
        best = out['trade']['candidates'][0]
        self.assertEqual(best['direction'], 1, best)
        self.assertGreater(Decimal(best['ev_lot']), 0, best)
        ch = out['trade']['chosen']
        self.assertEqual(out['trade']['decision'], 'PLAN', out['trade']['held'])
        self.assertGreaterEqual(ch['lots'], 1)
        self.assertLessEqual(Decimal(ch['max_loss_rupees']), s.max_loss)
        self.assertIn('after 60 min', ch['exit_rule'])
        self.assertTrue(set(ch['greeks_lot']) == {'delta', 'gamma', 'theta', 'vega'} and ch['greeks_lot']['delta'] > 0)
        # API shape and recording a desk signal (stored once)
        class _At(datetime):   # the endpoint reads the clock: pin it to the test's market time (the stored chain's expiry is fixed)
            @classmethod
            def now(cls, tz=None):
                return last + timedelta(seconds=30)
        with patch('corei_os_mini.oc_api.datetime', _At):
            api = self.ok(self.alice.post('/api/oc/intel', json={'underlying': 'NIFTY', 'settings': {'underlyings': ['NIFTY']}, 'record': True}))
        self.assertTrue(api['signal_id'])
        self.assertIn(api['regime']['regime'], regime.PLAYBOOK)
        with self.connect() as db:
            snap = chain.latest(db, 'NIFTY', to.EX)
            self.assertIsNotNone(intelligence.shadow(db, snap, last))
            self.assertIsNone(intelligence.shadow(db, snap, last), 'one shadow signal per read')
            self.assertEqual(db.execute("SELECT count(*) AS n FROM fno_signals").fetchone()['n'], 2)
            self.assertEqual(signals.label_due(db), 0, 'no read after the horizon yet')
        # a read 60 min later, higher: both signals are labelled up
        t2 = last + timedelta(minutes=61)
        chain.read('test', 'NIFTY', to.EX, acct, min_age=0, fetch=lambda path, q: self.pay(26300.0, t2) if path != '/v2/market-quote/ltp' else {}, now=t2)
        with self.connect() as db:
            self.assertEqual(signals.label_due(db), 2)
            lab = db.execute('SELECT up, move_pct, chosen_pnl_lot FROM fno_signal_labels l JOIN fno_signals s ON s.id=l.signal_id WHERE s.source=%s', ('DESK',)).fetchone()
            self.assertTrue(lab['up'])
            self.assertGreater(lab['move_pct'], 0)
            self.assertIsNotNone(lab['chosen_pnl_lot'], 'the chosen trade is marked at the label read')
            self.assertEqual(signals.label_due(db), 0, 'labelled once')
        rep = self.ok(self.alice.get('/api/oc/intel/report?underlying=NIFTY&days=30'))
        self.assertEqual(rep['n'], 2)
        self.assertTrue(rep['verdict'].startswith('NOT_ENOUGH'))
        self.assertEqual(rep['brier']['coin_flip'], 0.25)
        self.ok(self.alice.post('/api/oc/intel', json={'underlying': 'BANKNIFTY', 'settings': {'underlyings': ['BANKNIFTY']}}), 409)

    def test_naked_sells_only_when_defined_risk_is_off(self):
        acct = self.setup_book()
        last = self.reads(acct, [26000.0] * 4)
        with self.connect() as db:
            on = intelligence.evaluate(db, 'NIFTY', oe.Settings(underlyings=['NIFTY'], allowed=['SHORT_PUT', 'LONG_CALL']), last)
            off = intelligence.evaluate(db, 'NIFTY', oe.Settings(underlyings=['NIFTY'], allowed=['SHORT_PUT', 'LONG_CALL'], defined_risk_only=False), last)
        self.assertFalse(any(c['structure'] == 'SHORT_PUT' for c in on['trade']['by_structure']))
        sp = [c for c in off['trade']['by_structure'] if c['structure'] == 'SHORT_PUT']
        self.assertTrue(sp and not sp[0]['defined_risk'], 'a naked sell is valued with a stress loss, never called defined')
        self.assertTrue(hasattr(ev, 'IntelSettings'))
