---
id: page-market-data
title: Market data
group: Pages
view: Market data
audience: everyone
order: 10
code: [ui/src/MarketData.tsx, backend/src/corei_os_mini/md/]
updated: 1.50.0
summary: Stage 1: collect prices and bars from every broker account, check their quality, fill history, keep archives.
---
# Market data

> Stage 1: collect prices and bars from every broker account, check their quality, fill history, keep archives.

## At a glance {#glance}

Market data answers **"what is the market doing, from which source, and can we trust it?"** Every later stage reads the bars stored here.

```flow
Broker account|MT5, Upstox, … -> Collector|ticks, quality -> Bars|M1 … D1, on the market clock -> Quality checks|gaps, frozen, spikes -> Archive|files with fingerprints
```

- **Left bar:** Market data · open it: [Market data](app:Market%20data)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone sees prices. **Collection plans**, **Backfill** and **Gaps** are advanced screens (firms and advanced users); **Archive** is for the platform team.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Dashboard {#dashboard}
Stage 1 · collect and watch: workspaces › sources › instruments. Add instruments per source, pause, backfill, details. Comparing and charting across sources is Stage 2 · Market intelligence.

### Table {#live}
Latest price per account and symbol, its age and quality, and each collector.

### Collection plans {#plans}
What is collected, from which account, when, and how long it is kept.

### Backfill {#backfill}
Fetch bars from the broker’s history. Live bars are never overwritten.

### Quality {#quality}
Latency, gaps, frozen prices, spreads, spikes and deviation from other sources — compare brokers.

### Gaps & collector {#gaps}
Nightly scan: minutes the market was open with no stored bar, and their backfill. Which collector holds the lease.

### Events {#events}
Outages, gaps, feed switches, backfills, archive, fingerprint checks, backups and disk.

- The **Kind** filter lists every kind the collector writes, including `CLOCK_UNSURE` (a broker clock measured from old prices was not trusted; the clock in use was kept), `FEED_FROZEN`, `FEED_DISPUTE`, `GAP_SCAN` and `LEASE`.
- **An event or row the database refuses never stops the prices beside it.** A refused event is recorded as an `ERROR` event that names the refused kind, its details and the reason. Other refused rows are set aside into `<market-data folder>/rejected/<date>-<part>.jsonl`, counted, and reported as one Critical `ERROR` event per part every five minutes ("… row(s) could not be saved and were set aside; everything else was saved"). Prices are never copied there: the journal has them.
- **When the database cannot be reached**, the collector tries again after 2, 4, 8 … up to 60 seconds and keeps what waits (prices up to 500,000, quality rows up to 50,000, events up to 5,000; the oldest beyond that are dropped and counted in the next `BACKLOG` event). Journals are still written every second.

### Calculations & formulas {#formulas}
How bars, latency, the feed quality score, spikes and deviation are calculated.

### Controls {#controls}
Pause collection for everything or one account. Separate from order sending.

### Archive {#archive}
History files with fingerprints, and backups. Query history under Infrastructure › History.

- **Run backup now** starts one database and files backup. Only one runs at a time: while the nightly job or a catch-up backup is running, a second one is not started and the screen says so.
- A backup is **deferred** (shown as failed with the reason "Deferred: …") when the backup volume has too little room for the dump plus the room kept free (`md_backup_min_free_gb`, Controls › Policies). Nothing is written.
- When the last good database backup is older than `md_backup_late_hours` (26), one catch-up backup is tried by itself, hourly, and you get one **Data integrity** alert.
- Whether the database can be restored to a chosen time is shown in [System › Health](manual:page-infrastructure#recovery-steps), not here.

## Workflows {#workflows}

### Collect a new instrument {#collect}
1. Open **Market data › Collection plans**.
2. Click **New collection plan**, choose the account (source) and the instrument, the schedule and how long to keep it.
3. Save. Prices appear in **Table** within a minute.

### Load history (backfill) {#load-history}
1. Open **Market data › Backfill**.
2. Choose the account, instrument, timeframes and the date range.
3. Click **Backfill**. Live bars are never overwritten; existing bars are kept.
4. Check the result on the job row (bars written, errors).

:::tip
For formula research you need at least 1,000 bars per timeframe. Indian instruments: H1, H4, M15 from 2022-01-01 and D1 from
2000-01-01. FX: as far back as the broker allows.
:::

### Pause collection {#pause}
1. Open **Market data › Controls**.
2. Pause everything or one account. This is separate from order sending.

## Settings and configuration {#settings-config}

| Setting | Where | Means |
|---|---|---|
| Schedule | Collection plans | Always, or market hours only |
| Keep for | Collection plans | How long bars are kept before the archive |
| Date range, timeframes | Backfill | What history to fetch |

## How it works {#how}

- Bars are built on the **market clock** (the exchange's grid); off-grid bars are dropped so research is not misled.
- A **lease** makes sure one collector writes at a time. **Gaps & collector** shows which one holds it.
- The nightly job (02:30 IST) scans gaps, backfills them and archives older bars to files with fingerprints.
:::platform
Code: `md/` (collector, lease, gaps, archive), API `md_api.py`, tables `md_bars`, `md_plans`, `md_leases`. Service
`corei-os-mini-collector`.
:::

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| Prices are old | Broker disconnected or collector stopped | Check **Events**; Monitor; the account's connection in Setup |
| Backfill error UDAPI1148 (Upstox) | The date window was too long for that timeframe | Split into shorter ranges (fixed in 1.40.4) |
| Gaps every night | The market was closed (holiday) or the source missed bars | Check **Gaps & collector**; holidays are in Setup › Reference data |

## Related {#related}

- [page-intelligence](manual:page-intelligence)
- [formula-to-live](manual:formula-to-live)

### Resume plans after a disk pause (1.50.0) {#disk-paused}
When the disk reaches the pause level (92 % by default), the disk guard pauses every **research** and **monitoring** plan. Trading feeds keep running. A paused plan collects nothing until a person resumes it.

1. Free disk space first (Infrastructure › Health shows the folders and sizes).
2. Open **Market data › Collection plans**. The line **Paused by the disk guard** lists the paused plans, how full the disk is now, and the pause level.
3. While the disk is at or above the pause level, **Resume all** is greyed out and the line says why: the guard would pause the plans again at once.
4. After freeing space press **Check again**. When the disk is below the level, press **Resume all N →** and type a reason.
5. Result: the listed plans are **active** again, each with an audit entry; **Market data › Events** shows one `DISK` event with the plans, the person and the reason.
6. A plan that a person paused, changed or archived in the meantime is not touched. Nothing resumes by itself.

To resume only one plan, open it and use **Start collecting…** as before.
