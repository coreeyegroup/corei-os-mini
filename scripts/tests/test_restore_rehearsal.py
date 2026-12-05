"""Restore rehearsal (0.75.0): which backup it picks, how old it is, and how restored counts are judged."""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('restore_rehearsal', Path(__file__).resolve().parents[1] / 'restore-rehearsal.py')
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)


class RestoreRehearsal(unittest.TestCase):
    def test_newest_dump_and_its_time(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'db').mkdir()
            for stamp in ('20261129T010000Z', '20261130T020000Z'):
                (Path(d) / 'db' / f'corei-{stamp}.dump').write_bytes(b'x')
            newest = rr.newest_dump(Path(d))
            self.assertEqual(newest.name, 'corei-20261130T020000Z.dump')
            self.assertEqual(rr.dump_time(newest), datetime(2026, 11, 30, 2, tzinfo=timezone.utc))
            self.assertIsNone(rr.newest_dump(Path(d) / 'nowhere'))

    def test_the_drill_is_recorded_for_health_with_values_quoted_by_psql(self):
        sql, values = rr.drill_record({'result': 'PASSED', 'dump': '/b/db/corei-20261205T010000Z.dump', 'backup_age_hours': 5.5,
                                       'restore_seconds': 42.1, 'tables': [{'table': 'oms_orders', 'live': 3, 'restored': 3}]}, "o'neil")
        self.assertIn("INSERT INTO ops_restore_drills", sql)
        self.assertNotIn("o'neil", sql, 'values travel as psql variables, never inside the SQL text')
        self.assertEqual((values['ok'], values['dump'], values['age'], values['actor']), ('true', 'corei-20261205T010000Z.dump', '330.0', "o'neil"))
        self.assertEqual(json.loads(values['tables']), {'oms_orders': [3, 3]})
        self.assertEqual(rr.drill_record({'result': 'FAILED', 'error': 'pg_restore: x'}, 'root')[1]['ok'], 'false')

    def test_compare_judges_each_table(self):
        live = {t: 10 for t in rr.TABLES}
        restored = {**live, 'oms_orders': 8, 'oms_fills': 11}
        del restored['pf_positions']
        rows = {r['table']: r for r in rr.compare(live, restored)}
        self.assertEqual((rows['oms_orders']['state'], rows['oms_orders']['since_backup']), ('OK', 2), 'newer live records are expected')
        self.assertEqual(rows['oms_fills']['state'], 'MORE_THAN_LIVE')
        self.assertEqual(rows['pf_positions']['state'], 'MISSING_IN_RESTORE')
        self.assertEqual(rows['cfg_accounts']['state'], 'OK')

    def test_refuses_a_reference_url_that_can_redirect_the_comparison(self):
        invalid = (
            'postgresql://db.example.test/corei_ref',
            'postgresql://127.0.0.1:wrong/corei_ref',
            'postgresql:///corei_ref?host=db.example.test',
            'postgresql:///dbname=elsewhere',
        )
        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / 'workstation.env'
            for url in invalid:
                with self.subTest(url=url):
                    env.write_text(f'COREI_DATABASE_URL={url}\n')
                    with patch.object(rr, '_pg') as pg, patch('sys.argv', ['restore-rehearsal', '--env', str(env)]), \
                            redirect_stderr(io.StringIO()):
                        self.assertEqual(rr.main(), 2)
                    pg.assert_not_called()

    def test_a_cluster_on_another_local_port_is_used_by_every_tool(self):
        """1.14.1: the COREI cluster listens on 5433 next to another cluster on 5432; every PostgreSQL tool must use the
        live database's own port, or the rehearsal compares against (and creates in) the wrong cluster."""
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'db').mkdir()
            (base / 'db/corei-20261130T020000Z.dump').write_bytes(b'fixture')
            env = base / 'workstation.env'
            env.write_text(f'COREI_DATABASE_URL=postgresql://u:p@127.0.0.1:5433/corei_os_mini\nCOREI_BACKUP_DIR={base}\n')
            seen = []
            with patch.object(rr, '_bin', side_effect=lambda command: command), \
                    patch.object(rr.subprocess, 'run', side_effect=lambda args, **kw: (seen.append(args), subprocess.CompletedProcess(args, 0, 'oms_orders|1\n', ''))[1]), \
                    patch('sys.argv', ['restore-rehearsal', '--env', str(env)]), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rr.main()
            tools = [a for a in seen if a[:3] == ['sudo', '-u', 'postgres']]
            self.assertTrue(tools)
            for args in tools:
                self.assertEqual(args[4:6], ['-p', '5433'], args)

    def test_the_dump_is_read_by_this_process_not_by_postgres(self):
        """1.14.2: dumps are 0600 and owned by the service user; pg_restore runs as postgres and could not open the
        file. The rehearsal (root) opens it and hands it to pg_restore on standard input."""
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'db').mkdir()
            dump = base / 'db/corei-20261130T020000Z.dump'
            dump.write_bytes(b'fixture')
            env = base / 'workstation.env'
            env.write_text(f'COREI_DATABASE_URL=postgresql://127.0.0.1:5433/corei_os_mini\nCOREI_BACKUP_DIR={base}\n')
            calls = []

            def run(args, **kw):
                calls.append((args, kw.get('stdin')))
                return subprocess.CompletedProcess(args, 0, '', '')
            with patch.object(rr, '_bin', side_effect=lambda c: c), patch.object(rr.subprocess, 'run', side_effect=run), \
                    patch.object(rr, 'counts', return_value={t: 1 for t in rr.TABLES}), \
                    patch('sys.argv', ['restore-rehearsal', '--env', str(env)]), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rr.main()
            restore = [(a, s) for a, s in calls if 'pg_restore' in a]
            self.assertEqual(len(restore), 1)
            args, stdin = restore[0]
            self.assertNotIn(str(dump), args, 'postgres is not asked to open the file')
            self.assertEqual(stdin.name, str(dump))

    def test_only_cleans_up_databases_it_created(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'db').mkdir()
            (base / 'db/corei-20261130T020000Z.dump').write_bytes(b'fixture')
            env = base / 'workstation.env'
            env.write_text(f'COREI_DATABASE_URL=postgresql://127.0.0.1/corei_ref\nCOREI_BACKUP_DIR={base}\n')
            invocations = []

            def pg(args, **kw):
                invocations.append(args)
                action = args[0]
                return subprocess.CompletedProcess(args, int(action == failure), '', 'fixture failure')

            for failure, expected_result, cleanup in (
                ('', 0, 'DROPPED'), ('createdb', 1, 'NOT_CREATED'),
                ('pg_restore', 1, 'DROPPED'), ('dropdb', 1, 'FAILED'),
            ):
                with self.subTest(failure=failure):
                    invocations.clear()
                    with patch.object(rr, '_bin', side_effect=lambda command: command), \
                            patch.object(rr, '_pg', side_effect=pg), \
                            patch.object(rr, 'counts', return_value={table: 1 for table in rr.TABLES}), \
                            patch('sys.argv', ['restore-rehearsal', '--env', str(env)]), \
                            redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                        self.assertEqual(rr.main(), expected_result)
                    report = json.loads((base / 'restore-rehearsals.jsonl').read_text().splitlines()[-1])
                    scratch = report['scratch_database']
                    self.assertTrue(scratch.startswith(rr.SCRATCH_PREFIX))
                    self.assertEqual(invocations[0], ['createdb', scratch])
                    self.assertEqual([call for call in invocations if call[0] == 'dropdb'],
                                     [] if failure == 'createdb' else [['dropdb', scratch]])
                    self.assertEqual(report['scratch_cleanup'], cleanup)



class BackupKey(unittest.TestCase):
    def test_new_key_is_private_and_never_overwritten(self):
        import os
        spec2 = importlib.util.spec_from_file_location('backup_crypt', Path(__file__).resolve().parents[1] / 'backup-crypt.py')
        bc = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(bc)
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / 'backup.key'
            self.assertIn('Store a copy', bc.new_key(key, None))
            first = key.read_bytes()
            self.assertEqual((len(first), oct(key.stat().st_mode & 0o777)), (32, '0o600'))
            self.assertIn('already exists', bc.new_key(key, None))
            self.assertEqual(key.read_bytes(), first, 'an existing key is never replaced')


if __name__ == '__main__':
    unittest.main()
