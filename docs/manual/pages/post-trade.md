---
id: page-post-trade
title: Post-trade
group: Pages
view: Post-trade
audience: everyone
order: 20
code: [ui/src/TradingExtras.tsx, backend/src/corei_os_mini/trading/posttrade.py]
updated: 1.50.0
summary: Stage 8: does our record match the broker's, and what did it cost? — breaks, journal, statements, TCA, cash, audit.
---
# Post-trade

> Stage 8: does our record match the broker's, and what did it cost? — breaks, journal, statements, TCA, cash, audit.

## At a glance {#glance}

Post-trade answers **"does our record match the broker's, and what did each trade cost?"**

```flow
Broker book|every few minutes -> Reconciliation run -> Breaks|shown, never hidden -> Journal, TCA, statements
```

- **Left bar:** Post-trade · open it: [Post-trade](app:Post-trade)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Operations, compliance and owners; everyone in scope reads their own trades. Since 1.50.0 **Reconcile now** and the broker read are shown when the server would accept the click for your login (Guides › Roles).

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Dashboard {#overview}
Open breaks, unknown orders, today\

### Breaks {#breaks}
Every difference between COREI and the broker, and what to do about it.

A fill in the broker's deal list for one of COREI's own orders that was already closed here is not left as a break: it is booked on that order (1.48.0) and a critical alert names the order, the deal and who had closed it. Fills on venues without a deal list in the book still appear here as a break.

### Trade journal {#journal}
Round trips with entry, exit, P&L, costs and how far the price went for and against.

### Statements {#statements}
Per account and day: fills, turnover, P&L, costs, COREI and broker equity.

### Execution quality {#tca}
Slippage against the arrival price, latency, fill and refusal rates, commission — by any dimension.

### Cash ledger {#cash}
The cash check: anchor, broker money rows, movements you record, and re-anchoring on a verified balance.

### Broker book {#broker}
What the broker holds: money, positions, working orders and deals.

### Reconciliation runs {#runs}
Every run, what it checked and what it found.

### Order audit trail {#audit}
Every order event, searchable by order, tag, state, person or account.

### Exports {#exports}
CSV of every post-trade report.

### Calculations & formulas {#formulas}
Reconciliation, TCA slippage in bp and money, fill and refusal rates, latency and the trade journal.

### Calculation graphs {#graphs}
Post-trade measures as graphs.

## Workflows {#workflows}

### Clear a break {#break-steps}
1. Open **Breaks**; each row says what differs (position, fill, cash).
2. Find the cause (a missed fill, a manual trade at the broker, a fee) and record the resolution with a reason.

## Related {#related}

- [page-portfolio](manual:page-portfolio)
- [page-execution](manual:page-execution)
