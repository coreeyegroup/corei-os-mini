#!/usr/bin/env python3
"""Backup encryption tool (S-8.1, release 1.14.0): make the backup key, and decrypt an off-site copy to restore it.

Why it exists: the nightly off-site copy (ops.offsite) is encrypted with a key kept separately from the credential
key. Without that key the copy cannot be restored, so making it is a deliberate step that reminds you to store a copy
of it off this server.
Purpose:
  new-key [--key-file PATH]      create the 32-byte key (mode 0600, owned by the service user); refuses to overwrite.
  decrypt FILE.enc OUT [--key-file PATH]   decrypt an off-site copy (wrong key, tampering or truncation are refused).
  encrypt FILE OUT [--key-file PATH]       encrypt a file the same way (for a manual copy).
Must never: overwrite an existing key; print the key; leave a partial decrypted file.
Dependencies: the backend package (ops.encrypt_file / decrypt_file).
Consumers: the operator; docs (Backups and restore).
Architectural position: operations tooling; not part of the running service.
"""
from __future__ import annotations

import argparse
import os
import pwd
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend' / 'src'))
DEFAULT_KEY = '/etc/corei-os-mini/backup.key'


def new_key(path: Path, owner: str | None) -> str:
    if path.exists():
        return f'{path} already exists; nothing changed.'
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
        f.write(os.urandom(32))
    if owner:
        user = pwd.getpwnam(owner)
        os.chown(path, user.pw_uid, user.pw_gid)
    return (f'Created {path} (32 bytes, mode 0600). Store a copy of this file OFF this server (password manager, USB key): '
            'without it the off-site copies cannot be restored.')


def main() -> int:
    from corei_os_mini import ops
    ap = argparse.ArgumentParser(description='COREI backup encryption')
    sub = ap.add_subparsers(dest='cmd', required=True)
    k = sub.add_parser('new-key'); k.add_argument('--key-file', default=DEFAULT_KEY); k.add_argument('--owner', default=os.environ.get('SUDO_USER'))
    for name in ('decrypt', 'encrypt'):
        p = sub.add_parser(name); p.add_argument('src', type=Path); p.add_argument('dst', type=Path); p.add_argument('--key-file', default=DEFAULT_KEY)
    a = ap.parse_args()
    if a.cmd == 'new-key':
        print(new_key(Path(a.key_file), a.owner))
        return 0
    key = Path(a.key_file).read_bytes()
    if len(key) != 32:
        print('The key file must hold exactly 32 bytes.', file=sys.stderr)
        return 2
    try:
        (ops.decrypt_file if a.cmd == 'decrypt' else ops.encrypt_file)(a.src, a.dst, key)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f'{a.cmd.title()}ed {a.src} → {a.dst}')
    return 0


if __name__ == '__main__':
    # 1.14.1: run with the platform's own Python (it has the database and crypto libraries), whatever python3 started us.
    _venv = Path(__file__).resolve().parents[1] / '.venv-workstation' / 'bin' / 'python'
    if _venv.exists() and Path(sys.prefix).resolve() != _venv.parents[1].resolve() and not os.environ.get('COREI_REEXEC'):
        os.environ['COREI_REEXEC'] = '1'   # once: never loop if that Python is not a real virtual environment
        os.execv(str(_venv), [str(_venv), str(Path(__file__).resolve()), *sys.argv[1:]])
    sys.exit(main())
