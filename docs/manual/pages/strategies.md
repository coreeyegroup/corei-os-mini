---
id: page-strategies
title: Strategies
group: Pages
view: Strategies
audience: everyone
order: 15
code: [ui/src/TradingViews.tsx, backend/src/corei_os_mini/strategy_registry.py, backend/src/corei_os_mini/runtime.py, backend/src/corei_os_mini/backtest.py, backend/src/corei_os_mini/stratintel/]
updated: 1.50.0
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

Everyone reads. Quants build and test; approving a version and live deployments need the approver roles. Since 1.50.0 **Evaluate gates**, **Move to…**, **Waive…**, **Record candidate** and setting the stage of an intelligence are shown when the server would accept the click for your login (Guides › Roles).

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Strategies & evidence {#registry}
Create, version and review strategies. Open an approved version to start a deployment.

- **Readiness** and **Next step** (1.49.0) come from the server's one answer for the strategy. They read the same, word for word, in the **Strategy book**, in the Strategy Studio and on a desk.
- The line at the top names the first strategy that needs something and repeats its next step. **Open** opens it.
- In a strategy's versions, an approved version shows who approved it and when. If nothing was stored with that approval, it says **no evidence snapshot stored with this approval**. Nothing is guessed about how it was approved.

### Deployments {#deployments}
Configure Paper and broker deployments with their instrument, account and feed.

### Dashboard {#overview}
Every strategy at once: position and P&L, last signal and decision, drift, and how its decisions reach execution — pause, resume, change handoff.

The first line says what is running (1.49.0): how many runs are active, paused and proposed, and when the last strategy signal was raised. When no run is active it adds: *Nothing is evaluated while every run is paused: resume a run in Strategies › Runtime.*

### Runtime {#runtime}
Every deployment: is it running, on which bar, what target, and what needs attention. The same one-line summary of active, paused and proposed runs stands under the runtime line (1.49.0).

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
Every strategy on one line: its case stage, its readiness, its seven gates, health, decay, today's P&L and the next step.

| Column | What it shows |
|---|---|
| **Stage** | Where the case stands: Idea, Draft, Research, Validated, Paper, Pilot, Live, Paused or Retired. A person moves it |
| **Readiness** | What the records show for the exact candidate version (table below). Hover for the reasons |
| **Gates** | G0 to G6, each with its state: `✓` passed, `✗` failed, `–` never evaluated, `⌛` expired, `w` waived. Hover a gate for who evaluated it, when and for which version |
| **Health** | Operational health (data, signals, refusals, slippage, decay) with how long ago it was measured. It has no profit input |
| **Next step** | The one sentence every strategy screen shows for this strategy |
| **Records show** (Pro columns) | When the case stage and the records differ, what differs, for example *Case stage Paper; no run is active: 1 run(s) paused* |

| Readiness | Meaning |
|---|---|
| **Version approved** | An approved version exists and has no Paper run yet |
| **Paper proposed / active / paused** | The state of the candidate's Paper run, followed by one of the next three |
| **Paper evidence incomplete** | Days, closed trades or a measurement are still missing, or two Paper runs qualify and none is named |
| **Review paper results** | A measured result fails: a loss after costs, edge decay, or low health |
| **Ready for Pilot** | Gate G4 passes for the exact candidate version and its own Paper run |
| **Pilot**, **Live**, **Retired** | From the run records |

The counts **Ready for Pilot**, **Review paper** and **Records differ** at the top count these rows. **Open in Studio** opens the strategy's gates.

### Leaderboard {#si-leaderboard}
Strategies ranked on evidence with admission tests.

### Strategy portfolio {#si-portfolio}
Strategies as a book: correlation, diversification and allocation proposals.

### Strategy intelligence settings {#si-settings}
Mode (retail / professional / institutional), gate thresholds, decay, regime check, allocation, assistant.

| Field (per mode) | Meaning | Default: retail · professional · institutional |
|---|---|---|
| **Active paper days** | Days on which the Paper run evaluated at least one closed bar. Paused days and days without a bar do not count | 10 · 20 · 20 |
| **Paper closed trades** (1.49.0) | Closed trades the Paper record needs. 0 = none | 5 · 10 · 30 |
| **Decay must be measured** (1.49.0) | Ticked: an edge-decay reading that was never measured fails gate G4. Not ticked: it is shown as "not measured" and does not decide | off · on · on |
| **Pilot days** | Active days at pilot size | 0 · 5 · 10 |

Two policies use the words Retail, Professional and Institutional. The line under **Desk mode** names both with their own value: **Strategy gates (stage moves G0–G6)**, set here, and **Strategy evidence profile (version approval)**, set in Risk › Limits. Changing one does not change the other.

Save needs a reason and the Risk approver role.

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

### Read why a strategy is not ready {#readiness}
1. Open **Strategies › Strategy book** and find the strategy's row.
2. Read **Readiness** and **Next step**. Hover **Readiness** for every reason.
3. Click **Open in Studio**. The panel at the top shows the **Paper record**: active days, closed trades, the result after costs with what it is counted over (closed trades, fills, evaluated signals), and operational health with the time it was measured.
4. Do what the next step says. Nothing on these screens approves, activates or moves anything by itself.

### Name the candidate version and its Paper record {#candidate}
Use this when two versions are approved, or two Paper runs of one version exist.
1. Open the strategy in the Strategy Studio: **Go live › Case & compliance**.
2. **Candidate version**: choose the version the case is promoting, or leave *By rule*.
3. **Paper record**: choose the Paper run that is its record, or leave *By rule*. Only a Paper run of that very version is accepted.
4. Type a **Reason** (at least 5 characters) and press **Record candidate**.
5. Result: the readiness panel and every other strategy screen now judge that version and that run. The case history shows a **candidate** entry with your name and reason.
6. To undo: set both back to *By rule*, give a reason, press **Record candidate**.

### Move a case from Paper to Pilot {#to-pilot}
1. Wait for **Ready for Pilot**, or read what is missing (workflow above).
2. In **Go live › Gates** press **Evaluate gates** to store today's result.
3. Choose **Move the case to… › PILOT** and give a reason. Gate G4 is evaluated again at that moment for the same candidate.
4. If G4 fails, the message lists the failing checks. A Risk approver can record a waiver where the mode allows it (**Case & compliance › Waive…**). A waiver belongs to the version it was given for.
5. A real-money activation is a separate step with its own checks (account, instrument, order sending, kill switch).

## How it works {#how}

```flow
title: What each gate reads (1.49.0)
Candidate version|named on the case, or by rule -> G2 its own backtest|trades, days, profit after costs -> G3 its own robustness run -> Paper|no gate
Paper -> G4 its own Paper run|active days, closed trades, result after costs, decay, health -> Pilot -> G5 its own Pilot run|active days -> G6 its own approval -> Live
```

- **Candidate.** The research gates (G0 to G3) judge the latest version that is not retired. The promotion gates (G4 to G6) judge the latest approved version. A version named on the case wins.
- **Own records only.** A backtest, robustness run, Paper run or Pilot run of another version does not count. The failing check says whose record exists.
- **G4 measures.** Active days (not calendar days), closed trades, the result after costs (realised − commission + broker charges + swap), edge decay and operational health. A figure that was never measured reads *not measured*; it is never treated as a pass where the mode requires it.
- **Scope.** The Paper run needs a backtest of the same version on the run's instrument and timeframe.
- **Stored results.** Each evaluation stores the version, the records and the thresholds it read. A stored result is *expired* when the candidate or its logic changed, or after the re-validation period (30 days by default).
- **Days before 1.49.0** come from recorded strategy signals, so a quiet day may be missing. The count can be too low, never too high.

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
