---
id: page-portfolio
title: Portfolio
group: Pages
view: Portfolio
audience: everyone
order: 18
code: [ui/src/TradingViews.tsx, backend/src/corei_os_mini/trading/portfolio.py, backend/src/corei_os_mini/partitions.py, backend/src/corei_os_mini/copytrade.py]
updated: 1.50.0
summary: Stage 6: what we hold, what it is worth, how capital is split — accounts, paper accounts, positions, allocation, copy trading.
---
# Portfolio

> Stage 6: what we hold, what it is worth, how capital is split — accounts, paper accounts, positions, allocation, copy trading.

## At a glance {#glance}

Portfolio answers **"what do we hold, what is it worth, and how is capital split?"**

- **Left bar:** Portfolio · open it: [Portfolio](app:Portfolio)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone in scope. Allocation and copy links need the portfolio manager or admin roles. Since 1.50.0 **Edit** and **Delete** of partitions and copy links are shown when the server would accept the click for your login (Guides › Roles).

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Accounts {#accounts}
Equity, P&L today and drawdown per account.

### Paper accounts {#paper}
Simulated accounts, each with its own currency, amount, markets and costs. Open one to see balance, equity, positions, orders, history, performance and to place paper orders. Nothing reaches a broker.

### Positions {#positions}
Inspect a position’s valuation and fills, or request closes by execution mode.

**Entries of these positions (legs).** Open it under the table. Each order that opened or added to a position while a stop or target was set is one entry, with what is left of it, its own stop and target, and the fills that closed it (take-profit, stop-loss, closed by the broker, closed by an order).

- A two-target plan is two entries in one position. On paper each closes at its own target, for its own quantity.
- When one price is beyond both targets, both entries close in the same pass, each with its own order. The worker never sells more than the position holds.
- When one price meets an entry's stop and its target, the stop is taken (the cautious reading).
- A close you make yourself reduces the entry its order names; otherwise the oldest entry first. The exit then reads "(oldest first)".
- The **Stop / target** column of the position shows the levels of its oldest open entry.
- Positions opened before 1.48.0, or without a stop or target, have no entries and close whole, as before.

### Allocation {#allocation}
Capital partitions per account, deployment weights, and rebalancing.

### Copy trading {#copy}
Follower accounts that mirror a master account\

### Performance {#attribution}
P&L, win rate and profit factor per strategy, instrument and account.

### Attribution {#contribution}
Where the result came from: by strategy, deployment, instrument, account, order source.

### Exposure {#exposure}
Net and gross value per account and instrument.

### Broker positions {#broker}
What the broker itself holds for a real account.

### Estimate capital {#capital}
Starting equity COREI assumes for a broker account that has no amount of its own (used only for COREI’s equity estimate; paper accounts have their own amount).

### Calculations & formulas {#formulas}
Average cost, realised and unrealised P&L, equity, drawdown, partitions, allocation, copy size and attribution.

### Calculation graphs {#graphs}
Draft and test portfolio graphs. The portfolio engine uses its built-in calculations.

## Workflows {#workflows}

### Make a paper account {#paper-steps}
1. Open **Portfolio › Paper accounts**, click **Open paper account**.
2. Choose currency and starting balance (for example USD 1,000). Paper orders fill at live bid/ask plus slippage.

### Check positions against the broker {#broker-check}
1. Open **Positions** (COREI's book) and **Broker positions** (the broker's).
2. Differences become breaks in Post-trade.

## How it works {#how}

- Positions update in the same transaction as each fill; P&L is valued at the live mid.
- Partitions and weights set the size of the next order; copy links turn a master's fill into followers' orders.

## Related {#related}

- [page-post-trade](manual:page-post-trade)
- [page-execution](manual:page-execution)

### The result after costs of one run (1.49.0) {#run-net}
**Performance** shows, per run, the net result: realised profit − paper commission + the broker's charges + swap. Slippage is already inside the realised figure. Strategy gate G4 (Strategies › Strategy book) reads this same figure for a strategy's Paper run, so the two screens cannot disagree. When a broker charge cannot be converted (no exchange rate), the net is shown as not available, and the gate reads "not measured".
