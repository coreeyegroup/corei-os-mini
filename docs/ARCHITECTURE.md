# COREI-OS-MINI · How the system is built

COREI turns market data into controlled trades in **eight stages**. Each stage answers one question, owns one kind of
record and hands one thing to the next. Setup feeds every stage; Monitor and the audit log watch every stage.

```
            SETUP: providers · accounts · servers · bridge nodes · instruments · strategies · deployments
               │
 1 Market data ─► 2 Market intelligence ─► 3 Signals ─► 5 Risk ─► 7 Execution ─► 6 Portfolio ─► 8 Post-trade
   ticks, bars      features, regimes         ▲  intents     sized      orders, fills     positions,      reconciliation,
   quality          screens, calendar         │             approval                     P&L, equity     costs, audit
                                         4 Strategies ◄──────────────────────────────── (P&L and exposure feed back into risk)
                                           runtime, backtest
               │
            MONITOR: problems, health, alerts · AUDIT: every change, password use, approval and order event
```

| # | Stage | Question | Owns | Code | Screen |
|---|---|---|---|---|---|
| 1 | Market data | What is the market doing, from which source, can we trust it? | ticks, bars, quality | `md/` | Market data |
| 2 | Market intelligence | What state is each market in? | features, regimes, screens | `intel/` | Intelligence |
| 3 | Signal intelligence | Is there a trade? | signals, intents | `trading/signals.py` | Signals |
| 4 | Strategy intelligence | Which rules run where, are they working? Where is each strategy, what is missing, is it still working? | versions, deployments, runtime, backtests, optimisations, drift, strategy cases and gates, research runs, live metrics, decision traces, challengers, allocations | `strategy_registry.py`, `trading/algorithms.py`, `runtime.py`, `backtest.py`, `optimise.py`, `strategy_health.py`, `stratintel/*` (cases, gates, definitions, research, live, portfolio, options, explain), `studio/*` (definition, views and AI drafting, research jobs, service, structures through the order engine with triggers, runs — the one run service, context features, contract rolls) | Strategy Studio (one strategy, seven stages), Strategies (the book) |
| 5 | Risk intelligence | Allowed? How big? Exposure? What could we lose? How close are we? What happens next? | limits, kill switches, trading states, utilisation, risk events, playbooks and actions, cases, profiles, budgets, model runs, reports, stress scenarios, SPAN parameters, order-book depth | `trading/risk.py`, `var.py`, `riskintel/*` (monitor, states, playbooks, whatif, models, analytics, span, depth, correlation, graphs) | Risk |
| 6 | Portfolio intelligence | What do we hold, what is it worth, how is capital split? | positions, equity, partitions, copy links | `trading/portfolio.py`, `partitions.py`, `copytrade.py` | Portfolio |
| 7 | Execution intelligence | How does an order reach the broker, what happened? | orders, order events, fills | `trading/oms.py`, `execution.py`, `adapters.py`, `brokers.py` (MT5 bridge, Upstox), `venues.py` (Binance, Bybit, IBKR, FIX orders, 1.34.0), `routing.py` | Orders |
| 8 | Post-trade | Does our record match the broker's? What did it cost? | broker book and deals, breaks, recon runs | `trading/posttrade.py` | Post-trade |
| — | Access (all stages) | Who is acting, for which organisation, with which permission? | organisations (individual or firm), memberships, role grants with scope and end date, separation of duties, delegations, platform (developer) roles, access log, consents; row-level security on every organisation table; one permission per endpoint (permission map); codes per organisation; isolation tiers (own schema / dedicated database: pause, copy, verify, switch, rollback); person limits (order value, daily loss, live, markets) | `access/` (routes, tiers, people), `access_api.py`, `sql/105`–`108` | Access (Team, person page, Roles, Approvals, Settings, New organisation, organisation page), organisation switcher, permission map, isolation tiers |

## One trade, end to end

1. The collector stores ticks and closes bars (source time, receipt time, quality).
2. The feature engine computes indicators and the regime on each closed bar.
3. The runtime evaluates each active deployment on its newly closed bar (once per bar); a change in the strategy's
   target is a **signal** (side, strength, reasons, the features behind it).
4. **Validation**: fresh price, spread against ATR, market open, event risk, duplicate, minimum strength.
5. **Decision**: the target (latest signal, or N agreeing) against the position held → the order needed.
6. **Risk**: kill switches → order sending (real orders) → market and price → lot rules → limits (tightest of firm,
   account, strategy, instrument, deployment); sizing (fixed, % of equity with an ATR stop, fixed value).
7. **Order engine**: client order ID from the intent (a repeat is the same order); NEW → APPROVED → SUBMITTED →
   ACKNOWLEDGED → FILLED, or REJECTED / CANCELLED / EXPIRED / UNKNOWN; every change is an append-only event.
8. **Paper** fills at the live bid/ask plus slippage, in the same transaction. **Real (demo or live)**: the order stops
   at APPROVED (held for a second person on LIVE when four-eyes applies); the **dispatcher** re-checks kill switches
   and order sending, pre-checks at the broker, commits SUBMITTED, then sends — MT5 through the terminal bridge (routes
   in priority order), Upstox through its API, and (1.34.0) Binance, Bybit, Interactive Brokers and FIX order venues —
   and records the answer: fills per deal, ACKNOWLEDGED, REJECTED, or
   UNKNOWN when no answer came. UNKNOWN and working orders are looked up by their tag; nothing is ever sent twice.
9. **Portfolio** updates the position in the fill's transaction; P&L at the live mid; equity and drawdown feed risk;
   copy links turn a master fill into follower orders; partitions and weights set the next order's size.
10. **Post-trade** reads the broker's book every few minutes and reconciles it with COREI's — differences are raised
   as breaks, never hidden; TCA, journal and statements are built from the fills and the broker's deals.

## Rules every stage follows

- One owner per record; others read it.
- Decisions on market time (closed bars, quote times) → the same data gives the same decision.
- Exact numbers (NUMERIC / Decimal) for prices, quantities, P&L and exposure.
- Audit in the same transaction; order events append-only.
- Risk can always say no; every refusal names its reasons.
- UNKNOWN is a state, resolved by a check or a person, never by sending again.
- Paper first; real orders need an account that can take them, the environment's order-sending switch (off by
  default) and, on LIVE, a second person for manual orders.
- A broker call never holds a database transaction; SUBMITTED is on record before anything is sent.
- Every stage screen: Overview · Work · Monitor · Configure, plus its stage map; plain words; blocked actions say why.

## Where things run

| Process | What | Where |
|---|---|---|
| Workstation API (`corei-os-mini-workstation`) | All screens and APIs; the feature engine and the trading cycle (every minute); the order dispatcher and broker look-ups (every 2 s); reconciliation (every few minutes) | COREI server |
| Collector (`corei-os-mini-collector`) | Market data from MT5 (bridge, EA push, SDK), Upstox, FIX | COREI server |
| Nightly jobs | Archive, verify, backup | COREI server |
| MT5 bridge nodes | Official MT5 terminals behind TLS + token, a terminal pool; market data, account reads and (0.43+) orders | Windows VPS / PC |
| PostgreSQL | Every record | COREI server |


### Connector deployment

The standard workstation uses native systemd units for the API, collector and scheduled jobs. Its PostgreSQL and Caddy services stay on their documented hosts. Connect an MT5 terminal through the TLS bridge on a dedicated Windows PC or VPS when the deployment calls for an external terminal. Keep the bridge port scoped to the approved workstation, pin the certificate and keep its token in the approved credential store.

| Connector option | Classification | Where to qualify it |
|---|---|---|
| External Windows terminal bridge | Standard external-terminal topology | Confirm account, environment, route order, firewall scope, certificate pin and capacity with the [MT5 terminal bridge guide](MT5_TERMINAL_BRIDGE.md). |
| Direct SDK, terminal push and host Wine | Available connector alternatives with separate requirements | Verify their supported capabilities and the broker's current build against the approved account. MetaQuotes documents the terminal on [Windows](https://www.metatrader5.com/en/terminal/help/start_advanced/installation) and [Wine](https://www.metatrader5.com/en/terminal/help/start_advanced/install_linux). |
| `connectors/mt5-docker` and `scripts/use-mt5-docker.sh` | Optional legacy connector assets. Use only under a separately approved topology exception. | The helper builds a container and switches the account route. Qualify the container image, network binding, persistent volumes, terminal updates, credential custody, capacity, failover and rollback before approving that change. |

Record the release, API and collector unit states, PostgreSQL and Caddy topology, network listeners and actual connector routes for the deployed accounts. The standard installer must leave containerized MT5 outside the deployment. The configured connector capabilities and account routes must match those approved for the environment. Use the [recovery qualification procedure](UPDATER.md#recovery-qualification) to check ambiguous orders and route loss.
