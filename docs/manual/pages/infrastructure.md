---
id: page-infrastructure
title: System
group: Pages
view: Infrastructure
audience: platform
order: 33
code: [ui/src/Infrastructure.tsx, backend/src/corei_os_mini/infra.py, backend/src/corei_os_mini/responsiveness.py]
updated: 1.44.0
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
Database, services, host, clock, network and broker tools.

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
1. Open **System › Health**. Groups: Database, Services, Responsiveness, Background jobs, Documentation, Host, Broker tools.
2. Anything **WARN** or **FAIL** says why. Responsiveness lists the slowest requests; Background jobs shows where each job runs.
3. See the [Operations runbook](manual:operations-runbook#slow) for slow pages.

## How it works {#how}

- Every API request is timed in memory; requests over 1 s are logged as "Slow request".
- Health reads services, database waits and leases at the moment you open it.

## Related {#related}

- [operations-runbook](manual:operations-runbook)
- [maintaining-the-manual](manual:maintaining-the-manual)
