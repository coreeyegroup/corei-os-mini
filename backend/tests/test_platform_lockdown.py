"""Platform lock-down (1.39.0, DEC-191): a customer owner cannot reach installation-wide actions.

The audit of an individual's login (11 Dec 2026) found that an owner of a personal organisation could switch the whole
installation between Production and Development, reach the order-sending master switch, read the bridge tunnel and
write watchlists every organisation saw. This test signs in as such an owner and calls every route the platform gate
lists (gate.PLATFORM_ONLY) — each must be refused — and checks the per-organisation data, the organisation's own order
switch, the fixed invitation login, the owner repair and login renaming."""
from __future__ import annotations

import importlib
import importlib.util
import re

from fastapi import HTTPException

ta = importlib.import_module('test_access') if importlib.util.find_spec('test_access') else importlib.import_module('tests.test_access')
tmd = ta.tmd
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.access import gate, people  # noqa: E402

A = ta.A
DUMMY = '00000000-0000-0000-0000-00000000abcd'


class PlatformLockdown(ta.Access):
    test_individual_isolation_and_platform_access = None
    test_firm_roles_second_person_sod_and_end_dates = None
    test_delegation_is_scoped_to_named_accounts = None
    test_invitations_and_onboarding_modes = None
    test_self_approval_modes_and_classic_mirror = None

    def login(self, username, password=None):
        from corei_os_mini import operator_auth
        operator_auth.attempts.clear()
        c = self.client()
        r = c.post('/api/operator/login', json={'username': username, 'password': password or tmd.PASSWORD})
        return c, r

    def individual(self):
        out = self.ok(self.alice.post(f'{A}/platform/organisations', json={
            'kind': 'INDIVIDUAL', 'name': 'Somashekar NS', 'jurisdiction': 'IN', 'base_currency': 'INR', 'owner_username': 'somashekarns',
            'owner_name': 'Somashekar NS', 'invite': True, 'plan': 'STANDARD', 'live_trading': True}), 201)
        code = out['invitation_code']
        details = self.ok(self.client().get(f'{A}/signup/invite', params={'code': code}))
        self.assertEqual(details['login'], 'somashekarns', 'the invitation names the login the developer chose')
        bad = self.signup('somashwkarns', invite_code=code)
        self.assertEqual(bad.status_code, 422, 'a different (mistyped) login is refused')
        self.ok(self.signup('somashekarns', invite_code=code), 201)
        return out['organisation']['id']

    def test_customer_owner_is_refused_every_installation_wide_action(self):
        tid = self.individual()
        with self.raw() as db:
            kind = db.execute("SELECT m.kind FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE u.username='somashekarns'").fetchone()['kind']
        self.assertEqual(kind, 'OWNER', 'an invited owner is stored as owner')
        owner, r = self.login('somashekarns')
        self.assertEqual(r.status_code, 200)
        checked = 0
        from corei_os_mini.access import routes as access_routes
        for row in access_routes.routes_table():
            method, path = row['method'], row['path']
            if gate.platform_only(method, path):
                url = re.sub(r'\{[^}]+\}', DUMMY if 'id' in path else 'DEMO', path)
                resp = owner.request(method, url, json=None if method == 'GET' else {})
                self.assertIn(resp.status_code, (401, 403), f'{method} {path} must be refused for a customer owner: {resp.status_code} {resp.text[:120]}')
                checked += 1
        self.assertGreater(checked, 25, 'the sweep reached the installation-wide routes')
        # the developer still reaches them
        self.ok(self.alice.get('/api/config/update'))
        # problems that belong to the platform are not shown to the customer; the screens know who is looking
        ov = self.ok(owner.get('/api/config/overview'))
        self.assertFalse(ov['platform'])
        self.assertFalse({a['area'] for a in ov['attention']} & {'Backups', 'LIVE readiness', 'Data integrity'})
        self.assertTrue(self.ok(self.alice.get('/api/config/overview'))['platform'])
        # the permission map tells the truth
        rows = {(r['method'], r['path']): r for r in self.ok(owner.get(f'{A}/endpoints'))['items']}
        self.assertFalse(rows[('PUT', '/api/config/platform-mode')]['you'])
        self.assertTrue(rows[('PUT', '/api/config/platform-mode')]['platform_only'])
        self.assertIsNotNone(tid)

    def test_customer_data_is_their_own_and_the_order_switch_is_theirs(self):
        tid = self.individual()
        owner, _ = self.login('somashekarns')
        self.ok(owner.post('/api/intel/watchlists', json={'name': 'My NIFTY list', 'items': []}), 201)
        mine = [w['name'] for w in self.ok(owner.get('/api/intel/watchlists'))['items']]
        self.assertIn('My NIFTY list', mine)
        with self.raw() as db:
            row = db.execute("SELECT tenant_id FROM intel_watchlists WHERE name='My NIFTY list'").fetchone()
        self.assertEqual(str(row['tenant_id']), str(tid), "a customer's watchlist belongs to their organisation (row security hides it from others)")
        self.ok(self.alice.post('/api/intel/watchlists', json={'name': 'My NIFTY list', 'items': []}), 201)   # same name, other organisation
        # the organisation's own order switch (the platform's master switch is the platform's)
        self.ok(owner.put(f'{A}/settings', json={'settings': {'orders_paused': {'DEMO': True, 'LIVE': False}}, 'reason': 'stop my demo orders'}))
        self.ok(owner.put(f'{A}/settings', json={'settings': {'orders_paused': {'DEMO': 'yes'}}, 'reason': 'bad'}), 422)
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        acc = self.account_in(owner, 'SOMA_1', prov['id'])
        with store.transaction('read') as db:
            with self.assertRaises(HTTPException) as e:
                people.org_may_place(db, acc['id'])
        self.assertIn('stopped its own DEMO orders', e.exception.detail)
        self.assertEqual(self.ok(owner.get(f'{A}/settings'))['effective']['orders_paused'], {'DEMO': True, 'LIVE': False})
        self.assertIsNotNone(tid)

    def test_login_rename_by_platform_and_owner(self):
        self.individual()
        users = {u['username']: u for u in self.ok(self.alice.get(f'{A}/platform/users'))['items']}
        uid = users['somashekarns']['id']
        owner, _ = self.login('somashekarns')
        self.ok(self.alice.post(f'{A}/platform/users/{uid}/rename', json={'new_login': 'Bad Name!', 'reason': 'typo'}), 422)
        self.ok(self.alice.post(f'{A}/platform/users/{uid}/rename', json={'new_login': 'alice', 'reason': 'typo'}), 409)
        out = self.ok(self.alice.post(f'{A}/platform/users/{uid}/rename', json={'new_login': 'somashekar.ns', 'reason': 'customer asked'}))
        self.assertEqual((out['old'], out['new']), ('somashekarns', 'somashekar.ns'))
        self.ok(owner.get(f'{A}/me'), 401)   # signed out: sign in with the new name
        self.assertEqual(self.login('somashekarns')[1].status_code, 401)
        owner, r = self.login('somashekar.ns')
        self.assertEqual(r.status_code, 200)
        with self.raw() as db:
            row = db.execute('SELECT old_name, new_name, renamed_by FROM cfg_user_renames').fetchone()
        self.assertEqual((row['old_name'], row['new_name'], row['renamed_by']), ('somashekarns', 'somashekar.ns', 'alice'))
        # an owner renames a login that belongs to the organisation; a customer cannot use the platform rename
        mid = self.ok(owner.post(f'{A}/members', json={'username': 'asha', 'password': tmd.PASSWORD, 'role_code': 'FAMILY_VIEWER'}), 201)['membership']['id']
        self.ok(owner.post(f'{A}/people/{mid}/rename', json={'new_login': 'asha.ns', 'reason': 'family naming'}))
        self.ok(owner.post(f'{A}/platform/users/{uid}/rename', json={'new_login': 'x.y.z', 'reason': 'not mine'}), 403)
