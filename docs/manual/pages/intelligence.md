---
id: page-intelligence
title: Market intelligence
group: Pages
view: Intelligence
audience: everyone
order: 11
code: [ui/src/Intelligence.tsx, backend/src/corei_os_mini/intel/]
updated: 1.44.0
summary: Stage 2: features, regimes, screens, correlation, sessions and rules — the state of every market.
---
# Market intelligence

> Stage 2: features, regimes, screens, correlation, sessions and rules — the state of every market.

## At a glance {#glance}

Market intelligence answers **"what state is each market in?"** — trend or range, how volatile, how it moves with others — from the closed bars of Stage 1.

```flow
Closed bars -> Features|EMA, RSI, ATR, volume… -> Regime|trend, range, volatile -> Screener|ranked for attention -> Rules & alerts
```

- **Left bar:** Intelligence · open it: [Market intelligence](app:Intelligence)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone. Changing engine settings, indicators and rules needs a trading or admin role.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Dashboard {#dashboard}
Coverage, regime mix per timeframe, what needs history (one click, or all at once), top attention, biggest moves, events and fired rules.

### Screener {#screener}
Every collected instrument ranked for attention, from the shared feature store (closed bars). Choose the columns: trend, momentum, volatility, volume, cost, feed quality and your own indicators.

### Instrument {#instrument}
One instrument across every timeframe: regime and the reasons, every feature (standard and custom) on the chosen timeframe, chart with price, EMAs, Bollinger, volume and RSI; CSV of the history.

### Sources {#sources}
One instrument from every broker account side by side: price, deviation from the other sources, spread, feed quality, latency; the cheapest, fastest and cleanest source.

### Correlation {#correlation}
How the collected instruments move together (correlation of returns), per timeframe and window.

### Currency strength {#strength}
Currency strength: each currency's average move against the others, from every FX pair collected.

### Sessions {#sessions}
Which trading centres are open now, overlaps, rollover and the weekend close, and the next changes.

### Select & compare {#compare}
Choose sources and instruments, compare them side by side, chart and overlay sources. Data comes from Stage 1 · Market data.

### Watchlists {#watchlists}
Named groups of instruments across brokers and accounts; filter the screener and scope rules with them.

### Rules & alerts {#rules}
Conditions on any feature, against a number or another feature (EMA 9 crosses above EMA 21, RSI below 30, regime becomes trend…), checked on every closed bar; fired rules and alerts.

### Calendar {#calendar}
Economic events and holidays (add or import CSV); high-impact events flag event risk on the instruments in those currencies.

### Indicators {#indicators}
The standard set every screen shares, and your own indicators with the lengths each strategy needs (EMA 9/21, Bollinger 20/2.5, MACD 8/21/5…), per timeframe.

### Engine settings {#settings}
The feature engine: on or paused, how often it runs, which timeframes, which instruments, how long history is kept, the event-risk window.

### Calculations & formulas {#formulas}
Every feature and regime formula (EMA, RSI, ATR, Bollinger, ADX, efficiency ratio, volatility, MACD, stochastic, Donchian, z-score, VWAP, OBV, regime, attention) with its value on the instrument you choose.

### Calculation graphs {#graphs}
Features as calculation graphs (n8n-style): every step with its value on the chosen bar; draft your own, check, propose and approve.

## Workflows {#workflows}

### Find instruments worth attention {#screen}
1. Open **Intelligence › Screener**.
2. Choose the columns (trend, momentum, volatility, cost, feed quality, your indicators) and sort.
3. Click an instrument to open **Instrument** with every timeframe.

### Set an alert {#alert}
1. Open **Rules & alerts**, click **New rule**.
2. Write the condition (for example *EMA 9 crosses above EMA 21*, *RSI below 30*), choose instruments or a watchlist.
3. Save. It is checked on every closed bar; fired rules notify you.

## How it works {#how}

- The engine runs every minute over every instrument and timeframe and writes a **snapshot** per closed bar.
- It should run as its own service (`COREI_INTEL_SERVICE=on`) so pages stay fast.
:::platform
Code: `intel/engine.py` (lease `intelligence-engine`), tables `intel_snapshot`, `intel_watchlists`, rules. Settings in
Reference › Default settings › Intelligence engine.
:::

## Related {#related}

- [page-market-data](manual:page-market-data)
- [page-signals](manual:page-signals)
