"""CR-34 (1.26.0): the intelligence engine may run in the API or as its own service — one lease keeps one engine."""
import importlib
import importlib.util

test_configuration = importlib.import_module('test_configuration') if importlib.util.find_spec('test_configuration') \
    else importlib.import_module('tests.test_configuration')


class OneEngine(test_configuration.ConfigurationPostgresTests):
    def test_one_engine_holds_the_lease(self):
        from corei_os_mini.intel import engine, service
        self.assertTrue(callable(service.main))
        self.assertTrue(engine._lease('api:1', 60), 'the first engine runs')
        self.assertFalse(engine._lease('svc:2', 60), 'a second engine waits (standby)')
        self.assertTrue(engine._lease('api:1', 60), 'the holder renews')
        with self.connect() as db:
            db.execute("UPDATE md_leases SET expires_at = now() - interval '1 second' WHERE name=%s", (engine.LEASE,))
        self.assertTrue(engine._lease('svc:2', 60), 'the standby takes over when the holder stops renewing')
        self.assertFalse(engine._lease('api:1', 60))


class OutboundAsk(test_configuration.ConfigurationPostgresTests):
    """CR-35 (1.27.0): COREI asks CORE-AI and reads the answer; signed, scrubbed, recorded, advice only."""

    def test_ask_round_trip(self):
        import json
        from unittest.mock import patch
        from uuid import uuid4
        from corei_os_mini import config_store as store
        from corei_os_mini.integration import outbound, webhooks
        from corei_os_mini.integration.gateway import create_webhook
        out = outbound.ask('alice', 'review.deployment', {'x': 1})
        self.assertEqual(out['outcome'], 'NO_ENDPOINT')
        cid = uuid4()
        with store.transaction('write') as db:
            db.execute("INSERT INTO int_clients(id, code, name, client_type, created_by) VALUES (%s,'core-ai','CORE-AI','CORE_AI','t')", (cid,))
            with patch.object(webhooks, 'validate_destination', lambda url, resolve=True: url):
                hook = create_webhook(db, cid, 'alice', 'https://core-ai.example/ask', ['ask.request'])
        seen = {}

        class Resp:
            status = 200
            def __init__(self, body): self.body = body
            def read(self, n): return self.body
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def fake_open(req, timeout):
            seen.update(body=json.loads(req.data), headers=dict(req.header_items()), timeout=timeout)
            return Resp(json.dumps({'answer': 'Looks fine; size is small.', 'confidence': 0.7}).encode())

        with patch.object(webhooks, 'validate_destination', lambda url, resolve=True: url), patch.object(webhooks._opener, 'open', fake_open):
            out = outbound.ask('alice', 'review.deployment', {'deployment': 'EMA', 'api_key': 'x', 'nested': {'password': 'p', 'n': 2}})
        self.assertEqual((out['outcome'], out['answer']['answer'], out['advice_only']), ('ANSWERED', 'Looks fine; size is small.', True))
        self.assertEqual(seen['body']['context'], {'deployment': 'EMA', 'nested': {'n': 2}}, 'secrets never leave COREI')
        ts, sig = seen['headers']['X-corei-timestamp'], seen['headers']['X-corei-signature']
        self.assertEqual(sig, webhooks.sign(hook['signing_secret'], ts, json.dumps(seen['body'], separators=(',', ':')).encode()))
        with patch.object(webhooks, 'validate_destination', lambda url, resolve=True: url), \
                patch.object(webhooks._opener, 'open', lambda req, timeout: Resp(b'"just text"')):
            self.assertEqual(outbound.ask('alice', 'explain.signal', {})['outcome'], 'INVALID_ANSWER')
        with store.transaction('read') as db:
            rows = outbound.recent(db)
        self.assertEqual([r['outcome'] for r in rows], ['INVALID_ANSWER', 'ANSWERED', 'NO_ENDPOINT'])


class BrokerHoursStored(test_configuration.ConfigurationPostgresTests):
    def test_catalog_keeps_the_terminal_sessions(self):
        """G-MD-04 (1.27.0): a pushed symbol list with sessions is stored and offered per instrument mapping."""
        from corei_os_mini.md import catalog
        p = self.post('providers', {'code': 'VTX', 'name': 'VTX', 'kind': 'BROKER'})
        c = self.post('connections', {'provider_id': p['id'], 'code': 'VTX_DEMO', 'name': 'VTX', 'platform': 'MT5', 'environment': 'DEMO', 'purpose': 'BOTH',
                                      'settings': {'server_name': 'VTX-Demo', 'access_points': [{'name': 'VTX-Demo', 'host': '198.51.100.7', 'port': 443}]}})
        a = self.post('accounts', {'connection_id': c['id'], 'code': 'VTX_1', 'name': 'v', 'external_account_id': '777', 'base_currency': 'USD'})
        ins = self.post('instruments', test_configuration.XAU)
        self.post('mappings', {'instrument_id': ins['id'], 'connection_id': c['id'], 'broker_symbol': 'XAUUSD', 'usage': 'BOTH'})
        catalog.store_mt5(a['id'], {'symbol_names': ['XAUUSD'], 'symbols': {'XAUUSD': {
            'Name': 'XAUUSD', 'Digits': 2, 'Sessions': [[1, '01:05', '23:55']], 'ServerOffsetMin': 120}}})
        out = self.client.get(f"/api/config/instruments/{ins['id']}/broker-hours").json()
        self.assertEqual(out['items'][0]['trading_hours']['windows'], [{'days': [1], 'open': '01:05', 'close': '23:55'}])
        self.assertEqual(out['items'][0]['account_code'], 'VTX_1')
