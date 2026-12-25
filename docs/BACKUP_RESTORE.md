# Backups and restore (release 1.14.0; recovery chain 1.46.0)

**One command (1.14.1):** `cd /home/coreeye/corei-os-mini && sudo bash scripts/setup-operations.sh` sets up and checks
everything below (key, dead-man URL, off-site copy, a backup, a restore drill) and prints one status table; run it
again any time. Your part: `rclone config` once (remote name `offsite`) and pasting a healthchecks.io URL when asked.

What protects the data, how to turn each part on, and how to get it back. Health › Backups shows the state of every
part: Database backup, Files backup, Off-site copy, Restore drill (dump), and from 1.46.0 the recovery chain: WAL
archiving, Recovery checks, Base backups, Point-in-time recovery, WAL archive folder, Restore-to-a-time drill, Expiry plan.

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
behind) and takes a base backup in `COREI_BACKUP_DIR/base/`.

Archiving alone is not recoverability. A restore to a chosen time needs three things together: a **verified base
backup**, **every archive file after it** (no gap, none damaged), and a **reader** that understands how the files are
stored. From 1.46.0 the recovery chain below keeps and proves all three.

### 3.1 The recovery chain (1.46.0)

One tool, `scripts/corei_recovery.py`, installed for PostgreSQL at `/usr/local/lib/corei-os-mini/corei_recovery.py`, and
one set-up script the owner runs, `scripts/recovery-setup.sh`. Settings: `/etc/corei-os-mini/recovery.conf`.
Evidence for the app: `COREI_BACKUP_DIR/recovery/status.json` (no secrets in it).

| Part | What it does | What it never does |
|---|---|---|
| Archive step (writer) | Copies each finished file under a temporary name, compresses it, reads it back and compares, flushes it to disk, then gives it its final name. The same file again: success. A different file under a stored name: refused, both kept. Too little room or the wrong cluster: refused, PostgreSQL keeps the file and tries again | Overwrite or remove a stored file |
| Reader | Returns a file from the plain or the compressed form (the archive holds both since the December 2026 outage). Missing: "not there" (PostgreSQL ends the replay normally). Damaged, cut short, or two forms that differ: stops the restore with the reason | Guess, or hand back a damaged file |
| Base backups | `pg_basebackup` into `base/<time>.incoming`, every file checked against the backup's own list, then renamed to `base/<time>` with a record (cluster, version, start and stop position, timeline, check result). A failed one becomes `<time>.failed` and never counts | Count a backup that was not checked |
| Expiry plan | Works out from the real chain what is kept, what could expire and what is held, with reasons and sizes | **Remove anything. In this release it is a report only** |
| Restore-to-a-time drill | Restores the newest verified base backup and replays the archive to a chosen time on a scratch cluster: own folder, own socket, no network port, archiving off, none of COREI's services. Records the moment reached, the time taken and row counts, then removes the scratch folder | Touch the live cluster, a broker, or send an alert from the copy |
| Watch (every 5 minutes) and inventory (daily, 19:30 UTC) | Disk bytes and inodes of every volume, the archiver, the archive folder, base backups, the plan. Writes the status file; pings the outside check when one is set | Depend on the database being up |

### 3.2 Turn it on — one step at a time, in this order

Each step prints what it did and names the next one. Nothing here restarts PostgreSQL. The platform update and the
change of the archive step are separate actions: step 3 is the only one that changes a PostgreSQL setting.

| # | Command (on the server, in `/home/coreeye/corei-os-mini`) | What it changes | Expect |
|---|---|---|---|
| 1 | `sudo bash scripts/recovery-setup.sh install` | Copies the tool, writes `recovery.conf` (kept if it exists), notes the cluster in the archive folder, starts the two timers | `Installed. PostgreSQL … was not changed.` and the open problems |
| 2 | `sudo bash scripts/recovery-setup.sh check-reader` | Nothing: reads the newest plain and the newest compressed file back to a temporary place | `plain: … OK` and `gz: … OK` |
| 3 | `sudo bash scripts/recovery-setup.sh switch-archive` | Saves the present archive step, sets the safe one, reloads, stores one file as proof. Puts the old step back by itself if the proof fails | `Switched: the safe archive step stored …` |
| 4 | `sudo bash scripts/recovery-setup.sh base` | Takes one verified base backup (needs room: the database size plus the kept-free margin) | `Base backup … COMPLETE · checked: FILES` |
| 5 | `sudo bash scripts/recovery-setup.sh drill` | Restores to 15 minutes ago on a scratch cluster and removes it (needs room for one copy of the database) | `Restore drill: OK · … reached …` |
| 6 | `sudo bash scripts/recovery-setup.sh status` | Nothing: prints the expiry plan and the open problems | `Expiry plan (report only, nothing is removed)` |

Go back: `sudo bash scripts/recovery-setup.sh rollback-archive` puts the saved archive step back. Files stored by
either step stay readable by the reader. Later, when you want base backups taken by the daily job:
`sudo bash scripts/recovery-setup.sh base-schedule on` (every `BASE_EVERY_DAYS`, only with room).

An alarm that works while PostgreSQL is down: make a second check at healthchecks.io (or any service that expects a
ping) and give its address once: `sudo bash scripts/recovery-setup.sh outside-check` (it asks for the address and does
not show it; `outside-check off` removes it). The watch pings it
every 5 minutes and pings `<address>/fail` with the reasons when the disk is at the critical level, PostgreSQL does not
answer, archiving fails or no verified base backup exists. The address is kept in `recovery.conf` only.

### 3.3 Settings (`/etc/corei-os-mini/recovery.conf`)

| Setting | Default | Meaning |
|---|---|---|
| `WINDOW_DAYS` | 7 | How far back a restore must be able to reach |
| `MIN_BACKUPS` | 2 | Verified base backups that must exist before anything could ever expire |
| `BASE_EVERY_DAYS` | 7 | A new base backup is due after this many days |
| `AUTO_BASE` | off | `on`: the daily job takes the due base backup by itself |
| `DISK_WARN_PCT` / `DISK_CRITICAL_PCT` | 80 / 90 | Disk (bytes or inodes) levels for a warning and a critical alert |
| `MIN_FREE_GB` | 5 | Room always kept free; below it the volume is critical and base backups and drills wait |
| `DRILL_DIR` | `COREI_BACKUP_DIR/drill` | Where the scratch cluster of a drill is built (another volume is fine) |

In the app (Controls › Policies): `md_backup_late_hours` (26), `md_backup_min_free_gb` (5), `ops_alert_repeat_hours` (24).

### 3.4 A real restore to a chosen time

A real restore is a planned action for the owner and the developer together, never a routine one. The rules:
the present data folder is **kept** (renamed by the cluster tools, not deleted) until the restored database is
accepted; the restore goes into a **new** folder; the application services stay stopped until row counts and the last
orders are checked; live trading stays off. The drill in step 5 is this same procedure on a scratch cluster — run it
first, with the time you want, and read its row counts: `sudo bash scripts/recovery-setup.sh drill 2026-12-20T17:45:00+00:00`.
The reader for `restore_command` is
`python3 -I /usr/local/lib/corei-os-mini/corei_recovery.py restore %f %p --dir <COREI_BACKUP_DIR>/wal`
(a plain `cp` cannot read the compressed files).

### 3.5 Off-site

The off-site copy (section 2) carries the nightly dump only. Base backups and the archive are on this server. Sending
them off-site as well (with an encrypted remote, e.g. rclone crypt) is the owner's decision; it is not switched on by
any script here.

## 4. Restore drill of the dump (monthly)

```
cd /home/coreeye/corei-os-mini && bash scripts/restore-rehearsal.sh
```
Restores the newest dump into a scratch database, compares the key tables with the live one, drops the scratch copy
and records the result: backup age (RPO) and restore time (RTO). Health warns when the last good drill is older than
35 days. This drill proves the nightly dump can be loaded. The restore to a chosen time has its own drill (section 3.2,
step 5) and its own Health row.

## 5. Monitoring

- `COREI_DEADMAN_URL=https://hc-ping.com/<uuid>` (or any check that expects a ping): COREI pings every 5 minutes
  and pings `<url>/fail` when its alert cycle fails. If the server, the service or the network stops, the pings stop
  and the outside service alarms you.
- A CRITICAL alert that could not be delivered on its channel is sent once to every active channel (escalation).
- 1.46.0: operating problems — disk at the warning or critical level, archiving failing, no verified base backup, a
  gap or a damaged file in the archive, a late database backup, a failed nightly step, a silent host check — are told
  **once** when they start, at once when they get worse, again after `ops_alert_repeat_hours`, and once when they are
  over ("Recovered: …"). They go to the channels and people subscribed to **Data integrity**. A feature that is not set
  up is shown as "not set up" and raises no alarm.
- 1.46.0: every nightly step stores its own result (Health › Nightly job). A failed step fails the run:
  `systemctl status corei-os-mini-md-nightly` shows it and `systemctl --failed` lists it.
- 1.46.0: when the last good database backup is older than `md_backup_late_hours`, one catch-up backup is tried by
  itself (hourly look; one at a time; deferred with a reason when the backup volume has no room; a failed try waits
  6 hours).

## 6. Retention and load

- Policy `ops_retention_days` (default 180): operational noise older than this is removed nightly (market-data
  events, delivered alerts, API usage, webhook deliveries, latency checks, data-quality minutes). Orders, fills,
  positions, risk decisions, reconciliation evidence and the audit log are never removed. Prices are already kept in
  daily partitions, archived to Parquet and dropped after they are verified.
- Measure this server: `python3 scripts/load-test.py --ticks 200000 --symbols 20` (writes through the collector's
  path, times the reads, removes everything it wrote).
