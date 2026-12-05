# Backups and restore (release 1.14.0)

**One command (1.14.1):** `cd /home/coreeye/corei-os-mini && sudo bash scripts/setup-operations.sh` sets up and checks
everything below (key, dead-man URL, off-site copy, a backup, a restore drill) and prints one status table; run it
again any time. Your part: `rclone config` once (remote name `offsite`) and pasting a healthchecks.io URL when asked.

What protects the data, how to turn each part on, and how to get it back. Health › Backups shows the state of every
part: Database backup, Files backup, Off-site copy, Restore drill, Point-in-time recovery.

## 1. Nightly backup (on this server)

`COREI_BACKUP_DIR=/path/on/another/disk` in `/etc/corei-os-mini/workstation.env`, then redeploy. The nightly job
writes `db/corei-<time>.dump` (pg_dump, custom format) and copies the archive and journal files. `md_backup_keep`
(Policies) sets how many dumps are kept.

## 2. Encrypted off-site copy

1. Make the backup key once (separate from the credential key), and store a copy of it **off this server**:
   ```
   cd /home/coreeye/corei-os-mini && sudo python3 scripts/backup-crypt.py new-key --owner coreeye   # runs with the platform's own Python
   ```
2. Choose where copies go and set the command (no shell; `{file}` is the encrypted file):
   ```
   COREI_OFFSITE_COMMAND=rclone copy {file} remote:corei-backups/
   ```
   Any tool works: `scp {file} backup@host:/backups/`, `aws s3 cp {file} s3://bucket/corei/`.
3. Redeploy. Each night the newest dump is encrypted (AES-256-GCM, in authenticated chunks) and handed to the
   command; only the encrypted file leaves the server. A failure is a CRITICAL alert and shows in Health.

Restore an off-site copy: download it, then
```
python3 scripts/backup-crypt.py decrypt corei-<time>.dump.enc corei-<time>.dump --key-file /path/to/backup.key
```
A wrong key, a changed file or a cut-off download is refused, and no partial file is left.

## 3. Point-in-time recovery (WAL archiving)

The nightly dump alone can lose up to a day. `setup-operations.sh` turns WAL archiving on for you (1.14.2: on COREI's own
cluster, found from COREI_DATABASE_URL's port; it also undoes the 1.14.0 script's change to another cluster). By hand:
```
cd /home/coreeye/corei-os-mini && sudo bash scripts/enable-wal-archiving.sh
```
It restarts PostgreSQL (seconds), archives every finished WAL segment to `COREI_BACKUP_DIR/wal` (at most 5 minutes
behind) and takes a base backup in `COREI_BACKUP_DIR/base/`. Include `wal` and `base` in the off-site copy with an
encrypted remote (e.g. rclone crypt).

## 4. Restore drill (monthly)

```
cd /home/coreeye/corei-os-mini && bash scripts/restore-rehearsal.sh
```
Restores the newest dump into a scratch database, compares the key tables with the live one, drops the scratch copy
and records the result: backup age (RPO) and restore time (RTO). Health warns when the last good drill is older than
35 days.

## 5. Monitoring

- `COREI_DEADMAN_URL=https://hc-ping.com/<uuid>` (or any check that expects a ping): COREI pings every 5 minutes
  and pings `<url>/fail` when its alert cycle fails. If the server, the service or the network stops, the pings stop
  and the outside service alarms you.
- A CRITICAL alert that could not be delivered on its channel is sent once to every active channel (escalation).

## 6. Retention and load

- Policy `ops_retention_days` (default 180): operational noise older than this is removed nightly (market-data
  events, delivered alerts, API usage, webhook deliveries, latency checks, data-quality minutes). Orders, fills,
  positions, risk decisions, reconciliation evidence and the audit log are never removed. Prices are already kept in
  daily partitions, archived to Parquet and dropped after they are verified.
- Measure this server: `python3 scripts/load-test.py --ticks 200000 --symbols 20` (writes through the collector's
  path, times the reads, removes everything it wrote).
