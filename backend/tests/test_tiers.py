"""Per-organisation codes and isolation tiers (1.34.0, DEC-183).

Codes (account, connection, strategy, playbook, …) and firm-wide limits, kill switches and trading states are unique
inside one organisation: two organisations both have an account MAIN and their own firm-wide kill switch, and one
organisation's firm-wide switch never stops another's orders. An organisation moves to its own schema (pause, copy,
verify, switch; its requests then use its schema; its original shared rows are hidden from everyone else) and back
(rollback copies new and changed rows back); a move is refused while an order is in flight; jobs run once per tier;
a move to a dedicated database copies the organisation, its people and the catalogue rows, verifies, and the home
installation then sends its people to the dedicated instance."""
from __future__ import annotations

import importlib
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql

ta = importlib.import_module('test_access') if importlib.util.find_spec('test_access') else importlib.import_module('tests.test_access')
tmd = ta.tmd
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.access import context, tiers  # noqa: E402
from corei_os_mini.trading import risk  # noqa: E402

A = ta.A


class Tiers(ta.Access):
    test_individual_isolation_and_platform_access = None
    test_firm_roles_second_person_sod_and_end_dates = None
    test_delegation_is_scoped_to_named_accounts = None
    test_invitations_and_onboarding_modes = None
    test_self_approval_modes_and_classic_mirror = None

    def setUp(self):
        super().setUp()
        context.forget_moves()
        self.extra_schemas = []

    def tearDown(self):
        context.forget_moves()
        with psycopg.connect(self.url, autocommit=True) as admin:
            for s in self.extra_schemas:
                admin.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(s)))
            for s in admin.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'org\\_%%'").fetchall():
                admin.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(s[0])))
        super().tearDown()

    def person(self, name):
        self.ok(self.signup(name), 201)
        c = self.client(name)
        return c, self.ok(c.get(f'{A}/me'))['tenant']['id']

    def test_codes_and_firm_wide_controls_are_per_organisation(self):
        self.open_public()
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        gina, gid = self.person('gina')
        hank, hid = self.person('hank')
        self.account_in(gina, 'MAIN', prov['id'])
        self.account_in(hank, 'MAIN', prov['id'])     # the same codes in another organisation
        dup = gina.post('/api/config/connections', json={'provider_id': prov['id'], 'code': 'MAIN_C', 'name': 'again', 'platform': 'MT5',
                                                          'environment': 'DEMO', 'purpose': 'BOTH',
                                                          'settings': {'server_name': 'Srv', 'access_points': [{'name': 'a', 'host': '198.51.100.20', 'port': 443}]}})
        self.assertEqual(dup.status_code, 409, dup.text)
        self.assertIn('in this organisation', dup.json()['detail'])
        # firm-wide kill switch: one per organisation, and it stops only that organisation
        self.ok(gina.post('/api/trading/risk/kill-switches', json={'scope': 'FIRM', 'reason': 'gina stops her firm'}), 201)
        self.ok(hank.post('/api/trading/risk/kill-switches', json={'scope': 'FIRM', 'reason': 'hank stops his firm'}), 201)
        with store.transaction('read') as db:
            for_hank = risk.engaged(db, {'FIRM': hid})
            for_gina = risk.engaged(db, {'FIRM': gid})
        self.assertEqual([r['reason'] for r in for_hank], ['hank stops his firm'])
        self.assertEqual([r['reason'] for r in for_gina], ['gina stops her firm'])

    def test_move_to_own_schema_and_back(self):
        self.open_public()
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        ivy, iid = self.person('ivy')
        self.account_in(ivy, 'IVY1', prov['id'])
        url = f'{A}/platform/tenants/{iid}/tier'
        # in flight: refused, nothing changes, the organisation is not left paused
        with patch.object(tiers, '_in_flight', return_value=2):
            refused = self.ok(self.alice.post(url, json={'to': 'SCHEMA', 'reason': 'contract requires it'}))
        self.assertEqual(refused['state'], 'FAILED')
        self.ok(ivy.post('/api/access/platform/tenants/' + iid + '/tier', json={'to': 'SCHEMA', 'reason': 'not mine to do'}), 403)
        moved = self.ok(self.alice.post(url, json={'to': 'SCHEMA', 'reason': 'contract requires it'}))
        self.assertEqual(moved['state'], 'SWITCHED', moved)
        self.assertEqual(moved['verification']['cfg_accounts']['rows'], 1)
        self.assertEqual([s['step'] for s in moved['steps']], ['preflight', 'pause', 'copy', 'structure', 'verify', 'switch', 'resume'])
        schema = moved['target']
        self.extra_schemas.append(schema)
        context.forget_moves()
        # ivy works in her schema: reads her account, new rows land there
        self.assertEqual({a['code'] for a in self.ok(ivy.get('/api/config/accounts'))['items']}, {'IVY1'})
        self.account_in(ivy, 'IVY2', prov['id'])
        with self.raw() as db:
            in_schema = {r['code'] for r in db.execute(sql.SQL('SELECT code FROM {}.cfg_accounts').format(sql.Identifier(schema))).fetchall()}
            shared = {r['code'] for r in db.execute('SELECT code FROM cfg_accounts WHERE tenant_id=%s', (iid,)).fetchall()}
            paused = db.execute(sql.SQL("SELECT count(*) AS n FROM {}.risk_states WHERE trigger='TIER_MOVE'").format(sql.Identifier(schema))).fetchone()['n']
        self.assertEqual((in_schema, shared, paused), ({'IVY1', 'IVY2'}, {'IVY1'}, 0))
        # everyone else (system jobs included) no longer sees her original shared rows — checked as production runs (not a superuser)
        with self.raw() as db:
            db.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(ta.ROLE)))
            db.execute("SELECT set_config('corei.moved', %s, false)", (iid,))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM cfg_accounts WHERE code='IVY1'").fetchone()['n'], 0)
            db.execute("SELECT set_config('corei.moved', '', false)")
            self.assertEqual(db.execute("SELECT count(*) AS n FROM cfg_accounts WHERE code='IVY1'").fetchone()['n'], 1)
        # jobs: once for the shared tables, once inside the schema
        seen = tiers.each(lambda: str(context.current()))
        self.assertEqual(seen, ['None', iid])
        self.ok(self.alice.post(url, json={'to': 'SCHEMA', 'reason': 'again please'}), 409)
        # rollback: the new account comes back to the shared tables; the schema is kept, renamed, as evidence
        back = self.ok(self.alice.post(url + '/rollback', json={'reason': 'contract ended'}))
        self.assertEqual(back['state'], 'ROLLED_BACK', back)
        context.forget_moves()
        self.assertEqual({a['code'] for a in self.ok(ivy.get('/api/config/accounts'))['items']}, {'IVY1', 'IVY2'})
        with self.raw() as db:
            kept = db.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE %s", (schema + '_rb_%',)).fetchall()
            t = db.execute('SELECT isolation FROM org_tenants WHERE id=%s', (iid,)).fetchone()
        self.extra_schemas += [k['nspname'] for k in kept]
        self.assertEqual((len(kept), t['isolation']), (1, 'POOLED'))
        self.assertEqual([m['state'] for m in self.ok(self.alice.get(f'{A}/platform/tier-moves', params={'tenant_id': iid}))['items']],
                         ['ROLLED_BACK', 'SWITCHED', 'FAILED'])

    def test_move_to_a_dedicated_database(self):
        self.open_public()
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        jay, jid = self.person('jay')
        self.account_in(jay, 'JAY1', prov['id'])
        target = 'test_tgt_' + uuid4().hex[:12]   # a second COREI database (a schema on the test server stands in for it)
        self.extra_schemas.append(target)
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(target)))
        with psycopg.connect(self.url, options=f'-c search_path={target}') as db:
            for path in sorted((Path(__file__).parents[1] / 'sql').glob('[0-9][0-9][0-9]_*.sql')):
                db.execute(path.read_text())
        dsn = self.url + ('&' if '?' in self.url else '?') + 'options=' + '-c%20search_path%3D' + target
        with patch.dict(os.environ, {'COREI_TIER_DB_JAY': dsn}):
            moved = self.ok(self.alice.post(f'{A}/platform/tenants/{jid}/tier', json={'to': 'DATABASE', 'target': 'COREI_TIER_DB_JAY',
                                                                                      'url': 'https://jay.example.net', 'reason': 'dedicated instance'}))
            self.assertEqual(moved['state'], 'SWITCHED', moved)
            context.forget_moves()
            with psycopg.connect(dsn) as db:
                self.assertEqual(db.execute('SELECT code FROM cfg_accounts').fetchall(), [('JAY1',)])
                self.assertEqual(db.execute("SELECT count(*) FROM cfg_users WHERE username='jay'").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT count(*) FROM risk_states WHERE trigger='TIER_MOVE'").fetchone()[0], 0)
                db.execute("INSERT INTO cfg_account_groups(id, code, name, tenant_id) VALUES (%s, 'DESK', 'Desk', %s)",
                           (uuid4(), jid))
            gone = jay.get('/api/config/accounts')
            self.assertEqual(gone.status_code, 409)
            self.assertIn('https://jay.example.net', gone.json()['detail'])
            back = self.ok(self.alice.post(f'{A}/platform/tenants/{jid}/tier/rollback', json={'reason': 'instance retired'}))
            self.assertEqual(back['state'], 'ROLLED_BACK', back)
        context.forget_moves()
        self.ok(jay.get('/api/config/accounts'))
        with self.raw() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM cfg_account_groups WHERE code='DESK' AND tenant_id=%s", (jid,)).fetchone()['n'], 1,
                             'rows written on the dedicated instance come back')
