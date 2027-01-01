---
id: page-cockpit
title: Signal cockpit
group: Pages
view: Cockpit
audience: everyone
permissions: [strategy.view]
order: 14
code: [ui/src/Cockpit.tsx, ui/src/FormulaProof.tsx, backend/src/corei_os_mini/cockpit_api.py, backend/src/corei_os_mini/trading/cockpit.py, backend/src/corei_os_mini/trading/brain.py, backend/src/corei_os_mini/trading/truth.py, backend/src/corei_os_mini/trading/checks.py]
updated: 1.50.0
summary: One instrument, one decision — take it or skip it, why, and the exact plan; then watch it and approve it.
---
# Signal cockpit

> The cockpit turns many proven formulas into **one decision** for one instrument: **TAKE**, **SKIP** or **ABSTAIN** — with the
> reasons, the entry, the stop, two targets and the size.

## At a glance {#glance}

```flow
title: From many formulas to one trade
81 signal formulas|score the last closed bar -> Proven only|Validated or Production -> Grouped|look-alikes share one vote -> Filtered|proven in conditions like now? -> Combined|weights, second opinion
Combined -> Decision|TAKE, SKIP or ABSTAIN -> Plan|entry, stop, TP1, TP2, size -> Your control|Show, Ask or Auto -> Risk checks|can always refuse -> Order
```

| Signals screen | Signal cockpit |
|---|---|
| What does each formula say? Is it proven? | What do the proven ones say **together**, and what exactly is the trade? |
| Any instrument, any formula | One instrument and timeframe at a time |
| No orders | Can hold a plan for your approval, or place it |

:::note
**SKIP is the normal answer.** Most bars offer nothing worth the risk. A cockpit that skips all day is doing its job.
:::

## The words you need {#words}

| Word | Plain meaning |
|---|---|
| **Brain** | The part that combines the proven formulas into one decision |
| **View** | One independent opinion: a group of look-alike formulas represented by its best member |
| **Eligible** | Validated or in Production on this instrument and timeframe |
| **Muted** | An eligible view that is not allowed to vote now, with the reason shown |
| **Random baseline** | How often guessing would reach TP1 on the same bars |
| **Edge** | The decision's probability minus the baseline, in percentage points (pp) |
| **Expected R** | The plan's average result per trade over past signals, in units of risk, after costs |
| **Watch** | An instruction to decide on every new closed bar of one instrument and timeframe |
| **Research-only** | A decision that used unproven or hand-picked formulas. It is shown but can never be placed |

## Who can do what {#who}

| Action | Who |
|---|---|
| See decisions, plans, watches and settings | Everyone who may see strategies |
| Start research | Trading operations, risk approver, quant, owner |
| Create, change or delete a watch; **Decide now** | Trading operations, risk manager, owner |
| **Approve** or **Reject** a plan | Trading operations, trader, owner |
| Change research settings | Administrator of the platform's organisation |
| Promote a formula to Production | Risk approver of the platform's organisation |

Risk checks and kill switches apply to everyone, whatever their role.

## Structure {#structure}

:::sections
:::

## Sections {#sections}

### Instrument cockpit {#instrument}

**Use it to** judge one instrument now. Choose the instrument and timeframe; the first calculation takes about 5–10 seconds.

#### Controls

| Control | What it does | Advice |
|---|---|---|
| Instrument, Timeframe | What to judge. The list shows how many formulas are proven | Start with one that says "N proven" |
| include candidates | Lets unproven formulas speak too | For study only: the result becomes research-only |
| Manual pick | Uses only the formulas you type | Also research-only |
| Orders to | The account used to calculate size | Choose a paper account first |
| Book | **paper** or **broker**: the size uses that book's own equity and open positions, never the whole account's | The book your watch will use |
| Risk % | Share of equity lost if the stop is hit (up to 5) | 0.5 is the default |
| Research this instrument | Runs Formula proof here | When nothing is proven yet |
| Watch (ask me) | Creates a watch in Ask mode with these choices | After you agree with a few decisions |

#### How the decision is made

:::steps
1. **Only proven formulas may speak.** Candidates, Watch and Retired are left out.
2. **Look-alikes are grouped.** Formulas whose scores move together (average correlation 0.7 or more) share one vote, so five trend formulas do not count five times.
3. **Each view must be proven in today's conditions.** It is muted if it has fewer than 10 cases in this market state, or if its chance now is not above random.
4. **Disagreement stops the trade.** If one view gives long at least 55 %, another gives short at least 55 %, and they are within 6 points, the answer is **ABSTAIN**.
5. **Votes are weighted** by recent and long-run edge. No view may hold more than 40 %.
6. **A second opinion** — a small model trained on past signals — is used only if it beat the simple average on the newest 30 % of them.
7. **TAKE needs all of this:** probability at least 55 %, an edge above random, room in the currency budget, and a plan with a positive expected result.
:::

#### Reading the decision

| On screen | Meaning | Good sign |
|---|---|---|
| probability | Chance that TP1 is reached before the stop | 55 % or more |
| random baseline | What guessing gives here | Well below the probability |
| edge | The difference between the two | Several points |
| size × | How much of your normal risk to use | 1.00 is full; 0 means none |
| confidence | How much rests on this instrument's own cases | High; low means it leans on similar instruments |
| N independent views of 81 | How many different opinions really exist | — |
| Speaks? | **yes**, or why the view is muted | — |
| Contributions | How many points each view and condition adds or removes | — |
| What would change it | The change that would turn the answer around | Tells you what to wait for |
| Probability of backtest overfitting | Chance that the selection rule itself is luck | Low |

#### Reading the plan

```levels
title: Example plan — BUY EURUSD H1, ATR 0.0012
TP2 | 1.1766 | 2.0 ATR away: closes the second half
TP1 | 1.1754 | 1.0 ATR away: closes the first half, then the stop belongs at entry
Entry | 1.1742 | market: near the last close
SL | 1.1730 | 1.0 ATR away: closes everything
```

| Level | Where it comes from |
|---|---|
| Entry | The last close (MARKET), or the formula's own line if the entry setting is LIMIT_LINE |
| SL | The stop research measured: 80 % of past winners never went further against you |
| TP1 | The typical best move of past signals, or the previous high or low if that is closer |
| TP2 | A larger past move, or the next level ahead; always at least 1.2 × TP1 |
| Expected R | All past signals of these views, replayed at exactly these distances |

If the expected R is not above the minimum (0 by default), TAKE becomes **SKIP** and says so: *"this plan's own expected result is
−0.450 R a trade"*. A 55 % hit rate still loses money when the stop is much wider than the target.

#### Worked example — the size

Account 1,000 USD, risk 0.5 %, probability 60 %, average win equal to average loss, confidence 75 %, stop 12 pips.

| Step | Calculation | Result |
|---|---|---|
| Strength of the bet | the same as the reference bet at 60 % | 1.00 |
| Size multiplier | 1.00 × 75 % confidence | × 0.75 |
| Money at risk | 1,000 × 0.5 % × 0.75 | 3.75 USD |
| Loss per lot at the stop | 0.0012 × 100,000 | 120 USD |
| Quantity | 3.75 ÷ 120 = 0.031, rounded **down** to the lot step | 0.03 lots |
| Two orders | half to TP1, rounded down; the rest to TP2 | 0.01 + 0.02 |

On paper each of the two orders is closed at its own target and for its own quantity (Portfolio › Positions › Entries). Before 1.48.0 the whole paper position closed at TP1.

```chart
title: Size multiplier for different probabilities (win = loss)
57 %, confidence 75 % | 0.525
60 %, confidence 75 % | 0.75
64 %, confidence 90 % | 0.9 | never above 1.0
```

The size is then cut to your quantity limits. If the result is below the smallest order, the plan says *"no trade at this risk"*.
**Currency budget:** with three open trades already against the dollar, a fourth is refused; the note names the currency.

#### Below the plan

- **Chart** — arrows are past signals: ✓ TP1, ✓✓ TP2, ✗ stop. Lines are the current plan.
- **Every formula** — all 81 with score, status and evidence. Sort by edge, probability, strength or number. Click a row for its card, which is explained in [Signals › Formula proof](manual:page-signals#proof).
- **Filters now** — conditions such as choppiness, for information.

### Decisions {#decisions}

**Use it to** approve or reject plans, and to look back. Each watch writes one row for every closed bar.

| State | Meaning | Your move |
|---|---|---|
| Pending | A TAKE waiting for you | **Approve** or **Reject** before it expires |
| Shown | A TAKE from a Show watch, a paused watch, or research-only | Information. A Show plan can be approved by hand while it is valid |
| Placed | Orders were sent to the order engine | Follow it in Execution › Orders |
| Rejected | A person said no | — |
| Expired | Its validity ended, or its bar was too old | Nothing. The chance has passed |
| Superseded | The watch was changed after the plan was made | Nothing. The watch decides again on the next bar |
| Failed | The order engine or risk refused every order | Read the reason; see Risk › Explain a refusal |
| Skipped | The Brain said SKIP or ABSTAIN | Read *Why* to learn what was missing |

:::perm trading.order.place
**To approve a plan:**

1. Set **State** to *pending* (the default).
2. Check the bar time first, then side, entry, SL and TP1. Is the price still near the entry?
3. Check **Size** and the account beside it.
4. Type a reason and click **Approve**. One or two orders are placed, each with its stop and target.
5. Confirm in [Execution](manual:page-execution) that the orders are filled or working.

**Reject** also takes a reason. Your rejections are worth reviewing later: were they right?
:::

**How long is a plan valid?** Three bars after the signal bar by default: an H1 plan from the 10:00 bar expires at 14:00.
Pending and Shown plans both expire then.

#### What is checked when a plan is placed (1.47.0)

The same check runs when you click **Approve** and when an Auto watch places by itself. If one line fails, nothing is
placed and the reason is shown and kept in the plan's history.

| Check | Refused when | What happens to the plan |
|---|---|---|
| Validity | The plan's valid time has passed | Becomes **Expired** |
| Bar age | Its bar closed more than `max bar age` bars ago (default 2) | Becomes **Expired** |
| Watch unchanged | The account, the paper or broker book, the symbol, the timeframe, the risk % or the pick was changed after the plan was made | Becomes **Superseded** |
| Watch active | The watch is paused | Stays open; resume the watch to place it |
| Permission | The person approving — or, for Auto, the person who last saved the watch — may not trade this account, market or size now | Stays open; a person who may trade it can approve |
| Live price | No price, or older than the limit in Trading settings | Stays open; it can pass later |
| Spread | Wider than the limit in Trading settings | Stays open |
| Market hours | The market is closed | Stays open |
| Event window | "Block on event" is on and an event is near | Stays open |

After this check the order engine still runs every risk limit and kill switch, as for any order.

**A plan remembers what it was made for.** Each plan stores the watch revision, the account, the paper or broker book,
the instrument and the risk %. When you save a watch with one of these changed, its open plans become **Superseded**
at once, with your name and reason. A pause does not supersede: the plan waits.

**Example.** An H1 plan from the 10:00 bar on account VTM_A, paper book. At 11:20 you edit the watch to the broker
book. The plan becomes Superseded "order mode changed". The 11:00 bar's decision at 12:00 is made for the broker book.

#### History of one plan

Click **History** on any row. It lists every change, oldest first: generated, attempted, refused (with the reason),
placed or partial (with the order numbers), expired, superseded, rejected, TP1 or stop seen on a bar, **TP1 filled** (with
the exit fills), the stop **moved**, **to do by hand**, **refused**, **not answered**, **confirmed** or **left**, and what became of its
orders afterwards: **order refused** (refused when it was to be sent) and **order ended** (its lifetime ended). Each
line names who or what did it: a person, `cockpit loop`, `auto (name)` or `order engine`. Under the list: the valid time, when its orders end, and the
watch revision it was made for.

**Partial:** one order of the plan was accepted and the other was refused by risk. The plan shows Placed, the reason
names the refused order, and both orders are linked in the history.

#### When do the orders of a plan end?

By default with the plan: an order still working when the plan's valid time passes is cancelled (paper: expired;
broker: cancelled at the broker and confirmed there). Setting `order lifetime` = GTC keeps the old behaviour: the order
follows its own time in force. This matters for `entry` = LIMIT_LINE, where the order can wait at a price.

#### Protection after TP1

When the first target of a two-order plan is reached, the stop of the order still open is moved for you, once.

- **Only fills count.** A bar touching TP1 is written into the history as "seen on the bar; not an exit until a fill confirms it". Nothing is moved for it. The step is taken when the first order is completely closed by take-profit fills.
- **Where the stop goes.** To the open order's own entry price (`tp1_stop_basis` = `ENTRY`, the default), or to that price plus the entry's cost counted twice (`ENTRY_PLUS_COSTS`). Rounded to the instrument's tick, never on the losing side. A stop that is already at or beyond that price is left alone.
- **How it is done, and what you see.** The panel **Protection after TP1** above the decisions lists the steps that need you; **Show all steps** lists every step with the fills it rests on.

| Outcome | When | What you do |
|---|---|---|
| **Stop moved** | Paper, or a broker whose stops COREI watches itself; or the broker accepted an amendment of a working order | Nothing |
| **To do by hand** | The broker holds the stop of a filled position and this connection cannot change it (MT5 today); or `tp1_stop` = `ALERT` | Move the stop at the broker, click **I moved the stop…**, give the stop you now see there and a reason |
| **Refused by the broker** | The broker said no to the amendment | Move it by hand as above, or **Leave as it is…** with a reason |
| **No answer from the broker yet** | The amendment was sent and not answered. It is never sent twice. COREI looks the order up and the step then becomes moved or refused | Wait, or act at the broker and confirm |
| **Moved by a person** / **Left as it is** | You closed the step | Nothing. Your reason and the stop you saw are in the history |

:::warn
A step **to do by hand**, **refused** or **without an answer** means the open order still carries its old stop. You get one alert. Confirming needs the right to trade that account.
:::

`tp1_stop` = `ALERT` (Research settings › Plan) keeps the behaviour before 1.48.0: an alert and a manual step, nothing is moved.

After **Approve** the message tells what became of each order in plain words: filled, partly filled, sent and working, accepted and waiting to be sent, held for a second person, refused by the risk check, outcome unknown. When every order was refused the message is an error and the plan is **Failed**, never "placed".

**Run the loop now** makes all watches decide at once and expires old plans; normally this happens every minute by itself.
Run by hand it **evaluates only**: it never places an order, even for an Auto watch and even when the runtime is on.
A plan Auto would have placed is held as Pending for your approval, and the message says so.

### Research factory {#research}

**Use it to** run Formula proof without leaving the cockpit. It is **the same page** as Signals › Formula proof: same runs, results and
buttons. The full explanation is in [Signals › Formula proof](manual:page-signals#proof).

| Part | Use |
|---|---|
| 1 · Pick what to test | Instrument, timeframes with enough history, formulas |
| 2 · Run | Starts one run; shows progress and the result line |
| 3 · Results | Cards grouped by what to do next |
| Every run and every cell (advanced) | All past runs, and every formula × instrument × timeframe with filters |

**In the advanced part**, a *cell* is one formula on one instrument and timeframe. Filter by status, timeframe, symbol or formula, and
click a row for its card. The last column says exactly which test was missed.

**What runs by itself.** Every night at 22:00 UTC (03:30 in India) the factory tests all signal formulas on up to 10 instruments with a
collection plan, on M15, H1, H4 and D1. You only need a manual run for a new instrument, a new timeframe, or after loading history.

| Trigger | Meaning |
|---|---|
| manual | A person clicked Run |
| nightly | The scheduled run, started by *factory* |

Read **Errors** after a run: one formula that cannot be calculated never stops the others, but it is listed here.

### Watches {#watches}

**Use it to** let the cockpit work while you do something else. A watch makes the full decision on every new closed bar of one instrument
and timeframe.

| Mode | On a TAKE | Use it when |
|---|---|---|
| **Show (alert only)** | Alerts you; places nothing | You are getting to know the instrument |
| **Ask (approve each)** | Holds the plan and alerts you | Normal use |
| **Auto (place)** | Places it if every condition below holds | After a good record on paper |

#### Fields

| Field | Meaning | Advice |
|---|---|---|
| Instrument, Timeframe | What to watch; one watch for each pair | Must have at least one proven formula |
| Orders to | The account that receives orders | Paper first. Without it, nothing can be sized or placed |
| Pick | Proven views (Brain), or my own formulas | Proven views |
| include candidates | Adds unproven formulas | Leave off; decisions become research-only |
| Risk % | Above 0, up to 5 | 0.5 |
| Order mode | **paper**, or **broker** for real orders | paper |
| Status | ACTIVE or PAUSED | Pause instead of deleting to keep the record |

:::perm strategy.run.activate|trading.order.place
**To add a watch:** fill in the form under the table, type a reason of at least 5 characters and click **Add watch**. **Edit** opens an
existing one; save it with **Save watch**. **Decide now** judges the last closed bar at once and **evaluates only**: it never places an
order. The message tells you the decision and why nothing was placed. On a paused watch the plan is Shown and cannot be approved until
you resume the watch. Two quick clicks give one decision. A watch that has already placed orders cannot be deleted, only paused, so its
history stays complete.

**Changing a watch closes its open plans** when you change the account, the book (paper or broker), the symbol, the timeframe, the
risk % or the pick. They become Superseded with your reason. Changing only the mode or pausing does not.
:::

#### When Auto is allowed

All of these must be true, or saving is refused with the list of what is missing:

- Pick is *proven views*, without candidates.
- An account is chosen.
- At least one formula here is in **Production**.
- For **broker** orders: at least 20 finished live decisions, not drifting below their predictions.

Then, on each trade, **every** view that votes must be in Production. Otherwise that plan is held for approval instead.

#### When Auto stops itself

Auto drops back to Ask if a formula it uses is moved to Watch or Retired, or if live results fall clearly below the prediction.

**Worked example.** 20 decisions, each predicted at 55 %, so about 11 should reach TP1.

| TP1 reached | z | Result |
|---|---|---|
| 6 of 20 | −2.25 | Below expectation, still within the alarm line of −2.5 |
| 5 of 20 | −2.70 | Past the alarm: Auto becomes Ask, and the reason is written on the watch |

The **Live** column shows this record, e.g. `6/20 vs 11 (z -2.247)`.

:::warn
Auto with **broker** orders trades real money on a live account without asking. Your live-trading switch, limits and four-eyes rules still
apply. Move one step at a time: paper + Ask → paper + Auto → demo + Ask → live + Ask.
:::

### Research settings {#settings}

**Use it to** see how the Brain and the plan behave. The page is the same as Signals › Proof settings. The groups *Trade replay*,
*Events*, *Context*, *Estimation and validation* and *Factory* are explained in
[Signals › Proof settings](manual:page-signals#proof-settings).

**Combination Brain**

| Setting | Default | Meaning, and what a higher value does |
|---|---|---|
| brain statuses | Validated, Production | Who may vote. Production only is stricter |
| cluster corr | 0.7 | Similarity at which formulas share one vote. Higher: more separate views |
| cluster window | 500 | Bars used to compare them |
| min regime cases | 10 | Cases a view needs in today's market state. Higher: more muting |
| conflict min p | 0.55 | Chance both sides need before it counts as a conflict |
| conflict margin | 0.06 | How close they must be. Higher: more ABSTAIN |
| weight cap | 0.4 | Largest share for one view |
| weight halflife | 50 | Signals after which older results count half. Higher: slower to adapt |
| weight shrink | 0.5 | 1 uses only the long-run edge, 0 only the recent edge |
| take p | 0.55 | Probability needed for TAKE. Higher: fewer, better trades |
| size cap | 1.0 | Largest size multiplier |
| kelly fraction | 0.25 | Stored, but not used by today's size calculation: changing it has no effect |
| currency budget | 3 | Open trades allowed in the same direction of one currency |
| top k | 1, 2, 3, 5 | Numbers of views tried when testing the selection rule |
| meta l2, meta min events | 1.0, 30 | Caution of the second opinion, and past signals it needs |

**Plan**

| Setting | Default | Meaning |
|---|---|---|
| entry | MARKET | Or LIMIT_LINE: wait at the formula's own price line |
| sl mode | LEARNED | The stop research measured. STRUCTURE uses the recent swing high or low |
| min plan r | 0.0 | A TAKE needs an expected R above this. 0.05 is stricter |
| valid bars | 3 | How long a plan can be approved |
| max bar age | 2 | A plan whose bar closed more than this many bars ago is never placed. A decision made on such a bar is recorded as Expired |
| order lifetime | PLAN | PLAN: the orders end when the plan's valid time ends. GTC: they follow their own time in force |
| valuation max age min | 60 | The size uses the book's equity. When the oldest price behind it is older than this many minutes, the size line says so. 0 = never asked |
| valuation stale | WARN | WARN: the size is still computed, with the note. REFUSE: no size until the prices are fresh |
| structure bars | 20 | Bars used to find the recent swing |
| sl min atr / sl max atr | 0.5 / 3.0 | Tightest and widest stop allowed |

**Live truth:** *live min* (20) is the number of finished live decisions before drift is judged; *live z alarm* (2.5) is how far below the
prediction counts as drift. **Evidence grades:** *grade overrides* replaces a formula's grade, e.g. `{"CPR": "B"}`.

:::perm org.settings.edit
**To change a setting:** edit the value (lists are written like `["H1","H4"]`), type a reason and click **Save settings**. If someone else
saved meanwhile you are asked to reload. Change **one** setting at a time and compare the next run, or you will not know what helped.
:::

### Evidence grades {#grades}

**Use it to** see how much outside research supports each formula, before looking at your own results.

| Grade | Meaning | Signal formulas |
|---|---|---|
| **A** | Supported by published, peer-reviewed or institutional research; the source is named | 11 |
| **B** | Widely used by practitioners; no study of this exact rule | 53 |
| **C** | A popular pattern without solid evidence | 17 |

```chart
title: The 81 signal formulas by evidence grade
A | 11 | e.g. time-series momentum, 52-week high, turtle breakout
B | 53 | e.g. EMA trend, RSI reversion
C | 17 | e.g. Camarilla, CPR, triangle breakout
```

**How to use a grade.** It tells you what to expect, not what to trade:

| Grade | Proven on your instrument? | Sensible view |
|---|---|---|
| A | Yes | The strongest case: two independent sources agree |
| A | No | Good idea, wrong market or timeframe. Do not trade it here |
| C | Yes | Your data supports it. Start small and watch the live results closely |
| C | No | Leave it |

The grade never changes a decision: the Brain uses only measured results. The table lists all 100 formulas, including filters and sizing
rules that never vote.

## Workflows {#workflows}

### Your first decision {#wf-first}
1. **Instrument cockpit**: choose an instrument that shows "N proven".
2. Choose your paper account under **Orders to** and leave the risk at 0.5.
3. Read the coloured word first: TAKE, SKIP or ABSTAIN.
4. Read the reasons underneath, then **What would change it**.
5. If TAKE, read the plan from entry to TP2 and look at the past arrows on the chart. Would you accept this trade?
6. Do this for a few days before creating a watch.

### Set up a paper watch {#wf-watch}
1. In the instrument cockpit, check the account and risk, then click **Watch (ask me)**.
2. Connect Telegram or e-mail in [Access › My notifications](app:Access/notifications) so an alert reaches you.
3. When it does, open **Decisions** and approve or reject with a reason.
4. After about 20 finished decisions, open **Watches** and read the **Live** column.

### Learn from skipped trades {#wf-skips}
1. **Decisions** → State *skipped*.
2. Count the reasons. "Not proven in this market state" needs more history; "expected result … not above" means costs or a poor stop.
3. Do not lower **take p** to get more trades. Add instruments or timeframes instead.

## How it works {#how}

- Everything is calculated from **closed bars**, so the same bar always gives the same decision.
- The probability starts from the formula's own rate and is narrowed by strength, market state, volatility and session, borrowing from the wider average when cases are few.
- Weights and the second opinion use only signals from **before** the moment they judge.
- Orders go only through the normal order engine, with the same risk checks as any order. The same plan can never create a second order.
- Every probability shown is stored, compared later with what happened, and used to detect drift.

:::platform
| Part | Code | Tables |
|---|---|---|
| Screen | `ui/src/Cockpit.tsx`, `FormulaProof.tsx` | — |
| View, plan, watches, decisions, loop | `trading/cockpit.py` | `cockpit_watches`, `cockpit_decisions` |
| Brain | `trading/brain.py` | — |
| Probabilities, live check, drift | `trading/truth.py` | `truth_cells`, `truth_live` |
| Routes | `cockpit_api.py` | — |

The runtime calls `cockpit.tick` every minute; live results and drift are checked every 5 minutes. A watch is recalculated only when a new
bar can have closed. Settings, cell status and the manual loop are limited to the platform's organisation (`access/gate.py`).
:::

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| "no formula is Production or Validated on this instrument…" | Nothing is proven here yet | **Research this instrument**, or choose another timeframe |
| "at least 50 are needed" | Too few stored bars | Backfill in Market data |
| Always SKIP: "no proven view speaks in conditions like now" | Views are muted | Read *Speaks?* for each view; often the market state is new for them |
| TAKE turned into SKIP: "this plan's own expected result…" | The stop is wide or costs are high for the target | Correct behaviour. Try a higher timeframe |
| "choose the account the orders go to" | No account selected | Set **Orders to** |
| "below the smallest order … no trade at this risk" | The account is too small for this stop | A larger account or a tighter instrument. Do not simply raise the risk |
| "AUTO is not allowed yet: …" | A condition is missing | The message lists each one |
| Approve is refused: "research-only" | Candidates or a manual pick were used | Remove them from the watch |
| Watch does nothing | No new closed bar, or it is PAUSED | Check its status and Market data |
| "Not placed: OLD_BAR …" or a decision born Expired | The newest stored bar is old: the feed was quiet or the loop was down | Check Market data; the next fresh bar decides again |
| "Not placed: EXPIRED …" | The plan's valid time passed | Nothing; wait for the next decision |
| "Not placed: WATCH_CHANGED …" / state Superseded | The watch was edited after the plan was made | Nothing; the watch decides again on the next bar |
| "Not placed: WATCH_PAUSED …" | The watch is paused | Resume it (Edit › Status ACTIVE), then approve |
| "Not placed: STALE_PRICE / NO_PRICE / MARKET_CLOSED / SPREAD_TOO_WIDE / EVENT_RISK" | The shared pre-trade checks | The plan stays open; approve again when the condition is gone and the plan is still valid |
| Decide now placed nothing on an Auto watch | Manual buttons evaluate only | Approve the Pending plan in Decisions |
| Size differs between paper and broker | Each book has its own equity and positions | Correct. The size line names the book and the valuation time |
| "cut to … the paper book already holds …" | A max position limit: only the room left in that book is offered | Correct. Close part of the position or raise the limit in Risk › Limits |
| "… valuation uses a price N min old" | A holding of that book has an old price | Check Market data › Feeds. To get no size on old prices: Settings › Plan › valuation stale = REFUSE |
| "Not placed: PERMISSION …" (or Auto did not place: PERMISSION) | The approver, or the person an Auto watch acts for, lost access to the account or market | Access › People. Another permitted person can approve; for Auto, a permitted person saves the watch again |
| "… holding(s) of the paper book cannot be valued … size not computed" | A position of that book has no price or exchange rate | Portfolio › Positions shows which; fix the price source or the rate |
| "this instrument and timeframe is already watched" | One watch per pair | Edit the existing one |

## Related {#related}

- [Signals](manual:page-signals) — scores, proof and the signal library
- [From formula to live trade](manual:formula-to-live) — the whole path
- [Execution](manual:page-execution) — what happens to an approved plan
- [Risk](manual:page-risk) — why an order can be refused

### Who can press what (1.50.0) {#who-buttons}
**Promote to Production**, **Add to my library**, **Research this instrument** and **Watch (ask me)** are shown when the server would accept the click for your login, like **Approve** and **Reject** since 1.48.0. The list of such controls is in Guides › Roles › Buttons that follow the server's own check.
