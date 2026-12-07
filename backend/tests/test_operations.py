"""Phase 3c operations (1.14.0): encrypted off-site backup copies, recorded restore drills, point-in-time recovery
status, the external dead-man check and alert escalation, retention of operational noise, and the load test."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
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

PASSWORD = 'Strong-pass-5521'


class BackupCrypt(unittest.TestCase):
    def test_round_trip_and_tamper_detection(self):
        from corei_os_mini import ops
        with tempfile.TemporaryDirectory() as d:
            src, enc, out = Path(d) / 'a.dump', Path(d) / 'a.enc', Path(d) / 'a.out'
            src.write_bytes(os.urandom(10_000))
            key = os.urandom(32)
            ops.encrypt_file(src, enc, key, chunk=4096)          # three chunks
            ops.decrypt_file(enc, out, key)
            self.assertEqual(out.read_bytes(), src.read_bytes())
            out.unlink()
            with self.assertRaises(ValueError):
                ops.decrypt_file(enc, out, os.urandom(32))         # wrong key
            data = bytearray(enc.read_bytes())
            data[100] ^= 1
            (Path(d) / 'bad').write_bytes(data)
            with self.assertRaises(ValueError):
                ops.decrypt_file(Path(d) / 'bad', out, key)        # one flipped bit
            whole = enc.read_bytes()
            (Path(d) / 'cut').write_bytes(whole[:len(whole) - 2000])
            with self.assertRaises(ValueError):
                ops.decrypt_file(Path(d) / 'cut', out, key)        # truncated: the last chunk is missing
            self.assertFalse(out.exists(), 'a failed decryption leaves no partial output')


@unittest.skipUnless(os.getenv('COREI_TEST_DATABASE_URL'), 'Set COREI_TEST_DATABASE_URL for PostgreSQL integration tests')
class Operations(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['COREI_TEST_DATABASE_URL']
        self.schema = 'test_ops_' + uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        with self.connect() as db:
            for path in sorted((Path(__file__).parents[1] / 'sql').glob('[0-9][0-9][0-9]_*.sql')):
                db.execute(path.read_text())
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                       "VALUES (%s,'alice','Alice',%s,ARRAY['ADMIN','TRADING_OPS','RISK_APPROVER'],false)", (uuid4(), hash_password(PASSWORD)))
        self.folder = tempfile.TemporaryDirectory()
        self.dir = Path(self.folder.name)
        key = self.dir / 'backup.key'
        key.write_bytes(os.urandom(32)); key.chmod(0o600)
        self.patches = [patch('corei_os_mini.config_store._connect', self.connect),
                        patch.dict(os.environ, {'COREI_BACKUP_DIR': str(self.dir / 'backups'), 'COREI_BACKUP_KEY_FILE': str(key),
                                                'COREI_MD_ROOT': str(self.dir / 'md')})]
        for p in self.patches:
            p.start()
        operator_auth.attempts.clear()
        self.alice = TestClient(app, base_url='https://testserver', headers={'x-corei-request': 'workstation'})
        self.assertEqual(self.alice.post('/api/operator/login', json={'username': 'alice', 'password': PASSWORD}).status_code, 200)

    def tearDown(self):
        self.alice.close()
        for p in reversed(self.patches):
            p.stop()
        self.folder.cleanup()
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    def connect(self, _=None):
        return psycopg.connect(self.url, options='-c TimeZone=UTC -c search_path=' + self.schema, row_factory=dict_row)

    def health(self) -> dict:
        r = self.alice.get('/api/infra/health')
        self.assertEqual(r.status_code, 200, r.text)
        return {c['name']: c for c in r.json()['checks']}

    def test_offsite_copy_is_encrypted_sent_and_recorded(self):
        from corei_os_mini import ops
        dumps = self.dir / 'backups' / 'db'
        dumps.mkdir(parents=True)
        dump = dumps / 'corei-20261205T010000Z.dump'
        dump.write_bytes(os.urandom(5000))
        # Not configured: recorded, never silent.
        out = ops.offsite()
        self.assertIn('COREI_OFFSITE_COMMAND', out['error'])
        remote = self.dir / 'remote'
        remote.mkdir()
        copier = self.dir / 'copy.py'
        copier.write_text('import shutil, sys; shutil.copy(sys.argv[1], sys.argv[2])\n')
        with patch.dict(os.environ, {'COREI_OFFSITE_COMMAND': f'{sys.executable} {copier} {{file}} {remote}'}):
            out = ops.offsite()
        self.assertTrue(out['ok'], out)
        sent = remote / (dump.name + '.enc')
        self.assertTrue(sent.is_file())
        self.assertNotEqual(sent.read_bytes()[:5000], dump.read_bytes(), 'only the encrypted copy leaves the server')
        back = self.dir / 'back.dump'
        ops.decrypt_file(sent, back, (self.dir / 'backup.key').read_bytes())
        self.assertEqual(back.read_bytes(), dump.read_bytes())
        self.assertFalse((dumps / (dump.name + '.enc')).exists(), 'the local encrypted copy is removed after sending')
        with patch.dict(os.environ, {'COREI_OFFSITE_COMMAND': f'{sys.executable} -c "import sys; sys.exit(4)" {{file}}'}):
            failed = ops.offsite()
        self.assertFalse(failed['ok'])
        with self.connect() as db:
            rows = db.execute("SELECT ok, error FROM md_backups WHERE kind='OFFSITE' ORDER BY id").fetchall()
            critical = db.execute("SELECT 1 FROM md_events WHERE kind='BACKUP' AND severity='CRITICAL'").fetchone()
        self.assertEqual([r['ok'] for r in rows], [False, True, False])
        self.assertIn('exit 4', rows[-1]['error'])
        self.assertIsNotNone(critical)
        self.assertEqual(self.health()['Off-site copy']['status'], 'FAIL')

    def test_restore_drill_and_point_in_time_recovery_in_health(self):
        from corei_os_mini import ops
        checks = self.health()
        self.assertEqual(checks['Restore drill']['status'], 'WARN')
        self.assertIn('scripts/restore-rehearsal.sh', checks['Restore drill']['detail'])
        self.assertIn(checks['Point-in-time recovery']['status'], ('OK', 'WARN'))
        with self.connect() as db:
            ops.record_restore_drill(db, {'ok': True, 'dump': 'corei-x.dump', 'backup_age_minutes': 300, 'restore_seconds': 42.5,
                                          'tables': {'oms_orders': [3, 3]}, 'actor': 'root'})
        self.assertEqual(self.health()['Restore drill']['status'], 'OK')
        with self.connect() as db:
            db.execute("UPDATE ops_restore_drills SET at = now() - interval '40 days'")
        self.assertEqual(self.health()['Restore drill']['status'], 'WARN', 'a drill older than 35 days is due again')

    def test_dead_man_ping_and_escalation(self):
        from corei_os_mini import alerts
        calls = []
        with patch.object(alerts, '_post', lambda url, payload, headers: calls.append(url)), \
                patch.dict(os.environ, {'COREI_DEADMAN_URL': 'https://hc.example/ping/abc'}):
            alerts.deadman(True)
            alerts.deadman(False)
        self.assertEqual(calls, ['https://hc.example/ping/abc', 'https://hc.example/ping/abc/fail'])
        with patch.dict(os.environ, {'COREI_DEADMAN_URL': ''}):
            alerts.deadman(True)                                    # not configured: nothing sent
        self.assertEqual(len(calls), 2)
        # A CRITICAL alert that could not be delivered is escalated once to every active channel.
        with self.connect() as db:
            a, b = uuid4(), uuid4()
            for cid, name in ((a, 'ops-mail'), (b, 'ops-telegram')):
                db.execute("INSERT INTO cfg_alert_channels(id, name, kind, target, events) VALUES (%s,%s,'WEBHOOK','https://x',ARRAY['ORDER_SENDING'])",
                           (cid, name))
            db.execute("INSERT INTO cfg_alert_outbox(event, severity, title, body, channel_id, status, attempts, last_error) "
                       "VALUES ('BACKUP','CRITICAL','Backup failed','disk full',%s,'FAILED',5,'timeout')", (a,))
            self.assertEqual(alerts.escalate(db), 2)
            self.assertEqual(alerts.escalate(db), 0, 'escalated once')
            rows = db.execute("SELECT channel_id, title FROM cfg_alert_outbox WHERE event='ESCALATION'").fetchall()
        self.assertEqual({r['channel_id'] for r in rows}, {a, b})
        self.assertIn('Backup failed', rows[0]['title'])

    def test_retention_purges_operational_noise_only(self):
        from corei_os_mini import ops
        old = datetime.now(timezone.utc) - timedelta(days=400)
        with self.connect() as db:
            db.execute("INSERT INTO md_events(kind, severity, at) VALUES ('ARCHIVE','INFO',%s), ('ARCHIVE','INFO',now())", (old,))
            db.execute("INSERT INTO cfg_alert_outbox(event, severity, title, body, status, created_at) VALUES "
                       "('X','INFO','t','b','SENT',%s), ('X','INFO','t','b','PENDING',%s)", (old, old))
            db.execute("INSERT INTO cfg_audit_log(actor, action, entity, entity_id, occurred_at) VALUES ('t','X','y','z',%s)", (old,))
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='180' WHERE key='ops_retention_days'")
        out = ops.retention()
        self.assertEqual(out['md_events'], 1)
        self.assertEqual(out['cfg_alert_outbox'], 1, 'only delivered alerts are purged')
        self.assertNotIn('cfg_audit_log', out, 'the audit log is never purged')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM md_events').fetchone()['n'], 1)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM cfg_alert_outbox WHERE status='PENDING'").fetchone()['n'], 1)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM cfg_audit_log').fetchone()['n'] >= 1, True)

    def test_load_test_reports_ingest_and_query_rates(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('load_test', Path(__file__).parents[2] / 'scripts' / 'load-test.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        result = mod.run(ticks=3000, symbols=3)
        self.assertEqual(result['ticks'], 3000)
        self.assertGreater(result['ingest_per_second'], 0)
        self.assertGreater(result['bars_query_ms'], 0)
        self.assertEqual(result['left_behind'], 0, 'the load test removes its own rows')


if __name__ == '__main__':
    unittest.main()
