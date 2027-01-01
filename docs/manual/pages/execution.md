---
id: page-execution
title: Execution
group: Pages
view: Execution
audience: everyone
order: 19
code: [ui/src/TradingViews.tsx, backend/src/corei_os_mini/trading/oms.py, backend/src/corei_os_mini/trading/execution.py, backend/src/corei_os_mini/trading/brokers.py, backend/src/corei_os_mini/trading/venues.py]
updated: 1.50.0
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

Traders place and manage orders; approvers approve held orders; everyone in scope reads. Since 1.50.0 **Run now** (algos), **Send and look up now**, **Look up now** and **Release to broker** are shown when the server would accept the click for your login, like the order buttons since 1.48.0 (Guides › Roles › Buttons that follow the server's own check).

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

- **Execute now** tells what became of the order: filled, partly filled, sent and working, accepted and waiting to be sent, held for a second person, or outcome unknown.
- **A refusal is not a success.** When the risk check refuses, the window stays open, shows the reasons and offers no second try; nothing was sent and the decision is closed as refused.
- **Execute all** reports how many ended in each of those words, and each refusal with its reason.
- You see **Execute…** exactly when the server would accept your click (your permission in this organisation), not by a broad role.

### Orders {#orders}
Every order with its full history: open one to see each step, the risk check and the fills.

### Execution algorithms {#algos}
Work an order over time as child orders: TWAP, VWAP, POV or iceberg, with a price cap; progress, average against arrival in bp, pause, resume, cancel.

### Order ticket {#ticket}
Place a paper or real order by hand, on one account or routed; same risk check.

### Waiting {#waiting}
Real orders waiting for a second person (four-eyes) or for the dispatcher.

**Checked again before it is sent (1.47.0).** An order can wait: for a second person, for the broker's rate limit, or
through a restart. Just before it is sent, COREI checks it again against things as they are now:

| Checked again | Refused when |
|---|---|
| Every risk limit, against the book now | A limit was lowered, or other orders and fills used the room. The order's own reserved quantity is not counted twice |
| Kill switches and trading state | One was engaged after approval |
| Permission | The person who placed it (or the person an Auto plan acts for) may no longer trade this account or market |
| The order's lifetime | Its end time has passed |
| Price and market hours | The price is stale or the market closed (orders that only reduce a position are still sent) |
| Deployment | The strategy run was paused or stopped |

A refused order becomes **Rejected** with the reason, an alert is sent, and nothing leaves COREI. When the order came
from a cockpit plan, the plan's History gets a line "order refused" too. The check is the same on every broker route
(MT5, Upstox, FIX, Binance, Bybit, IBKR): it runs before any of them is called. An order that only
reduces a position passes these checks as it does when it is first placed.

**An order's own end.** An order placed by a cockpit plan ends with the plan (see [Signal cockpit](manual:page-cockpit#decisions)).
One not yet sent is rejected at its end. One working at the broker is cancelled there and the final state comes from the
broker: a fill that arrives first still counts. Orders and Waiting show the end time beside the order's terms ("ends …").

### Unknown {#unknown}
Orders sent with no answer: looked up at the broker, never sent again.

- **Closing one by hand needs evidence.** Say where you saw it (COREI's own look-up, the broker's terminal or order book, its statement, its written confirmation) and what you saw there. A fill also needs the broker's deal or trade number, so a later report of the same fill is not counted twice.
- **If no evidence can be obtained**, choose that and say why (at least 10 characters). The order can still be closed; the record shows it was closed without evidence.
- **What is kept:** who, when, outcome, reason, the evidence, and what COREI's own last look-up showed. The record cannot be changed afterwards.
- **A fill that arrives later** in the broker's deal list (MT5 today) is booked on the same order. The order becomes filled (or partly filled) again, your earlier conclusion stays on record with the correction beside it, and you get a critical alert. Nothing is sent again. On venues whose book has no deal list, a late fill still shows as a reconciliation break (Post-trade), as before.
- The same rule applies to an amendment without an answer (**Resolve amendment**) and to an Unknown leg in Studio › Structures.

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
2. If the broker cannot answer, look in the broker's own terminal or statement.
3. Click **Resolve**. Choose filled or not filled, choose where you saw it, write what you saw (for a fill: price and the broker's deal number), and a reason.
4. If nothing could be seen anywhere, choose **No broker evidence could be obtained** and say why.

:::warn
Never re-send an Unknown order. It may already be filled.
:::

## How it works {#how}

- Paper orders fill at once; real orders stop at APPROVED and the **dispatcher** sends them (MT5 bridge, Upstox, FIX,
  Binance, Bybit, IBKR), recording every answer as an append-only order event.
- Routing chooses the route in priority order; the execution policy sets what may be sent automatically.
- Before a real order is marked SUBMITTED it is locked and checked again (limits, kill switches, permission, lifetime,
  price, market hours). The result is stored with the order's risk decisions, stage "dispatch".
- The same price, spread, market-hours and event checks apply to a strategy signal and to a cockpit plan (one shared
  set); each route keeps its own extra checks.

## Related {#related}

- [trading-flow](manual:trading-flow)
- [page-risk](manual:page-risk)
- [page-post-trade](manual:page-post-trade)

### No strategy decisions arriving? (1.49.0) {#no-decisions}
Open **Strategies › Runtime** (or **Dashboard**). The line under the runtime status says how many runs are active, paused and proposed and when the last strategy signal was raised. When every run is paused, no strategy decision reaches the **Decision queue**; resume a run there. Nothing on the Execution screens changed in this release.
