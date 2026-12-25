"""Part 1 · Recovery and disk (1.46.0): what the platform says and does about the recovery chain.

OPS-02  Health reports "a restore to a chosen time is possible" only from the host tool's evidence (a verified base
        backup and an unbroken archive), never from the archiver counter alone; the two drills stay apart.
OPS-03  Every nightly step stores its own result; a failed step fails the run; a problem alerts once when it starts,
        again only after the repeat time, and once when it is over. A step that is not set up is not a failure.
L-06    One catch-up backup when the last good one is too old: one at a time, only with room on the disk.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from corei_os_mini import operator_auth
from corei_os_mini.api import app
from corei_os_mini.operator_auth import hash_password

PASSWORD = 'Strong-pass-5521'


def iso(**ago) -> str:
    """A moment that long before now. Taken when called, not when the file is loaded: in the full suite these tests run
    many minutes after collection, and a report "2 minutes old" must still be 2 minutes old."""
    return (datetime.now(timezone.utc) - timedelta(**ago)).isoformat()


def host_status(**over) -> dict:
    """What scripts/corei_recovery.py writes when everything is in order."""
    base = lambda name, days: {'id': name, 'status': 'COMPLETE', 'finished_at': iso(days=days), 'bytes': 4_000_000_000,   # noqa: E731
                               'verified': {'level': 'FILES', 'why': '', 'at': iso(hours=3)}, 'start_segment': '0000000100000019000000A0'}
    st = {
        'generated_at': iso(minutes=2), 'inventory_at': iso(hours=3), 'database_reachable': True,
        'settings': {'WINDOW_DAYS': '7', 'MIN_BACKUPS': '2', 'BASE_EVERY_DAYS': '7', 'DISK_WARN_PCT': '80', 'DISK_CRITICAL_PCT': '90', 'MIN_FREE_GB': '5'},
        'archiver': {'mode': 'on', 'archived': 4100, 'failed': 0, 'failing': False, 'last_ok_at': iso(minutes=4), 'waiting_files': 2},
        'volumes': [{'holds': ['backups', 'system', 'database'], 'total_bytes': 208 << 30, 'free_bytes': 60 << 30, 'used_pct': 71.2,
                     'inodes_free': 9_000_000, 'inodes_used_pct': 3.0}],
        'archive': {'files': 3900, 'bytes': 30 << 30, 'compressed': 2163, 'plain': 1737, 'damaged_count': 0, 'conflicts_count': 0, 'two_forms_count': 0,
                    'set_aside_count': 1, 'temporary_count': 0, 'other_count': 0, 'unchecked': 0, 'bytes_per_day': 3 << 30, 'days_to_full': 20.0,
                    'timelines': {'1': {'segments': 3899, 'gaps': []}}},
        'backups': [base('20261212T193000Z', 13), base('20261219T193000Z', 6)],
        'plan': {'mode': 'REPORT_ONLY', 'blocked': [], 'usable_backups': 2, 'window_covered': True, 'restorable_from': iso(days=13),
                 'restorable_to': iso(minutes=4), 'expire': {'files': 700, 'bytes': 9 << 30, 'backups': []},
                 'keep': {'backups': ['20261212T193000Z', '20261219T193000Z'], 'chain_complete': True}, 'hold': {}},
        'drill': {'latest': {'at': iso(days=2), 'ok': True, 'backup': '20261219T193000Z', 'target': iso(days=2, minutes=15),
                             'reached': iso(days=2, minutes=15), 'seconds': 412, 'checks': {'orders': '1200'}}},
        'problems': [], 'outside_check': {'configured': True, 'ok': True},
    }
    st['drill']['last_good'] = st['drill']['latest']
    st.update(over)
    return st


@unittest.skipUnless(os.getenv('COREI_TEST_DATABASE_URL'), 'Set COREI_TEST_DATABASE_URL for PostgreSQL integration tests')
class Recovery(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['COREI_TEST_DATABASE_URL']
        self.schema = 'test_rec_' + uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as admin:
            admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        with self.connect() as db:
            for path in sorted((Path(__file__).parents[1] / 'sql').glob('[0-9][0-9][0-9]_*.sql')):
                db.execute(path.read_text())
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                       "VALUES (%s,'alice','Alice',%s,ARRAY['ADMIN','TRADING_OPS','RISK_APPROVER'],false)", (uuid4(), hash_password(PASSWORD)))
        self.folder = tempfile.TemporaryDirectory()
        self.dir = Path(self.folder.name)
        self.backups = self.dir / 'backups'
        (self.backups / 'recovery').mkdir(parents=True)
        dump = self.dir / 'pg_dump'      # stands in for pg_dump: writes the --file it is given
        dump.write_text('#!/bin/sh\nfor a in "$@"; do case "$a" in --file=*) echo dump > "${a#--file=}";; esac; done\n')
        dump.chmod(0o755)
        self.patches = [patch('corei_os_mini.config_store._connect', self.connect),
                        patch.dict(os.environ, {'COREI_BACKUP_DIR': str(self.backups), 'COREI_MD_ROOT': str(self.dir / 'md'), 'COREI_PG_DUMP': str(dump),
                                                'COREI_DATABASE_URL': self.url})]
        for p in self.patches:
            p.start()
        os.environ.pop('COREI_OFFSITE_COMMAND', None)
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

    def rows(self, query: str, *params) -> list[dict]:
        with self.connect() as db:
            return db.execute(query, params).fetchall()

    def write_status(self, st: dict | None) -> None:
        path = self.backups / 'recovery' / 'status.json'
        if st is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(json.dumps(st))

    def health(self) -> dict:
        r = self.alice.get('/api/infra/health')
        self.assertEqual(r.status_code, 200, r.text)
        return {c['name']: c for c in r.json()['checks']}

    def alerts(self) -> list[dict]:
        return self.rows("SELECT severity, title, body FROM cfg_alert_outbox WHERE event='DATA_INTEGRITY' ORDER BY id")

    # ---------- OPS-03: nightly steps ----------

    def nightly(self, **steps):
        from corei_os_mini.md import jobs
        quiet = {name: (lambda: {}) for name in ('archive', 'journals', 'verify', 'backup', 'catalogues', '_oc_prune', '_gap_scan', '_offsite', '_retention')}
        with patch.multiple(jobs, **{**quiet, **steps}):
            return jobs.nightly()

    def test_a_failed_step_is_stored_later_steps_still_run_and_the_run_fails(self):
        from corei_os_mini.md import jobs

        def boom():
            raise RuntimeError('disk quota exceeded')
        ran = []
        out = self.nightly(archive=boom, backup=lambda: {'database': {'error': 'pg_dump: connection refused'}, 'files': {'files': 3}},
                           _retention=lambda: ran.append('retention') or {'days': 180})
        self.assertEqual(out['failed_steps'], ['archive', 'backup'])
        self.assertEqual(ran, ['retention'], 'a failure does not stop the steps after it')
        steps = {r['step']: r for r in self.rows("SELECT * FROM ops_job_runs WHERE job='nightly'")}
        self.assertEqual(len(steps), 9)
        self.assertEqual(len({r['run_id'] for r in steps.values()}), 1)
        self.assertEqual((steps['archive']['status'], steps['backup']['status'], steps['verify']['status']), ('FAILED', 'FAILED', 'OK'))
        self.assertIn('disk quota exceeded', steps['archive']['error'])
        self.assertIn('pg_dump: connection refused', steps['backup']['error'], 'an error a step returns counts, not only one it raises')
        self.assertTrue(all(r['finished_at'] for r in steps.values()))
        with patch.object(sys, 'argv', ['jobs', 'nightly']), patch.object(jobs, 'nightly', lambda: out), self.assertRaises(SystemExit) as stop:
            jobs.main()
        self.assertEqual(stop.exception.code, 1, 'the run ends as failed, so systemd and the operator see it')
        checks = self.health()
        self.assertEqual(checks['Nightly · archive']['status'], 'FAIL')
        self.assertIn('disk quota exceeded', checks['Nightly · archive']['detail'])
        self.assertEqual(checks['Nightly · verify']['status'], 'OK')

    def test_a_good_run_ends_ok_and_a_step_that_is_not_set_up_is_not_a_failure(self):
        from corei_os_mini.md import jobs
        out = self.nightly(_offsite=lambda: {'ok': False, 'error': 'Off-site copy is not configured: set COREI_OFFSITE_COMMAND'})
        self.assertEqual(out['failed_steps'], [])
        status = {r['step']: r['status'] for r in self.rows('SELECT step, status FROM ops_job_runs')}
        self.assertEqual(status['offsite'], 'NOT_SET_UP')
        self.assertEqual(set(status.values()), {'OK', 'NOT_SET_UP'})
        with patch.object(sys, 'argv', ['jobs', 'nightly']), patch.object(jobs, 'nightly', lambda: out):
            jobs.main()   # no SystemExit
        self.assertEqual(self.health()['Nightly · offsite']['status'], 'UNKNOWN')

    def test_two_nightly_runs_at_once_the_second_stands_down(self):
        from corei_os_mini.md import jobs
        with self.connect() as other:
            other.execute("SELECT pg_advisory_lock(hashtext('corei:nightly'))")
            out = self.nightly()
        self.assertIn('already running', out['skipped'])
        self.assertEqual(self.rows('SELECT 1 FROM ops_job_runs'), [])
        self.assertEqual(jobs.outcome(out)[0], 'SKIPPED')

    # ---------- OPS-02: what Health may claim ----------

    def test_health_never_reports_recoverability_from_the_archiver_counter_alone(self):
        self.write_status(None)
        with patch('corei_os_mini.recovery.archive_mode', lambda db: 'on'):
            pit = self.health()['Point-in-time recovery']
        self.assertEqual(pit['status'], 'WARN')
        self.assertIn('recovery-setup.sh install', pit['detail'])
        no_base = host_status(backups=[], plan={'mode': 'REPORT_ONLY', 'blocked': ['no verified base backup'], 'usable_backups': 0, 'window_covered': False,
                                                'restorable_from': None, 'restorable_to': None, 'expire': {'files': 0, 'bytes': 0, 'backups': []},
                                                'keep': {'backups': [], 'chain_complete': False}, 'hold': {}},
                              problems=[{'key': 'base', 'level': 'CRITICAL', 'text': 'No verified base backup exists: a restore to a chosen time is not possible'}])
        self.write_status(no_base)
        with patch('corei_os_mini.recovery.archive_mode', lambda db: 'on'):
            checks = self.health()
        self.assertEqual(checks['Point-in-time recovery']['status'], 'FAIL', 'the archiver is healthy, and still no restore is possible')
        self.assertEqual(checks['WAL archiving']['status'], 'OK')
        self.assertEqual(checks['Base backups']['status'], 'FAIL')

    def test_health_shows_each_part_of_the_recovery_chain_separately(self):
        st = host_status()
        st['drill']['latest'] = {'at': iso(hours=5), 'ok': False, 'backup': '20261219T193000Z', 'target': iso(hours=6), 'error': 'the archive ended before the chosen time', 'seconds': 30}
        self.write_status(st)
        with patch('corei_os_mini.recovery.archive_mode', lambda db: 'on'):
            checks = self.health()
        self.assertEqual(checks['Point-in-time recovery']['status'], 'OK')
        self.assertIn('13 days', checks['Point-in-time recovery']['detail'])
        self.assertIn('2 verified', checks['Base backups']['detail'])
        self.assertIn('6 days', checks['Base backups']['detail'])
        self.assertIn('30.0 GB', checks['WAL archive folder']['detail'])
        self.assertIn('2163 compressed', checks['WAL archive folder']['detail'])
        self.assertIn('20 days', checks['WAL archive folder']['detail'])
        drill = checks['Restore-to-a-time drill']
        self.assertEqual(drill['status'], 'WARN', 'the latest attempt failed')
        self.assertIn('the archive ended before the chosen time', drill['detail'])
        self.assertIn('last good 2 days ago', drill['detail'], 'the last good drill stays visible beside the failed attempt')
        self.assertIn('Dump', checks['Restore drill']['detail'], 'the older drill restores a dump, not a moment in time, and says so')
        self.assertIn('nothing is removed', checks['Expiry plan']['detail'])
        self.assertIn('700 archive files', checks['Expiry plan']['detail'])
        disk = checks['Disk · backups + system + database']
        self.assertEqual(disk['status'], 'OK')
        self.assertIn('inodes 3.0%', disk['detail'])
        self.assertEqual(checks['Recovery checks']['status'], 'OK')
        # The host watch stopped writing: the figures are old and say so.
        st['generated_at'] = iso(hours=2)
        self.write_status(st)
        with patch('corei_os_mini.recovery.archive_mode', lambda db: 'on'):
            checks = self.health()
        self.assertEqual(checks['Recovery checks']['status'], 'WARN')
        self.assertEqual(checks['Point-in-time recovery']['status'], 'WARN', 'old evidence is not shown as current')

    def test_disk_levels_follow_the_agreed_settings(self):
        st = host_status()
        st['volumes'][0].update(used_pct=85.2, free_bytes=30 << 30)
        self.write_status(st)
        self.assertEqual(self.health()['Disk · backups + system + database']['status'], 'WARN')
        st['volumes'][0].update(used_pct=40.0, inodes_used_pct=93.0)
        self.write_status(st)
        self.assertEqual(self.health()['Disk · backups + system + database']['status'], 'FAIL', 'a volume out of inodes is as full as one out of bytes')

    # ---------- OPS-03: alerts once, reminder, recovered ----------

    def watch(self, mode: str = 'on') -> dict:
        from corei_os_mini import config_store, recovery
        with patch('corei_os_mini.recovery.archive_mode', lambda db: mode):
            return recovery.watch(config_store.transaction)

    def fresh_backup(self):
        with self.connect() as db:
            db.execute("INSERT INTO md_backups(kind, finished_at, ok, path, bytes) VALUES ('DATABASE', now(), true, '/x/corei.dump', 1000)")

    def test_a_problem_alerts_once_reminds_after_the_repeat_time_and_says_when_it_is_over(self):
        self.fresh_backup()
        problem = {'key': 'disk:backups + system + database', 'level': 'WARNING', 'text': 'The volume holding backups + system + database is 85.2% full (30 GB free)'}
        self.write_status(host_status(problems=[problem]))
        self.assertEqual(self.watch()['raised'], 1)
        self.assertEqual(self.watch()['raised'], 0)
        self.assertEqual(self.watch()['raised'], 0)
        self.assertEqual([(a['severity'], a['title']) for a in self.alerts()], [('WARNING', 'Recovery and disk: ' + problem['text'])])
        with self.connect() as db:
            db.execute("UPDATE ops_conditions SET alerted_at = now() - interval '25 hours'")
        self.assertEqual(self.watch()['reminded'], 1)
        self.assertIn('Still open', self.alerts()[-1]['title'])
        # It gets worse: said at once, not after the repeat time.
        self.write_status(host_status(problems=[{**problem, 'level': 'CRITICAL', 'text': 'The volume holding backups + system + database is 91.0% full (18 GB free, inodes 3.0% used)'}]))
        self.assertEqual(self.watch()['raised'], 1)
        self.assertEqual(self.alerts()[-1]['severity'], 'CRITICAL')
        self.write_status(host_status())
        self.assertEqual(self.watch()['cleared'], 1)
        self.assertEqual(self.watch()['cleared'], 0)
        last = self.alerts()[-1]
        self.assertTrue(last['title'].startswith('Recovered: '), last)
        self.assertEqual(len(self.alerts()), 4)
        self.assertEqual([c['cleared_at'] is not None for c in self.rows('SELECT cleared_at FROM ops_conditions')], [True])

    def test_failed_nightly_steps_late_backups_and_a_silent_host_watch_reach_a_person(self):
        self.write_status(host_status(generated_at=iso(hours=3)))
        with self.connect() as db:
            db.execute("INSERT INTO md_backups(kind, started_at, finished_at, ok, path, bytes) VALUES ('DATABASE', now() - interval '102 hours', now() - interval '102 hours', true, '/x/a.dump', 1000)")
        self.nightly(journals=lambda: (_ for _ in ()).throw(RuntimeError('journal folder is read-only')),
                     _offsite=lambda: {'ok': False, 'error': 'Off-site copy is not configured: set COREI_OFFSITE_COMMAND'})
        self.watch()
        titles = ' | '.join(a['title'] for a in self.alerts())
        self.assertIn('Nightly step journals failed', titles)
        self.assertIn('102 hours', titles)
        self.assertIn('host recovery checks have not reported', titles)
        self.assertNotIn('offsite', titles, 'a step that is not set up does not raise an alarm every night')
        # The next night passes: the failure is reported as over.
        self.nightly()
        self.assertEqual(self.watch()['cleared'], 1)

    def test_archiving_on_without_the_host_checks_is_said_once(self):
        self.fresh_backup()
        self.write_status(None)
        self.assertEqual(self.watch('off')['raised'], 0, 'archiving off: point-in-time recovery was never promised')
        self.assertEqual(self.watch('on')['raised'], 1)
        self.assertIn('recovery-setup.sh install', self.alerts()[-1]['body'])

    # ---------- L-06: catch-up backup ----------

    def old_backup(self, hours: int, ok: bool = True):
        with self.connect() as db:
            db.execute("INSERT INTO md_backups(kind, started_at, finished_at, ok, path, bytes, error) VALUES ('DATABASE', now() - make_interval(hours => %s), "
                       "now() - make_interval(hours => %s), %s, '/x/a.dump', 1000, %s)", (hours, hours, ok, None if ok else 'failed'))

    def database_backups(self) -> list[dict]:
        return self.rows("SELECT ok, error, path FROM md_backups WHERE kind='DATABASE' ORDER BY id")

    def test_a_catch_up_backup_runs_once_when_the_last_good_one_is_too_old(self):
        from corei_os_mini import recovery
        self.old_backup(20)
        self.assertEqual(recovery.catch_up()['ran'], False, 'inside 26 hours nothing is due')
        with self.connect() as db:
            db.execute('DELETE FROM md_backups')
        self.old_backup(102)
        done = recovery.catch_up()
        self.assertTrue(done['ran'], done)
        rows = self.database_backups()
        self.assertEqual([r['ok'] for r in rows], [True, True])
        self.assertTrue(Path(rows[-1]['path']).is_file())
        self.assertEqual(recovery.catch_up()['ran'], False, 'a good backup now exists')

    def test_a_backup_already_running_is_not_started_twice(self):
        from corei_os_mini import recovery
        from corei_os_mini.md import jobs
        self.old_backup(102)
        with self.connect() as other:
            other.execute("SELECT pg_advisory_lock(hashtext('corei:backup'))")
            done = recovery.catch_up()
            manual = jobs.backup()
            asked = self.alice.post('/api/md/backups/run')
        self.assertFalse(done['ran'])
        self.assertIn('already running', done['why'])
        self.assertIn('already running', manual['skipped'])
        self.assertEqual((asked.status_code, asked.json()['started']), (202, False), asked.text)
        self.assertIn('already running', asked.json()['message'])
        self.assertEqual(len(self.database_backups()), 1, 'no second attempt was recorded or started')

    def test_too_little_room_defers_the_backup_with_a_reason_and_an_alert(self):
        from collections import namedtuple
        from corei_os_mini import recovery
        self.old_backup(102)
        usage = namedtuple('usage', 'total used free')
        with patch('corei_os_mini.md.jobs.shutil.disk_usage', lambda _: usage(200 << 30, 199 << 30, 1 << 30)):
            done = recovery.catch_up()
            again = recovery.catch_up()
        self.assertFalse(done['ran'])
        self.assertIn('1.0 GB free', done['why'])
        rows = self.database_backups()
        self.assertEqual(len(rows), 2, 'the deferred attempt is recorded once; the next hour does not repeat it')
        self.assertIn('Deferred', rows[-1]['error'])
        self.assertIn('not retried', again['why'])
        self.assertEqual(list((self.backups / 'db').glob('*')) if (self.backups / 'db').exists() else [], [], 'nothing was written')
        self.assertTrue(any('deferred' in a['body'].lower() for a in self.alerts()))

    def test_backups_not_set_up_means_no_catch_up_and_no_failure(self):
        from corei_os_mini import recovery
        from corei_os_mini.md import jobs
        with patch.dict(os.environ, {'COREI_BACKUP_DIR': ''}):
            self.assertFalse(recovery.catch_up()['ran'])
            self.assertEqual(jobs.outcome(jobs.backup())[0], 'NOT_SET_UP')


if __name__ == '__main__':
    unittest.main()
