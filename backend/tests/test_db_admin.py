"""Database editor: rows added, edited and deleted; columns added, changed and dropped; tables created and dropped;
secrets stay masked and cannot be written; every change is audited; the database's own message is shown."""
import importlib
import importlib.util

test_configuration = importlib.import_module('test_configuration') if importlib.util.find_spec('test_configuration') \
    else importlib.import_module('tests.test_configuration')
Base = test_configuration.ConfigurationPostgresTests
R = 'admin test change'


class DatabaseEditor(Base):
    def test_rows_columns_tables(self):
        c = self.client
        tables = {t['name'] for t in c.get('/api/admin/db/tables').json()['items']}
        self.assertIn('cfg_providers', tables)
        r = c.post('/api/admin/db/tables', json={'apply': 'APPLY', 'name': 'scratch_notes', 'reason': R})
        self.assertEqual(r.status_code, 201, r.text)
        r = c.post('/api/admin/db/tables/scratch_notes/columns', json={'apply': 'APPLY', 'name': 'note', 'type': 'text', 'reason': R})
        self.assertEqual(r.status_code, 200, r.text)
        r = c.post('/api/admin/db/tables/scratch_notes/columns', json={'apply': 'APPLY', 'name': 'qty', 'type': 'integer', 'nullable': False, 'default': '0', 'reason': R})
        self.assertEqual(r.status_code, 200, r.text)
        row = c.post('/api/admin/db/tables/scratch_notes/rows', json={'values': {'note': 'first', 'qty': '3'}, 'reason': R}).json()
        self.assertEqual((row['note'], row['qty']), ('first', 3))
        r = c.patch('/api/admin/db/tables/scratch_notes/rows', json={'key': {'id': row['id']}, 'values': {'note': 'edited', 'qty': None}, 'reason': R})
        self.assertEqual(r.status_code, 422, 'NOT NULL refused')
        self.assertIn('The database refused', r.json()['detail'])
        r = c.patch('/api/admin/db/tables/scratch_notes/rows', json={'key': {'id': row['id']}, 'values': {'note': 'edited'}, 'reason': R})
        self.assertEqual(r.json()['note'], 'edited')
        r = c.patch('/api/admin/db/tables/scratch_notes/columns/note', json={'apply': 'APPLY', 'rename_to': 'memo', 'reason': R})
        self.assertIn('memo', [x['name'] for x in r.json()['columns']])
        listing = c.get('/api/admin/db/tables/scratch_notes/rows?q=edit').json()
        self.assertEqual((listing['total'], listing['rows'][0]['memo']), (1, 'edited'))
        r = c.post('/api/admin/db/tables/scratch_notes/columns/qty/drop', json={'apply': 'APPLY', 'confirm': 'qty', 'reason': R})
        self.assertEqual(r.status_code, 422, 'typed table.column needed')
        r = c.post('/api/admin/db/tables/scratch_notes/columns/qty/drop', json={'apply': 'APPLY', 'confirm': 'scratch_notes.qty', 'reason': R})
        self.assertNotIn('qty', [x['name'] for x in r.json()['columns']])
        r = c.post('/api/admin/db/tables/scratch_notes/rows/delete', json={'key': {'id': row['id']}, 'reason': R})
        self.assertEqual(r.status_code, 200)
        r = c.post('/api/admin/db/tables/scratch_notes/drop', json={'apply': 'APPLY', 'confirm': 'scratch_notes', 'reason': R})
        self.assertEqual(r.status_code, 204)
        self.assertEqual(c.get('/api/admin/db/tables/scratch_notes/rows').status_code, 404)
        with self.connect() as db:
            actions = [x['action'] for x in db.execute("SELECT action FROM cfg_audit_log WHERE entity='db:scratch_notes' ORDER BY id").fetchall()]
        self.assertEqual(actions, ['DB_CREATE_TABLE', 'DB_ADD_COLUMN', 'DB_ADD_COLUMN', 'DB_INSERT', 'DB_UPDATE', 'DB_CHANGE_COLUMN', 'DB_DROP_COLUMN', 'DB_DELETE', 'DB_DROP_TABLE'])

    def test_structure_change_in_production_drafts_a_migration(self):
        """CR-11 (1.26.0): AUTO in Production drafts a checked migration file and changes nothing; APPLY stays available."""
        c = self.client
        r = c.post('/api/admin/db/tables', json={'name': 'draft_only', 'reason': R})
        self.assertEqual(r.status_code, 201, r.text)
        m = r.json()['migration']
        self.assertTrue(m['checked'])
        self.assertRegex(m['filename'], r'^\d{3}_create_draft_only\.sql$')
        self.assertIn('CREATE TABLE "draft_only"', m['sql'])
        self.assertEqual(c.get('/api/admin/db/tables/draft_only/rows').status_code, 404, 'nothing created')
        r = c.post('/api/admin/db/tables', json={'name': 'applied_now', 'reason': R, 'apply': 'APPLY'})
        self.assertNotIn('migration', r.json())
        self.assertEqual(c.get('/api/admin/db/tables/applied_now/rows').status_code, 200)
        bad = c.post('/api/admin/db/tables/applied_now/columns', json={'name': 'x', 'type': 'integer', 'nullable': False, 'default': 'abc', 'reason': R})
        self.assertEqual(bad.status_code, 422, 'a draft that would not run is refused with the database\'s reason')
        ok = c.post('/api/admin/db/tables/applied_now/columns', json={'name': 'note', 'type': 'text', 'reason': R}).json()
        self.assertNotIn('note', [x['name'] for x in ok['columns']], 'checked, then rolled back')
        self.assertIn('ADD COLUMN "note" text', ok['migration']['sql'])
        d = c.post('/api/admin/db/tables/applied_now/drop', json={'confirm': 'applied_now', 'reason': R})
        self.assertEqual((d.status_code, d.json()['migration']['filename'][3:]), (200, '_drop_applied_now.sql'))
        self.assertEqual(c.get('/api/admin/db/tables/applied_now/rows').status_code, 200, 'still there')
        with self.connect() as db:
            n = db.execute("SELECT count(*) AS n FROM cfg_audit_log WHERE action='DB_MIGRATION_DRAFTED'").fetchone()['n']
        self.assertEqual(n, 3)

    def test_secrets_masked_and_not_writable(self):
        c = self.client
        with self.connect() as db:
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles) VALUES (gen_random_uuid(), 'bob', 'Bob', 'scrypt$secret', ARRAY['OBSERVER']) ON CONFLICT DO NOTHING")
        users = c.get('/api/admin/db/tables/cfg_users/rows').json()
        hashed = next(x for x in users['columns'] if x['name'] == 'password_hash')
        self.assertTrue(hashed['secret'])
        self.assertTrue(all(r['password_hash'] == '‹hidden›' for r in users['rows']))
        key = {k['name']: users['rows'][0][k['name']] for k in users['columns'] if k['primary_key']}
        r = c.patch('/api/admin/db/tables/cfg_users/rows', json={'key': key, 'values': {'password_hash': 'x'}, 'reason': R})
        self.assertEqual(r.status_code, 403, 'users are changed on the Users screen (one policy for both editors)')
        self.assertEqual(c.get('/api/admin/db/tables/no_such_table/rows').status_code, 404)
        self.assertEqual(c.post('/api/admin/db/tables', json={'name': 'Bad Name', 'reason': R}).status_code, 422)

    def test_delete_row_with_linked_rows(self):
        c = self.client
        p = self.post('providers', {'code': 'LINKED', 'name': 'Linked', 'kind': 'BROKER'})
        conn = self.post('connections', {'provider_id': p['id'], 'code': 'LINKED_SRV', 'name': 'Linked', 'platform': 'MT5', 'environment': 'DEMO', 'purpose': 'BOTH',
                                         'settings': {'server_name': 'L-Demo', 'access_points': [{'name': 'L-Demo', 'host': '198.51.100.9', 'port': 443}]}})
        a = self.post('accounts', {'connection_id': conn['id'], 'code': 'LINKED_1', 'name': 'L', 'external_account_id': '1', 'base_currency': 'USD'})
        with self.connect() as db:
            db.execute("INSERT INTO md_collection_plans(id, code, account_id, broker_symbol, purpose, created_by, updated_by) VALUES (gen_random_uuid(), 'LINKED_EURUSD', %s, 'EURUSD', 'RESEARCH', 'a', 'a')", (a['id'],))
        # Configuration tables follow the same policy as System › Tables: off → refused.
        self.assertEqual(c.post('/api/admin/db/tables/cfg_providers/rows/delete', json={'key': {'id': p['id']}, 'reason': R}).status_code, 403)
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='true'::jsonb WHERE key='infra_edit_controlled_tables'")
        r = c.post('/api/admin/db/tables/cfg_providers/rows/delete', json={'key': {'id': p['id']}, 'reason': R})
        self.assertEqual(r.status_code, 422)
        self.assertIn('foreign key', r.json()['detail'])
        linked = {(x['table'], x['action']): x['rows'] for x in c.post('/api/admin/db/tables/cfg_providers/rows/linked', json={'key': {'id': p['id']}}).json()['linked']}
        self.assertEqual((linked[('cfg_connections', 'delete')], linked[('cfg_accounts', 'delete')], linked[('md_collection_plans', 'delete')]), (1, 1, 1))
        r = c.post('/api/admin/db/tables/cfg_providers/rows/delete', json={'key': {'id': p['id']}, 'reason': R, 'with_linked': True})
        self.assertEqual(r.status_code, 200, r.text)
        with self.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM cfg_providers WHERE code='LINKED'").fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM md_collection_plans WHERE code='LINKED_EURUSD'").fetchone())

    def test_trading_ledger_is_never_edited_here(self):
        c = self.client
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='true'::jsonb WHERE key='infra_edit_controlled_tables'")
        for table in ('oms_orders', 'pf_positions', 'risk_limits', 'risk_kill_switches', 'pt_breaks', 'cfg_audit_log'):
            r = c.post(f'/api/admin/db/tables/{table}/rows', json={'values': {}, 'reason': R})
            self.assertEqual(r.status_code, 403, (table, r.text))
            r = c.post(f'/api/admin/db/tables/{table}/drop', json={'confirm': table, 'reason': R})
            self.assertEqual(r.status_code, 403, (table, r.text))
            r = c.post(f'/api/admin/db/tables/{table}/columns', json={'name': 'x_extra', 'type': 'text', 'nullable': True, 'reason': R})
            self.assertEqual(r.status_code, 403, (table, r.text))
        # The System › Tables editor reports the same rule.
        info = c.get('/api/infra/tables/oms_orders').json()
        self.assertEqual(info.get('mode'), 'READ_ONLY', info)

