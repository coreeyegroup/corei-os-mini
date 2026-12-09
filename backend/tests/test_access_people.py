"""Task-first Access (1.35.0, DEC-184): the developer creates a firm with its owner login in one step (temporary password
or invitation); the owner signs in and must change the password; the Team overview counts people and approvals; a
person page shows roles in words, accounts and limits; limits set there are enforced when an order is placed (order
value, live accounts, markets); an admin cannot reset the sign-in of someone whose login belongs elsewhere; the one
inbox lists proposals; the activity feed lists access changes."""
from __future__ import annotations

import importlib
import importlib.util
from decimal import Decimal

from fastapi import HTTPException

ta = importlib.import_module('test_access') if importlib.util.find_spec('test_access') else importlib.import_module('tests.test_access')
tmd = ta.tmd
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.access import people  # noqa: E402

A = ta.A


class AccessPeople(ta.Access):
    test_individual_isolation_and_platform_access = None
    test_firm_roles_second_person_sod_and_end_dates = None
    test_delegation_is_scoped_to_named_accounts = None
    test_invitations_and_onboarding_modes = None
    test_self_approval_modes_and_classic_mirror = None

    def test_new_organisation_wizard_person_page_and_limits(self):
        # one step: a firm and its owner's login
        out = self.ok(self.alice.post(f'{A}/platform/organisations', json={
            'kind': 'FIRM', 'name': 'Acme Capital', 'jurisdiction': 'GLOBAL', 'base_currency': 'USD', 'team_size': '2-5',
            'owner_username': 'ravi', 'owner_name': 'Ravi', 'temporary_password': tmd.PASSWORD}), 201)
        self.assertEqual((out['organisation']['code'], out['owner'], out['invitation_code']), ('F-ACME_CAPITAL', 'ravi', None))
        self.assertIn('live trading off', out['summary'])
        ravi = self.client()
        self.ok(ravi.post('/api/operator/login', json={'username': 'ravi', 'password': tmd.PASSWORD}))
        self.ok(ravi.get('/api/config/accounts'), 403)   # must change the temporary password first
        with self.raw() as db:
            db.execute("UPDATE cfg_users SET must_change_password=false WHERE username='ravi'")
            db.commit()
        me = self.ok(ravi.get(f'{A}/me'))
        self.assertEqual((me['tenant']['name'], [g['role_code'] for g in me['grants']]), ('Acme Capital', ['OWNER']))
        settings = self.ok(ravi.get(f'{A}/settings'))['effective']
        self.assertEqual((settings['duty_set'], settings['grant_approval']), ('LEAN', 'DIRECT'), 'team size 2–5 → lean duties, direct approval')
        # an invitation instead of a password: the code is returned once and makes its user the owner
        inv = self.ok(self.alice.post(f'{A}/platform/organisations', json={
            'kind': 'INDIVIDUAL', 'name': 'Meera', 'owner_username': 'meera', 'invite': True}), 201)
        self.assertTrue(inv['invitation_code'])
        self.ok(self.client().post(f'{A}/signup', json={'kind': 'INDIVIDUAL', 'username': 'meera', 'display_name': 'Meera', 'password': tmd.PASSWORD,
                                                        'jurisdiction': 'GLOBAL', 'invite_code': inv['invitation_code']}), 201)
        meera = self.client('meera')
        self.assertEqual([g['role_code'] for g in self.ok(meera.get(f'{A}/me'))['grants']], ['OWNER'])
        # taken login without an invitation is refused before anything is created
        self.ok(self.alice.post(f'{A}/platform/organisations', json={'kind': 'FIRM', 'name': 'Dup', 'owner_username': 'ravi',
                                                                     'temporary_password': tmd.PASSWORD}), 409)
        # Ravi adds a trader; the Team overview and the person page
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        acc = self.account_in(ravi, 'ACME_1', prov['id'])
        added = self.ok(ravi.post(f'{A}/members', json={'username': 'tara', 'password': tmd.PASSWORD, 'role_code': 'TRADER'}), 201)
        mid = added['membership']['id']
        ov = self.ok(ravi.get(f'{A}/overview'))
        self.assertEqual((ov['people'], ov['active'], ov['pending_approvals']), (2, 2, 0))
        page = self.ok(ravi.get(f'{A}/people/{mid}'))
        self.assertEqual((page['username'], page['grants'][0]['role_name'], page['grants'][0]['scope_text']), ('tara', 'Trader', 'All accounts'))
        self.assertIn('Trades the accounts given', page['grants'][0]['summary'])
        self.assertTrue(page['sign_in_managed_here'])
        self.assertEqual([a['code'] for a in page['accounts']], ['ACME_1'])
        # limits on the person page become a USER risk limit and restrictions
        lim = self.ok(ravi.put(f'{A}/people/{mid}/limits', json={'max_order_value': '50000', 'max_daily_loss': '2000', 'live_allowed': False,
                                                                  'markets': ['FX'], 'title': 'FX dealer', 'reason': 'desk rules'}))
        self.assertEqual((lim['limits']['max_order_value'], lim['limits']['live_allowed'], lim['limits']['markets'], lim['title']),
                         ('50000', False, ['FX'], 'FX dealer'))
        with self.raw() as db:
            kinds = {r['kind'] for r in db.execute("SELECT kind FROM risk_limits WHERE scope='USER' AND target_id=(SELECT id FROM cfg_users WHERE username='tara')")}
        self.assertEqual(kinds, {'MAX_ORDER_NOTIONAL', 'MAX_DAILY_LOSS'})
        # restrictions at order time: live account refused; another market refused
        with self.raw() as db:
            ins = db.execute("INSERT INTO cfg_instruments(id, symbol, name, asset_class, base_currency, quote_currency, price_precision, quantity_precision, "
                             "tick_size, min_quantity, quantity_step, contract_size, contract_unit, market) "
                             "VALUES (gen_random_uuid(), 'BTCUSD', 'Bitcoin', 'CRYPTO', 'BTC', 'USD', 2, 4, 0.01, 0.0001, 0.0001, 1, 'unit', 'CRYPTO') "
                             "RETURNING id").fetchone()['id']
            db.commit()
        with store.transaction('read') as db:
            with self.assertRaises(HTTPException) as caught:
                people.person_may_place(db, 'tara', acc['id'], ins)
            self.assertIn('Crypto', caught.exception.detail)
        with self.raw() as db:
            db.execute("UPDATE cfg_connections SET environment='LIVE' WHERE code='ACME_1_C'")
            db.commit()
        with store.transaction('read') as db:
            with self.assertRaises(HTTPException) as caught:
                people.person_may_place(db, 'tara', acc['id'], ins)
            self.assertIn('live accounts', caught.exception.detail)
            people.person_may_place(db, 'ravi', acc['id'], ins)   # no restrictions on the owner
        # sign-in reset: allowed for a login made here, refused for one that belongs to the platform
        self.ok(ravi.post(f'{A}/people/{mid}/reset-password', json={'temporary_password': tmd.PASSWORD + 'x', 'reason': 'forgot it'}))
        alice_m = self.ok(ravi.post(f'{A}/members', json={'username': 'alice'}), 201)['membership']['id']
        self.ok(ravi.post(f'{A}/people/{alice_m}/reset-password', json={'temporary_password': tmd.PASSWORD + 'x', 'reason': 'not allowed'}), 403)
        self.assertEqual(self.ok(ravi.post(f'{A}/people/{mid}/end-sessions', json={'reason': 'left the desk'}))['ended'], 0)
        # the inbox and the activity feed
        self.ok(ravi.put(f'{A}/settings', json={'settings': {'grant_approval': 'SECOND_PERSON'}, 'reason': 'growing'}))
        self.ok(ravi.post(f'{A}/grants', json={'membership_id': mid, 'role_code': 'RISK_MANAGER'}), 201)
        inbox = self.ok(ravi.get(f'{A}/approvals'))
        self.assertEqual((inbox['count'], inbox['grants'][0]['role_name'], inbox['grants'][0]['username']), (1, 'Risk manager', 'tara'))
        acts = {a['action'] for a in self.ok(ravi.get(f'{A}/activity'))['items']}
        self.assertTrue({'ADD_MEMBER', 'SET_RESTRICTIONS', 'RESET_PASSWORD'} <= acts, acts)
        # the developer's organisation page
        detail = self.ok(self.alice.get(f"{A}/platform/tenants/{out['organisation']['id']}"))
        self.assertEqual((detail['owners'], detail['overview']['accounts']), (['ravi'], {'LIVE': 1}))
        self.assertEqual(len(self.ok(self.alice.get(f"{A}/platform/tenants/{out['organisation']['id']}/people"))['items']), 3)
        code = self.ok(self.alice.post(f"{A}/platform/tenants/{out['organisation']['id']}/owner-invite"))['code']
        self.assertTrue(code)
        roles = {r['code']: r for r in self.ok(ravi.get(f'{A}/roles'))['items']}
        self.assertEqual((roles['TRADER']['holders'], roles['OWNER']['holders']), (1, 1))
        self.assertIn('Place, change and cancel orders', roles['TRADER']['can'])
        self.assertEqual(Decimal(lim['limits']['max_daily_loss']), Decimal('2000'))

    def test_my_account_identity_sessions_and_home_owner(self):
        """1.35.1: /access/me carries the person's own sign-in facts (no secrets) and membership; anyone may sign
        themselves out everywhere but not someone else; the platform owner owns the home organisation (migration 109)."""
        me = self.ok(self.alice.get(f'{A}/me'))
        self.assertEqual(set(me['account']), {'display_name', 'email', 'two_factor', 'last_sign_in', 'must_change_password', 'sessions'})
        self.assertGreaterEqual(me['account']['sessions']['active'], 1)
        self.assertNotIn('password_hash', str(me))
        # migration 109: a platform owner who is a home member gets Owner there (idempotent, audited)
        with self.raw() as db:
            db.execute("UPDATE cfg_users SET platform_roles=ARRAY['PLATFORM_OWNER'] WHERE username='alice'")
            db.execute("""INSERT INTO org_memberships(id, tenant_id, user_id, kind, status, invited_by)
                          SELECT gen_random_uuid(), '00000000-0000-0000-0000-000000000001', id, 'MEMBER', 'ACTIVE', 'test' FROM cfg_users u WHERE username='alice'
                           AND NOT EXISTS (SELECT 1 FROM org_memberships m WHERE m.user_id=u.id AND m.tenant_id='00000000-0000-0000-0000-000000000001')""")
            sql = (__import__('pathlib').Path(__file__).resolve().parents[1] / 'sql' / '109_home_owner.sql').read_text()
            db.execute(sql)
            db.execute(sql)
            db.commit()
            owners = db.execute("""SELECT count(*) AS n FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
                                     WHERE u.username='alice' AND g.role_code='OWNER' AND g.status='ACTIVE'""").fetchone()['n']
            audited = db.execute("SELECT count(*) AS n FROM cfg_audit_log WHERE actor='migration' AND entity='org_grant' AND after_state->>'role_code'='OWNER'").fetchone()['n']
        self.assertEqual((owners, audited), (1, 1), 'one Owner grant, one audit row, even when run twice')
        me = self.ok(self.alice.get(f'{A}/me'))
        self.assertTrue(me['membership_id'])
        self.assertTrue(any(o['membership'] == 'OWNER' for o in me['organisations'] if o['code'] == 'HOME'))
        # a trader with no people rights: own sessions yes, someone else's no
        self.ok(self.alice.post(f'{A}/platform/organisations', json={
            'kind': 'FIRM', 'name': 'Beta Desk', 'team_size': '2-5', 'owner_username': 'omar', 'temporary_password': tmd.PASSWORD}), 201)
        with self.raw() as db:
            db.execute("UPDATE cfg_users SET must_change_password=false WHERE username='omar'")
            db.commit()
        omar = self.client()
        self.ok(omar.post('/api/operator/login', json={'username': 'omar', 'password': tmd.PASSWORD}))
        added = self.ok(omar.post(f'{A}/members', json={'username': 'tina', 'password': tmd.PASSWORD, 'role_code': 'TRADER'}), 201)
        with self.raw() as db:
            db.execute("UPDATE cfg_users SET must_change_password=false WHERE username='tina'")
            db.commit()
        tina = self.client()
        self.ok(tina.post('/api/operator/login', json={'username': 'tina', 'password': tmd.PASSWORD}))
        omar_mid = self.ok(omar.get(f'{A}/me'))['membership_id']
        self.ok(tina.post(f'{A}/people/{omar_mid}/end-sessions', json={'reason': 'not mine'}), 403)
        self.ok(tina.post(f'{A}/people/{added["membership"]["id"]}/end-sessions', json={'reason': 'lost my laptop'}))
        self.ok(tina.get(f'{A}/me'), 401)
