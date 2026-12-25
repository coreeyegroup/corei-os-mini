---
id: page-infrastructure
title: System
group: Pages
view: Infrastructure
audience: platform
order: 33
code: [ui/src/Infrastructure.tsx, backend/src/corei_os_mini/infra.py, backend/src/corei_os_mini/responsiveness.py, backend/src/corei_os_mini/recovery.py]
updated: 1.46.0
summary: The server, database and history: health, responsiveness, background jobs, documentation, tables, SQL, edits.
---
# System

> The server, database and history: health, responsiveness, background jobs, documentation, tables, SQL, edits.

## At a glance {#glance}

System answers **"is the server healthy and fast, and what is in the database?"** It is for the platform team.

- **Left bar:** System · open it: [System](app:Infrastructure)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

The platform team only.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Health {#health}
Database, services, host, clock, network and broker tools; backups and the recovery chain; every nightly step.

**Backups** (1.46.0) keeps these apart, because each can be fine while another is not:

| Row | What it tells you | Not the same as |
|---|---|---|
| Database backup, Files backup | The nightly dump and the copy of the history files: age and place | A restore to a chosen time |
| Off-site copy | The newest dump, encrypted, sent off the server | Base backups or the archive (they stay on the server) |
| Restore drill | "Dump restore": the nightly dump was loaded into a scratch database and compared | A restore to a chosen time |
| WAL archiving | The database is handing its finished log files to the archive, and when it last did | Being able to restore |
| Recovery checks | The 5-minute host check is running, when the archive was last walked, and whether an outside check is set | — |
| Base backups | How many **verified** base backups exist, the newest and oldest, their size; failed ones are kept and named | A backup that was merely started |
| Point-in-time recovery | The window a restore can reach **now**: from the oldest verified base backup with an unbroken archive after it, to the last stored file. FAIL when no restore is possible | "Archiving is on" |
| WAL archive folder | Size, files (compressed and plain), growth per day, days until the volume is full, damaged, conflicting or missing files | — |
| Restore-to-a-time drill | The latest attempt and the last good one, side by side: backup used, moment reached, seconds taken | The dump restore drill |
| Expiry plan | What could be removed and what blocks it. **A report: nothing is removed** | Deletion (it is off) |

**Host** shows each volume once with free space, percent used and inodes, and the levels that raise a warning and a
critical alert (80 % and 90 % unless changed on the server).

**Nightly job** shows the last run and one row per step: done, FAILED with the reason, not set up, or skipped.

### Tables {#tables}
One database console: a spreadsheet of rows, and an editor for rows, columns and tables (in Production, structure changes become a checked migration file).

### History {#history}
Archived market data (Parquet files with fingerprints), read-only with DuckDB.

### SQL console {#sql}
Read-only queries: one statement, 5-second limit.

### Database {#database}
Server facts and live sessions.

### Edit log {#edits}
Every row changed from this console, before and after. Cannot be edited.

## Workflows {#workflows}

### Read Health {#health-steps}
1. Open **System › Health**. Groups: Database, Services, Responsiveness, Background jobs, Documentation, Market data, Backups, Nightly job, Host, Broker tools.
2. Anything **WARN** or **FAIL** says why. Responsiveness lists the slowest requests; Background jobs shows where each job runs.
3. See the [Operations runbook](manual:operations-runbook#slow) for slow pages.

### Can the database be restored to a chosen time? {#recovery-steps}
1. Open **System › Health** and find the group **Backups**.
2. Read **Point-in-time recovery**. **OK** names the window a restore can reach. **WARN** says what is missing (the window is shorter than agreed, the report is old, or the checks are not installed). **FAIL** means a restore to a chosen time is not possible now, and why.
3. Read **Restore-to-a-time drill**: it must show a good drill inside the last 35 days. A failed latest attempt is shown with its reason beside the last good one.
4. Read **Base backups** and **WAL archive folder** for the cause. The fix for each is in the [Operations runbook](manual:operations-runbook#recovery).

```flow
title: What a restore to a chosen time needs
Verified base backup|every file checked -> Every archive file after it|no gap, none damaged -> Reader|plain and compressed -> Restore drill|proved on a scratch cluster -> Point-in-time recovery OK
```

### A nightly step failed {#nightly-steps}
1. **System › Health › Nightly job** names the step and the reason. The same reason arrives once as a **Data integrity** alert, and "Recovered" when the next run passes.
2. "not set up" is not a failure (for example the off-site copy before it is configured).
3. A late database backup is retried by itself once an hour (one at a time, only with room on the disk). To run one now: **Market data › Archive › Run backup now**.

## How it works {#how}

- Every API request is timed in memory; requests over 1 s are logged as "Slow request".
- Health reads services, database waits and leases at the moment you open it.
- The recovery rows are read from a small status file the server writes every 5 minutes (`scripts/corei_recovery.py`), so they are also correct when the figures cannot come from the database. A report older than 20 minutes is marked as old.
- Every nightly step stores its own result; a failed step makes the whole run end as failed.
- A problem is told once when it starts, at once when it gets worse, again after `ops_alert_repeat_hours` (Controls › Policies), and once when it is over.

## Related {#related}

- [operations-runbook](manual:operations-runbook)
- [maintaining-the-manual](manual:maintaining-the-manual)
