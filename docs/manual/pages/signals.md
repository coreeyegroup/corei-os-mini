---
id: page-signals
title: Signals
group: Pages
view: Signals
audience: everyone
order: 13
code: [ui/src/TradingViews.tsx, ui/src/SignalLibrary.tsx, ui/src/FormulaProof.tsx, backend/src/corei_os_mini/trading/signals.py, backend/src/corei_os_mini/trading/truth.py, backend/src/corei_os_mini/trading/strategy_lib/]
updated: 1.44.0
summary: Stage 3: is there a trade? Every formula, its score on every instrument, its proof on your history, and your signal library.
---
# Signals

> Stage 3: is there a trade? Every formula, its score on every instrument, its proof on your history, and your signal library.

## At a glance {#glance}

Signals answers **"is there a trade, and can we prove the formula behind it?"** It shows every formula's score on every instrument and proves each formula on stored history.

```flow
Formula library|81 formulas -> Score per bar|−100 … +100 -> Formula proof|tested on your history -> Validated|passed every test -> Production|promoted by a person
```

- **Left bar:** Signals · open it: [Signals](app:Signals)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone reads. Changing the library and proof settings needs a strategy or admin role; **Add to my library** needs the risk approver role.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Dashboard {#overview}
What the library says now: long, short and flat scores, the strongest scores, the composite of each instrument and the latest flips.

### Live signal board {#board}
Every collected instrument × every library signal with its composite: filter, sort, click a score for its equation with this bar’s numbers.

### Signal graphs {#graphs}
Every signal as nodes and wires (n8n-style) with each node’s value on the bar you choose: inspect, copy, change, check, propose, approve, put to use.

### Explain an instrument {#explain}
One instrument: each signal’s formula, its inputs on the last bar, the arithmetic, the side, and a chart against price.

### Across timeframes {#timeframes}
One instrument: every signal on every timeframe and the composite of each — do the horizons agree?

### Formula proof {#proof}
The home of research proof: 1 pick an instrument, timeframes and formulas; 2 run (progress shown); 3 the result grouped by what to do (approve, in use, close, the rest), each opening its card. Every run and cell stays under "advanced".

### Signal research {#research}
Does one signal predict? Information coefficient, t-stat, hit rate, quintiles, turnover and cost over several horizons.

### Rank every signal {#rank}
Every active signal researched on the same bars and ranked: the candidates for a strategy’s signal blend.

### Signal correlation {#correlation}
How alike the signals are on one instrument: redundant pairs count twice in a blend.

### Signal flips {#flips}
Every time a signal changed side on a closed bar.

### Proof settings {#proof-settings}
How formulas are proven and traded: barriers, costs, validation bars, history, the Brain and the plan (the same settings as Signal cockpit › Research settings).

### Signal library {#library}
Every signal formula with its parameters, threshold and timeframes: tune, pause or add your own.

### Calculations & formulas {#formulas}
Every signal formula, the side rule, the composite, flips, correlation and how research measures prediction.

## Workflows {#workflows}

### Prove formulas on an instrument {#prove}
Follow [From formula to live trade](manual:formula-to-live) steps 1–4: **Formula proof** › pick › **Run research** ›
read the grouped cards › open a card › **Promote to Production**.

### Explain why an instrument scores what it does {#explain-steps}
1. Open **Explain an instrument** and choose the instrument and timeframe.
2. Use the filter **All / Proven here / My library / Not measured**.
3. **Proven here** lists formulas proven on this instrument (even if not in your library); **My library** lists yours
   with their formula, inputs on the last bar and the arithmetic.
4. The composite score counts only **your library**.

## Settings and configuration {#settings-config}

Proof settings (Signals › Proof settings) — the main ones:

| Setting | Default | Means |
|---|---|---|
| Threshold | 40 | A score beyond ±40 counts as a signal |
| t minimum | 3.0 | How strong the evidence must be to validate |
| Minimum cases | 30 | Fewest signals to judge |
| Calibration max (ECE) | 0.05 | How close predicted and actual hit rates must be |
| Stability minimum | 0.6 | Share of folds that must agree |
| Retire after | 2 | Failed runs in a row before retiring |
| Stop mode | Learned | Plan stop = the stop research measured (or Structure) |
| Min plan R | 0 | A TAKE needs the plan's expected R above this |

All values: [Reference · Default settings](manual:ref-settings).

## How it works {#how}

- Each formula scores every closed bar from −100 to +100 with the inputs it used, so any score can be explained.
- **Formula proof** replays every signal on stored history with a stop and two targets (in ATR), costs and slippage,
  then tests it: t-value, years positive, hit rate vs a baseline, calibration, stability across folds.
- Only **Validated** and **Production** formulas can drive decisions.
:::platform
Code: `trading/strategy_lib/` (registry, 81 formulas), `trading/truth.py` (research, statuses), `cockpit_api.py`
(runs, cells, history, add to library). Tables `truth_runs`, `truth_cells`, `sig_definitions`.
:::

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| A formula is missing from Explain | It is neither in your library nor proven on this instrument | Prove it (Formula proof) or add it to your library |
| Run research shows nothing | A run is already running | Wait for the banner |
| Timeframe greyed out | Fewer than 1,000 bars stored | **Load history…** |

## Related {#related}

- [formula-to-live](manual:formula-to-live)
- [page-cockpit](manual:page-cockpit)
- [ref-formulas](manual:ref-formulas)
