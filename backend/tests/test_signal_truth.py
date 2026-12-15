"""Signal Truth Engine and Combination Brain, pure parts (1.39.0, DEC-191, MW-87).

Why it exists: every number the cockpit shows comes from these functions; they must be right on hand-made cases and
honest on random data.
Purpose: events (entry, flip, step, hysteresis), the trade replay (stop first on a bar that touches both, TP1 part with
break-even, TP2, time-out, costs, no outcome past the data), uniqueness, shrinkage and the stored count tree (same as the
path model), purged walk-forward (no training event ends inside the test fold or its embargo), calibration, false
discovery, live z, learned stops and targets, the status rules, determinism, an edge found on trending data and none on
a random walk; Brain: groups learned from data, weight caps, the logistic model, portfolio legs and cuts, conflict →
ABSTAIN, no proven view → SKIP, a proven view in a matching state → TAKE with plan inputs and contributions.
Must never: need a database.
Dependencies: corei_os_mini.trading (truth_events, truth_stats, truth, brain). Consumers: pytest.
"""
import random
import time
import unittest
from datetime import datetime, timedelta, timezone

from corei_os_mini.trading import brain, truth, truth_events as te, truth_stats as ts

UTC = timezone.utc


def bars_from(closes, spread=0.0, wick=0.0005, start=datetime(2024, 1, 1, tzinfo=UTC)):
    out = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append({'bar_time': start + timedelta(hours=i), 'open': o, 'high': max(o, c) + wick, 'low': min(o, c) - wick, 'close': c,
                    'spread_avg': spread})
        prev = c
    return out


def walk(n, drift_every=None, seed=1, vol=0.001, drift=0.0):
    rnd = random.Random(seed)
    p, out, d = 1.1, [], 0.0
    for i in range(n):
        if drift_every and i % drift_every == 0:
            d = rnd.choice([-1, 1]) * drift
        p += d + rnd.gauss(0, vol)
        out.append(p)
    return out


class Events(unittest.TestCase):
    def test_entry_flip_step_and_hysteresis(self):
        s = [None, 10, 45, 55, 75, 30, 15, -50, -95, -10]
        ev = te.events(s, 40)
        self.assertEqual([(e['i'], e['side'], e['kind']) for e in ev],
                         [(2, 'BUY', 'ENTRY'), (3, 'BUY', 'STEP'), (4, 'BUY', 'STEP'), (7, 'SELL', 'ENTRY'), (8, 'SELL', 'STEP')])
        self.assertEqual(ev[0]['bucket'], 0)
        self.assertEqual(ev[2]['bucket'], 2)

    def test_events_use_scores_up_to_the_bar(self):
        s = [0, 0, 50, 0, 0]
        a = te.events(s, 40)
        b = te.events(s[:3], 40)
        self.assertEqual(a[0], b[0])


class Replay(unittest.TestCase):
    def setUp(self):
        self.atr = 0.01

    def mk(self, path):
        """path: list of (open, high, low, close)."""
        return [{'bar_time': datetime(2024, 1, 1, tzinfo=UTC) + timedelta(hours=i), 'open': o, 'high': h, 'low': lo, 'close': c} for i, (o, h, lo, c) in enumerate(path)]

    def test_stop_first_when_both_are_touched(self):
        b = self.mk([(1, 1, 1, 1), (1.0, 1.02, 0.98, 1.0)])
        r = te.simulate(b, 0, 'BUY', self.atr, horizon=5, slippage_bps=0)
        self.assertEqual(r['first'], 'SL')
        self.assertAlmostEqual(r['r'], -1.0)

    def test_tp1_then_breakeven(self):
        b = self.mk([(1, 1, 1, 1), (1.0, 1.011, 0.999, 1.01), (1.01, 1.012, 0.999, 1.0)])
        r = te.simulate(b, 0, 'BUY', self.atr, tp1_atr=1, tp2_atr=2, horizon=5, slippage_bps=0)
        self.assertEqual(r['first'], 'TP1')
        self.assertTrue(r['tp1_before_sl'])
        self.assertAlmostEqual(r['r'], 0.5, places=6, msg='half booked at 1R, the rest out at entry')

    def test_tp2_and_costs(self):
        b = self.mk([(1, 1, 1, 1), (1.0, 1.011, 0.999, 1.01), (1.01, 1.025, 1.005, 1.02)])
        r = te.simulate(b, 0, 'BUY', self.atr, horizon=5, slippage_bps=0)
        self.assertEqual(r['first'], 'TP2')
        self.assertAlmostEqual(r['r'], 0.5 * 1 + 0.5 * 2)
        b[1]['spread_avg'] = 0.001
        r2 = te.simulate(b, 0, 'BUY', self.atr, horizon=5, slippage_bps=0)
        self.assertAlmostEqual(r2['r'], 1.5 - 0.1, places=6, msg='spread 0.001 on a 0.01 stop = 0.1 R')

    def test_sell_side_and_timeout(self):
        b = self.mk([(1, 1, 1, 1)] + [(1.0, 1.002, 0.998, 0.999)] * 3)
        r = te.simulate(b, 0, 'SELL', self.atr, horizon=3, slippage_bps=0)
        self.assertEqual(r['first'], 'TIMEOUT')
        self.assertAlmostEqual(r['r'], 0.1, places=6)
        self.assertAlmostEqual(r['mae'], 0.2, places=6)

    def test_no_outcome_past_the_data(self):
        b = self.mk([(1, 1, 1, 1), (1.0, 1.001, 0.999, 1.0)])
        r = te.simulate(b, 0, 'BUY', self.atr, horizon=5)
        self.assertFalse(r['complete'])
        self.assertIsNone(te.simulate(b, 1, 'BUY', self.atr))

    def test_uniqueness(self):
        w = te.uniqueness([(0, 3), (0, 3), (10, 12)], 20)
        self.assertAlmostEqual(w[0], 0.5)
        self.assertAlmostEqual(w[2], 1.0)


class Stats(unittest.TestCase):
    def evs(self, n, p=0.6, seed=3):
        rnd = random.Random(seed)
        out = []
        for i in range(n):
            hit = rnd.random() < p
            out.append({'i': i * 3, 'exit': i * 3 + 2, 'w': 1.0, 'tp1_before_sl': hit, 'tp2': hit and rnd.random() < 0.5, 'sl': not hit, 'timeout': False,
                        'ctx': {'bucket': str(rnd.randint(1, 3)), 'regime': rnd.choice(['TREND_WITH', 'RANGE']), 'vol': 'LOW', 'session': 'LONDON'},
                        'r': 1.0 if hit else -1.0, 'r_base': 0.0, 'mae': rnd.random(), 'mfe': rnd.random() * 2, 'bars_tp1': 3 if hit else None,
                        'year': 2020 + i % 4})
        return out

    def test_shrink_and_trie_match_the_path_model(self):
        evs = self.evs(200)
        path = ('bucket', 'regime', 'vol', 'session')
        m = ts.PathModel(evs, 'tp1_before_sl', path, 0.5, 20)
        tr = ts.trie(evs, path)
        for ctx in ({'bucket': '2', 'regime': 'RANGE', 'vol': 'LOW', 'session': 'LONDON'}, {'bucket': '9', 'regime': 'RANGE'},
                    {'bucket': '1', 'regime': 'NA', 'vol': 'LOW'}):
            a, b = m.predict(ctx), ts.trie_predict(tr, path, ctx, 'tp1_before_sl', 0.5, 20)
            self.assertAlmostEqual(a['p'], b['p'], places=9)
            self.assertEqual(len(a['steps']), len(b['steps']))
        self.assertAlmostEqual(ts.shrink(5, 5, 0.5, 20), 0.6, msg='5 of 5 with a prior of 20 is 60 %, never 100 %')

    def test_walk_forward_is_purged(self):
        evs = self.evs(100)
        oos = ts.walk_forward(evs, 'tp1_before_sl', ('bucket',), 0.5, 20, folds=5, embargo=4)
        self.assertTrue(oos)
        first = min(e['i'] for e in evs)
        self.assertNotIn(first, [e['i'] for e, _ in oos], 'the first fold is never predicted (nothing before it)')

    def test_calibration_bh_live(self):
        c = ts.calibration([0.2, 0.2, 0.8, 0.8], [False, False, True, True])
        self.assertEqual(c['ece'], 0.2)
        self.assertLess(c['brier'], c['brier_base'])
        q = ts.bh([0.01, 0.04, 0.03, None, 0.5])
        self.assertEqual(q[3], None)
        self.assertAlmostEqual(q[0], 0.04)
        self.assertLessEqual(q[1], 0.0534)
        z = ts.live_z([0.6] * 30, [False] * 30)
        self.assertLess(z['z'], -6)

    def test_suggest(self):
        evs = self.evs(100)
        s = ts.suggest(evs)
        self.assertTrue(0.5 <= s['sl_atr'] <= 3.0)
        self.assertGreater(s['tp2_atr'], s['tp1_atr'])


class Factory(unittest.TestCase):
    cfg = truth._merge(None)

    def cell(self, closes, kind='SUPERTREND'):
        from corei_os_mini.trading import strategy_lib
        b = bars_from(closes, spread=0.00005)
        sc = strategy_lib.compute(kind, None, b)
        atrs = te.atr(b, 14)
        evs = truth.enrich(truth.replay(b, sc, atrs, self.cfg, 'H1'), b, None, sc, atrs, self.cfg, 'FX', None, None, None)
        return truth.analyse(evs, self.cfg), evs

    def test_deterministic_and_honest_on_random_data(self):
        a1, _ = self.cell(walk(3000, seed=11))
        a2, _ = self.cell(walk(3000, seed=11))
        self.assertEqual(a1['p_tp1'], a2['p_tp1'])
        self.assertEqual(a1['t_stat'], a2['t_stat'])
        self.assertTrue(truth.validate({**a1, 'q_value': 0.5}, self.cfg), 'a random walk is never validated')

    def test_trend_shows_edge_over_random(self):
        a, evs = self.cell(walk(3000, drift_every=100, seed=5, vol=0.0006, drift=0.0006), kind='EMA_TREND')
        self.assertGreater(a['n_events'], 10)
        self.assertGreater(a['edge_r'], 0, 'a trend formula on strongly trending data beats random direction')
        self.assertIn('trie', a['stats'])
        p = truth.predict({'stats': a['stats']}, evs[-1]['ctx'])
        self.assertIn('tp1', p)

    def test_status_rules(self):
        cfg = self.cfg
        self.assertEqual(truth.next_status(None, 0, [], cfg, False)[0], 'VALIDATED')
        self.assertEqual(truth.next_status(None, 0, ['x'], cfg, False)[0], 'CANDIDATE')
        self.assertEqual(truth.next_status('PRODUCTION', 0, ['x'], cfg, False)[0], 'WATCH')
        self.assertEqual(truth.next_status('WATCH', 0, ['x'], cfg, False), ('WATCH', 1, 'still failing: x'))
        self.assertEqual(truth.next_status('WATCH', 1, ['x'], cfg, False)[0], 'RETIRED')
        self.assertEqual(truth.next_status('WATCH', 1, [], cfg, False)[0], 'VALIDATED')
        self.assertEqual(truth.next_status('RETIRED', 0, [], cfg, False)[0], 'RETIRED', 'a person resets a retired cell')
        self.assertEqual(truth.next_status(None, 0, [], cfg, True)[0], 'NEEDS_DATA')
        why = truth.validate({'n_eff': 10, 'edge_r': 0.1, 't_stat': 3.5, 'q_value': 0.01, 'ece': 0.02, 'stability': 0.8}, cfg)
        self.assertEqual(len(why), 1)
        self.assertIn('independent cases', why[0])


class Brain(unittest.TestCase):
    def test_groups_are_learned_from_data(self):
        a = [float(i % 17) for i in range(200)]
        b = [x * 2 + 1 for x in a]
        c = [float((i * 7) % 13) for i in range(200)]
        groups, _ = brain.clusters({'A': a, 'B': b, 'C': c}, 0.7)
        self.assertIn(sorted(['A', 'B']), [sorted(g) for g in groups])
        self.assertEqual(len(groups), 2)

    def test_weight_cap(self):
        views = [{'kind': k, 'events': [{'r': r, 'r_base': 0.0}] * 10} for k, r in (('A', 5.0), ('B', 0.1), ('C', 0.1), ('D', 0.1))]
        w = brain.weights(views, 50, 0.5, 0.4)
        self.assertAlmostEqual(w['A'], 0.4, places=3)
        self.assertAlmostEqual(sum(w.values()), 1.0, places=3)
        self.assertEqual(brain.weights([{'kind': 'A', 'events': [{'r': -1, 'r_base': 0}]}], 50, 0.5, 0.4), {'A': 1.0})

    def test_logistic_is_deterministic_and_learns(self):
        X = [[1.0], [1.0], [0.0], [0.0]] * 20
        y = [1, 1, 0, 0] * 20
        w1 = brain.fit_logistic(X, y, 0.1)
        self.assertEqual(w1, brain.fit_logistic(X, y, 0.1))
        self.assertGreater(brain.logistic_p(w1, [1.0]), 0.8)

    def test_portfolio_legs(self):
        eur = {'symbol': 'EURUSD', 'base_currency': 'EUR', 'quote_currency': 'USD', 'asset_class': 'FX'}
        open_ = [{'symbol': 'GBPUSD', 'base_currency': 'GBP', 'quote_currency': 'USD', 'asset_class': 'FX', 'side': 'BUY'},
                 {'symbol': 'AUDUSD', 'base_currency': 'AUD', 'quote_currency': 'USD', 'asset_class': 'FX', 'side': 'BUY'},
                 {'symbol': 'XAUUSD', 'base_currency': 'XAU', 'quote_currency': 'USD', 'asset_class': 'METAL', 'side': 'BUY'}]
        p = brain.portfolio(open_, eur, 'BUY', 3.0)
        self.assertEqual(p['exposure']['USD'], -3)
        self.assertEqual(p['multiplier'], 0.0, 'a fourth short-USD bet is refused at a budget of 3')
        self.assertEqual(brain.portfolio(open_, eur, 'SELL', 3.0)['multiplier'], 1.0)

    def _view(self, kind, side, status='VALIDATED', p_hit=0.7, n=80, regime='TREND_WITH', score=80.0):
        evs = []
        for i in range(n):
            hit = i % 10 < p_hit * 10
            evs.append({'i': i * 5, 'exit': i * 5 + 3, 'w': 1.0, 'tp1_before_sl': hit, 'tp2': False, 'sl': not hit, 'timeout': False,
                        'ctx': {'bucket': '2', 'regime': regime, 'vol': 'LOW', 'session': 'LONDON'}, 'r': 1.0 if hit else -1.0, 'r_base': 0.0,
                        'mae': 0.5, 'mfe': 1.5, 'bars_tp1': 3, 't': f'2024-01-{1 + i % 28:02d}T{i % 24:02d}:00:00+00:00', 'side': side,
                        'year': 2024})
        stats = {'trie': ts.trie(evs, ('bucket', 'regime', 'vol', 'session')), 'path': ['bucket', 'regime', 'vol', 'session'],
                 'priors': {}, 'labels': {'tp1': {'p': p_hit}}, 'config': {'prior_strength': 20}, 'suggest': {'sl_atr': 1.0}}
        cell = {'id': kind, 'status': status, 'edge_r': 0.3, 'n_eff': n, 'baseline_p': 0.45, 'stats': stats, 'events': evs}
        return {'kind': kind, 'label': kind, 'family': 'Trend', 'score': score if side == 'BUY' else -score, 'side': side, 'cell': cell}

    def _decide(self, views, **kw):
        cfg = truth._merge(None)
        series = {v['kind']: [((i * (3 + j)) % 50) - 25.0 for i in range(300)] for j, v in enumerate(views)}
        ctx = {s: {'bucket': 'NA', 'regime': 'TREND_WITH', 'vol': 'LOW', 'session': 'LONDON'} for s in ('BUY', 'SELL')}
        return brain.decide(views_all=views, series=series, bar_index={}, ctx_now=ctx, cfg=cfg,
                            instrument={'symbol': 'EURUSD', 'base_currency': 'EUR', 'quote_currency': 'USD', 'asset_class': 'FX'}, open_positions=[], **kw)

    def test_no_proven_view_skips(self):
        d = self._decide([self._view('A', 'BUY', status='CANDIDATE')])
        self.assertEqual(d['decision'], 'SKIP')
        self.assertIn('no formula is', d['why'][0])
        d2 = self._decide([self._view('A', 'BUY', status='CANDIDATE')], include_candidates=True)
        self.assertTrue(d2['research_only'])

    def test_take_with_contributions(self):
        d = self._decide([self._view('A', 'BUY')])
        self.assertEqual(d['decision'], 'TAKE', d)
        self.assertEqual(d['side'], 'BUY')
        self.assertGreater(d['p'], 0.55)
        self.assertGreater(d['size_multiplier'], 0)
        self.assertTrue(d['contributions'])
        self.assertTrue(d['counterfactual'])

    def test_numbers_stored_as_numeric_are_accepted(self):
        """1.40.7: baseline_p and edge_r come from the database as Decimal; the cockpit's EURUSD H1 view failed."""
        from decimal import Decimal
        views = [self._view('A', 'BUY'), self._view('B', 'BUY', p_hit=0.8)]
        for v in views:
            v['cell'].update(baseline_p=Decimal('0.45'), edge_r=Decimal('0.3'), n_eff=Decimal('80'))
        d = self._decide(views)
        self.assertIn(d['decision'], ('TAKE', 'SKIP', 'ABSTAIN'))
        self.assertIsInstance(d['baseline_p'], float)

    def test_conflict_abstains(self):
        d = self._decide([self._view('A', 'BUY'), self._view('B', 'SELL')])
        self.assertEqual(d['decision'], 'ABSTAIN', d)

    def test_muted_outside_its_market_state(self):
        d = self._decide([self._view('A', 'BUY', regime='RANGE')])
        self.assertEqual(d['decision'], 'SKIP')
        self.assertTrue(any('not proven in this market state' in w for w in d['why']), d['why'])


class DataIntegrity(unittest.TestCase):
    """1.40.7: a year of H1 stored 45 minutes off (mis-measured broker clock) sat beside the correct backfill; research read
    bars that already held the next hour and 13 EURUSD H1 formulas validated at t 28-56. The cockpit failed on a
    Decimal baseline."""

    def test_off_grid_broker_bars_are_left_out(self):
        from corei_os_mini.intel import engine
        t0 = datetime(2026, 1, 5, tzinfo=timezone.utc)
        good = [{'bar_time': t0 + timedelta(hours=i), 'close': 1.0} for i in range(100)]
        shifted = [{'bar_time': t0 + timedelta(hours=i, minutes=45), 'close': 9.0} for i in range(40)]
        mixed = sorted(good + shifted, key=lambda b: b['bar_time'])
        kept, off = engine.on_grid(mixed, 'H1')
        self.assertEqual((len(kept), off), (100, 40))
        self.assertTrue(all(b['bar_time'].minute == 0 for b in kept))
        bars, _src = engine.choose([], mixed, 'H1', 'FX', None)
        self.assertEqual(len(bars), 100, 'research and the cockpit read only the series grid')
        self.assertEqual(engine.on_grid(good, 'H1'), (good, 0))
        nse = [{'bar_time': t0 + timedelta(hours=i, minutes=15)} for i in range(10)]   # a session grid (09:15) is kept whole
        self.assertEqual(engine.on_grid(nse, 'H1')[1], 0)

    def test_grid_follows_the_markets_clock_not_the_count(self):
        """1.40.8: in the newest 3 000 H1 bars the wrong :45 copy outnumbered the :00 one, and the live cockpit read it."""
        from corei_os_mini.intel import engine
        t0 = datetime(2026, 1, 5, tzinfo=timezone.utc)
        fx = [{'bar_time': t0 + timedelta(hours=i)} for i in range(30)] + [{'bar_time': t0 + timedelta(hours=i, minutes=45)} for i in range(60)]
        kept, off = engine.on_grid(sorted(fx, key=lambda b: b['bar_time']), 'H1', 'FX')
        self.assertEqual((len(kept), off), (30, 60), 'a whole-hour clock wins over a larger :45 copy')
        h4 = [{'bar_time': t0 + timedelta(hours=4 * i + 2)} for i in range(20)]   # a broker on GMT+2: H4 at 02:00, 06:00 ...
        self.assertEqual(engine.on_grid(h4 + [{'bar_time': t0 + timedelta(hours=3)}], 'H4', 'FX')[1], 1)
        nse_day = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)   # 09:15 IST
        nse = [{'bar_time': nse_day + timedelta(days=d, hours=h)} for d in range(5) for h in range(6)]
        stray = [{'bar_time': datetime(2026, 1, 5 + d, 5, 0, tzinfo=timezone.utc)} for d in range(8)]
        kept, off = engine.on_grid(sorted(nse + stray, key=lambda b: b['bar_time']), 'H1', 'NSE')
        self.assertEqual((len(kept), off), (30, 8), 'NSE keeps its 09:15 session grid')

    def test_clock_offset_only_near_a_whole_or_half_hour(self):
        from corei_os_mini.md.collector import clock_offset
        self.assertEqual(clock_offset(timedelta(hours=2, seconds=40)), timedelta(hours=2))
        self.assertEqual(clock_offset(timedelta(hours=5, minutes=29)), timedelta(hours=5, minutes=30))
        self.assertIsNone(clock_offset(timedelta(hours=2, minutes=45)), 'a 45-minute-old tick is not a clock')
        self.assertIsNone(clock_offset(timedelta(hours=1, minutes=15)))
        self.assertEqual(clock_offset(timedelta(seconds=-20)), timedelta(0))


class PlanConsistency(unittest.TestCase):
    """1.40.9: on the owner's EURUSD H1 the Brain said TAKE (TP1 55 %) on a plan with a 3-ATR swing stop and a 1-ATR
    target whose own expected result was -0.03 R a trade; research had measured a 0.92-ATR stop."""

    def _plan(self, **cfg_over):
        from corei_os_mini.trading import cockpit
        random.seed(4)
        t0, px, bars = datetime(2026, 1, 5, tzinfo=timezone.utc), 1.10, []
        for i in range(400):
            o = px
            px += random.gauss(0, 0.001) - (0.02 if i == 385 else 0)   # a deep dip 15 bars ago: a far swing low
            bars.append({'bar_time': t0 + timedelta(hours=i), 'open': o, 'high': max(o, px) + 0.0004, 'low': min(o, px) - 0.0004, 'close': px})
        atrs = te.atr(bars, 14)
        events = [{'t': bars[i]['bar_time'].isoformat(), 'side': 'BUY'} for i in range(30, 360, 7)]
        view = {'kind': 'A', 'weight': 1.0, 'events': events, 'suggest': {'sl_atr': 0.92, 'tp1_atr': 1.02, 'tp2_atr': 1.75}}
        cfg = {**truth._merge(None), **cfg_over}
        idx = {b['bar_time'].isoformat(): i for i, b in enumerate(bars)}
        return cockpit.plan(None, bars=bars, atrs=atrs, side='BUY', views=[view], bar_index=idx, cfg=cfg, instrument={'tick_size': '0.00001'},
                            tf='H1', account=None, risk_pct=0.5, multiplier=1.0, lines_now={}), cfg

    def test_stop_is_the_one_research_measured(self):
        p, _ = self._plan()
        self.assertAlmostEqual(p['sl_atr'], 0.92, places=2)
        self.assertIn('learned stop', p['sl_basis'])
        s, _ = self._plan(sl_mode='STRUCTURE')   # the swing stop stays available
        self.assertGreater(s['sl_atr'], 2.0)

    def test_a_losing_plan_is_not_a_take(self):
        from corei_os_mini.trading import cockpit
        dec = {'decision': 'TAKE', 'side': 'BUY', 'why': []}
        bad = {'odds': {'n': 50, 'exp_r': -0.03}, 'sl_atr': 3.0, 'tp1_atr': 1.0}
        out = cockpit.plan_gate(dec, bad, {'min_plan_r': 0.0})
        self.assertEqual(out['decision'], 'SKIP')
        self.assertIn("this plan's own expected result is -0.030 R", out['why'][-1])
        self.assertEqual(cockpit.plan_gate(dec, {**bad, 'odds': {'n': 50, 'exp_r': 0.08}}, {'min_plan_r': 0.0})['decision'], 'TAKE')
        self.assertEqual(cockpit.plan_gate(dec, {**bad, 'odds': {'n': 50, 'exp_r': 0.08}}, {'min_plan_r': 0.1})['decision'], 'SKIP')
        self.assertEqual(cockpit.plan_gate(dec, {'odds': {'n': 0}}, {})['decision'], 'TAKE', 'no history at these levels: the Brain decides')


class ResearchSpeed(unittest.TestCase):
    """1.40.5: research grew with the square of the history (61 000 EURUSD H1 bars ran over 30 minutes on the server)."""

    def test_path_model_counts_once_and_predicts_as_before(self):
        random.seed(11)
        path = ('bucket', 'regime', 'vol', 'session')
        evs = [{'i': i, 'exit': i + 4, 'w': random.choice([1.0, 0.6]), 'tp1': random.random() < 0.55,
                'ctx': {f: random.choice(['a', 'b', 'c', None, 'NA']) for f in path}} for i in range(3000)]
        model = ts.PathModel(evs, 'tp1', path, 0.5, 10)

        def brute(ctx):   # the pre-1.40.5 rule: filter the events level by level
            sub = evs
            h, n = sum(e['w'] for e in sub if e['tp1']), sum(e['w'] for e in sub)
            p = ts.shrink(h, n, 0.5, 10)
            for f in path:
                v = ctx.get(f)
                if v in (None, 'NA'):
                    break
                nxt = [e for e in sub if e['ctx'].get(f) == v]
                h2, n2 = sum(e['w'] for e in nxt if e['tp1']), sum(e['w'] for e in nxt)
                if n2 <= 0:
                    break
                p, sub = ts.shrink(h2, n2, p, 10), nxt
            return p
        for e in evs[:300]:
            self.assertAlmostEqual(model.predict(e['ctx'])['p'], brute(e['ctx']), places=12)
        big = evs * 10   # 30 000 events: walk-forward must stay fast
        for j, e in enumerate(big):
            big[j] = {**e, 'i': j, 'exit': j + 4}
        t = time.perf_counter()
        out = ts.walk_forward(big, 'tp1', path, 0.5, 10, 5, 10)
        self.assertTrue(out)
        self.assertLess(time.perf_counter() - t, 5.0, 'walk-forward on 30 000 events')

    def test_seasonality_keeps_running_totals(self):
        from corei_os_mini.trading import strategy_lib
        random.seed(5)
        px, t0, bars = 100.0, datetime(2000, 1, 1, tzinfo=timezone.utc), []
        for i in range(30000):
            o = px
            px *= 1 + random.gauss(0, 0.01)
            bars.append({'bar_time': t0 + timedelta(hours=i), 'open': o, 'high': max(o, px), 'low': min(o, px), 'close': px, 'volume': 1})
        t = time.perf_counter()
        out = strategy_lib.compute('SEASONALITY', None, bars)
        self.assertEqual(len(out), len(bars))
        self.assertLess(time.perf_counter() - t, 5.0, 'seasonality on 30 000 bars')


if __name__ == '__main__':
    unittest.main()
