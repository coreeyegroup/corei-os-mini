#!/usr/bin/env bash
# Restore rehearsal (0.75.0): restore the newest backup into a scratch database, compare key tables with the live
# database, record the backup age (RPO) and restore time (RTO) in COREI_BACKUP_DIR/restore-rehearsals.jsonl, drop the
# scratch copy. Never writes to the live database. Usage: bash scripts/restore-rehearsal.sh [--dump FILE] [--keep]
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $(id -u) == 0 ]]; then
  echo 'Run as your normal repository user; sudo is requested to read the workstation settings and run PostgreSQL tools.' >&2
  exit 1
fi
sudo python3 scripts/restore-rehearsal.py "$@"
