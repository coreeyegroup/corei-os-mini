#!/usr/bin/env bash
# Point-in-time recovery (S-8.1, release 1.14.0): turn on PostgreSQL WAL archiving into COREI_BACKUP_DIR/wal.
# Why: a nightly dump alone loses up to a day of orders and fills; with WAL archiving a restore can replay to any
# moment after the last base backup. What it does: sets archive_mode=on, archive_command (copy each finished WAL
# segment, never overwriting one), archive_timeout=300 (at most 5 minutes of changes not yet archived), then restarts
# PostgreSQL (a short pause; the COREI service reconnects by itself). It takes a base backup (pg_basebackup) into
# COREI_BACKUP_DIR/base/<time>. Run once, as root: sudo bash scripts/enable-wal-archiving.sh
# Must never: delete WAL or backups; run without COREI_BACKUP_DIR. Health › Backups › Point-in-time recovery shows the result.
set -euo pipefail
ENV_FILE=/etc/corei-os-mini/workstation.env
[[ $(id -u) == 0 ]] || { echo 'Run with sudo.' >&2; exit 1; }
BACKUP_DIR=$(grep -E '^COREI_BACKUP_DIR=' "$ENV_FILE" | cut -d= -f2- | tr -d '"' || true)
[[ -n "${BACKUP_DIR:-}" ]] || { echo "Set COREI_BACKUP_DIR in $ENV_FILE first." >&2; exit 1; }
WAL="$BACKUP_DIR/wal"; BASE="$BACKUP_DIR/base/$(date -u +%Y%m%dT%H%M%SZ)"
chmod o+x "$BACKUP_DIR"   # PostgreSQL may pass through to its own folders; the dumps inside stay mode 0600
install -d -o postgres -g postgres -m 700 "$WAL" "$BACKUP_DIR/base"
sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 <<SQL
ALTER SYSTEM SET archive_mode = 'on';
ALTER SYSTEM SET archive_command = 'test ! -f $WAL/%f && cp %p $WAL/%f';
ALTER SYSTEM SET archive_timeout = '300';
ALTER SYSTEM SET wal_level = 'replica';
SQL
echo 'Restarting PostgreSQL to apply archive_mode (a few seconds)…'
systemctl restart postgresql
sleep 3
sudo -u postgres psql -X -At -c "SELECT 'archive_mode=' || current_setting('archive_mode')"
install -d -o postgres -g postgres -m 700 "$BASE"
sudo -u postgres pg_basebackup -D "$BASE" -Ft -z -X fetch -c fast
echo "Base backup: $BASE"
echo "Done. Restore to a moment: restore the base backup, set restore_command = 'cp $WAL/%f %p' and recovery_target_time, start PostgreSQL."
echo "Off-site: include $WAL and $BACKUP_DIR/base in your off-site copy (they are not encrypted by COREI; use an encrypted remote, e.g. rclone crypt)."
