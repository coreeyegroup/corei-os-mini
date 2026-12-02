"""Execution intelligence (release 0.78.0): market, signal and strategy intelligence fused into one decision.

Evidence for: each fusion method on known inputs; the formula language refuses look-ahead, unknown names and true/false
results; support/resistance from confirmed swing pivots and daily floor pivots, merged into zones; the plan's stop on
the far side of structure and targets at levels then R multiples, nearest first; calibration counts one position at a
time and never an unfinished one; on stored bars the API returns the decision with every input's contribution, the
plan, the levels and the measured odds, the same fingerprint twice, and refuses unknown/draft strategies and too little
history; profiles are versioned and audited; a workspace keeps the Execution template and its recipe.
"""
from __future__ import annotations

import importlib
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
from corei_os_mini.trading import execution_intel as ei  # noqa: E402

UTC = timezone.utc
NOW = tt.NOW


def S(**series):
    n = len(next(iter(series.values())))
    base = {k: [None] * n for k in ('mi_trend', 'mi_regime', 'mi_htf', 'mi_vol', 'mi_score', 'si_score', 'st_score')}
    base.update(series)
    return base


class Pure(unittest.TestCase):
    def test_methods(self):
        s = S(mi_trend=[60.0], mi_score=[60.0], si_xx=[40.0], si_score=[40.0], st_yy=[-100.0], st_score=[-100.0])
        p = ei.Profile(signals=['XX'], strategies=['YY'])
        self.assertEqual(ei.fuse(p, s, 0, None), (0.0, 0))                                   # (60 + 40 − 100) / 3
        self.assertEqual(ei.fuse(p.model_copy(update={'weight_st': '0'}), s, 0, None)[0], 50.0)
        maj = ei.fuse(p.model_copy(update={'method': 'MAJORITY'}), s, 0, None)
        self.assertAlmostEqual(maj[0], 100 / 3, places=3)
        self.assertEqual(maj[1], 67, 'two of three voters agree with BUY')
        self.assertEqual(ei.fuse(p.model_copy(update={'method': 'UNANIMOUS'}), s, 0, None)[0], 0.0, 'one dissent → no call')
        s2 = S(mi_trend=[60.0], si_xx=[40.0], st_yy=[100.0], mi_score=[60.0], si_score=[40.0], st_score=[100.0])
        self.assertAlmostEqual(ei.fuse(p.model_copy(update={'method': 'UNANIMOUS'}), s2, 0, None)[0], 200 / 3, places=3)
        f = p.model_copy(update={'method': 'FORMULA', 'formula': 'if(mi_trend > 50, si_xx + st_yy * 0, -100) * 3'})
        self.assertEqual(ei.fuse(f, s, 0, ei.check_formula(f))[0], 100.0, 'clamped to +100')

    def test_formula_is_safe(self):
        for text, why in (('mi_trend[t+1]', 'future'), ('os.system', 'Unexpected'), ('si_nope', 'nope'), ('mi_trend > 0', 'number')):
            with self.assertRaises(HTTPException) as e:
                ei.check_formula(ei.Profile(method='FORMULA', formula=text))
            self.assertEqual(e.exception.status_code, 422)
        with self.assertRaises(ValueError):
            ei.Profile(method='FORMULA')

    def test_levels_and_plan(self):
        tick = Decimal('0.00001')
        t0 = datetime(2026, 11, 2, tzinfo=UTC)
        highs = [1.10, 1.11, 1.12, 1.11, 1.10, 1.09, 1.08, 1.09, 1.10, 1.11, 1.10, 1.10, 1.10]
        bars = [{'bar_time': t0 + timedelta(hours=i), 'open': h - 0.005, 'high': h, 'low': h - 0.01, 'close': h - 0.005} for i, h in enumerate(highs)]
        rows = [{'atr14': 0.01}] * len(bars)
        daily = [{'high': 1.13, 'low': 1.07, 'close': 1.10}]
        lv = ei.levels(bars, rows, ei.Profile(pivot_bars=2, level_lookback=50), daily, tick)
        self.assertIn('swing high', lv['resistances'][0]['from'] + lv['resistances'][1]['from'])
        self.assertTrue(any('swing low' in z['from'] for z in lv['supports']))
        self.assertEqual(lv['pivots']['P'], Decimal('1.10000'))
        self.assertTrue(all(z['price'] < Decimal('1.095') for z in lv['supports']) and all(z['price'] > Decimal('1.095') for z in lv['resistances']))
        pl = ei.plan('BUY', Decimal('1.09500'), 0.01, lv, ei.Profile(), tick)
        self.assertLess(pl['stop'], pl['entry'])
        self.assertTrue(pl['entry'] < pl['target1'] <= pl['target2'])
        self.assertEqual(pl['rr'], round(float((pl['target1'] - pl['entry']) / pl['risk']), 2))
        sell = ei.plan('SELL', Decimal('1.09500'), 0.01, lv, ei.Profile(stop='ATR', target='R', target_r='2'), tick)
        self.assertEqual((sell['stop'], sell['target1'], sell['target2']), (Decimal('1.11000'), Decimal('1.06500'), Decimal('1.03500')))

    def test_calibration_one_position_at_a_time(self):
        n = 120
        bars = [{'bar_time': NOW + timedelta(minutes=5 * i), 'open': c,
                 'close': c, 'high': c + 0.0005, 'low': c - 0.0005}
                for i in range(n) for c in [round(1 + 0.001 * i, 5)]]
        rows = [{'atr14': 0.001}] * n
        fused = [(80.0, 100)] * n
        p = ei.Profile(stop='ATR', target='R', stop_atr='1', horizon_bars=5, min_score=30, cost_ticks=2)
        cal = ei.calibrate(bars, rows, fused, p, Decimal('0.0001'), [], None)
        band = cal['bands'][0]
        self.assertEqual((band['side'], band['band'], band['hit_rate']), ('BUY', '70–100', 100.0))
        self.assertEqual(cal['validation_start'], bars[102]['bar_time'])
        self.assertEqual((band['trades'], band['avg_r']), (5, 0.8))
        self.assertTrue(0 < band['interval_95'][0] < 100)
        self.assertEqual(ei.odds(cal, 'BUY', 80.0, ei.Profile(min_samples=1))['probability'], 100.0)
        self.assertTrue(ei.odds(cal, 'SELL', -80.0, ei.Profile())['thin'])

    def test_resting_replay_and_ambiguous_bar_charge_spread(self):
        p = ei.Profile(entry='LEVEL', cost_basis='ENTRY_SPREAD_PLUS_TICKS', cost_ticks=1)
        tick = Decimal('0.1')
        plan = {'side': 'BUY', 'entry': Decimal(98), 'entry_from': 'level 98', 'stop': Decimal(95),
                'target1': Decimal(104), 'risk': Decimal(3)}
        bars = [{'open': 100, 'high': 108, 'low': 99, 'close': 102, 'spread_avg': 0.2}]
        self.assertEqual(ei._replay(bars, 0, 0, plan, p, tick), (0, 'NO_FILL', None))
        bars.append({'open': 100, 'high': 108, 'low': 97, 'close': 100, 'spread_avg': 0.2})
        self.assertEqual(ei._replay(bars, 0, 1, plan, p, tick), (1, 'TIMEOUT', Decimal('1.7') / 3))
        bars[1]['low'] = 94
        self.assertEqual(ei._replay(bars, 0, 1, plan, p, tick), (1, 'STOP', Decimal('-1.1')))
        bars[1]['spread_avg'] = None
        self.assertEqual(ei._replay(bars, 0, 1, plan, p, tick), (1, 'UNPRICED', None))


class Desk(tt.Trading):
    """Stored bars, an approved strategy and a builtin signal, through the API."""

    def setup_ei(self, tag):
        connection, (a, _b, _c), ins = self.setup_accounts()
        self.start(self.plan(a, ins, tag))
        strat, _ver, _dep = self.deploy(connection, a, ins, sizing={'method': 'FIXED_QTY', 'quantity': '0.10'})
        closes = [1.1000 + 0.0004 * i + (0.0015 if i % 9 == 4 else -0.0010 if i % 9 == 7 else 0) for i in range(220)]
        self.bars(a['id'], closes, NOW - timedelta(minutes=5 * 221))
        sig = next(d['code'] for d in self.ok(self.alice.get('/api/trading/signal-library/definitions'))['items'] if d.get('status', 'ACTIVE') == 'ACTIVE')
        return a, ins, strat, sig

    def test_decision_plan_levels_and_odds(self):
        a, ins, strat, sig = self.setup_ei('EU_EI1')
        prof = {'timeframe': 'M5', 'signals': [sig], 'strategies': [strat['code']], 'min_score': 20}
        body = {'account_id': a['id'], 'symbol': 'EURUSD', 'instrument_id': ins['id'], 'profile': prof}
        out = self.ok(self.alice.post('/api/trading/ei/evaluate', json=body))
        self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'instrument_id': str(uuid4())}), 422)
        self.assertIn(out['decision'], ('BUY', 'SELL', 'WAIT'))
        self.assertEqual(out['bars'], 220)
        names = {c['name'] for c in out['components']}
        self.assertTrue({'mi_trend', 'si_' + sig.lower(), 'st_' + strat['code'].lower()} <= names, names)
        self.assertGreater(out['score'], 0, 'a steady rise reads as up')
        pl = out['plan']
        buy = pl['side'] == 'BUY'
        self.assertEqual(Decimal(pl['stop']) < Decimal(pl['entry']), buy)
        self.assertEqual(Decimal(pl['target1']) > Decimal(pl['entry']), buy)
        self.assertTrue(out['levels']['supports'] or out['levels']['resistances'])
        self.assertIn('now', out['calibration'])
        self.assertEqual(self.ok(self.alice.post('/api/trading/ei/evaluate', json=body))['input_fingerprint'], out['input_fingerprint'])
        # Formula method, and the refusals.
        f = self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': {**prof, 'method': 'FORMULA', 'formula': '-1 * mi_score'}}))
        self.assertLess(f['score'], 0)
        self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': {**prof, 'method': 'FORMULA', 'formula': 'mi_trend[t+1]'}}), 422)
        self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': {**prof, 'strategies': ['NOT_THERE']}}), 422)
        self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': {**prof, 'timeframe': 'D1'}}), 409)
        self.assertTrue(self.ok(self.alice.post('/api/trading/ei/check', json={**prof, 'method': 'FORMULA', 'formula': 'mi_score'}))['ok'])
        # 0.83.0: a decision program — named steps, look-back, its own gates; each step's value on the last bar is returned.
        prog = '# market first\ntrend = 0.6*mi_trend + 0.4*coalesce(mi_htf, mi_trend)\nmom = coalesce(si_score - si_score[t-3], 0)\nscore = -1 * clamp(trend + 0.2*mom, -100, 100)\nallow_sell = false\n'
        g = self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': {**prof, 'method': 'PROGRAM', 'program': prog}}))
        self.assertLess(g['score'], 0)
        self.assertEqual([x['name'] for x in g['program']], ['trend', 'mom', 'score', 'allow_sell'])
        self.assertEqual(g['program'][-1]['value'], False)
        if g['side_considered'] == 'SELL' and abs(g['score']) >= 20:
            self.assertEqual(g['decision'], 'WAIT', 'allow_sell = false holds every sell')
            self.assertTrue(any('allow_sell' in h for h in g['holds']), g['holds'])
        chk = self.ok(self.alice.post('/api/trading/ei/check', json={**prof, 'method': 'PROGRAM', 'program': prog}))
        self.assertEqual([x['name'] for x in chk['steps']], ['trend', 'mom', 'score', 'allow_sell'])
        self.assertEqual(self.ok(self.alice.post('/api/trading/desks/check-program', json={**prof, 'method': 'PROGRAM', 'program': prog}))['steps'], chk['steps'])
        bad = self.alice.post('/api/trading/ei/check', json={**prof, 'method': 'PROGRAM', 'program': 'trend = mi_trend\nscore = trend[t+1]'})
        self.assertEqual(bad.status_code, 422); self.assertIn('line 2', bad.json()['detail'])
        # 0.78.1: library formulas straight from the strategy library, as signals and as strategies.
        lib = self.ok(self.alice.get('/api/trading/signal-library/catalogue'))['items']
        ready = [x['kind'] for x in lib if x['role'] == 'SIGNAL' and x['status'] == 'READY']
        self.assertGreaterEqual(len(ready), 50, 'most signal formulas run on bars alone')
        lp = {**prof, 'library_signals': ready[:3], 'library_strategies': ready[3:5]}
        lo = self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': lp}))
        names = {c['name'] for c in lo['components']}
        self.assertTrue({'si_lib_' + k.lower() for k in ready[:3]} | {'st_lib_' + k.lower() for k in ready[3:5]} <= names, names)
        fx = self.ok(self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': {**lp, 'method': 'FORMULA', 'formula': 'si_lib_' + ready[0].lower()}}))
        self.assertIn('score', fx)
        filt = next(x['kind'] for x in lib if x['role'] == 'FILTER')
        need = next(x['kind'] for x in lib if x['role'] == 'SIGNAL' and x['status'] != 'READY')
        for k, why in ((filt, 'does not give buy/sell'), (need, 'needs data')):
            r = self.alice.post('/api/trading/ei/evaluate', json={**body, 'profile': {**prof, 'library_signals': [k]}})
            self.assertEqual(r.status_code, 422)
            self.assertIn(why, r.json()['detail'])
        cat = self.ok(self.alice.get('/api/trading/ei/catalogue'))
        self.assertIn('mi_htf', cat['inputs'])
        self.assertIn('if', cat['functions'])

    def test_decision_indicator_trace(self):
        """0.87.0: the recipe replayed bar by bar for the chart — entries with stop and targets, each one ended by the stop,
        target 2 or the horizon; the last closed bar equals the engine's own decision; the forming bar is provisional."""
        a, ins, strat, sig = self.setup_ei('EU_EI3')
        prof = {'timeframe': 'M5', 'signals': [sig], 'min_score': 20, 'stop': 'ATR', 'target': 'R', 'stop_atr': '1', 'target_r': '1', 'horizon_bars': 10}
        out = self.ok(self.alice.post('/api/trading/decision/trace', json={'engine': prof, 'account_id': a['id'], 'symbol': 'EURUSD', 'provisional': False}))
        self.assertEqual(out['bars'], 220)
        self.assertTrue(out['trades'], 'a steady rise with pull-backs gives entries')
        for t in out['trades']:
            buy = t['side'] == 'BUY'
            self.assertEqual(Decimal(t['stop']) < Decimal(t['entry']) < Decimal(t['target1']), buy, t)
            self.assertIn(t['outcome'], ('STOP', 'TARGET2', 'EXPIRED', 'OPEN', 'WAITING', 'NOT_FILLED'))
            if t['exit_at']:
                self.assertGreater(t['exit_at'], t['at'])
                self.assertLessEqual(t['bars_held'], 10)
        times = [t['at'] for t in out['trades']]
        self.assertEqual(times, sorted(times))
        for x, y in zip(out['trades'], out['trades'][1:]):
            self.assertLess(x['exit_at'] or '9', y['at'] + '~', 'one position at a time: the next entry comes after the last exit')
        done = [t for t in out['trades'] if t['outcome'] in ('STOP', 'TARGET2', 'EXPIRED')]
        self.assertEqual(out['stats']['trades'], len(done))
        self.assertEqual(out['stats']['stops'] + out['stats']['targets'] + out['stats']['expired'], len(done))
        ev = self.ok(self.alice.post('/api/trading/ei/evaluate', json={'account_id': a['id'], 'symbol': 'EURUSD', 'instrument_id': ins['id'], 'profile': prof}))
        self.assertEqual(out['confirmed']['score'], ev['score'], "the last closed bar is the engine's own score")
        self.assertEqual(Decimal(out['confirmed']['plan']['entry']), Decimal(ev['plan']['entry']))
        self.assertIsNone(out['provisional'])
        # the chart's own timeframe overrides the recipe's; the forming bar (M1 bars after the last closed bar) is provisional only
        last = datetime.fromisoformat(out['confirmed']['bar_time'])
        with self.connect() as db:
            db.execute("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, source) "
                       "VALUES (%s,'EURUSD','M1',%s,1.2,1.21,1.19,1.205,5,'BROKER')", (a['id'], last + timedelta(minutes=5)))
            before = db.execute('SELECT count(*) AS n FROM tr_decisions').fetchone()['n']
        pv = self.ok(self.alice.post('/api/trading/decision/trace', json={'engine': {**prof, 'timeframe': 'H1'}, 'timeframe': 'M5', 'account_id': a['id'], 'symbol': 'EURUSD'}))
        self.assertEqual(pv['timeframe'], 'M5')
        self.assertIsNotNone(pv['provisional'])
        self.assertEqual(pv['provisional']['m1_bars'], 1)
        self.assertGreater(pv['provisional']['bar_time'], pv['confirmed']['bar_time'])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM tr_decisions').fetchone()['n'], before, 'nothing is recorded')
        self.ok(self.alice.post('/api/trading/decision/trace', json={'engine': {**prof, 'method': 'FORMULA', 'formula': 'mi_trend[t+1]'}, 'account_id': a['id'], 'symbol': 'EURUSD'}), 422)

    def test_profiles_versioned_audited_and_workspace_template(self):
        body = {'code': 'TREND_CONFLUENCE', 'name': 'Trend confluence', 'profile': {'method': 'MAJORITY', 'min_agreement': 60}, 'reason': 'first recipe'}
        p = self.ok(self.alice.post('/api/trading/ei/profiles', json=body), 201)
        self.ok(self.alice.post('/api/trading/ei/profiles', json=body), 409)
        self.ok(self.alice.put(f"/api/trading/ei/profiles/{p['id']}", json={**body, 'version': 9}), 409)
        p2 = self.ok(self.alice.put(f"/api/trading/ei/profiles/{p['id']}", json={**body, 'profile': {'method': 'WEIGHTED'}, 'version': 1, 'reason': 'weighted is calmer'}))
        self.assertEqual((p2['version'], p2['profile']['method']), (2, 'WEIGHTED'))
        self.ok(self.alice.post('/api/trading/ei/profiles', json={**body, 'code': 'BAD_FORMULA', 'profile': {'method': 'FORMULA', 'formula': 'x['}}), 422)
        with self.connect() as db:
            acts = [r['action'] for r in db.execute("SELECT action FROM cfg_audit_log WHERE entity='ei_profile' ORDER BY id").fetchall()]
        self.assertEqual(acts, ['CREATE_EI_PROFILE', 'UPDATE_EI_PROFILE'])
        self.ok(self.alice.post(f"/api/trading/ei/profiles/{p['id']}/archive", json={'reason': 'replaced by v3'}))
        self.assertEqual(self.ok(self.alice.get('/api/trading/ei/profiles'))['items'], [])
        panels = [{'id': k} for k in ('market', 'intelligence', 'signals', 'strategy', 'risk', 'execution', 'portfolio', 'posttrade')]
        item = {'number': 1, 'name': 'EI', 'mode': 'PAPER', 'timeframe': 'H1', 'panels': panels, 'template': 'EXECUTION',
                'ei': {'profile_id': p['id'], 'recipe': {'method': 'FORMULA', 'formula': 'mi_score'}, 'mi_timeframes': ['H1', 'D1']}}
        saved = self.ok(self.alice.put('/api/trading/workspaces', json={'revision': 0, 'next_number': 2, 'active': 1, 'items': [item]}))
        self.assertEqual((saved['items'][0]['template'], saved['items'][0]['ei']['recipe']['formula']), ('EXECUTION', 'mi_score'))


# Only the tests defined here run in this class; the fixture's own tests run in test_trading.py.
for _name in [n for n in dir(Desk) if n.startswith('test_') and n not in vars(Desk)]:
    setattr(Desk, _name, None)

if __name__ == '__main__':
    unittest.main()
