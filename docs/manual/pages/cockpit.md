---
id: page-cockpit
title: Signal cockpit
group: Pages
view: Cockpit
audience: everyone
order: 14
code: [ui/src/Cockpit.tsx, backend/src/corei_os_mini/cockpit_api.py, backend/src/corei_os_mini/trading/truth.py]
updated: 1.44.0
summary: Every proven formula on one instrument, the Combination Brain, the trade plan, watches and decisions.
---
# Signal cockpit

> Every proven formula on one instrument, the Combination Brain, the trade plan, watches and decisions.

## At a glance {#glance}

The Signal cockpit answers **"on this instrument, right now: take it or skip it, and with what plan?"** It combines the proven formulas into one decision with entry, stop, targets and expected R.

```flow
Proven formulas|Validated, Production -> Combination Brain|weights, agreement, probability -> Plan|entry, stop, targets, expected R -> Decision|TAKE or SKIP -> Order|paper, demo or live
```

- **Left bar:** Cockpit · open it: [Signal cockpit](app:Cockpit)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Traders and risk approvers. Approving decisions needs the trading role; real-money accounts need order sending on and approvals.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Instrument cockpit {#instrument}
Every formula on one instrument: strength, measured probability, the Brain, the plan and the chart

### Decisions {#decisions}
Plans held for approval, placed, rejected, expired

### Research factory {#research}
Runs and every formula × instrument × timeframe with its status

### Watches {#watches}
Which instruments are decided on every bar, and Show / Ask / Auto

### Research settings {#settings}
Barriers, costs, validation bars, the Brain and the plan

### Evidence grades {#grades}
A institutional or peer-reviewed · B practitioner · C unproven

## Workflows {#workflows}

### Put an instrument on a watch {#watch-steps}
1. Open **Watches**, click **Add watch**.
2. Choose instrument, timeframe, side (bid/ask), account (paper first) and risk per trade (for example 0.5 %).
3. Choose the mode: **Show (alert only)**, **Ask (approve each)** or **Auto (place)**. Click **Save watch**.

### Approve a decision (Ask mode) {#approve}
1. A new decision appears in **Decisions** (and as a notification).
2. Read the plan: entry, stop, targets, expected R, the formulas that agree.
3. Click **Approve** to place it, or let it expire.

## How it works {#how}

- On each new closed bar of a watched instrument the cockpit evaluates proven formulas once, combines them (the
  **Brain**: correlated formulas grouped, weights capped, conflicts resolved) and builds the plan.
- The plan's stop is the stop research measured (**Learned**) unless **Structure** is chosen; a TAKE needs expected R
  above **min plan R**.
:::platform
Code: `cockpit_api.py`, `trading/truth.py` (Brain, plan, `plan_gate`). Tables `truth_watches`, `truth_decisions`.
:::

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| Only SKIP decisions | Expected R below the minimum, or not enough proven formulas agree | Read each decision's reason |
| No decisions at all | No new closed bar yet, or the watch is paused | Check the watch and Market data |

## Related {#related}

- [formula-to-live](manual:formula-to-live)
- [page-signals](manual:page-signals)
- [page-execution](manual:page-execution)
