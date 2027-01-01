---
id: operations-runbook
title: Operations runbook (server)
group: Guides
audience: platform
order: 20
code: [scripts/deploy-workstation.sh, scripts/deploy-workstation.py, deploy/workstation.Caddyfile, backend/src/corei_os_mini/infra.py, docs/UPDATER.md, docs/BACKUP_RESTORE.md, scripts/recovery-setup.sh, scripts/corei_recovery.py]
updated: 1.50.0
summary: How the server is laid out, how to update it, check it, speed it up, back it up and recover — command by command.
---
# Operations runbook (server)

> For the platform team. Every command here is run on the server as **coreeye** unless it says `sudo`.
> Run `sudo -v` once first so later commands do not stop for the password. Paste one block at a time.

## How the server is laid out {#layout}

```flow
title: One server
Cloudflare|DNS, TLS -> cloudflared|tunnel -> Caddy|:443, serves ui/dist, proxies /api -> API|corei-os-mini-workstation, 127.0.0.1:18786
API -> PostgreSQL 18|127.0.0.1:5433, database corei_os_mini
Collector|corei-os-mini-collector -> PostgreSQL 18
Intelligence|corei-os-mini-intel -> PostgreSQL 18
Risk monitor|corei-os-mini-risk -> PostgreSQL 18
```

| Thing | Where |
|---|---|
| Code (a git checkout) | `/home/coreeye/corei-os-mini` |
| Settings and secrets (root only) | `/etc/corei-os-mini/workstation.env` |
| Backups | `/var/backups/corei-os-mini` |
| Web server config | `/etc/caddy/Caddyfile` (a backup is made on every deploy) |
| API port | `127.0.0.1:18786` (not 8080 — that is another application) |

## Update to the latest release {#update}

:::steps
1. Go to the code and check nothing was changed by hand:
   `cd /home/coreeye/corei-os-mini; git status --short` — it should print nothing.
2. Fetch and move to the latest main:
   `git fetch origin && git checkout main && git merge --ff-only origin/main`
3. Check the version: `cat VERSION`
4. Deploy (installs, builds the screens, migrates the database, restarts services):
   `bash scripts/deploy-workstation.sh`
5. Check the services:
   `systemctl is-active corei-os-mini-workstation corei-os-mini-intel corei-os-mini-risk caddy` — `active` for each.
6. Open the site and check **Infrastructure › Health**.
:::

:::warn
Never fix code on the server by hand: it makes the next update fail or differ from the tested release. Every change goes
through the repository (build → merge → push), then this update.
:::

## Server switches {#switches}
Set in `/etc/corei-os-mini/workstation.env`, then redeploy (`bash scripts/deploy-workstation.sh`).

| Switch | What it does | Recommended |
|---|---|---|
| `COREI_INTEL_SERVICE=on` | Runs the intelligence engine as its own service (keeps the API fast) | on |
| `COREI_RISK_SERVICE=on` | Runs the risk monitor as its own service | on |

Set one safely (example):
```
sudo bash -c 'f=/etc/corei-os-mini/workstation.env; k=COREI_INTEL_SERVICE; if grep -q "^$k=" $f; then sed -i "s/^$k=.*/$k=on/" $f; else echo "$k=on" >> $f; fi; grep "^$k=" $f'
```

All switches the code reads are listed in [Reference · Default settings](manual:ref-settings) (values are never shown).

## Check health {#health}
- **Screen:** [Infrastructure › Health](app:Infrastructure/health) — database, services, responsiveness (request times,
  slowest requests, API CPU, database waits), background jobs (where each runs), documentation, host, broker tools.
- **Services:** `systemctl is-active corei-os-mini-workstation corei-os-mini-collector corei-os-mini-intel corei-os-mini-risk caddy postgresql cloudflared`
- **Errors in the last 15 minutes:**
  `sudo journalctl -u corei-os-mini-workstation --since "15 min ago" --no-pager | grep -iE "error|traceback" | tail -30`
- **Slow requests by name:**
  `sudo journalctl -u corei-os-mini-workstation --since "10 min ago" --no-pager | grep "Slow request" | tail -20`

## Pages are slow {#slow}

```flow
title: Finding the cause
Health › Responsiveness -> Slowest requests|one path slow? fix that endpoint -> API process CPU|above 80 %? move jobs out -> Database waits|waiting on a lock? find the query
```

1. Open **Infrastructure › Health › Responsiveness**.
2. If **API process CPU** is above 80 %, switch on `COREI_INTEL_SERVICE` and `COREI_RISK_SERVICE` (above) and redeploy.
3. If **Database waits** shows waiting locks or long idle transactions, run:
```
sudo bash -c 'set -a; . /etc/corei-os-mini/workstation.env; psql "$COREI_DATABASE_URL" -c "SELECT pid, state, wait_event_type, now()-query_start AS age, left(query,100) FROM pg_stat_activity WHERE datname=current_database() AND state<>'"'"'idle'"'"' ORDER BY age DESC LIMIT 10;"'
```
4. Send the output to the developers with the slowest request names.

## Database: read safely {#database}
Run any read-only query this way (the password stays in the root-only file):
```
sudo bash -c 'set -a; . /etc/corei-os-mini/workstation.env; psql "$COREI_DATABASE_URL" -c "SELECT version();"'
```

:::warn
Never delete files in PostgreSQL's `pg_wal` folder by hand. Never `DELETE` or `UPDATE` rows by hand: use the screens
(they audit) or ask the developers for a migration.
:::

## Free disk space {#disk}
`df -h /` and `df -i /` (inodes). Health › Host shows the same, with the levels that alert (80 % warning, 90 % critical).
Safe places to look: old journal logs (`sudo journalctl --vacuum-time=14d`), the npm and pip caches. The archive of
market data is kept by Market data › Archive.

:::warn
Never remove files from `/var/backups/corei-os-mini/wal` or `/var/backups/corei-os-mini/base` by hand. One missing file
breaks every restore after it. What could go is worked out for you: `sudo bash scripts/recovery-setup.sh status`
prints the expiry plan (a report; removal is a separate, later decision).
:::

## Backups and restore {#backups}
- Nightly at 02:30 IST, with the market-data archive. Files in `/var/backups/corei-os-mini`.
- Check the last backup in [Market data › Archive](app:Market%20data/archive) and Infrastructure › Health.
- A failed nightly step: `systemctl status corei-os-mini-md-nightly` shows the run as failed; Health › Nightly job names the step.
- Restore: follow `docs/BACKUP_RESTORE.md` step by step on a copy first.

## Recovery chain: restore to a chosen time {#recovery}

```flow
title: After the platform update, one step at a time
install|tool, settings, timers -> check-reader|old and new files read back -> switch-archive|the only PostgreSQL change, no restart -> base|one verified base backup -> drill|restore on a scratch cluster -> status|expiry plan, report only
```

Run each line alone, in `/home/coreeye/corei-os-mini`, and read what it prints before the next. None restarts PostgreSQL.

| # | Command | Expect | If not |
|---|---|---|---|
| 1 | `sudo bash scripts/recovery-setup.sh install` | `Installed. PostgreSQL … was not changed.` | It says what is missing (archive folder, backup folder) |
| 2 | `sudo bash scripts/recovery-setup.sh check-reader` | `plain: … OK` and `gz: … OK` | Stop here and send the line that failed |
| 3 | `sudo bash scripts/recovery-setup.sh switch-archive` | `Switched: the safe archive step stored …` | It puts the old step back by itself and says so |
| 4 | `sudo bash scripts/recovery-setup.sh base` | `Base backup … COMPLETE · checked: FILES` | "Deferred": not enough room; nothing was written |
| 5 | `sudo bash scripts/recovery-setup.sh drill` | `Restore drill: OK · … reached …` | The reason is printed and kept in Health. "the archive ended before the chosen time" on a healthy archive usually means the database was quiet: a restore reaches a time only once a later change is in the archive. Run it again 15 minutes later, with no time given |
| 6 | `sudo bash scripts/recovery-setup.sh status` | `Expiry plan (report only, nothing is removed)` | — |

- First run on the server (25 Dec 2026, PostgreSQL 18.7): all six steps passed; new archive files are about 1.2 MB instead of 16 MB.
- Go back to the earlier archive step: `sudo bash scripts/recovery-setup.sh rollback-archive`.
- Let the daily job take base backups when due: `sudo bash scripts/recovery-setup.sh base-schedule on`.
- An alarm while PostgreSQL is down: `sudo bash scripts/recovery-setup.sh outside-check` (asks for a ping address).
- Settings: `/etc/corei-os-mini/recovery.conf` (window, number of backups, disk levels). Details: `docs/BACKUP_RESTORE.md` section 3.

## Sign-in and notifications {#signin}
- The COREI Telegram bot and the e-mail service: [Access › Notifications](app:Access/platform-notify) (platform).
- Two-factor floor, developer logins, recovery: [Access › Sign-in security](app:Access/platform-signin).
- Never type a person's password for them; they sign in themselves.

## When something breaks {#incidents}

**The collector says "The database refused … row(s); set aside"** (log) or Market data › Events shows a Critical `ERROR` "could not be saved and were set aside". Prices are being saved; only the named rows were not. The rows are in `<market-data folder>/rejected/`. Report the event's **reason** text: it names the rule the row broke, and the fix is a release. Do not delete the file before that.

**The collector says "Database write failed (N in a row); next try in … s"**. The database cannot be reached or is restarting. Nothing is lost: prices stay in the journal and the collector retries by itself with pauses up to one minute. Check `pg_lsclusters` and free disk space (`df -h /`).

**What happened on 27–28 Dec 2026 (fixed in 1.47.1).** One event of a kind the database did not allow made the collector rewrite its whole waiting backlog once a second. About 22 GB went into the recovery archive in 3.5 hours, the disk filled and the database stopped for 62 minutes. Since 1.47.1 a refused row is set aside instead, a fixture compares the database's list of event kinds with the code, and no error can end the collector's writer.

| Symptom | First check | Then |
|---|---|---|
| Alert "volume … is 80 % full" or more | Health › Host and Backups › WAL archive folder (growth, days until full) | `sudo bash scripts/recovery-setup.sh status`; never remove archive or backup files by hand |
| "Database unreachable" and the disk is full | `df -h /` | Do not touch `pg_wal`. Free space from the safe places in [Free disk space](manual:operations-runbook#disk), then PostgreSQL starts again by itself or with `sudo systemctl start postgresql` |
| Alert "Archiving is failing" | Health › Backups › WAL archiving | `sudo bash scripts/recovery-setup.sh status` names the file and the reason (no room, a conflicting file) |
| Alert "Nightly step … failed" | Health › Nightly job | Fix the named cause; the next run reports "Recovered" |
| Site does not open | `systemctl is-active caddy cloudflared corei-os-mini-workstation` | `sudo systemctl restart corei-os-mini-workstation` |
| Site does not open after a server restart and `caddy` is `failed` | `sudo journalctl -u caddy -b --no-pager -q \| tail -5`: "bind: address already in use" means another program took port 443 first (seen on 31 Dec 2026: Tailscale Serve). `sudo ss -ltnp \| grep ':443 '` names it | Stop that program, `sudo systemctl start caddy`, start the program again. Then move it off port 443 so the race cannot repeat |
| Blank page "Loading…" | Signed out? (top right says Sign in) | Sign in |
| No new prices | Market data › Table ages; collector service | `sudo systemctl restart corei-os-mini-collector` |
| Orders stuck in Unknown | Execution › Unknown | The broker is asked by tag; decide there. Never resend |
| Nifty, Bank Nifty or other research symbols stopped collecting | Market data › Collection plans: the line **Paused by the disk guard** | Free space until the disk is below the pause level (92 %), press **Check again**, then **Resume all** with a reason (1.50.0) |
| One new screen says "Not found" while the rest work | Is its `/api/…` path in the `@operational` list of the Caddyfile? | Deploy the latest release; the script installs the matching Caddyfile |
| Disk almost full | `df -h /` | See Free disk space |
