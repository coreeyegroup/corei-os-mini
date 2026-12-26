---
id: formula-to-live
title: From formula to live trade
group: Guides
audience: everyone
order: 13
code: [backend/src/corei_os_mini/trading/truth.py, backend/src/corei_os_mini/cockpit_api.py, ui/src/FormulaProof.tsx, ui/src/Cockpit.tsx]
updated: 1.47.0
summary: The proven path — history, proof, promotion, a watch on paper, then real money — with every click.
---
# From formula to live trade

> COREI never trades a formula because it looks good. It trades a formula because it was **measured** on your own
> history, passed every test, and then behaved the same on paper.

```flow
title: The proven path
1 History|enough bars stored -> 2 Proof|research every formula -> 3 Validated|passed every test -> 4 Production|a person promotes it
5 Watch|decide on every new bar -> 6 Paper|plans, decisions, fills -> 7 Review|live matches research? -> 8 Real money|demo, then live, with approvals
```

## The statuses of a formula on an instrument and timeframe {#statuses}

| Status | Means | What you do |
|---|---|---|
| Needs data | It needs data the platform does not collect (or not enough history) | Load history, or skip it |
| Candidate | Measured, but did not pass every test | Nothing; look at "Close to passing" for near misses |
| **Validated** | Passed every test (t-value, years positive, calibration, stability) | A person reviews and promotes it |
| **Production** | Promoted by a person; may be used for decisions | Put it on a watch |
| Watch | Live results drifting from research | Check it; it may be retired |
| Retired | Failed twice in a row, or retired by a person | A person may reset it to Candidate |

Only **Validated** and **Production** formulas can drive a decision.

## Step 1 · Load enough history {#history}
1. Open [Signals › Formula proof](app:Signals/proof).
2. In **1 · Pick**, choose the instrument. Each timeframe shows how many bars are stored and since when.
3. A greyed-out timeframe has too little history (under 1,000 bars). Click **Load history…** to open
   [Market data › Backfill](app:Market%20data/backfill), fetch the history, then come back.

:::tip
Indian instruments (Upstox): load H1, H4 and M15 from 2022-01-01 and D1 from 2000-01-01. FX (MT5): as far back as the
broker gives.
:::

## Step 2 · Run the proof {#proof}
1. In **1 · Pick**, tick the timeframes and choose the formulas: **All**, **Only my library**, or **Pick**.
2. Click **Run research**. You see "Started: …" at once, then a progress bar with the step it is on. A second run cannot
   start while one runs.
3. At the end the banner says: *Done in N s · N proven (which, with t) · N close · N need data*.

## Step 3 · Read the results {#results}
Results are cards grouped by what to do:

| Group | Meaning |
|---|---|
| Proven, waiting for approval | Validated — review and promote |
| In use (Production) | Already promoted |
| On watch | Live results drifting |
| Close to passing | Missed one or two tests (shown) |
| Not proven | Folded |
| Need data the platform does not collect | Folded |

Click a card to open the **formula card**: the evidence (t-value, years positive, hit rate vs baseline, edge in R,
calibration, number of signals), the chart of results, and the buttons.

## Step 4 · Promote {#promote}
1. On the formula card, read the evidence. A strong result has t ≥ 3, most years positive, a hit rate above the baseline
   and a positive edge.
2. Type a reason and click **Promote to Production**. Proof results are shared by the whole installation, so this is done by the
   risk approver of the platform's organisation.
3. Optional: **Add to my library** (risk approver) adds the formula to your signal library exactly as it was proven
   (its default settings and the research threshold 40). Explain an instrument then shows it under "My library".

## Step 5 · Put it on a watch (paper first) {#watch}
1. Open [Signal cockpit › Watches](app:Cockpit/watches), or click **Watch (ask me)** in the instrument cockpit.
2. Choose the instrument, timeframe, bid/ask side, the **paper account** and the risk per trade (for example 0.5 %).
3. Choose the mode, type a reason, then click **Add watch**:
   - **Show (alert only)** — decisions are shown, nothing is placed.
   - **Ask (approve each)** — each decision waits for your **Approve**.
   - **Auto (place)** — decisions within the rules are placed by themselves.

   Whatever the mode, a plan is placed only if it passes one check at that moment (1.47.0): still valid, made on a recent
   bar, the watch unchanged and active, a live price, an open market. **Decide now** and **Run the loop now** only
   evaluate; they never place. See [Signal cockpit › Decisions](manual:page-cockpit#decisions).
4. On every new closed bar the cockpit decides: **TAKE** (with a plan: entry, stop, targets, expected R) or **SKIP**
   (with the reason, for example "the plan's expected R was −0.45").

:::note
A TAKE needs the plan's expected R above **min plan R** (Signals › Proof settings, default 0). The stop is the stop the
research measured (stop mode **Learned**) unless you choose **Structure**.
:::

## Step 6 · Review on paper {#review}
- [Signal cockpit › Decisions](app:Cockpit/decisions): every plan held, placed, rejected or expired.
- [Portfolio › Positions](app:Portfolio/positions) and [Post-trade › Trade journal](app:Post-trade/journal): what happened.
- After enough trades (at least 20), compare live results with research. A formula drifting away is marked **Watch**.

## Step 7 · Real money {#live}

:::warn
Real orders need: a demo or live account connected and ready (Setup › Readiness), **order sending** switched on
(Setup › Order sending), risk limits set, and — on LIVE with four-eyes — a second person's approval. Start on **demo**.
:::

1. Change the watch's account to the demo account and keep **Ask** mode.
2. Approve each decision yourself for a while; compare fills with paper.
3. Only then consider the live account, with limits for the person and the account.

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| Timeframe greyed out | Fewer than 1,000 bars stored | Load history (Step 1) |
| Run research does nothing | A run is already running | Wait for the banner; the button says "Research running…" |
| Everything "Need data" | The formula needs data COREI does not collect | Choose other formulas |
| Validated earlier, now Candidate | It failed the latest run once | It recovers if it passes again; twice in a row retires it |
| Watch only SKIPs | Plans below min plan R, or no proven formula agrees | Read the reason on each decision |
