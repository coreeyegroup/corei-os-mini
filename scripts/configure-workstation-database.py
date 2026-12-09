"""Configure only PostgreSQL 18/corei_os_mini:5433; never reset existing credentials.

1.34.1: when migrations are pending, the COREI services are paused for the update (a running app holds table locks that
deadlock a migration altering many tables), each lock waits at most LOCK_TIMEOUT, a deadlock or lock timeout is retried,
and if the update still fails the services that were running are started again (nothing changed: one transaction).
"""
from pathlib import Path
import hashlib
import os
import secrets
import subprocess
import sys
import time
from urllib.parse import urlsplit

ENV_FILE = Path('/etc/corei-os-mini/workstation.env')
ROLE = 'corei_os_mini_app'
DATABASE = 'corei_os_mini'
PSQL = '/usr/lib/postgresql/18/bin/psql'
DATA_DIRECTORY = '/var/lib/postgresql/18/corei_os_mini'
# Services that use the database (deploy-workstation.py starts them again after the update).
APP_UNITS = ('corei-os-mini-workstation', 'corei-os-mini-collector', 'corei-os-mini-intel', 'corei-os-mini-risk',
             'corei-os-mini-md-nightly.service')
LOCK_TIMEOUT = '60s'
RETRYABLE = ('deadlock detected', 'lock timeout', 'could not obtain lock')
ATTEMPTS = 3


def invoke(sql, password=None, show_error=False):
    # Do not inherit another project's PGHOST/PGPORT/PGSERVICE or .pgpass settings.
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    env.update(PGCONNECT_TIMEOUT='5', PGPASSFILE='/dev/null')
    args = [PSQL, '-X', '-w', '-v', 'ON_ERROR_STOP=1', '-A', '-t', '-p', '5433']
    if password is None:
        args = ['sudo', '-u', 'postgres', '--', *args, '-h', '/var/run/postgresql', '-d', 'postgres']
    else:
        env['PGPASSWORD'] = password
        args += ['-h', '127.0.0.1', '-U', ROLE, '-d', DATABASE]
    result = subprocess.run(args, input=sql, text=True, capture_output=True, cwd='/tmp', env=env)
    if result.returncode:
        if show_error:   # migrations carry no credentials: show PostgreSQL's own error lines (never the input SQL)
            lines = [l for l in result.stderr.splitlines() if l.split(':', 1)[0].strip() in ('ERROR', 'DETAIL', 'HINT', 'CONTEXT', 'psql')]
            raise RuntimeError('Database update failed; nothing was changed (all migrations run in one transaction).\n' + '\n'.join(lines[:12]))
        # SQL errors can include input lines. Never forward credential SQL or URLs.
        raise RuntimeError('PostgreSQL operation failed. Check cluster availability, ownership and credentials; existing passwords were not changed.')
    return result.stdout.strip()


def pending(files, password):
    """Migration files not yet recorded (all of them on a new database)."""
    try:
        done = set(invoke("SELECT name FROM corei_schema_migrations;", password).split())
    except RuntimeError:
        done = set()
    return [f.name for f in files if f.name not in done]


def active_units():
    return [u for u in APP_UNITS if subprocess.run(['systemctl', 'is-active', '--quiet', u]).returncode == 0]


def apply_migrations(files, password):
    """Pause the services when there is something to apply, retry deadlocks and lock timeouts, restart on failure."""
    todo = pending(files, password)
    if not todo:
        invoke(migration_sql(files), password, show_error=True)   # checksums are still verified
        return
    paused = active_units()
    if paused:
        print('Pausing for the database update (' + ', '.join(todo) + '): ' + ', '.join(paused))
        subprocess.run(['systemctl', 'stop', *paused], check=False)
    try:
        for attempt in range(1, ATTEMPTS + 1):
            try:
                invoke(migration_sql(files), password, show_error=True)
                print(f'Database updated: {len(todo)} migration(s) applied.')
                return
            except RuntimeError as exc:
                if attempt == ATTEMPTS or not any(r in str(exc) for r in RETRYABLE):
                    raise
                print(f'Database busy ({str(exc).splitlines()[1] if len(str(exc).splitlines()) > 1 else exc}); trying again ({attempt + 1}/{ATTEMPTS}).')
                time.sleep(5 * attempt)
    except RuntimeError:
        if paused:
            subprocess.run(['systemctl', 'start', *paused], check=False)
            print('Services started again; the database was not changed.')
        raise


def credential_url(password):
    return f'postgresql://{ROLE}:{password}@127.0.0.1:5433/{DATABASE}'


def read_password(path):
    if path.is_symlink() or path.stat().st_uid != 0 or path.stat().st_mode & 0o077:
        raise RuntimeError('The workstation environment file must be root-owned, non-symlink and mode 600.')
    lines = path.read_text().splitlines()
    values = [line.split('=', 1)[1] for line in lines if line.startswith('COREI_DATABASE_URL=')]
    if len(values) != 1:
        raise RuntimeError('Expected one project database URL in the workstation environment file.')
    url = urlsplit(values[0])
    if (url.scheme != 'postgresql' or url.hostname != '127.0.0.1' or url.port != 5433
            or url.username != ROLE or url.path != '/' + DATABASE or url.query or url.fragment
            or not url.password or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in url.password)):
        raise RuntimeError('Environment file does not match this dedicated project database; no change made.')
    return url.password


def migration_sql(files):
    statements = ["BEGIN;", f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}';", "SELECT pg_advisory_xact_lock(187865433);", """
CREATE TABLE IF NOT EXISTS corei_schema_migrations (
    name TEXT PRIMARY KEY,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);"""]
    for file in files:
        body = file.read_text()
        checksum = hashlib.sha256(file.read_bytes()).hexdigest()
        name = file.name.replace("'", "''")
        delimiter = '$migration_' + checksum[:16] + '$'
        if delimiter in body:
            raise RuntimeError('Migration delimiter collision')
        statements.append(f"""
DO {delimiter}
BEGIN
    IF EXISTS (SELECT 1 FROM corei_schema_migrations WHERE name = '{name}' AND checksum <> '{checksum}') THEN
        RAISE EXCEPTION 'Applied migration checksum changed: {name}';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM corei_schema_migrations WHERE name = '{name}') THEN
        {body}
        INSERT INTO corei_schema_migrations(name, checksum) VALUES ('{name}', '{checksum}');
    END IF;
END;
{delimiter};""")
    statements.append('COMMIT;')
    return '\n'.join(statements)


def main():
    if os.geteuid() != 0:
        sys.exit('Run bash scripts/configure-workstation-database.sh as your normal user.')
    if not Path(PSQL).is_file():
        sys.exit('PostgreSQL 18 client is missing; no database changes made.')
    identity = invoke("SELECT current_setting('server_version_num')::int / 10000; SHOW data_directory;")
    if identity.splitlines() != ['18', DATA_DIRECTORY]:
        sys.exit('Port 5433 is not the expected PostgreSQL 18/corei_os_mini cluster; stopped.')
    role_exists = invoke(f"SELECT count(*) FROM pg_roles WHERE rolname='{ROLE}';") == '1'
    owner = invoke(f"SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='{DATABASE}';")
    if owner and owner != ROLE:
        sys.exit('Existing database has another owner; no change made.')
    if ENV_FILE.exists():
        password = read_password(ENV_FILE)
    else:
        if role_exists or owner:
            sys.exit('Existing project role/database found without its environment file. Restore its credentials; this installer will not reset them.')
        password = secrets.token_urlsafe(36)
        ENV_FILE.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        fd = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as output:
            output.write('COREI_DATABASE_URL=' + credential_url(password) + '\n')
        # Save credentials before creation so interrupted setup can safely resume.
    if not role_exists:
        invoke(f"CREATE ROLE {ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD '{password}';")
    flags = invoke(f"SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication FROM pg_roles WHERE rolname='{ROLE}';")
    if flags != 'f':
        sys.exit('Existing project role has elevated permissions; stopped without changing it.')
    if not owner:
        invoke(f'CREATE DATABASE {DATABASE} OWNER {ROLE};')
    files = sorted((Path(__file__).resolve().parents[1] / 'backend/sql').glob('[0-9][0-9][0-9]_*.sql'))
    if not files:
        sys.exit('No project migrations found.')
    apply_migrations(files, password)
    # Roll back the probe: no sample trading records are left behind.
    invoke("""BEGIN;
INSERT INTO corei_paper_runs(run_id,instrument_id,strategy_id,execution_mode,request_json,result_json)
VALUES('00000000-0000-0000-0000-000000000001','INSTALL_CHECK','INSTALL_CHECK','PAPER','{}','{}') ON CONFLICT DO NOTHING;
INSERT INTO corei_market_data_assessments(assessment_id,instrument_id,evaluated_at,request_json,result_json)
VALUES('00000000-0000-0000-0000-000000000001','INSTALL_CHECK',now(),'{}','{}') ON CONFLICT DO NOTHING;
SELECT run_id FROM corei_paper_runs LIMIT 1;
SELECT assessment_id FROM corei_market_data_assessments LIMIT 1;
ROLLBACK;""", password)
    print(f'Database ready: PostgreSQL 18 / {DATABASE} / 127.0.0.1:5433')
    print(f'Checked {len(files)} migrations; application read/write probe rolled back.')
    print('Credentials stored in /etc/corei-os-mini/workstation.env (root-only).')
    print('Deploy the workstation to load its database configuration.')


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError):
        sys.exit('Database setup stopped. Verify the dedicated cluster and root-owned environment file. No existing passwords were reset; do not paste credentials into chat.')
