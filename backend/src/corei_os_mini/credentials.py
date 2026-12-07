"""Credential vault: authenticated encryption of connection and account secrets.

Owns: encrypting/decrypting secret field sets with AES-256-GCM, bound to the
credential's own ID so ciphertext cannot be swapped between records.
Does not own: which record a credential belongs to (config_store) or any HTTP
route that returns secrets. There is deliberately no API that reads a secret back;
decrypt() exists only for provider adapters running inside this process.

Key providers (S-8.2, 1.13.0):
  FILE (default): COREI_BROKER_KEY_FILE (default /etc/corei-os-mini/broker-credentials.key), 32 random bytes, mode
    0600, created by scripts/configure-broker-storage.py.
  COMMAND: COREI_BROKER_KEY_COMMAND, a command (run without a shell, 15 s limit) that prints the 32-byte key in
    base64 — e.g. a Vault or cloud-KMS CLI call, or ssh to a key host — so the key need not sit on this server's disk.
    Fetched once per process and kept in memory; a new key takes effect on restart. Its output is never logged.
Must never: store, log or return a secret in plain text, or reuse a nonce.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_CONTEXT = b'corei-credential-v2:'


class CredentialStorageUnavailable(RuntimeError):
    pass


_cached: dict[str, bytes] = {}


def key_source() -> str:
    return 'COMMAND' if os.getenv('COREI_BROKER_KEY_COMMAND', '').strip() else 'FILE'


def _command_key(command: str) -> bytes:
    import base64
    import binascii
    import shlex
    import subprocess
    if command in _cached:
        return _cached[command]
    try:
        done = subprocess.run(shlex.split(command), capture_output=True, timeout=15, check=False)  # noqa: S603 - operator-set command
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise CredentialStorageUnavailable(f'Credential key command could not run ({type(exc).__name__})') from None
    if done.returncode != 0:
        raise CredentialStorageUnavailable(f'Credential key command failed (exit {done.returncode})')
    try:
        key = base64.b64decode(done.stdout.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise CredentialStorageUnavailable('Credential key command must print the key in base64') from None
    if len(key) != 32:
        raise CredentialStorageUnavailable('Credential key command must print exactly 32 bytes (base64)')
    _cached[command] = key
    return key


def _key() -> bytes:
    command = os.getenv('COREI_BROKER_KEY_COMMAND', '').strip()
    if command:
        return _command_key(command)
    path = Path(os.getenv('COREI_BROKER_KEY_FILE', '/etc/corei-os-mini/broker-credentials.key'))
    try:
        with path.open('rb') as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
                raise CredentialStorageUnavailable('Credential key file must be a regular file with mode 0600')
            key = file.read(33)
    except OSError:
        raise CredentialStorageUnavailable('Credential key file is missing or unreadable') from None
    if len(key) != 32:
        raise CredentialStorageUnavailable('Credential key file must contain exactly 32 bytes')
    return key


def key_id(key: bytes | None = None) -> str:
    """Short fingerprint of the key (not the key): which key encrypted a record, so keys
    can be rotated and old records found."""
    import hashlib
    return hashlib.sha256(b'corei-key-id:' + (key or _key())).hexdigest()[:16]


FIX = ('Run the update once more (bash scripts/deploy-workstation.sh repairs the settings folder), or on the server: '
       'sudo chmod 755 /etc/corei-os-mini && sudo chown <service user> /etc/corei-os-mini/broker-credentials.key && '
       'sudo chmod 600 /etc/corei-os-mini/broker-credentials.key. A new server: bash scripts/setup-broker-accounts.sh.')


def storage_problem() -> str | None:
    """1.19.1: why saved passwords and tokens cannot be opened right now, with the fix (None: they can)."""
    try:
        _key()
        return None
    except CredentialStorageUnavailable as exc:
        return f'The server cannot open its credential key ({exc}). {FIX}'


def storage_ready() -> bool:
    try:
        _key()
        return True
    except CredentialStorageUnavailable:
        return False


def encrypt(credential_id: UUID, fields: dict[str, str], key: bytes | None = None) -> bytes:
    nonce = os.urandom(12)
    plaintext = json.dumps(fields, separators=(',', ':'), sort_keys=True).encode()
    return nonce + AESGCM(key or _key()).encrypt(nonce, plaintext, _CONTEXT + str(credential_id).encode())


def decrypt(credential_id: UUID, ciphertext: bytes, key: bytes | None = None) -> dict[str, str]:
    """For in-process use only, through config_store.use_credential (which logs each use)
    or an approved change request. Never expose through an HTTP route."""
    plaintext = AESGCM(key or _key()).decrypt(ciphertext[:12], ciphertext[12:], _CONTEXT + str(credential_id).encode())
    return json.loads(plaintext)
