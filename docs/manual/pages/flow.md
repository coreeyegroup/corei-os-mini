---
id: page-flow
title: Calculation flow
group: Pages
view: Flow
audience: everyone
order: 21
code: [ui/src/FlowView.tsx, ui/src/calc/]
updated: 1.50.0
summary: How every number on the platform is calculated — the platform flow, every formula, bar-by-bar graphs.
---
# Calculation flow

> How every number on the platform is calculated — the platform flow, every formula, bar-by-bar graphs.

## At a glance {#glance}

Calculation flow answers **"how exactly was this number calculated?"** for any formula on the platform.

- **Left bar:** Flow · open it: [Calculation flow](app:Flow)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone. In **Calculation graphs**, **Approve**, **Retire** and **Stop** (a binding) are shown when the server would accept the click for your login (1.50.0; Guides › Roles).

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Platform flow {#flow}
The whole platform as one workflow: Market data → Features → Signals → Strategy → Risk → Portfolio → Execution → Post-trade, every calculation a node, live values on one instrument.

### Every formula {#formulas}
Every calculation of every stage as its own graph: inputs → steps → result; type numbers into the inputs and see each step worked out.

### Bar-by-bar graphs {#graphs}
Executable graphs that run on stored bars: every node\

## Related {#related}

- [page-signals](manual:page-signals)
- [ref-formulas](manual:ref-formulas)
