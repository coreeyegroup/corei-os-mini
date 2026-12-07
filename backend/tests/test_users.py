"""Users, roles and sessions against PostgreSQL (needs COREI_TEST_DATABASE_URL)."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from fastapi import HTTPException
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from corei_os_mini import operator_auth
from corei_os_mini.api import app
from corei_os_mini.operator_auth import hash_password

HEADERS = {'x-corei-request': 'workstation'}
BOOT_PASSWORD = 'server-login-pass-1'


@unittest.skipUnless(os.getenv('COREI_TEST_DATABASE_URL'), 'Set COREI_TEST_DATABASE_URL for PostgreSQL integration tests')
class UsersAndRolesTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['COREI_TEST_DATABASE_URL']
        self.schema = 'test_users_' + uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        with self.connect() as db:
            for path in sorted((Path(__file__).parents[1] / 'sql').glob('[0-9][0-9][0-9]_*.sql')):
                db.execute(path.read_text())
            db.execute("UPDATE cfg_policies SET value='{\"profile\": \"NONE\", \"overrides\": {}}' WHERE key IN ('strategy_evidence', 'risk_minimum')")  # tests before 0.58: no gate; governance tests choose a profile
            db.execute("UPDATE cfg_policies SET value=jsonb_set(value, '{preset}', '\"ALL_OFF\"') WHERE key='setup_gates'")  # tests before 0.59: gates off; gate tests choose
        self.patches = [patch('corei_os_mini.config_store._connect', self.connect),
                        patch.dict(os.environ, {'COREI_OPERATOR_USER': 'Owner', 'COREI_OPERATOR_PASSWORD_HASH': hash_password(BOOT_PASSWORD)})]
        for p in self.patches:
            p.start()
        operator_auth.attempts.clear()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    def connect(self, _=None):
        return psycopg.connect(self.url, options='-c TimeZone=UTC -c search_path=' + self.schema, row_factory=dict_row)

    def client(self):
        return TestClient(app, base_url='https://testserver', headers=HEADERS)

    def sign_in(self, username, password, status=200):
        client = self.client()
        result = client.post('/api/operator/login', json={'username': username, 'password': password})
        self.assertEqual(result.status_code, status, result.text)
        return client, result.json()

    def test_bootstrap_roles_sessions_and_admin_rules(self):
        # Wrong server password on an empty install creates nothing.
        self.sign_in('Owner', 'wrong-password-x', 401)
        owner, body = self.sign_in('Owner', BOOT_PASSWORD)
        self.assertEqual(body['roles'], ['ADMIN', 'OBSERVER', 'RISK_APPROVER', 'TRADING_OPS'])
        self.assertFalse(body['must_change_password'])
        # Bootstrap happens once: the server login no longer works for a second account.
        os.environ['COREI_OPERATOR_USER'] = 'Other'
        self.sign_in('Other', BOOT_PASSWORD, 401)

        # Admin creates an observer and a trader; a password shorter than the Production minimum is refused (no complexity rules).
        weak = owner.post('/api/admin/users', json={'username': 'olga', 'display_name': 'Olga', 'roles': ['OBSERVER'], 'temporary_password': 'a'})
        self.assertEqual(weak.status_code, 422)
        olga = owner.post('/api/admin/users', json={'username': 'Olga', 'display_name': 'Olga Observer', 'roles': ['OBSERVER'],
                                                    'temporary_password': 'Temp-pass-4821-test'}).json()
        self.assertEqual(olga['username'], 'olga')
        self.assertNotIn('password_hash', olga)
        tom = owner.post('/api/admin/users', json={'username': 'tom', 'display_name': 'Tom Trader', 'roles': ['TRADING_OPS'],
                                                   'temporary_password': 'Temp-pass-7310-test'}).json()
        self.assertEqual(owner.post('/api/admin/users', json={'username': 'tom', 'display_name': 'x', 'roles': ['OBSERVER'],
                                                              'temporary_password': 'Temp-pass-7310-test'}).status_code, 409)

        # First sign-in requires a password change before anything else.
        observer, body = self.sign_in('olga', 'Temp-pass-4821-test')
        self.assertTrue(body['must_change_password'])
        self.assertEqual(observer.get('/api/config/providers').status_code, 403)
        self.assertEqual(observer.post('/api/operator/password', json={'current_password': 'nope', 'new_password': 'Observer-pass-91'}).status_code, 422)
        self.assertEqual(observer.post('/api/operator/password', json={'current_password': 'Temp-pass-4821-test', 'new_password': 'Observer-pass-91'}).status_code, 200)
        self.assertEqual(observer.get('/api/config/providers').status_code, 200)

        # Observer reads only.
        provider = {'code': 'ICM', 'name': 'IC Markets', 'kind': 'BROKER'}
        self.assertEqual(observer.post('/api/config/providers', json=provider).status_code, 403)
        self.assertEqual(observer.get('/api/admin/users').status_code, 403)

        # Trading operations changes configuration but cannot turn order sending on.
        trader, _ = self.sign_in('tom', 'Temp-pass-7310-test')
        trader.post('/api/operator/password', json={'current_password': 'Temp-pass-7310-test', 'new_password': 'Trader-pass-552'})
        self.assertEqual(trader.post('/api/config/providers', json=provider).status_code, 201)
        live = {c['environment']: c for c in trader.get('/api/config/execution-controls').json()['items']}['LIVE']
        on = {'trading_enabled': True, 'reason': 'Go live', 'version': live['version'], 'confirm_environment': 'LIVE'}
        self.assertEqual(trader.put('/api/config/execution-controls/LIVE', json=on).status_code, 403)
        # Risk approver (the owner here) has the right, but LIVE also needs the pre-LIVE policy (limits, four-eyes on
        # every LIVE order, a second approver, an alert channel): refused with what is missing.
        refused = owner.put('/api/config/execution-controls/LIVE', json=on)
        self.assertEqual(refused.status_code, 409, refused.text)
        self.assertTrue(refused.json()['detail']['unmet'])
        demo = {c['environment']: c for c in trader.get('/api/config/execution-controls').json()['items']}['DEMO']
        self.assertEqual(owner.put('/api/config/execution-controls/DEMO', json={**on, 'version': demo['version'], 'confirm_environment': 'DEMO'}).status_code, 200)
        # Trading operations may turn it off as a safety action.
        off = {'trading_enabled': False, 'reason': 'Halt trading', 'version': demo['version'] + 1}
        self.assertEqual(trader.put('/api/config/execution-controls/DEMO', json=off).status_code, 200)
        self.assertEqual(observer.put('/api/config/execution-controls/DEMO', json={**off, 'version': demo['version'] + 2}).status_code, 403)

        # Admin cannot change own roles, and the last admin cannot be removed.
        me = next(u for u in owner.get('/api/admin/users').json()['items'] if u['username'] == 'owner')
        self.assertEqual(owner.put(f"/api/admin/users/{me['id']}", json={'display_name': 'Owner', 'roles': ['OBSERVER'], 'status': 'ACTIVE',
                                                                          'version': me['version']}).status_code, 422)

        # Changing a user's roles ends their sessions immediately; disabling blocks sign-in.
        tom_row = next(u for u in owner.get('/api/admin/users').json()['items'] if u['username'] == 'tom')
        changed = owner.put(f"/api/admin/users/{tom['id']}", json={'display_name': 'Tom Trader', 'roles': ['OBSERVER'], 'status': 'ACTIVE',
                                                                     'version': tom_row['version']})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(trader.get('/api/config/providers').status_code, 401)
        self.assertEqual(owner.put(f"/api/admin/users/{tom['id']}", json={'display_name': 'Tom', 'roles': ['OBSERVER'], 'status': 'DISABLED',
                                                                           'version': tom_row['version']}).status_code, 409)
        owner.put(f"/api/admin/users/{tom['id']}", json={'display_name': 'Tom', 'roles': ['OBSERVER'], 'status': 'DISABLED', 'version': changed.json()['version']})
        self.sign_in('tom', 'Trader-pass-552', 401)

        # Password reset: temporary password, forced change, other sessions ended.
        self.assertEqual(owner.post(f"/api/admin/users/{olga['id']}/password", json={'temporary_password': 'Reset-pass-6620-test'}).status_code, 200)
        self.assertEqual(observer.get('/api/config/providers').status_code, 401)
        _, body = self.sign_in('olga', 'Reset-pass-6620-test')
        self.assertTrue(body['must_change_password'])

        # Sign-out ends the session server-side.
        self.assertEqual(owner.post('/api/operator/logout').status_code, 200)
        self.assertEqual(owner.get('/api/config/providers').status_code, 401)

        # Audit covers user changes; no password material is recorded.
        with self.connect() as db:
            audit = db.execute("SELECT action, before_state, after_state FROM cfg_audit_log WHERE entity='user'").fetchall()
        actions = {a['action'] for a in audit}
        for expected in ('BOOTSTRAP_ADMIN', 'CREATE', 'UPDATE', 'SIGN_IN', 'SIGN_IN_FAILED', 'CHANGE_PASSWORD', 'RESET_PASSWORD'):
            self.assertIn(expected, actions)
        self.assertNotIn('pbkdf2', str(audit))

    def test_lockout_after_repeated_failures(self):
        owner, _ = self.sign_in('Owner', BOOT_PASSWORD)
        owner.post('/api/admin/users', json={'username': 'lee', 'display_name': 'Lee', 'roles': ['OBSERVER'], 'temporary_password': 'Temp-pass-1934-test'})
        for _ in range(5):
            self.sign_in('lee', 'wrong-password', 401)
        operator_auth.attempts.clear()
        client = self.client()
        result = client.post('/api/operator/login', json={'username': 'lee', 'password': 'Temp-pass-1934-test'})
        self.assertEqual(result.status_code, 401)
        self.assertIn('locked', result.json()['detail'])
        lee = next(u for u in owner.get('/api/admin/users').json()['items'] if u['username'] == 'lee')
        owner.post(f"/api/admin/users/{lee['id']}/password", json={'temporary_password': 'Unlock-pass-2210'})
        self.sign_in('lee', 'Unlock-pass-2210')


    def test_assigned_observers_cannot_cross_financial_books(self):
        owner, _ = self.sign_in('Owner', BOOT_PASSWORD)
        with self.connect() as db:
            provider, connection, first, second = (uuid4() for _ in range(4))
            db.execute("INSERT INTO cfg_providers (id, code, name, kind) VALUES (%s,'TEST','Test','BROKER')", (provider,))
            db.execute("INSERT INTO cfg_connections (id,provider_id,code,name,platform,environment,purpose,settings) "
                       "VALUES (%s,%s,'CONN','Connection','MT5','DEMO','BOTH','{}')", (connection, provider))
            for account, code in ((first, 'FIRST'), (second, 'SECOND')):
                db.execute("INSERT INTO cfg_accounts (id,connection_id,code,name,external_account_id,base_currency) "
                           "VALUES (%s,%s,%s,%s,%s,'USD')", (account, connection, code, code, code))
        accounts = ((first, second, 'readerone'), (second, first, 'readertwo'))
        for permitted, forbidden, name in accounts:
            payload = {'username': name, 'display_name': name, 'roles': ['OBSERVER'],
                       'temporary_password': 'Synthetic-temp-pass', 'account_scope': [str(permitted)]}
            result = owner.post('/api/admin/users', json=payload)
            self.assertEqual(result.status_code, 201, result.text)
            record = result.json()
            observer, session = self.sign_in(name, payload['temporary_password'])
            self.assertTrue(session['account_scoped'])
            self.assertEqual(observer.get('/api/trading/assigned-books').status_code, 403)
            changed = observer.post('/api/operator/password', json={
                'current_password': payload['temporary_password'], 'new_password': 'Synthetic-personal-pass'})
            self.assertEqual(changed.status_code, 200)
            grants = observer.get('/api/trading/assigned-books').json()['accounts']
            self.assertEqual([row['id'] for row in grants], [str(permitted)])
            self.assertEqual(observer.get('/api/trading/assigned-books', params={'account_id': str(permitted)}).status_code, 200)
            self.assertEqual(observer.get('/api/trading/assigned-books', params={'account_id': str(forbidden)}).status_code, 404)
            for path in ('orders', 'fills', 'portfolio/positions', f'orders/{uuid4()}'):
                self.assertEqual(observer.get(f'/api/trading/{path}').status_code, 403)
            self.assertEqual(observer.post('/api/trading/orders', json={}).status_code, 403)
            self.assertEqual(observer.get('/api/config/audit').status_code, 403)
            # 0.90.1: the option chain (0.88–0.89, merged with this release) is outside an assigned observer's books too
            for path in ('underlyings', 'chain?underlying=NIFTY&expiry=2026-12-29', 'term?underlying=NIFTY', 'participants'):
                self.assertEqual(observer.get(f'/api/oc/{path}').status_code, 403, path)
            self.assertEqual(observer.post('/api/oc/payoff', json={}).status_code, 403)
            changed = owner.put(f"/api/admin/users/{record['id']}", json={
                'display_name': name, 'roles': ['OBSERVER'], 'status': 'ACTIVE',
                'version': record['version'] + 1, 'account_scope': []})
            self.assertEqual(changed.status_code, 200, changed.text)
            self.assertEqual(observer.get('/api/trading/assigned-books').status_code, 401)
            observer, _ = self.sign_in(name, 'Synthetic-personal-pass')
            self.assertEqual(observer.get('/api/trading/assigned-books').json()['accounts'], [])


    def test_legacy_short_password_can_sign_in_and_change_but_cannot_step_up(self):
        with self.connect() as db:
            db.execute("INSERT INTO cfg_users (id, username, display_name, password_hash, roles, must_change_password) "
                       "VALUES (%s, 'legacyops', 'Legacy', %s, ARRAY['TRADING_OPS'], false)",
                       (uuid4(), hash_password('short-test')))
        operator, session = self.sign_in('legacyops', 'short-test')
        self.assertEqual(session['password_min'], 15)
        self.assertEqual(operator.post('/api/operator/reauth', json={'password': 'short-test'}).status_code, 409)
        real = {'current_password': 'short-test', 'new_password': 'Long-synthetic-password'}
        self.assertEqual(operator.post('/api/operator/password', json=real).status_code, 200)
        self.assertEqual(operator.post('/api/operator/reauth', json={'password': real['new_password']}).status_code, 200)

    def key_file(self):
        import tempfile
        d = tempfile.mkdtemp()
        key = Path(d) / 'k'
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
        return key

    def test_two_factor_sign_in_step_up_recovery_and_policy(self):
        """S-8.3: authenticator-app codes (TOTP, RFC 6238). Enrolled users give a code at sign-in and when confirming a
        sensitive action; a code works once; recovery codes work once; an administrator can require it for the
        privileged roles and reset a user's enrolment (with a reason). The secret is stored encrypted."""
        from corei_os_mini import mfa
        clock = [1_800_000_000.0]
        self.patches.append(patch('corei_os_mini.mfa._now', lambda: clock[0]))
        self.patches.append(patch.dict(os.environ, {'COREI_BROKER_KEY_FILE': str(self.key_file())}))
        for p in self.patches[-2:]:
            p.start()
        owner, _ = self.sign_in('Owner', BOOT_PASSWORD)
        start = owner.post('/api/operator/mfa/start').json()
        self.assertTrue(start['uri'].startswith('otpauth://totp/COREI:owner?secret='), start['uri'])
        self.assertEqual(owner.post('/api/operator/mfa/confirm', json={'code': '000000'}).status_code, 422)
        done = owner.post('/api/operator/mfa/confirm', json={'code': mfa.totp(start['secret'], clock[0])})
        self.assertEqual(done.status_code, 200, done.text)
        recovery = done.json()['recovery_codes']
        self.assertEqual(len(recovery), 10)
        with self.connect() as db:
            row = db.execute("SELECT * FROM cfg_users WHERE username='owner'").fetchone()
        self.assertNotIn(start['secret'].encode(), bytes(row['mfa_secret']), 'the secret is stored encrypted')
        self.assertTrue(row['mfa_enabled_at'])
        # Sign-in now needs the code; the code just used cannot be used again.
        refused = self.client().post('/api/operator/login', json={'username': 'Owner', 'password': BOOT_PASSWORD})
        self.assertEqual((refused.status_code, refused.json()['detail']['code']), (401, 'MFA_REQUIRED'))
        self.sign_in_code = lambda code, status=200: self.client().post('/api/operator/login', json={'username': 'Owner', 'password': BOOT_PASSWORD, 'code': code})
        self.assertEqual(self.sign_in_code(mfa.totp(start['secret'], clock[0])).status_code, 401, 'a code works once')
        clock[0] += 30
        good = self.sign_in_code(mfa.totp(start['secret'], clock[0]))
        self.assertEqual(good.status_code, 200, good.text)
        # A recovery code signs in once.
        self.assertEqual(self.sign_in_code(recovery[0]).status_code, 200)
        self.assertEqual(self.sign_in_code(recovery[0]).status_code, 401)
        # Step-up: password alone is not enough for an enrolled user.
        operator_auth.attempts.clear()   # the per-minute sign-in limit is not under test here
        owner = self.client()
        clock[0] += 30
        owner.post('/api/operator/login', json={'username': 'Owner', 'password': BOOT_PASSWORD, 'code': mfa.totp(start['secret'], clock[0])})
        self.assertEqual(owner.post('/api/operator/reauth', json={'password': BOOT_PASSWORD}).status_code, 401)
        clock[0] += 30
        self.assertEqual(owner.post('/api/operator/reauth', json={'password': BOOT_PASSWORD, 'code': mfa.totp(start['secret'], clock[0])}).status_code, 200)
        # Policy: privileged roles must enrol before anything else.
        tom = owner.post('/api/admin/users', json={'username': 'tom', 'display_name': 'Tom', 'roles': ['TRADING_OPS'],
                                                   'temporary_password': 'Temp-pass-7310-test'}).json()
        olga = owner.post('/api/admin/users', json={'username': 'olga', 'display_name': 'Olga', 'roles': ['OBSERVER'],
                                                    'temporary_password': 'Temp-pass-4821-test'}).json()
        with self.connect() as db:
            db.execute("UPDATE cfg_users SET must_change_password=false WHERE username IN ('tom', 'olga')")
            db.execute("UPDATE cfg_policies SET value='true' WHERE key='mfa_required_privileged'")
        operator_auth.attempts.clear()
        tc, body = self.sign_in('tom', 'Temp-pass-7310-test')
        self.assertTrue(body['mfa_setup_required'])
        self.assertEqual(tc.get('/api/config/providers').status_code, 403)
        self.assertEqual(tc.post('/api/operator/mfa/start').status_code, 200, 'enrolment stays open')
        oc, body = self.sign_in('olga', 'Temp-pass-4821-test')
        self.assertFalse(body['mfa_setup_required'], 'observers are not privileged')
        # An administrator resets an enrolment (lost phone), with a reason; audited.
        tom_secret = tc.post('/api/operator/mfa/start').json()['secret']
        self.assertEqual(tc.post('/api/operator/mfa/confirm', json={'code': mfa.totp(tom_secret, clock[0])}).status_code, 200)
        self.assertEqual(owner.post(f"/api/admin/users/{tom['id']}/mfa-reset", json={'reason': 'lost phone, verified by call'}).status_code, 200)
        with self.connect() as db:
            row = db.execute("SELECT mfa_secret, mfa_enabled_at FROM cfg_users WHERE username='tom'").fetchone()
            actions = {r['action'] for r in db.execute("SELECT action FROM cfg_audit_log WHERE action LIKE 'MFA%'").fetchall()}
        self.assertEqual((row['mfa_secret'], row['mfa_enabled_at']), (None, None))
        self.assertTrue({'MFA_ENABLED', 'MFA_RESET', 'MFA_RECOVERY_USED'} <= actions, actions)
        # The owner turns their own off with password and code.
        clock[0] += 30
        self.assertEqual(owner.post('/api/operator/mfa/disable', json={'password': BOOT_PASSWORD, 'code': mfa.totp(start['secret'], clock[0])}).status_code, 200)

    def test_key_rotation_re_encrypts_two_factor_secrets(self):
        """scripts/rotate-credential-key.py re-encrypts the two-factor secrets with every other secret: after a rotation,
        an enrolled operator still signs in with the app."""
        import importlib.util
        from corei_os_mini import mfa
        key = self.key_file()
        clock = [1_800_000_000.0]
        for p in (patch('corei_os_mini.mfa._now', lambda: clock[0]), patch.dict(os.environ, {'COREI_BROKER_KEY_FILE': str(key)})):
            self.patches.append(p)
            p.start()
        owner, _ = self.sign_in('Owner', BOOT_PASSWORD)
        secret = owner.post('/api/operator/mfa/start').json()['secret']
        self.assertEqual(owner.post('/api/operator/mfa/confirm', json={'code': mfa.totp(secret, clock[0])}).status_code, 200)
        spec = importlib.util.spec_from_file_location('rotate', Path(__file__).parents[2] / 'scripts' / 'rotate-credential-key.py')
        rotate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rotate)
        new = os.urandom(32)
        count = rotate.rotate(f"{self.url}{'&' if '?' in self.url else '?'}options=-csearch_path%3D{self.schema}", key.read_bytes(), new, False)
        self.assertGreaterEqual(count, 1)
        key.write_bytes(new)
        clock[0] += 30
        signed = self.client().post('/api/operator/login', json={'username': 'Owner', 'password': BOOT_PASSWORD, 'code': mfa.totp(secret, clock[0])})
        self.assertEqual(signed.status_code, 200, signed.text)

    def test_compromised_password_check(self):
        """S-8.3: with the policy on, a password found in breach corpora (k-anonymity range lookup) is refused."""
        owner, _ = self.sign_in('Owner', BOOT_PASSWORD)
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='true' WHERE key='password_breach_check'")
        with patch('corei_os_mini.mfa.breach_count', lambda pw: 3 if pw == 'Password-123456789' else 0):
            bad = owner.post('/api/operator/password', json={'current_password': BOOT_PASSWORD, 'new_password': 'Password-123456789'})
            self.assertEqual(bad.status_code, 422)
            self.assertIn('breach', bad.text)
            self.assertEqual(owner.post('/api/operator/password', json={'current_password': BOOT_PASSWORD, 'new_password': 'Fresh-long-phrase-7781'}).status_code, 200)


def test_account_scope_defaults_to_global_and_empty_scope_denies_access():
    account, outside = uuid4(), uuid4()
    global_user = operator_auth.Principal('operator', frozenset({'OBSERVER'}))
    observer = operator_auth.Principal('operator', frozenset({'OBSERVER'}), account_scope=frozenset({account}))
    empty = operator_auth.Principal('operator', frozenset({'OBSERVER'}), account_scope=frozenset())
    assert operator_auth.scoped_accounts(global_user) is None
    assert operator_auth.scoped_accounts(observer) == [account]
    assert operator_auth.scoped_accounts(empty) == []
    for action, status in ((lambda: operator_auth.scoped_accounts(observer, outside), 404),
                           (lambda: operator_auth.current_user(observer), 403)):
        with unittest.TestCase().assertRaises(HTTPException) as refused:
            action()
        assert refused.exception.status_code == status


if __name__ == '__main__':
    unittest.main()
