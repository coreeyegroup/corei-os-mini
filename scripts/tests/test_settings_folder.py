"""deploy-workstation (1.19.1): the settings folder stays reachable by the service user, so the credential key opens.

enable-bridge-tunnels.sh (1.12.x) set /etc/corei-os-mini to 0750 root:root; the service user could no longer open the
credential key and every saved password, bridge token and broker login failed. Each deployment now repairs it."""
from __future__ import annotations

import importlib.util
import os
import pwd
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('deploy_workstation', Path(__file__).resolve().parents[1] / 'deploy-workstation.py')
dw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dw)


class SettingsFolder(unittest.TestCase):
    def test_a_locked_folder_is_opened_and_the_key_stays_private(self):
        user = pwd.getpwuid(os.getuid()).pw_name
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / 'corei-os-mini'
            folder.mkdir()
            key = folder / 'broker-credentials.key'
            key.write_bytes(os.urandom(32))
            key.chmod(0o644)
            folder.chmod(0o750)
            notes = dw.repair_settings_folder(user, folder)
            self.assertEqual(oct(folder.stat().st_mode & 0o777), '0o755')
            self.assertEqual(oct(key.stat().st_mode & 0o777), '0o600')
            self.assertTrue(any('0750' in n for n in notes), notes)
            self.assertEqual(dw.repair_settings_folder(user, folder), [], 'nothing to repair the second time')

    def test_missing_folder_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(dw.repair_settings_folder(pwd.getpwuid(os.getuid()).pw_name, Path(d) / 'absent'), [])


if __name__ == '__main__':
    unittest.main()
