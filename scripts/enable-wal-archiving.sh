#!/usr/bin/env bash
# Point-in-time recovery (S-8.1; 1.14.2 rewrite): turn on PostgreSQL WAL archiving for COREI's OWN cluster into
# COREI_BACKUP_DIR/wal, and take a base backup into COREI_BACKUP_DIR/base/<time>.
# Why: a nightly dump alone loses up to a day of orders and fills; with WAL archiving a restore can replay to any moment
# after the last base backup.
# 1.14.2: the 1.14.0 script used the default port 5432 — on a server where COREI's cluster listens on another port
# (5433) it changed the OTHER cluster. This version finds COREI's cluster from COREI_DATABASE_URL (pg_lsclusters),
# changes and restarts only that one, uses the matching PostgreSQL tools, and undoes the archiving settings on any other
# local cluster that points into COREI's WAL folder (those files and base backups are moved aside, never deleted).
# Run as root: sudo bash scripts/enable-wal-archiving.sh   (scripts/setup-operations.sh runs it for you)
# Must never: change a cluster other than COREI's (except undoing COREI's own archive settings there); delete WAL or backups.
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Run with sudo.' >&2; exit 1; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE=/etc/corei-os-mini/workstation.env
E() { python3 "$REPO/scripts/ops_env.py" "$@"; }
BACKUP_DIR=$(E get "$ENV_FILE" COREI_BACKUP_DIR)
[[ -n $BACKUP_DIR ]] || { echo "Set COREI_BACKUP_DIR in $ENV_FILE first." >&2; exit 1; }
read -r PORT DB <<<"$(E pg "$ENV_FILE")"
read -r VER NAME < <(pg_lsclusters --no-header | awk -v p="$PORT" '$3 == p {print $1, $2; exit}') || true
[[ -n ${VER:-} ]] || { echo "No local PostgreSQL cluster listens on port $PORT (COREI_DATABASE_URL)." >&2; exit 1; }
BIN=/usr/lib/postgresql/$VER/bin
WAL="$BACKUP_DIR/wal"; STAMP=$(date -u +%Y%m%dT%H%M%SZ)
psqlp() { sudo -u postgres "$BIN/psql" -p "$1" -X -At -v ON_ERROR_STOP=1 "${@:2}" </dev/null; }
echo "COREI cluster: PostgreSQL $VER/$NAME on port $PORT (database $DB)"

# Undo archiving that an earlier run pointed at COREI's folder from another cluster.
moved=0
while read -r over oname oport _; do
  [[ $oport == "$PORT" ]] && continue
  cmd=$(psqlp "$oport" -c "SHOW archive_command" 2>/dev/null || true)
  if [[ $cmd == *"$WAL"* ]]; then
    echo "Cluster $over/$oname (port $oport) archives into COREI's folder (from the 1.14.0 script): undoing that."
    psqlp "$oport" -c "ALTER SYSTEM RESET archive_command" -c "ALTER SYSTEM RESET archive_mode" -c "ALTER SYSTEM RESET archive_timeout"
    systemctl restart "postgresql@$over-$oname"
    moved=1
  fi
done < <(pg_lsclusters --no-header)
if [[ $moved == 1 ]]; then
  for d in "$WAL" "$BACKUP_DIR/base"; do
    if [[ -d $d ]]; then mv "$d" "$d.other-cluster-$STAMP"; echo "Moved aside (not deleted): $d.other-cluster-$STAMP"; fi
  done
fi

chmod o+x "$BACKUP_DIR"   # PostgreSQL may pass through to its own folders; the dumps inside stay mode 0600
install -d -o postgres -g postgres -m 700 "$WAL" "$BACKUP_DIR/base"
need_base=$moved
if [[ -z $(ls -A "$BACKUP_DIR/base") ]]; then need_base=1; fi
if [[ $(psqlp "$PORT" -c "SHOW archive_mode") != on || $(psqlp "$PORT" -c "SHOW archive_command") != *"$WAL"* ]]; then
  # 1.46.0: where the recovery tool is installed (scripts/recovery-setup.sh install) a new set-up starts with the safe
  # archive step (temporary name, checked, flushed, never overwritten); elsewhere the plain copy, switched later.
  TOOL=/usr/local/lib/corei-os-mini/corei_recovery.py
  STEP="test ! -f $WAL/%f && cp %p $WAL/%f"
  [[ -f $TOOL ]] && STEP="python3 -I $TOOL archive %p %f --dir $WAL --cluster-dir ."
  psqlp "$PORT" -c "ALTER SYSTEM SET archive_mode = 'on'" -c "ALTER SYSTEM SET archive_command = '$STEP'" \
        -c "ALTER SYSTEM SET archive_timeout = '300'" -c "ALTER SYSTEM SET wal_level = 'replica'"
  echo "Restarting only COREI's cluster (postgresql@$VER-$NAME, a few seconds)…"
  systemctl restart "postgresql@$VER-$NAME"
  sleep 3
  need_base=1
fi
echo "archive_mode=$(psqlp "$PORT" -c "SHOW archive_mode")"
psqlp "$PORT" -c "SELECT pg_switch_wal()" >/dev/null   # archive one segment now, so the check below is real
if [[ $need_base == 1 ]]; then
  BASE="$BACKUP_DIR/base/$STAMP"
  install -d -o postgres -g postgres -m 700 "$BASE"
  (cd / && sudo -u postgres "$BIN/pg_basebackup" -p "$PORT" -D "$BASE" -Ft -z -X fetch -c fast)
  echo "Base backup: $BASE"
else
  echo "Base backup: kept ($(ls "$BACKUP_DIR/base" | tail -1))"
fi
sleep 2
echo "Archiver: $(psqlp "$PORT" -c "SELECT archived_count || ' archived, ' || failed_count || ' failed' FROM pg_stat_archiver")"
# 1.46.0: the archive holds plain and compressed files; a plain "cp" cannot read the compressed ones.
echo "Next: sudo bash scripts/recovery-setup.sh install   (checks base backups, the archive and the disk every 5 minutes)"
echo "Restore to a moment: docs/BACKUP_RESTORE.md section 3 (the reader is: python3 -I /usr/local/lib/corei-os-mini/corei_recovery.py restore %f %p --dir $WAL)."
