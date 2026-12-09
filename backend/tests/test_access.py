"""Organisations and access (1.33.0, DEC-182) end to end: sign-up gated by onboarding modes; an individual's organisation
with its own accounts; row-level security keeping organisations apart (checked with a non-superuser database role, as
in production); rows filled with their organisation from the parent record; the developer (platform) login entering
any organisation under OPEN / NOTIFY / CONSENT transparency, every entry logged; the platform gate and the shared
catalogue; firm roles with second-person approval, separation of duties, direct mode and end dates; delegations scoped
to named accounts; the decision function's layers; self-approval modes; suspension; the classic roles mirrored as grants."""
from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient

tmd = importlib.import_module('test_market_data') if importlib.util.find_spec('test_market_data') else importlib.import_module('tests.test_market_data')
from corei_os_mini import config_store as store, platform_mode  # noqa: E402
from corei_os_mini.access import context  # noqa: E402
from corei_os_mini.api import app  # noqa: E402

A = '/api/access'
UTC = timezone.utc
ROLE = 'corei_rls_test'


class Access(tmd.MarketData):
    test_plans_estimate_controls_and_jobs = None

    def setUp(self):
        super().setUp()
        self.rls = False
        with psycopg.connect(self.url, autocommit=True) as admin:
            if not admin.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (ROLE,)).fetchone():
                admin.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER').format(sql.Identifier(ROLE)))
            for stmt in ('GRANT USAGE ON SCHEMA {s} TO {r}', 'GRANT ALL ON ALL TABLES IN SCHEMA {s} TO {r}',
                         'GRANT ALL ON ALL SEQUENCES IN SCHEMA {s} TO {r}', 'GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {s} TO {r}'):
                admin.execute(sql.SQL(stmt).format(s=sql.Identifier(self.schema), r=sql.Identifier(ROLE)))
        self.extra = []

    def tearDown(self):
        for c in self.extra:
            c.close()
        super().tearDown()

    def connect(self, _=None):
        db = super().connect()
        if getattr(self, 'rls', False):
            db.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(ROLE)))
        return db

    def raw(self):
        return super().connect()

    def client(self, username=None):
        c = TestClient(app, base_url='https://testserver', headers=tmd.HEADERS)
        self.extra.append(c)
        if username:
            self.assertEqual(c.post('/api/operator/login', json={'username': username, 'password': tmd.PASSWORD}).status_code, 200)
        return c

    def setting(self, client, key, value):
        cur = self.ok(client.get(f'{A}/platform/settings'))['settings'][key]
        return self.ok(client.put(f'{A}/platform/settings/{key}', json={'value': value, 'version': cur['version'], 'reason': 'test setting'}))

    def signup(self, username, kind='INDIVIDUAL', **kw):
        return self.client().post(f'{A}/signup', json={'kind': kind, 'username': username, 'display_name': username.title(), 'password': tmd.PASSWORD,
                                                       'jurisdiction': 'GLOBAL', **kw})

    def open_public(self):
        ob = self.ok(self.alice.get(f'{A}/platform/settings'))['settings']['onboarding']['value']
        self.setting(self.alice, 'onboarding', ob | {'public_individuals': True, 'public_firms': True})

    def account_in(self, client, code, provider_id):
        conn = self.ok(client.post('/api/config/connections', json={
            'provider_id': provider_id, 'code': code + '_C', 'name': code, 'platform': 'MT5', 'environment': 'DEMO', 'purpose': 'BOTH',
            'settings': {'server_name': 'Srv', 'access_points': [{'name': 'a', 'host': '198.51.100.20', 'port': 443}]}}), 201)
        return self.ok(client.post('/api/config/accounts', json={'connection_id': conn['id'], 'code': code, 'name': code,
                                                                 'external_account_id': str(abs(hash(code)) % 10**6), 'base_currency': 'USD'}), 201)

    # ---------- individuals, isolation, the developer login ----------

    def test_individual_isolation_and_platform_access(self):
        self.ok(self.signup('carol'), 403)                                       # public sign-up is off by default
        self.open_public()
        out = self.ok(self.signup('carol'), 201)
        self.assertEqual(out['mode'], 'public_individuals')
        self.ok(self.signup('carol'), 409)
        carol = self.client('carol')
        me = self.ok(carol.get(f'{A}/me'))
        self.assertEqual((me['tenant']['kind'], me['platform']), ('INDIVIDUAL', False))
        self.assertTrue({'ADMIN', 'TRADING_OPS', 'RISK_APPROVER'} <= set(me['classic_roles']), 'owner of her own organisation')
        # the shared catalogue: carol cannot add a provider; the platform (home) can
        self.ok(carol.post('/api/config/providers', json={'code': 'IBKR', 'name': 'Interactive Brokers', 'kind': 'BROKER'}), 403)
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'IBKR', 'name': 'Interactive Brokers', 'kind': 'BROKER'}), 201)
        mine = self.account_in(carol, 'CAROL_1', prov['id'])
        home = self.account_in(self.alice, 'HOME_1', prov['id'])
        with self.raw() as db:
            tid = db.execute('SELECT tenant_id FROM cfg_accounts WHERE id=%s', (mine['id'],)).fetchone()['tenant_id']
            conn_tid = db.execute('SELECT tenant_id FROM cfg_connections WHERE code=%s', ('CAROL_1_C',)).fetchone()['tenant_id']
        self.assertEqual(str(tid), me['tenant']['id'], 'rows take the organisation of the request / parent')
        self.assertEqual(str(conn_tid), me['tenant']['id'])
        # row-level security, as production runs it (not a superuser)
        self.rls = True
        codes = lambda c: {a['code'] for a in self.ok(c.get('/api/config/accounts'))['items']}  # noqa: E731
        self.assertEqual(codes(carol), {'CAROL_1'})
        self.assertNotIn('CAROL_1', codes(self.alice))
        self.ok(carol.get(f"/api/config/accounts/{home['id']}"), 404)
        # platform-wide screens
        self.ok(carol.get('/api/infra/health'), 403)
        self.ok(carol.put('/api/config/policies/mfa_required_privileged', json={'value': True, 'version': 1, 'reason': 'no'}), 403)
        self.ok(carol.get('/api/admin/users'), 403)
        # the developer login: appoint, then enter carol's organisation (individuals default to NOTIFY)
        with self.raw() as db:
            aid = db.execute("SELECT id FROM cfg_users WHERE username='alice'").fetchone()['id']
        self.ok(self.alice.put(f'{A}/platform/users/{aid}/platform-roles', json={'platform_roles': ['PLATFORM_OWNER'], 'reason': 'developer login'}))
        self.ok(self.alice.post(f'{A}/switch', json={'tenant_id': me['tenant']['id']}), 422)   # a reason is required
        sw = self.ok(self.alice.post(f'{A}/switch', json={'tenant_id': me['tenant']['id'], 'reason': 'help carol connect'}))
        self.assertEqual((sw['via_platform'], sw['transparency']), (True, 'NOTIFY'))
        self.assertEqual(codes(self.alice), {'CAROL_1'}, 'inside carol\'s organisation with every access')
        notices = self.ok(carol.get(f'{A}/notices'))
        self.assertTrue(any(n['kind'] == 'PLATFORM_ACCESS' for n in notices['items']))
        self.assertEqual(notices['access_log'][0]['actor'], 'alice')
        self.ok(self.alice.post(f'{A}/switch', json={'tenant_id': str(context.HOME)}))
        self.assertIn('HOME_1', codes(self.alice))
        # CONSENT: carol requires consent; entering needs it (or an emergency, which notifies)
        self.ok(carol.put(f'{A}/settings', json={'settings': {'transparency': 'CONSENT'}, 'reason': 'ask me first'}))
        self.ok(self.alice.post(f'{A}/switch', json={'tenant_id': me['tenant']['id'], 'reason': 'routine check'}), 409)
        req = self.ok(self.alice.post(f'{A}/platform/consents', json={'tenant_id': me['tenant']['id'], 'reason': 'routine check', 'minutes': 30}), 201)
        self.ok(carol.post(f"{A}/consents/{req['id']}/decision", json={'approve': True}))
        self.ok(self.alice.post(f'{A}/switch', json={'tenant_id': me['tenant']['id'], 'reason': 'routine check'}))
        log = self.ok(self.alice.get(f'{A}/platform/access-log'))['items']
        self.assertTrue({'ENTER', 'CONSENT_REQUEST', 'CONSENT_APPROVED'} <= {x['action'] for x in log})
        with self.raw() as db, self.assertRaises(psycopg.errors.RaiseException):
            db.execute('DELETE FROM org_access_log')   # insert-only, even for the database owner
        # suspension makes the organisation read-only for its own people
        self.ok(self.alice.post(f'{A}/switch', json={'tenant_id': str(context.HOME)}))
        self.ok(self.alice.put(f"{A}/platform/tenants/{me['tenant']['id']}", json={'status': 'SUSPENDED', 'reason': 'unpaid'}))
        self.ok(carol.post('/api/config/providers', json={'code': 'X', 'name': 'X', 'kind': 'BROKER'}), 423)
        self.ok(carol.get('/api/config/accounts'))

    # ---------- firms: duties, approval, separation of duties, end dates ----------

    def test_firm_roles_second_person_sod_and_end_dates(self):
        self.open_public()
        self.ok(self.signup('dave', kind='FIRM', organisation='Dave Capital'), 201)
        dave = self.client('dave')
        me = self.ok(dave.get(f'{A}/me'))
        self.assertEqual(me['tenant']['kind'], 'FIRM')
        m = self.ok(dave.post(f'{A}/members', json={'username': 'erin', 'password': tmd.PASSWORD}), 201)
        f = self.ok(dave.post(f'{A}/members', json={'username': 'frank', 'password': tmd.PASSWORD}), 201)
        with self.raw() as db:   # members added with a temporary password change it at first sign-in (covered in test_users)
            db.execute("UPDATE cfg_users SET must_change_password=false WHERE username IN ('erin', 'frank')")
            db.commit()
        g = self.ok(dave.post(f'{A}/grants', json={'membership_id': m['membership']['id'], 'role_code': 'TRADER', 'reason': 'desk'}), 201)
        self.assertEqual(g['status'], 'PROPOSED', 'firms approve grants with a second person by default')
        self.ok(dave.post(f"{A}/grants/{g['id']}/decision", json={'approve': True}), 409)      # own proposal
        # direct mode (a small firm's choice) activates at once
        self.ok(dave.put(f'{A}/settings', json={'settings': {'grant_approval': 'DIRECT'}, 'reason': 'small firm'}))
        sec = self.ok(dave.post(f'{A}/grants', json={'membership_id': f['membership']['id'], 'role_code': 'SECURITY_OFFICER'}), 201)
        self.assertEqual(sec['status'], 'ACTIVE')
        self.ok(dave.put(f'{A}/settings', json={'settings': {'grant_approval': 'SECOND_PERSON'}, 'reason': 'grown'}))
        frank = self.client('frank')
        self.ok(dave.post(f'{A}/grants/{g["id"]}/decision', json={'approve': True}), 409)
        self.assertEqual(self.ok(frank.post(f"{A}/grants/{g['id']}/decision", json={'approve': True}))['status'], 'ACTIVE')
        # separation of duties: firms start with WARN pairs; a BLOCK rule refuses
        sod = {(r['role_a'], r['role_b']): r for r in self.ok(dave.get(f'{A}/sod'))['items']}
        self.assertEqual(sod[('TRADER', 'RISK_MANAGER')]['mode'], 'WARN')
        warned = self.ok(dave.post(f'{A}/grants', json={'membership_id': m['membership']['id'], 'role_code': 'RISK_MANAGER'}), 201)
        self.assertIn('TRADER', warned['sod_note'])
        self.ok(dave.post(f"{A}/grants/{warned['id']}/end", json={'reason': 'not this one'}))
        self.ok(dave.post(f'{A}/sod', json={'role_a': 'TRADER', 'role_b': 'COMPLIANCE', 'mode': 'BLOCK', 'note': 'no'}), 201)
        self.ok(dave.post(f'{A}/grants', json={'membership_id': m['membership']['id'], 'role_code': 'COMPLIANCE'}), 409)
        # erin trades now; when the grant's end date passes, she does not
        erin = self.client('erin')
        self.assertTrue(self.ok(erin.get(f'{A}/decide', params={'permission': 'trading.order.place'}))['allowed'])
        d = self.ok(erin.get(f'{A}/decide', params={'permission': 'risk.limit.edit'}))
        self.assertEqual((d['allowed'], d['layers'][-1]['layer']), (False, 'grant'))
        d = self.ok(erin.get(f'{A}/decide', params={'permission': 'trading.live'}))   # sensitive: firms require two-factor sign-in
        self.assertEqual((d['allowed'], d['layers'][-1]['layer']), (False, 'membership'))
        self.assertIn('two-factor', d['reason'])
        with self.raw() as db:
            db.execute("UPDATE org_grants SET starts_at=now() - interval '2 days', ends_at=now() - interval '1 day' WHERE id=%s", (g['id'],))
            db.commit()
        self.assertFalse(self.ok(erin.get(f'{A}/decide', params={'permission': 'trading.order.place'}))['allowed'])
        # custom roles and catalogue
        self.ok(dave.put(f'{A}/roles/DESK_HEAD', json={'name': 'Desk head', 'permissions': ['org.view', 'trading.operate', 'platform.database']}), 422)
        role = self.ok(dave.put(f'{A}/roles/DESK_HEAD', json={'name': 'Desk head', 'permissions': ['org.view', 'trading.operate', 'risk.view']}))
        self.assertEqual(role['code'], 'DESK_HEAD')
        roles = self.ok(dave.get(f'{A}/roles'))
        self.assertEqual(roles['duty_set'], 'FULL')
        self.assertIn('PORTFOLIO_MANAGER', roles['offered'])
        # erin is not an admin: she cannot manage members
        self.ok(erin.post(f'{A}/members', json={'username': 'zed', 'password': tmd.PASSWORD}), 403)

    # ---------- delegations (family / delegate trader) ----------

    def test_delegation_is_scoped_to_named_accounts(self):
        self.open_public()
        self.ok(self.signup('gina'), 201)
        self.ok(self.signup('hank'), 201)
        gina, hank = self.client('gina'), self.client('hank')
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'BIN', 'name': 'Binance', 'kind': 'BROKER'}), 201)
        a1, a2 = self.account_in(gina, 'GINA_1', prov['id']), self.account_in(gina, 'GINA_2', prov['id'])
        self.ok(gina.post(f'{A}/delegations', json={'username': 'hank', 'account_ids': [a1['id']], 'access': 'VIEW'}), 201)
        orgs = self.ok(hank.get(f'{A}/me'))['organisations']
        g_org = next(o for o in orgs if o['code'] == 'P-GINA')
        self.ok(hank.post(f'{A}/switch', json={'tenant_id': g_org['id']}))
        me = self.ok(hank.get(f'{A}/me'))
        self.assertEqual(me['classic_roles'], ['OBSERVER'])
        ok1 = self.ok(hank.get(f'{A}/decide', params={'permission': 'account.view', 'account_id': a1['id']}))
        no2 = self.ok(hank.get(f'{A}/decide', params={'permission': 'account.view', 'account_id': a2['id']}))
        self.assertEqual((ok1['allowed'], no2['allowed'], no2['layers'][-1]['layer']), (True, False, 'scope'))
        self.assertFalse(self.ok(hank.get(f'{A}/decide', params={'permission': 'trading.order.place', 'account_id': a1['id']}))['allowed'])
        with self.raw() as db:
            from corei_os_mini.access import service as svc
            self.assertFalse(svc.can_trade_account(db, 'hank', a1['id']))

    # ---------- invitations, onboarding per mode ----------

    def test_invitations_and_onboarding_modes(self):
        self.ok(self.signup('ivan', kind='FIRM'), 403)
        inv = self.ok(self.alice.post(f'{A}/invites', json={'purpose': 'JOIN', 'role_code': 'AUDITOR'}), 201)
        self.ok(self.signup('ivan', invite_code='not-a-code'), 403)
        out = self.ok(self.signup('ivan', invite_code=inv['code']), 201)
        self.assertEqual((out['mode'], out['tenant_id']), ('in_house', str(context.HOME)))
        ivan = self.client('ivan')
        self.assertEqual(self.ok(ivan.get(f'{A}/me'))['classic_roles'], ['OBSERVER'])
        self.ok(self.signup('ivan2', invite_code=inv['code']), 403)          # used once
        firm = self.ok(self.alice.post(f'{A}/invites', json={'purpose': 'NEW_FIRM'}), 201)
        self.assertEqual(self.ok(self.signup('judy', kind='FIRM', organisation='Judy LLP', invite_code=firm['code']), 201)['mode'], 'invited_firms')
        ob = self.ok(self.alice.get(f'{A}/platform/settings'))['settings']['onboarding']['value']
        self.setting(self.alice, 'onboarding', ob | {'public_individuals': True, 'by_jurisdiction': {'IN': {'public_individuals': False}}})
        self.ok(self.signup('kiran', jurisdiction='IN'), 403)
        self.ok(self.signup('kate', jurisdiction='GB'), 201)

    # ---------- self-approval modes, classic mirror ----------

    def test_self_approval_modes_and_classic_mirror(self):
        self.open_public()
        self.ok(self.signup('lena'), 201)
        lena = self.client('lena')
        tid = self.ok(lena.get(f'{A}/me'))['tenant']['id']
        with context.as_tenant(tid), store.transaction('write') as db:
            self.assertFalse(platform_mode.second_person_ok(db, 'lena', 'lena'))
        self.ok(lena.put(f'{A}/settings', json={'settings': {'self_approval': {'mode': 'COOLING_OFF', 'cooling_off_minutes': 15}}, 'reason': 'solo'}))
        with context.as_tenant(tid), store.transaction('write') as db:
            self.assertFalse(platform_mode.second_person_ok(db, 'lena', 'lena', since=datetime.now(UTC)))
            self.assertTrue(platform_mode.second_person_ok(db, 'lena', 'lena', since=datetime.now(UTC) - timedelta(minutes=20)))
        self.ok(lena.put(f'{A}/settings', json={'settings': {'self_approval': {'mode': 'DAILY_REVIEW'}}, 'reason': 'solo'}))
        with context.as_tenant(tid), store.transaction('write') as db:
            self.assertTrue(platform_mode.second_person_ok(db, 'lena', 'lena', subject='activate x'))
        items = self.ok(lena.get(f'{A}/notices'))['self_approvals']
        self.assertEqual({i['mode'] for i in items}, {'COOLING_OFF', 'DAILY_REVIEW'})
        self.ok(lena.post(f"{A}/self-approvals/{items[0]['id']}/review"), 409)  # a second person reviews
        # a ceiling the platform sets cannot be loosened by an organisation
        ceil = self.ok(self.alice.get(f'{A}/platform/settings'))['settings']['ceilings']['value']
        self.setting(self.alice, 'ceilings', ceil | {'self_approval_modes': ['SECOND_PERSON']})
        self.ok(lena.put(f'{A}/settings', json={'settings': {'self_approval': {'mode': 'DAILY_REVIEW'}}, 'reason': 'again'}), 409)
        # the classic roles of people who existed before organisations become LEGACY grants (migration re-run)
        with self.raw() as db:
            db.execute((Path(__file__).parents[1] / 'sql' / '105_tenants_access.sql').read_text())
            rows = db.execute("SELECT g.role_code FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id "
                              "WHERE u.username='bob' AND g.origin='LEGACY' AND g.status='ACTIVE'").fetchall()
            db.commit()
        self.assertEqual({r['role_code'] for r in rows}, {'ADMIN', 'TRADING_OPS', 'RISK_APPROVER'})
        cat = self.ok(self.bob.get(f'{A}/catalogue'))
        self.assertTrue({'OWNER', 'FIRM_ADMIN', 'PORTFOLIO_MANAGER', 'COMPLIANCE', 'OPERATIONS', 'AUDITOR'} <= {t['code'] for t in cat['templates']})
        self.assertIn('IN', {j['code'] for j in cat['jurisdictions']})
