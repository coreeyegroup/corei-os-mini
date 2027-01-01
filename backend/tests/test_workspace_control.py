"""Workspace control desks (release 0.57.0, migration 048): a shared, owner-held workspace runs Input → Processing → Output.

Evidence for: plan and checks (every problem with why and a fix); Start creates runs the desk owns and adopts existing
deployments only with confirmation (unconfirmed ones are watched, untouched); one controller per deployment across desks;
Pause / Resume / Stop act only on the desk's own runs; the stop policy cancels working orders but never an UNKNOWN one and
closes positions only when confirmed; staged changes leave the running settings alone until applied; LIVE and DEMO order
sending are read, never switched; on LIVE a second person starts; emergency stop engages scoped kill switches; private
desks are invisible to others; a saved per-user layout imports; every change is audited.
"""
from __future__ import annotations

import importlib
import importlib.util
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

te = importlib.import_module('test_execution') if importlib.util.find_spec('test_execution') else importlib.import_module('tests.test_execution')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.operator_auth import hash_password  # noqa: E402
from corei_os_mini.trading import oms  # noqa: E402

tmd = importlib.import_module('test_market_data') if importlib.util.find_spec('test_market_data') else importlib.import_module('tests.test_market_data')


class WorkspaceControl(te.Execution):
    test_sending_disabled_during_precheck = None
    test_real_orders_on_demo_every_path = None
    test_four_eyes_on_live = None
    test_risk_extras = None
    test_portfolio_extras = None
    test_optimise_walk_forward_and_drift = None

    def strategy(self, code='WS_EMA', timeframe='M5'):
        s = self.ok(self.alice.post('/api/config/strategies', json={'code': code, 'name': f'{code} test'}), 201)
        v = self.ok(self.alice.post(f"/api/config/strategies/{s['id']}/versions",
                                    json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': timeframe, 'fast': 3, 'slow': 5}}), 201)
        self.ok(self.bob.post(f"/api/config/strategy-versions/{v['id']}/approve", json={'version': v['version']}))
        return s, v

    def setup_desk(self, environment='PAPER', account_env='DEMO', name='Gold desk', client=None, **output):
        connection, a, b, ins = self.real_account(account_env)
        s, v = self.strategy()
        cfg = {'input': {'sources': [connection['id']], 'instruments': [ins['id']], 'timeframes': ['M5']},
               'processing': {'strategies': [{'strategy_id': s['id']}]},
               'output': {'environment': environment, 'accounts': [a['id']], **output}}
        desk = self.ok((client or self.alice).post('/api/trading/desks', json={'name': name, 'config': cfg}), 201)
        return desk, cfg, (connection, a, b, ins, s, v)

    def desk(self, desk_id, client=None):
        return self.ok((client or self.alice).get(f'/api/trading/desks/{desk_id}'))

    def deps(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM cfg_deployments ORDER BY created_at').fetchall()]

    def test_plan_checks_explain_and_start_creates_owned_runs(self):
        empty = self.ok(self.alice.post('/api/trading/desks/plan', json={}))
        self.assertFalse(empty['ready'])
        self.assertTrue(all(c['fix'] for c in empty['checks'] if c['status'] == 'FAIL'), 'every failed check offers a fix')
        desk, _cfg, (_c, a, _b, ins, s, v) = self.setup_desk(handoff='APPROVE')
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertTrue(plan['ready'], plan['checks'])
        self.assertEqual([r['action'] for r in plan['runs']], ['CREATE'])
        self.assertIn('Market data', {c['stage'] for c in plan['checks'] if c['status'] == 'WARN'}, 'no collection plan is a warning')
        started = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        self.assertEqual(started['state'], 'RUNNING')
        dep = self.deps()[0]
        self.assertEqual((dep['status'], dep['mode'], dep['execution']['handoff'], str(dep['strategy_version_id'])),
                         ('ACTIVE', 'PAPER', 'APPROVE', v['id']))
        detail = self.desk(desk['id'])
        self.assertEqual([(r['role'], r['status']) for r in detail['runs']], [('OWNED', 'ACTIVE')])
        with self.connect() as db:
            actions = [r['action'] for r in db.execute("SELECT action FROM cfg_audit_log WHERE entity IN ('workspace','deployment') ORDER BY id").fetchall()]
        self.assertEqual(actions, ['CREATE', 'PROPOSE', 'ACTIVATE', 'START'])
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': started['version']}), 409)

    def test_library_strategy_maps_onto_a_desk(self):
        """0.71.2: a strategy-library signal becomes a desk strategy through the desk's endpoint: created once with a draft
        version (audited), reused next time, refused with the reason when it cannot run, and held by the plan until approved."""
        made = self.ok(self.alice.post('/api/trading/desks/library-strategy', json={'kind': 'SUPERTREND', 'timeframe': 'M5'}))
        self.assertEqual((made['code'], made['created']), ('LIB_SUPERTREND_M5', True))
        again = self.ok(self.alice.post('/api/trading/desks/library-strategy', json={'kind': 'SUPERTREND', 'timeframe': 'M5'}))
        self.assertEqual((again['id'], again['created']), (made['id'], False), 'reused, not duplicated')
        vers = self.ok(self.alice.get(f"/api/config/strategies/{made['id']}/versions"))['items']
        self.assertEqual([(v['state'], v['algorithm'], v['parameters']['components'][0]['kind']) for v in vers], [('DRAFT', 'SIGNAL_BLEND', 'SUPERTREND')])
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM cfg_audit_log WHERE entity IN ('strategy','strategy version') AND reason LIKE '%%strategy library%%'").fetchone()['n'], 2)
        for kind, tf, why in (('CHOPPINESS', 'M5', 'FILTER'), ('PUT_CALL_RATIO', 'M5', 'options'), ('OPENING_RANGE_BREAKOUT', 'D1', 'no value on D1')):
            r = self.alice.post('/api/trading/desks/library-strategy', json={'kind': kind, 'timeframe': tf})
            self.assertEqual(r.status_code, 422, kind); self.assertIn(why, r.text)
        connection, a, _b, ins = self.real_account('DEMO')
        cfg = {'input': {'sources': [connection['id']], 'instruments': [ins['id']], 'timeframes': ['M5']},
               'processing': {'strategies': [{'strategy_id': made['id']}]}, 'output': {'environment': 'PAPER', 'accounts': [a['id']]}}
        plan = self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))
        held = next(c for c in plan['checks'] if c['stage'] == 'Processing')
        self.assertEqual(held['status'], 'FAIL'); self.assertIn('LIB_SUPERTREND_M5: no approved version', held['detail'])
        v = vers[0]
        self.ok(self.bob.post(f"/api/config/strategy-versions/{v['id']}/approve", json={'version': v['version']}))
        plan = self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))
        self.assertEqual([r['strategy_code'] for r in plan['runs']], ['LIB_SUPERTREND_M5'], 'once approved it runs on the desk')

    def test_shadow_draft_then_promote_from_the_desk(self):
        """0.72.0: a draft runs on an Observe desk as a shadow — its decisions are recorded and never ordered, even if its
        hand-off is switched to automatic — and is left out of Paper until approved. The desk pipeline backtests it on the
        desk's collected bars and approves it under the Strategies rules (roles, evidence or an exception, audit)."""
        from datetime import timedelta
        from corei_os_mini.trading import signals as sg
        from corei_os_mini.trading.common import deployments
        tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
        connection, a, _b, ins = self.real_account('DEMO')
        self.start(self.plan(a, ins, 'EU_SHADOW'))
        self.bars(a['id'], tt.series(60, False), tt.NOW - timedelta(minutes=5 * 60))
        s = self.ok(self.alice.post('/api/config/strategies', json={'code': 'WS_DRAFT', 'name': 'draft'}), 201)
        v = self.ok(self.alice.post(f"/api/config/strategies/{s['id']}/versions",
                                    json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 5}}), 201)
        cfg = {'input': {'sources': [connection['id']], 'instruments': [ins['id']], 'timeframes': ['M5']},
               'processing': {'strategies': [{'strategy_id': s['id']}]}, 'output': {'environment': 'PAPER', 'accounts': [a['id']]}}
        paper = self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))
        self.assertFalse(paper['ready'], 'a draft never runs on Paper')
        self.assertIn('Observe can run its draft as a shadow', next(c for c in paper['checks'] if c['stage'] == 'Processing')['detail'])
        cfg['output'] = {'environment': 'OBSERVE', 'accounts': [a['id']], 'handoff': 'AUTO'}
        desk = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Shadow desk', 'config': cfg}), 201)
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertTrue(plan['ready'], plan['checks'])
        self.assertEqual([(r['action'], r['version_state']) for r in plan['runs']], [('CREATE', 'DRAFT')])
        self.assertIn('1 shadow', next(c for c in plan['checks'] if c['stage'] == 'Processing')['title'])
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        dep = self.deps()[0]
        self.assertEqual((dep['status'], str(dep['strategy_version_id']), dep['execution']['handoff']), ('ACTIVE', v['id'], 'SIGNAL_ONLY'))
        # Second barrier: a draft records only, even when its hand-off is switched to automatic behind the desk's back.
        with self.connect() as db:
            db.execute("""UPDATE cfg_deployments SET execution = execution || '{"handoff": "AUTO"}'::jsonb WHERE id=%s""", (dep['id'],))
        with store.transaction('write') as db:
            d = deployments(db, None, dep['id'])[0]
            sig = sg.create(db, d, side='BUY', strength=80, bar_time=tt.NOW, timeframe='M5', features={'atr14': 0.002},
                            explanation=['shadow buy'], source='RUNTIME', actor='runtime', price=None)
            r = sg.process(db, sig, d, tt.NOW)
        self.assertEqual(r['state'], 'RECORDED', r)
        self.assertIn('SHADOW', r['intent']['reasons'][0])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM oms_orders').fetchone()['n'], 0, 'a draft never orders')
        blockers = next(x for x in self.ok(self.alice.get('/api/config/deployments'))['items'] if x['id'] == str(dep['id']))['blockers']
        self.assertIn('VERSION_NOT_APPROVED', blockers, 'outside a shadow, a draft is held again')

        # The pipeline: stage and next step, then a backtest on the desk's bars, then approval.
        self.ok(self.alice.put('/api/trading/governance/strategy_evidence',
                               json={'profile': 'PROFESSIONAL', 'overrides': {}, 'reason': 'evidence gate on'}))
        pipe = self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/pipeline"))
        item = pipe['items'][0]
        self.assertEqual((item['code'], item['state'], item['next'], item['backtest']), ('WS_DRAFT', 'DRAFT', 'BACKTEST', None))
        self.assertEqual(pipe['source'], {'account_id': a['id'], 'broker_symbol': 'EURUSD'})
        # 1.49.0 (Part 3C): the desk carries the same readiness answer as the Strategy book, word for word
        book = self.ok(self.alice.get(f"/api/strategy-intel/readiness/{s['id']}"))
        self.assertEqual((item['readiness']['state'], item['readiness']['label'], item['readiness']['next_step']),
                         (book['state'], book['label'], book['next_step']))
        with self.connect() as db:
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                       "VALUES (%s,'dan','Dan',%s,ARRAY['TRADING_OPS'],false)", (uuid4(), hash_password(tmd.PASSWORD)))
        dan = self.sign_in('dan')
        body = {'strategy_id': s['id'], 'step': 'BACKTEST', 'days': 3650, 'spread_ticks': 2}
        item = self.ok(dan.post(f"/api/trading/desks/{desk['id']}/promote", json=body))
        self.assertIsNotNone(item['backtest'], 'the backtest is evidence of this exact version')
        self.assertEqual(item['next'], 'BACKTEST', 'too short a test: still unmet')
        self.assertTrue(any(u.startswith('trades') for u in item['unmet']), item['unmet'])
        approve = {'strategy_id': s['id'], 'step': 'APPROVE', 'version': item['version']}
        self.assertEqual(dan.post(f"/api/trading/desks/{desk['id']}/promote", json=approve).status_code, 403, 'approval needs a Risk approver')
        refused = self.bob.post(f"/api/trading/desks/{desk['id']}/promote", json=approve)
        self.assertEqual(refused.status_code, 422); self.assertIn('evidence', refused.text)
        other = self.ok(self.alice.post('/api/config/strategies', json={'code': 'WS_ELSEWHERE', 'name': 'x'}), 201)
        self.assertEqual(self.bob.post(f"/api/trading/desks/{desk['id']}/promote", json={**approve, 'strategy_id': other['id']}).status_code, 404)
        item = self.ok(self.bob.post(f"/api/trading/desks/{desk['id']}/promote", json={**approve, 'exception': 'shadow reviewed; paper next'}))
        self.assertEqual((item['state'], item['next']), ('APPROVED', 'PAPER_RECORD'))
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT reason FROM cfg_audit_log WHERE action='APPROVE' AND entity='strategy version'").fetchone()['reason'],
                             'Approved by exception: shadow reviewed; paper next')
        cfg['output']['environment'] = 'PAPER'
        self.assertEqual([r['version_state'] for r in self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))['runs']], ['APPROVED'],
                         'once approved it runs on Paper')

    def test_readiness_names_scoped_kill_switches_limits_and_alerts(self):
        """0.72.0: the desk's readiness strip names a kill switch on its account, accounts no limit covers, and a missing
        alert channel — read-only warnings with the screen that fixes each."""
        desk, cfg, (_c, a, _b, _ins, _s, _v) = self.setup_desk('PAPER')
        self.ok(self.alice.post('/api/trading/risk/kill-switches', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'desk check'}), 201)
        titles = {c['title']: c for c in self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))['checks']}
        self.assertIn('desk check', titles['1 kill switch(es) hold orders here']['detail'])
        self.assertEqual(titles['Accounts without a risk limit']['view'], 'Risk')
        self.assertEqual(titles['No alert channel']['status'], 'WARN')
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_ORDER_QTY', 'value': '5',
                                                                  'reason': 'cap the desk'}), 201)
        cfg['output']['environment'] = 'OBSERVE'
        titles = {c['title'] for c in self.ok(self.alice.post('/api/trading/desks/plan', json={**cfg, 'output': {**cfg['output'], 'environment': 'PAPER'}}))['checks']}
        self.assertNotIn('Accounts without a risk limit', titles)
        observe = {c['title'] for c in self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))['checks']}
        self.assertFalse(observe & {'1 kill switch(es) hold orders here', 'No alert channel'}, 'Observe orders nothing: no order warnings')

    def test_ideas_board_and_selection_reach_the_runs(self):
        """0.73.0: the desk's ideas board shows, per instrument, trend strength per timeframe and each strategy's plan; the
        desk's selection policy is copied onto every run it starts."""
        from datetime import timedelta
        tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
        connection, a, _b, ins = self.real_account('DEMO')
        self.start(self.plan(a, ins, 'EU_IDEAS'))
        self.bars(a['id'], tt.series(79, True), tt.NOW - timedelta(minutes=5 * 79))
        s, _v = self.strategy('WS_IDEA')
        sel = {'enabled': True, 'min_strength': 10, 'stop': 'STRUCTURE', 'target_r': '2.5', 'entry': 'PULLBACK'}
        cfg = {'input': {'sources': [connection['id']], 'instruments': [ins['id']], 'timeframes': ['M5']},
               'processing': {'strategies': [{'strategy_id': s['id']}], 'selection': sel},
               'output': {'environment': 'PAPER', 'accounts': [a['id']]}}
        desk = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Ideas desk', 'config': cfg}), 201)
        board = self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/ideas"))
        inst = board['instruments'][0]
        self.assertEqual(inst['symbol'], 'EURUSD')
        self.assertEqual(inst['mtf']['base'], 'M5'); self.assertEqual(inst['mtf']['now'][0]['timeframe'], 'M5')
        row = inst['strategies'][0]
        self.assertEqual((row['code'], row['position']), ('WS_IDEA', 'LONG'), row)
        self.assertEqual((row['idea']['entry_type'], row['idea']['rr']), ('PULLBACK', '2.50'))
        self.assertIn(row['idea']['stop_source'], ('STRUCTURE', 'ATR'))
        self.assertIsInstance(row['held'], list)
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        self.assertEqual({k: self.deps()[0]['selection'][k] for k in sel}, sel)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM oms_orders').fetchone()['n'], 0, 'the board orders nothing')

    def test_several_environments_each_account_runs_in_its_own(self):
        """0.80.0: a desk may choose several environments; each account runs in the highest chosen one it can (its own
        DEMO / LIVE, else Paper, else Observe), and the plan says which."""
        desk, cfg, (_c, a, _b, _ins, _s, _v) = self.setup_desk('PAPER')
        def plan(envs):
            return self.ok(self.alice.post('/api/trading/desks/plan', json={**cfg, 'output': {**cfg['output'], 'environments': envs}}))
        p = plan(['PAPER', 'DEMO'])
        self.assertEqual((p['environment'], p['environments'], p['runs'][0]['environment'], p['runs'][0]['mode']), ('DEMO', ['PAPER', 'DEMO'], 'DEMO', 'BROKER'))
        self.assertIn('DEMO order sending is off', {c['title'] for c in p['checks'] if c['status'] == 'FAIL'}, 'read, never switched')
        p = plan(['OBSERVE', 'LIVE'])   # a DEMO account with LIVE chosen: not LIVE, it falls back to Observe
        self.assertEqual((p['environment'], p['runs'][0]['environment']), ('LIVE', 'OBSERVE'))
        self.ok(self.alice.post('/api/trading/desks/plan', json={**cfg, 'output': {**cfg['output'], 'environments': ['PAPER', 'PAPER']}}), 422)
        self.assertEqual(self.desk(desk['id'])['config']['output']['environments'], ['PAPER'], 'older settings read as one environment')
        upd = self.ok(self.alice.put(f"/api/trading/desks/{desk['id']}", json={'version': desk['version'], 'name': desk['name'],
                                                                             'config': {**cfg, 'output': {**cfg['output'], 'environments': ['OBSERVE', 'PAPER'], 'handoff': 'AUTO'}}}))
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': upd['version']}))
        dep = self.deps()[0]
        self.assertEqual((dep['mode'], dep['execution']['handoff']), ('PAPER', 'AUTO'), 'Paper beats Observe for an account that can do both')

    def test_confirmation_timeframes_reach_each_run(self):
        """0.80.0: per strategy, the timeframes that must agree; its own timeframe is dropped (it adds nothing)."""
        desk, cfg, (_c, _a, _b, _ins, s, _v) = self.setup_desk('PAPER')
        cfg['processing']['strategies'] = [{'strategy_id': s['id'], 'confirm': ['M5', 'H1', 'D1']}]
        p = self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))
        self.assertEqual(p['runs'][0]['confirm'], ['H1', 'D1'])
        self.assertTrue(any('confirmed on H1, D1' in c['detail'] for c in p['checks']), p['checks'])
        self.ok(self.alice.post('/api/trading/desks/plan', json={**cfg, 'processing': {'strategies': [{'strategy_id': s['id'], 'confirm': ['H1', 'H1']}]}}), 422)
        upd = self.ok(self.alice.put(f"/api/trading/desks/{desk['id']}", json={'version': desk['version'], 'name': desk['name'], 'config': cfg}))
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': upd['version']}))
        self.assertEqual(self.deps()[0]['selection']['confirm'], ['H1', 'D1'])

    def test_mixed_resume_reports_and_retries_only_the_held_live_run(self):
        conn, demo, live, ins = self.real_account('DEMO')
        live_conn = self.ok(self.alice.post('/api/config/connections', json={
            'provider_id': conn['provider_id'], 'code': 'VTM_LIVE', 'name': 'Live execution', 'platform': 'MT5',
            'environment': 'LIVE', 'purpose': 'BOTH',
            'settings': {'server_name': 'VTMarkets-Live', 'access_points': [{'name': 'Live', 'host': '198.51.100.11', 'port': 443}]}}), 201)
        self.ok(self.alice.post('/api/config/mappings', json={'connection_id': live_conn['id'], 'instrument_id': ins['id'],
                                                              'broker_symbol': 'EURUSD', 'usage': 'BOTH'}), 201)
        with self.connect() as db:
            db.execute('UPDATE cfg_accounts SET connection_id=%s WHERE id=%s', (live_conn['id'], live['id']))
        paper = self.ok(self.alice.post('/api/trading/paper-accounts', json={
            'code': 'PAPER_MIXED', 'name': 'Paper mixed', 'currency': 'USD', 'amount': '50000', 'reason': 'Mixed desk fixture'}), 201)
        strategy, _ = self.strategy()
        cfg = {'input': {'sources': [conn['id']], 'instruments': [ins['id']]},
               'processing': {'strategies': [{'strategy_id': strategy['id']}]},
               'output': {'environments': ['PAPER', 'DEMO', 'LIVE'], 'accounts': [paper['id'], demo['id'], live['id']]}}
        desk = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Mixed desk', 'config': cfg}), 201)
        path = f"/api/trading/desks/{desk['id']}"
        self.live_ready(live)
        self.sending('DEMO')
        self.sending('LIVE')
        started = self.ok(self.bob.post(path + '/start', json={'version': desk['version']}))
        paused = self.ok(self.alice.post(path + '/pause', json={'version': started['version'], 'reason': 'Exercise mixed scope'}))
        partial = self.ok(self.alice.post(path + '/resume', json={'version': paused['version'], 'reason': 'Resume non-LIVE runs'}))
        self.assertEqual((partial['run_state'], partial['summary']['active']), ('PARTIAL', 2))
        self.assertEqual([h['environment'] for h in partial['result']['held']], ['LIVE'])
        self.assertIn('different Risk approver', partial['result']['held'][0]['fix'])
        runs = {r['environment']: r for r in self.desk(desk['id'])['runs']}
        self.assertEqual({env: (r['mode'], r['status']) for env, r in runs.items()},
                         {'LIVE': ('BROKER', 'PAUSED'), 'DEMO': ('BROKER', 'ACTIVE'), 'PAPER': ('PAPER', 'ACTIVE')})
        self.assertEqual(runs['LIVE']['activation_hold']['why'], partial['result']['held'][0]['why'])
        self.sending('LIVE', False)
        held = self.ok(self.bob.post(path + '/resume', json={'version': partial['version'], 'reason': 'Retry with switch off'}))
        self.assertIn('order sending is off', held['result']['held'][0]['why'])
        self.sending('LIVE')
        resumed = self.ok(self.bob.post(path + '/resume', json={'version': held['version'], 'reason': 'Approve LIVE retry'}))
        self.assertEqual((resumed['run_state'], resumed['summary']['active']), ('RUNNING', 3))
        self.assertEqual(resumed['result']['activated'], [runs['LIVE']['deployment_id']])

    def test_timeframe_copy_runs_independently_under_the_same_account_cap(self):
        desk, cfg, (_c, account, _b, instrument, strategy, version) = self.setup_desk()
        with self.connect() as db:
            db.execute("UPDATE cfg_strategies SET applies_to=ARRAY['EURUSD'] WHERE id=%s", (strategy['id'],))
        copied = self.ok(self.alice.post('/api/trading/strategies/clone-timeframe', json={
            'version_id': version['id'], 'timeframe': 'H1'}), 201)
        new = copied['version']
        self.assertEqual(copied['strategy']['applies_to'], ['EURUSD'])
        self.assertEqual((new['state'], new['parameters']['timeframe']), ('DRAFT', 'H1'))
        self.assertNotEqual(new['id'], version['id'])
        self.ok(self.bob.post(f"/api/config/strategy-versions/{new['id']}/approve", json={'version': new['version']}))
        cfg['input']['timeframes'].append('H1')
        cfg['processing']['strategies'].append({'strategy_id': copied['strategy']['id']})
        path = f"/api/trading/desks/{desk['id']}"
        updated = self.ok(self.alice.put(path, json={'name': desk['name'], 'config': cfg, 'version': desk['version']}))
        self.ok(self.alice.post(path + '/start', json={'version': updated['version']}))
        runs = self.desk(desk['id'])['runs']
        self.assertEqual({(r['timeframe'], r['status']) for r in runs}, {('M5', 'ACTIVE'), ('H1', 'ACTIVE')})
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': account['id'],
            'kind': 'MAX_POSITION_QTY', 'value': '0.10', 'reason': 'Combined timeframe exposure'}), 201)
        first, second = self.deps()
        one = self.place(account, instrument, 'parallel-tf-1', qty='0.06', mode='PAPER', deployment=first)
        two = self.place(account, instrument, 'parallel-tf-2', qty='0.06', mode='PAPER', deployment=second)
        self.assertEqual((one['state'], two['state']), ('FILLED', 'REJECTED'))
        self.assertTrue(any(r.startswith('MAX_POSITION_QTY:') for r in two['reasons']))

    def test_legacy_observe_link_resumes_in_observe_with_live_selected(self):
        desk, _cfg, _ = self.setup_desk('OBSERVE', environments=['OBSERVE', 'LIVE'])
        path = f"/api/trading/desks/{desk['id']}"
        started = self.ok(self.alice.post(path + '/start', json={'version': desk['version']}))
        with self.connect() as db:
            db.execute('UPDATE ws_runs SET run_environment=NULL WHERE workspace_id=%s', (desk['id'],))
        paused = self.ok(self.alice.post(path + '/pause', json={'version': started['version'], 'reason': 'Legacy mixed desk'}))
        resumed = self.ok(self.alice.post(path + '/resume', json={'version': paused['version'], 'reason': 'Restore observe run'}))
        self.assertEqual((resumed['run_state'], resumed['summary']['active']), ('RUNNING', 1))
        run, = self.desk(desk['id'])['runs']
        self.assertEqual((run['environment'], run['mode'], run['handoff']), ('OBSERVE', 'PAPER', 'SIGNAL_ONLY'))

    def test_decision_engine_route_ai_and_append_only_log(self):
        """0.82.0: the engine route and AI role reach each run; an AI role that would hold everything without a configured
        analyst fails the plan; the gate holds an engine-routed entry the engine disagrees with, and records it append-only."""
        from unittest import mock
        from corei_os_mini.trading import decision as dec
        desk, cfg, (_c, _a, _b, ins, _s, _v) = self.setup_desk('PAPER')
        cfg['processing']['decision'] = {'route': 'ENGINE_CONFIRM', 'engine': {'timeframe': 'M5', 'min_score': 25}, 'ai': {'role': 'CONFIRM'}}
        with mock.patch.dict('os.environ', {'COREI_AI_PROVIDER': '', 'COREI_AI_KEY': '', 'COREI_AI_KEY_FILE': ''}):
            p = self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))
            self.assertIn('AI analyst is not configured on the server', {c['title'] for c in p['checks'] if c['status'] == 'FAIL'})
            self.assertFalse(self.ok(self.alice.get('/api/trading/decision/ai-status'))['configured'])
        cfg['processing']['decision']['ai'] = {'role': 'OFF'}
        p = self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))
        self.assertTrue(any(c['title'].startswith('Decision · engine confirm') for c in p['checks']), p['checks'])
        bad = {**cfg, 'processing': {**cfg['processing'], 'decision': {'route': 'ENGINE_CONFIRM', 'engine': {'method': 'FORMULA', 'formula': 'nope +'}}}}
        self.assertIn('Decision engine formula is invalid', {c['title'] for c in self.ok(self.alice.post('/api/trading/desks/plan', json=bad))['checks']})
        upd = self.ok(self.alice.put(f"/api/trading/desks/{desk['id']}", json={'version': desk['version'], 'name': desk['name'], 'config': cfg}))
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': upd['version']}))
        dep = self.deps()[0]
        self.assertEqual(dep['selection']['decision']['route'], 'ENGINE_CONFIRM')
        board = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/decide", json={}))
        self.assertEqual((board['route'], len(board['rows'])), ('ENGINE_CONFIRM', 1))
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/decide", json={}))   # the same bars again: logged once
        evaluated = 1 if board['rows'][0].get('engine') else 0
        ev = {'symbol': 'XAUUSD', 'timeframe': 'M5', 'bar_time': None, 'decision': 'SELL', 'score': -40.0, 'agreement': 70, 'holds': [],
              'groups': {}, 'method': 'WEIGHTED', 'input_fingerprint': 'f'}
        with self.connect() as db, mock.patch.object(dec.ei, 'evaluate', lambda *a, **k: ev):
            held = dec.gate(db, {'id': str(uuid4()), 'side': 'BUY'}, {**dep, 'instrument_symbol': 'XAUUSD'}, (str(_a['id']), 'XAUUSD'), dep['selection']['decision'])
            self.assertTrue(held and held[0].startswith('ENGINE: SELL'), held)
            row = db.execute('SELECT * FROM tr_decisions ORDER BY created_at DESC LIMIT 1').fetchone()
            self.assertEqual((row['outcome'], str(row['desk_id']), row['side']), ('HOLD', desk['id'], 'BUY'))
            self.assertEqual(dec.gate(db, {'id': str(uuid4()), 'side': 'SELL'}, dep, (str(_a['id']), 'XAUUSD'), dep['selection']['decision']), [])
            db.commit()
        with self.connect() as db:
            with self.assertRaises(Exception):
                db.execute("UPDATE tr_decisions SET outcome='PASS'")
        log = self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/decisions"))['items']
        self.assertEqual([r['outcome'] for r in log if r['outcome'] != 'INFO'], ['PASS', 'HOLD'])
        self.assertEqual(len([r for r in log if r['outcome'] == 'INFO']), evaluated)   # 0.86.0: board evaluations are in the log

    def test_board_evaluations_are_logged_once_per_inputs(self):
        """0.86.0: every Decision board evaluation is in the desk's decision log (INFO), once per instrument and inputs."""
        from unittest import mock
        from corei_os_mini.trading import decision as dec
        desk, cfg, (_c, a, _b, ins, _s, _v) = self.setup_desk('PAPER')
        with self.connect() as db:
            db.execute("""INSERT INTO md_collection_plans(id, code, account_id, broker_symbol, instrument_id, purpose, created_by, updated_by)
                          VALUES (gen_random_uuid(), 'BOARD_EUR', %s, 'EURUSD', %s, 'RESEARCH', 'a', 'a')""", (a['id'], ins['id']))
            db.commit()
        ev = {'symbol': 'XAUUSD', 'timeframe': 'H1', 'bar_time': None, 'decision': 'SELL', 'score': -91.0, 'agreement': 100, 'holds': ['x'],
              'groups': {'mi': -91}, 'components': [], 'market': {}, 'plan': None, 'close': '1', 'method': 'WEIGHTED', 'program': None, 'notes': [],
              'input_fingerprint': 'fp-1', 'calibration': {'now': None}, 'levels': []}
        url = f"/api/trading/desks/{desk['id']}/decide"
        with mock.patch.object(dec.ei, 'evaluate', lambda *x, **k: ev):
            rows = self.ok(self.alice.post(url, json={}))['rows']
            self.assertEqual(rows[0]['engine']['decision'], 'SELL', rows)
            self.ok(self.alice.post(url, json={}))
            log = self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/decisions"))['items']
            self.assertEqual([(r['outcome'], r['engine']['decision'], r['reasons']) for r in log], [('INFO', 'SELL', ['x'])])
            ev['input_fingerprint'] = 'fp-2'   # new bars: logged again
            self.ok(self.alice.post(url, json={}))
        self.assertEqual(len(self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/decisions"))['items']), 2)

    def test_engine_signals_become_a_governed_strategy(self):
        """0.82.0: the engine's signal blend becomes a draft SIGNAL_BLEND strategy (reused when identical), audited."""
        body = {'name': 'Gold engine', 'timeframe': 'M5', 'components': [{'kind': 'SUPERTREND', 'weight': 2}, {'kind': 'EMA_TREND', 'weight': 1}], 'entry': 35}
        made = self.ok(self.alice.post('/api/trading/desks/engine-strategy', json=body))
        self.assertTrue(made['code'].startswith('ENG_') and made['code'].endswith('_M5') and made['created'])
        self.assertEqual(self.ok(self.alice.post('/api/trading/desks/engine-strategy', json=body))['id'], made['id'])
        vers = self.ok(self.alice.get(f"/api/config/strategies/{made['id']}/versions"))['items']
        self.assertEqual([(v['state'], v['algorithm'], len(v['parameters']['components'])) for v in vers], [('DRAFT', 'SIGNAL_BLEND', 2)])

    def test_end_to_end_flow_of_a_desk(self):
        """0.83.0: one read model across every stage for the desk's instruments, accounts and runs; scoped to the desk."""
        desk, cfg, (_c, _a, _b, ins, _s, _v) = self.setup_desk('PAPER')
        upd = self.ok(self.alice.put(f"/api/trading/desks/{desk['id']}", json={'version': desk['version'], 'name': desk['name'], 'config': cfg}))
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': upd['version']}))
        f = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/flow", json={}))
        self.assertEqual([s['key'] for s in f['stages']], ['md', 'mi', 'si', 'st', 'dec', 'risk', 'ex', 'pt'])
        self.assertEqual(len(f['rows']), 1)
        r = f['rows'][0]
        self.assertEqual(r['instrument_id'], ins['id'])
        self.assertTrue({'md', 'mi', 'si', 'st', 'decision', 'risk', 'orders', 'post'} <= set(r))
        self.assertEqual(r['st']['runs'], 1)
        self.assertTrue(all(s['status'] in ('ok', 'warn', 'fail', 'idle') for s in f['stages']))
        with self.connect() as db:
            db.execute("INSERT INTO risk_kill_switches(id, scope, target_id, reason, engaged_by) VALUES (%s,'INSTRUMENT',%s,'test halt','alice')", (uuid4(), ins['id']))
            db.commit()
        risk = next(s for s in self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/flow", json={}))['stages'] if s['key'] == 'risk')
        self.assertEqual((risk['status'], len(risk['kill_switches'])), ('fail', 1))
        # 0.87.0 live: the engine now per instrument (or why not), and the same flow pushed as server-sent events
        lv = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/flow", json={'live': True}))
        self.assertIn('engine_now', lv['rows'][0])
        now = lv['rows'][0]['engine_now']
        self.assertTrue('error' in now or {'confirmed', 'provisional'} <= set(now), now)
        with self.alice.stream('POST', f"/api/trading/desks/{desk['id']}/flow/stream?every=1&events_max=2", json={}) as st:
            self.assertEqual(st.status_code, 200)
            self.assertTrue(st.headers['content-type'].startswith('text/event-stream'))
            lines = list(st.iter_lines())
            first = next(l for l in lines if l.startswith('data: '))
            self.assertEqual(sum(1 for l in lines if l.startswith('data: ')), 3, 'two pushes, then the end event')
        import json as _json
        self.assertEqual([x['key'] for x in _json.loads(first[6:])['stages']], ['md', 'mi', 'si', 'st', 'dec', 'risk', 'ex', 'pt'])
        self.ok(self.alice.post(f"/api/trading/desks/{uuid4()}/flow/stream", json={}), 404)

    def test_instrument_pinned_to_one_source(self):
        """0.82.0: a pinned instrument takes its prices only from its pinned connection (no fall-back)."""
        desk, cfg, (c, _a, _b, ins, _s, _v) = self.setup_desk('PAPER')
        p = self.ok(self.alice.post('/api/trading/desks/plan', json={**cfg, 'input': {**cfg['input'], 'pins': {ins['id']: c['id']}}}))
        self.assertTrue(any(x['title'] == '1 instrument(s) pinned to a source' for x in p['checks']), p['checks'])
        self.assertTrue(p['feeds'][ins['id']]['pinned'])
        cat = self.ok(self.alice.get('/api/trading/desks/catalogue'))
        self.assertIn(c['id'], cat['feeds'][ins['id']])
        other, *_ = self.real_account('DEMO') if False else (None,)
        with self.connect() as db:
            other = db.execute("SELECT id FROM cfg_connections WHERE id <> %s LIMIT 1", (c['id'],)).fetchone()
        if other:
            p = self.ok(self.alice.post('/api/trading/desks/plan', json={**cfg, 'input': {**cfg['input'], 'pins': {ins['id']: str(other['id'])}}}))
            self.assertNotIn(ins['id'], p['feeds'], 'no fall-back to the other sources')

    def test_observe_records_signals_only(self):
        desk, _cfg, _ = self.setup_desk('OBSERVE', handoff='AUTO')
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        self.assertEqual(self.deps()[0]['execution']['handoff'], 'SIGNAL_ONLY', 'Observe never orders, whatever the hand-off')

    def test_one_controller_per_run_and_adoption_needs_confirmation(self):
        desk, cfg, (connection, a, _b, ins, s, _v) = self.setup_desk()
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        second = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Second', 'config': cfg}), 201)
        plan = self.ok(self.alice.post(f"/api/trading/desks/{second['id']}/validate"))
        self.assertEqual([(r['action'], r['controlled_by']) for r in plan['runs']], [('WATCH', 'Gold desk')])
        self.assertFalse(plan['ready'], 'nothing to run: the only run is controlled elsewhere')
        with self.connect() as db:
            with self.assertRaises(Exception):
                db.execute("INSERT INTO ws_runs(workspace_id, deployment_id, role, added_by) VALUES (%s,%s,'ADOPTED','x')",
                           (UUID(second['id']), self.deps()[0]['id']))
        # An existing deployment outside any desk: watched unless adoption is confirmed.
        s2, _ = self.strategy('WS_OTHER')
        self.deploy_existing_for(s2, a, ins)
        cfg2 = {**cfg, 'processing': {'strategies': [{'strategy_id': s2['id']}]}}
        third = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Third', 'config': cfg2}), 201)
        plan = self.ok(self.alice.post(f"/api/trading/desks/{third['id']}/validate"))
        self.assertEqual([r['action'] for r in plan['runs']], ['ADOPT'])
        target = plan['runs'][0]['deployment_id']
        before = next(d for d in self.deps() if str(d['id']) == target)
        self.ok(self.alice.post(f"/api/trading/desks/{third['id']}/start", json={'version': third['version']}), 422)
        after = next(d for d in self.deps() if str(d['id']) == target)
        self.assertEqual((after['version'], after['status']), (before['version'], before['status']), 'not adopted: untouched')
        self.assertEqual(self.desk(third['id'])['runs'], [], 'nothing would run: refused, not started empty')
        t = self.desk(third['id'])
        self.ok(self.alice.post(f"/api/trading/desks/{third['id']}/start", json={'version': t['version'], 'adopt': [target]}))
        self.assertEqual([r['role'] for r in self.desk(third['id'])['runs']], ['ADOPTED'])
        self.ok(self.alice.post(f"/api/trading/desks/{third['id']}/start", json={'version': self.desk(third['id'])['version'], 'adopt': [str(uuid4())]}), 409)

    def deploy_existing_for(self, s, a, ins):
        with self.connect() as db:
            mapping = db.execute('SELECT id FROM cfg_symbol_mappings LIMIT 1').fetchone()
            ver = db.execute("SELECT id FROM cfg_strategy_versions WHERE strategy_id=%s AND state='APPROVED'", (UUID(s['id']),)).fetchone()
        dep = self.ok(self.alice.post('/api/config/deployments', json={'strategy_id': s['id'], 'strategy_version_id': str(ver['id']), 'instrument_id': ins['id'],
                                                                       'account_id': a['id'], 'data_mapping_id': str(mapping['id'])}), 201)
        return self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/activate", json={'version': dep['version'], 'reason': 'existing run'}))

    @patch('corei_os_mini.md.markets.is_open', return_value=True)   # copy and close orders use the wall clock; not about market hours
    def test_pause_resume_stop_policies_never_touch_unknown(self, _open):
        desk, _cfg, (_c, a, _b, ins, s, _v) = self.setup_desk()
        d = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        dep = self.deps()[0]
        d = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/pause", json={'version': d['version'], 'reason': 'lunch break'}))
        self.assertEqual((d['state'], self.deps()[0]['status']), ('PAUSED', 'PAUSED'))
        d = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/resume", json={'version': d['version'], 'reason': 'back again'}))
        self.assertEqual((d['state'], self.deps()[0]['status']), ('RUNNING', 'ACTIVE'))
        # A position of this desk's run, and a broker order of it whose outcome is unknown.
        with store.transaction('write') as db:
            filled = oms.place(db, account_id=a['id'], instrument_id=ins['id'], side='BUY', quantity=Decimal('0.10'), mode='PAPER',
                               deployment={'id': dep['id'], 'strategy_id': dep['strategy_id']}, seed='ws-pos', actor='alice', at=te.NOW)
            unknown = oms.place(db, account_id=a['id'], instrument_id=ins['id'], side='BUY', quantity=Decimal('0.10'), mode='BROKER',
                                deployment={'id': dep['id'], 'strategy_id': dep['strategy_id']}, seed='ws-unknown', actor='alice', at=te.NOW)
            db.execute("UPDATE oms_orders SET state='UNKNOWN' WHERE id=%s", (unknown['id'],))
        self.assertEqual(filled['state'], 'FILLED')
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/stop",
                                json={'version': d['version'], 'reason': 'end of day', 'policy': 'CLOSE_POSITIONS'}), 422)
        out = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/stop",
                                      json={'version': d['version'], 'reason': 'end of day', 'policy': 'CLOSE_POSITIONS', 'confirm_close': True}))
        self.assertEqual(out['state'], 'STOPPED')
        self.assertEqual(out['result']['unknown'], [str(unknown['id'])])
        self.assertNotIn(str(unknown['id']), out['result']['cancelled'])
        self.assertEqual(self.order(unknown['id'])['state'], 'UNKNOWN', 'an unknown outcome is resolved, never cancelled blind')
        self.assertEqual([c['state'] for c in out['result']['close_orders']], ['FILLED'])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM pf_positions WHERE quantity<>0 AND mode=%s', ('PAPER',)).fetchone()['n'], 0)
        self.assertEqual(self.deps()[0]['status'], 'PAUSED', 'stop pauses; the run stays for the next start')
        d = self.desk(desk['id'])
        d = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': d['version']}))
        self.assertEqual((len(self.deps()), self.deps()[0]['status']), (1, 'ACTIVE'), 'restart reuses its own run')

    def test_staged_changes_apply_only_after_review(self):
        desk, cfg, _ = self.setup_desk()
        d = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        changed = {**cfg, 'processing': {**cfg['processing'], 'sizing': {'method': 'FIXED_QTY', 'quantity': '2'}}}
        d = self.ok(self.alice.put(f"/api/trading/desks/{desk['id']}", json={'name': 'Gold desk', 'config': changed, 'version': d['version']}))
        self.assertTrue(d['staged'])
        self.assertEqual(self.deps()[0]['sizing']['quantity'], '1', 'running settings unchanged until applied')
        review = self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/review"))
        self.assertIn({'setting': 'processing.sizing.quantity', 'running': '1', 'staged': '2'}, review['changes'])
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': d['version']}), 409)
        d = self.ok(self.bob.post(f"/api/trading/desks/{desk['id']}/apply", json={'version': d['version'], 'reason': 'size reviewed'}))
        self.assertIsNone(d['staged'])
        self.assertEqual((self.deps()[0]['sizing']['quantity'], self.deps()[0]['status']), ('2', 'ACTIVE'))

    def test_order_sending_is_read_never_switched_and_live_needs_second_person(self):
        desk, _cfg, _ = self.setup_desk('DEMO', 'DEMO')
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertIn('DEMO order sending is off', [c['title'] for c in plan['checks'] if c['status'] == 'FAIL'])
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': self.desk(desk['id'])['version']}), 422)
        with self.connect() as db:
            self.assertFalse(db.execute("SELECT trading_enabled FROM cfg_execution_controls WHERE environment='DEMO'").fetchone()['trading_enabled'])

    def test_live_four_eyes(self):
        desk, _cfg, (_c, a, *_rest) = self.setup_desk('LIVE', 'LIVE', handoff='APPROVE')
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertIn('LIVE order sending is off', [c['title'] for c in plan['checks'] if c['status'] == 'FAIL'])
        self.assertIn('The pre-LIVE policy is not met', [c['title'] for c in plan['checks'] if c['status'] == 'FAIL'])
        self.live_ready(a)
        self.sending('LIVE')
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertTrue(plan['ready'], plan['checks'])
        d = self.desk(desk['id'])
        refused = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': d['version']}), 422)
        self.assertIn('different person', str(refused))
        self.assertEqual(self.deps(), [], 'nothing created when refused')
        d = self.ok(self.bob.post(f"/api/trading/desks/{desk['id']}/start", json={'version': d['version']}))
        dep = self.deps()[0]
        self.assertEqual((dep['mode'], dep['proposed_by'], dep['activated_by'], dep['status']), ('BROKER', 'alice', 'bob', 'ACTIVE'))

    def test_emergency_stop_engages_scoped_kill_switches(self):
        desk, _cfg, _ = self.setup_desk()
        d = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
        out = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/emergency", json={'reason': 'feed looks wrong'}))
        self.assertEqual(out['state'], 'STOPPED')
        with self.connect() as db:
            sw = db.execute('SELECT scope, target_id, engaged FROM risk_kill_switches').fetchall()
        self.assertEqual([(s['scope'], str(s['target_id']), s['engaged']) for s in sw], [('DEPLOYMENT', str(self.deps()[0]['id']), True)])
        self.assertEqual(self.deps()[0]['status'], 'PAUSED')
        self.assertTrue(d)

    def test_private_desks_roles_and_results(self):
        with self.connect() as db:
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                       "VALUES (%s,'carol','Carol',%s,ARRAY['TRADING_OPS'],false)", (uuid4(), hash_password(tmd.PASSWORD)))
        carol = self.sign_in('carol')
        try:
            desk, cfg, _ = self.setup_desk()
            private = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Mine', 'shared': False, 'config': cfg}), 201)
            self.assertEqual({d['name'] for d in self.ok(carol.get('/api/trading/desks'))['items']}, {'Gold desk'})
            self.ok(carol.get(f"/api/trading/desks/{private['id']}"), 404)
            self.ok(carol.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}), 403)
            d = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}))
            self.ok(carol.post(f"/api/trading/desks/{desk['id']}/pause", json={'version': d['version'], 'reason': 'ops pause'}))
            log = self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/results/log"))['items']
            self.assertEqual(log[0]['action'], 'PAUSE')
            for tab in ('runs', 'signals', 'decisions', 'orders', 'positions'):
                self.ok(self.alice.get(f"/api/trading/desks/{desk['id']}/results/{tab}"))
            self.ok(self.alice.delete(f"/api/trading/desks/{desk['id']}?version={self.desk(desk['id'])['version']}"), 422)
        finally:
            carol.close()

    def test_import_saved_layout(self):
        connection, a, _b, ins = self.real_account()
        s, _ = self.strategy()
        panels = [{'id': n} for n in ('market', 'intelligence', 'signals', 'strategy', 'risk', 'execution', 'portfolio', 'posttrade')]
        layout = {'revision': 0, 'next_number': 2, 'active': 1,
                  'items': [{'number': 1, 'name': 'EUR desk', 'mode': 'PAPER', 'timeframe': 'M5', 'account': a['id'], 'source': a['id'],
                             'symbol': 'EURUSD', 'panels': panels, 'scan': {'instrument_symbols': ['EURUSD'], 'strategy_codes': ['WS_EMA']}}]}
        self.ok(self.alice.put('/api/trading/workspaces', json=layout))
        desk = self.ok(self.alice.post('/api/trading/desks/import/1'), 201)
        self.assertEqual((desk['name'], desk['config']['input']['sources'], desk['config']['input']['instruments'],
                          desk['config']['processing']['strategies'], desk['config']['output']['accounts']),
                         ('EUR desk', [connection['id']], [ins['id']], [{'strategy_id': s['id'], 'version_id': None, 'confirm': []}], [a['id']]))
        self.ok(self.alice.post('/api/trading/desks/import/1'), 409)
        self.assertTrue(self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))['ready'])

    def test_paper_deployment_adopted_into_broker_demo_with_confirmation(self):
        """The live case of 25 Nov: a paper deployment already holds the combination and the desk is set to Broker DEMO."""
        connection, a, _b, ins = self.real_account('DEMO')
        s, _v = self.strategy()
        existing = self.deploy_existing_for(s, a, ins)
        self.sending('DEMO')
        cfg = {'input': {'sources': [connection['id']], 'instruments': [ins['id']]},
               'processing': {'strategies': [{'strategy_id': s['id']}]},
               'output': {'environment': 'DEMO', 'handoff': 'AUTO', 'accounts': [a['id']]}}
        desk = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Demo desk', 'config': cfg}), 201)
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertTrue(plan['ready'], plan['checks'])
        self.assertEqual([(r['action'], r.get('switch_mode'), r.get('from_mode')) for r in plan['runs']], [('ADOPT', True, 'PAPER')])
        refused = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version']}), 422)
        self.assertIn('Tick the deployments to adopt', str(refused))
        self.assertEqual(self.deps()[0]['mode'], 'PAPER', 'nothing changed without confirmation')
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/start", json={'version': desk['version'], 'adopt': [existing['id']]}))
        dep = self.deps()[0]
        self.assertEqual((dep['mode'], dep['status']), ('BROKER', 'ACTIVE'))
        self.assertEqual([r['role'] for r in self.desk(desk['id'])['runs']], ['ADOPTED'])

    def test_broker_run_with_open_orders_is_not_moved_to_paper(self):
        connection, a, _b, ins = self.real_account('DEMO')
        s, _v = self.strategy()
        existing = self.deploy_existing_for(s, a, ins)
        with self.connect() as db:
            db.execute("UPDATE cfg_deployments SET mode='BROKER' WHERE id=%s", (UUID(existing['id']),))
        with store.transaction('write') as db:
            o = oms.place(db, account_id=a['id'], instrument_id=ins['id'], side='BUY', quantity=Decimal('0.10'), mode='BROKER',
                          deployment={'id': existing['id'], 'strategy_id': s['id']}, seed='ws-open', actor='alice', at=te.NOW)
        self.assertIn(o['state'], ('APPROVED', 'REJECTED'))
        if o['state'] == 'REJECTED':
            with self.connect() as db:
                db.execute("UPDATE oms_orders SET state='ACKNOWLEDGED' WHERE id=%s", (o['id'],))
        cfg = {'input': {'sources': [connection['id']], 'instruments': [ins['id']]},
               'processing': {'strategies': [{'strategy_id': s['id']}]}, 'output': {'environment': 'PAPER', 'accounts': [a['id']]}}
        desk = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Paper desk', 'config': cfg}), 201)
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertEqual([r['action'] for r in plan['runs']], ['WATCH'])
        fail = next(c for c in plan['checks'] if c['title'] == 'Nothing to run')
        self.assertIn('open broker position or working order', fail['detail'], 'Nothing to run names the exact reason')
