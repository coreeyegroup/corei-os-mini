---
id: page-option-chain
title: Option chain
group: Pages
view: Option chain
audience: everyone
order: 12
code: [ui/src/OptionChain.tsx, ui/src/OptionsCockpit.tsx, backend/src/corei_os_mini/oc/]
updated: 1.44.0
summary: Indian F&O option chain with COREI intelligence: walls, gamma, build-ups, participants, strategy builder and order checks.
---
# Option chain

> Indian F&O option chain with COREI intelligence: walls, gamma, build-ups, participants, strategy builder and order checks.

## At a glance {#glance}

The option chain answers **"what is the options market implying, and what would this position do?"** for Indian F&O.

- **Left bar:** Option chain · open it: [Option chain](app:Option%20chain)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone with access to an Indian F&O account (Upstox).

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Option chain {#chain}
Calls and puts by strike with OI bars, change in OI, build-up tags, COREI vs broker IV and greeks — updated on a timer; click an LTP to check an order.

### Option chain intelligence {#intel}
What the chain implies: score with its components, regime, levels, gamma map, build-ups, unusual volume, data quality and how it has done.

### Strategy builder {#builder}
Legs from templates or the chain: exact expiry payoff, breakevens, max profit and loss, net premium; model curve by date and IV, probability of profit, greeks and the 1σ/2σ range.

### Charts and history {#charts}
OI, change in OI, gamma and IV smile by strike; term structure across expiries; spot vs walls, score, PCR and ATM IV over stored reads.

### Participant OI {#participants}
FII, DII, Pro and Client index futures and options positions from the NSE daily file.

### Rules and contracts {#rules}
Dated exchange rules (lot, expiry weekday, freeze) and the broker contract master.

### Calculations {#formulas}
How every number on this screen is calculated, and its limits.

## Workflows {#workflows}

### Read the chain {#read}
1. Pick the underlying and expiry (nearest by default).
2. Read calls and puts by strike: OI bars, change in OI, build-up tags, IV and greeks.
3. Open **Option chain intelligence** for the score, levels and gamma map.

### Build and check a position {#build}
1. Open **Strategy builder**; add legs from a template or by clicking the chain.
2. Read payoff, breakevens, max profit and loss, probability of profit.
3. Click an LTP to **check an order** (lot size, freeze quantity, margin) before sending it from Execution.

## Related {#related}

- [page-execution](manual:page-execution)
- [page-risk](manual:page-risk)
