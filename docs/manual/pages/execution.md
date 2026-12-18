---
id: page-execution
title: Execution
group: Pages
view: Execution
audience: everyone
order: 19
code: [ui/src/TradingViews.tsx, backend/src/corei_os_mini/trading/oms.py, backend/src/corei_os_mini/execution.py, backend/src/corei_os_mini/brokers.py, backend/src/corei_os_mini/venues.py]
updated: 1.44.0
summary: Stage 7: how an order reaches the broker and what happened — decision queue, orders, fills, unknown, routing, policy.
---
# Execution

> Stage 7: how an order reaches the broker and what happened — decision queue, orders, fills, unknown, routing, policy.

## At a glance {#glance}

Execution answers **"how does an order reach the broker, and what happened to it?"**

```flow
Decision -> APPROVED -> Dispatcher|re-checks, pre-check at broker -> SUBMITTED -> ACKNOWLEDGED -> FILLED
```

- **Left bar:** Execution · open it: [Execution](app:Execution)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Traders place and manage orders; approvers approve held orders; everyone in scope reads.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Dashboard {#today}
Orders today, working orders and anything that needs a person.

### From strategies {#flow}
Every decision coming from the strategies: signal → decision → risk → order → fill, with what waits for you.

### Decision queue {#queue}
Decisions waiting for a trader: execute (full or smaller, market or limit) or decline — one or all.

### Orders {#orders}
Every order with its full history: open one to see each step, the risk check and the fills.

### Execution algorithms {#algos}
Work an order over time as child orders: TWAP, VWAP, POV or iceberg, with a price cap; progress, average against arrival in bp, pause, resume, cancel.

### Order ticket {#ticket}
Place a paper or real order by hand, on one account or routed; same risk check.

### Waiting {#waiting}
Real orders waiting for a second person (four-eyes) or for the dispatcher.

### Unknown {#unknown}
Orders sent with no answer: looked up at the broker, never sent again.

### Fills {#fills}
Every fill with the price at the time, the slippage and the latency.

### Broker connections {#connections}
The dispatcher, order sending, and which accounts can take real orders through what.

### Routing {#routing}
Compare accounts for one order: price, spread, slippage, eligibility.

### Execution policy {#policy}
Per strategy: automatic, trader approves or signal only; market or limit, offset, time in force, approval window.

### Execution settings {#execution}
Paper fills, real orders (pre-check, four-eyes, timeouts, magic number), reconciliation.

### Calculations & formulas {#formulas}
Client order ID, paper fill price, slippage, latency, routing scores and the UNKNOWN look-up.

### Calculation graphs {#graphs}
Execution measures as graphs (slippage, cost, fill quality) on stored bars.

## Workflows {#workflows}

### Place an order by hand {#ticket-steps}
1. Open **Order ticket**: account, instrument, side, quantity, type.
2. The ticket shows the risk checks before you send. Send.
3. Follow it in **Orders**; fills appear in **Fills**.

### Resolve an Unknown order {#unknown-steps}
1. Open **Unknown**. COREI asks the broker by the order's tag.
2. If the broker cannot answer, decide: filled, not filled, or cancelled — with a reason.

:::warn
Never re-send an Unknown order. It may already be filled.
:::

## How it works {#how}

- Paper orders fill at once; real orders stop at APPROVED and the **dispatcher** sends them (MT5 bridge, Upstox, FIX,
  Binance, Bybit, IBKR), recording every answer as an append-only order event.
- Routing chooses the route in priority order; the execution policy sets what may be sent automatically.

## Related {#related}

- [trading-flow](manual:trading-flow)
- [page-risk](manual:page-risk)
- [page-post-trade](manual:page-post-trade)
