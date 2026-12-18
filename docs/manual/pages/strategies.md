---
id: page-strategies
title: Strategies
group: Pages
view: Strategies
audience: everyone
order: 15
code: [ui/src/TradingViews.tsx, backend/src/corei_os_mini/strategy_registry.py, backend/src/corei_os_mini/runtime.py, backend/src/corei_os_mini/backtest.py, backend/src/corei_os_mini/stratintel/]
updated: 1.44.0
summary: Stage 4: the strategy book — versions, evidence, deployments, runtime, backtests, research, drift and allocation.
---
# Strategies

> Stage 4: the strategy book — versions, evidence, deployments, runtime, backtests, research, drift and allocation.

## At a glance {#glance}

Strategies answers **"which rules run where, are they working, and what is missing?"** It is the book of every strategy with its evidence and where it is deployed.

```flow
Strategy rules -> Backtest|history -> Validation|out of sample -> Version approved -> Deployment|account × instrument -> Runtime|once per closed bar -> Drift|still working?
```

- **Left bar:** Strategies · open it: [Strategies](app:Strategies)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone reads. Quants build and test; approving a version and live deployments need the approver roles.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Strategies & evidence {#registry}
Create, version and review strategies. Open an approved version to start a deployment.

### Deployments {#deployments}
Configure Paper and broker deployments with their instrument, account and feed.

### Dashboard {#overview}
Every strategy at once: position and P&L, last signal and decision, drift, and how its decisions reach execution — pause, resume, change handoff.

### Runtime {#runtime}
Every deployment: is it running, on which bar, what target, and what needs attention.

### Strategy library {#library}
Every strategy formula (100 and growing): search, read its equation and range, try it on an instrument, add it as a signal or create a draft strategy.

### Strategy signals {#signals}
Signals raised by running strategies (and by hand) with their state and reasons; open one for its history; raise one by hand.

### Trade decisions {#intents}
What each signal decided: target, position held, the order needed, and how it went to execution.

### Backtest {#backtest}
A version, or an idea, on stored history with costs; trades, equity and metrics.

### Research campaigns {#research}
Batch backtests, cost scenarios, holdouts and portfolio comparisons.

### Compare backtests {#compare}
Up to six saved backtests side by side: every metric and the equity curves.

### Validation {#validation}
Does an intelligence predict, on data it never saw? Shadow → advisory → gating, only on evidence.

### Optimise {#optimise}
Every combination of parameter values, and walk-forward: chosen on one part, tested on the next.

### Performance {#performance}
Live results per strategy, instrument and account (paper and real).

### Signal quality {#quality}
Were the strategies\

### Drift {#drift}
Is each running strategy still behaving like its backtest?

### Checks and decision {#checks}
The checks every strategy signal passes, and how signals become a decision.

### Drift settings {#drift-settings}
When live results count as drift.

### Strategy rules {#algorithms}
The rule sets a version can use, each with its equation, strength formula and parameters.

### Calculations & formulas {#formulas}
Every algorithm’s rule, sizing (fixed, value, % of equity at an ATR stop), protective exits, backtest fills and metrics, walk-forward and drift.

### Calculation graphs {#graphs}
Strategy rules, sizing and stop/target as graphs (n8n-style): draft, check on stored bars, propose and approve; an approved rule graph runs as a strategy (Strategies › Strategies & evidence › algorithm Calculation graph).

### Strategy book {#si-cockpit}
Every strategy\

### Leaderboard {#si-leaderboard}
Strategies ranked on evidence with admission tests.

### Strategy portfolio {#si-portfolio}
Strategies as a book: correlation, diversification and allocation proposals.

### Strategy intelligence settings {#si-settings}
Mode (retail / professional / institutional), gate thresholds, decay, regime check, allocation, assistant.

### Runtime switch {#runtime-settings}
Pause or resume every strategy at once.

## Workflows {#workflows}

### Deploy a strategy on paper {#deploy}
1. Make sure the version is approved (**Strategies & evidence**).
2. Open **Deployments** and add a deployment: the version, the account (paper first), instruments and timeframe.
3. Start it. **Runtime** shows each evaluation; **Strategy signals** and **Trade decisions** show the results.

### Check a strategy is still working {#drift}
1. Open **Drift**: live results against backtest.
2. **Checks and decision** lists what passed and failed, and the suggested action.

## How it works {#how}

- The runtime evaluates each active deployment once per newly closed bar; a change in target is a signal.
- Strategy intelligence (**Strategy book**, **Leaderboard**, **Strategy portfolio**) ranks strategies by live evidence.
:::platform
Code: `strategy_registry.py`, `runtime.py`, `backtest.py`, `optimise.py`, `strategy_health.py`, `stratintel/` (lease
`strategy-monitor`).
:::

## Related {#related}

- [page-studio](manual:page-studio)
- [page-signals](manual:page-signals)
- [page-risk](manual:page-risk)
