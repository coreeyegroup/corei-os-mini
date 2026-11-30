"""Audit follow-up (release 0.76.0): evidence for the step-level gaps of the 0.73.0 audit left after 0.75.0.

Evidence for:
  6.1.2 an unreadable economic calendar refuses (EVENT_CHECK_UNAVAILABLE) instead of reading as "no events";
  6.3.1 an integration Idempotency-Key reused for a different order is refused (409 IDEMPOTENCY_KEY_REUSED);
  7.1.1 integration refusals keep distinct codes: unknown key, missing permission, account outside scope;
  7.1.2 a snapshot over 50 instruments is answered with a batch plan; a batch is echoed back;
  A04 / 7.3.2 every logical webhook event has a stable id; an integration order's event is queued in the order's own
      transaction (outbox);
  8.2.4 / destinations: alerts keep the ids they are about (refs), recorded even with no channel; problems carry refs;
  secondary: allocation reports its rounding residual; a replayed master fill gives one copy and a copy is never copied;
      stress lists unpriced positions instead of valuing them at zero.
(Existing evidence reused: walk-forward optimisation test_execution; algo pause/resume test_algos; reconciliation
resolution test_wave0; backtest/runtime point-in-time parity test_trading. Screens: ui/tests/trading.cjs.)
"""
from __future__ import annotations

import importlib
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4


def _mod(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


UTC = timezone.utc


class Pure(unittest.TestCase):
    def test_batch_plan_covers_every_instrument_once(self):
        from corei_os_mini.integration import snapshot
        syms = [f'S{i:03d}' for i in range(123)]
        plan = snapshot.batch_plan(syms, 'b1')
        self.assertEqual([len(p['instruments']) for p in plan], [50, 50, 23])
        self.assertEqual(sum((p['instruments'] for p in plan), []), syms)
        self.assertEqual([(p['batch']['index'], p['batch']['total']) for p in plan], [(1, 3), (2, 3), (3, 3)])
        snapshot.SnapshotIn(instruments=plan[0]['instruments'], batch=plan[0]['batch'])   # each part is a valid request

    def test_calendar_failure_is_unknown_evidence(self):
        from corei_os_mini.trading import signals

        class Db:
            def execute(self, *_a):
                class R:
                    def fetchone(self):
                        return None
                return R()
        now = datetime(2026, 12, 1, 10, tzinfo=UTC)
        sig = {'id': uuid4(), 'expires_at': now + timedelta(hours=1), 'strength': 80, 'side': 'BUY', 'features': {}}
        dep = {'id': uuid4(), 'status': 'ACTIVE', 'instrument_symbol': 'EURUSD', 'platform': '', 'asset_class': 'FX'}
        cfg = {'max_quote_age_seconds': 60, 'max_spread_atr_pct': 50, 'block_on_event': True, 'min_strength': 0}
        q = {'received_at': now, 'bid': Decimal('1.1'), 'ask': Decimal('1.1001'), 'broker_symbol': 'EURUSD'}
        with patch('corei_os_mini.intel.workspace.events', side_effect=RuntimeError('calendar down')), \
                patch('corei_os_mini.trading.signals.markets.is_open', return_value=True):
            reasons = signals.validate(Db(), sig, dep, now, cfg, q)
        self.assertTrue(any(r.startswith('EVENT_CHECK_UNAVAILABLE') for r in reasons), reasons)

    def test_stress_lists_unpriced_positions(self):
        from corei_os_mini.trading import var
        aid = str(uuid4())
        book = [{'symbol': 'EURUSD', 'value': Decimal('1000'), 'asset_class': 'FX', 'quote_currency': 'USD'},
                {'symbol': 'XYZ', 'value': None, 'missing': 'price'}]

        class Db:
            def execute(self, sql, *_a):
                class R:
                    def fetchall(self):
                        return [{'id': aid, 'code': 'A', 'base_currency': 'USD'}] if 'cfg_accounts' in sql else []
                return R()
        with patch.object(var, '_book', return_value=book), \
                patch.object(var, 'scenarios', return_value=[{'id': 1, 'name': 'down', 'description': '', 'builtin': True,
                                                              'shocks': [{'match': 'ALL', 'value': '', 'pct': '-10'}]}]):
            out = var.stress(Db(), aid)
        self.assertEqual(out['scenarios'][0]['totals'], {'USD': Decimal('-100.00')})
        self.assertEqual(out['missing'], ['A XYZ: no price'], 'the unpriced position is named, not valued at zero')

    def test_stable_ids_for_every_logical_event(self):
        from corei_os_mini.integration import webhooks
        self.assertEqual(webhooks.transition_id('job.completed', 'x'), webhooks.transition_id('job.completed', 'x'))
        self.assertNotEqual(webhooks.transition_id('signal.validated', 'x'), webhooks.transition_id('signal.rejected', 'x'))


tg = _mod('test_integration_gateway')


class GatewayEvidence(tg.Gateway):
    def test_key_reuse_auth_codes_batches_and_outbox(self):
        _connection, a, _b, ins = self.feed()
        paper = self.ok(self.alice.post('/api/trading/paper-accounts', json={'code': 'PAPER_76', 'name': 'P76', 'currency': 'USD', 'amount': '50000',
                                                                              'reason': 'gateway test'}), 201)
        c, key = self.connection('trader', client_type='N8N', scopes=['orders.read', 'orders.preview', 'orders.paper', 'market_data.snapshot'],
                                 access={'accounts': {'ids': [paper['id']]}, 'instruments': {'all': True}, 'strategies': {'all': True}})
        with self.connect() as db:
            db.execute("UPDATE int_clients SET scopes = scopes || ARRAY['events.subscribe'] WHERE code='trader'")
            db.execute("INSERT INTO int_webhooks(id, client_id, url, events, secret, created_by) "
                       "VALUES (gen_random_uuid(), %s, 'https://hooks.example.com/o', ARRAY['order.submitted'], '\\x00', 'test')", (c['id'],))
        order = {'account_id': paper['id'], 'instrument': 'EURUSD', 'side': 'BUY', 'quantity': '0.10', 'mode': 'PAPER'}
        first = self.ok(self.post(key, '/orders', order, {'Idempotency-Key': 'k-76-0001'}), 201)
        # Outbox: the event was queued with the order (one row), and the gateway's own emit added nothing.
        with self.connect() as db:
            ev = db.execute("SELECT event_id, payload FROM int_webhook_deliveries WHERE event='order.submitted'").fetchall()
        self.assertEqual(len(ev), 1)
        from corei_os_mini.integration import webhooks
        self.assertEqual(str(ev[0]['event_id']), str(webhooks.transition_id('order.submitted', first['orders'][0]['id'])))
        # 6.3.1: the same key for a different order is refused and says what differs.
        r = self.post(key, '/orders', {**order, 'quantity': '0.20'}, {'Idempotency-Key': 'k-76-0001'})
        self.err(r, 409, 'IDEMPOTENCY_KEY_REUSED')
        self.assertIn('quantity', r.json()['error']['message'])
        self.assertTrue(self.ok(self.post(key, '/orders', order, {'Idempotency-Key': 'k-76-0001'}), 201)['duplicate'])
        # 7.1.1: three different refusals, three different codes.
        self.err(self.ext.get('/api/v1/automation/orders', headers={'Authorization': 'Bearer corei_ABCDEFGHJK_notakey'}), 401, 'INVALID_CREDENTIAL')
        self.err(self.post(key, '/orders', {**order, 'mode': 'DEMO', 'account_id': a['id']}, {'Idempotency-Key': 'k-76-0002'}), 403, 'PERMISSION_DENIED')
        self.err(self.post(key, '/orders', {**order, 'account_id': a['id']}, {'Idempotency-Key': 'k-76-0003'}), 403, 'OUT_OF_SCOPE')
        # 7.1.2: over 50 instruments → a batch plan; a batch part is echoed.
        many = ['EURUSD'] + [f'X{i:03d}' for i in range(60)]
        r = self.post(key, '/market-data/snapshot', {'request_id': 'big-1', 'instruments': many})
        self.err(r, 413, 'TOO_MANY_INSTRUMENTS')
        batches = r.json()['error']['detail']['batches']
        self.assertEqual([len(b['instruments']) for b in batches], [50, 11])
        s = self.ok(self.post(key, '/market-data/snapshot', {'request_id': 'big-1', 'timeframes': ['M5'], 'include': ['instrument_metadata', 'candles'], **batches[0]}))
        self.assertEqual(s['batch'], {'id': 'big-1', 'index': 1, 'total': 2})


te = _mod('test_execution')


class Records(te.Execution):
    def test_alert_refs_attention_refs_copy_replay_and_residual(self):
        from corei_os_mini import alerts, config_store as store
        connection, a, b, ins = self.real_account()
        # Alerts keep their refs, even with no channel to send to.
        with store.transaction('write') as db:
            alerts.enqueue(db, 'TRADING', 'WARNING', 'Order refused: test', 'detail', {'order_id': 'o-1', 'symbol': 'EURUSD', 'nothing': None})
        rows = self.ok(self.alice.get('/api/config/alerts/outbox'))['items']
        self.assertEqual((rows[0]['status'], rows[0]['refs']), ('SKIPPED', {'order_id': 'o-1', 'symbol': 'EURUSD'}))
        # A stopped scan run is a problem that opens that run.
        with self.connect() as db:
            run = db.execute("INSERT INTO studio_scan_runs(id, operator, name, mode, request, instruments, strategies, status, failure) "
                             "VALUES (gen_random_uuid(), 'alice', 'Nightly', 'instrument', '{}', '[]', '[]', 'FAILED', 'Evaluation stopped.') RETURNING id"
                             ).fetchone()['id']
        attention = self.ok(self.alice.get('/api/config/overview'))['attention']
        stopped = [x for x in attention if x['area'] == 'Strategy Studio']
        self.assertEqual([x['ref'] for x in stopped], [{'run_id': str(run)}])
        # Copy trading: a replayed master fill gives one follower order; a copied fill is never copied again.
        self.ok(self.alice.post('/api/trading/portfolio/copy-links', json={'master_account_id': a['id'], 'follower_account_id': b['id'], 'ratio': '0.5',
                                                                          'reason': 'client account follows'}), 201)
        m = self.place(a, ins, 'master-76', mode='PAPER', qty='0.20')
        from corei_os_mini.trading import copytrade
        with store.transaction('write') as db:
            order = dict(db.execute('SELECT * FROM oms_orders WHERE id=%s', (m['id'],)).fetchone())
            fill = dict(db.execute('SELECT * FROM oms_fills WHERE order_id=%s', (m['id'],)).fetchone())
            again = copytrade.on_fill(db, order, fill)
            self.assertTrue(all(o.get('duplicate') for o in again), 'the replay returns the existing copy')
            copy = dict(db.execute("SELECT * FROM oms_orders WHERE source='COPY'").fetchone())
            self.assertEqual(copytrade.on_fill(db, copy, fill), [], 'a copy is never copied')
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM oms_orders WHERE source='COPY'").fetchone()['n'], 1)
        # Allocation: rounding down leaves an explicit residual; parts + residual = total.
        for name, w in (('One', '1'), ('Two', '1'), ('Three', '1')):
            self.ok(self.alice.post('/api/trading/portfolio/partitions', json={'account_id': a['id'], 'name': name, 'capital': '0', 'weight': w,
                                                                               'reason': 'three books'}), 201)
        plan = self.ok(self.alice.post('/api/trading/portfolio/allocate', json={'account_id': a['id'], 'method': 'EQUAL', 'total': '100'}))
        self.assertEqual([r['after'] for r in plan['plan']], ['33.33'] * 3)
        self.assertEqual(Decimal(plan['residual']), Decimal('0.01'))
        self.assertEqual(sum(Decimal(r['after']) for r in plan['plan']) + Decimal(plan['residual']), Decimal('100'))


# Only the tests defined here run in these classes; the fixtures' own tests run in their modules.
for _cls in (GatewayEvidence, Records):
    for _name in [n for n in dir(_cls) if n.startswith('test_') and n not in vars(_cls)]:
        setattr(_cls, _name, None)

if __name__ == '__main__':
    unittest.main()
