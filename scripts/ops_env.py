#!/usr/bin/env python3
"""Workstation env-file editing for the operations set-up (release 1.14.1).

Why it exists: settings typed by hand into /etc/corei-os-mini/workstation.env went wrong (two commands pasted on one
line, a placeholder URL saved, the same key twice). setup-operations.sh sets each value through this file instead.
Purpose: get / set / unset one KEY in an env file — every earlier line for the key is replaced by one line, a value
with spaces is quoted, the file keeps its owner and mode and is replaced atomically; `pg` prints the live database's
port and name from COREI_DATABASE_URL; `deadman-ok` checks a ping URL is real (https, not the placeholder).
Must never: print other values (the file holds the database password); accept a value with a newline or a quote.
Dependencies: standard library only (runs with any python3). Consumers: scripts/setup-operations.sh, tests.
Architectural position: operations tooling; not part of the running service.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlparse


def read(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] == '"':
                v = v[1:-1]
            out[k.strip()] = v
    return out


def set_value(path: Path, key: str, value: str | None) -> None:
    if value is not None and any(c in value for c in '\n\r"'):
        raise ValueError(f'{key}: a value cannot contain a newline or a double quote.')
    lines = [line for line in path.read_text().splitlines() if line.split('=', 1)[0].strip() != key]
    if value is not None:
        lines.append(f'{key}="{value}"' if any(c in value for c in ' \t#') else f'{key}={value}')
    info = path.stat()
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text('\n'.join(lines) + '\n')
    os.chmod(tmp, info.st_mode & 0o777)
    try:
        os.chown(tmp, info.st_uid, info.st_gid)
    except PermissionError:
        pass
    os.replace(tmp, path)


def deadman_ok(url: str) -> bool:
    u = urlparse(url.strip())
    return u.scheme == 'https' and bool(u.hostname) and 'YOUR' not in url.upper().replace('YOURS', '') and len(u.path) > 1


def pg(path: Path) -> tuple[str, str]:
    u = urlparse(read(path).get('COREI_DATABASE_URL', 'postgresql:///corei_os_mini'))
    return str(u.port or 5432), u.path.lstrip('/') or 'corei_os_mini'


def main(argv: list[str]) -> int:
    cmd, path = argv[0], Path(argv[1])
    if cmd == 'get':
        print(read(path).get(argv[2], ''))
    elif cmd == 'set':
        set_value(path, argv[2], argv[3])
    elif cmd == 'unset':
        set_value(path, argv[2], None)
    elif cmd == 'pg':
        print(*pg(path))
    elif cmd == 'deadman-ok':
        return 0 if deadman_ok(argv[1]) else 1
    else:
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
