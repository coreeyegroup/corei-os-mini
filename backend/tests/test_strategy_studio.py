"""Strategy Studio (1.31.0) end to end on paper: a strategy created from guided answers or a sentence, one definition
edited with revisions (DRAFT only; the next version from an approved one), the views it can be shown in, rules converted
to a calculation graph, higher-timeframe confirmation without look-ahead, an ensemble of approved versions, research as
one job record (backtest, funnel, other markets, index of older runs, trial count), the gate that sees an untested edit,
a preview with every condition's value and the nearest miss, go-live through the one run service, the decision
pipeline per run, overrides that expire, desks as groups of runs, the trace with steps and condition values, and
options structures on paper (hedges first, an UNKNOWN leg halts and is never re-sent, Greeks limits)."""
from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.intel import engine  # noqa: E402
from corei_os_mini.studio import service  # noqa: E402
from corei_os_mini.trading import algorithms  # noqa: E402

UTC = timezone.utc
ST = '/api/studio'


def _bars(closes, start, minutes=5):
    return [{'bar_time': start + timedelta(minutes=minutes * i), 'open': c, 'high': c + 0.0003, 'low': c - 0.0003, 'close': c, 'volume': 10, 'ticks': 10}
            for i, c in enumerate(closes)]


class StrategyStudio(tt.Trading):
    test_strategy_and_first_draft_are_created_together = None
    test_workspace_scan_is_scoped_and_read_only = None
    test_paper_trade_end_to_end = None
    test_tickets_limits_and_unknown = None
    test_broker_mode_refused_and_loss_limit_stops = None
    test_backtest_no_look_ahead = None

    def studio(self, code='STU_TREND', **kw):
        body = {'code': code, 'name': 'Studio trend', 'source': 'GUIDED',
                'guided': {'idea': 'TREND_FOLLOW', 'timeframe': 'M5', 'stop_atr': '2', 'target_r': '3'}, 'hypothesis': 'EUR trends in London'} | kw
        out = self.ok(self.alice.post(f'{ST}/strategies', json=body), 201)
        return out['strategy'], out['version_id']

    def detail(self, vid):
        return self.ok(self.alice.get(f'{ST}/versions/{vid}'))

    def save(self, vid, definition, note='edit in the studio', view='RULES'):
        d = self.detail(vid)
        return self.ok(self.alice.put(f'{ST}/versions/{vid}/definition', json={'definition': definition, 'view': view, 'note': note,
                                                                               'version': d['version']['version']}))

    def test_create_edit_revisions_views_and_graph(self):
        self.setup_accounts()
        s, vid = self.studio()
        d = self.detail(vid)
        self.assertTrue(d['editable'])
        self.assertEqual(d['version']['algorithm'], 'RULES')
        self.assertTrue({'GUIDED', 'RULES', 'CODE'} <= set(d['views']))
        self.assertEqual(d['protect'], {'stop_atr': '2', 'take_atr': '6'}, 'target 3 R on a 2 ATR stop = 6 ATR')
        self.assertEqual(d['case']['hypothesis'], 'EUR trends in London')
        self.assertEqual(len(d['revisions']), 1)
        h0 = d['hash']
        # Edit: higher-timeframe confirmation and a regime filter, saved as a revision; the hash changes with the logic
        definition = d['definition']
        definition['timeframes']['confirm'] = [{'timeframe': 'H1', 'field': 'close', 'op': '>', 'value': 'ema50', 'side': 'LONG'}]
        definition['context']['allowed_regimes'] = ['TREND_UP', 'TREND_DOWN']
        out = self.save(vid, definition)
        self.assertNotEqual(out['hash'], h0)
        d = self.detail(vid)
        self.assertEqual(d['version']['parameters']['confirm'][0]['timeframe'], 'H1')
        self.assertEqual(d['version']['parameters']['allowed_regimes'], ['TREND_UP', 'TREND_DOWN'])
        self.assertEqual([r['number'] for r in d['revisions']], [2, 1])
        bad = dict(definition, timeframes={'base': 'M5', 'confirm': [{'timeframe': 'M1', 'field': 'close', 'op': '>', 'value': 'ema50'}]})
        chk = self.ok(self.alice.post(f'{ST}/versions/{vid}/validate', json=bad))
        self.assertFalse(chk['valid'], 'a confirming timeframe must be higher than the strategy\'s')
        # Describe in words: a draft, nothing saved
        desc = self.ok(self.alice.post(f'{ST}/describe', json={'text': 'Buy EURUSD on 15 min when ema 20 crosses above ema 50, stop 1.5 atr, target 2r, '
                                                                      'only long, risk 1%'}))
        self.assertIn('timeframe M15', desc['understood'])
        self.assertEqual(desc['guided']['direction'], 'LONG_ONLY')
        self.assertEqual(desc['definition']['sizing'], {'method': 'RISK_PCT', 'risk_pct': '1', 'atr_multiple': '1.5'})
        s2 = self.ok(self.alice.post(f'{ST}/strategies', json={'code': 'STU_WORDS', 'name': 'From words', 'source': 'DESCRIBE', 'text': desc['reading'] +
                                                               ' ema 20 crosses above ema 50 on 15 min'}), 201)
        self.assertTrue(s2['version_id'])
        # Rules with exit rows do not become a graph latch; without them they do
        self.ok(self.alice.post(f'{ST}/versions/{vid}/to-graph', json={'code': 'STU_TREND_G', 'reason': 'try the graph view'}), 422)
        definition['logic']['parameters'] = {'long_entry': [{'field': 'ema20', 'op': '>', 'value': 'ema50'}],
                                             'short_entry': [{'field': 'ema20', 'op': '<', 'value': 'ema50'}]}
        self.save(vid, definition, 'entries only')
        g = self.ok(self.alice.post(f'{ST}/versions/{vid}/to-graph', json={'code': 'STU_TREND_G', 'reason': 'try the graph view'}), 201)
        self.assertEqual(g['graph']['code'], 'STU_TREND_G')
        # Approved versions are frozen; the next version copies the definition
        v = self.detail(vid)['version']
        self.ok(self.bob.post(f"/api/config/strategy-versions/{vid}/approve", json={'version': v['version']}))
        self.ok(self.alice.put(f'{ST}/versions/{vid}/definition', json={'definition': definition, 'version': v['version'] + 1, 'view': 'CODE'}), 422)
        nv = self.ok(self.alice.post(f'{ST}/versions/{vid}/next', json={'note': 'tighter stop'}), 201)
        nd = self.detail(nv['version']['id'])
        self.assertEqual(nd['version']['number'], 2)
        self.assertEqual(nd['definition']['plan']['stop_atr'], '2')
        self.assertEqual(nd['hash'], self.detail(vid)['hash'], 'same logic, same fingerprint')

    def test_confirmation_without_look_ahead_and_ensemble(self):
        start = datetime(2026, 11, 2, tzinfo=UTC)
        # a falling H1 trend with M5 wiggles: EMA(3/5) longs happen on M5, but the H1 close stays under its EMA50
        closes = [1.20 - 0.00004 * i + (0.0004 if (i // 6) % 2 else 0) for i in range(1500)]
        bars = _bars(closes, start)
        rows = engine.features(bars, 'M5')
        base = {'timeframe': 'M5', 'fast': 3, 'slow': 5}
        plain = algorithms.run('EMA_CROSSOVER', base, bars, rows)
        gated = algorithms.run('EMA_CROSSOVER', base | {'confirm': [{'timeframe': 'H1', 'field': 'close', 'op': '>', 'value': 'ema50', 'side': 'LONG'}]}, bars, rows)
        self.assertTrue(any(w['change'] and w['target'] == 'LONG' for w in plain))
        self.assertFalse(any(w['change'] and w['target'] == 'LONG' for w in gated[700:]), 'no long while the closed H1 bars are under their EMA50')
        self.assertTrue(any(w['change'] and w['target'] == 'SHORT' for w in gated), 'shorts are not confirmed by a LONG rule and pass')
        # point-in-time: changing a bar AFTER bar k never changes decisions up to k
        k = 900
        later = bars[:k + 1] + _bars([2.0] * 50, bars[k]['bar_time'] + timedelta(minutes=5))
        w2 = algorithms.run('EMA_CROSSOVER', base | {'confirm': [{'timeframe': 'H1', 'field': 'close', 'op': '>', 'value': 'ema50', 'side': 'LONG'}]},
                            later, engine.features(later, 'M5'))
        self.assertEqual([x['target'] for x in w2[:k + 1]], [x['target'] for x in gated[:k + 1]])
        # 1.32.0: a confirmation that is not higher than the run's timeframe holds entries (visibly) instead of failing the run
        held = algorithms.run('EMA_CROSSOVER', base | {'confirm': [{'timeframe': 'M5', 'field': 'close', 'op': '>', 'value': 'ema50'}]}, bars, rows)
        self.assertFalse(any(w['target'] in ('LONG', 'SHORT') for w in held))
        # Ensemble of approved versions (API: members pinned from their approved versions)
        self.setup_accounts()
        ids = []
        for code, params in (('ENS_A', {'timeframe': 'M5', 'fast': 3, 'slow': 5}), ('ENS_B', {'timeframe': 'M5', 'fast': 5, 'slow': 9})):
            s = self.ok(self.alice.post('/api/config/strategies', json={'code': code, 'name': code, 'first_version': {'algorithm': 'EMA_CROSSOVER', 'parameters': params}}), 201)
            ids.append(s['draft_version'])
        members = [{'strategy_version_id': ids[0]['id'], 'weight': 2}, {'strategy_version_id': ids[1]['id'], 'weight': 1}]
        ens_def = {'timeframes': {'base': 'M5'}, 'logic': {'kind': 'ENSEMBLE', 'algorithm': 'ENSEMBLE', 'parameters': {'members': members, 'threshold': 0.6}}}
        r = self.alice.post(f'{ST}/strategies', json={'code': 'ENS', 'name': 'Ensemble', 'source': 'DEFINITION', 'definition': ens_def})
        self.assertEqual(r.status_code, 409, 'members must be approved')
        for v in ids:
            self.ok(self.bob.post(f"/api/config/strategy-versions/{v['id']}/approve", json={'version': v['version']}))
        ens = self.ok(self.alice.post(f'{ST}/strategies', json={'code': 'ENS', 'name': 'Ensemble', 'source': 'DEFINITION', 'definition': ens_def}), 201)
        ev = self.detail(ens['version_id'])['version']
        self.assertEqual(ev['algorithm'], 'ENSEMBLE')
        self.assertEqual([m['algorithm'] for m in ev['parameters']['members']], ['EMA_CROSSOVER', 'EMA_CROSSOVER'])
        walk = algorithms.run('ENSEMBLE', ev['parameters'], bars, rows)
        a = algorithms.run('EMA_CROSSOVER', base, bars, rows)
        for i in range(10, len(bars)):   # weight 2 of 3 ≥ 0.6: the ensemble follows member A whenever B does not disagree enough
            if walk[i]['target'] != 'FLAT':
                self.assertEqual(walk[i]['target'], a[i]['target'])

    def test_research_jobs_funnel_preview_and_tested_logic(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        self.start(self.plan(a, instrument, 'EU_STU'))
        start = tt.NOW - timedelta(days=3)
        closes = [1.10 + 0.002 * ((i // 20) % 2 and 20 - i % 20 or i % 20) / 20 + 0.00002 * i for i in range(600)]
        self.bars(a['id'], closes, start)
        s, vid = self.studio()
        d = self.detail(vid)
        definition = d['definition']
        definition['test_settings'] |= {'account_id': a['id'], 'broker_symbol': 'EURUSD', 'range_from': start.isoformat(), 'range_to': tt.NOW.isoformat(), 'spread_ticks': 1, 'other_markets': ['GBPUSD']}
        self.save(vid, definition, 'test settings')
        job = self.ok(self.alice.post(f'{ST}/research', json={'version_id': vid, 'kind': 'BACKTEST'}), 201)
        self.assertEqual(job['status'], 'DONE', job.get('error'))
        self.assertEqual(job['logic_hash'], self.detail(vid)['hash'])
        self.assertEqual(job['source_table'], 'tr_backtests')
        self.assertTrue(self.detail(vid)['tested']['same_logic'])
        g2 = self.ok(self.alice.post(f"/api/strategy-intel/cases/{s['id']}/gates/G2"))
        self.assertTrue(next(c for c in g2['checks'] if c['name'] == 'tested logic is the current logic')['passed'])
        # Preview: every condition with its values on each bar, the same code as the runtime
        pv = self.ok(self.alice.post(f'{ST}/versions/{vid}/preview', json={'bars': 50}))
        self.assertEqual(len(pv['bars']), 50)
        cond = pv['bars'][-1]['conditions'][0]
        self.assertTrue({'group', 'rule', 'left', 'right', 'holds'} <= set(cond))
        # An edit after the backtest: the gate sees untested logic
        definition['logic']['parameters']['long_entry'][0]['value'] = 'ema200'
        self.save(vid, definition, 'slower trend')
        self.assertFalse(self.detail(vid)['tested']['same_logic'])
        g2 = self.ok(self.alice.post(f"/api/strategy-intel/cases/{s['id']}/gates/G2"))
        self.assertFalse(next(c for c in g2['checks'] if c['name'] == 'tested logic is the current logic')['passed'])
        # The funnel: ordered checks, stopping at the first failure
        fun = self.ok(self.alice.post(f'{ST}/research', json={'version_id': vid, 'kind': 'FUNNEL'}), 201)
        self.assertEqual(fun['status'], 'DONE')
        steps = fun['result']['steps']
        self.assertEqual(steps[0]['check'], 'backtest after costs')
        if fun['result']['stopped_at']:
            self.assertEqual(steps[-1]['verdict'], 'FAIL')
        # Other markets: a symbol without data is reported, not hidden
        om = self.ok(self.alice.post(f'{ST}/research', json={'version_id': vid, 'kind': 'OTHER_MARKETS'}), 201)
        self.assertTrue(any('error' in x for x in om['result']['items']))
        # One list, older runs indexed, failures counted as trials
        self.ok(self.alice.post('/api/trading/backtests', json={'strategy_version_id': vid, 'account_id': a['id'], 'broker_symbol': 'EURUSD',
                                                               'range_from': start.isoformat(), 'range_to': tt.NOW.isoformat()}), 201)
        jobs = self.ok(self.alice.get(f'{ST}/research', params={'strategy_id': s['id']}))['items']
        self.assertTrue({'BACKTEST', 'FUNNEL', 'OTHER_MARKETS', 'ROBUSTNESS'} <= {j['kind'] for j in jobs} or {'BACKTEST', 'FUNNEL', 'OTHER_MARKETS'} <= {j['kind'] for j in jobs})
        self.assertGreaterEqual(self.detail(vid)['trials']['trials'], 3)
        bad = self.ok(self.alice.post(f'{ST}/research', json={'version_id': vid, 'kind': 'OPTIMISE'}), 201)
        self.assertEqual((bad['status'], bad['verdict']), ('FAILED', 'FAIL'), 'a refused run is recorded, never hidden')

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_go_live_pipeline_overrides_groups_and_trace(self, _open):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        self.start(self.plan(a, instrument, 'EU_M5'))
        mapping = self.ok(self.alice.post('/api/config/mappings', json={'connection_id': connection['id'], 'instrument_id': instrument['id'],
                                                                       'broker_symbol': 'EURUSD', 'usage': 'BOTH'}), 201)
        s, vid = self.studio('STU_LIVE', guided={'idea': 'TREND_FOLLOW', 'timeframe': 'M5', 'stop_atr': '2', 'target_r': '2', 'quantity': '0.1'})
        v = self.detail(vid)['version']
        self.ok(self.bob.post(f'/api/config/strategy-versions/{vid}/approve', json={'version': v['version']}))
        body = {'instrument_id': instrument['id'], 'account_id': a['id'], 'data_mapping_id': mapping['id'], 'mode': 'PAPER', 'activate': True,
                'pipeline': {'regime_check': 'ADVISORY'}, 'reason': 'paper record for G4'}
        self.ok(self.alice.post(f'{ST}/versions/{vid}/go-live', json=body | {'pipeline': {'risk_sizing': 'OFF'}}), 422)
        out = self.ok(self.alice.post(f'{ST}/versions/{vid}/go-live', json=body), 201)
        dep = out['deployment']
        self.assertTrue(out['activated'])
        self.assertEqual(dep['status'], 'ACTIVE')
        self.assertEqual(dep['protect'], {'stop_atr': '2', 'take_atr': '4'})
        self.assertEqual(dep['sizing']['quantity'], '0.1')
        self.assertEqual(dep['pipeline']['regime_check'], 'ADVISORY')
        self.assertEqual(dep['pipeline']['risk_sizing'], 'ON')
        self.ok(self.alice.put(f"{ST}/deployments/{dep['id']}/pipeline", json={'pipeline': {'desk_decision': 'OFF'}, 'reason': 'no desk engine'}))
        # A decision is traced with its pipeline steps and every condition's value on the decision bar
        self.quote(a['id'], 1.08000, 1.08010)
        self.ok(self.alice.post('/api/trading/signals', json={'deployment_id': dep['id'], 'side': 'BUY', 'reason': 'operator view'}), 201)
        tr = self.ok(self.alice.get(f"/api/strategy-intel/traces/{dep['id']}"))['items'][0]
        stages = [x['stage'] for x in tr['steps']]
        self.assertEqual(stages[0], 'logic')
        self.assertIn('conditions', stages)
        # Overrides: recorded, reversible, expiring; a real-money raise by override is refused
        o = self.ok(self.alice.post(f'{ST}/overrides', json={'deployment_id': dep['id'], 'kind': 'WEIGHT', 'weight': '0.5', 'hours': 2, 'reason': 'half size today'}), 201)
        self.ok(self.alice.post(f'{ST}/overrides', json={'deployment_id': dep['id'], 'kind': 'WEIGHT', 'weight': '0.4', 'hours': 2, 'reason': 'again'}), 409)
        with store.transaction('read') as db:
            self.assertEqual(str(db.execute('SELECT weight FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['weight']).rstrip('0').rstrip('.'), '0.5')
        self.ok(self.alice.post(f"{ST}/overrides/{o['id']}/end"))
        with store.transaction('write') as db:
            self.assertEqual(float(db.execute('SELECT weight FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['weight']), float(dep['weight']))
        p = self.ok(self.alice.post(f'{ST}/overrides', json={'deployment_id': dep['id'], 'kind': 'PAUSE', 'hours': 1, 'reason': 'news hour'}), 201)
        with store.transaction('write') as db:
            db.execute("UPDATE si_overrides SET expires_at = now() - interval '1 minute' WHERE id=%s", (p['id'],))
            self.assertEqual(service.expire_due(db, 'test'), 1)
            self.assertEqual(db.execute('SELECT status FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['status'], 'PAUSED',
                             'a paused run is never resumed automatically')
        self.assertEqual({x['status'] for x in self.ok(self.alice.get(f'{ST}/overrides'))['items']}, {'ENDED', 'EXPIRED'})
        groups = self.ok(self.alice.get(f'{ST}/groups'))['items']
        self.assertTrue(any(r['id'] == dep['id'] for g in groups for r in g['runs']))
        ov = self.ok(self.alice.get(f'{ST}/overview'))
        self.assertIn('ENSEMBLE', {x['code'] for x in ov['algorithms']})

    def test_options_structures_on_paper(self):
        self.setup_accounts()
        pv = {'underlying': 'NIFTY', 'structure': 'IRON_CONDOR', 'forward': '24000', 'vol_pct': '15', 'strike_step': '50', 'width_steps': 4,
              'wing_steps': 4, 'expiry_days': 7, 'lots': 1, 'lot_size': '75'}
        self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'mode': 'LIVE', 'reason': 'live is not enabled'}), 409)
        self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv | {'structure': 'SHORT_STRADDLE'}, 'limits': {'max_abs_vega': '1'},
                                                          'reason': 'vega limit too tight'}), 409)
        run = self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'limits': {'max_abs_delta': '300'}, 'reason': 'paper condor'}), 201)
        self.assertEqual(run['status'], 'OPEN')
        fills = [e for e in run['events'] if e['event'] == 'LEG_FILLED']
        self.assertEqual([e['side'] for e in fills], ['BUY', 'BUY', 'SELL', 'SELL'], 'hedges first, then shorts')
        # An UNKNOWN leg halts the run; nothing after it is sent; it is never re-sent; a person resolves it
        h = self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'unknown_leg': 1, 'reason': 'drill an unknown leg'}), 201)
        self.assertEqual(h['status'], 'HALTED')
        self.assertEqual(sorted(x['status'] for x in h['legs']), ['FILLED', 'NOT_SENT', 'NOT_SENT', 'UNKNOWN'])
        self.ok(self.alice.post(f"{ST}/structures/{h['id']}/close", json={'reason': 'close with an unknown leg'}), 409)
        unk = next(i for i, x in enumerate(h['legs']) if x['status'] == 'UNKNOWN')
        r = self.ok(self.bob.post(f"{ST}/structures/{h['id']}/resolve", json={'leg': unk, 'outcome': 'FILLED', 'reason': 'broker order book shows it filled', 'evidence': 'BROKER_TERMINAL', 'observed': 'broker terminal checked by the operator'}))
        self.assertEqual(r['status'], 'OPEN')
        self.assertTrue(all(x['status'] == 'FILLED' for x in r['legs']))
        # Adjust: a shift within the limits; a new naked short beyond the delta limit is refused
        adj = self.ok(self.alice.post(f"{ST}/structures/{run['id']}/adjust", json={'action': 'SHIFT', 'steps': 2, 'reason': 'market moved up'}))
        self.assertEqual(sum(1 for x in adj['legs'] if x['status'] == 'FILLED'), 4)
        self.assertEqual(sum(1 for x in adj['legs'] if x['status'] == 'CLOSED'), 4)
        self.ok(self.alice.post(f"{ST}/structures/{run['id']}/adjust", json={'action': 'ADD_LEG', 'new_leg': {'kind': 'PE', 'strike': '24000', 'lots': -20,
                                                                                                             'expiry_days': 7}, 'reason': 'sell more puts'}), 409)
        listed = self.ok(self.alice.get(f'{ST}/structures'))['items']
        self.assertTrue(all('mark' in x for x in listed if x['status'] in ('OPEN', 'HALTED')))
        closed = self.ok(self.alice.post(f"{ST}/structures/{run['id']}/close", json={'reason': 'done for the week'}))
        self.assertEqual(closed['status'], 'CLOSED')
