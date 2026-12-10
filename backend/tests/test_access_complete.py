"""Access & Organisations completed (1.38.0, DEC-190) — the owner's 118-item gap list, end to end.

People: edit, lock/unlock (sign-in stops at once), reset and require two-factor, make owner and step down, remove with
the login deleted; nobody removes or locks themselves or the last owner. Invitations: link, list with states, revoke,
resend (old code dead), public details, family invitation sharing named accounts. Sign-in policy: lock-out after the
organisation's number of failures, allowed addresses, two-factor required at sign-in, session cap, password reuse;
devices list and sign-out of one device; sign-in history with failures; forgotten password (administrator request and
e-mailed link). Organisation: profile, close by the owner only, settings history, plan limits enforced by the database,
delete by the platform (logins deleted, records kept). Roles: a built-in role adjusted and reset; the Owner role cannot
be changed; holder names. Groups with a role for everyone; CSV import (all-or-nothing). Activity filters and CSV. Person
limits: instruments, trading hours and per-account caps checked at placement. Reviews page and campaign; approve all;
shared access edited and declined; platform logins listed with flags and managed."""
from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException

ta = importlib.import_module('test_access') if importlib.util.find_spec('test_access') else importlib.import_module('tests.test_access')
tmd = ta.tmd
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.access import people, security  # noqa: E402

A = ta.A


class AccessComplete(ta.Access):
    test_individual_isolation_and_platform_access = None
    test_firm_roles_second_person_sod_and_end_dates = None
    test_delegation_is_scoped_to_named_accounts = None
    test_invitations_and_onboarding_modes = None
    test_self_approval_modes_and_classic_mirror = None

    def firm(self, name='Acme Capital', owner='ravi', team='2-5'):
        out = self.ok(self.alice.post(f'{A}/platform/organisations', json={
            'kind': 'FIRM', 'name': name, 'team_size': team, 'owner_username': owner, 'temporary_password': tmd.PASSWORD}), 201)
        self.ready(owner)
        return out, self.login(owner)[0]

    def ready(self, *names):
        with self.raw() as db:
            db.execute('UPDATE cfg_users SET must_change_password=false WHERE username = ANY(%s)', (list(names),))
            db.commit()

    def add(self, owner, username, role='TRADER'):
        mid = self.ok(owner.post(f'{A}/members', json={'username': username, 'password': tmd.PASSWORD, 'role_code': role}), 201)['membership']['id']
        self.ready(username)
        return mid

    def login(self, username, password=None, code=None):
        from corei_os_mini import operator_auth
        operator_auth.attempts.clear()   # the one-minute sign-in rate limit is not what these tests check
        c = self.client()
        return c, c.post('/api/operator/login', json={'username': username, 'password': password or tmd.PASSWORD, **({'code': code} if code else {})})

    # ---------- people ----------

    def test_people_edit_lock_two_factor_owner_and_delete(self):
        out, ravi = self.firm()
        tid = out['organisation']['id']
        mid = self.add(ravi, 'tara')
        ravi_mid = self.ok(ravi.get(f'{A}/me'))['membership_id']
        page = self.ok(ravi.put(f'{A}/people/{mid}', json={'display_name': 'Tara Shah', 'email': 'tara@example.com', 'phone': '+44 20 7946 0000',
                                                         'title': 'FX dealer'}))
        self.assertEqual((page['display_name'], page['email'], page['title']), ('Tara Shah', 'tara@example.com', 'FX dealer'))
        # T4: never yourself, never the last owner
        self.ok(ravi.post(f'{A}/people/{ravi_mid}/remove', json={'reason': 'oops'}), 409)
        self.ok(ravi.post(f'{A}/people/{ravi_mid}/lock', json={'lock': True, 'reason': 'oops'}), 409)
        # T5: lock stops sign-in now; unlock restores it
        tara, r = self.login('tara')
        self.assertEqual(r.status_code, 200)
        self.ok(ravi.post(f'{A}/people/{mid}/lock', json={'lock': True, 'reason': 'left the desk'}))
        self.ok(tara.get(f'{A}/me'), 401)
        self.assertEqual(self.login('tara')[1].status_code, 401)
        self.ok(ravi.post(f'{A}/people/{mid}/lock', json={'lock': False, 'reason': 'back'}))
        self.assertEqual(self.login('tara')[1].status_code, 200)
        # T6: require two-factor for one person → set-up required at sign-in; reset clears it
        self.ok(ravi.post(f'{A}/people/{mid}/require-two-factor', json={'on': True, 'reason': 'handles live money'}))
        _, r = self.login('tara')
        self.assertTrue(r.json()['mfa_setup_required'])
        with self.raw() as db:
            db.execute("UPDATE cfg_users SET mfa_enabled_at=now(), mfa_recovery='{x}' WHERE username='tara'")
            db.commit()
        self.ok(ravi.post(f'{A}/people/{mid}/reset-two-factor', json={'reason': 'lost phone'}))
        self.ok(ravi.post(f'{A}/people/{mid}/require-two-factor', json={'on': False, 'reason': 'set up again later'}))
        with self.raw() as db:
            self.assertIsNone(db.execute("SELECT mfa_enabled_at FROM cfg_users WHERE username='tara'").fetchone()['mfa_enabled_at'])
        # T17: make owner and step down; the old owner is now removable by the new one
        self.ok(ravi.post(f'{A}/people/{mid}/make-owner', json={'step_down': True, 'reason': 'handing over'}))
        tara = self.login('tara')[0]
        self.assertIn('OWNER', [g['role_code'] for g in self.ok(tara.get(f'{A}/me'))['grants']])
        self.assertNotIn('OWNER', [g['role_code'] for g in self.ok(ravi.get(f'{A}/me'))['grants']])
        # T2: remove with the login deleted: it cannot sign in, its name is cleared, the audit stays
        out2 = self.ok(tara.post(f'{A}/people/{ravi_mid}/remove', json={'reason': 'left the firm', 'delete_login': True}))
        self.assertTrue(out2['login_deleted'])
        self.assertEqual(self.login('ravi')[1].status_code, 401)
        with self.raw() as db:
            u = db.execute("SELECT status, email, display_name FROM cfg_users WHERE username='ravi'").fetchone()
            self.assertEqual((u['status'], u['email']), ('DELETED', None))
            self.assertTrue(db.execute("SELECT 1 FROM cfg_audit_log WHERE action='DELETE' AND entity='user' AND reason='left the firm'").fetchone())
        # a login from another organisation: its sign-in fields are not ours to change
        alice_m = self.ok(tara.post(f'{A}/members', json={'username': 'alice'}), 201)['membership']['id']
        self.ok(tara.put(f'{A}/people/{alice_m}', json={'email': 'x@example.com'}), 403)
        self.ok(tara.put(f'{A}/people/{alice_m}', json={'title': 'Adviser'}))
        # the platform manages any person (O5)
        self.ok(self.alice.post(f'{A}/platform/tenants/{tid}/people/{mid}', json={'action': 'RESET_PASSWORD', 'reason': 'owner asked',
                                                                                  'temporary_password': tmd.PASSWORD + 'z'}))
        self.assertEqual(self.login('tara', tmd.PASSWORD + 'z')[1].json()['must_change_password'], True)

    # ---------- invitations ----------

    def test_invitations_link_list_revoke_resend_and_family(self):
        out, ravi = self.firm()
        inv = self.ok(ravi.post(f'{A}/invites', json={'purpose': 'JOIN', 'role_code': 'TRADER', 'email': 'nina@example.com', 'name': 'Nina'}), 201)
        self.assertIn('/?invite=', inv['link'])
        self.assertFalse(inv['emailed'], 'no e-mail server in tests: the link is shown instead')
        details = self.ok(self.client().get(f'{A}/signup/invite', params={'code': inv['code']}))
        self.assertEqual((details['organisation'], details['role'], details['asks_for_organisation'], details['email']),
                         ('Acme Capital', 'Trader', False, 'nina@example.com'))
        self.ok(ravi.post(f"{A}/invites/{inv['id']}/revoke", json={'reason': 'wrong person'}))
        self.ok(self.client().get(f'{A}/signup/invite', params={'code': inv['code']}), 404)
        self.ok(self.signup('nina', invite_code=inv['code']), 403)
        inv2 = self.ok(ravi.post(f'{A}/invites', json={'purpose': 'JOIN', 'role_code': 'TRADER'}), 201)
        again = self.ok(ravi.post(f"{A}/invites/{inv2['id']}/resend", json={'days': 3}))
        self.ok(self.signup('nina', invite_code=inv2['code']), 403)      # the old code no longer works
        self.ok(self.signup('nina', invite_code=again['code']), 201)
        states = {i['id']: i['state'] for i in self.ok(ravi.get(f'{A}/invites'))['items']}
        self.assertEqual((states[inv['id']], states[inv2['id']]), ('REVOKED', 'USED'))
        # a family invitation shares the chosen accounts only
        _, r = self.login('alice')
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        acc = self.account_in(ravi, 'ACME_1', prov['id'])
        fam = self.ok(ravi.post(f'{A}/invites', json={'purpose': 'JOIN', 'access': 'VIEW', 'account_ids': [acc['id']], 'name': 'Asha'}), 201)
        self.assertEqual(self.ok(self.client().get(f'{A}/signup/invite', params={'code': fam['code']}))['access'], 'VIEW')
        self.ok(self.signup('asha', invite_code=fam['code']), 201)
        asha = self.login('asha')[0]
        shared = self.ok(asha.get(f'{A}/me/shared'))['items']
        self.assertEqual((shared[0]['access'], shared[0]['accounts']), ('View', 1))
        # F2: the owner changes it to trade; F3: the person declines it
        dels = self.ok(ravi.get(f'{A}/delegations'))['items']
        changed = self.ok(ravi.put(f"{A}/delegations/{dels[0]['id']}", json={'access': 'TRADE', 'account_ids': [acc['id']], 'reason': 'trusted'}))
        self.assertEqual(changed['role_code'], 'DELEGATE_TRADER')
        sid = self.ok(asha.get(f'{A}/me/shared'))['items'][0]['id']
        self.ok(asha.post(f'{A}/me/shared/{sid}/decline'))
        self.assertEqual(self.ok(asha.get(f'{A}/me/shared'))['items'], [])

    # ---------- sign-in policy, devices, history, forgotten password ----------

    def test_sign_in_policy_devices_history_and_forgotten_password(self):
        out, ravi = self.firm()
        mid = self.add(ravi, 'tara')
        self.ok(ravi.put(f'{A}/settings', json={'settings': {'lockout_attempts': 3, 'lockout_minutes': 5, 'max_sessions': 2, 'password_reuse': 3,
                                                              'mfa_mode': 'OFF'}, 'reason': 'policy'}))
        eff = self.ok(ravi.get(f'{A}/settings'))['effective']
        self.assertEqual((eff['lockout_attempts'], eff['max_sessions'], eff['mfa_mode']), (3, 2, 'OFF'))
        self.ok(ravi.put(f'{A}/settings', json={'settings': {'mfa_mode': 'SOMETIMES'}, 'reason': 'bad'}), 422)
        self.ok(ravi.put(f'{A}/settings', json={'settings': {'ip_allow': ['not-an-address']}, 'reason': 'bad'}), 422)
        for _ in range(3):
            self.assertEqual(self.login('tara', 'wrong-password')[1].status_code, 401)
        self.assertIn('locked', self.login('tara')[1].json()['detail'])
        with self.raw() as db:
            db.execute("UPDATE cfg_users SET locked_until=NULL, failed_attempts=0 WHERE username='tara'")
            db.commit()
        # session cap 2: a third sign-in ends the oldest
        c1, _ = self.login('tara')
        c2, _ = self.login('tara')
        c3, _ = self.login('tara')
        self.ok(c1.get(f'{A}/me'), 401)
        devices = self.ok(c3.get(f'{A}/me/sessions'))['items']
        self.assertEqual(len(devices), 2)
        self.assertEqual(sum(d['current'] for d in devices), 1)
        other = next(d for d in devices if not d['current'])
        self.ok(c3.delete(f"{A}/me/sessions/{other['id']}"))
        self.ok(c2.get(f'{A}/me'), 401)
        hist = {h['action'] for h in self.ok(c3.get(f'{A}/me/history'))['items']}
        self.assertTrue({'SIGN_IN', 'SIGN_IN_FAILED'} <= hist, hist)
        # reuse rule: the current password cannot come back
        self.ok(c3.post('/api/operator/password', json={'current_password': tmd.PASSWORD, 'new_password': tmd.PASSWORD + 'n1'}))
        self.ok(c3.post('/api/operator/password', json={'current_password': tmd.PASSWORD + 'n1', 'new_password': tmd.PASSWORD}), 422)
        # allowed addresses: the test client has no IP address, so a list keeps it out; the platform login is never blocked
        self.ok(ravi.put(f'{A}/settings', json={'settings': {'ip_allow': ['203.0.113.0/24']}, 'reason': 'office only'}))
        self.assertIn('not allowed', self.login('tara', tmd.PASSWORD + 'n1')[1].json()['detail'])
        self.assertTrue(security.ip_allowed('203.0.113.9', ['203.0.113.0/24']) and not security.ip_allowed('198.51.100.1', ['203.0.113.0/24']))
        self.ok(ravi.put(f'{A}/settings', json={'settings': {'ip_allow': []}, 'reason': 'open again'}))
        # two-factor for everyone: required at sign-in
        self.ok(ravi.put(f'{A}/settings', json={'settings': {'mfa_mode': 'ALL'}, 'reason': 'everyone'}))
        _, r = self.login('tara', tmd.PASSWORD + 'n1')
        self.assertTrue(r.json()['mfa_setup_required'])
        self.ok(ravi.get(f'{A}/settings'), 403)   # it applies to the owner too, at once: set it up before anything else
        with self.raw() as db:
            db.execute("UPDATE org_tenants SET settings = settings || '{\"mfa_mode\": \"OFF\"}' WHERE code='F-ACME_CAPITAL'")
            db.commit()
        # forgotten password, no e-mail on file: the administrator sees the request and resets
        anon = self.client()
        msg = self.ok(anon.post('/api/operator/password/forgot', json={'login': 'tara'}))['message']
        self.assertEqual(msg, self.ok(self.client().post('/api/operator/password/forgot', json={'login': 'nobody-here'}))['message'],
                         'the same answer whether or not the login exists')
        reqs = self.ok(ravi.get(f'{A}/approvals/more'))['password_requests']
        self.assertEqual([r['username'] for r in reqs], ['tara'])
        self.ok(ravi.post(f'{A}/people/{mid}/reset-password', json={'temporary_password': tmd.PASSWORD + 'r', 'reason': 'asked'}))
        # with an e-mail address and e-mail configured: a one-hour link resets it
        sent = []
        orig, orig_conf = security.send_email, security.email_configured
        security.send_email = lambda to, subject, body: sent.append(body) or True
        security.email_configured = lambda: True
        try:
            self.ok(ravi.put(f'{A}/people/{mid}', json={'email': 'tara@example.com'}))
            with self.raw() as db:
                db.execute('DELETE FROM org_password_resets')
                db.commit()
            self.ok(self.client().post('/api/operator/password/forgot', json={'login': 'tara@example.com'}))
        finally:
            security.send_email, security.email_configured = orig, orig_conf
        token = sent[-1].split('?reset=')[1].split()[0]
        self.ok(self.client().post('/api/operator/password/reset', json={'token': token, 'new_password': tmd.PASSWORD + 'e'}))
        self.ok(self.client().post('/api/operator/password/reset', json={'token': token, 'new_password': tmd.PASSWORD + 'f'}), 403)
        self.assertEqual(self.login('tara', tmd.PASSWORD + 'e')[1].status_code, 200)

    # ---------- organisation ----------

    def test_organisation_profile_close_history_limits_and_delete(self):
        out, ravi = self.firm()
        tid = out['organisation']['id']
        mid = self.add(ravi, 'tara', 'FIRM_ADMIN')
        tara = self.login('tara')[0]
        saved = self.ok(ravi.put(f'{A}/organisation/profile', json={'profile': {'legal_name': 'Acme Capital Ltd', 'time_zone': 'Europe/London'},
                                                                    'base_currency': 'GBP', 'kind': 'FIRM'}))
        self.assertEqual((saved['profile']['legal_name'], saved['base_currency']), ('Acme Capital Ltd', 'GBP'))
        self.ok(ravi.put(f'{A}/organisation/profile', json={'profile': {'shoe_size': '9'}}), 422)
        hist = self.ok(ravi.get(f'{A}/organisation/history'))['items']
        self.assertIn('base_currency', hist[0]['changed'])
        # plan limits enforced by the database (O9)
        self.ok(self.alice.put(f'{A}/platform/tenants/{tid}', json={'limits': {'max_accounts': 1}, 'plan': 'STARTER',
                                                                    'billing': {'trial_ends': '2027-01-31'}, 'reason': 'starter plan'}))
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        self.account_in(ravi, 'ACME_1', prov['id'])
        conn = self.ok(ravi.post('/api/config/connections', json={
            'provider_id': prov['id'], 'code': 'ACME_2_C', 'name': 'two', 'platform': 'MT5', 'environment': 'DEMO', 'purpose': 'BOTH',
            'settings': {'server_name': 'Srv', 'access_points': [{'name': 'a', 'host': '198.51.100.21', 'port': 443}]}}), 201)
        r = ravi.post('/api/config/accounts', json={'connection_id': conn['id'], 'code': 'ACME_2', 'name': 'two', 'external_account_id': '77',
                                                    'base_currency': 'USD'})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn('plan allows 1 account', r.json()['detail'])
        # S3: only an owner closes it, with the exact name
        self.ok(tara.post(f'{A}/organisation/close', json={'confirm': 'Acme Capital', 'reason': 'not mine'}), 403)
        self.ok(ravi.post(f'{A}/organisation/close', json={'confirm': 'acme', 'reason': 'typo'}), 422)
        self.ok(ravi.post(f'{A}/organisation/close', json={'confirm': 'Acme Capital', 'reason': 'winding down'}))
        listed = {t['code']: t for t in self.ok(self.alice.get(f'{A}/platform/tenants'))['items']}
        self.assertEqual(listed['F-ACME_CAPITAL']['status'], 'ARCHIVED')
        # O2: the platform deletes it: logins that belong only to it are deleted, records stay
        self.ok(self.alice.post(f'{A}/platform/tenants/{tid}/delete', json={'confirm': 'WRONG', 'reason': 'test'}), 422)
        gone = self.ok(self.alice.post(f'{A}/platform/tenants/{tid}/delete', json={'confirm': 'F-ACME_CAPITAL', 'reason': 'customer left'}))
        self.assertEqual(sorted(gone['logins_deleted']), ['ravi', 'tara'])
        self.assertEqual(self.login('tara')[1].status_code, 401)
        with self.raw() as db:
            self.assertEqual(db.execute('SELECT status FROM org_tenants WHERE id=%s', (tid,)).fetchone()['status'], 'DELETED')
            self.assertTrue(db.execute('SELECT 1 FROM cfg_accounts WHERE tenant_id=%s', (tid,)).fetchone(), 'trading records are kept')
        self.assertIsNotNone(mid)

    # ---------- roles, groups, import, activity ----------

    def test_roles_groups_import_and_activity(self):
        out, ravi = self.firm()
        tid = out['organisation']['id']
        mid = self.add(ravi, 'tara')
        roles = {r['code']: r for r in self.ok(ravi.get(f'{A}/roles'))['items']}
        self.assertEqual([h['username'] for h in roles['TRADER']['holder_names']], ['tara'])
        # R2: the firm adjusts the built-in Trader (own name, fewer permissions); the change applies to holders; reset restores it
        perms = [p for p in roles['TRADER']['permissions'] if p != 'trading.order.place']
        self.ok(ravi.put(f'{A}/roles/TRADER', json={'name': 'Dealer', 'description': 'Our dealers', 'permissions': perms}))
        with store.transaction('read') as db:
            from corei_os_mini.access import service as svc
            self.assertNotIn('trading.order.place', svc.role_perms(db, tid, 'TRADER'))
        roles = {r['code']: r for r in self.ok(ravi.get(f'{A}/roles'))['items']}
        self.assertEqual((roles['TRADER']['name'], roles['TRADER']['overridden']), ('Dealer', True))
        self.ok(ravi.delete(f'{A}/roles/TRADER'), 204)
        roles = {r['code']: r for r in self.ok(ravi.get(f'{A}/roles'))['items']}
        self.assertEqual((roles['TRADER']['name'], roles['TRADER']['overridden']), ('Trader', False))
        self.ok(ravi.put(f'{A}/roles/OWNER', json={'name': 'Boss', 'description': '', 'permissions': []}), 409)
        # T18: a group gets a role for everyone in it
        mid2 = self.add(ravi, 'uma', 'OBSERVER')
        g = self.ok(ravi.post(f'{A}/groups', json={'name': 'FX desk', 'members': [mid, mid2]}), 201)
        self.assertEqual(len(g['members']), 2)
        res = self.ok(ravi.post(f"{A}/groups/{g['id']}/grant", json={'role_code': 'RISK_MANAGER', 'reason': 'desk risk'}))
        self.assertEqual(res['granted'] + len(res['skipped']), 2)
        # T8: CSV import is all-or-nothing; then codes / temporary passwords are shown once
        bad = ravi.post(f'{A}/people/import', json={'csv': 'login,name,email,role\nok.one,One,,TRADER\nX,Bad,,NOPE', 'mode': 'PASSWORD'})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(len(bad.json()['detail']['errors']), 2)
        with self.raw() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM cfg_users WHERE username='ok.one'").fetchone())
        made = self.ok(ravi.post(f'{A}/people/import', json={'csv': 'ok.one,One,one@example.com,TRADER\nok.two,Two,,', 'mode': 'PASSWORD'}), 201)
        self.assertEqual((made['created'], bool(made['people'][0]['temporary_password'])), (2, True))
        inv = self.ok(ravi.post(f'{A}/people/import', json={'csv': 'ok.three,Three,three@example.com,OBSERVER', 'mode': 'INVITE'}), 201)
        self.assertIn('/?invite=', inv['people'][0]['link'])
        # Y2-Y4: filters, failed sign-ins shown, CSV
        self.login('tara', 'wrong-password')
        signins = self.ok(ravi.get(f'{A}/activity', params={'kind': 'SIGN_IN'}))['items']
        self.assertIn('SIGN_IN_FAILED', {a['action'] for a in signins})
        self.assertTrue(all(a['kind'] == 'SIGN_IN' for a in signins))
        mine = self.ok(ravi.get(f'{A}/activity', params={'person': 'uma'}))['items']
        self.assertTrue(mine and all('uma' in (a['actor'], a['subject']) for a in mine), mine[:3])
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        self.assertEqual(self.ok(ravi.get(f'{A}/activity', params={'since': future}))['items'], [])
        csv = ravi.get(f'{A}/activity', params={'format': 'csv'})
        self.assertEqual(csv.status_code, 200)
        self.assertTrue(csv.text.startswith('when,who,action,about,kind,address,reason'))

    # ---------- person limits at placement ----------

    def test_person_limits_instruments_hours_and_account_caps(self):
        out, ravi = self.firm()
        mid = self.add(ravi, 'tara')
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        acc = self.account_in(ravi, 'ACME_1', prov['id'])
        with self.raw() as db:
            ins = db.execute("INSERT INTO cfg_instruments(id, symbol, name, asset_class, base_currency, quote_currency, price_precision, quantity_precision, "
                             "tick_size, min_quantity, quantity_step, contract_size, contract_unit, market) "
                             "VALUES (gen_random_uuid(), 'EURUSD', 'Euro', 'FX', 'EUR', 'USD', 5, 2, 0.00001, 0.01, 0.01, 1, 'unit', 'FX') RETURNING id").fetchone()['id']
            db.commit()
        page = self.ok(ravi.put(f'{A}/people/{mid}/limits', json={
            'max_position_qty': '1000', 'max_trades_per_day': '20', 'live_allowed': True, 'instruments': ['gbpusd'],
            'hours': {'start': '08:00', 'end': '17:00', 'tz': 'Europe/London', 'days': [0, 1, 2, 3, 4]},
            'account_limits': {acc['id']: {'max_order_qty': '5', 'max_order_value': '1000'}}, 'limit_currency': 'USD', 'reason': 'desk rules'}))
        self.assertEqual((page['limits']['max_position_qty'], page['limits']['instruments'], page['limits']['limit_currency']), ('1000', ['GBPUSD'], 'USD'))
        with self.raw() as db:
            kinds = {r['kind'] for r in db.execute("SELECT kind FROM risk_limits WHERE scope='USER' AND target_id=(SELECT id FROM cfg_users WHERE username='tara')")}
        self.assertEqual(kinds, {'MAX_POSITION_QTY', 'MAX_TRADES_PER_DAY'})
        weekday_noon = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)      # Wednesday 12:00 London
        sunday = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)

        def check(**kw):
            with store.transaction('read') as db:
                people.person_may_place(db, 'tara', acc['id'], ins, **kw)

        with self.assertRaises(HTTPException) as e:
            check(quantity=Decimal(1), price=Decimal('1.1'), at=weekday_noon)
        self.assertIn('may trade only GBPUSD', e.exception.detail)
        self.ok(ravi.put(f'{A}/people/{mid}/limits', json={
            'live_allowed': True, 'instruments': ['EURUSD'], 'hours': {'start': '08:00', 'end': '17:00', 'tz': 'Europe/London', 'days': [0, 1, 2, 3, 4]},
            'account_limits': {acc['id']: {'max_order_qty': '5', 'max_order_value': '1000'}}, 'limit_currency': 'USD', 'reason': 'EURUSD only'}))
        check(quantity=Decimal(1), price=Decimal('1.1'), at=weekday_noon)
        for kw, words in (({'quantity': Decimal(1), 'price': Decimal('1.1'), 'at': sunday}, 'may trade only 08:00'),
                          ({'quantity': Decimal(6), 'price': Decimal('1.1'), 'at': weekday_noon}, 'order size on this account is at most 5'),
                          ({'quantity': Decimal(5), 'price': Decimal('300'), 'at': weekday_noon}, 'order value on this account is at most 1000'),
                          ({'quantity': Decimal(1), 'price': None, 'at': weekday_noon}, 'give a limit price')):
            with self.assertRaises(HTTPException) as e:
                check(**kw)
            self.assertIn(words, e.exception.detail)
        self.ok(ravi.put(f'{A}/people/{mid}/limits', json={'hours': {'start': '25:00', 'end': '17:00'}, 'reason': 'bad'}), 422)

    # ---------- approvals, reviews, platform logins ----------

    def test_reviews_approvals_and_platform_logins(self):
        out, ravi = self.firm(team='6-50')
        tid = out['organisation']['id']
        mid = self.add(ravi, 'tara', None)
        mid2 = self.add(ravi, 'uma', None)
        self.ok(ravi.post(f'{A}/grants', json={'membership_id': mid, 'role_code': 'OBSERVER'}), 201)
        self.ok(ravi.post(f'{A}/grants', json={'membership_id': mid2, 'role_code': 'OBSERVER'}), 201)
        res = self.ok(ravi.post(f'{A}/approvals/approve-all', json={'note': 'fine'}))
        self.assertEqual(res['approved'] + len(res['skipped']), 2)
        more = self.ok(ravi.get(f'{A}/approvals/more'))
        self.assertIn('changes', more)
        page = self.ok(ravi.get(f'{A}/reviews/page'))
        self.assertEqual(page['due'], [])
        self.ok(ravi.post(f'{A}/review-campaign', json={'deadline': '2027-01-31T00:00:00Z', 'note': 'year end'}))
        page = self.ok(ravi.get(f'{A}/reviews/page'))
        self.assertTrue(page['campaign'] and len(page['due']) >= 1)
        g = page['due'][0]
        self.ok(ravi.post(f"{A}/reviews/{g['id']}", json={'keep': True, 'note': 'still needed'}))
        page = self.ok(ravi.get(f'{A}/reviews/page'))
        self.assertNotIn(g['id'], [x['id'] for x in page['due']])
        self.assertTrue(page['history'])
        self.ok(ravi.delete(f'{A}/review-campaign'))
        # U1-U4: platform logins with flags and actions
        users = {u['username']: u for u in self.ok(self.alice.get(f'{A}/platform/users'))['items']}
        self.assertIn('never signed in', users['uma']['flags'])
        uid = users['uma']['id']
        self.ok(self.alice.post(f'{A}/platform/users/{uid}/action', json={'action': 'LOCK', 'reason': 'audit'}))
        self.assertEqual(self.login('uma')[1].status_code, 401)
        self.ok(self.alice.post(f'{A}/platform/users/{uid}/action', json={'action': 'UNLOCK', 'reason': 'audit done'}))
        self.assertEqual(self.login('uma')[1].status_code, 200)
        alice_id = users['alice']['id']
        self.ok(self.alice.post(f'{A}/platform/users/{alice_id}/action', json={'action': 'DELETE', 'reason': 'not me'}), 409)
        made = self.ok(self.alice.post(f'{A}/platform/users', json={'username': 'zed', 'temporary_password': tmd.PASSWORD, 'tenant_id': tid,
                                                                   'role_code': 'OBSERVER'}), 201)
        self.assertEqual(made['user']['username'], 'zed')
        self.ok(self.alice.post(f'{A}/platform/users/{uid}/action', json={'action': 'DELETE', 'reason': 'test login'}))
        users = {u['username']: u for u in self.ok(self.alice.get(f'{A}/platform/users'))['items']}
        self.assertEqual(users['uma']['status'], 'DELETED')
