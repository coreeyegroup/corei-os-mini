"""Strategy lifecycle against PostgreSQL: archive, restore, permanent delete, draft-version delete (1.37.0, DEC-188).

Why it exists: strategies made for a test or by mistake must be removable, while anything that traded stays on record and
no deletion may hide how many research trials were made.
Purpose: every rule of strategy_lifecycle — who may do what, what blocks it, what is kept — through the real API.
Must never: rely on another test's data (own schema per test).
Dependencies: COREI_TEST_DATABASE_URL, the FastAPI app. Consumers: pytest.
"""
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from corei_os_mini import operator_auth
from corei_os_mini.api import app
from corei_os_mini.operator_auth import hash_password

HEADERS = {'x-corei-request': 'workstation'}
MT5 = {'server_name': 'Broker-Server', 'access_points': [{'name': 'AP', 'host': '192.0.2.1', 'port': 443}]}
MA = {'algorithm': 'MA_CROSSOVER', 'parameters': {'timeframe': 'H1', 'fast_window': 20, 'slow_window': 50}}


@unittest.skipUnless(os.getenv('COREI_TEST_DATABASE_URL'), 'Set COREI_TEST_DATABASE_URL for PostgreSQL integration tests')
class StrategyLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['COREI_TEST_DATABASE_URL']
        self.schema = 'test_life_' + uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        with self.connect() as db:
            for path in sorted((Path(__file__).parents[1] / 'sql').glob('[0-9][0-9][0-9]_*.sql')):
                db.execute(path.read_text())
            db.execute("UPDATE cfg_policies SET value='{\"profile\": \"NONE\", \"overrides\": {}}' WHERE key IN ('strategy_evidence', 'risk_minimum')")
            db.execute("UPDATE cfg_policies SET value=jsonb_set(value, '{preset}', '\"ALL_OFF\"') WHERE key='setup_gates'")
            db.execute("UPDATE cfg_policies SET value='false' WHERE key='four_eyes_live_changes'")
        self.patches = [patch('corei_os_mini.config_store._connect', self.connect),
                        patch.dict(os.environ, {'COREI_OPERATOR_USER': 'owner', 'COREI_OPERATOR_PASSWORD_HASH': hash_password('owner-login-pass-1')})]
        for p in self.patches:
            p.start()
        operator_auth.attempts.clear()
        self.owner = TestClient(app, base_url='https://testserver', headers=HEADERS)
        self.ok(self.owner.post('/api/operator/login', json={'username': 'owner', 'password': 'owner-login-pass-1'}))
        self.trader = self.user('tom', ['TRADING_OPS'])
        self.risk = self.user('rita', ['RISK_APPROVER'])

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    def connect(self, _=None):
        return psycopg.connect(self.url, options='-c TimeZone=UTC -c search_path=' + self.schema, row_factory=dict_row)

    def user(self, name, roles):
        self.owner.post('/api/admin/users', json={'username': name, 'display_name': name, 'roles': roles, 'temporary_password': 'Temporary-pass-1'})
        client = TestClient(app, base_url='https://testserver', headers=HEADERS)
        client.post('/api/operator/login', json={'username': name, 'password': 'Temporary-pass-1'})
        client.post('/api/operator/password', json={'current_password': 'Temporary-pass-1', 'new_password': 'Personal-pass-77'})
        operator_auth.attempts.clear()
        return client

    def ok(self, result, status=200):
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def strategy(self, code):
        s = self.ok(self.trader.post('/api/config/strategies', json={'code': code, 'name': code.title(), 'first_version': MA}), 201)
        return s, s['draft_version']

    def life(self, s, client=None):
        return self.ok((client or self.owner).get(f"/api/config/strategies/{s['id']}/lifecycle"))

    def codes(self, **params):
        return [x['code'] for x in self.ok(self.owner.get('/api/config/strategies', params=params))['items']]

    def test_archive_hides_freezes_and_restores(self):
        s, v = self.strategy('TEST_A')
        info = self.life(s)
        self.assertTrue(info['can_archive'] and info['can_edit'] and not info['can_restore'])
        self.ok(self.trader.post(f"/api/config/strategies/{s['id']}/archive", json={'version': s['version'], 'reason': 'x'}), 422)  # reason too short
        info = self.ok(self.trader.post(f"/api/config/strategies/{s['id']}/archive", json={'version': s['version'], 'reason': 'made for a test'}))
        self.assertEqual((info['status'], info['can_restore'], info['can_edit']), ('ARCHIVED', True, False))
        self.assertNotIn('TEST_A', self.codes())
        self.assertIn('TEST_A', self.codes(archived='include'))
        self.assertEqual(self.codes(archived='only'), ['TEST_A'])
        self.assertNotIn('TEST_A', [x['code'] for x in self.ok(self.owner.get('/api/strategy-intel/cases'))['items']])
        self.assertNotIn('TEST_A', [x['code'] for x in self.ok(self.owner.get('/api/studio/overview'))['strategies']])
        # Read-only while archived: no edit, no version change, no new version, no approval.
        row = self.ok(self.owner.get('/api/config/strategies', params={'archived': 'only'}))['items'][0]
        self.ok(self.trader.put(f"/api/config/strategies/{s['id']}", json={'code': 'TEST_A', 'name': 'renamed', 'version': row['version']}), 422)
        self.ok(self.trader.put(f"/api/config/strategy-versions/{v['id']}", json={**MA, 'version': v['version']}), 422)
        self.ok(self.trader.post(f"/api/config/strategies/{s['id']}/versions", json=MA), 422)
        self.ok(self.risk.post(f"/api/config/strategy-versions/{v['id']}/approve", json={'version': v['version']}), 422)
        # Restore returns it to its previous status, audited.
        info = self.ok(self.trader.post(f"/api/config/strategies/{s['id']}/restore", json={'version': info['version'], 'reason': 'needed again'}))
        self.assertEqual(info['status'], 'ACTIVE')
        self.assertIn('TEST_A', self.codes())
        with self.connect() as db:
            actions = [r['action'] for r in db.execute("SELECT action FROM cfg_audit_log WHERE entity='strategy' AND entity_id=%s ORDER BY id", (s['id'],))]
        self.assertEqual(actions[-2:], ['ARCHIVE', 'RESTORE'])

    def test_rename_code_keeps_links(self):
        s, v = self.strategy('OLD_CODE')
        self.ok(self.trader.put(f"/api/config/strategies/{s['id']}", json={'code': 'NEW_CODE', 'name': 'New', 'version': s['version']}), 422)  # needs a reason
        s2 = self.ok(self.trader.put(f"/api/config/strategies/{s['id']}", json={'code': 'NEW_CODE', 'name': 'New name', 'version': s['version'],
                                                                                'reason': 'clearer naming'}))
        self.assertEqual((s2['code'], s2['name'], s2['id']), ('NEW_CODE', 'New name', s['id']))
        versions = self.ok(self.owner.get(f"/api/config/strategies/{s['id']}/versions"))['items']
        self.assertEqual([x['id'] for x in versions], [v['id']])

    def test_delete_only_never_traded_by_admin_with_typed_code_and_tombstone(self):
        s, v = self.strategy('MISTAKE')
        with self.connect() as db:   # research history: two backtests of its version stay as the trial ledger
            for _ in range(2):
                db.execute("""INSERT INTO tr_backtests(id, strategy_version_id, algorithm, parameters, account_id, broker_symbol, timeframe,
                                  range_from, range_to, settings, metrics, trades, equity, created_by)
                              VALUES (%s,%s,'MA_CROSSOVER','{}',%s,'EURUSD','H1',now()-interval '30 days',now(),'{}','{"sharpe_bar": 0.1}','[]','[]','tom')""",
                           (uuid4(), v['id'], uuid4()))
        self.ok(self.owner.get('/api/strategy-intel/cases'))   # opens the case and writes its first append-only event
        with self.connect() as db:
            self.assertGreater(db.execute('SELECT count(*) AS n FROM si_case_events WHERE strategy_id=%s', (s['id'],)).fetchone()['n'], 0)
        info = self.life(s, self.trader)
        self.assertFalse(info['can_delete'])
        self.assertIn('Admin', info['delete_blocked'])
        body = {'version': s['version'], 'reason': 'created by mistake', 'confirm_code': 'MISTAKE'}
        self.ok(self.trader.request('DELETE', f"/api/config/strategies/{s['id']}", json=body), 403)
        self.ok(self.owner.request('DELETE', f"/api/config/strategies/{s['id']}", json={**body, 'confirm_code': 'WRONG'}), 422)
        self.ok(self.owner.request('DELETE', f"/api/config/strategies/{s['id']}", json={**body, 'reason': 'no'}), 422)
        self.assertTrue(self.life(s)['can_delete'])
        done = self.ok(self.owner.request('DELETE', f"/api/config/strategies/{s['id']}", json=body))
        self.assertEqual((done['deleted'], done['tombstone']['code'], done['tombstone']['versions']), (True, 'MISTAKE', 1))
        self.assertEqual(done['tombstone']['backtests'], 2)
        self.assertNotIn('MISTAKE', self.codes(archived='include'))
        self.ok(self.owner.get(f"/api/config/strategies/{s['id']}/lifecycle"), 404)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM tr_backtests WHERE strategy_version_id=%s', (v['id'],)).fetchone()['n'], 2)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM si_case_events WHERE strategy_id=%s', (s['id'],)).fetchone()['n'], 0)
            self.assertEqual(db.execute("SELECT action FROM cfg_audit_log WHERE entity='strategy' AND entity_id=%s ORDER BY id DESC LIMIT 1",
                                        (s['id'],)).fetchone()['action'], 'DELETE')
            with self.assertRaises(psycopg.errors.RaiseException):   # the tombstone is insert-only
                db.execute('DELETE FROM cfg_strategy_tombstones')
        tombs = self.ok(self.owner.get('/api/config/strategy-tombstones'))['items']
        self.assertEqual([t['code'] for t in tombs], ['MISTAKE'])

    def test_case_events_of_other_strategies_stay_append_only(self):
        a, _ = self.strategy('KEEP_ME')
        self.ok(self.owner.get('/api/strategy-intel/cases'))
        with self.connect() as db:
            self.assertGreater(db.execute('SELECT count(*) AS n FROM si_case_events WHERE strategy_id=%s', (a['id'],)).fetchone()['n'], 0)
            db.execute("SELECT set_config('corei.purge_strategy', %s, true)", (str(uuid4()),))   # another strategy's purge
            with self.assertRaises(psycopg.errors.RaiseException):
                db.execute('DELETE FROM si_case_events WHERE strategy_id=%s', (a['id'],))
        with self.connect() as db, self.assertRaises(psycopg.errors.RaiseException):   # and with no purge at all
            db.execute('DELETE FROM si_case_events WHERE strategy_id=%s', (a['id'],))

    def test_approved_or_run_strategies_cannot_be_deleted_only_archived(self):
        s, v = self.strategy('PROVEN')
        v = self.ok(self.risk.post(f"/api/config/strategy-versions/{v['id']}/approve", json={'version': v['version']}))
        info = self.life(s)
        self.assertFalse(info['can_delete'])
        self.assertIn('approved', info['delete_blocked'])
        self.ok(self.owner.request('DELETE', f"/api/config/strategies/{s['id']}",
                                   json={'version': s['version'], 'reason': 'try to remove', 'confirm_code': 'PROVEN'}), 422)
        # A proposed run blocks archiving until it ends.
        post = lambda path, body: self.ok(self.trader.post('/api/config/' + path, json=body), 201)
        prov = post('providers', {'code': 'BRK', 'name': 'Broker', 'kind': 'BROKER'})
        conn = post('connections', {'provider_id': prov['id'], 'code': 'DEMO_C', 'name': 'DEMO_C', 'platform': 'MT5',
                                    'environment': 'DEMO', 'purpose': 'BOTH', 'settings': MT5})
        acct = post('accounts', {'connection_id': conn['id'], 'code': 'DEMO_1', 'name': 'DEMO_1', 'external_account_id': '12345',
                                 'base_currency': 'USD', 'trading_permission': 'TRADING'})
        xau = post('instruments', {'symbol': 'XAUUSD', 'name': 'Gold', 'asset_class': 'METAL', 'base_currency': 'XAU', 'quote_currency': 'USD',
                                   'price_precision': 2, 'quantity_precision': 2, 'tick_size': '0.01', 'min_quantity': '0.01',
                                   'quantity_step': '0.01', 'contract_size': '100', 'contract_unit': 'oz'})
        mapping = post('mappings', {'connection_id': conn['id'], 'instrument_id': xau['id'], 'broker_symbol': 'XAUUSD', 'usage': 'BOTH'})
        post('deployments', {'strategy_id': s['id'], 'strategy_version_id': v['id'], 'instrument_id': xau['id'], 'account_id': acct['id'],
                              'data_mapping_id': mapping['id']})
        info = self.life(s)
        self.assertFalse(info['can_archive'])
        self.assertIn('run(s)', info['archive_blocked'])
        self.ok(self.trader.post(f"/api/config/strategies/{s['id']}/archive", json={'version': s['version'], 'reason': 'clean up the list'}), 422)

    def test_delete_draft_version(self):
        s, v1 = self.strategy('DRAFTS')
        v2 = self.ok(self.trader.post(f"/api/config/strategies/{s['id']}/versions", json=MA), 201)
        self.ok(self.trader.request('DELETE', f"/api/config/strategy-versions/{v2['id']}", json={'version': v2['version'], 'reason': 'not needed'}))
        left = self.ok(self.owner.get(f"/api/config/strategies/{s['id']}/versions"))['items']
        self.assertEqual([x['id'] for x in left], [v1['id']])
        v1 = self.ok(self.risk.post(f"/api/config/strategy-versions/{v1['id']}/approve", json={'version': v1['version']}))
        self.ok(self.trader.request('DELETE', f"/api/config/strategy-versions/{v1['id']}", json={'version': v1['version'], 'reason': 'try approved'}), 422)
