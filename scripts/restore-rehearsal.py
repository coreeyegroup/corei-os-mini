#!/usr/bin/env python3
"""Restore rehearsal (release 0.75.0): prove the newest database backup can be restored, and record how long it took.

Why it exists: a backup that has never been restored is a hope, not a recovery plan. The audit asked for a recorded
restore rehearsal: restore into a separate database, compare the economic and operational records, report the backup
age (how much would be lost: RPO) and the restore time (how long recovery takes: RTO).
Purpose: restore the newest `corei-*.dump` from COREI_BACKUP_DIR/db (or --dump) into a scratch database, compare row
counts of the key tables with the live database, append the result to COREI_BACKUP_DIR/restore-rehearsals.jsonl, drop
the scratch database and exit non-zero when the restore or the comparison fails. 1.14.0: the result is also recorded in
the live database (ops_restore_drills) so Health shows the last drill, its RPO and RTO, and when the next is due.
Must never: write to the live database, print or store the database password, keep the scratch copy unless --keep is
given, or delete a backup.
Dependencies: PostgreSQL client tools (pg_restore, createdb, dropdb, psql) run as the postgres OS user via sudo;
/etc/corei-os-mini/workstation.env (COREI_DATABASE_URL, COREI_BACKUP_DIR).
Consumers: the operator (scripts/restore-rehearsal.sh); docs/UPDATER.md.
Architectural position: operations tooling beside configure-workstation-database.py; not part of the running service.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

ENV_FILE = Path('/etc/corei-os-mini/workstation.env')
SCRATCH_PREFIX = 'corei_restore_rehearsal_'
# Economic and operational records: what a restore must bring back.
TABLES = ('cfg_providers', 'cfg_connections', 'cfg_accounts', 'cfg_instruments', 'cfg_symbol_mappings', 'cfg_strategies',
          'cfg_strategy_versions', 'cfg_deployments', 'risk_limits', 'risk_kill_switches', 'oms_orders', 'oms_fills',
          'pf_positions', 'md_collection_plans', 'cfg_audit_log')


def read_env(path: Path) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            out[k.strip()] = v.strip()
    return out


def newest_dump(backup_dir: Path) -> Path | None:
    dumps = sorted((backup_dir / 'db').glob('corei-*.dump'))
    return dumps[-1] if dumps else None


def dump_time(path: Path) -> datetime:
    m = re.search(r'corei-(\d{8}T\d{6}Z)\.dump$', path.name)
    if m:
        return datetime.strptime(m.group(1), '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)


def compare(live: dict, restored: dict) -> list[dict]:
    """One row per table. A restored count above the live one, or a table missing from the restore, is a failure;
    fewer restored rows is expected (records written since the backup) and reported as such."""
    rows = []
    for t in TABLES:
        lv, rv = live.get(t), restored.get(t)
        state = ('MISSING_IN_RESTORE' if rv is None and lv is not None else 'NOT_IN_LIVE' if lv is None
                 else 'MORE_THAN_LIVE' if rv > lv else 'OK')
        rows.append({'table': t, 'live': lv, 'restored': rv, 'since_backup': None if lv is None or rv is None else lv - rv, 'state': state})
    return rows


def _bin(name: str) -> str:
    versioned = sorted(Path('/usr/lib/postgresql').glob(f'*/bin/{name}'), key=lambda p: int(p.parent.parent.name) if p.parent.parent.name.isdigit() else 0)
    return str(versioned[-1]) if versioned else name


PORT = '5432'   # the live database's port (1.14.1: COREI may run its own cluster beside another, e.g. on 5433)


def _pg(args: list[str], stdin=None) -> subprocess.CompletedProcess:
    return subprocess.run(['sudo', '-u', 'postgres', args[0], '-p', PORT, *args[1:]], capture_output=True,
                          text=stdin is None, stdin=stdin)


def _psql(db: str, sql: str) -> list[str]:
    r = _pg([_bin('psql'), '-X', '-At', '-F', '|', '-d', db, '-c', sql])
    if r.returncode:
        raise RuntimeError(f'psql on {db}: {r.stderr.strip()[:300]}')
    return [line for line in r.stdout.splitlines() if line]


def counts(db: str) -> dict:
    """Row counts of the key tables that exist in `db` (a missing table is simply absent from the result)."""
    names = ', '.join(f"'{t}'" for t in TABLES)
    present = _psql(db, f"SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename IN ({names}) ORDER BY 1")
    if not present:
        return {}
    sql = ' UNION ALL '.join(f"SELECT '{t}', count(*) FROM {t}" for t in present)
    return {k: int(v) for k, v in (line.split('|') for line in _psql(db, sql))}


def drill_record(report: dict, actor: str) -> tuple[str, dict]:
    """SQL (psql variables, quoted by psql) and values that record this rehearsal in ops_restore_drills."""
    values = {'ok': 'true' if report.get('result') == 'PASSED' else 'false', 'dump': Path(report.get('dump') or '').name,
              'age': str(round(float(report.get('backup_age_hours') or 0) * 60, 2)), 'secs': str(report.get('restore_seconds') or 0),
              'tables': json.dumps({t['table']: [t['live'], t['restored']] for t in report.get('tables', [])}),
              'actor': actor, 'error': report.get('error') or ''}
    sql = ("INSERT INTO ops_restore_drills(ok, dump, backup_age_minutes, restore_seconds, tables, actor, error) "
           "VALUES (:'ok'::boolean, :'dump', :'age'::numeric, :'secs'::numeric, :'tables'::jsonb, :'actor', NULLIF(:'error', ''));")
    return sql, values


def record_drill(live_db: str, report: dict) -> str:
    import os
    sql, values = drill_record(report, os.environ.get('SUDO_USER') or 'root')
    args = [_bin('psql'), '-p', PORT, '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', live_db]
    for k, v in values.items():
        args += ['-v', f'{k}={v}']
    r = subprocess.run(['sudo', '-u', 'postgres', *args, '-f', '-'], input=sql, capture_output=True, text=True)
    return 'recorded' if r.returncode == 0 else f"not recorded ({r.stderr.strip()[:200]})"


def main() -> int:
    ap = argparse.ArgumentParser(description='Restore the newest backup into a scratch database and compare it with the live one.')
    ap.add_argument('--env', type=Path, default=ENV_FILE)
    ap.add_argument('--dump', type=Path, help='a specific corei-*.dump (default: the newest in COREI_BACKUP_DIR/db)')
    ap.add_argument('--keep', action='store_true', help='keep the new rehearsal database for inspection')
    a = ap.parse_args()
    env = read_env(a.env)
    database_url = env.get('COREI_DATABASE_URL', 'postgresql:///corei_os_mini')
    try:
        live_url = urlparse(database_url)
        live_db = live_url.path.lstrip('/')
        routing = set(parse_qs(live_url.query, keep_blank_values=True))
        valid_reference = (live_url.scheme in ('postgres', 'postgresql')
                           and live_url.hostname in (None, 'localhost', '127.0.0.1', '::1')
                           and (live_url.port is None or 1 <= live_url.port <= 65535)
                           and not routing.intersection({'host', 'hostaddr', 'port', 'dbname', 'service'})
                           and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,62}', live_db))
    except ValueError:
        valid_reference = False
    if not valid_reference:
        print('Use a named rehearsal reference database on the local PostgreSQL cluster and default port.', file=sys.stderr)
        return 2
    global PORT
    PORT = str(live_url.port or 5432)   # every tool works on the live database's own cluster
    backup_dir = Path(env.get('COREI_BACKUP_DIR', '')) if env.get('COREI_BACKUP_DIR') else None
    dump = a.dump or (newest_dump(backup_dir) if backup_dir else None)
    if not dump or not dump.is_file():
        print('No backup to rehearse: set COREI_BACKUP_DIR and run a backup first (Market data › Archive and backups).', file=sys.stderr)
        return 2
    now = datetime.now(timezone.utc)
    scratch = SCRATCH_PREFIX + uuid4().hex
    report = {'at': now.isoformat(), 'dump': str(dump), 'bytes': dump.stat().st_size,
              'backup_age_hours': round((now - dump_time(dump)).total_seconds() / 3600, 2),
              'live_database': live_db, 'scratch_database': scratch, 'scratch_cleanup': 'NOT_CREATED'}
    started = time.monotonic()
    created = False
    try:
        r = _pg([_bin('createdb'), scratch])
        if r.returncode:
            raise RuntimeError(f'createdb: {r.stderr.strip()[:300]}')
        created = True
        # 1.14.2: the dump is 0600 and owned by the service user; read it here and pass it on standard input.
        with open(dump, 'rb') as fin:
            r = _pg([_bin('pg_restore'), '--no-owner', '--no-privileges', '--exit-on-error', '-d', scratch], stdin=fin)
        if r.returncode:
            err = r.stderr.decode(errors='replace') if isinstance(r.stderr, bytes) else (r.stderr or '')
            raise RuntimeError(f'pg_restore: {err.strip()[:300]}')
        report['restore_seconds'] = round(time.monotonic() - started, 1)
        report['tables'] = compare(counts(live_db), counts(scratch))
        bad = [t for t in report['tables'] if t['state'] in ('MISSING_IN_RESTORE', 'MORE_THAN_LIVE')]
        if all(t['state'] == 'NOT_IN_LIVE' for t in report['tables']):
            raise RuntimeError(f'The live database {live_db} has none of the key tables: check COREI_DATABASE_URL.')
        report['result'] = 'FAILED' if bad else 'PASSED'
    except (RuntimeError, OSError) as exc:
        report.update(result='FAILED', error=str(exc), restore_seconds=round(time.monotonic() - started, 1))
    finally:
        if created and a.keep:
            report['scratch_cleanup'] = 'KEPT'
        elif created:
            try:
                cleanup = _pg([_bin('dropdb'), scratch])
                if cleanup.returncode:
                    raise RuntimeError(cleanup.stderr.strip()[:300])
                report['scratch_cleanup'] = 'DROPPED'
            except (RuntimeError, OSError) as exc:
                report.update(result='FAILED', scratch_cleanup='FAILED', cleanup_error=str(exc))
    if backup_dir and backup_dir.is_dir():
        with (backup_dir / 'restore-rehearsals.jsonl').open('a') as f:
            f.write(json.dumps(report) + '\n')
    try:
        print(f"Health: {record_drill(live_db, report)}")
    except OSError as exc:
        print(f'Health: not recorded ({exc})', file=sys.stderr)
    print(f"Restore rehearsal {report['result']} · backup {report['backup_age_hours']} h old (RPO) · restored in "
          f"{report.get('restore_seconds')} s (RTO) · {dump.name}")
    for t in report.get('tables', []):
        print(f"  {t['table']:<24} live {t['live']!s:>9} · restored {t['restored']!s:>9} · {t['state']}")
    if report.get('error'):
        print('  ' + report['error'], file=sys.stderr)
    if report['scratch_cleanup'] in ('KEPT', 'FAILED'):
        print(f"  Scratch database {scratch}: {report['scratch_cleanup'].lower()}")
    if report.get('cleanup_error'):
        print('  ' + report['cleanup_error'], file=sys.stderr)
    return 0 if report['result'] == 'PASSED' else 1


if __name__ == '__main__':
    sys.exit(main())
