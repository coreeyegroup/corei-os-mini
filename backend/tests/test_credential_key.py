"""S-8.2 credential key providers: the key that encrypts broker credentials and two-factor secrets can come from a file
on this server (default) or from a command that fetches it from an external key service (Vault, a cloud KMS, a file on
another host). No database needed."""
import base64
import os
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from corei_os_mini import credentials


class CredentialKeyProviderTests(unittest.TestCase):
    def setUp(self):
        credentials._cached.clear()

    def command(self, script: str) -> dict:
        return {'COREI_BROKER_KEY_COMMAND': f'{sys.executable} -c "{script}"', 'COREI_BROKER_KEY_FILE': '/nonexistent'}

    def test_key_from_a_command(self):
        key = os.urandom(32)
        env = self.command(f"print('{base64.b64encode(key).decode()}')")
        with patch.dict(os.environ, env):
            self.assertEqual(credentials.key_source(), 'COMMAND')
            self.assertTrue(credentials.storage_ready())
            cid = uuid4()
            sealed = credentials.encrypt(cid, {'password': 'x'})
            self.assertEqual(credentials.decrypt(cid, sealed, key), {'password': 'x'}, 'the command key is the one used')
            self.assertEqual(credentials.key_id(), credentials.key_id(key))

    def test_a_failing_or_wrong_command_is_unavailable_and_says_why(self):
        for script, why in (("import sys; sys.exit(3)", 'exit 3'), ("print('c2hvcnQ=')", '32 bytes'), ("print('not base64!')", 'base64')):
            credentials._cached.clear()
            with self.subTest(script=script), patch.dict(os.environ, self.command(script)):
                self.assertFalse(credentials.storage_ready())
                with self.assertRaises(credentials.CredentialStorageUnavailable) as caught:
                    credentials.encrypt(uuid4(), {'a': 'b'})
                self.assertIn(why, str(caught.exception))

    def test_health_fails_when_the_key_cannot_be_reached(self):
        """1.19.1: a folder the service cannot enter was reported OK ("present, not readable by this check")."""
        from corei_os_mini.infra import credential_key_check
        with patch.dict(os.environ, {'COREI_BROKER_KEY_COMMAND': ''}), patch('pathlib.Path.stat', side_effect=PermissionError(13, 'denied')):
            status, detail = credential_key_check()
        self.assertEqual(status, 'FAIL')
        self.assertIn('deploy-workstation.sh', detail)

    def test_health_names_the_key_source(self):
        from corei_os_mini.infra import credential_key_check
        key = base64.b64encode(os.urandom(32)).decode()
        with patch.dict(os.environ, self.command(f"print('{key}')")):
            self.assertEqual(credential_key_check()[0], 'OK')
            self.assertIn('external key service', credential_key_check()[1])
        credentials._cached.clear()
        with patch.dict(os.environ, self.command('import sys; sys.exit(2)')):
            self.assertEqual(credential_key_check(), ('FAIL', 'external key service: Credential key command failed (exit 2)'))

    def test_file_is_the_default(self):
        with patch.dict(os.environ, {'COREI_BROKER_KEY_COMMAND': ''}):
            self.assertEqual(credentials.key_source(), 'FILE')


if __name__ == '__main__':
    unittest.main()
