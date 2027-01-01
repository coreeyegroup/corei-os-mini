---
id: page-risk
title: Risk
group: Pages
view: Risk
audience: everyone
order: 17
code: [ui/src/TradingViews.tsx, backend/src/corei_os_mini/trading/risk.py, backend/src/corei_os_mini/riskintel/]
updated: 1.50.0
summary: Stage 5: allowed? how big? what could we lose? — limits, kill switches, trading states, VaR, stress and refusals explained.
---
# Risk

> Stage 5: allowed? how big? what could we lose? — limits, kill switches, trading states, VaR, stress and refusals explained.

## At a glance {#glance}

Risk answers **"is this order allowed, how big may it be, and how close are we to a limit?"** Risk can always say no, and every refusal names its reasons.

```flow
Order intent -> Kill switches -> Order sending -> Market and price -> Lot rules -> Limits|tightest wins -> Size -> Allowed|or refused with reasons
```

- **Left bar:** Risk · open it: [Risk](app:Risk)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone sees risk for their scope. Changing limits and kill switches needs the risk manager (or risk approver) role. Since 1.50.0 these controls are shown when the server would accept the click for your login, not by the broad role alone: set a trading state, switch a playbook, approve or reject a risk action, save and apply a profile, budgets, cases, reports and scenarios (Guides › Roles).

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Risk cockpit {#cockpit}
Utilisation of every watched limit, trading states, approvals, cases and the monitor on one screen.

### Dashboard {#overview}
Review active controls, today’s refusals and account exposure.

### Trading states {#states}
Caution, reducing, halted or flatten per firm, account, strategy, instrument, run, desk, broker or user.

A person limited to named accounts sees only the states, limits and utilisation of those accounts and of the firm as a whole. The pre-trade check itself always adds up every book of the organisation, also for an order such a person places.

### Approvals {#approvals}
Playbook steps waiting for a Risk approver, and every step taken.

### Playbooks {#playbooks}
What happens on a warning, breach or signal: notify, cut size, reduce only, cancel, halt, flatten, open a case.

### Limit options {#limit-options}
Warning ladder, warn-only, adaptive to volatility, start and end times, manual or strategy orders.

### Profiles & budgets {#profile}
Retail, professional or institutional limit sets; risk budgets allocated firm → desk → strategy.

Under the two profile pickers (Limits › Fill from a profile · governance) one line names both policies that use the words Retail, Professional and Institutional (1.49.0): **Strategy evidence profile (version approval)**, set here, and **Strategy gates (stage moves G0–G6)**, set in Strategies › Strategy intelligence settings. Each keeps its own values.

### What-if {#whatif}
Check a trade, a basket or a limit change against the real gate before doing it.

### Cases {#cases}
Every breach and halt as a case: owner, cause, lessons.

### Utilisation {#utilisation}
How close each limit is, with the warning ladder and the projected time to breach.

### Explain a refusal {#explain}
Each refusal in plain words, with what to do next.

### Concentration {#concentration}
HHI, effective number of positions and the share of each.

### Brokers & liquidity {#brokers}
Exposure per broker (counterparty); spread against normal and slippage of what is held.

### SPAN margin {#span}
Indian F&O margin, SPAN-style: 16 scenarios, short-option minimum and exposure margin, with editable parameters.

### Correlation {#correlation}
How positions move together, diversification ratio, and correlation-aware sizing.

### Risk models {#models}
Parametric vs historical VaR, Monte Carlo VaR, VaR backtest (Kupiec, traffic light), stressed VaR, reverse stress, gap risk.

### Risk attribution {#risk-attribution}
Realised and open P&L per strategy and manual trading.

### Risk reports {#reports}
Daily and on-demand reports: breaches, states, refusals, cases, attribution.

### Risk settings {#risk-settings}
Risk mode, monitor, degraded behaviour, operational signals, behaviour guard, no-trade windows, square-off, events, reports.

### Monitor health {#health}
Is the continuous risk monitor running and current?

### Kill switches {#kill}
Stop new orders for the firm, an account, a strategy, an instrument or one deployment.

### Limits {#limits}
Order size and value, position, working orders, orders per minute, daily loss, drawdown, exposure, margin, leverage, VaR, price deviation — per scope.

### Risk checks {#decisions}
Every pre-trade check with its result and reasons.

### Exposure {#exposure}
Net and gross position value per account and instrument.

### Factors & correlation {#factors}
Exposure per currency, asset class, underlying and sector across all accounts; correlation of what is held.

### Options risk {#options-risk}
Delta, gamma, vega, theta and a spot × volatility grid per underlying.

### VaR and margin {#var}
How much each account could lose in a bad bar, and the margin in use.

### Stress tests {#stress}
Today\

### Trading day & firm {#trading-day}
When the daily loss resets; the firm-wide currency; how fresh the broker’s permission must be.

### VaR settings {#var-settings}
Confidence, horizon and look-back of the VaR.

### Calculations & formulas {#formulas}
Every pre-trade check: limits, loss and drawdown, exposure, margin and leverage, price deviation, stale price, VaR, ES and stress.

### Calculation graphs {#graphs}
Draft, test, approve and put to use your own risk checks: an approved graph bound to the firm, an account, a run, a desk, a strategy or an instrument refuses new risk in the pre-trade gate (or only warns, if advisory).

## Workflows {#workflows}

### Stop trading now (kill switch) {#kill-steps}
1. Open **Risk › Kill switches**.
2. Choose the scope: firm, account, strategy or instrument.
3. Switch it on with a reason. New orders in that scope are refused at once. Releasing it is audited too.

:::warn
A kill switch stops **new** orders. Open positions stay; close them from Execution or Portfolio if needed.
:::

### Set a limit {#limit-steps}
1. Open **Risk › Limits**, choose the level (firm, account, strategy, instrument, deployment).
2. Set the value (order value, position, daily loss…). The tightest applicable limit wins.
3. Save with a reason.

### Understand a refusal {#refusal}
1. Open **Explain a refusal**: each refusal in plain words with what to do next.

## How it works {#how}

- Checks are layered: firm → portfolio → strategy → account → instrument → order; nothing downstream can bypass a refusal.
- **A real order is checked twice (1.47.0):** when it is placed, and again just before it is sent. The second check
  uses today's limits and the book as it is at that moment, without counting the order's own reserved quantity. Only two
  pacing limits are not repeated, because the order already used them when it was placed: orders per minute and
  seconds between trades. A limit lowered while an order waits therefore refuses it; see
  [Execution › Waiting](manual:page-execution#waiting). Both results are in **Risk › Decisions**; the second has stage "dispatch".
- **Size per book:** a cockpit plan is sized from the paper or the broker book of its account, each with its own equity
  and open positions.
- The risk monitor watches utilisation and trading states continuously; it should run as its own service
  (`COREI_RISK_SERVICE=on`).
:::platform
Code: `trading/risk.py`, `var.py`, `riskintel/` (monitor lease `risk-monitor`, states, playbooks, what-if, SPAN).
:::

## Related {#related}

- [trading-flow](manual:trading-flow)
- [page-execution](manual:page-execution)
