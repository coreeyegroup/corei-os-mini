---
id: trading-flow
title: One trade, end to end
group: Guides
audience: everyone
order: 11
code: [backend/src/corei_os_mini/trading/oms.py, backend/src/corei_os_mini/trading/risk.py, backend/src/corei_os_mini/trading/execution.py, backend/src/corei_os_mini/trading/checks.py, backend/src/corei_os_mini/trading/posttrade.py]
updated: 1.47.0
summary: Follow one trade from a price tick to the reconciled report, with every check on the way.
---
# One trade, end to end

> Every trade travels the same road. Each step can stop it, and each step records why.

```flow
title: The road of one trade
Price|collector stores ticks, closes bars -> Features|regime, indicators -> Signal|side, strength, reasons -> Validation|fresh price, spread, session
Decision|target vs position -> Risk|kill switches, limits, size -> Order|NEW → APPROVED -> Dispatcher|to the broker
Fill|price, quantity -> Position and P&L -> Reconciliation|our book vs the broker's -> Reports|journal, TCA, statements
```

## 1 · Price {#price}
The collector receives prices from each broker account, stores them with **source time, receipt time and quality**, and
closes bars (M1 and up). Gaps and frozen prices are flagged. → [Market data](manual:page-market-data)

## 2 · Features and regime {#features}
On every closed bar the intelligence engine computes indicators and the **regime** (trend, range, volatile…) for every
instrument and timeframe. → [Intelligence](manual:page-intelligence)

## 3 · Signal {#signal}
A strategy (or a formula on a cockpit watch) evaluates the new bar once. A change in its target is a **signal**: side,
strength, reasons and the features behind it. → [Signals](manual:page-signals)

## 4 · Validation {#validation}
Before anything else: is the price fresh, is the spread acceptable against volatility (ATR), is the market open, is an
event due, is it a duplicate, is it strong enough? A failed check stops the signal and says which check failed.
The first four (price age, spread, market hours, event) are one shared set: a cockpit plan passes the same four when a
person approves it and when Auto places it (1.47.0). Duplicate and strength belong to strategy signals; validity, bar
age and the watch's state belong to cockpit plans.

## 5 · Decision {#decision}
The target (the latest signal, or N agreeing) is compared with the position held → the order needed (buy, sell, close
or nothing). On the Signal cockpit the **plan** adds entry, stop, targets and the expected R; a plan below the minimum
expected R is skipped (SKIP) and says so.

## 6 · Risk {#risk}

```flow
Kill switches|firm, account, strategy, instrument -> Order sending|real orders on? -> Market and price -> Lot rules -> Limits|tightest wins -> Size|fixed, % of equity with ATR stop, fixed value
```

Any "no" stops the order and is shown with its reason in Risk › Explain a refusal. → [Risk](manual:page-risk)

## 7 · Order {#order}

```flow
NEW -> APPROVED -> SUBMITTED -> ACKNOWLEDGED -> FILLED
SUBMITTED -> UNKNOWN|no answer: look it up, never resend
APPROVED -> REJECTED / CANCELLED / EXPIRED
```

- The **client order ID** comes from the intent, so a repeat is the same order, never a second one.
- **Paper** orders fill at the live bid/ask plus slippage, at once.
- **Real (demo or live)** orders stop at APPROVED. On LIVE with four-eyes, a second person approves. The **dispatcher**
  re-checks kill switches and order sending, pre-checks at the broker, then — with the order locked — runs every risk
  limit again against the book as it is now, the placer's permission and the order's lifetime (1.47.0), records
  SUBMITTED, then sends and records the answer. An order that fails any of these is REJECTED and never sent.

:::warn
An order in **UNKNOWN** is never sent again. COREI asks the broker by its tag; if that cannot answer, a person decides.
:::

## 8 · Fill, position and P&L {#fill}
The fill updates the position in the same transaction. Each order that opened the position with a stop or a target stays visible as its own **entry** (what is left of it, its levels, the fills that closed it), so a plan with two targets closes each part at its own target. When fills confirm the first target, the stop of the part still open is moved once, or a clear manual step is shown ([Signal cockpit](manual:page-cockpit)). P&L is valued at the live mid; equity and drawdown feed back into
risk. Copy links turn a master's fill into followers' orders. → [Portfolio](manual:page-portfolio)

## 9 · Reconciliation and reports {#post-trade}
Every few minutes COREI reads the broker's book and compares it with its own. A fill the broker reports for an order that was already closed here (for example resolved by a person as not filled) is booked on that same order, with a critical alert; nothing is sent again. Differences become **breaks** — shown,
never hidden. The journal, execution quality (TCA) and statements are built from the fills and the broker's deals.
→ [Post-trade](manual:page-post-trade)

## Where to see each step on screen {#where}

| Step | Screen |
|---|---|
| Price, bars, quality | Market data › Table, Quality |
| Regime | Intelligence › Instrument |
| Signals | Signals › Live signal board; Signal cockpit › Instrument cockpit |
| Decisions and plans | Signal cockpit › Decisions; Execution › Decision queue |
| Risk checks | Risk › Risk checks, Explain a refusal |
| Orders and fills | Execution › Orders, Fills, Unknown |
| Positions and P&L | Portfolio › Positions |
| Breaks | Post-trade › Breaks |
