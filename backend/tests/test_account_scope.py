"""Part 3 · Account scope (1.48.0, DEC-213; audit AC-01): a member limited to named accounts sees and changes only those.

Why it exists: grants that name accounts were checked only when a request carried an account. Lists, totals, searches,
Command and single records were narrowed by organisation alone, so a member limited to one book received the other book
of the same organisation.
Purpose: two organisations; in one of them two accounts and a delegate granted one account. Under row-level security
as production runs it (not a superuser): the delegate's lists, counts, Command and single records hold the granted
account only; a write for the other account is refused; the owner still sees both; another organisation sees none;
signed out sees nothing; a grant taken away stops access at the next request; the order engine still adds up the whole
organisation for its risk check.
Must never: rely on another test's data (own schema per test).
Dependencies: COREI_TEST_DATABASE_URL, tests.test_access fixtures. Consumers: pytest.
"""
from __future__ import annotations

import importlib
import importlib.util
from uuid import uuid4


def _load(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


ta = _load('test_access')
tds = _load('test_decision_safety')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.access import context  # noqa: E402

A = ta.A


@tds.only_own_tests
class AccountScope(ta.Access):
    def world(self):
        """gina's organisation with accounts G1 and G2 and one order, position and plan row on each; hank is her
        delegate for G1 only; ivan has his own organisation."""
        self.open_public()
        for name in ('gina', 'hank', 'ivan', 'kim'):
            self.ok(self.signup(name), 201)
        gina, hank, ivan = self.client('gina'), self.client('hank'), self.client('ivan')
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'BIN', 'name': 'Binance', 'kind': 'BROKER'}), 201)
        g1, g2 = self.account_in(gina, 'GINA_1', prov['id']), self.account_in(gina, 'GINA_2', prov['id'])
        i1 = self.account_in(ivan, 'IVAN_1', prov['id'])
        self.ok(gina.post(f'{A}/delegations', json={'username': 'hank', 'account_ids': [g1['id']], 'access': 'TRADE'}), 201)
        self.ok(gina.post(f'{A}/delegations', json={'username': 'kim', 'account_ids': [g1['id']], 'access': 'VIEW'}), 201)
        self.kim = self.client('kim')
        for person in (hank, self.kim):
            org = next(o for o in self.ok(person.get(f'{A}/me'))['organisations'] if o['code'] == 'P-GINA')
            self.ok(person.post(f'{A}/switch', json={'tenant_id': org['id']}))
        ins = uuid4()
        with self.raw() as db:
            db.execute("INSERT INTO cfg_instruments(id, symbol, name, asset_class, base_currency, quote_currency, price_precision, quantity_precision, tick_size, "
                       "min_quantity, quantity_step, contract_size, contract_unit) VALUES (%s,'EURUSD','Euro','FX','EUR','USD',5,2,0.00001,0.01,0.01,100000,'EUR')", (ins,))
            self.ids = {}
            for acc in (g1, g2, i1):
                tenant = db.execute('SELECT tenant_id FROM cfg_accounts WHERE id=%s', (acc['id'],)).fetchone()['tenant_id']
                oid = uuid4()
                db.execute("INSERT INTO oms_orders(id, client_order_id, account_id, instrument_id, broker_symbol, side, order_type, quantity, mode, state, source, "
                           "created_by, tenant_id) VALUES (%s,%s,%s,%s,'EURUSD','BUY','MARKET',0.10,'PAPER','FILLED','MANUAL','gina',%s)",
                           (oid, 'c-' + acc['code'], acc['id'], ins, tenant))
                db.execute("INSERT INTO pf_positions(id, account_id, instrument_id, mode, currency, quantity, avg_price, tenant_id) "
                           "VALUES (%s,%s,%s,'PAPER','USD',0.10,1.08,%s)", (uuid4(), acc['id'], ins, tenant))
                self.ids[acc['code']] = {'order': str(oid), 'account': acc['id']}
            db.commit()
        self.rls = True   # as production runs it: not a superuser
        return gina, hank, ivan, g1, g2

    def codes(self, client, url, key='account_id'):
        r = client.get(url)
        self.assertEqual(r.status_code, 200, r.text)
        known = {v['account']: k for k, v in self.ids.items()}
        return sorted({known.get(str(x.get(key)), str(x.get(key))) for x in r.json()['items']})

    def test_a_delegate_sees_and_changes_only_the_granted_account(self):
        gina, hank, ivan, g1, g2 = self.world()
        # lists
        self.assertEqual(self.codes(gina, '/api/trading/orders'), ['GINA_1', 'GINA_2'], 'the owner keeps both')
        self.assertEqual(self.codes(hank, '/api/trading/orders'), ['GINA_1'])
        self.assertEqual(self.codes(hank, '/api/trading/portfolio/positions'), ['GINA_1'])
        self.assertEqual(self.codes(hank, '/api/trading/portfolio/legs'), [])
        self.assertEqual(sorted(a['code'] for a in self.ok(hank.get('/api/config/accounts'))['items']), ['GINA_1'])
        self.assertEqual(self.codes(ivan, '/api/trading/orders'), ['IVAN_1'], 'another organisation sees its own only')
        # single records
        self.assertEqual(hank.get(f"/api/trading/orders/{self.ids['GINA_1']['order']}").status_code, 200)
        self.assertEqual(hank.get(f"/api/trading/orders/{self.ids['GINA_2']['order']}").status_code, 404, 'the other book does not exist for this person')
        self.assertEqual(ivan.get(f"/api/trading/orders/{self.ids['GINA_1']['order']}").status_code, 404)
        # totals: the same narrowing in the database itself, whatever the screen asks
        with context.as_tenant(None):
            pass
        tokens = context.set_tenant(self.tenant_of('gina'), accounts=g1['id'])
        try:
            with store.transaction('read') as db:
                n = db.execute('SELECT (SELECT count(*) FROM oms_orders) AS o, (SELECT count(*) FROM pf_positions) AS p, (SELECT count(*) FROM cfg_accounts) AS a').fetchone()
        finally:
            context.reset(tokens)
        self.assertEqual((n['o'], n['p'], n['a']), (1, 1, 1))
        # Command and search read through the same rule
        seen = hank.get('/api/command?lens=BROKER')
        self.assertEqual(seen.status_code, 200, seen.text)
        self.assertNotIn('GINA_2', seen.text)
        self.assertNotIn(g2['id'], seen.text)
        # protected writes
        cancel = hank.post(f"/api/trading/orders/{self.ids['GINA_2']['order']}/cancel", json={'reason': 'not mine to cancel'})
        self.assertIn(cancel.status_code, (403, 404), cancel.text)
        ticket = {'instrument_id': None, 'side': 'BUY', 'quantity': '0.01', 'order_type': 'MARKET', 'mode': 'PAPER', 'ticket_key': uuid4().hex}
        with self.raw() as db:
            ticket['instrument_id'] = str(db.execute('SELECT id FROM cfg_instruments LIMIT 1').fetchone()['id'])
        r = hank.post('/api/trading/orders', json={**ticket, 'account_id': g2['id']})
        self.assertIn(r.status_code, (403, 404), r.text)
        with self.raw() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM oms_orders').fetchone()['n'], 3, 'nothing was written for the other book')
        # role denial: a view-only delegate of the same account may not read orders at all, nor place one
        self.assertEqual(self.kim.get('/api/trading/orders').status_code, 403)
        self.assertEqual(self.kim.post('/api/trading/orders', json={**ticket, 'account_id': g1['id'], 'ticket_key': uuid4().hex}).status_code, 403)
        self.assertEqual(sorted(a['code'] for a in self.ok(self.kim.get('/api/config/accounts'))['items']), ['GINA_1'], 'and still sees only the granted account')

    def tenant_of(self, username):
        with self.raw() as db:
            return db.execute('SELECT home_tenant_id FROM cfg_users WHERE username=%s', (username,)).fetchone()['home_tenant_id']

    def test_signed_out_a_grant_taken_away_and_a_wide_grant(self):
        gina, hank, _ivan, g1, g2 = self.world()
        self.assertEqual(self.client().get('/api/trading/orders').status_code, 401, 'signed out')
        self.assertEqual(self.codes(hank, '/api/trading/orders'), ['GINA_1'])
        with self.raw() as db:   # the grant is ended (as the owner's "remove delegate" does)
            db.execute("UPDATE org_grants SET status='ENDED' WHERE scope_kind='ACCOUNT' AND role_code='DELEGATE_TRADER'")
            db.commit()
        r = hank.get('/api/trading/orders')
        self.assertTrue(r.status_code in (401, 403) or r.json()['items'] == [], r.text)
        with self.raw() as db:   # an organisation-wide grant: everything of the organisation, nothing of another
            db.execute("UPDATE org_grants SET status='ACTIVE', scope_kind='TENANT', scope_ids='{}' WHERE role_code='DELEGATE_TRADER'")
            db.commit()
        self.assertEqual(self.codes(hank, '/api/trading/orders'), ['GINA_1', 'GINA_2'])

    def test_the_session_scope_and_the_engine_view(self):
        _gina, hank, _ivan, g1, _g2 = self.world()
        token = hank.cookies.get('corei_session') or next(iter(hank.cookies.values()))
        tenant, accounts = context.session_scope(token)
        self.assertEqual((tenant, accounts), (str(self.tenant_of('gina')), g1['id']))
        alice_token = self.alice.cookies.get('corei_session') or next(iter(self.alice.cookies.values()))
        self.assertEqual(context.session_scope(alice_token)[1], '', 'a classic role in the first organisation is not narrowed')
        self.assertEqual(context.session_scope('no-such-session'), (None, ''))
        tokens = context.set_tenant(tenant, accounts=accounts)
        try:
            with store.transaction('write') as db:
                self.assertEqual(db.execute('SELECT count(*) AS n FROM pf_positions').fetchone()['n'], 1)
                with context.engine(db):   # the order engine adds up the organisation's other books for its risk check
                    self.assertEqual(db.execute('SELECT count(*) AS n FROM pf_positions').fetchone()['n'], 2)
                self.assertEqual(db.execute('SELECT count(*) AS n FROM pf_positions').fetchone()['n'], 1, 'and the limit is back')
        finally:
            context.reset(tokens)

    def test_buttons_can_ask_the_server_what_it_would_accept(self):
        gina, hank, _ivan, _g1, _g2 = self.world()
        ask = [['POST', '/api/cockpit/decisions/{decision_id}/approve'], ['POST', '/api/trading/orders/{order_id}/cancel'],
               ['POST', '/api/trading/orders/{order_id}/resolve'], ['POST', '/api/cockpit/protection/{step_id}/resolve'],
               ['PUT', '/api/cockpit/settings'], ['POST', '/api/no/such/route']]
        said = lambda c: {x['path']: x['allowed'] for x in self.ok(c.post(f'{A}/may', json={'items': ask}))['items']}   # noqa: E731
        trader = said(hank)     # a delegate trader: places and cancels, does not resolve an unknown order or change settings
        self.assertEqual((trader['/api/cockpit/decisions/{decision_id}/approve'], trader['/api/trading/orders/{order_id}/cancel'],
                          trader['/api/cockpit/protection/{step_id}/resolve']), (True, True, True))
        self.assertEqual((trader['/api/trading/orders/{order_id}/resolve'], trader['/api/cockpit/settings']), (False, False))
        self.assertIsNone(trader['/api/no/such/route'])
        viewer = said(self.kim)
        self.assertFalse(any(v for k, v in viewer.items() if k != '/api/no/such/route'), 'a view-only person is offered no action')
        owner = said(gina)
        self.assertTrue(all(v for k, v in owner.items() if k != '/api/no/such/route'))
        # the answer is the server's own check: what it says no to, the real request is refused for the same permission
        r = hank.post(f"/api/trading/orders/{self.ids['GINA_1']['order']}/resolve", json={'outcome': 'NOT_FILLED', 'reason': 'trying anyway'})
        self.assertEqual(r.status_code, 403)
        self.assertIn('risk.approve', r.text)
        self.assertEqual(self.client().post(f'{A}/may', json={'items': ask}).status_code, 401, 'signed out')
