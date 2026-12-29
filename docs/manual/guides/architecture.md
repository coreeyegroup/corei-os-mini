---
id: architecture
title: Architecture — how COREI is built
group: Guides
audience: everyone
order: 10
code: [backend/src/corei_os_mini/api.py, scripts/deploy-workstation.py, docs/ARCHITECTURE.md]
updated: 1.44.0
summary: The parts of the platform, how data moves between them, and the rules every part follows.
---
# Architecture — how COREI is built

> One application with clear modules, one database, a few background services. Simple to run on one server,
> strict about money, time and audit.

## The big picture {#big-picture}

```flow
title: From your browser to the broker
Browser|the workstation screens -> Cloudflare|secure connection -> Caddy|web server, serves the screens -> COREI API|FastAPI, every rule and check
COREI API -> PostgreSQL|one database, every record -> Background services|collector, intelligence, risk
COREI API -> Broker connections|MT5 bridge, Upstox, FIX, crypto venues
```

| Part | What it is | What it does |
|---|---|---|
| Workstation (screens) | A web application (React) | Everything you see; it only asks the API and draws the answer |
| API | One Python application (FastAPI) | Every check, calculation and record change; one permission per action |
| Database | PostgreSQL | Every record: market data, signals, orders, fills, audit; row-level security per organisation |
| Background services | Processes on the server | Collect prices, compute intelligence, watch risk, send notifications, run research |
| Broker connections | Adapters | Speak each broker's language: MT5 through the terminal bridge, Upstox API, FIX, Binance, Bybit, IBKR |

## The eight stages and who owns what {#stages}

Each stage answers one question, **owns** one kind of record (only it writes them) and hands one thing to the next.

| # | Stage | Answers | Owns | Screen |
|---|---|---|---|---|
| 1 | Market data | What is the market doing, from which source, can we trust it? | ticks, bars, quality | [Market data](manual:page-market-data) |
| 2 | Market intelligence | What state is each market in? | features, regimes, screens | [Intelligence](manual:page-intelligence) |
| 3 | Signals | Is there a trade? | signals, formula proof (truth) | [Signals](manual:page-signals), [Signal cockpit](manual:page-cockpit) |
| 4 | Strategies | Which rules run where, are they working? | versions, deployments, backtests, research | [Strategies](manual:page-strategies), [Strategy Studio](manual:page-studio) |
| 5 | Risk | Allowed? How big? What could we lose? | limits, kill switches, risk events | [Risk](manual:page-risk) |
| 6 | Portfolio | What do we hold, what is it worth? | positions, equity, allocations | [Portfolio](manual:page-portfolio) |
| 7 | Execution | How does an order reach the broker, what happened? | orders, order events, fills | [Execution](manual:page-execution) |
| 8 | Post-trade | Does our record match the broker's? What did it cost? | broker book, breaks, reconciliation | [Post-trade](manual:page-post-trade) |

Across all stages: **Setup** (providers, servers, accounts, instruments), **Access** (organisations, people, roles,
permissions), **Monitor** (problems and health) and the **audit log**.

## Organisations and isolation {#organisations}

Two row rules protect every record: the **organisation** rule (a request sees its own organisation), and since 1.48.0 the **account** rule (a person whose grants name accounts sees only those). The account rule can only narrow. The order engine is the one place that reads past it, after it has confirmed the person's right to the account, because risk limits add up the whole organisation.

```tree
Platform (the developer team that runs this installation)
  Organisation — a firm (many people, roles, approvals) or an individual (one person, family or delegates)
    People — each with roles (what they may do) and scope (which accounts)
      Accounts — paper, demo or live, at a broker
        Strategies, signals, orders, positions — always belong to one organisation
```

- Every organisation's records are separated in the database (row-level security). One organisation never sees another's.
- A firm can move to its own schema or its own database (isolation tiers) without changing anything else.
- The developer team enters an organisation only with a reason, and every entry is logged.

## Rules every part follows {#rules}

| Rule | Why | How |
|---|---|---|
| Exact numbers for money | No rounding drift in prices, quantities, P&L | Decimal / NUMERIC everywhere money is involved |
| Market time, not the clock | Same data → same decision, every time | Decisions on closed bars and quote times |
| One owner per record | No two places that disagree | Only the owning stage writes; others read |
| Audit in the same transaction | A change and its record cannot separate | Every change writes its audit row together |
| Risk can always say no | Safety first | Kill switches and limits checked before any order; reasons always named |
| Unknown is a state | Never double-send money | An order with no answer is looked up, never resent |
| Paper, demo and live are separate | No accident with real money | Separate accounts, flags and approvals; live off by default |

## Background work {#background}

| Job | What it does | Where it runs |
|---|---|---|
| Market-data collector | Stores prices and closes bars; nightly gap scan and archive | Its own service |
| Intelligence engine | Features and regimes for every instrument and timeframe, every minute | Its own service when switched on (recommended), else inside the API |
| Risk monitor | Watches limits, exposure and trading states | Its own service when switched on (recommended), else inside the API |
| Strategy monitor | Live strategy metrics and drift | Inside the API |
| Dispatcher | Sends approved real orders to brokers and records the answer | Inside the API |
| Notifications | Telegram and e-mail to each person | Inside the API |
| Research (formula proof) | Tests every formula on stored history | On demand and nightly |

Only one process at a time does each job (a **lease**). Infrastructure › Health › Background jobs shows where each runs.

:::platform
## For the platform team: code map {#code-map}

| Area | Code (backend/src/corei_os_mini) | Screens (ui/src) |
|---|---|---|
| Market data | `md/` (collector, lease, archive, gaps) | `MarketData.tsx` |
| Intelligence | `intel/engine.py` | `Intelligence.tsx` |
| Signals & proof | `trading/signals.py`, `trading/truth.py`, `trading/strategy_lib/` | `TradingViews.tsx`, `SignalLibrary.tsx`, `FormulaProof.tsx`, `Cockpit.tsx` |
| Strategies | `strategy_registry.py`, `runtime.py`, `backtest.py`, `stratintel/`, `studio/` | `TradingViews.tsx`, `StrategyStudio.tsx` |
| Risk | `trading/risk.py`, `riskintel/` | `TradingViews.tsx` |
| Execution | `trading/oms.py`, `execution.py`, `brokers.py`, `venues.py` | `TradingViews.tsx` |
| Post-trade | `trading/posttrade.py` | `TradingExtras.tsx` |
| Access | `access/`, `access_api.py`, `operator_auth.py` | `Access*.tsx` |
| System | `infra.py`, `responsiveness.py`, `manual.py` | `Infrastructure.tsx`, `Manual.tsx` |

Services on the server: `corei-os-mini-workstation` (API), `corei-os-mini-collector`, `corei-os-mini-intel`,
`corei-os-mini-risk`, Caddy, PostgreSQL, cloudflared. The [Operations runbook](manual:operations-runbook) explains
each and how to update. Every table, route and job is listed in the Reference pages, generated from the code.
:::
