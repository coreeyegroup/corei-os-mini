---
id: operations-runbook
title: Operations runbook (server)
group: Guides
audience: platform
order: 20
code: [scripts/deploy-workstation.sh, scripts/deploy-workstation.py, deploy/workstation.Caddyfile, backend/src/corei_os_mini/infra.py, docs/UPDATER.md, docs/BACKUP_RESTORE.md]
updated: 1.45.0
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
`df -h /` — keep at least 15 % free. Safe places to look: old journal logs (`sudo journalctl --vacuum-time=14d`), old
backups beyond the retention you need in `/var/backups/corei-os-mini`, the npm and pip caches. The archive of market data
is kept by Market data › Archive.

## Backups and restore {#backups}
- Nightly at 02:30 IST, with the market-data archive. Files in `/var/backups/corei-os-mini`.
- Check the last backup in [Market data › Archive](app:Market%20data/archive) and Infrastructure › Health.
- Restore: follow `docs/BACKUP_RESTORE.md` step by step on a copy first.

## Sign-in and notifications {#signin}
- The COREI Telegram bot and the e-mail service: [Access › Notifications](app:Access/platform-notify) (platform).
- Two-factor floor, developer logins, recovery: [Access › Sign-in security](app:Access/platform-signin).
- Never type a person's password for them; they sign in themselves.

## When something breaks {#incidents}

| Symptom | First check | Then |
|---|---|---|
| Site does not open | `systemctl is-active caddy cloudflared corei-os-mini-workstation` | `sudo systemctl restart corei-os-mini-workstation` |
| Blank page "Loading…" | Signed out? (top right says Sign in) | Sign in |
| No new prices | Market data › Table ages; collector service | `sudo systemctl restart corei-os-mini-collector` |
| Orders stuck in Unknown | Execution › Unknown | The broker is asked by tag; decide there. Never resend |
| One new screen says "Not found" while the rest work | Is its `/api/…` path in the `@operational` list of the Caddyfile? | Deploy the latest release; the script installs the matching Caddyfile |
| Disk almost full | `df -h /` | See Free disk space |
