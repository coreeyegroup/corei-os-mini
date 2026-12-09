"""Fine permissions on every endpoint (1.34.0, DEC-183): every endpoint has a decision; a trader places orders but does not
edit limits or strategies; a quant edits strategies and runs backtests but does not place orders; a risk manager edits
limits but does not place orders; the owner and the developer reach everything; the four classic roles keep exactly the
endpoints their route guards allowed (an observer still cannot place an order, an administrator with every classic role
still can)."""
from __future__ import annotations

import importlib
import importlib.util
import re

ta = importlib.import_module('test_access') if importlib.util.find_spec('test_access') else importlib.import_module('tests.test_access')
tmd = ta.tmd
from corei_os_mini.access import catalogue as cat, routes as access_routes  # noqa: E402

A = ta.A


class Permissions(ta.Access):
    test_individual_isolation_and_platform_access = None
    test_firm_roles_second_person_sod_and_end_dates = None
    test_delegation_is_scoped_to_named_accounts = None
    test_invitations_and_onboarding_modes = None
    test_self_approval_modes_and_classic_mirror = None

    def denied(self, response, permission=None):
        self.assertEqual(response.status_code, 403, response.text)
        if permission:
            self.assertIn(permission, response.json()['detail'])

    def passed(self, response):
        self.assertNotEqual(response.status_code, 403, response.text)

    def test_every_endpoint_has_a_known_permission(self):
        rows = access_routes.routes_table()
        self.assertGreater(len(rows), 700)
        self.assertEqual([r for r in rows if not r['permission']], [], 'every endpoint needs a decision')
        known = set(cat.PERMISSIONS) | {access_routes.AUTH}
        self.assertEqual({p for r in rows for p in r['permission'].split('|')} - known, set())
        # nothing that changes trading state is open to every signed-in person by accident
        for r in rows:
            if r['method'] != 'GET' and re.match(r'^/api/trading/orders', r['path']) and r['path'] != '/api/trading/orders/{order_id}':
                self.assertNotEqual(r['permission'], access_routes.AUTH, r)
        # classic roles keep their reach: derived permissions cover the routes each could call
        derived = access_routes.classic_permissions()
        self.assertIn('trading.order.place', derived['TRADING_OPS'])
        self.assertIn('risk.limit.edit', derived['RISK_APPROVER'])
        self.assertNotIn('trading.order.place', derived['OBSERVER'])
        listing = self.ok(self.alice.get(f'{A}/endpoints'))
        self.assertEqual(listing['unmapped'], 0)
        self.assertTrue(all(r['you'] for r in listing['items']), 'alice holds every classic role')

    def test_duties_are_enforced_per_endpoint(self):
        self.open_public()
        self.ok(self.signup('dave', kind='FIRM', organisation='Duty Capital'), 201)
        dave = self.client('dave')
        self.ok(dave.put(f'{A}/settings', json={'settings': {'grant_approval': 'DIRECT'}, 'reason': 'small firm'}))
        people = {}
        for name, role in (('erin', 'TRADER'), ('quinn', 'QUANT'), ('rita', 'RISK_MANAGER'), ('otto', 'OPERATIONS')):
            m = self.ok(dave.post(f'{A}/members', json={'username': name, 'password': tmd.PASSWORD}), 201)
            self.assertEqual(self.ok(dave.post(f'{A}/grants', json={'membership_id': m['membership']['id'], 'role_code': role}), 201)['status'], 'ACTIVE')
        with self.raw() as db:
            db.execute("UPDATE cfg_users SET must_change_password=false WHERE username IN ('erin', 'quinn', 'rita', 'otto')")
            db.commit()
        for name in ('erin', 'quinn', 'rita', 'otto'):
            people[name] = self.client(name)
        erin, quinn, rita, otto = (people[n] for n in ('erin', 'quinn', 'rita', 'otto'))
        # trader: orders yes; limits and strategies no
        self.passed(erin.post('/api/trading/orders', json={}))
        self.passed(erin.get('/api/trading/orders'))
        self.denied(erin.post('/api/trading/risk/limits', json={}), 'risk.limit.edit')
        self.denied(erin.post('/api/config/strategies', json={}), 'strategy.edit')
        self.denied(erin.post('/api/trading/backtests', json={}), 'strategy.backtest')
        # quant: strategies and backtests yes; orders no
        self.passed(quinn.post('/api/config/strategies', json={}))
        self.passed(quinn.post('/api/trading/backtests', json={}))
        self.denied(quinn.post('/api/trading/orders', json={}), 'trading.order.place')
        self.denied(quinn.post('/api/trading/risk/limits', json={}), 'risk.limit.edit')
        # risk manager: limits and kill switches yes; orders no
        self.passed(rita.post('/api/trading/risk/limits', json={}))
        self.passed(rita.post('/api/trading/risk/kill-switches', json={}))
        self.denied(rita.post('/api/trading/orders', json={}), 'trading.order.place')
        # operations: reconciliation yes; strategies no
        self.passed(otto.get('/api/trading/posttrade/overview'))
        self.denied(otto.post('/api/config/strategies', json={}), 'strategy.edit')
        # previews change nothing: any role that can see trading may run them
        self.passed(quinn.post('/api/trading/desks/plan', json={}))
        # gate levels decide inside the handler by permission (risk manager approves overrides, trader cannot change gates)
        self.denied(erin.post('/api/trading/setup/policy/approve', json={'reason': 'try it now'}))
        # the owner reaches everything
        self.passed(dave.post('/api/trading/orders', json={}))
        self.passed(dave.post('/api/trading/risk/limits', json={}))
        self.passed(dave.post('/api/config/strategies', json={}))
        # the endpoint map says the same
        mine = {(r['method'], r['path']): r['you'] for r in self.ok(erin.get(f'{A}/endpoints'))['items']}
        self.assertTrue(mine[('POST', '/api/trading/orders')])
        self.assertFalse(mine[('POST', '/api/trading/risk/limits')])

    def test_classic_roles_keep_their_reach(self):
        with self.raw() as db:
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                       "VALUES (gen_random_uuid(), 'olive', 'Olive', %s, ARRAY['OBSERVER'], false)", (tmd.hash_password(tmd.PASSWORD),))
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                       "VALUES (gen_random_uuid(), 'tom', 'Tom', %s, ARRAY['TRADING_OPS'], false)", (tmd.hash_password(tmd.PASSWORD),))
            db.commit()
        olive, tom = self.client('olive'), self.client('tom')
        self.denied(olive.post('/api/trading/orders', json={}))
        self.passed(olive.get('/api/trading/orders'))
        self.passed(tom.post('/api/trading/orders', json={}))
        self.denied(tom.post('/api/trading/risk/limits', json={}))   # the classic risk route guard, as before
        self.passed(self.alice.post('/api/trading/risk/limits', json={}))
