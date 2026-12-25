"""Operations (Phase 3c, 1.14.0): encrypted off-site backup copies, restore-drill records and retention.

Why it exists: a backup on the same server (or the same disk) is lost with it; a backup never restored is a hope; and
operational noise grows until it slows the database. The audit (S-8.1, S-8.5) asked for an encrypted copy off the
server, a recorded restore drill, and retention.
Purpose:
  - encrypt_file / decrypt_file: streaming AES-256-GCM in chunks (4 MiB), each chunk authenticated with its position
    and a final flag, so a flipped bit, a reordered or a missing chunk (truncation) is detected.
  - offsite(): the newest database dump → encrypted with the backup key (COREI_BACKUP_KEY_FILE, separate from the
    credential key) → handed to COREI_OFFSITE_COMMAND ({file} is the encrypted file; e.g. rclone, scp, aws s3 cp) →
    recorded in md_backups (OFFSITE); a failure is a CRITICAL market-data event (alerted).
  - record_restore_drill(): stores a restore rehearsal's result (scripts/restore-rehearsal.py).
  - retention(): deletes operational noise older than ops_retention_days (≥ 30) from a fixed list of tables.
Must never: send an unencrypted dump off the server; leave a partial decrypted file; purge orders, fills, positions,
risk decisions, reconciliation evidence or the audit log; run the off-site command through a shell.
Dependencies: config_store (policies, transactions), md.store (events), cryptography (AES-GCM, already installed).
Consumers: md.jobs (nightly), infra (health), scripts/backup-crypt.py, scripts/restore-rehearsal.py.
Architectural position: operations, beside md.jobs.
"""
from __future__ import annotations

import os
import shlex
import stat
import struct
import subprocess
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg.types.json import Jsonb

from . import config_store as store

MAGIC = b'COREIBK1'
CHUNK = 4 * 1024 * 1024


# ---------- encryption ----------

def _aad(file_id: bytes, index: int, final: bool) -> bytes:
    return MAGIC + file_id + struct.pack('>IB', index, 1 if final else 0)


def encrypt_file(src: Path, dst: Path, key: bytes, chunk: int = CHUNK) -> None:
    aes, file_id = AESGCM(key), os.urandom(8)
    tmp = dst.with_name(dst.name + '.tmp')
    with open(src, 'rb') as fin, open(tmp, 'wb') as fout:
        os.chmod(tmp, 0o600)
        fout.write(MAGIC + file_id)
        index, block = 0, fin.read(chunk)
        while True:
            nxt = fin.read(chunk)
            final = not nxt
            sealed = aes.encrypt(file_id + struct.pack('>I', index), block, _aad(file_id, index, final))
            fout.write(struct.pack('>IB', len(sealed), 1 if final else 0) + sealed)
            if final:
                break
            index, block = index + 1, nxt
    os.replace(tmp, dst)


def decrypt_file(src: Path, dst: Path, key: bytes) -> None:
    """Raises ValueError on a wrong key, any change, reordering or truncation; never leaves a partial output."""
    aes = AESGCM(key)
    tmp = dst.with_name(dst.name + '.tmp')
    try:
        with open(src, 'rb') as fin, open(tmp, 'wb') as fout:
            os.chmod(tmp, 0o600)
            head = fin.read(16)
            if len(head) != 16 or head[:8] != MAGIC:
                raise ValueError('Not a COREI encrypted backup.')
            file_id, index, final = head[8:], 0, False
            while not final:
                meta = fin.read(5)
                if len(meta) != 5:
                    raise ValueError('The encrypted backup is truncated (its last part is missing).')
                size, flag = struct.unpack('>IB', meta)
                sealed = fin.read(size)
                if len(sealed) != size:
                    raise ValueError('The encrypted backup is truncated.')
                final = flag == 1
                try:
                    fout.write(aes.decrypt(file_id + struct.pack('>I', index), sealed, _aad(file_id, index, final)))
                except InvalidTag:
                    raise ValueError('The encrypted backup does not open with this key, or it was changed.') from None
                index += 1
            if fin.read(1):
                raise ValueError('The encrypted backup has extra data after its end.')
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink()


def backup_key() -> bytes:
    path = Path(os.getenv('COREI_BACKUP_KEY_FILE', '/etc/corei-os-mini/backup.key'))
    try:
        info = path.stat()
        key = path.read_bytes()
    except OSError:
        raise RuntimeError(f'Backup key {path} is missing: create it with scripts/backup-crypt.py new-key (and keep a copy off the server).') from None
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077 or len(key) != 32:
        raise RuntimeError(f'Backup key {path} must be a 32-byte file with mode 0600.')
    return key


# ---------- off-site copy ----------

def _row(kind: str) -> int:
    with store.transaction('write') as db:
        return db.execute('INSERT INTO md_backups(kind) VALUES (%s) RETURNING id', (kind,)).fetchone()['id']


def _done(row_id: int, ok: bool, path: str | None = None, size: int | None = None, error: str | None = None) -> None:
    with store.transaction('write') as db:
        db.execute('UPDATE md_backups SET finished_at=now(), ok=%s, path=%s, bytes=%s, files=%s, error=%s WHERE id=%s',
                   (ok, path, size, 1 if ok else None, error, row_id))


def _event(severity: str, detail: dict) -> None:
    from .md import store as md
    md.event('BACKUP', severity, detail=detail)


def offsite() -> dict:
    """Encrypt the newest database dump and hand it to COREI_OFFSITE_COMMAND. Recorded whether it worked or not."""
    row = _row('OFFSITE')
    command = os.getenv('COREI_OFFSITE_COMMAND', '').strip()
    target = os.getenv('COREI_BACKUP_DIR', '').strip()
    enc = None
    try:
        if not command:
            raise LookupError('Off-site copy is not configured: set COREI_OFFSITE_COMMAND (e.g. rclone copy {file} remote:corei/) '
                              'and COREI_BACKUP_KEY_FILE in /etc/corei-os-mini/workstation.env')
        dumps = sorted(Path(target).glob('db/corei-*.dump')) if target else []
        if not dumps:
            raise LookupError('No database dump to copy yet (COREI_BACKUP_DIR/db).')
        dump = dumps[-1]
        enc = dump.with_name(dump.name + '.enc')
        encrypt_file(dump, enc, backup_key())
        args = [a.replace('{file}', str(enc)) for a in shlex.split(command)]
        if str(enc) not in args:
            args.append(str(enc))
        result = subprocess.run(args, capture_output=True, timeout=3600, check=False)  # noqa: S603 - operator-set command, no shell
        if result.returncode:
            raise RuntimeError(f'COREI_OFFSITE_COMMAND failed (exit {result.returncode}): '
                               + (result.stderr or b'').decode(errors='replace').strip()[-200:])
        size = enc.stat().st_size
        _done(row, True, enc.name, size)
        return {'ok': True, 'file': enc.name, 'bytes': size}
    except LookupError as exc:
        _done(row, False, error=str(exc))
        _event('WARNING', {'kind': 'OFFSITE', 'error': str(exc)[:300]})
        return {'ok': False, 'error': str(exc)}
    except Exception as exc:  # noqa: BLE001 - recorded and alerted, never silent
        _done(row, False, error=str(exc)[:400])
        _event('CRITICAL', {'kind': 'OFFSITE', 'error': str(exc)[:300]})
        return {'ok': False, 'error': str(exc)}
    finally:
        if enc is not None and enc.exists():
            enc.unlink()   # the encrypted copy lives off-site; the plain dump stays in COREI_BACKUP_DIR


# ---------- restore drills ----------

def record_restore_drill(db, result: dict) -> None:
    db.execute("""INSERT INTO ops_restore_drills(ok, dump, backup_age_minutes, restore_seconds, tables, actor, error)
                  VALUES (%s,%s,%s,%s,%s,%s,%s)""",
               (bool(result.get('ok')), result.get('dump'), result.get('backup_age_minutes'), result.get('restore_seconds'),
                Jsonb(result.get('tables') or {}), result.get('actor') or 'restore-rehearsal', result.get('error')))


# ---------- retention ----------

# (table, time column, extra condition). Only operational noise: never orders, fills, positions, risk decisions,
# reconciliation evidence, equity or the audit log.
RETAIN = (
    ('md_events', 'at', ''),
    ('cfg_alert_outbox', 'created_at', "AND status IN ('SENT', 'SKIPPED')"),
    ('int_usage', 'at', ''),
    ('int_webhook_deliveries', 'next_at', "AND status IN ('SENT', 'FAILED')"),
    ('cfg_latency_checks', 'measured_at', ''),
    ('md_quality', 'minute', ''),
    ('ops_job_runs', 'started_at', ''),                              # 1.46.0: nightly step results
    ('ops_conditions', 'cleared_at', ''),                            # 1.46.0: problems that ended (an open one has no cleared_at)
)


def retention() -> dict:
    with store.transaction('read') as db:
        days = max(30, int(store.policy(db, 'ops_retention_days', 180) or 180))
    out = {'days': days}
    for table, column, extra in RETAIN:
        with store.transaction('delete') as db:
            if not db.execute('SELECT to_regclass(%s) AS t', (table,)).fetchone()['t']:
                continue
            out[table] = db.execute(f"DELETE FROM {table} WHERE {column} < now() - make_interval(days => %s) {extra}", (days,)).rowcount  # noqa: S608 - fixed names
    return out
