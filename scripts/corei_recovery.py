#!/usr/bin/env python3
"""Recovery chain tool for COREI's own PostgreSQL cluster (Part 1 · OPS-01, OPS-02, OPS-03).

Why it exists: the archive step was `test ! -f X && cp`: a copy cut short by a full disk left a file that blocked
archiving for ever, nothing compressed or counted the archive, one base backup was kept from the first day, Health
called recovery "OK" from the archiver counter alone, and no check ran when the database was down (21 Dec 2026).
Purpose (one file, standard library only, so PostgreSQL and root can run it without the application):
  archive   archive_command: temporary file, check, flush, publish without replacing; a repeat of the same bytes
            succeeds, different bytes under the same name fail and are kept.
  restore   restore_command: reads plain and compressed copies; damaged or conflicting copies stop recovery.
  base      a base backup published only after its files match its manifest; one record per backup.
  maintain  inventory, check of stored files, base backup when due, the expiry PLAN (report only) and the status file.
  watch     disk, inodes, database, archiver and backup age every few minutes; pings an outside check when set.
  drill     restore a base backup plus archive to a scratch cluster up to a chosen time and prove the time was reached.
Must never: delete, replace or rewrite an archived file or a base backup (this release has no expiry action at all);
touch the live pg_wal folder; change a PostgreSQL setting; start the scratch cluster with archiving or a network
port; print a password, a key or the outside check's address.
Dependencies: python3 standard library; psql, pg_basebackup, pg_ctl of the cluster's version for base and drill.
Consumers: PostgreSQL (archive_command, restore_command), scripts/recovery-setup.sh, the corei-os-mini-recovery
timers, backend recovery.py (reads the status file), scripts/tests/test_corei_recovery.py.
Architectural position: host operations tooling beside the database; not part of the running service.
"""
from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONF = Path('/etc/corei-os-mini/recovery.conf')
MARKER = '.corei-archive.json'
CHUNK = 1 << 20
DEFAULTS = {'WINDOW_DAYS': '7', 'MIN_BACKUPS': '2', 'BASE_EVERY_DAYS': '7', 'DISK_WARN_PCT': '80', 'DISK_CRITICAL_PCT': '90',
            'MIN_FREE_GB': '5', 'VERIFY_PER_RUN': '1000', 'ARCHIVE_RESERVE_MB': '256', 'DRILL_MAX_AGE_DAYS': '35', 'AUTO_BASE': 'off'}
ARCHIVED = ('SEGMENT', 'PARTIAL', 'HISTORY', 'LABEL')
STOP_RECOVERY = 150   # an exit above 128 makes PostgreSQL abort recovery instead of treating the file as "not in the archive"


class Refused(Exception):
    """A step that must not go on; the message says why in plain words."""


# ---------- names and bytes ----------

def classify(name: str) -> tuple[str, str, bool]:
    """(kind, name without .gz, compressed)."""
    gz = name.endswith('.gz')
    base = name[:-3] if gz else name
    if base.startswith('.'):
        kind = 'MARKER' if base == MARKER else 'TEMP' if base.startswith('.tmp.') or '.tmp.' in base else 'OTHER'
    elif re.fullmatch(r'[0-9A-F]{24}', base):
        kind = 'SEGMENT'
    elif re.fullmatch(r'[0-9A-F]{24}\.partial', base):
        kind = 'PARTIAL'
    elif re.fullmatch(r'[0-9A-F]{8}\.history', base):
        kind = 'HISTORY'
    elif re.fullmatch(r'[0-9A-F]{24}\.[0-9A-F]{8}\.backup', base):
        kind = 'LABEL'
    else:
        kind = 'OTHER'
    return kind, base, gz


def seg_no(name: str, seg_size: int) -> tuple[int, int]:
    """(timeline, running segment number) of a 24-character segment name."""
    return int(name[:8], 16), int(name[8:16], 16) * (0x100000000 // seg_size) + int(name[16:24], 16)


def seg_name(timeline: int, number: int, seg_size: int) -> str:
    per = 0x100000000 // seg_size
    return f'{timeline:08X}{number // per:08X}{number % per:08X}'


def lsn_segment(lsn: str, timeline: int, seg_size: int) -> str:
    hi, lo = lsn.split('/')
    return seg_name(timeline, ((int(hi, 16) << 32) + int(lo, 16)) // seg_size, seg_size)


def _open(path: Path):
    return gzip.open(path, 'rb') if path.name.endswith('.gz') else open(path, 'rb')


def _readn(f, n: int) -> bytes:
    out = b''
    while len(out) < n:
        part = f.read(n - len(out))
        if not part:
            break
        out += part
    return out


def same_content(a: Path, b: Path) -> tuple[bool, str]:
    """Do two stored forms (plain or .gz) hold the same bytes? (False, why) when they differ or cannot be read."""
    try:
        with _open(a) as fa, _open(b) as fb:
            while True:
                x, y = _readn(fa, CHUNK), _readn(fb, CHUNK)
                if x != y:
                    return False, 'different bytes'
                if not x:
                    return True, ''
    except (OSError, EOFError, zlib.error) as exc:
        return False, f'unreadable ({type(exc).__name__})'


def readable(path: Path) -> tuple[bool, int, str]:
    """Read a stored file to its end (checks the compressed stream's own checksum). (ok, bytes, why)."""
    n = 0
    try:
        with _open(path) as f:
            while True:
                part = f.read(CHUNK)
                if not part:
                    return True, n, ''
                n += len(part)
    except (OSError, EOFError, zlib.error) as exc:
        return False, n, f'unreadable ({type(exc).__name__})'


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_file(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def system_id(cluster_dir: Path) -> str | None:
    """The cluster's own identifier: the first eight bytes of global/pg_control."""
    try:
        with open(cluster_dir / 'global' / 'pg_control', 'rb') as f:
            raw = f.read(8)
        return str(int.from_bytes(raw, 'little')) if len(raw) == 8 else None
    except OSError:
        return None


def marker(dest: Path) -> dict:
    try:
        return json.loads((dest / MARKER).read_text())
    except (OSError, ValueError):
        return {}


def _check_cluster(dest: Path, cluster_dir: Path | None) -> None:
    """The archive belongs to one cluster. A different cluster writing here is refused (the 1.14.0 mistake)."""
    if cluster_dir is None:
        return
    mine, known = system_id(cluster_dir), marker(dest).get('system_id')
    if mine and known and mine != known:
        raise Refused(f'this archive belongs to another PostgreSQL cluster (archive {known}, this cluster {mine})')
    if mine and not known:   # first use: the archive remembers which cluster it belongs to (its own small note, not an archived file)
        tmp = dest / f'.tmp.{os.getpid()}-{os.urandom(4).hex()}{MARKER}'
        tmp.write_text(json.dumps({**marker(dest), 'system_id': mine, 'noted_at': _now().isoformat()}))
        os.replace(tmp, dest / MARKER)


# ---------- archive_command and restore_command ----------

def archive(src: Path, name: str, dest: Path, cluster_dir: Path | None = None, compress: bool = True, reserve: int = 256 << 20) -> str:
    """Store one file PostgreSQL hands over. Returns what happened; raises Refused when it must not be reported as stored."""
    kind, base, gz = classify(name)
    if kind not in ARCHIVED or gz:
        raise Refused(f'{name} is not a file PostgreSQL archives')
    _check_cluster(dest, cluster_dir)
    plain, packed = dest / name, dest / (name + '.gz')
    present = [p for p in (plain, packed) if p.exists()]
    if present:
        return _already(src, name, present, dest)
    size = src.stat().st_size
    if shutil.disk_usage(dest).free < size + reserve:
        raise Refused(f'not enough free space in the archive folder for {name} (keeps {reserve >> 20} MB in reserve)')
    final = packed if compress else plain
    for stale in dest.glob(f'.tmp.*.{final.name}'):   # an earlier interrupted attempt for this file; a writer at work is younger
        try:
            if time.time() - stale.stat().st_mtime > 600:
                stale.unlink()
        except OSError:
            pass
    tmp = dest / f'.tmp.{os.getpid()}-{os.urandom(4).hex()}.{final.name}'
    try:
        with open(src, 'rb') as fin, open(tmp, 'xb') as raw:
            out = gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=1, mtime=0) if compress else raw
            shutil.copyfileobj(fin, out, CHUNK)
            if compress:
                out.close()
            raw.flush()
            os.fsync(raw.fileno())
        os.chmod(tmp, 0o600)
        ok, why = same_content(src, tmp)
        if not ok:
            raise Refused(f'the stored copy of {name} does not match its source: {why}')
        try:
            os.link(tmp, final)   # publishes under the final name only if that name is free
        except FileExistsError:
            return _already(src, name, [final], dest)
        _fsync_dir(dest)
        return 'stored'
    finally:
        tmp.unlink(missing_ok=True)


def _already(src: Path, name: str, present: list[Path], dest: Path) -> str:
    for p in present:
        ok, why = same_content(src, p)
        if not ok:
            raise Refused(f'{p.name} is already in the archive with other content ({why}); both are kept for review')
        _fsync_file(p)
    _fsync_dir(dest)
    return 'already stored'


def restore(name: str, target: Path, src_dir: Path) -> str:
    """Hand one archived file back to PostgreSQL. 'missing' is normal at the end of the archive; Refused stops recovery."""
    kind, base, gz = classify(name)
    if kind not in ARCHIVED or gz:
        return 'missing'
    present = [p for p in (src_dir / name, src_dir / (name + '.gz')) if p.exists()]
    if not present:
        return 'missing'
    if len(present) == 2:
        ok, why = same_content(*present)
        if not ok:
            raise Refused(f'{name} is in the archive in two forms that disagree ({why})')
    seg_size = int(marker(src_dir).get('seg_size') or 0)
    tmp = target.with_name(target.name + f'.corei-restore.{os.getpid()}')
    try:
        try:
            with _open(present[0]) as fin, open(tmp, 'wb') as out:
                shutil.copyfileobj(fin, out, CHUNK)
                out.flush()
                os.fsync(out.fileno())
        except (EOFError, zlib.error, gzip.BadGzipFile) as exc:
            raise Refused(f'{present[0].name} is damaged ({type(exc).__name__})') from exc
        size = tmp.stat().st_size
        if kind == 'SEGMENT' and (size == 0 or (seg_size and size != seg_size) or size % (1 << 20)):
            raise Refused(f'{present[0].name} is cut short ({size} bytes)')
        os.replace(tmp, target)
        return 'restored'
    finally:
        tmp.unlink(missing_ok=True)


# ---------- settings and helpers ----------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def load_conf(path: Path = CONF) -> dict:
    out = dict(DEFAULTS)
    try:
        for line in path.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                out[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return out


def _as_postgres(args: list[str]) -> list[str]:
    return (['runuser', '-u', 'postgres', '--'] if os.geteuid() == 0 else []) + args


def psql(conf: dict, sql: str, db: str = 'postgres', port: str | None = None, host: str | None = None, timeout: int = 30) -> str | None:
    args = [str(Path(conf.get('PG_BIN', '/usr/bin')) / 'psql'), '-p', str(port or conf.get('PORT', '5432')), '-X', '-At', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', sql]
    if host:
        args[1:1] = ['-h', host]
    try:
        r = subprocess.run(_as_postgres(args), capture_output=True, text=True, timeout=timeout, cwd='/', check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def state_dir(conf: dict) -> Path:
    d = Path(conf['BACKUP_DIR']) / 'recovery'
    if not d.is_dir():
        d.mkdir(mode=0o755)
        wal = Path(conf['BACKUP_DIR']) / 'wal'
        if os.geteuid() == 0 and wal.is_dir():
            os.chown(d, wal.stat().st_uid, wal.stat().st_gid)
    return d


def _own(path: Path) -> None:
    """Files this tool writes as root belong to the folder's owner (postgres), so the drill, which runs as postgres, can use them."""
    if os.geteuid() == 0:
        try:
            st = os.stat(path.parent)
            os.chown(path, st.st_uid, st.st_gid)
        except OSError:
            pass


def _write_json(path: Path, data: dict, mode: int = 0o644) -> None:
    tmp = path.with_name(path.name + f'.tmp.{os.getpid()}')
    tmp.write_text(json.dumps(data, indent=1, default=str))
    os.chmod(tmp, mode)
    _own(tmp)
    os.replace(tmp, path)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


class Lock:
    """One maintenance job at a time (base backup, maintain, drill)."""
    def __init__(self, conf: dict):
        self.path = state_dir(conf) / 'lock'

    def __enter__(self):
        self.f = open(self.path, 'a')
        _own(self.path)
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.f.close()
            raise Refused('another recovery job is already running') from exc
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def volumes(paths: dict[str, Path]) -> list[dict]:
    """Each distinct volume once, with the folders that live on it: bytes and inodes."""
    seen: dict[int, dict] = {}
    for label, p in paths.items():
        try:
            dev, v = os.stat(p).st_dev, os.statvfs(p)
        except OSError:
            continue
        if dev in seen:
            seen[dev]['holds'].append(label)
            continue
        total, free = v.f_blocks * v.f_frsize, v.f_bavail * v.f_frsize
        seen[dev] = {'holds': [label], 'total_bytes': total, 'free_bytes': free, 'used_pct': round(100 - 100 * free / total, 1) if total else 0,
                     'inodes_free': v.f_favail, 'inodes_used_pct': round(100 - 100 * v.f_favail / v.f_files, 1) if v.f_files else 0}
    return list(seen.values())


# ---------- base backups ----------

def read_manifest(folder: Path) -> dict | None:
    """backup_manifest of a tar-format base backup, with its own checksum checked."""
    try:
        raw = (folder / 'backup_manifest').read_bytes()
        data = json.loads(raw)
    except (OSError, ValueError):
        return None
    cut = raw.rfind(b'"Manifest-Checksum"')
    data['_self_ok'] = cut > 0 and hashlib.sha256(raw[:cut]).hexdigest() == data.get('Manifest-Checksum')
    return data


def verify_base(folder: Path) -> dict:
    """Read every tar of the backup to its end and, where the manifest carries SHA-256 sums, compare every file."""
    man = read_manifest(folder)
    if not man:
        return {'level': 'NO', 'why': 'no readable backup_manifest'}
    if not man['_self_ok']:
        return {'level': 'NO', 'why': 'the manifest does not match its own checksum'}
    want = {f['Path']: f for f in man.get('Files', [])}
    sha = bool(want) and all(f.get('Checksum-Algorithm') == 'SHA256' for f in want.values())
    seen, bad = set(), []
    tars = sorted(folder.glob('*.tar.gz')) + sorted(folder.glob('*.tar'))
    if not any(t.name.startswith('base.tar') for t in tars):
        return {'level': 'NO', 'why': 'base.tar is missing'}
    try:
        for tar in tars:
            stem = tar.name.split('.')[0]
            if stem == 'pg_wal':
                ok, _, why = readable(tar) if tar.name.endswith('.gz') else (True, 0, '')
                if not ok:
                    return {'level': 'NO', 'why': f'{tar.name}: {why}'}
                continue
            prefix = '' if stem == 'base' else f'pg_tblspc/{stem}/'
            with tarfile.open(tar, 'r|*') as t:
                for m in t:
                    if not m.isfile():
                        continue
                    path = prefix + m.name
                    f = t.extractfile(m)
                    h = hashlib.sha256() if sha and path in want else None
                    size = 0
                    while True:
                        part = f.read(CHUNK)
                        if not part:
                            break
                        size += len(part)
                        if h:
                            h.update(part)
                    if path in want:
                        seen.add(path)
                        if size != want[path]['Size'] or (h and h.hexdigest() != want[path]['Checksum']):
                            bad.append(path)
    except (OSError, EOFError, zlib.error, tarfile.TarError) as exc:
        return {'level': 'NO', 'why': f'a backup file cannot be read to its end ({type(exc).__name__})'}
    missing = [p for p in want if p not in seen]
    if bad or missing:
        return {'level': 'NO', 'why': f'{len(bad)} files differ from the manifest, {len(missing)} are missing' + (f' (first: {(bad + missing)[0]})' if bad or missing else '')}
    return {'level': 'FILES' if sha else 'READABLE', 'why': '' if sha else 'older backup: every file is present and readable; its checksum type cannot be re-computed here', 'files': len(seen)}


def positions(man: dict | None, seg_size: int) -> dict:
    """Where a backup starts and stops in the log, from its manifest."""
    if not man or not man.get('WAL-Ranges'):
        return {}
    r = man['WAL-Ranges'][-1]
    return {'timeline': r['Timeline'], 'start_lsn': r['Start-LSN'], 'stop_lsn': r['End-LSN'],
            'start_segment': lsn_segment(r['Start-LSN'], r['Timeline'], seg_size), 'stop_segment': lsn_segment(r['End-LSN'], r['Timeline'], seg_size)}


def base_record(folder: Path, seg_size: int) -> dict:
    """What one base backup folder is: the stored record, or (for backups made before this tool) what its manifest says."""
    rec = _read_json(folder / 'corei-backup.json', {})
    rec.setdefault('id', folder.name)
    if folder.name.endswith(('.incoming', '.failed')):
        rec['status'] = 'FAILED' if folder.name.endswith('.failed') else 'INCOMPLETE'
        return rec
    man = read_manifest(folder)
    rec.update(positions(man, seg_size))
    rec.setdefault('status', 'COMPLETE' if man and man['_self_ok'] and rec.get('start_segment') else 'INCOMPLETE')
    if 'finished_at' not in rec:
        try:
            rec['finished_at'] = datetime.fromtimestamp((folder / 'backup_manifest').stat().st_mtime, timezone.utc).isoformat()
        except OSError:
            pass
    rec['bytes'] = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
    return rec


def base_backups(conf: dict, seg_size: int, check: bool = False) -> list[dict]:
    root = Path(conf['BACKUP_DIR']) / 'base'
    out = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        rec = base_record(folder, seg_size)
        if check and rec['status'] == 'COMPLETE' and rec.get('verified', {}).get('level') not in ('FILES', 'READABLE'):
            rec['verified'] = {**verify_base(folder), 'at': _now().isoformat()}
            try:
                _write_json(folder / 'corei-backup.json', {k: v for k, v in rec.items() if k != 'bytes'}, 0o644)
            except OSError:
                pass
        out.append(rec)
    return out


def usable(rec: dict) -> bool:
    return rec.get('status') == 'COMPLETE' and rec.get('verified', {}).get('level') in ('FILES', 'READABLE') and bool(rec.get('start_segment'))


def take_base(conf: dict) -> dict:
    """A new base backup: written under a temporary name, checked against its manifest, then published."""
    root = Path(conf['BACKUP_DIR']) / 'base'
    info = psql(conf, "select system_identifier||'|'||current_setting('server_version')||'|'||(select timeline_id from pg_control_checkpoint())||'|'||"
                      "(select sum(pg_database_size(datname)) from pg_database)||'|'||current_setting('shared_preload_libraries') from pg_control_system()")
    if not info:
        raise Refused('the database does not answer, so no base backup can be taken now')
    sysid, version, timeline, db_bytes, preload = info.split('|', 4)
    need = int(db_bytes) + (int(conf['MIN_FREE_GB']) << 30)
    free = shutil.disk_usage(root).free
    if free < need:
        raise Refused(f'base backup deferred: about {need >> 30} GB free is needed in the backup folder, {free >> 30} GB is free')
    stamp = _now().strftime('%Y%m%dT%H%M%SZ')
    work, final = root / f'{stamp}.incoming', root / stamp
    started = _now()
    rec = {'id': stamp, 'started_at': started.isoformat(), 'system_id': sysid, 'server_version': version, 'timeline': int(timeline),
           'database_bytes': int(db_bytes), 'shared_preload_libraries': preload, 'location': str(final), 'copied_offsite': False}
    r = subprocess.run(_as_postgres([str(Path(conf.get('PG_BIN', '/usr/bin')) / 'pg_basebackup'), '-p', str(conf['PORT']), '-D', str(work), '-Ft', '-z',
                                     '-X', 'fetch', '-c', 'fast', '--manifest-checksums=SHA256']), capture_output=True, text=True, cwd='/', check=False)
    rec['finished_at'] = _now().isoformat()
    seg = int(marker(Path(conf['BACKUP_DIR']) / 'wal').get('seg_size') or 16 << 20)
    if r.returncode == 0:
        rec['verified'] = {**verify_base(work), 'at': _now().isoformat()}
        rec.update(positions(read_manifest(work), seg))
    good = r.returncode == 0 and rec['verified']['level'] == 'FILES' and rec.get('start_segment')
    rec['status'] = 'COMPLETE' if good else 'FAILED'
    if not good:
        rec['error'] = (r.stderr.strip()[-400:] if r.returncode else rec.get('verified', {}).get('why') or 'the backup has no start position')
    target = final if good else root / f'{stamp}.failed'
    if work.is_dir():
        subprocess.run(_as_postgres([sys.executable, '-c', 'import sys,os;p=sys.argv[1];open(p,"w").write(sys.argv[2]);os.chmod(p,0o644)',
                                     str(work / 'corei-backup.json'), json.dumps(rec)]), check=False, cwd='/')
        subprocess.run(_as_postgres(['mv', str(work), str(target)]), check=False, cwd='/')
    if not good:
        raise Refused(f"base backup failed and is not counted: {rec['error']}")
    return rec


# ---------- inventory and the expiry plan (report only) ----------

def inventory(conf: dict, budget: int | None = None) -> dict:
    """What the archive folder holds: by kind and form, per timeline, gaps, files in two forms, files not yet read to
    their end. Reads at most `budget` unchecked files per run and remembers each result by name, size and time."""
    wal = Path(conf['BACKUP_DIR']) / 'wal'
    seg_size = int(marker(wal).get('seg_size') or 16 << 20)
    cache_path = state_dir(conf) / 'checked.json'
    cache = _read_json(cache_path, {})
    budget = int(conf['VERIFY_PER_RUN']) if budget is None else budget
    inv = {'folder': 'archive', 'seg_size': seg_size, 'system_id': marker(wal).get('system_id'), 'files': 0, 'bytes': 0, 'compressed': 0, 'plain': 0,
           'kinds': {}, 'timelines': {}, 'two_forms': [], 'conflicts': [], 'damaged': [], 'unchecked': 0, 'temporary': [], 'other': [],
           'set_aside': [], 'histories': [], 'newest_at': None}
    names: dict[str, list[os.DirEntry]] = {}
    try:
        entries = list(os.scandir(wal))
    except OSError:
        inv['error'] = 'the archive folder cannot be read'
        return inv
    for e in entries:
        if not e.is_file(follow_symlinks=False):
            continue
        kind, base, gz = classify(e.name)
        st = e.stat()
        if kind == 'MARKER':
            continue
        inv['files'] += 1
        inv['bytes'] += st.st_size
        inv['kinds'][kind] = inv['kinds'].get(kind, 0) + 1
        if kind == 'TEMP':
            inv['temporary'].append(e.name)
            continue
        if kind == 'OTHER':
            inv['other'].append(e.name)
            continue
        inv['compressed' if gz else 'plain'] += 1
        if kind == 'PARTIAL':
            inv['set_aside'].append(e.name)
        if kind == 'HISTORY':
            inv['histories'].append(base)
        names.setdefault(base, []).append(e)
        if inv['newest_at'] is None or st.st_mtime > inv['newest_at']:
            inv['newest_at'] = st.st_mtime
    fresh: dict = {}
    for base, forms in names.items():
        if len(forms) == 2:
            inv['two_forms'].append(base)
            key = 'pair:' + '|'.join(f'{f.name}:{f.stat().st_size}:{int(f.stat().st_mtime)}' for f in sorted(forms, key=lambda x: x.name))
            verdict = cache.get(key)
            if verdict is None and budget > 0:
                budget -= 1
                ok, why = same_content(Path(forms[0].path), Path(forms[1].path))
                verdict = 'ok' if ok else why
            if verdict is None:
                inv['unchecked'] += 1
            else:
                fresh[key] = verdict
                if verdict != 'ok':
                    inv['conflicts'].append(base)
        for f in forms:
            st = f.stat()
            key = f'{f.name}:{st.st_size}:{int(st.st_mtime)}'
            verdict = cache.get(key)
            if verdict is None and budget > 0:
                budget -= 1
                ok, size, why = readable(Path(f.path))
                if ok and classify(f.name)[0] == 'SEGMENT' and size != seg_size:
                    ok, why = False, f'cut short ({size} bytes)'
                verdict = 'ok' if ok else why
            if verdict is None:
                inv['unchecked'] += 1
            else:
                fresh[key] = verdict
                if verdict != 'ok':
                    inv['damaged'].append(f.name)
    try:
        _write_json(cache_path, fresh, 0o600)
    except OSError:
        pass
    segs = sorted(b for b in names if classify(b)[0] == 'SEGMENT')
    by_tl: dict[int, list[int]] = {}
    for s in segs:
        tl, n = seg_no(s, seg_size)
        by_tl.setdefault(tl, []).append(n)
    for tl, nums in by_tl.items():
        nums.sort()
        gaps, prev = [], nums[0]
        for n in nums[1:]:
            if n != prev + 1:
                gaps.append({'after': seg_name(tl, prev, seg_size), 'missing': n - prev - 1})
            prev = n
        inv['timelines'][str(tl)] = {'segments': len(nums), 'first': seg_name(tl, nums[0], seg_size), 'last': seg_name(tl, nums[-1], seg_size), 'gaps': gaps}
    inv['_numbers'] = by_tl
    inv['_sizes'] = {b: sum(f.stat().st_size for f in fs) for b, fs in names.items()}
    if inv['newest_at']:
        inv['newest_at'] = datetime.fromtimestamp(inv['newest_at'], timezone.utc).isoformat()
    for k in ('two_forms', 'conflicts', 'damaged', 'temporary', 'other', 'set_aside'):
        inv[k + '_count'] = len(inv[k])
        inv[k] = sorted(inv[k])[:20]
    return inv


def plan(inv: dict, backups: list[dict], conf: dict, now: datetime | None = None, pins: set[str] | None = None) -> dict:
    """Which archive files and base backups COULD be removed while every kept backup stays restorable up to now.
    Report only: nothing here removes anything. Any doubt about the chain blocks the whole plan."""
    now, pins = now or _now(), pins or set()
    window, floor = int(conf['WINDOW_DAYS']), int(conf['MIN_BACKUPS'])
    seg_size = inv['seg_size']
    good = sorted((b for b in backups if usable(b)), key=lambda b: b['finished_at'])
    out = {'mode': 'REPORT_ONLY', 'window_days': window, 'min_backups': floor, 'blocked': [], 'usable_backups': len(good),
           'expire': {'files': 0, 'bytes': 0, 'backups': []}, 'keep': {}, 'hold': {}, 'restorable_from': None, 'restorable_to': inv.get('newest_at'),
           'window_covered': False, 'made_at': now.isoformat()}
    if inv.get('error'):
        out['blocked'].append(inv['error'])
        return out
    ids = {b.get('system_id') for b in good if b.get('system_id')}
    if inv.get('system_id') and ids - {inv['system_id']}:
        out['blocked'].append('a base backup belongs to another PostgreSQL cluster than this archive')
    if len(good) < floor:
        out['blocked'].append(f'{len(good)} verified base backup(s); at least {floor} are needed before anything may expire')
    if not good:
        return out
    edge = (now - timedelta(days=window)).isoformat()
    older = [i for i, b in enumerate(good) if b['finished_at'] <= edge]
    first = min(older[-1] if older else 0, max(0, len(good) - floor))
    kept = good[first:]
    oldest = kept[0]
    tl, start = seg_no(oldest['start_segment'], seg_size)
    chain_ok = _chain(inv, tl, start, seg_size, out['blocked'])
    out['restorable_from'] = _restorable_from(inv, good, seg_size)
    out['window_covered'] = bool(out['restorable_from'] and out['restorable_from'] <= edge)
    for key, text in (('conflicts_count', 'file(s) are stored in two forms that disagree'), ('damaged_count', 'stored file(s) are damaged or cut short'),
                      ('other_count', 'file(s) in the archive folder are not recognised'), ('unchecked', 'stored file(s) have not been read to their end yet')):
        if inv.get(key):
            out['blocked'].append(f'{inv[key]} {text}')
    out['keep'] = {'backups': [b['id'] for b in kept], 'from_segment': oldest['start_segment'], 'timeline': tl, 'chain_complete': chain_ok}
    out['hold'] = {'temporary_files': inv['temporary_count'], 'set_aside_files': inv['set_aside_count'], 'pinned': len(pins),
                   'failed_or_unfinished_backups': sum(1 for b in backups if b.get('status') != 'COMPLETE'),
                   'backups_not_verified': sum(1 for b in backups if b.get('status') == 'COMPLETE' and not usable(b))}
    files = bytes_ = 0
    first_name = last_name = None
    for t, nums in inv['_numbers'].items():
        if t > tl:
            continue
        for n in nums:
            name = seg_name(t, n, seg_size)
            if (t < tl or n < start) and name not in pins:
                files += 1
                bytes_ += inv['_sizes'].get(name, 0)
                first_name = first_name or name
                last_name = name
    out['expire'] = {'files': files, 'bytes': bytes_, 'first': first_name, 'last': last_name,
                     'backups': [b['id'] for b in good[:first] if b['id'] not in pins]}
    if out['blocked']:
        out['expire_if_unblocked'] = out['expire']
        out['expire'] = {'files': 0, 'bytes': 0, 'backups': []}
    return out


def _chain(inv: dict, tl: int, start: int, seg_size: int, blocked: list[str]) -> bool:
    """From the kept backup's first segment to the newest archived segment nothing may be missing, and every later
    timeline needs its history file."""
    nums = inv['_numbers'].get(tl, [])
    have = set(nums)
    later = sorted(t for t in inv['_numbers'] if t > tl)
    last = max(nums) if nums else start - 1
    missing = [n for n in range(start, last + 1) if n not in have]
    ok = True
    if not nums or start not in have:
        blocked.append(f'the first segment the oldest kept backup needs ({seg_name(tl, start, seg_size)}) is not in the archive')
        ok = False
    elif missing:
        blocked.append(f'{len(missing)} segment(s) are missing after the oldest kept backup (first: {seg_name(tl, missing[0], seg_size)})')
        ok = False
    for t in later:
        if f'{t:08X}.history' not in inv['histories']:
            blocked.append(f'timeline {t} has no history file in the archive')
            ok = False
    return ok


def _restorable_from(inv: dict, good: list[dict], seg_size: int) -> str | None:
    """The end time of the oldest verified backup from which the archive runs without a gap to its newest file."""
    for b in good:
        tl, start = seg_no(b['start_segment'], seg_size)
        nums = set(inv['_numbers'].get(tl, []))
        if nums and all(n in nums for n in range(start, max(nums) + 1)):
            return b['finished_at']
    return None


# ---------- status, problems, the outside check ----------

def archiver(conf: dict) -> dict | None:
    row = psql(conf, "select archived_count||'|'||coalesce(last_archived_wal,'')||'|'||coalesce(extract(epoch from last_archived_time)::bigint::text,'')||'|'||failed_count||'|'||"
                     "coalesce(last_failed_wal,'')||'|'||coalesce(extract(epoch from last_failed_time)::bigint::text,'')||'|'||current_setting('archive_mode')||'|'||"
                     "current_setting('data_directory')||'|'||(select count(*) from pg_ls_waldir())||'|'||(select coalesce(sum(size),0) from pg_ls_waldir()) from pg_stat_archiver", timeout=15)
    if not row:
        return None
    a = row.split('|')
    ts = lambda v: datetime.fromtimestamp(int(v), timezone.utc).isoformat() if v else None   # noqa: E731
    failing = bool(a[5]) and (not a[2] or int(a[5]) > int(a[2]))
    return {'archived': int(a[0]), 'last_ok_file': a[1] or None, 'last_ok_at': ts(a[2]), 'failed': int(a[3]), 'last_failed_file': a[4] or None,
            'last_failed_at': ts(a[5]), 'failing': failing, 'mode': a[6], 'data_directory': a[7], 'waiting_files': int(a[8]), 'waiting_bytes': int(a[9])}


def problems(st: dict, conf: dict, now: datetime | None = None) -> list[dict]:
    """Every condition a person must hear about, worst first. key is stable so a repeat can be recognised."""
    now = now or _now()
    out: list[dict] = []
    add = lambda key, level, text: out.append({'key': key, 'level': level, 'text': text})   # noqa: E731
    warn, crit, floor = float(conf['DISK_WARN_PCT']), float(conf['DISK_CRITICAL_PCT']), int(conf['MIN_FREE_GB']) << 30
    for v in st.get('volumes', []):
        where = ' + '.join(v['holds'])
        worst = max(v['used_pct'], v['inodes_used_pct'])
        if worst >= crit or v['free_bytes'] < floor:
            add(f'disk:{where}', 'CRITICAL', f"The volume holding {where} is {v['used_pct']}% full ({v['free_bytes'] >> 30} GB free, inodes {v['inodes_used_pct']}% used)")
        elif worst >= warn:
            add(f'disk:{where}', 'WARNING', f"The volume holding {where} is {v['used_pct']}% full ({v['free_bytes'] >> 30} GB free)")
    if not st.get('database_reachable'):
        add('database', 'CRITICAL', 'PostgreSQL does not answer')
    a = st.get('archiver') or {}
    if a.get('mode') == 'on' and a.get('failing'):
        add('archiver', 'CRITICAL', f"Archiving is failing at {a.get('last_failed_file')}; {a.get('waiting_files')} files wait in the database's own log folder")
    backups = st.get('backups', [])
    good = [b for b in backups if usable(b)]
    if a.get('mode') == 'on':
        if not good:
            add('base', 'CRITICAL', 'No verified base backup exists: a restore to a chosen time is not possible')
        else:
            age = (now - datetime.fromisoformat(good[-1]['finished_at'])).days
            if age > 2 * int(conf['BASE_EVERY_DAYS']):
                add('base', 'WARNING', f'The newest verified base backup is {age} days old')
        p = st.get('plan') or {}
        if good and not p.get('keep', {}).get('chain_complete', True):
            add('chain', 'CRITICAL', 'The archive has a gap after the base backup: ' + '; '.join(p.get('blocked', [])[:2]))
        elif good and not p.get('window_covered'):
            add('window', 'WARNING', f"A restore is possible from {p.get('restorable_from') or 'no point yet'}; the {conf['WINDOW_DAYS']}-day window is not covered yet")
        d = (st.get('drill') or {}).get('last_good')
        if not d:
            add('drill', 'WARNING', 'No successful restore-to-a-time drill is recorded')
        elif (now - datetime.fromisoformat(d['at'])).days > int(conf['DRILL_MAX_AGE_DAYS']):
            add('drill', 'WARNING', f"The last successful restore-to-a-time drill is from {d['at'][:10]}")
    inv = st.get('archive') or {}
    if inv.get('conflicts_count') or inv.get('damaged_count'):
        add('files', 'CRITICAL', f"{inv.get('damaged_count', 0)} damaged and {inv.get('conflicts_count', 0)} conflicting file(s) in the archive")
    if st.get('base_backup_note'):
        add('base-deferred', 'WARNING', st['base_backup_note'])
    out.sort(key=lambda x: 0 if x['level'] == 'CRITICAL' else 1)
    return out


def ping_outside(conf: dict, probs: list[dict], state: dict) -> dict:
    """The outside check (a healthchecks-style address) works when the database is down: a plain ping while nothing is
    critical, /fail with the list when something is. A changed list is sent at once, an unchanged one every 6 hours."""
    url = (conf.get('HOST_CHECK_URL') or '').strip()
    if not url:
        return {'configured': False}
    crit = [p for p in probs if p['level'] == 'CRITICAL']
    sig = '|'.join(sorted(p['key'] for p in crit))
    last = state.get('outside', {})
    due = sig != last.get('sig') or time.time() - last.get('at', 0) > (300 if not crit else 6 * 3600)
    result = {'configured': True, 'sig': sig, 'at': last.get('at', 0), 'ok': last.get('ok')}
    if due:
        try:
            req = urllib.request.Request(url.rstrip('/') + ('/fail' if crit else ''), data='\n'.join(p['text'] for p in crit).encode()[:9000], method='POST')
            urllib.request.urlopen(req, timeout=10).close()
            result.update(at=time.time(), ok=True)
        except Exception:  # noqa: BLE001 - a missed ping is itself what the outside service reports
            result.update(at=time.time(), ok=False)
    state['outside'] = result
    return {'configured': True, 'last_ping_ok': result['ok'], 'critical_sent': bool(crit)}


def _growth(conf: dict, total: int) -> dict:
    """Archive bytes per day from earlier snapshots (at least a day apart, at most 8 days back)."""
    path = state_dir(conf) / 'sizes.json'
    hist = [h for h in _read_json(path, []) if time.time() - h['t'] < 8 * 86400]
    if not hist or time.time() - hist[-1]['t'] > 3600:
        hist.append({'t': time.time(), 'b': total})
        _write_json(path, hist, 0o600)
    old = next((h for h in hist if time.time() - h['t'] >= 86400), None)
    if not old or total <= old['b']:
        return {'bytes_per_day': None}
    return {'bytes_per_day': int((total - old['b']) / ((time.time() - old['t']) / 86400))}


def build_status(conf: dict, full: bool) -> dict:
    """The one status file the application and the owner read. full=True also walks the archive and the base backups."""
    path = state_dir(conf) / 'status.json'
    st = _read_json(path, {})
    state = _read_json(state_dir(conf) / 'state.json', {})
    a = archiver(conf)
    st.update(generated_at=_now().isoformat(), database_reachable=a is not None, archiver=a or st.get('archiver'),
              settings={k: conf[k] for k in ('WINDOW_DAYS', 'MIN_BACKUPS', 'BASE_EVERY_DAYS', 'DISK_WARN_PCT', 'DISK_CRITICAL_PCT', 'MIN_FREE_GB')})
    paths = {'backups': Path(conf['BACKUP_DIR']), 'system': Path('/')}
    if (a or st.get('archiver') or {}).get('data_directory'):
        paths['database'] = Path((a or st['archiver'])['data_directory'])
    st['volumes'] = volumes(paths)
    if full:
        inv = inventory(conf)
        backups = base_backups(conf, inv['seg_size'], check=True)
        st['plan'] = plan(inv, backups, conf, pins=set((state_dir(conf) / 'pins.txt').read_text().split()) if (state_dir(conf) / 'pins.txt').exists() else set())
        st['archive'] = {k: v for k, v in inv.items() if not k.startswith('_')} | _growth(conf, inv['bytes'])
        st['backups'] = backups
        st['inventory_at'] = _now().isoformat()
        per_day = st['archive'].get('bytes_per_day')
        vol = next((v for v in st['volumes'] if 'backups' in v['holds']), None)
        st['archive']['days_to_full'] = round(vol['free_bytes'] / per_day, 1) if per_day and vol else None
    drills = [json.loads(line) for line in (state_dir(conf) / 'drills.jsonl').read_text().splitlines() if line.strip()] if (state_dir(conf) / 'drills.jsonl').exists() else []
    st['drill'] = {'latest': drills[-1] if drills else None, 'last_good': next((d for d in reversed(drills) if d.get('ok')), None)}
    st['problems'] = problems(st, conf)
    st['outside_check'] = ping_outside(conf, st['problems'], state)
    _write_json(state_dir(conf) / 'state.json', state, 0o600)
    _write_json(path, st)
    return st


def maintain(conf: dict) -> dict:
    """Daily: take a base backup when one is due and there is room, then rebuild the full status and the plan."""
    with Lock(conf):
        seg = int(marker(Path(conf['BACKUP_DIR']) / 'wal').get('seg_size') or 16 << 20)
        good = [b for b in base_backups(conf, seg) if usable(b)]
        due = not good or (_now() - datetime.fromisoformat(good[-1]['finished_at'])).days >= int(conf['BASE_EVERY_DAYS'])
        note = None
        if due and psql(conf, "select current_setting('archive_mode')") == 'on':
            if conf.get('AUTO_BASE') != 'on':
                note = 'A base backup is due. The daily job may not take it by itself: sudo bash scripts/recovery-setup.sh base (or base-schedule on)'
            else:
                try:
                    take_base(conf)
                except Refused as exc:
                    note = str(exc)
        st = _read_json(state_dir(conf) / 'status.json', {})
        st['base_backup_note'] = note
        _write_json(state_dir(conf) / 'status.json', st)
        return build_status(conf, full=True)


# ---------- restore to a chosen time, on a scratch cluster ----------

PROBES = {'orders': 'oms_orders', 'fills': 'oms_fills', 'audit rows': 'cfg_audit_log', 'bars': 'md_bars'}


def drill(conf: dict, target: datetime | None = None, keep: bool = False) -> dict:
    """Restore the newest verified base backup that ended before `target`, replay the archive up to `target` on a scratch
    cluster (its own folder and socket, no network port, archiving off), and record whether the target was reached."""
    if os.geteuid() == 0:
        raise Refused('run the drill as the postgres user (recovery-setup.sh drill does that)')
    root = Path(conf['BACKUP_DIR'])
    wal = root / 'wal'
    seg = int(marker(wal).get('seg_size') or 16 << 20)
    target = target or _now() - timedelta(minutes=int(conf.get('DRILL_BACK_MINUTES', '15')))
    good = [b for b in base_backups(conf, seg) if usable(b) and b['finished_at'] < target.isoformat()]
    if not good:
        raise Refused('no verified base backup ended before the chosen time')
    b = good[-1]
    folder = root / 'base' / b['id']
    scratch = Path(conf.get('DRILL_DIR') or root / 'drill') / f"corei-drill-{_now().strftime('%Y%m%dT%H%M%SZ')}"
    need = int(b.get('database_bytes') or 6 * b.get('bytes', 0)) + (2 << 30)
    scratch.parent.mkdir(mode=0o700, exist_ok=True)
    free = shutil.disk_usage(scratch.parent).free
    rec = {'at': _now().isoformat(), 'backup': b['id'], 'target': target.isoformat(), 'ok': False}
    log = state_dir(conf) / 'drills.jsonl'
    started = time.time()
    try:
        if free < need + (int(conf['MIN_FREE_GB']) << 30):
            raise Refused(f'the drill needs about {need >> 30} GB of spare room; {free >> 30} GB is free. Nothing was started')
        with Lock(conf):
            data = scratch / 'data'
            data.mkdir(parents=True, mode=0o700)
            (scratch / '.corei-drill').write_text(rec['at'])
            for tar in sorted(folder.glob('*.tar*')):
                stem = tar.name.split('.')[0]
                if stem not in ('base', 'pg_wal'):
                    raise Refused('this backup has extra tablespaces; the drill does not place them yet')
                with tarfile.open(tar, 'r|*') as t:
                    where = data if stem == 'base' else data / 'pg_wal'
                    t.extractall(where, filter='fully_trusted') if hasattr(tarfile, 'fully_trusted_filter') else t.extractall(where)
            bin_ = Path(conf.get('PG_BIN', '/usr/bin'))
            here = Path(__file__).resolve()
            (data / 'postgresql.auto.conf').write_text('')   # the live cluster's ALTER SYSTEM lines (its archive step) must not apply here
            (data / 'recovery.signal').write_text('')
            (data / 'standby.signal').unlink(missing_ok=True)
            (data / 'pg_hba.conf').write_text('local all all peer\n')
            (data / 'pg_ident.conf').write_text('')
            limits = _primary_limits(bin_, data)   # a restore must allow at least what the live cluster allowed
            (data / 'postgresql.conf').write_text('\n'.join(limits + [
                "listen_addresses = ''", f"unix_socket_directories = '{scratch}'", 'port = 5999', 'archive_mode = off',
                'shared_buffers = 128MB', 'hot_standby = on', 'autovacuum = off', 'logging_collector = off', f"hba_file = '{data}/pg_hba.conf'",
                f"ident_file = '{data}/pg_ident.conf'", f"shared_preload_libraries = '{b.get('shared_preload_libraries') or ''}'",
                f"restore_command = '{sys.executable} {here} restore %f %p --dir {wal}'", f"recovery_target_time = '{target.isoformat()}'",
                "recovery_target_action = 'pause'", "recovery_target_inclusive = on", '']))
            os.chmod(data, 0o700)
            start = subprocess.run([str(bin_ / 'pg_ctl'), '-D', str(data), '-l', str(scratch / 'server.log'), '-w', '-t', str(conf.get('DRILL_START_SECONDS', '3600')), 'start'],
                                   capture_output=True, text=True, cwd='/', check=False)
            try:
                if start.returncode:
                    raise Refused('the scratch cluster did not start: ' + _tail(scratch / 'server.log'))
                q = lambda sql, db='postgres': psql(conf, sql, db=db, port='5999', host=str(scratch))   # noqa: E731
                state, silent = None, 0
                for _ in range(int(conf.get('DRILL_WAIT_SECONDS', '3600'))):
                    state = q("select pg_is_in_recovery()::text||'|'||coalesce(pg_get_wal_replay_pause_state(),'')||'|'||coalesce(pg_last_xact_replay_timestamp()::text,'')")
                    if state and (state.startswith('false') or '|paused|' in state):
                        break
                    silent = 0 if state else silent + 1
                    if silent >= 3 and not (data / 'postmaster.pid').exists():   # the scratch server stopped by itself
                        break
                    time.sleep(1)
                if not state:
                    why = _tail(scratch / 'server.log')
                    raise Refused(('the archive ended before the chosen time: ' if 'recovery ended before' in why else 'the scratch cluster stopped: ') + why)
                in_recovery, pause, reached = state.split('|', 2)
                rec['reached'] = reached or None
                if in_recovery != 'true' or pause != 'paused':
                    raise Refused('the archive ended before the chosen time: the restore could not reach it (last change replayed: ' + (reached or 'none') + ')')
                db = conf.get('DBNAME', 'corei_os_mini')
                checks = {}
                for label, table in PROBES.items():
                    if q(f"select to_regclass('public.{table}') is not null", db) == 't':
                        checks[label] = q(f'select count(*) from {table}', db)
                rec['checks'] = checks
                rec['ok'] = True
            finally:
                subprocess.run([str(bin_ / 'pg_ctl'), '-D', str(data), '-m', 'immediate', '-w', 'stop'], capture_output=True, cwd='/', check=False)
    except Refused as exc:
        rec['error'] = str(exc)
    finally:
        rec['seconds'] = int(time.time() - started)
        if not keep and scratch.name.startswith('corei-drill-') and (scratch / '.corei-drill').exists():
            shutil.rmtree(scratch, ignore_errors=True)
        with open(log, 'a') as f:
            f.write(json.dumps(rec) + '\n')
        _own(log)
    return rec


def _primary_limits(bin_: Path, data: Path) -> list[str]:
    """max_connections and its relatives as the backup's control file records them."""
    names = {'max_connections setting': 'max_connections', 'max_worker_processes setting': 'max_worker_processes', 'max_wal_senders setting': 'max_wal_senders',
             'max_prepared_xacts setting': 'max_prepared_transactions', 'max_locks_per_xact setting': 'max_locks_per_transaction'}
    r = subprocess.run([str(bin_ / 'pg_controldata'), str(data)], capture_output=True, text=True, cwd='/', check=False)
    out = []
    for line in r.stdout.splitlines():
        k, _, v = line.partition(':')
        if k.strip() in names and v.strip().isdigit():
            out.append(f'{names[k.strip()]} = {v.strip()}')
    return out


def _tail(path: Path) -> str:
    """The lines of the scratch server's log that say why: its FATAL line and detail, else its last lines."""
    try:
        lines = path.read_text(errors='replace').strip().splitlines()
    except OSError:
        return 'no log'
    why = [re.sub(r'^\S+ \S+ \S+ \[\d+\] ', '', x) for x in lines if ' FATAL: ' in x or ' DETAIL: ' in x]
    return ' | '.join(why[-3:] or lines[-3:])[-500:]


# ---------- command line ----------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="COREI recovery chain: archive, restore, base backups, plan, watch, drill")
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('archive'); a.add_argument('path'); a.add_argument('name'); a.add_argument('--dir', required=True)
    a.add_argument('--cluster-dir', default='.'); a.add_argument('--plain', action='store_true'); a.add_argument('--reserve-mb', type=int, default=256)
    r = sub.add_parser('restore'); r.add_argument('name'); r.add_argument('path'); r.add_argument('--dir', required=True)
    for name in ('maintain', 'watch', 'base', 'plan', 'status'):
        sub.add_parser(name).add_argument('--conf', default=str(CONF))
    d = sub.add_parser('drill'); d.add_argument('--conf', default=str(CONF)); d.add_argument('--target'); d.add_argument('--keep', action='store_true')
    args = ap.parse_args(argv)
    try:
        if args.cmd == 'archive':
            archive(Path(args.path), args.name, Path(args.dir), Path(args.cluster_dir), not args.plain, args.reserve_mb << 20)
            return 0
        if args.cmd == 'restore':
            return 0 if restore(args.name, Path(args.path), Path(args.dir)) == 'restored' else 1
        conf = load_conf(Path(args.conf))
        if not conf.get('BACKUP_DIR'):
            print('recovery.conf has no BACKUP_DIR: run sudo bash scripts/recovery-setup.sh install', file=sys.stderr)
            return 2
        if args.cmd == 'maintain':
            st = maintain(conf)
        elif args.cmd == 'watch':
            st = build_status(conf, full=False)
        elif args.cmd == 'base':
            with Lock(conf):
                print(json.dumps(take_base(conf), indent=1))
            return 0
        elif args.cmd == 'drill':
            rec = drill(conf, datetime.fromisoformat(args.target).astimezone(timezone.utc) if args.target else None, args.keep)
            print(json.dumps(rec, indent=1))
            return 0 if rec['ok'] else 1
        else:
            st = build_status(conf, full=args.cmd == 'plan')
        if args.cmd == 'plan':
            print(json.dumps(st['plan'], indent=1))
        else:
            for p in st['problems']:
                print(f"{p['level']}: {p['text']}")
            print(f"{len(st['problems'])} problem(s); status written {st['generated_at']}")
        return 0
    except Refused as exc:
        print(f'corei-recovery: {exc}', file=sys.stderr)
        return STOP_RECOVERY if args.cmd == 'restore' else 1
    except Exception as exc:  # noqa: BLE001
        if args.cmd != 'restore':
            raise
        # An exit of 1 tells PostgreSQL "no such file: the archive ends here" and the replay would stop early and
        # quietly. Anything unexpected while reading must stop the restore instead.
        print(f'corei-recovery: unexpected {type(exc).__name__}: {exc}', file=sys.stderr)
        return STOP_RECOVERY


if __name__ == '__main__':
    sys.exit(main())
