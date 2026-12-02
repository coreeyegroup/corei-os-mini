"""Trade ideas and selection (release 0.73.0).

Evidence for: signed trend strength (sign from the EMAs, smaller when +DI/−DI disagree); the multi-timeframe combination
uses a higher timeframe only once its bar has closed (no look-ahead) and counts what followed it; stops come from the
strategy's own line, else the recent swing, else ATR, always 0.3–4 ATR away on the right side, with an R-multiple target;
the verdict names every reason an entry is held back; a runtime decision carries its idea; with selection on, an entry
without enough measured trades is refused at the selection stage and nothing is ordered; a passing entry is placed as a
pullback limit for the day with the idea's stop and target; exits are never filtered; a conflict with another run's
position is named.
"""
from __future__ import annotations

import importlib
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

th = importlib.import_module('test_handoff') if importlib.util.find_spec('test_handoff') else importlib.import_module('tests.test_handoff')
from corei_os_mini.intel import regime  # noqa: E402
from corei_os_mini.trading import ideas, runtime  # noqa: E402

NOW, series = th.NOW, th.series
UTC = timezone.utc


class Pure(unittest.TestCase):
    def test_trend_strength_sign_and_disagreement(self):
        up = {'adx14': 40, 'ema20': 1.10, 'ema50': 1.09, 'atr14': 0.005, 'er20': 0.6, 'plus_di': 30, 'minus_di': 10}
        s = regime.trend_strength(up)
        self.assertGreater(s, 60)
        self.assertLess(regime.trend_strength({**up, 'ema20': 1.08, 'plus_di': 10, 'minus_di': 30}), -60)
        self.assertLess(abs(regime.trend_strength({**up, 'plus_di': 10, 'minus_di': 30})), s / 2, 'DI against the EMAs: a third')
        self.assertIsNone(regime.trend_strength({'adx14': None, 'ema20': 1, 'ema50': 1}))
        self.assertEqual([regime.trend_state(x) for x in (25, 24, -25, None)], ['UP', 'FLAT', 'DOWN', None])

    def test_levels_line_then_swing_then_atr(self):
        sel = ideas.Selection(stop='STRATEGY_LINE', stop_atr='1.5', target_r='2')
        bars = [{'high': 1.1010, 'low': 1.0990}] * 10
        tick = Decimal('0.00001')
        stop, target, src = ideas.levels('BUY', Decimal('1.10000'), 0.001, sel, bars, {'supertrend': 1.0990, 'far': 1.0900, 'above': 1.1050}, tick)
        self.assertEqual((stop, target, src), (Decimal('1.09900'), Decimal('1.10200'), 'STRATEGY_LINE'))
        stop, _t, src = ideas.levels('BUY', Decimal('1.10000'), 0.001, sel, bars, {'too_close': 1.09995}, tick)
        self.assertEqual((stop, src), (Decimal('1.09890'), 'STRUCTURE'), 'swing low − 0.1 ATR when no line fits')
        stop, target, src = ideas.levels('SELL', Decimal('1.10000'), 0.001, ideas.Selection(), bars, {}, tick)
        self.assertEqual((stop, target, src), (Decimal('1.10150'), Decimal('1.09700'), 'ATR'))

    def test_mtf_uses_a_higher_bar_only_once_closed(self):
        t0 = datetime(2026, 11, 2, tzinfo=UTC)
        h1 = [{'bar_time': t0 + timedelta(hours=i), 'close': 1 + i / 1000} for i in range(80)]
        h4 = [{'bar_time': t0 + timedelta(hours=4 * i), 'close': 1} for i in range(20)]
        # H4 bar k is UP when k is even; H1 is always UP.
        rows = {'H1': [{'atr14': 0.001, 'tag': 'H1'} for _ in h1], 'H4': [{'atr14': 0.001, 'k': k} for k in range(20)]}
        data = {'H1': (h1, rows['H1']), 'H4': (h4, rows['H4'])}

        def fake_strength(r):
            return 80 if r.get('tag') == 'H1' or r['k'] % 2 == 0 else -80

        with patch.object(ideas, 'history', lambda db, a, s, tf, m, **_: data.get(tf, ([], []))), patch.object(ideas, 'MIN_TF_BARS', 10), \
             patch.object(regime, 'trend_strength', fake_strength):
            ideas._MEMO.clear()
            m = ideas.mtf(None, 'acc', 'EURUSD', 'H1', horizon=4)
        self.assertEqual(m['timeframes'], ['H1', 'H4'])
        # The last H1 bar closes at t0+80h; the H4 bar that started at t0+76h closes then too (k=19, odd → DOWN).
        self.assertEqual([(x['timeframe'], x['state']) for x in m['now']], [('H1', 'UP'), ('H4', 'DOWN')])
        self.assertEqual(m['combo'], 'H1 UP · H4 DOWN')
        combos = {c['combo']: c for c in m['combos']}
        # H1 bars 0..2 close before the first H4 bar closes (no H4 yet): skipped; 3..75 counted (76 have 4 bars ahead).
        self.assertEqual(sum(c['samples'] for c in combos.values()), 73)
        self.assertEqual(combos['H1 UP · H4 UP']['p_up'], 100.0, 'closes rise every bar')

    def test_verdict_names_every_reason(self):
        idea = {'side': 'BUY', 'strength': 30, 'probability': 40.0, 'samples': 50, 'basis': 'regime', 'rr': '1.50', 'expected_r': -0.1,
                'mtf_probability': 45.0, 'mtf': {'base': 'H1', 'combo': 'H1 UP · H4 DOWN', 'samples': 9,
                                                 'now': [{'timeframe': 'H1', 'state': 'UP'}, {'timeframe': 'H4', 'state': 'DOWN'}]}}
        sel = ideas.Selection(enabled=True, min_strength=50, min_probability=55, min_rr='2', min_expected_r='0.2', mtf='HIGHER_AGREES', mtf_min_probability=60)
        codes = [r.split(':')[0] for r in ideas.verdict(idea, sel)]
        self.assertEqual(codes, ['SELECT_STRENGTH', 'SELECT_PROBABILITY', 'SELECT_RR', 'SELECT_EXPECTED_R', 'SELECT_TIMEFRAMES', 'SELECT_MTF_PROBABILITY'])
        self.assertEqual(ideas.verdict({**idea, 'samples': 5}, ideas.Selection(min_probability=55, min_samples=20))[0].split(':')[0], 'SELECT_FEW_TRADES')
        self.assertEqual(ideas.verdict(None, sel)[0].split(':')[0], 'SELECT_NO_IDEA')
        self.assertEqual(ideas.verdict({**idea, 'strength': 90, 'probability': 70.0, 'rr': '2', 'expected_r': 0.5, 'mtf_probability': 70.0,
                                        'mtf': {**idea['mtf'], 'now': [{'timeframe': 'H1', 'state': 'UP'}, {'timeframe': 'H4', 'state': 'UP'}]}}, sel), [])

    def test_display_rounding_does_not_pass_selection(self):
        idea = {'side': 'BUY', 'strength': 75, 'probability': 60.0, 'wins': 5999, 'samples': 10000, 'basis': 'all',
                'rr': '2.00', 'reward': '1.999', 'risk': '1', 'expected_r': 0.5, 'total_r': '4999',
                'mtf_probability': 60.0, 'mtf_hits': 5999, 'mtf': {'samples': 10000}}
        policy = ideas.Selection(min_probability=60, min_rr='2', min_expected_r='0.5', mtf_min_probability=60)
        self.assertEqual([item.split(':')[0] for item in ideas.verdict(idea, policy)],
                         ['SELECT_PROBABILITY', 'SELECT_RR', 'SELECT_EXPECTED_R', 'SELECT_MTF_PROBABILITY'])

    def test_conflict_names_the_other_run(self):
        class Db:
            def execute(self, *_a):
                return self
            def fetchone(self):
                return {'quantity': Decimal('-0.1'), 'code': 'RSI_REV'}
        why = ideas.conflict(Db(), {'account_id': 'a', 'instrument_id': 'i', 'id': 'd', 'mode': 'PAPER'}, 'BUY')
        self.assertEqual(why, 'SELECT_CONFLICT: RSI_REV already holds a short position in this instrument on this account (opposite side)')


class Ideas(th.Handoff):
    test_approve_execute_decline_expire_supersede = None
    test_signal_only_and_auto_limit_terms = None
    test_waiting_decision_of_a_version_no_longer_approved_is_not_executed = None
    test_workspace_scan_is_scoped_and_read_only = None

    def select(self, dep_id, **sel):
        import json
        with self.connect() as db:
            db.execute('UPDATE cfg_deployments SET selection=%s::jsonb WHERE id=%s', (json.dumps(sel), dep_id))

    def cross(self, a, start):
        self.bars(a['id'], series(41, True)[40:], start + timedelta(minutes=5 * 40))
        return runtime.cycle(NOW)

    def test_selection_refuses_an_entry_without_enough_measured_trades(self):
        a, _ins, dep, start = self.setup_signal('EU_SEL1')
        self.select(dep['id'], enabled=True, min_probability=55, min_samples=20)
        out = self.cross(a, start)
        self.assertEqual((out['signals'], out['orders']), (1, 0), out)
        sig = self.ok(self.alice.get('/api/trading/signals'))['items'][0]
        self.assertEqual(sig['state'], 'REJECTED')
        self.assertTrue(sig['reasons'][0].startswith('SELECT_FEW_TRADES'), sig['reasons'])
        with self.connect() as db:
            idea = db.execute('SELECT idea FROM tr_signals WHERE id=%s', (sig['id'],)).fetchone()['idea']
            stage = db.execute("SELECT actor FROM tr_signal_events WHERE signal_id=%s AND state='REJECTED'", (sig['id'],)).fetchone()
        self.assertEqual((idea['side'], idea['stop_source'], idea['rr']), ('BUY', 'ATR', '2.00'))
        self.assertLess(Decimal(idea['stop']), Decimal(idea['entry'])); self.assertGreater(Decimal(idea['target']), Decimal(idea['entry']))
        self.assertEqual((idea['mtf']['base'], idea['mtf']['now'], idea['mtf_probability']), ('M5', [], None), 'too little history: no combination claimed')
        self.assertEqual(stage['actor'], 'selection')
        self.assertEqual(self.ok(self.alice.get('/api/trading/orders'))['items'], [])

    def test_passing_entry_is_a_pullback_limit_with_the_idea_levels_and_exits_are_never_filtered(self):
        a, _ins, dep, start = self.setup_signal('EU_SEL2')
        self.select(dep['id'], enabled=True, entry='PULLBACK', pullback_atr='0.5', target_r='3')
        self.cross(a, start)
        with self.connect() as db:
            idea = db.execute('SELECT idea FROM tr_signals ORDER BY created_at DESC LIMIT 1').fetchone()['idea']
            o = db.execute('SELECT order_type, time_in_force, limit_price, stop_loss, take_profit FROM oms_orders').fetchone()
        self.assertEqual((o['order_type'], o['time_in_force']), ('LIMIT', 'DAY'))
        self.assertEqual((o['limit_price'], o['stop_loss'], o['take_profit']), (Decimal(idea['entry']), Decimal(idea['stop']), Decimal(idea['target'])))
        self.assertEqual(idea['rr'], '3.00')
        # An exit passes whatever the policy says: a strict policy, then a FLAT decision on a held position.
        self.select(dep['id'], enabled=True, min_strength=100, min_probability=99)
        from corei_os_mini import config_store as store
        from corei_os_mini.trading import signals as sg
        from corei_os_mini.trading.common import deployments
        with self.connect() as db:
            db.execute("UPDATE oms_orders SET state='CANCELLED'")
            db.execute("INSERT INTO pf_positions(id, account_id, instrument_id, deployment_id, mode, quantity, avg_price, currency) "
                       "VALUES (gen_random_uuid(), %s, %s, %s, 'PAPER', 0.10, 1.08, 'USD') ON CONFLICT DO NOTHING",
                       (a['id'], dep['instrument_id'], dep['id']))
        self.quote(a['id'], 1.08000, 1.08010, NOW + timedelta(minutes=5))
        with store.transaction('write') as db:
            d = deployments(db, None, dep['id'])[0]
            s = sg.create(db, d, side='FLAT', strength=60, bar_time=NOW + timedelta(minutes=5), timeframe='M5', features={'atr14': 0.002},
                          explanation=['exit'], source='RUNTIME', actor='runtime', price=None)
            r = sg.process(db, s, d, NOW + timedelta(minutes=5))
        self.assertNotIn('SELECT', ' '.join(r.get('reasons') or []), r)
        self.assertNotEqual(r['state'], 'REJECTED', r)
