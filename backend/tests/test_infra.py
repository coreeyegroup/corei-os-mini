"""Infrastructure console (release 0.12.0): health checks, the table view with secret
columns hidden, the editor's rules (read-only tables, controlled tables, stale rows,
reason and log) and the read-only SQL console. Needs COREI_TEST_DATABASE_URL."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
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
PASSWORD = 'Strong-pass-5521'


@unittest.skipUnless(os.getenv('COREI_TEST_DATABASE_URL'), 'Set COREI_TEST_DATABASE_URL for PostgreSQL integration tests')
class Infrastructure(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['COREI_TEST_DATABASE_URL']
        self.schema = 'test_inf_' + uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        with self.connect() as db:
            for path in sorted((Path(__file__).parents[1] / 'sql').glob('[0-9][0-9][0-9]_*.sql')):
                db.execute(path.read_text())
            db.execute("UPDATE cfg_policies SET value='{\"profile\": \"NONE\", \"overrides\": {}}' WHERE key IN ('strategy_evidence', 'risk_minimum')")  # tests before 0.58: no gate; governance tests choose a profile
            db.execute("UPDATE cfg_policies SET value=jsonb_set(value, '{preset}', '\"ALL_OFF\"') WHERE key='setup_gates'")  # tests before 0.59: gates off; gate tests choose
            for name, roles in (('alice', ['ADMIN', 'TRADING_OPS']), ('olly', ['TRADING_OPS'])):
                db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                           "VALUES (%s,%s,%s,%s,%s,false)", (uuid4(), name, name.title(), hash_password(PASSWORD), roles))
        self.folder = tempfile.TemporaryDirectory()
        self.patches = [patch('corei_os_mini.config_store._connect', self.connect),
                        patch.dict(os.environ, {'COREI_BROKER_KEY_FILE': str(Path(self.folder.name) / 'key')})]
        for p in self.patches:
            p.start()
        operator_auth.attempts.clear()
        self.alice, self.olly = self.sign_in('alice'), self.sign_in('olly')

    def tearDown(self):
        for c in (self.alice, self.olly):
            c.close()
        for p in reversed(self.patches):
            p.stop()
        self.folder.cleanup()
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    def connect(self, _=None):
        return psycopg.connect(self.url, options='-c TimeZone=UTC -c search_path=' + self.schema, row_factory=dict_row)

    def sign_in(self, username):
        client = TestClient(app, base_url='https://testserver', headers=HEADERS)
        self.assertEqual(client.post('/api/operator/login', json={'username': username, 'password': PASSWORD}).status_code, 200)
        return client

    def ok(self, result, status=200):
        self.assertEqual(result.status_code, status, result.text)
        return result.json() if result.content else None

    def test_health_lists_every_layer(self):
        report = self.ok(self.olly.get('/api/infra/health'))
        groups = {c['group'] for c in report['checks']}
        self.assertTrue({'Database', 'Services', 'Host', 'Broker tools'} <= groups)
        db = next(c for c in report['checks'] if c['name'] == 'PostgreSQL')
        self.assertEqual(db['status'], 'OK')
        migrations = next(c for c in report['checks'] if c['name'] == 'Migrations')
        self.assertEqual(migrations['status'], 'WARN')  # the test schema has no installer history
        # The database itself is for administrators only.
        self.ok(self.olly.get('/api/infra/database'), 403)
        self.ok(self.olly.get('/api/infra/tables/cfg_users'), 403)

    def test_requests_do_not_queue_on_the_session_and_health_shows_responsiveness(self):
        """1.43.3: last_seen_at is refreshed at most once a minute (no row lock per request); every API request is timed;
        Health > Responsiveness reports requests, slowest paths, API CPU, database waits and where background jobs run."""
        from corei_os_mini import responsiveness
        responsiveness._requests.clear()
        with self.connect() as db:
            db.execute("UPDATE cfg_sessions SET last_seen_at = now() - interval '5 minutes' FROM cfg_users u "
                       "WHERE u.id = cfg_sessions.user_id AND u.username='olly'")
            db.commit()
        r = self.olly.get('/api/operator/session')
        self.ok(r)
        self.assertRegex(r.headers['server-timing'], r'^app;dur=\d+$')

        def seen():
            with self.connect() as db:
                return db.execute("SELECT s.last_seen_at FROM cfg_sessions s JOIN cfg_users u ON u.id=s.user_id WHERE u.username='olly'").fetchone()['last_seen_at']
        first = seen()
        with self.connect() as db:
            self.assertLess(db.execute('SELECT now() - %s::timestamptz AS age', (first,)).fetchone()['age'].total_seconds(), 30, 'a stale session is refreshed')
        for _ in range(3):
            self.ok(self.olly.get('/api/operator/session'))
        self.assertEqual(seen(), first, 'within a minute the session row is not written again')
        # An idle time-out still signs the person out (it reads the last refresh).
        with self.connect() as db:
            db.execute("UPDATE org_tenants SET settings = settings || '{\"idle_minutes\": 5}'::jsonb")
            db.execute("UPDATE cfg_sessions SET last_seen_at = now() - interval '10 minutes' FROM cfg_users u WHERE u.id = cfg_sessions.user_id AND u.username='olly'")
            db.commit()
        self.ok(self.olly.get('/api/operator/session'), 401)
        with self.connect() as db:
            db.execute("UPDATE org_tenants SET settings = settings - 'idle_minutes'")
            db.commit()

        responsiveness.record('GET', '/api/config/accounts/' + str(uuid4()), 2400, 200)
        with self.assertLogs('corei_os_mini.responsiveness', 'WARNING') as logs:
            responsiveness.record('GET', '/api/md/plans', 1200, 200)
        self.assertIn('Slow request: GET /api/md/plans took 1200 ms', logs.output[0])
        report = self.ok(self.alice.get('/api/infra/health'))
        checks = {c['name']: c for c in report['checks'] if c['group'] in ('Responsiveness', 'Background jobs')}
        self.assertRegex(checks['Web requests (15 min)']['detail'], r'\d+ requests · median \d+ ms · 95% under \d+ ms · slowest 2400 ms · 2 over 1 s')
        self.assertIn('GET /api/config/accounts/{id} 2400 ms', checks['Slowest requests']['detail'])
        self.assertEqual(checks['Slowest requests']['status'], 'WARN')
        self.assertIn('API process CPU', checks)
        self.assertRegex(checks['Database waits now']['detail'], r'\d+ running · \d+ waiting on a lock · \d+ open transaction')
        self.assertEqual(checks['Intelligence engine']['detail'], 'not running now (no live lease)')
        with self.connect() as db:
            db.execute("INSERT INTO md_leases(name, holder, expires_at) VALUES ('intelligence-engine', %s, now() + interval '1 minute'), "
                       "('risk-monitor', 'core-node:1', now() + interval '1 minute')", (f'core-node:{os.getpid()}',))
            db.commit()
        checks = {c['name']: c for c in self.ok(self.alice.get('/api/infra/health'))['checks'] if c['group'] == 'Background jobs'}
        self.assertIn('runs in inside the web API — set COREI_INTEL_SERVICE=on', checks['Intelligence engine']['detail'])
        self.assertEqual(checks['Risk monitor']['detail'], 'runs in its own process (corei-os-mini-risk)')

    def test_manual_shows_each_person_their_own_pages_and_parts(self):
        """1.44.0 (DEC-208): the manual is filtered on the server — audience (platform, firm, individual), permissions and
        :::blocks; a page outside someone's reach answers 404 like a missing one; readers report wrong or missing parts;
        the developer sees documentation health (also in Infrastructure > Health)."""
        import tempfile
        from pathlib import Path
        from corei_os_mini import manual
        from corei_os_mini.operator_auth import Principal
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'pages').mkdir()
        (tmp / 'pages' / 'signals.md').write_text(
            '---\nid: signals\ntitle: Signals\ngroup: Pages\nview: Signals\naudience: everyone\norder: 3\n---\n'
            '# Signals\n\n## Formula proof {#proof}\nEvery formula is tested.\n\n:::platform\nInternals: truth.py, truth_cells.\n:::\n'
            ':::perm strategy.version.approve\nApprove a version here.\n:::\n:::firm\nYour firm\'s approvals.\n:::\n'
            ':::individual\nYour own account.\n:::\n:::note\nA note for everyone.\n:::\n')
        (tmp / 'pages' / 'infra.md').write_text('---\nid: infra\ntitle: Infrastructure\nview: Infrastructure\naudience: platform\n---\n# Infra\nServers.\n')
        (tmp / 'pages' / 'risk.md').write_text('---\nid: risk\ntitle: Risk\nview: Risk\npermissions: [risk.approve|risk.limit.edit]\n---\n# Risk\nLimits.\n')
        (tmp / 'STATUS.json').write_text('{"version": "1.44.0", "pages": {"signals": {"status": "review", "changes": ["1.44.1: proof"]}, "risk": {"status": "current"}}}')
        old = os.environ.get('COREI_MANUAL_DIR')
        os.environ['COREI_MANUAL_DIR'] = str(tmp)
        try:
            dev = manual.Reader(Principal(username='d', roles=frozenset(), platform_roles=frozenset({'PLATFORM_OWNER'})), 'FIRM')
            trader = manual.Reader(Principal(username='t', roles=frozenset({'TRADING_OPS'}), permissions=frozenset({'order.place'})), 'FIRM')
            approver = manual.Reader(Principal(username='a', roles=frozenset(), permissions=frozenset({'strategy.version.approve', 'risk.limit.edit'})), 'FIRM')
            person = manual.Reader(Principal(username='i', roles=frozenset()), 'INDIVIDUAL')
            ps = manual.pages()
            self.assertEqual([p for p in ('signals', 'infra', 'risk') if dev.sees(ps[p])], ['signals', 'infra', 'risk'], 'the developer sees everything')
            self.assertEqual([p for p in ('signals', 'infra', 'risk') if trader.sees(ps[p])], ['signals'])
            self.assertEqual([p for p in ('signals', 'infra', 'risk') if approver.sees(ps[p])], ['signals', 'risk'], 'any of the permissions')
            body = ps['signals']['body']
            self.assertEqual(ps['signals']['anchors'], ['proof'])
            for who, inside, outside in ((dev, ['Internals', 'Approve a version', 'Your firm', 'Your own account'], []),
                                         (trader, ["Your firm"], ['Internals', 'Approve a version', 'Your own account']),
                                         (approver, ['Approve a version', 'Your firm'], ['Internals', 'Your own account']),
                                         (person, ['Your own account'], ['Internals', 'Approve a version', 'Your firm'])):
                text = who.body(body)
                for x in inside + ['Every formula is tested', ':::note', 'A note for everyone']:
                    self.assertIn(x, text)
                for x in outside:
                    self.assertNotIn(x, text)
                self.assertNotIn(':::platform', text)

            # Through the API: olly (no platform role) sees Signals only; alice made developer sees everything.
            idx = self.ok(self.olly.get('/api/manual'))
            self.assertEqual([i['id'] for i in idx['items']], ['signals'])
            self.assertEqual(idx['items'][0]['status'], 'review')
            self.assertEqual(idx['items'][0]['changes'], ['1.44.1: proof'])
            pg = self.ok(self.olly.get('/api/manual/page/signals'))
            self.assertNotIn('Internals', pg['body'])
            self.assertIn('Your firm', pg['body'])
            self.ok(self.olly.get('/api/manual/page/infra'), 404)
            self.ok(self.olly.get('/api/manual/page/nothing'), 404)
            self.assertEqual([h['id'] for h in self.ok(self.olly.get('/api/manual/search?q=formula tested'))['items']], ['signals'])
            self.assertEqual(self.ok(self.olly.get('/api/manual/search?q=servers'))['items'], [], 'search never finds what you cannot read')
            self.ok(self.olly.get('/api/manual/health'), 403)
            self.ok(self.olly.post('/api/manual/feedback', json={'page_id': 'infra', 'kind': 'WRONG', 'body': 'nope'}), 404)
            fb = self.ok(self.olly.post('/api/manual/feedback', json={'page_id': 'signals', 'section': 'proof', 'kind': 'MISSING',
                                                                       'body': 'How do I read the t value?'}), 201)
            with self.connect() as db:
                db.execute("UPDATE cfg_users SET platform_roles = ARRAY['PLATFORM_OWNER'] WHERE username='alice'")
                db.commit()
            self.assertEqual({i['id'] for i in self.ok(self.alice.get('/api/manual'))['items']}, {'signals', 'infra', 'risk'})
            self.assertIn('Internals', self.ok(self.alice.get('/api/manual/page/signals'))['body'])
            h = self.ok(self.alice.get('/api/manual/health'))
            self.assertEqual(h['review'], ['signals'])
            self.assertIn('Overview', h['missing_views'])
            self.assertEqual(h['feedback'][0]['body'], 'How do I read the t value?')
            checks = {c['name']: c for c in self.ok(self.alice.get('/api/infra/health'))['checks'] if c['group'] == 'Documentation'}
            self.assertRegex(checks['Pages']['detail'], r'^3 pages · 1 up to date · 1 review pending')
            self.assertEqual(checks['Review pending']['detail'], 'code changed after these pages: signals')
            self.assertEqual(checks['Reports from readers']['detail'], '1 open')
            self.ok(self.alice.post(f"/api/manual/feedback/{fb['id']}", json={'status': 'DONE'}))
            self.assertEqual(self.ok(self.alice.get('/api/manual/health'))['feedback'], [])
        finally:
            if old is None:
                os.environ.pop('COREI_MANUAL_DIR', None)
            else:
                os.environ['COREI_MANUAL_DIR'] = old

    def test_the_real_signals_and_cockpit_pages_show_actions_only_to_those_who_may(self):
        """1.45.0: on the repository's own pages — no strategy.view, no page; approving steps only with trading.order.place."""
        from corei_os_mini import manual
        from corei_os_mini.operator_auth import Principal
        ps = manual.pages()
        who = lambda *perms: manual.Reader(Principal(username='x', roles=frozenset(), permissions=frozenset(perms)), 'FIRM')
        for pid in ('page-signals', 'page-cockpit'):
            self.assertFalse(who('account.view').sees(ps[pid]), pid)
            self.assertTrue(who('strategy.view').sees(ps[pid]), pid)
        viewer, trader = who('strategy.view'), who('strategy.view', 'trading.order.place')
        body = ps['page-cockpit']['body']
        self.assertNotIn('To approve a plan', viewer.body(body))
        self.assertNotIn('cockpit_watches', viewer.body(body))
        self.assertIn('To approve a plan', trader.body(body))
        # 1.47.0: the warning "only Pending plans expire" is gone with the defect; what replaced it is shown to everyone
        self.assertIn('Pending and Shown plans both expire', viewer.body(body))
        self.assertIn('What is checked when a plan is placed', viewer.body(body))
        sig = ps['page-signals']['body']
        self.assertNotIn('Promote to Production**. **Put on Watch', viewer.body(sig))
        self.assertIn('Promote to Production**. **Put on Watch', who('strategy.view', 'strategy.version.approve').body(sig))

    def test_table_view_hides_secrets_and_filters(self):
        overview = self.ok(self.alice.get('/api/infra/database'))
        modes = {t['name']: t['mode'] for t in overview['tables']}
        self.assertEqual((modes['cfg_audit_log'], modes['cfg_credentials'], modes['cfg_accounts'], modes['cfg_instruments']),
                         ('READ_ONLY', 'READ_ONLY', 'READ_ONLY', 'READ_ONLY'))
        self.assertEqual((modes['corei_paper_runs'], modes['cfg_user_prefs']), ('EDIT', 'EDIT'))
        users = self.ok(self.alice.get('/api/infra/tables/cfg_users'))
        self.assertEqual({r['password_hash'] for r in users['rows']}, {'••••••'})
        self.assertTrue(next(c for c in users['columns'] if c['name'] == 'password_hash')['secret'])
        self.assertEqual(users['total'], 2)
        found = self.ok(self.alice.get('/api/infra/tables/cfg_users', params={'f.username': 'OLL'}))
        self.assertEqual([r['username'] for r in found['rows']], ['olly'])
        self.assertEqual(self.ok(self.alice.get('/api/infra/tables/cfg_users', params={'q': 'alice'}))['total'], 1)
        ordered = self.ok(self.alice.get('/api/infra/tables/cfg_users', params={'sort': 'username', 'desc': 'true', 'limit': 1}))
        self.assertEqual((ordered['rows'][0]['username'], ordered['total']), ('olly', 2))
        self.ok(self.alice.get('/api/infra/tables/no_such_table'), 404)
        self.ok(self.alice.get('/api/infra/tables/bad;name'), 422)

    def test_editing_rules_and_log(self):
        row = {'run_id': '00000000-0000-0000-0000-0000000000aa', 'instrument_id': 'XAUUSD', 'strategy_id': 'S1', 'execution_mode': 'PAPER',
               'request_json': '{"a": 1}', 'result_json': '{}'}
        self.ok(self.alice.post('/api/infra/tables/corei_paper_runs/rows', json={'values': row, 'reason': 'no'}), 422)  # reason too short
        created = self.ok(self.alice.post('/api/infra/tables/corei_paper_runs/rows', json={'values': row, 'reason': 'Seed a test run'}), 201)
        table = self.ok(self.alice.get('/api/infra/tables/corei_paper_runs'))
        key = {k: created[k] for k in table['key']}
        # Values travel as text and are cast to the column type; bad input shows PostgreSQL's message.
        bad = self.ok(self.alice.patch('/api/infra/tables/corei_paper_runs/rows', json={
            'key': key, 'changes': {'request_json': '{not json'}, 'original': {'request_json': created['request_json']}, 'reason': 'Fix input'}), 422)
        self.assertIn('json', str(bad['detail']).lower())
        updated = self.ok(self.alice.patch('/api/infra/tables/corei_paper_runs/rows', json={
            'key': key, 'changes': {'strategy_id': 'S2'}, 'original': {'strategy_id': 'S1'}, 'reason': 'Correct the strategy'}))
        self.assertEqual(updated['strategy_id'], 'S2')
        # Someone else changed it meanwhile: refused.
        stale = self.ok(self.alice.patch('/api/infra/tables/corei_paper_runs/rows', json={
            'key': key, 'changes': {'strategy_id': 'S3'}, 'original': {'strategy_id': 'S1'}, 'reason': 'Correct again'}), 409)
        self.assertIn('changed since you loaded it', stale['detail'])
        # Read-only and secret: refused whatever the role.
        self.ok(self.alice.patch('/api/infra/tables/cfg_audit_log/rows', json={'key': {'id': '1'}, 'changes': {'reason': 'x'}, 'reason': 'Try it'}), 403)
        user = self.ok(self.alice.get('/api/infra/tables/cfg_user_prefs'))
        self.assertEqual(user['mode'], 'EDIT')
        self.ok(self.olly.patch('/api/infra/tables/corei_paper_runs/rows', json={
            'key': key, 'changes': {'strategy_id': 'S9'}, 'reason': 'Not an admin'}), 403)
        # Controlled configuration tables open only by policy.
        self.ok(self.alice.post('/api/infra/tables/cfg_instruments/rows', json={'values': {'symbol': 'XAUUSD'}, 'reason': 'Direct add'}), 403)
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='true'::jsonb WHERE key='infra_edit_controlled_tables'")
        self.assertEqual(self.ok(self.alice.get('/api/infra/tables/cfg_instruments'))['mode'], 'EDIT')
        self.ok(self.alice.post('/api/infra/tables/corei_paper_runs/rows/delete', json={'key': key, 'reason': 'Remove the test run'}), 204)
        log = self.ok(self.alice.get('/api/infra/edits'))['items']
        self.assertEqual([e['action'] for e in log], ['DELETE', 'UPDATE', 'INSERT'])
        self.assertEqual((log[1]['before']['strategy_id'], log[1]['after']['strategy_id'], log[1]['reason']), ('S1', 'S2', 'Correct the strategy'))
        with self.connect() as db, self.assertRaises(psycopg.Error):
            db.execute('DELETE FROM infra_data_edits')
        audit = [a['action'] for a in self.ok(self.alice.get('/api/config/audit'))['items']]
        self.assertTrue({'INFRA_INSERT', 'INFRA_UPDATE', 'INFRA_DELETE'} <= set(audit))

    def test_sql_console_is_read_only(self):
        result = self.ok(self.alice.post('/api/infra/query', json={'sql': 'SELECT username, roles FROM cfg_users ORDER BY username'}))
        self.assertEqual((result['columns'], [r['username'] for r in result['rows']]), (['username', 'roles'], ['alice', 'olly']))
        for statement, status in (('DELETE FROM cfg_users', 422), ('SELECT 1; DELETE FROM cfg_users', 422),
                                  ('SELECT password_hash FROM cfg_users', 403), ('SELECT * FROM cfg_credentials', 403),
                                  ("WITH x AS (DELETE FROM cfg_user_prefs RETURNING *) SELECT * FROM x", 422)):
            self.ok(self.alice.post('/api/infra/query', json={'sql': statement}), status)
        self.ok(self.olly.post('/api/infra/query', json={'sql': 'SELECT 1'}), 403)
