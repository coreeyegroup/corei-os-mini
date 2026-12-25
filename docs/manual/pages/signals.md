---
id: page-signals
title: Signals
group: Pages
view: Signals
audience: everyone
permissions: [strategy.view]
order: 13
code: [ui/src/SignalLibrary.tsx, ui/src/FormulaProof.tsx, ui/src/Proof.tsx, ui/src/calc/GraphWorkbench.tsx, backend/src/corei_os_mini/trading/signal_library.py, backend/src/corei_os_mini/trading/truth.py, backend/src/corei_os_mini/trading/truth_events.py, backend/src/corei_os_mini/trading/truth_stats.py]
updated: 1.47.0
summary: Stage 3 — is there a trade? Every formula's score on every instrument, the proof that it works, and your signal library.
---
# Signals

> Stage 3 of 8. A **signal** is a formula's opinion about one instrument, as a number from −100 (strong short) to +100
> (strong long). This screen shows those numbers, explains each one, and **proves** which formulas deserve to be trusted.

## At a glance {#glance}

Signals answers two different questions. Keep them apart:

| Question | Where | Answer looks like |
|---|---|---|
| **What does the formula say now?** | Dashboard, Live signal board, Explain, Across timeframes | A score, e.g. **+50 → LONG** |
| **Has it worked here before?** | Formula proof, Signal research, Rank every signal | A status and evidence, e.g. **proven · t 4.2** |

```flow
title: From a price bar to a trusted signal
Closed bar|Market data -> Formula|e.g. EMA trend -> Score|−100 … +100 -> Side|LONG, SHORT or FLAT -> Library board|what it says now
Stored history|every closed bar -> Formula proof|each signal replayed as a trade -> Validated|passed all six tests -> Production|approved by a person -> Signal cockpit|may drive a decision
```

:::warn
A strong score is **not** a proven signal. +90 from a formula that has never been proven on this instrument is only a strong
opinion. Look at the proof chip next to the formula.
:::

## The words you need {#words}

| Word | Plain meaning |
|---|---|
| **Formula** | A calculation such as "fast average minus slow average". The platform has 100; 81 of them give a direction and can be signals |
| **Score** | The formula's result on one bar, always −100 … +100, so formulas can be compared |
| **Threshold** | How large the score must be to count as a side. ±20 in the signal library, ±40 in Formula proof |
| **Side** | LONG (score ≥ +threshold), SHORT (score ≤ −threshold), FLAT (between) |
| **Composite** | The average of all your library's scores on one instrument |
| **Agreement** | The share of signals pointing the same way as the composite |
| **Flip** | A signal changing side on a closed bar |
| **ATR** | Average True Range over 14 bars: the normal size of one bar. Used so 10 pips on EURUSD and 80 points on Nifty mean the same |
| **R** | Profit or loss counted in units of risk. Stop hit = −1 R; twice the risk earned = +2 R |
| **t (t-value)** | How unlikely the result is to be luck. Above 3 is strong evidence |
| **Closed bar** | A finished candle. Scores never use the candle still forming |

## Who can do what {#who}

| Action | Who |
|---|---|
| See every section and run Signal research or Rank | Everyone who may see strategies |
| Run Formula proof | Trading operations, risk approver, quant, owner |
| Create, edit, pause or delete a library signal | Risk approver, risk manager, portfolio manager, owner |
| Draw or change a graph | Trading operations, risk approver, quant, owner |
| Approve a graph | Risk approver — and never the person who proposed it |
| Promote a formula to Production; change Proof settings | The platform team's risk approver / administrator (these results are shared by every organisation) |

The server checks this on every action, so a button you should not use is either hidden or refused with the reason.

## Structure {#structure}

:::sections
:::

## Sections {#sections}

### Dashboard {#overview}

**Use it to** see in ten seconds where the strong opinions are. Pick the timeframe at the top left; every number below follows it.

| Tile | Meaning | When to act |
|---|---|---|
| Signals in the library | Active signals, and how many exist in all | — |
| Instruments scored | Instruments with a score on this timeframe | 0 means the intelligence engine has not scored this timeframe |
| Long / Short / Flat | How many scores are beyond their threshold on each side | — |
| Flips in 24 h | Signals that changed side in the last day | Turns amber above 20 per instrument: scores are wobbling |
| Late or stale scores | The bar behind the score is late for its market | Check [Market data](manual:page-market-data); these are shown but left out of the composite |

Below the tiles, three lists:

- **Strongest scores now** — the 12 largest scores on either side. Hover to see the arithmetic.
- **Composite per instrument** — the average score and the agreement. Click an instrument to focus it in every Signals section.
- **Latest flips** — the eight most recent changes of side.

**Too many flips?** Open [Signal library](#library), click **Edit** on the noisy signal and set an **Exit threshold** (for example 10
when the threshold is 20). The side is then held until the score really falls back.

### Live signal board {#board}

**Use it to** compare every instrument with every signal in one table. One row per instrument, one column per signal.

| Control | What it does |
|---|---|
| Timeframe | Which bars the scores are from |
| Instrument or account… | Filters rows by name |
| Every family | Shows one kind of signal only, e.g. Trend or Mean reversion. The composite is then the average of those columns |
| Any composite | Only instruments whose composite is long (≥ +20), short (≤ −20) or flat |
| Sort | Strongest composite first, most agreement first, or by name |

**Colours:** strong at 60 and beyond, medium from 20 to 60, pale below 20; the long and short sides have different colours. The
legend is at the top right.

:::steps
1. Click any score. The formula appears under the table with **this bar's own numbers** in it.
2. Click an instrument's name. It becomes the focus in Explain, Across timeframes, Rank and Correlation.
:::

**Worked example — the composite.** Four signals say +60, +40, −20 and +20.

- Composite = (60 + 40 − 20 + 20) ÷ 4 = **+25**.
- Agreement = 3 of 4 share its sign = **75 %**.

```chart
title: Four signals on one instrument, and their composite
EMA trend | 60
MACD momentum | 40
RSI reversion | -20 | disagrees
Donchian breakout | 20
Composite | 25 | average of the four
```

Scores are recalculated after every closed bar, not on every tick. An empty table means no scores exist yet for that timeframe.

### Signal graphs {#graphs}

**Use it to** see a formula as boxes joined by wires, and to build your own version without writing code. Each box is one step;
values travel left to right. With an instrument chosen, every box shows its value on the bar you select.

| Control | What it does |
|---|---|
| Instrument, timeframe, Bars | Which stored bars the graph runs on |
| Bar slider | Moves back in time; all values follow |
| Canvas / Plain | The drawing, or the same steps as a list |
| Check parity | On a built-in graph: confirms the drawing gives the same results as the platform's code, bar by bar |

Built-in graphs are read-only. To change one, copy it:

```flow
title: The life of your own graph
Copy to change|your own code name -> Draft|edit, Check, Save draft -> Propose|ask for approval -> Approved|by a second person -> Put to use|scores a library signal
Proposed -> Reject|back to draft
Approved -> Retire|no longer offered
```

:::perm strategy.edit
**To make your own version:**

1. Pick a graph on the left and click **Copy to change**; type a code (capitals, digits and `_`).
2. Click a box to change its values. Add boxes from the list and drag wires between ports. A wire that cannot work is refused at once, with the reason.
3. Click **Check**. Fix any error it names.
4. Type a reason (at least 5 characters), then **Save draft** and **Propose**.
:::

:::perm strategy.version.approve
**To approve and use a graph:** open the proposed version, read its result on a real instrument, type a reason and click **Approve**
(you cannot approve your own proposal). Then choose a signal in **Use for signal** and click **Put to use**. From the next bar that
signal is scored by the graph. **Stop** returns it to the library formula.
:::

### Explain an instrument {#explain}

**Use it to** answer "why does it say that?" for one instrument and timeframe. Each formula gets a card:

| Part of the card | Meaning |
|---|---|
| Proof chip | **production**, **proven**, **on watch**, **not proven**, **needs data** or **not measured**, with its t. Click it for the evidence |
| Formula | The equation |
| This bar | The same equation with the last closed bar's numbers |
| Inputs | Each number used, e.g. `ema_fast`, `atr14` |
| Small chart | The last scores, with the threshold as two lines |
| chart with price → | Score and price together over up to 200 bars |

The buttons choose what is listed:

- **All** — everything below.
- **Proven here** — formulas Validated or in Production on exactly this instrument and timeframe, strongest first, even if they are not in your library.
- **My library** — your active signals.
- **Not measured** — never researched here. Run [Formula proof](#proof) for them.

**Worked example.** EMA trend with fast 1.1742, slow 1.1736 and ATR 0.0012:

- Gap between the averages = 0.0006.
- Score = 100 × 0.0006 ÷ (1 × 0.0012) = **+50**.
- +50 is above +20, so the side is **LONG**. In words: the fast average leads by half a normal bar.

:::note
A formula marked **not in my library** is shown for information. The composite counts only your library, so an extra proven formula
never changes the vote by itself. Explain applies only the main threshold; the live board also applies the exit threshold, so the
side can differ while a signal is being held.
:::

### Across timeframes {#timeframes}

**Use it to** check that short and long horizons agree before trusting a signal. Rows are signals, columns are timeframes from M1 to
D1; the first row is the composite of each timeframe with its agreement. Click a cell for its arithmetic.

| What you see | Usual reading |
|---|---|
| All timeframes long | The move is supported at every horizon |
| D1 and H4 long, H1 short | A pullback inside a larger uptrend; many traders wait for H1 to turn |
| H1 long, D1 and H4 short | A move against the larger trend: more likely to fail |
| Mixed, small numbers | No clear direction; standing aside is a decision too |

The line under the table, **All timeframes together**, averages every fresh score. Late or stale scores are left out.

:::warn
This is a reading aid, not proof. Whether "all agree" really pays on your instrument is measured in Formula proof, where **Higher
timeframe** is one of the conditions tested.
:::

### Formula proof {#proof}

**Use it to** find out which formulas really work on an instrument. Every past signal is replayed as a real trade with a stop, two
targets and costs, then judged against chance. This is the most important section of Signals.

```flow
title: What one run does
1 Find signals|score passes ±40 -> 2 Replay each trade|entry at the next bar's open -> 3 Take off costs|spread, slippage, commission -> 4 Compare with random|same bars, either direction -> 5 Six tests -> Status
```

#### How to run it

1. **Instrument** — the list shows how many formulas are already proven on each.
2. **Timeframes** — each tick shows the stored bars. Under 1,000 bars is greyed out; click **Load history…** first.
3. **Formulas** — all signal formulas, only my signal library, or pick (type codes such as `CAMARILLA, CPR`).
4. Click **Run research**. "Started" appears at once and a bar shows the step. Only one run can go at a time.
5. Read the last line: *Done in N s — N proven · N close · N need data*.

#### How one trade is replayed

With the default settings the stop is 1 ATR away, TP1 is 1 ATR and TP2 is 2 ATR. Half the position closes at TP1 and the stop of the
rest moves to the entry price.

```levels
title: A BUY at 1.1000 with ATR 0.0010 (10 pips)
TP2 | 1.1020 | second half closes: +2 R on that half
TP1 | 1.1010 | first half closes: +1 R on that half, stop moves to entry
Entry | 1.1000 | the next bar's open, never the signal bar's close
SL | 1.0990 | the whole position closes: −1 R
```

```chart
title: Result of that trade, after costs of 0.28 R
unit:  R
TP1 then TP2 | 1.22 | 0.5 × 1 + 0.5 × 2 − 0.28
TP1, then back to entry | 0.22 | 0.5 × 1 + 0 − 0.28
Stop first | -1.28 | −1 − 0.28
```

Costs here are a 0.6 pip spread plus 1 basis point of slippage each way. **On short timeframes the ATR is small, so the same cost
eats a larger part of R** — the usual reason a formula that looks good on M5 is not proven.

If one bar touches both the stop and a target, the stop is assumed to come first. The result is never flattered.

#### The six tests

A formula becomes **Validated** only if it passes **all** of them:

| Test | Default | What it protects you from |
|---|---|---|
| Independent cases | at least 30 | Judging from a handful of trades. Overlapping trades count as part of one case |
| Edge over random, after costs | above 0 R | A formula no better than guessing |
| t-value | at least 3.0 | A lucky streak |
| False-discovery q | at most 0.10 | Testing many formulas until one looks good by chance |
| Calibration error | at most 0.05 | Predicted chances that do not match what happened |
| Years with a positive edge | at least 60 % | A formula that worked in one year only |

**Worked example.** Edge +0.05 R, t 3.2, q 0.01, 80 % of years positive, but calibration error 0.054. Five tests pass, one misses by
0.004. Result: **Candidate**, listed under *Close to passing* with "calibration error 0.054 above 0.05".

#### What each result group asks of you

| Group | Status | Do this |
|---|---|---|
| Proven, waiting for approval | Validated | Read the card; ask for promotion |
| In use (Production) | Production | Nothing. It may drive decisions |
| On watch | Watch | Do not rely on it; it has stopped voting |
| Close to passing | Candidate | Wait for more history. Do not loosen the tests to force it through |
| Not proven | Candidate or Retired | Ignore it here; it may still work on another instrument |
| Need data … | Needs data | 19 of the 81 formulas need data that is not collected, such as a second symbol |

#### How a status changes

```flow
Candidate -> Validated|passes all six tests -> Production|a person promotes it
Validated or Production -> Watch|fails a run, or live results drift -> Validated|passes again
Watch -> Retired|fails the next run too -> Candidate|only a person can reset it
```

A Production formula that goes to Watch and recovers returns to **Validated**, not Production: a person must approve it again.

#### Reading the formula card

| On the card | Read it as |
|---|---|
| TP1 before SL against Random baseline | The hit rate and what guessing gives. Look at the difference, not the hit rate alone |
| Edge (R) | Average extra profit per trade over random, after costs |
| Prior, Borrowed | How far the number leans on similar instruments. High borrowed means few cases of its own |
| Learned stop and targets | The stop that 80 % of winners never reached, and typical best moves |
| When it works / fails | Conditions with better or worse results, e.g. session or volatility |
| By year | The edge each year. One great year and several poor ones is a warning |
| Live | Real results since, against what was predicted |

:::perm strategy.version.approve
**Promote:** open a Validated card, type a reason (at least 5 characters) and click **Promote to Production**. **Put on Watch** and
**Retire** stop it voting and turn AUTO watches that use it back to ASK. **Reset to Candidate** lets a retired formula be tested again.
Each step is recorded in *Status history*.

**Add to my library** adds the formula exactly as it was proven: default values, threshold 40. A second add is refused.
:::

:::note
Proof results are shared by the whole installation, so the card's buttons work only for the platform's own organisation. In another
organisation, ask the platform team to promote; to put a proven formula on your board, use [Signal library](#library) › **+ New signal**
with its default values and threshold 40.
:::

### Signal research {#research}

**Use it to** ask a lighter question about one formula with **your own** values: does a higher score come before a higher return? No
stop or target is involved, so it is quick, and useful while you are tuning.

| Field | Meaning | Start with |
|---|---|---|
| Instrument, Timeframe | Which stored bars | The one you trade |
| Signal formula and its values | What to test; empty means the default | Defaults |
| Threshold | The score that counts as a side | 20 |
| Exit threshold | Hold a side until the score falls below this | Empty |
| Days of history | How far back | 180, or more for H4 and D1 |
| Horizons | How many bars ahead to look, up to 8 numbers | 1, 2, 5, 10, 20 |

Results, in the order to read them:

| Result | Good sign |
|---|---|
| Verdict | **PREDICTIVE**; WEAK means a hint; NO_EDGE means none |
| Net edge | Above 0: the average move beats the spread |
| Out of sample IC | Same sign as IC. It is measured on the last 30 % of bars |
| IC | 0.03 or more. It is how well the ranking of scores matches the ranking of returns; 0.02–0.05 is already useful |
| IC t-stat | 2 or more |
| Quintiles | Bars rise from left (lowest scores) to right (highest) |

**Worked example — why overlap matters.** IC 0.06 on 2,000 bars looks strong looking 1 bar ahead: t = 2.69. Looking 10 bars ahead, the
returns overlap, so only 2,000 ÷ 10 = 200 are independent and the same IC gives t = 0.85: not evidence. The platform makes this
correction for you.

:::note
PREDICTIVE here is not the same as **proven**. Only Formula proof tests a tradable stop, targets, costs and several years.
:::

### Rank every signal {#rank}

**Use it to** test all your active library signals on the same bars and list the strongest first, for example when choosing what to
combine in a strategy.

1. Choose the instrument and timeframe.
2. Set **Days** (180 is a fair start) and **Horizons**.
3. Click **Rank every signal**.

| Column | Read it as |
|---|---|
| Proof | The long-history status from Formula proof. Trust this over the ranking |
| Verdict, Best horizon | The short test's result, and the number of bars ahead where it was strongest |
| Net edge (bp) | Average move minus the spread, in hundredths of a percent. Must be above 0 |
| OOS IC | The result on the last 30 % of bars. Must keep its sign |
| Coverage | Share of bars where the signal takes a side |
| Turnover | How much the score moves per bar. High turnover costs more in spread |

:::warn
**Beware of luck.** 12 signals × 5 horizons is 60 tests; about 3 of them will show t ≥ 2 by chance alone. The amber line under the table
gives this number for your run. Prefer signals that are PREDICTIVE on more than one instrument **and** proven in the Proof column.
:::

### Signal correlation {#correlation}

**Use it to** avoid counting the same opinion twice. Each cell compares two signals' scores on the same bars, from −1 to +1.

| Value | Meaning | What to do |
|---|---|---|
| +0.8 and above | They say the same thing | Keep one |
| +0.5 to +0.8 | Closely related | Give them less weight together |
| −0.2 to +0.2 | Independent | A good pair to combine |
| −0.5 and below | They usually disagree | Useful for balance; often trend against reversion |

**Redundant pairs**, listed under the table, are those at 0.8 or beyond in either direction. A cell shows **–** when fewer than 20 bars
have both scores.

**Example.** EMA trend, SMA trend and MACD all follow the trend. If all three are long you do not have three confirmations; you have
one, heard three times. The Signal cockpit handles this for you by grouping formulas whose average correlation is 0.7 or more and
letting **one** speak per group. In your own strategy blends you must do it yourself.

### Signal flips {#flips}

**Use it to** see when a signal changed its mind. Every change of side on a closed bar is one row: the bar, the signal, the instrument,
from → to, and the score before and after. Filter by timeframe or by signal; the newest 300 are shown.

| Pattern | Likely reason | What to do |
|---|---|---|
| FLAT → LONG → FLAT → LONG, again and again | The score wobbles around the threshold | Add an exit threshold in Signal library |
| LONG → SHORT in one bar | A sudden move, or a very fast formula | Check the bar in Market data; use slower values |
| No flips for days | A slow formula, or no new bars | Check the bar times on the Dashboard |

**Worked example — the exit threshold.** Scores on eight bars: 15, 22, 18, 12, 8, −5, −21, −12, with threshold 20.

| Setting | Side on each bar | Flips |
|---|---|---|
| No exit threshold | flat, **long**, flat, flat, flat, flat, **short**, flat | 4 |
| Exit threshold 10 | flat, **long, long, long**, flat, flat, **short, short** | 3 |

With the exit threshold the long lasts three bars instead of one: fewer entries, less spread paid.

### Proof settings {#proof-settings}

**Use it to** see exactly how formulas are tested. These settings are shared by the whole installation, and changing one changes every
result at the next run. Each save needs a reason, makes a new version and is audited.

The groups **Combination Brain**, **Plan** and **Live truth** are explained in [Signal cockpit › Research settings](manual:page-cockpit#settings).
From 1.47.0 the **Plan** group has two more settings that change no test result: `max bar age` (a plan on a bar older than this is never
placed) and `order lifetime` (whether a plan's orders end with the plan). A value outside its allowed range is refused with the name of
the field.

| Setting | Default | Allowed | Meaning, and what happens if you raise it |
|---|---|---|---|
| sl atr | 1.0 | 0.2–10 | Stop distance in ATR. Wider: fewer stops, larger loss each |
| tp1 atr / tp2 atr | 1.0 / 2.0 | 0.2–20 / 0.3–40 | Target distances. Further: reached less often, pays more |
| partial | 0.5 | 0–1 | Share closed at TP1 |
| breakeven | on | on / off | Move the stop to entry after TP1 |
| atr period | 14 | 2–200 | Bars in the ATR |
| horizon | M15 32, H1 24, H4 20, D1 15 | per timeframe | A trade still open after this many bars closes at market |
| slippage bps | 1.0 | 0–500 | Cost per side in hundredths of a percent. Stricter |
| commission bps | 0.0 | 0–500 | Commission. **Set it for your broker**, or results look too good |
| threshold | 40 | 1–99 | Score that opens a tested trade. Fewer, stronger signals |
| buckets | 50, 70, 90 | list | Strength steps used to compare weak and strong signals |
| path | strength, market state, volatility, session | list | The order of conditions used for "in conditions like now" |
| event window hours | 2.0 | 0–72 | How close to a news event counts as "near news" |
| prior strength | 20 | 0–1000 | How strongly small samples are pulled to the average. More cautious |
| folds / embargo bars | 5 / 10 | 3–20 / 0–1000 | How the out-of-sample test is cut, and the gap between training and test |
| min cases | 30 | 5–10,000 | Fewest independent cases. Stricter |
| t min | 3.0 | 0–10 | Evidence needed. Stricter |
| fdr q | 0.10 | 0–1 | Accepted share of false discoveries. Raising it is **looser** |
| ece max | 0.05 | 0–1 | Accepted calibration error. Raising it is **looser** |
| stability min | 0.6 | 0–1 | Share of years that must be positive. Stricter |
| retire after | 2 | 1–50 | Failed runs in a row before a formula retires |
| enabled, run hour utc | on, 22 | 0–23 | The nightly run: 22:00 UTC is 03:30 in India |
| timeframes | M15, H1, H4, D1 | list | What the nightly run tests |
| max instruments | 10 | 1–200 | Most instruments in one nightly run |
| history bars | 0 | 0–1,000,000 | 0 means every stored bar |

**Worked example — prior strength.** A formula wins 6 of 10. The raw rate is 60 %, but with prior strength 20 it is reported as
(6 + 20 × 0.5) ÷ (10 + 20) = **53.3 %**. After 330 wins in 600 it is reported as **54.8 %** against a raw 55 %: with enough evidence the
number speaks for itself.

:::warn
Never lower **t min** or raise **ece max** to get one formula through. You would loosen the test for all 81 formulas on every
instrument, and more of what passes would be luck.
:::

### Signal library {#library}

**Use it to** decide which signals your board scores. 12 are built in; you can add any of the 81 signal formulas whose data is
collected, with your own values.

| Field | Meaning | Rules |
|---|---|---|
| Code | Short name used everywhere | Capitals, digits and `_`, 2–40 characters |
| Formula and its values | What is calculated | Values are checked against each formula's allowed range |
| Threshold | Score that counts as a side | 1–99, default 20 |
| Exit threshold | Hold the side until the score falls below this | Must be lower than the threshold; empty means the same |
| Status | ACTIVE is scored; PAUSED is not | — |
| Timeframes scored | Where it is calculated | M5, M15, H1, H4 and D1 by default |
| Reason | Why you made the change | At least 5 characters; kept in the audit log |

:::perm strategy.version.approve
**To add a signal:** click **+ New signal**, choose the formula, adjust its values, set the threshold, type a reason, **Save**. Scores
appear at the next engine run.

**To change one:** click **Edit**. A change starts a new version and clears that signal's current scores until the next run.

**To stop one:** click **Pause**. Built-in signals can be tuned or paused, never deleted; your own can be deleted.
:::

:::tip
The library's threshold (20) is for **watching**; Formula proof uses 40 because it tests **trading**. To see on the board exactly what
was proven, set the threshold to 40 (**Add to my library** on the formula card does it for you).
:::

### Calculations & formulas {#formulas}

**Use it to** look up the exact equation behind any number in Signals. Type in the search box to filter by name, equation or note.

| Column | Content |
|---|---|
| Calculation | Its name. **as a graph ↗** opens it as boxes and wires, where you can try your own numbers |
| Formula | The equation, as the code computes it |
| Inputs, notes | What each symbol means |
| Code | Where it lives, for developers |

The five calculations worth knowing by heart:

| Calculation | Equation |
|---|---|
| Side | LONG if score ≥ +threshold; SHORT if ≤ −threshold; else FLAT |
| Composite | sum of the scores ÷ number of signals |
| Trend score | 100 × (fast average − slow average) ÷ ATR, limited to ±100 |
| Reversion score | 2 × (50 − RSI): RSI 30 gives +40, RSI 70 gives −40 |
| Expected result | average R of all replayed trades, after costs |

Every formula with its default values and ranges is in [Reference · Formulas](manual:ref-formulas).

## Workflows {#workflows}

### Morning check (2 minutes) {#wf-morning}
1. **Dashboard**: choose your timeframe. Are late or stale scores 0?
2. Read **Composite per instrument** from the top; click the first that interests you.
3. **Across timeframes**: do H4 and D1 agree?
4. **Explain an instrument** → **Proven here**: is a proven formula on that side?
5. If yes, open it in the [Signal cockpit](manual:page-cockpit) for the plan. If no, leave it.

### Prove an instrument for the first time {#wf-prove}
1. **Formula proof**: choose it. If timeframes are greyed out, **Load history…** and come back when the backfill is done.
2. Tick H1 and H4 first: fewer costs in R, more dependable results.
3. **Run research**, then open each card under *Proven, waiting for approval*.
4. Check **By year** and **Edge** on the card, then have it promoted.
5. Continue with [From formula to live trade](manual:formula-to-live).

### Tune a noisy signal {#wf-tune}
1. **Signal flips**: filter by the signal and count.
2. **Signal research**: test the same formula with an exit threshold; compare Net edge and Turnover.
3. **Signal library** → **Edit**: save the better values with your reason.

## How it works {#how}

- After each closed bar the **intelligence engine** scores every active library signal on every collected instrument and stores the latest score, its inputs and any flip.
- **Formula proof** uses its own replay on all stored history. Library scores and proof results never overwrite each other.
- Rates are shrunk towards the average of the same formula on similar instruments, so "5 out of 5" is never shown as 100 %.
- Calibration is tested out of sample: each period is predicted only from trades that ended before it began.

:::platform
| Part | Code | Tables |
|---|---|---|
| Library, board, explain, research | `trading/signal_library.py`, routes in `trading_api.py` | `sig_definitions`, `sig_live`, `sig_events` |
| Formula registry | `trading/strategy_lib/` | — |
| Proof: events and replay | `trading/truth_events.py` | — |
| Proof: conditions, statistics | `trading/truth_context.py`, `trading/truth_stats.py` | — |
| Proof: runs, statuses, settings | `trading/truth.py`, routes in `cockpit_api.py` | `truth_runs`, `truth_cells`, `truth_status_log`, `truth_live`, `truth_settings` |
| Graphs | `calc/` | `calc_graphs`, `calc_graph_versions`, `calc_bindings` |

A run is a thread in the API process; a second is refused while one is `RUNNING`, for up to 6 hours.
:::

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| "No scores on H1 yet" | The engine has not scored this timeframe | Check the instrument has a collection plan; check Market intelligence › Engine settings |
| A formula I expect is missing in Explain | Not in your library and not proven here | Run Formula proof, or add it in Signal library |
| Timeframe greyed out in Formula proof | Under 1,000 stored bars | **Load history…** |
| "A research run is already going" | One run at a time | Wait for the result line |
| Nothing is proven | Normal: most formulas do not beat costs | Try H1 or H4, load more history, look at *Close to passing* |
| Proven yesterday, not today | It failed the newest run and is On watch | It recovers if it passes again; do not trade it meanwhile |
| "Only N complete bars stored" in research | Under 60 bars in the window | Widen the days or backfill |
| "… needs data the platform does not collect yet" | The formula needs, say, a second symbol | Choose another formula |

## Related {#related}

- [Signal cockpit](manual:page-cockpit) — turns proven signals into one decision with a plan
- [From formula to live trade](manual:formula-to-live) — the whole path, step by step
- [Strategies](manual:page-strategies) — combine signals into a strategy
- [Reference · Formulas](manual:ref-formulas) — every formula, its values and data
