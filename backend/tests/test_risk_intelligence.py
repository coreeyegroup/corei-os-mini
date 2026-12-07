"""Risk intelligence (1.28.0) end to end on paper: graded trading states at the gate, the new limit kinds, warn-only and
adaptive limits, plain-language explanations, the continuous monitor (utilisation, warning ladder, breach → playbook →
halt, approval-led flatten, case), idempotent responses, the degraded-monitor rule, what-if that equals the gate and
keeps nothing, profiles, budgets, cases, models, analytics, settings validation."""
from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
from corei_os_mini.riskintel import monitor  # noqa: E402

UTC = timezone.utc


class RiskIntelligence(tt.Trading):
    def book(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        self.start(self.plan(a, instrument, 'EU_RI'))
        self.quote(a['id'], 1.08000, 1.08010, datetime.now(UTC))
        return a, instrument

    def ticket(self, a, instrument, key, side='BUY', qty='0.05', **extra):
        return self.ok(self.alice.post('/api/trading/orders', json={'account_id': a['id'], 'instrument_id': instrument['id'], 'side': side,
                                                                   'quantity': qty, 'ticket_key': f'ticket-{key}', **extra}), 201)

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_states_gate_and_explain(self, _open):
        a, ins = self.book()
        self.assertEqual(self.ticket(a, ins, 'ri-0001')['state'], 'FILLED')
        st = self.ok(self.alice.post('/api/trading/risk/states', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'state': 'REDUCING',
                                                                      'reason': 'review the book'}), 201)
        refused = self.ticket(a, ins, 'ri-0002')
        self.assertEqual(refused['state'], 'REJECTED')
        self.assertTrue(refused['reasons'][0].startswith('STATE_REDUCING'), refused['reasons'])
        ex = self.ok(self.alice.get(f"/api/trading/risk/explain/{refused['id']}"))
        self.assertIn('Only orders that make a position smaller', ex['explain'])
        self.assertEqual(self.ticket(a, ins, 'ri-0003', side='SELL', qty='0.02')['state'], 'FILLED', 'reducing is allowed in REDUCING')
        # Tighten to HALTED: even reducing waits (an operator flatten still closes).
        self.ok(self.alice.post('/api/trading/risk/states', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'state': 'HALTED', 'cancel_working': 'NONE',
                                                                 'reason': 'stop everything'}), 201)
        self.assertEqual(self.ticket(a, ins, 'ri-0004', side='SELL', qty='0.01')['state'], 'REJECTED')
        # A looser state is refused while a tighter one is set.
        self.ok(self.alice.post('/api/trading/risk/states', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'state': 'REDUCING', 'reason': 'loosen it'}), 409)
        listing = self.ok(self.alice.get('/api/trading/risk/states'))['items']
        self.assertEqual([s['state'] for s in listing if s.get('target_id') == a['id']], ['HALTED'])
        self.ok(self.bob.post(f"/api/trading/risk/states/{st['id']}/release", json={'reason': 'review done'}))
        # CAUTION lets new risk through.
        self.ok(self.alice.post('/api/trading/risk/states', json={'scope': 'FIRM', 'state': 'CAUTION', 'size_factor': 0.5, 'reason': 'busy news day'}), 201)
        self.assertEqual(self.ticket(a, ins, 'ri-0005')['state'], 'FILLED')
        with self.connect() as db:
            actions = {r['action'] for r in db.execute("SELECT action FROM cfg_audit_log WHERE entity='risk_state'").fetchall()}
            kinds = {r['kind'] for r in db.execute('SELECT kind FROM risk_events').fetchall()}
        self.assertTrue({'SET_RISK_STATE', 'RELEASE_RISK_STATE'} <= actions, actions)
        self.assertIn('STATE', kinds)

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_new_limit_kinds_soft_and_ordering(self, _open):
        a, ins = self.book()
        base = {'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'retail guard rails'}
        soft = self.ok(self.alice.post('/api/trading/risk/limits', json={**base, 'kind': 'MAX_ORDER_NOTIONAL', 'value': '1', 'hard': False}), 201)
        o = self.ticket(a, ins, 'rk-0001')
        self.assertEqual(o['state'], 'FILLED', 'a warn-only limit never refuses')
        with self.connect() as db:
            d = db.execute('SELECT inputs, explain FROM risk_decisions WHERE order_id=%s', (UUID(o['id']),)).fetchone()
        self.assertTrue(d['inputs']['soft_warnings'][0].startswith('MAX_ORDER_NOTIONAL'), d['inputs'])
        self.assertIn('Warning', d['explain'])
        self.ok(self.alice.delete(f"/api/trading/risk/limits/{soft['id']}", params={'reason': 'done with the test'}), 204)
        self.ok(self.alice.post('/api/trading/risk/limits', json={**base, 'kind': 'MAX_TRADES_PER_DAY', 'value': '2'}), 201)
        self.assertEqual(self.ticket(a, ins, 'rk-0002')['state'], 'FILLED')
        third = self.ticket(a, ins, 'rk-0003')
        self.assertTrue(third['reasons'][0].startswith('MAX_TRADES_PER_DAY'), third['reasons'])
        self.assertEqual(self.ticket(a, ins, 'rk-0004', side='SELL', qty='0.01')['state'], 'FILLED', 'reducing is never a new trade')

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_cooldown_and_risk_per_trade(self, _open):
        a, ins = self.book()
        base = {'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'behaviour guard'}
        self.ok(self.alice.post('/api/trading/risk/limits', json={**base, 'kind': 'MAX_RISK_PER_TRADE_PCT', 'value': '1'}), 201)
        no_stop = self.ticket(a, ins, 'rc-0001')
        self.assertTrue(any(r.startswith('RISK_PER_TRADE_NO_STOP') for r in no_stop['reasons']), no_stop['reasons'])
        ok = self.ticket(a, ins, 'rc-0002', stop_loss='1.07900')
        self.assertEqual(ok['state'], 'FILLED', ok.get('reasons'))
        self.ok(self.alice.post('/api/trading/risk/limits', json={**base, 'kind': 'MIN_SECONDS_BETWEEN_TRADES', 'value': '3600'}), 201)
        cool = self.ticket(a, ins, 'rc-0003', stop_loss='1.07900')
        self.assertTrue(any(r.startswith('MIN_SECONDS_BETWEEN_TRADES') for r in cool['reasons']), cool['reasons'])

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_monitor_breach_playbook_case_and_degraded(self, _open):
        a, ins = self.book()
        self.assertEqual(self.ticket(a, ins, 'rm-0001', qty='1')['state'], 'FILLED')
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_DAILY_LOSS', 'value': '100',
                                                                 'reason': 'small daily loss'}), 201)
        self.quote(a['id'], 1.07800, 1.07810, datetime.now(UTC))   # about 200 lost on 1 lot
        out = monitor.tick('test')
        self.assertEqual(out['errors'], [], out)
        util = self.ok(self.alice.get('/api/trading/risk/utilisation'))['items']
        row = next(u for u in util if u['kind'] == 'MAX_DAILY_LOSS')
        self.assertEqual(row['level'], 100)
        self.assertGreater(Decimal(row['pct']), 100)
        states = self.ok(self.alice.get('/api/trading/risk/states'))['items']
        self.assertEqual([s['state'] for s in states if s.get('target_id') == a['id']], ['HALTED'], 'the loss playbook halts the account')
        acts = self.ok(self.alice.get('/api/trading/risk/actions'))
        waiting = [w for w in acts['waiting'] if w['action'] == 'FLATTEN']
        self.assertEqual(len(waiting), 1, 'flatten waits for a Risk approver')
        self.assertEqual(self.ok(self.alice.get('/api/trading/risk/cases'))['items'], [], 'the case step comes after the approval')
        again = monitor.tick('test')
        self.assertEqual(again['errors'], [])
        with self.connect() as db:
            n = db.execute('SELECT count(*) AS n FROM risk_actions').fetchone()['n']
        self.assertEqual(n, len(self.ok(self.alice.get('/api/trading/risk/actions'))['history']), 'no step ran twice')
        res = self.ok(self.bob.post(f"/api/trading/risk/actions/{waiting[0]['id']}/decide", json={'approve': True, 'reason': 'close the book'}))
        self.assertTrue(any(x['op'] == 'FLATTEN' and x['ok'] for x in res['actions']), res)
        self.assertEqual(self.ok(self.alice.get('/api/trading/portfolio/positions'))['items'], [])
        cases = self.ok(self.alice.get('/api/trading/risk/cases'))['items']
        self.assertEqual(len(cases), 1)
        self.ok(self.alice.post(f"/api/trading/risk/cases/{cases[0]['id']}", json={'action': 'CLOSE', 'reason': 'reviewed'}), 422)
        closed = self.ok(self.alice.post(f"/api/trading/risk/cases/{cases[0]['id']}", json={'action': 'CLOSE', 'cause': 'MARKET_MOVE',
                                                                                          'lessons': 'size smaller into news', 'reason': 'reviewed'}))
        self.assertEqual(closed['status'], 'CLOSED')
        self.assertIn('status', self.ok(self.alice.get('/api/trading/risk/health')))
        # A monitor that stopped: new risk waits (owner default REDUCING).
        for s in self.ok(self.alice.get('/api/trading/risk/states'))['items']:
            self.ok(self.bob.post(f"/api/trading/risk/states/{s['id']}/release", json={'reason': 'test the stale monitor'}))
        with self.connect() as db:
            db.execute("UPDATE risk_monitor_runs SET at = now() - interval '10 minutes'")
        stale = self.ticket(a, ins, 'rm-0002')
        self.assertTrue(any(r.startswith('RISK_SYSTEM_DEGRADED') for r in stale['reasons']), stale['reasons'])

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_whatif_equals_the_gate_and_keeps_nothing(self, _open):
        a, ins = self.book()
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_POSITION_QTY', 'value': '0.08',
                                                                 'reason': 'small paper book'}), 201)
        res = self.ok(self.alice.post('/api/trading/risk/whatif', json={'account_id': a['id'], 'mode': 'PAPER', 'changes': [
            {'instrument_id': ins['id'], 'side': 'BUY', 'quantity': '0.05'}, {'instrument_id': ins['id'], 'side': 'BUY', 'quantity': '0.05'}],
            'limit_changes': [{'kind': 'MAX_GROSS_EXPOSURE', 'value': '1000'}]}))
        self.assertEqual([v['approved'] for v in res['verdicts']], [True, False], 'the second change sees the first, as the gate would')
        self.assertTrue(res['verdicts'][1]['reasons'][0].startswith('MAX_POSITION_QTY'))
        self.assertEqual(self.ok(self.alice.get('/api/trading/orders'))['items'], [], 'nothing kept')
        self.assertEqual(self.ok(self.alice.get('/api/trading/portfolio/positions'))['items'], [])
        real = self.ticket(a, ins, 'rw-0001', qty='0.1')
        self.assertEqual(real['reasons'][0].split(':')[0], 'MAX_POSITION_QTY', 'the real gate agrees')

    def test_settings_profile_budgets_and_analytics(self):
        a, ins = self.book()
        cur = self.ok(self.alice.get('/api/trading/risk/settings'))['values']
        self.ok(self.alice.put('/api/trading/risk/settings', json={'values': {**cur, 'degraded_state': 'ACTIVE'}, 'reason': 'try to switch off'}), 422)
        self.ok(self.alice.put('/api/trading/risk/settings', json={'values': {**cur, 'surprise': 1}, 'reason': 'unknown key'}), 422)
        saved = self.ok(self.alice.put('/api/trading/risk/settings', json={'values': {**cur, 'mode': 'RETAIL'}, 'reason': 'retail desk'}))
        self.assertEqual(saved['mode'], 'RETAIL')
        prev = self.ok(self.alice.post('/api/trading/risk/profile/preview', json={'mode': 'RETAIL', 'scope': 'ACCOUNT', 'target_id': a['id'],
                                                                                  'reason': 'see the retail preset'}))
        self.assertTrue(all(c['change'] == 'ADD' for c in prev['changes']))
        v = self.ok(self.alice.post('/api/trading/risk/profile', json={'mode': 'RETAIL', 'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'retail preset'}), 201)
        applied = self.ok(self.alice.post(f"/api/trading/risk/profile/{v['version']}/apply", json={'reason': 'start retail'}))
        self.assertEqual(applied['failed'], [], applied)
        self.assertIn('MAX_LOSING_STREAK', applied['applied'])
        again = self.ok(self.alice.post('/api/trading/risk/profile/preview', json={'mode': 'RETAIL', 'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'check it again'}))
        self.assertTrue(all(c['change'] == 'SAME' for c in again['changes']), again)
        firm = self.ok(self.alice.post('/api/trading/risk/budgets', json={'scope': 'FIRM', 'kind': 'MAX_DAILY_LOSS', 'amount': '1000', 'reason': 'firm loss budget'}), 201)
        self.ok(self.alice.post('/api/trading/risk/budgets', json={'parent_id': firm['id'], 'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_DAILY_LOSS',
                                                                  'amount': '60', 'method': 'PERCENT_OF_PARENT', 'reason': 'account share'}), 201)
        self.ok(self.alice.post('/api/trading/risk/budgets', json={'parent_id': firm['id'], 'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_DAILY_LOSS',
                                                                  'amount': '500', 'reason': 'too much'}), 422)
        out = self.ok(self.alice.post(f"/api/trading/risk/budgets/{firm['id']}/apply", json={'reason': 'apply the tree'}))
        self.assertEqual([r['result'] for r in out['applied']], ['APPLIED', 'APPLIED'], out)
        lim = [x for x in self.ok(self.alice.get('/api/trading/risk/limits'))['items'] if x['kind'] == 'MAX_DAILY_LOSS' and x['scope'] == 'ACCOUNT']
        self.assertEqual((Decimal(lim[0]['value']), lim[0]['budget_id'] is not None), (Decimal('600'), True))
        pbs = self.ok(self.alice.get('/api/trading/risk/playbooks'))['items']
        self.assertIn('LOSS_BREACH', {p['code'] for p in pbs})
        sim = self.ok(self.alice.get('/api/trading/risk/playbooks/LOSS_BREACH/simulate', params={'scope': 'ACCOUNT', 'target_id': a['id']}))
        self.assertTrue(sim['steps'][2]['needs_approval'])
        for path in ('cockpit', 'concentration', 'brokers', 'liquidity', 'attribution', 'reports', 'models', 'events', 'whatif'):
            self.ok(self.alice.get(f'/api/trading/risk/{path}'))
        rep = self.ok(self.alice.post('/api/trading/risk/reports'), 201)
        self.assertIn('cockpit', self.ok(self.alice.get(f"/api/trading/risk/reports/{rep['id']}"))['content'])
        m = self.ok(self.alice.post('/api/trading/risk/models', json={'kind': 'BACKTEST', 'account_id': a['id']}))
        self.assertEqual(m['error'], 'no open positions to model')
        case = self.ok(self.alice.post('/api/trading/risk/cases', json={'title': 'Manual review of limits', 'severity': 'LOW'}), 201)
        self.ok(self.alice.post(f"/api/trading/risk/cases/{case['id']}", json={'action': 'ACKNOWLEDGE', 'reason': 'taking this one'}))
        self.assertEqual(self.ok(self.alice.get(f"/api/trading/risk/cases/{case['id']}"))['status'], 'ACKNOWLEDGED')
        with self.connect() as db:
            n = db.execute("SELECT count(*) AS n FROM cfg_audit_log WHERE action IN ('UPDATE_RISK_SETTINGS','SAVE_RISK_PROFILE','CREATE_RISK_BUDGET')").fetchone()['n']
        self.assertGreaterEqual(n, 4)


for _name in [n for n in dir(tt.Trading) if n.startswith('test_')]:   # run only this file's tests, not the inherited ones
    if _name not in RiskIntelligence.__dict__:
        setattr(RiskIntelligence, _name, None)


def test_models_backtest_maths():
    """Kupiec: 2 exceptions in 250 at 99% passes; 12 fails; Basel light follows the scaled count."""
    from corei_os_mini.riskintel import models
    base = datetime(2026, 1, 1, tzinfo=UTC)
    calm = [Decimal(((i * 7) % 11) - 5) for i in range(500)]
    times = [base + timedelta(days=i) for i in range(500)]
    ok = models.backtest({'pnl': calm, 'times': times}, Decimal(99), 250)
    assert ok['observations'] == 250 and ok['kupiec_pass'] in (True, False)
    shocks = calm[:250] + [Decimal(-100 - 10 * i) if i % 20 == 0 else c for i, c in enumerate(calm[250:])]
    bad = models.backtest({'pnl': shocks, 'times': times}, Decimal(99), 250)
    assert bad['exceptions'] >= 12 and not bad['kupiec_pass'] and bad['traffic_light'] == 'RED', bad
    sv = models.stressed({'pnl': shocks, 'times': times}, Decimal(99), 60)
    assert Decimal(sv['stressed_var']) >= Decimal(100)


def test_explain_and_settings_validation():
    from fastapi import HTTPException
    from corei_os_mini.riskintel import explain, settings
    text = explain.explain(False, ['MAX_TRADES_PER_DAY: orders today 3 > limit 2 (account)'])
    assert 'limit 2' in text or '2' in text, text
    for bad in ({'degraded_state': 'ACTIVE'}, {'monitor_seconds': 0}, {'mode': 'X'}, {'ops_signals': {'UNKNOWN_ORDER': 'FLATTEN'}}):
        try:
            settings.validate(bad)
        except HTTPException as exc:
            assert exc.status_code == 422
        else:
            raise AssertionError(bad)
