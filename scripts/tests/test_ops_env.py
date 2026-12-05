"""ops_env (1.14.1): each setting written once, quoted when needed, placeholders refused, file mode kept."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('ops_env', Path(__file__).resolve().parents[1] / 'ops_env.py')
oe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oe)


class OpsEnv(unittest.TestCase):
    def test_set_replaces_every_earlier_line_and_quotes_spaces(self):
        with tempfile.TemporaryDirectory() as d:
            env = Path(d) / 'workstation.env'
            env.write_text('COREI_DATABASE_URL=postgresql://u:p@127.0.0.1:5433/corei_os_mini\nCOREI_DEADMAN_URL=https://hc-ping.com/YOUR-UUID\n'
                           'COREI_DEADMAN_URL=https://hc-ping.com/YOUR-UUID\n')
            env.chmod(0o600)
            oe.set_value(env, 'COREI_DEADMAN_URL', 'https://hc-ping.com/3f2a-real')
            oe.set_value(env, 'COREI_OFFSITE_COMMAND', 'rclone copy {file} offsite:corei-backups/')
            text = env.read_text()
            self.assertEqual(text.count('COREI_DEADMAN_URL='), 1)
            self.assertIn('COREI_OFFSITE_COMMAND="rclone copy {file} offsite:corei-backups/"', text)
            self.assertEqual(oe.read(env)['COREI_OFFSITE_COMMAND'], 'rclone copy {file} offsite:corei-backups/')
            self.assertEqual(oct(env.stat().st_mode & 0o777), '0o600')
            oe.set_value(env, 'COREI_DEADMAN_URL', None)
            self.assertNotIn('COREI_DEADMAN_URL', env.read_text())
            self.assertEqual(oe.pg(env), ('5433', 'corei_os_mini'))
            with self.assertRaises(ValueError):
                oe.set_value(env, 'X', 'a"b')

    def test_deadman_placeholder_is_refused(self):
        self.assertFalse(oe.deadman_ok('https://hc-ping.com/YOUR-UUID'))
        self.assertFalse(oe.deadman_ok('http://hc-ping.com/abc'))
        self.assertFalse(oe.deadman_ok('https://hc-ping.com/'))
        self.assertTrue(oe.deadman_ok('https://hc-ping.com/1b2c3d4e-0000-4f00-9000-123456789abc'))


if __name__ == '__main__':
    unittest.main()
