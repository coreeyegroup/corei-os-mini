#!/usr/bin/env bash
# Recovery chain set-up for COREI's own PostgreSQL cluster (Part 1 · OPS-01, OPS-02, OPS-03).
# Why: the platform update must never change a PostgreSQL setting by itself. The owner runs each step here, one at a
# time, after the update: install the tool and its checks, prove the reader, then switch the archive step.
# Purpose (each step says what it did and what comes next):
#   install          copy the tool to /usr/local/lib/corei-os-mini, write /etc/corei-os-mini/recovery.conf (kept if it
#                    exists), note the cluster in the archive folder, start the 5-minute watch and the daily inventory.
#                    Changes no PostgreSQL setting and takes no backup.
#   check-reader     restore the newest plain and the newest compressed archive file to a temporary place and check them.
#   switch-archive   save the present archive step, set the safe one, reload (no restart), archive one file as proof;
#                    puts the old step back by itself if that proof fails.
#   rollback-archive put the saved archive step back and reload. Files stored by either step stay readable.
#   base             take one verified base backup now.      base-schedule on|off   let the daily job take them when due.
#   drill [time]     restore to a scratch cluster up to a time (default: 15 minutes ago) and report; removes the scratch.
#   status           the problems list and the expiry plan (a report; nothing is removed in this release).
#   outside-check [off]     asks for a healthchecks-style address; the watch pings it, so an alarm works when PostgreSQL is down.
# Run as root: sudo bash scripts/recovery-setup.sh <step>
# Must never: restart PostgreSQL; change a cluster other than COREI's; delete an archive file or a backup; print the
# database password or the outside-check address.
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Run with sudo.' >&2; exit 1; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE=/etc/corei-os-mini/workstation.env
CONF=/etc/corei-os-mini/recovery.conf
LIB=/usr/local/lib/corei-os-mini
TOOL=$LIB/corei_recovery.py
PREVIOUS=/etc/corei-os-mini/archive-command.previous
E() { python3 "$REPO/scripts/ops_env.py" "$@"; }
BACKUP_DIR=$(E get "$ENV_FILE" COREI_BACKUP_DIR)
[[ -n $BACKUP_DIR ]] || { echo "Set COREI_BACKUP_DIR in $ENV_FILE first (sudo bash scripts/setup-operations.sh)." >&2; exit 1; }
read -r PORT DB <<<"$(E pg "$ENV_FILE")"
read -r VER NAME < <(pg_lsclusters --no-header | awk -v p="$PORT" '$3 == p {print $1, $2; exit}') || true
[[ -n ${VER:-} ]] || { echo "No local PostgreSQL cluster listens on port $PORT (COREI_DATABASE_URL)." >&2; exit 1; }
BIN=/usr/lib/postgresql/$VER/bin
WAL=$BACKUP_DIR/wal
q() { (cd / && sudo -u postgres "$BIN/psql" -p "$PORT" -X -At -v ON_ERROR_STOP=1 -c "$1" </dev/null); }
tool() { python3 -I "$TOOL" "$@"; }
as_pg() { (cd / && sudo -u postgres python3 -I "$TOOL" "$@"); }
conf_own() { chown root:root "$CONF"; chmod 600 "$CONF"; }
# The drill runs as postgres, which may not enter /etc/corei-os-mini: it gets its own copy, without the outside-check address.
PG_CONF=$BACKUP_DIR/recovery/drill.conf
pg_conf() { grep -v '^HOST_CHECK_URL=' "$CONF" | install -o postgres -g postgres -m 600 /dev/stdin "$PG_CONF"; }
conf_set() { if [[ -n ${2:-} ]]; then E set "$CONF" "$1" "$2"; else E unset "$CONF" "$1"; fi; conf_own; }
NEW="python3 -I $TOOL archive %p %f --dir $WAL --cluster-dir ."
need_tool() { [[ -f $TOOL ]] || { echo 'Run first: sudo bash scripts/recovery-setup.sh install' >&2; exit 1; }; }
archiver() { q "select 'archived '||archived_count||', last '||coalesce(last_archived_wal,'-')||' | failed '||failed_count||', last '||coalesce(last_failed_wal,'-') from pg_stat_archiver"; }

case ${1:-} in
install)
  [[ -d $WAL ]] || { echo "No archive folder $WAL: point-in-time recovery is not on (sudo bash scripts/enable-wal-archiving.sh)." >&2; exit 1; }
  install -d -m 755 "$LIB"
  install -m 755 "$REPO/scripts/corei_recovery.py" "$TOOL"
  if [[ ! -f $CONF ]]; then
    umask 077
    printf '%s\n' '# COREI recovery chain settings (scripts/recovery-setup.sh). Change a value, then: sudo bash scripts/recovery-setup.sh status' \
      "BACKUP_DIR=$BACKUP_DIR" "PORT=$PORT" "DBNAME=$DB" "PG_BIN=$BIN" 'WINDOW_DAYS=7' 'MIN_BACKUPS=2' 'BASE_EVERY_DAYS=7' 'AUTO_BASE=off' \
      'DISK_WARN_PCT=80' 'DISK_CRITICAL_PCT=90' 'MIN_FREE_GB=5' >"$CONF"
    echo "Wrote $CONF"
  else
    echo "Kept $CONF"
  fi
  conf_own
  SEG=$(q "select setting::bigint * case unit when '8kB' then 8192 when 'MB' then 1048576 else 1 end from pg_settings where name='wal_segment_size'")
  SYS=$(q "select system_identifier from pg_control_system()")
  python3 - "$WAL/.corei-archive.json" "$SEG" "$SYS" <<'PY'
import json, os, sys
path, seg, sysid = sys.argv[1], int(sys.argv[2]), sys.argv[3]
try:
    note = json.load(open(path))
except (OSError, ValueError):
    note = {}
if note.get('system_id') and note['system_id'] != sysid:
    sys.exit(f"The archive folder belongs to another cluster ({note['system_id']}); this cluster is {sysid}. Nothing was changed.")
note.update(system_id=sysid, seg_size=seg)
tmp = path + '.tmp'
json.dump(note, open(tmp, 'w'))
st = os.stat(os.path.dirname(path))
os.chown(tmp, st.st_uid, st.st_gid)
os.chmod(tmp, 0o600)
os.replace(tmp, path)
PY
  install -d -o postgres -g postgres -m 755 "$BACKUP_DIR/recovery"
  install -d -o postgres -g postgres -m 700 "$BACKUP_DIR/drill"
  chmod o+x "$BACKUP_DIR"
  for unit in watch maintain; do
    when=$([[ $unit == watch ]] && echo 'OnBootSec=2min
OnUnitActiveSec=5min' || echo 'OnCalendar=*-*-* 19:30:00 UTC
Persistent=true')
    cat >"/etc/systemd/system/corei-os-mini-recovery-$unit.service" <<UNIT
[Unit]
Description=COREI recovery chain: $unit
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I $TOOL $unit
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
UNIT
    cat >"/etc/systemd/system/corei-os-mini-recovery-$unit.timer" <<UNIT
[Unit]
Description=COREI recovery chain: $unit
[Timer]
$when
[Install]
WantedBy=timers.target
UNIT
  done
  systemctl daemon-reload
  systemctl enable --now corei-os-mini-recovery-watch.timer corei-os-mini-recovery-maintain.timer >/dev/null
  tool watch || true
  # The first walk of the archive and the base backups, in the background (minutes on a large archive; it takes no backup).
  systemctl start --no-block corei-os-mini-recovery-maintain.service || true
  echo "Installed. PostgreSQL $VER/$NAME on port $PORT was not changed. The archive is being walked in the background."
  echo "Next: sudo bash scripts/recovery-setup.sh check-reader"
  ;;
check-reader)
  need_tool
  T=$(sudo -u postgres mktemp -d /tmp/corei-reader.XXXXXX)
  trap 'rm -rf "$T"' EXIT
  ok=0
  for form in plain gz; do
    name=$(ls "$WAL" | grep -E "^[0-9A-F]{24}$([[ $form == gz ]] && echo '\.gz')\$" | sort | tail -1 || true)
    [[ -n $name ]] || { echo "$form: no such file in the archive (nothing to check)"; continue; }
    as_pg restore "${name%.gz}" "$T/out" --dir "$WAL" && echo "$form: ${name} read back, $(stat -c %s "$T/out") bytes — OK" && ok=$((ok + 1)) || { echo "$form: ${name} could NOT be read back" >&2; exit 1; }
    rm -f "$T/out"
  done
  echo "Reader checked on $ok form(s). Next: sudo bash scripts/recovery-setup.sh switch-archive"
  ;;
switch-archive)
  need_tool
  NOW=$(q 'show archive_command')
  [[ $(q 'show archive_mode') == on ]] || { echo 'archive_mode is off on this cluster; nothing to switch.' >&2; exit 1; }
  if [[ $NOW == "$NEW" ]]; then echo 'The safe archive step is already set.'; archiver; exit 0; fi
  [[ $NOW == *"$WAL"* ]] || { echo "The present archive step does not write into $WAL; not changing it." >&2; exit 1; }
  umask 077; printf '%s\n' "$NOW" >"$PREVIOUS"
  read -r fails last <<<"$(q "select failed_count||' '||coalesce(last_archived_wal,'-') from pg_stat_archiver")"
  q "ALTER SYSTEM SET archive_command = '$NEW'" >/dev/null
  q 'select pg_reload_conf()' >/dev/null
  sleep 1
  # A switch does nothing on an idle server, so write one harmless marker first (no table is touched).
  q "select pg_logical_emit_message(true, 'corei', 'archive step check')" >/dev/null
  q 'select pg_switch_wal()' >/dev/null
  for _ in $(seq 1 45); do
    sleep 2
    read -r f l <<<"$(q "select failed_count||' '||coalesce(last_archived_wal,'-') from pg_stat_archiver")"
    [[ $f != "$fails" ]] && break
    if [[ $l != "$last" && -f $WAL/$l.gz ]]; then
      echo "Switched: the safe archive step stored $l."; archiver
      echo "The old step is saved (to go back: sudo bash scripts/recovery-setup.sh rollback-archive). Next: sudo bash scripts/recovery-setup.sh base"
      exit 0
    fi
    last=$l
  done
  echo 'The new archive step did not store a file; putting the old step back.' >&2
  q "ALTER SYSTEM SET archive_command = '$(sed "s/'/''/g" "$PREVIOUS")'" >/dev/null; q 'select pg_reload_conf()' >/dev/null
  archiver; exit 1
  ;;
rollback-archive)
  [[ -f $PREVIOUS ]] || { echo 'No saved archive step to put back.' >&2; exit 1; }
  q "ALTER SYSTEM SET archive_command = '$(sed "s/'/''/g" "$PREVIOUS")'" >/dev/null; q 'select pg_reload_conf()' >/dev/null
  echo 'The earlier archive step is back. Files stored by both steps stay readable by the new reader.'; archiver
  ;;
base)
  need_tool
  out=$(tool base) || exit 1
  python3 -c "import json,sys; r=json.loads(sys.argv[1]); print('Base backup', r['id'], r['status'], '· checked:', r['verified']['level'], '· starts at', r.get('start_segment'))" "$out"
  tool maintain >/dev/null || true
  echo 'Next: sudo bash scripts/recovery-setup.sh drill'
  ;;
base-schedule)
  [[ ${2:-} == on || ${2:-} == off ]] || { echo 'Use: base-schedule on|off' >&2; exit 1; }
  conf_set AUTO_BASE "$2"; echo "The daily job will $([[ $2 == on ]] && echo 'take a base backup when one is due and there is room' || echo 'not take base backups by itself')."
  ;;
drill)
  need_tool
  pg_conf
  out=$(as_pg drill --conf "$PG_CONF" ${2:+--target "$2"}) || true
  [[ -n $out ]] || exit 1
  python3 -c "
import json,sys
r=json.loads(sys.argv[1])
print('Restore drill:', 'OK' if r['ok'] else 'FAILED', '· backup', r['backup'], '· target', r['target'][:19], '· reached', (r.get('reached') or '-')[:19], '·', r['seconds'], 's')
print('  checks:', r.get('checks') or r.get('error'))" "$out"
  tool watch >/dev/null || true
  ;;
status)
  need_tool; tool plan | python3 -c "
import json,sys
p=json.load(sys.stdin); gb=lambda b: f'{b/1e9:.1f} GB'
print('Expiry plan (report only, nothing is removed):')
print('  verified base backups:', p['usable_backups'], '· keep:', ', '.join(p.get('keep',{}).get('backups',[])) or '-', '· restorable from', (p.get('restorable_from') or '-')[:19], 'to about', (p.get('restorable_to') or '-')[:19])
e=p.get('expire_if_unblocked') or p['expire']
print('  could expire:', e['files'], 'archive files,', gb(e['bytes']), '· base backups:', ', '.join(e['backups']) or '-')
print('  blocked by:' if p['blocked'] else '  not blocked', *['\n    - '+b for b in p['blocked']])"
  tool status
  ;;
outside-check)
  need_tool
  URL=${2:-}
  [[ -n $URL ]] || read -rsp 'Paste the ping address (not shown), then Enter: ' URL; echo
  if [[ $URL == off ]]; then conf_set HOST_CHECK_URL ''; echo 'Outside check removed.'
  elif E deadman-ok "$URL" && curl -fsS -m 10 -o /dev/null "$URL"; then conf_set HOST_CHECK_URL "$URL"; echo 'Outside check saved and pinged once.'
  else echo 'That address did not answer or is not an https ping address; nothing saved.' >&2; exit 1; fi
  ;;
*)
  sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 1
  ;;
esac
