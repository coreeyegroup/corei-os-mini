"""Strategy intelligence (1.30.0) end to end on paper: a case for every strategy, stage gates G0–G6 with measured checks,
waivers by mode (never for G6), the LIVE move needs an approver (four-eyes in institutional mode), robustness and regime
research on a real backtest, the leaderboard and research log, the real-money activation gate by mode, the live monitor
(health, decay, monitor runs), decision traces with the nearest miss and market context, the live regime check, the
strategy portfolio (proposal → approval → deployment weights, four-eyes on real-money increases), champion/challenger,
options structures (payoff, breakevens, max loss, SPAN-style margin), the assistant (deterministic without AI), and
settings validation."""
from __future__ import annotations

import importlib
import importlib.util
from datetime import timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.stratintel import gates, live, research  # noqa: E402

UTC = timezone.utc
SI = '/api/strategy-intel'


class StrategyIntelligence(tt.Trading):
    test_strategy_and_first_draft_are_created_together = None
    test_workspace_scan_is_scoped_and_read_only = None
    test_paper_trade_end_to_end = None
    test_tickets_limits_and_unknown = None
    test_broker_mode_refused_and_loss_limit_stops = None
    test_backtest_no_look_ahead = None

    def strategy(self, code='SI_EMA'):
        s = self.ok(self.alice.post('/api/config/strategies', json={'code': code, 'name': 'EMA research',
                                                                   'first_version': {'algorithm': 'EMA_CROSSOVER',
                                                                                     'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 8}}}), 201)
        return s, s['draft_version']

    def case(self, sid):
        return self.ok(self.alice.get(f'{SI}/cases/{sid}'))

    def test_case_gates_waivers_and_live_move(self):
        self.setup_accounts()
        s, v = self.strategy()
        listing = self.ok(self.alice.get(f'{SI}/cases'))
        mine = next(c for c in listing['items'] if c['strategy_id'] == s['id'])
        self.assertEqual(mine['stage'], 'DRAFT', 'a case opens at the stage the records show')
        # G0: the idea must be written down
        g0 = self.ok(self.alice.post(f"{SI}/cases/{s['id']}/gates/G0"))
        self.assertFalse(g0['passed'])
        self.ok(self.alice.put(f"{SI}/cases/{s['id']}", json={'hypothesis': 'EUR trends after London open', 'expected_regime': 'trending, normal vol',
                                                              'failure_condition': 'profit factor below 1 over 50 trades', 'reason': 'write the idea'}))
        self.assertTrue(self.ok(self.alice.post(f"{SI}/cases/{s['id']}/gates/G0"))['passed'])
        # DRAFT → RESEARCH needs G1 (a valid definition)
        self.assertEqual(self.ok(self.alice.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'RESEARCH', 'reason': 'start research'}))['to'], 'RESEARCH')
        # RESEARCH → VALIDATED needs G2 and G3: no backtest yet → refused with the failing checks
        r = self.alice.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'VALIDATED', 'reason': 'try to validate'})
        self.assertEqual(r.status_code, 409)
        self.assertIn('G2', r.json()['detail'])
        # A waiver (Risk approver role) needs a reason; it is time-limited and recorded
        for g in ('G2', 'G3'):
            self.ok(self.bob.post(f"{SI}/cases/{s['id']}/waive", json={'gate': g, 'days': 7, 'reason': 'evidence from a sister strategy'}))
        self.ok(self.bob.post(f"{SI}/cases/{s['id']}/waive", json={'gate': 'G2', 'days': 60, 'reason': 'too long for the policy'}), 422)
        self.ok(self.bob.post(f"{SI}/cases/{s['id']}/waive", json={'gate': 'G6', 'days': 7, 'reason': 'never waivable at all'}), 409)
        self.assertEqual(self.ok(self.alice.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'VALIDATED', 'reason': 'waived research'}))['to'], 'VALIDATED')
        self.ok(self.alice.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'PAPER', 'reason': 'go to paper'}))
        for g in ('G4', 'G5'):
            self.ok(self.bob.post(f"{SI}/cases/{s['id']}/waive", json={'gate': g, 'days': 7, 'reason': 'owner accepts the shorter record'}))
        # G6: a version must be approved
        r = self.alice.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'LIVE', 'reason': 'go live now'})
        self.assertEqual(r.status_code, 409)
        self.assertIn('G6', r.json()['detail'])
        self.ok(self.bob.post(f"/api/config/strategy-versions/{v['id']}/approve", json={'version': v['version']}))
        self.ok(self.alice.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'PILOT', 'reason': 'pilot first'}))
        # Institutional: four-eyes — the one who moved it to PILOT cannot approve LIVE
        self.ok(self.alice.put(f"{SI}/cases/{s['id']}", json={'mode': 'INSTITUTIONAL', 'reason': 'desk money'}))
        self.ok(self.bob.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'PAPER', 'reason': 'back to paper'}))
        self.ok(self.bob.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'PILOT', 'reason': 'pilot again'}))
        r = self.bob.post(f"{SI}/cases/{s['id']}/move", json={'to_stage': 'LIVE', 'reason': 'approve my own'})
        self.assertEqual(r.status_code, 409)
        self.assertIn('Four-eyes', r.json()['detail'])
        detail = self.case(s['id'])
        self.assertTrue(detail['next_action'])
        kinds = {e['kind'] for e in detail['history']}
        self.assertTrue({'CREATED', 'STAGE', 'WAIVER', 'NOTE'} <= kinds, kinds)
        # Retail mode: no waivers
        self.ok(self.alice.put(f"{SI}/cases/{s['id']}", json={'mode': 'RETAIL', 'reason': 'retail account'}))
        self.ok(self.bob.post(f"{SI}/cases/{s['id']}/waive", json={'gate': 'G4', 'days': 7, 'reason': 'not allowed in retail'}), 409)
        with self.connect() as db:
            actions = {r['action'] for r in db.execute("SELECT action FROM cfg_audit_log WHERE entity='si_case'").fetchall()}
        self.assertTrue({'UPDATE_STRATEGY_CASE', 'MOVE_STRATEGY_CASE', 'WAIVE_STRATEGY_GATE'} <= actions, actions)

    def test_research_robustness_regime_leaderboard(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        self.start(self.plan(a, instrument, 'EU_SI'))
        start = tt.NOW - timedelta(days=3)
        closes = [1.10 + 0.002 * ((i // 20) % 2 and 20 - i % 20 or i % 20) / 20 + 0.00002 * i for i in range(600)]
        self.bars(a['id'], closes, start)
        s, v = self.strategy()
        bt = self.ok(self.alice.post('/api/trading/backtests', json={'strategy_version_id': v['id'], 'account_id': a['id'], 'broker_symbol': 'EURUSD',
                                                                     'range_from': start.isoformat(), 'range_to': tt.NOW.isoformat(), 'quantity': '1',
                                                                     'spread_ticks': 2}), 201)
        rob = self.ok(self.alice.post(f"{SI}/research/robustness/{bt['id']}"))
        self.assertTrue(0 <= int(rob['score']) <= 100)
        self.assertTrue({'mc', 'noise', 'cost', 'sensitivity'} <= set(rob['parts']), rob['parts'])
        again = self.ok(self.alice.post(f"{SI}/research/robustness/{bt['id']}"))
        self.assertEqual(again['score'], rob['score'], 'the same inputs and seed give the same score')
        reg = self.ok(self.alice.post(f"{SI}/research/regime/{bt['id']}"))
        self.assertTrue(reg['cells'])
        self.assertEqual(sum(c['trades'] for c in reg['cells'] if '|' in c['cell']), bt['metrics']['trades'], 'each trade in exactly one regime cell')
        # G2 now has measured checks (trades, window, costs); G3 reads the robustness run
        g2 = self.ok(self.alice.post(f"{SI}/cases/{s['id']}/gates/G2"))
        names = {c['name'] for c in g2['checks']}
        self.assertTrue({'trades', 'data window (days)', 'profit after costs', 'costs modelled'} <= names, names)
        self.assertFalse(g2['passed'], '3 days of data is under the 365-day professional minimum')
        g3 = self.ok(self.alice.post(f"{SI}/cases/{s['id']}/gates/G3"))
        self.assertEqual([c['name'] for c in g3['checks'][:2]], ['robustness run of this version', 'robustness score'],
                         '1.49.0: the gate first names the run it judged (of this version), then the score')
        self.assertTrue(any(c['name'] == 'probability of overfitting' and not c['passed'] for c in g3['checks']), 'unmeasured PBO fails, with what to run')
        board = self.ok(self.alice.get(f'{SI}/research/leaderboard'))
        self.assertTrue(any(x['strategy_id'] == s['id'] for x in board['items']))
        log = self.ok(self.alice.get(f'{SI}/research/log', params={'strategy_id': s['id']}))['items']
        self.assertTrue({'BACKTEST', 'ROBUSTNESS', 'REGIME'} <= {x['kind'] for x in log}, {x['kind'] for x in log})
        # The live regime check: allowed regimes set, institutional mode refuses when the regime is unknown or outside
        self.ok(self.alice.put(f"{SI}/cases/{s['id']}", json={'allowed_regimes': ['RANGE|*'], 'mode': 'INSTITUTIONAL', 'reason': 'only ranges'}))
        with store.transaction('read') as db:
            case = dict(db.execute('SELECT * FROM si_cases WHERE strategy_id=%s', (s['id'],)).fetchone())
            dep = {'strategy_id': s['id'], 'data_connection_id': connection['id'], 'data_symbol': 'EURUSD', 'data_mapping_account': a['id'],
                   'account_id': a['id'], 'timeframe': 'M5', 'parameters': {'timeframe': 'M5'}}
            verdict = research.live_check(db, dep, case)
        self.assertEqual(verdict[0], 'REFUSE')
        self.assertTrue(verdict[1].startswith(('REGIME_NOT_ALLOWED', 'REGIME_UNKNOWN')), verdict)

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_live_monitor_traces_gate_portfolio(self, _open):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        self.start(self.plan(a, instrument, 'EU_M5'))
        strat, ver, dep = self.deploy(connection, a, instrument, sizing={'method': 'FIXED_QTY', 'quantity': '0.10'})
        self.quote(a['id'], 1.08000, 1.08010)
        self.assertEqual(self.case(strat['id'])['stage'], 'PAPER')
        # A manual signal is decided like a runtime one; its decision is traced with context
        self.ok(self.alice.post('/api/trading/signals', json={'deployment_id': dep['id'], 'side': 'BUY', 'reason': 'operator view'}), 201)
        tr = self.ok(self.alice.get(f"{SI}/traces/{dep['id']}"))
        self.assertTrue(tr['items'])
        self.assertIn(tr['items'][0]['outcome'], ('ORDERED', 'REFUSED', 'NO_CHANGE'))
        self.assertTrue(tr['answer'].startswith('Last decision'))
        ctx = self.ok(self.alice.get(f"{SI}/context/{dep['id']}"))
        self.assertEqual(ctx['symbol'], instrument['symbol'])
        self.assertIn('spread_bps', ctx)
        # The monitor: one pass measures every running deployment
        out = live.tick('test')
        self.assertEqual((out['deployments'], out['errors']), (1, []))
        lm = self.ok(self.alice.get(f'{SI}/live'))['items']
        self.assertEqual(len(lm), 1)
        self.assertTrue(0 <= lm[0]['health'] <= 100)
        self.assertIn(lm[0]['decay'], ('NO_DATA', 'OK', 'WATCH', 'DECAY'))
        self.assertEqual(self.ok(self.alice.get(f'{SI}/monitor'))['status'], 'OK')
        # Real-money activation: the case must be at PILOT/LIVE — a warning in professional mode, refused where enforced
        broker = {'mode': 'BROKER', 'strategy_id': strat['id'], 'pilot': None}
        with store.transaction('write') as db:
            self.assertIsNone(gates.live_activation_problem(db, broker))
        self.ok(self.bob.put(f'{SI}/settings', json={'values': {'enforce_live_gates': {'PROFESSIONAL': True}}, 'reason': 'enforce on this desk'}))
        with store.transaction('write') as db:
            self.assertIn('needs the case at LIVE', gates.live_activation_problem(db, broker))
            self.assertIsNone(gates.live_activation_problem(db, {**broker, 'mode': 'PAPER'}))
        st = self.ok(self.alice.get(f'{SI}/settings'))['values']
        self.assertTrue(st['enforce_live_gates']['PROFESSIONAL'])
        self.assertTrue(st['enforce_live_gates']['INSTITUTIONAL'], 'a partial save keeps the rest')
        self.ok(self.bob.put(f'{SI}/settings', json={'values': {'monitor_seconds': 1}, 'reason': 'too fast for the loop'}), 422)
        self.assertNotIn('strategy_intelligence', {p['key'] for p in self.ok(self.alice.get('/api/config/policies'))['items']})
        # Strategy portfolio: proposal → approval sets the deployment weight (audited, on the case history)
        book = self.ok(self.alice.get(f'{SI}/portfolio'))
        self.assertEqual(len(book['items']), 1)
        p = self.ok(self.alice.post(f'{SI}/portfolio/proposals', json={'method': 'EQUAL', 'reason': 'one strategy book'}), 201)
        self.assertEqual(p['weights'][0]['weight_pct'], '100.0')
        self.ok(self.bob.post(f"{SI}/portfolio/proposals/{p['id']}/decide", json={'approve': True, 'reason': 'agreed allocation'}))
        self.assertTrue(any(e['kind'] == 'PORTFOLIO' for e in self.case(strat['id'])['history']))
        # Champion / challenger: a second version challenges the running one
        v2 = self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions",
                                     json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 4, 'slow': 9}}), 201)
        ch = self.ok(self.alice.post(f'{SI}/challengers', json={'champion_deployment_id': dep['id'], 'challenger_version_id': v2['id'],
                                                               'reason': 'slower EMAs may hold trends'}), 201)
        self.ok(self.alice.post(f'{SI}/challengers', json={'champion_deployment_id': dep['id'], 'challenger_version_id': ver['id'],
                                                          'reason': 'the same version again'}), 422)
        self.assertEqual(self.ok(self.alice.get(f'{SI}/challengers'))['items'][0]['id'], ch['id'])
        self.assertEqual(self.ok(self.alice.post(f"{SI}/challengers/{ch['id']}/end", json={'outcome': 'KEEP', 'reason': 'not enough data'}))['status'], 'KEEP')
        # The assistant answers from the case without AI (none configured)
        a1 = self.ok(self.alice.post(f"{SI}/cases/{strat['id']}/assistant", json={'question': 'what next?'}))
        self.assertEqual(a1['source'], 'DETERMINISTIC')
        self.assertIn('PAPER', a1['text'])

    def test_options_structures(self):
        self.setup_accounts()
        base = {'underlying': 'NIFTY', 'forward': '24000', 'vol_pct': '15', 'strike_step': '50', 'width_steps': 4, 'wing_steps': 4,
                'expiry_days': 7, 'lots': 1, 'lot_size': '75'}
        cat = self.ok(self.alice.get(f'{SI}/options/catalogue'))['items']
        self.assertIn('IRON_CONDOR', {c['code'] for c in cat})
        ic = self.ok(self.alice.post(f'{SI}/options/preview', json={**base, 'structure': 'IRON_CONDOR'}))
        self.assertEqual(len(ic['legs']), 4)
        self.assertTrue(ic['credit'])
        self.assertIsNotNone(ic['max_loss'], 'an iron condor has a limited loss')
        self.assertLess(Decimal(ic['max_loss']), 0)
        self.assertEqual(len(ic['breakevens']), 2)
        self.assertGreater(Decimal(ic['margin']['total']), 0)
        self.assertEqual(len(ic['margin']['scenarios']), 16)
        ss = self.ok(self.alice.post(f'{SI}/options/preview', json={**base, 'structure': 'SHORT_STRADDLE'}))
        self.assertIsNone(ss['max_loss'], 'a short straddle has an unlimited loss')
        self.assertGreater(Decimal(ss['margin']['scan_risk']), Decimal(ic['margin']['scan_risk']), 'naked shorts lose more in the scenarios than a hedged condor')
        lc = self.ok(self.alice.post(f'{SI}/options/preview', json={**base, 'structure': 'LONG_CALL'}))
        self.assertIsNone(lc['max_profit'])
        self.assertEqual(Decimal(lc['max_loss']), -Decimal(lc['net_premium']).quantize(Decimal('0.01')))
        custom = self.ok(self.alice.post(f'{SI}/options/preview', json={**base, 'structure': 'CUSTOM',
                                                                         'legs': [{'kind': 'PE', 'strike': '23800', 'lots': 2, 'expiry_days': 7}]}))
        self.assertEqual(custom['legs'][0]['side'], 'BUY')
        self.ok(self.alice.post(f'{SI}/options/preview', json={**base, 'structure': 'CUSTOM', 'legs': [{'kind': 'CE', 'lots': 1}]}), 422)
