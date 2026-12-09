import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('setup_database', Path(__file__).parents[1] / 'configure-workstation-database.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class DatabaseSetupTests(unittest.TestCase):
    def test_migrations_are_transactional_and_checksum_guarded(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / '001_example.sql'
            file.write_text('CREATE TABLE example(id INT);')
            sql = setup.migration_sql([file])
            self.assertTrue(sql.startswith('BEGIN;'))
            self.assertTrue(sql.endswith('COMMIT;'))
            self.assertIn('pg_advisory_xact_lock', sql)
            self.assertIn('Applied migration checksum changed', sql)
            self.assertIn('IF NOT EXISTS', sql)
            self.assertIn('END;\n$migration_', sql)

    def test_application_connection_is_explicit_and_secret_is_not_in_arguments(self):
        from subprocess import CompletedProcess
        with patch.object(setup.subprocess, 'run', return_value=CompletedProcess([], 0, 'ok\n', '')) as run:
            self.assertEqual(setup.invoke('SELECT 1', 'private_password'), 'ok')
            args = run.call_args.args[0]
            self.assertNotIn('private_password', ' '.join(args))
            self.assertIn('5433', args)
            self.assertIn('127.0.0.1', args)
            self.assertEqual(run.call_args.kwargs['env']['PGPASSWORD'], 'private_password')

    def test_postgres_errors_do_not_disclose_sql(self):
        from subprocess import CompletedProcess
        with patch.object(setup.subprocess, 'run', return_value=CompletedProcess([], 1, '', 'PASSWORD secret_value')):
            with self.assertRaises(RuntimeError) as error:
                setup.invoke("CREATE ROLE x PASSWORD 'secret_value'")
            self.assertNotIn('secret_value', str(error.exception))

    def test_wrong_cluster_stops_before_credentials_or_mutation(self):
        with patch.object(setup.os, 'geteuid', return_value=0), patch.object(Path, 'is_file', return_value=True), patch.object(setup, 'invoke', return_value='14\n/var/lib/postgresql/14/main') as invoke:
            with self.assertRaises(SystemExit):
                setup.main()
            self.assertEqual(invoke.call_count, 1)

    def test_existing_role_without_credentials_is_not_reset(self):
        with patch.object(setup.os, 'geteuid', return_value=0), patch.object(Path, 'is_file', return_value=True), patch.object(Path, 'exists', return_value=False), patch.object(setup, 'invoke', side_effect=['18\n'+setup.DATA_DIRECTORY, '1', setup.ROLE]) as invoke:
            with self.assertRaises(SystemExit):
                setup.main()
            self.assertEqual(invoke.call_count, 3)

    def test_foreign_database_owner_is_not_changed(self):
        with patch.object(setup.os, 'geteuid', return_value=0), patch.object(Path, 'is_file', return_value=True), patch.object(setup, 'invoke', side_effect=['18\n'+setup.DATA_DIRECTORY, '1', 'other_project']) as invoke:
            with self.assertRaises(SystemExit):
                setup.main()
            self.assertEqual(invoke.call_count, 3)


if __name__ == '__main__':
    unittest.main()


class MigrationPauseTests(unittest.TestCase):
    def files(self, folder):
        f = Path(folder) / '107_x.sql'
        f.write_text('SELECT 1;')
        return [f]

    def test_lock_timeout_is_set_in_the_migration_transaction(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIn("SET LOCAL lock_timeout", setup.migration_sql(self.files(folder)))

    def test_pending_update_pauses_services_and_retries_a_deadlock(self):
        deadlock = RuntimeError('Database update failed; nothing was changed (all migrations run in one transaction).\nERROR:  deadlock detected')
        with tempfile.TemporaryDirectory() as folder, patch.object(setup, 'pending', return_value=['107_x.sql']), \
                patch.object(setup, 'active_units', return_value=['corei-os-mini-workstation']), patch.object(setup.time, 'sleep'), \
                patch.object(setup.subprocess, 'run') as run, patch.object(setup, 'invoke', side_effect=[deadlock, 'ok']) as invoke:
            setup.apply_migrations(self.files(folder), 'pw')
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0], ['systemctl', 'stop', 'corei-os-mini-workstation'])
        self.assertFalse(any(c.args[0][:2] == ['systemctl', 'start'] for c in run.call_args_list), 'deploy starts them after success')

    def test_failed_update_starts_the_services_again(self):
        bad = RuntimeError('Database update failed; nothing was changed (all migrations run in one transaction).\nERROR:  syntax error')
        with tempfile.TemporaryDirectory() as folder, patch.object(setup, 'pending', return_value=['107_x.sql']), \
                patch.object(setup, 'active_units', return_value=['corei-os-mini-workstation', 'corei-os-mini-collector']), \
                patch.object(setup.subprocess, 'run') as run, patch.object(setup, 'invoke', side_effect=bad) as invoke:
            with self.assertRaises(RuntimeError):
                setup.apply_migrations(self.files(folder), 'pw')
        self.assertEqual(invoke.call_count, 1, 'a real error is not retried')
        self.assertEqual(run.call_args_list[-1].args[0], ['systemctl', 'start', 'corei-os-mini-workstation', 'corei-os-mini-collector'])

    def test_nothing_pending_leaves_services_running(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(setup, 'pending', return_value=[]), \
                patch.object(setup.subprocess, 'run') as run, patch.object(setup, 'invoke', return_value='') as invoke:
            setup.apply_migrations(self.files(folder), 'pw')
        run.assert_not_called()
        self.assertEqual(invoke.call_count, 1)

