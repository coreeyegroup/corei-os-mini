#!/usr/bin/env bash
# Operations set-up in one run (release 1.14.1): backup key, dead-man URL, off-site copy, then a real backup, off-site
# copy and restore drill, and one status table. Safe to run again: it fixes what is missing and keeps what works.
# Why: setting these by hand took ten commands and went wrong (pasted lines, a placeholder URL, a missing remote).
# Usage (on the COREI server, from the repository):
#   sudo bash scripts/setup-operations.sh                  # set up / check everything
#   sudo bash scripts/setup-operations.sh --new-backup-key # also replace the backup key (the old one is kept, renamed)
# 1.14.2: also turns on point-in-time recovery on COREI's own cluster; the key is never printed.
# Needs from you only: `rclone config` once (as your normal user, remote name: offsite) and a healthchecks.io URL.
# Must never: print the database password; delete a backup or a key (an old key is renamed, never removed).
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Run with sudo: sudo bash scripts/setup-operations.sh' >&2; exit 1; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
ENV=/etc/corei-os-mini/workstation.env
KEY=/etc/corei-os-mini/backup.key
OWNER=${SUDO_USER:-coreeye}
PY="$REPO/.venv-workstation/bin/python"
E() { python3 "$REPO/scripts/ops_env.py" "$@"; }
NEW_KEY=0; if [[ " $* " == *" --new-backup-key "* ]]; then NEW_KEY=1; fi
step() { echo; echo "== $*"; }
todo=()

step '1/8 Tidy up'
for stray in /etc/corei-os-mini/workstation.envecho /etc/corei-os-mini/workstation.env.tmp; do
  if [[ -e $stray ]]; then rm -f "$stray"; echo "Removed stray file $stray"; fi
done
if [[ -d /var/backups/corei && /var/backups/corei != "$(E get "$ENV" COREI_BACKUP_DIR)" ]] && rmdir /var/backups/corei 2>/dev/null; then
  echo 'Removed the empty folder /var/backups/corei'
fi
echo 'OK'

step '2/8 Backup folder'
BD=$(E get "$ENV" COREI_BACKUP_DIR)
if [[ -z $BD ]]; then BD=/var/backups/corei-os-mini; E set "$ENV" COREI_BACKUP_DIR "$BD"; fi
install -d -o "$OWNER" -g "$OWNER" -m 700 "$BD"
echo "COREI_BACKUP_DIR=$BD"

step '3/8 Backup key'
if [[ $NEW_KEY == 1 && -f $KEY ]]; then
  mv "$KEY" "$KEY.retired-$(date -u +%Y%m%dT%H%M%SZ)"
  echo 'The old key was renamed (kept, not deleted).'
fi
if [[ ! -f $KEY ]]; then
  "$PY" "$REPO/scripts/backup-crypt.py" new-key --owner "$OWNER" >/dev/null
  echo 'New backup key created. It is not shown here, so this output is safe to share.'
  todo+=('Backup key: run  sudo base64 /etc/corei-os-mini/backup.key  on its own and save the line in your password manager (never paste it anywhere else)')
else
  echo "Present: $KEY (mode $(stat -c %a "$KEY"), owner $(stat -c %U "$KEY"))"
fi
E unset "$ENV" COREI_BACKUP_KEY_FILE   # the default path is used

step '4/8 Dead-man check (healthchecks.io)'
URL=$(E get "$ENV" COREI_DEADMAN_URL)
if [[ -n $URL ]] && E deadman-ok "$URL" && curl -fsS -m 10 -o /dev/null "$URL"; then
  echo "OK: $URL answers"
else
  if [[ -n $URL ]]; then echo "The saved URL does not work ($URL)."; fi
  echo 'healthchecks.io › Add Check (period 5 min, grace 10 min) › copy the ping URL.'
  read -r -p 'Paste the ping URL (or press Enter to skip): ' URL || URL=''
  if [[ -n $URL ]] && E deadman-ok "$URL" && curl -fsS -m 10 -o /dev/null "$URL"; then
    E set "$ENV" COREI_DEADMAN_URL "$URL"; echo 'Saved and tested.'
  else
    E unset "$ENV" COREI_DEADMAN_URL; echo 'Skipped (no URL saved).'; todo+=('Dead-man: run this script again with a healthchecks.io ping URL')
  fi
fi

step '5/8 Off-site copy (rclone remote "offsite")'
if sudo -u "$OWNER" -H rclone listremotes 2>/dev/null | grep -qx 'offsite:' && sudo -u "$OWNER" -H rclone mkdir offsite:corei-backups 2>/dev/null; then
  E set "$ENV" COREI_OFFSITE_COMMAND 'rclone copy {file} offsite:corei-backups/'
  echo 'OK: remote offsite works; copies go to offsite:corei-backups/'
else
  E unset "$ENV" COREI_OFFSITE_COMMAND
  echo "No working remote named offsite for $OWNER."
  todo+=("Off-site: as $OWNER (no sudo) run: rclone config  →  n (new remote), name: offsite, pick your storage; then run this script again")
fi

step '6/8 Point-in-time recovery (COREI cluster only)'
bash "$REPO/scripts/enable-wal-archiving.sh" || todo+=('Point-in-time recovery: see the error above')

step '7/8 Apply, then run a backup, the off-site copy and a restore drill now'
systemctl restart corei-os-mini-workstation
systemctl start corei-os-mini-md-nightly.service || echo '(the nightly job reported an error; see the status table)'
python3 "$REPO/scripts/restore-rehearsal.py" || true

step '8/8 Status'
read -r PORT DB <<<"$(E pg "$ENV")"
sudo -u postgres psql -p "$PORT" -d "$DB" -X -q -P footer=off <<'SQL'
SELECT kind AS "backup", CASE WHEN ok THEN 'OK' ELSE 'FAILED' END AS result, to_char(finished_at AT TIME ZONE 'Asia/Kolkata', 'DD Mon HH24:MI') AS "when (IST)",
       left(coalesce(error, path, ''), 90) AS detail
FROM (SELECT DISTINCT ON (kind) * FROM md_backups ORDER BY kind, id DESC) b
UNION ALL
SELECT 'RESTORE DRILL', CASE WHEN ok THEN 'OK' ELSE 'FAILED' END, to_char(at AT TIME ZONE 'Asia/Kolkata', 'DD Mon HH24:MI'),
       format('RPO %s min, RTO %s s', backup_age_minutes, restore_seconds) || coalesce(' · ' || left(error, 60), '')
FROM (SELECT * FROM ops_restore_drills ORDER BY at DESC LIMIT 1) d
UNION ALL
SELECT 'POINT-IN-TIME', CASE WHEN current_setting('archive_mode') = 'on' AND coalesce(last_failed_time < last_archived_time OR last_failed_time IS NULL, true) THEN 'OK' ELSE 'CHECK' END,
       to_char(last_archived_time AT TIME ZONE 'Asia/Kolkata', 'DD Mon HH24:MI'), format('archive_mode %s, %s segments archived, %s failures', current_setting('archive_mode'), archived_count, failed_count)
FROM pg_stat_archiver;
SQL
if ((${#todo[@]})); then
  echo; echo 'Still to do:'; for t in "${todo[@]}"; do echo "  - $t"; done
else
  echo; echo 'All set. COREI › Health › Backups shows the same, every day.'
fi
