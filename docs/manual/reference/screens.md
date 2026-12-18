---
id: ref-screens
title: Reference · Screens and sections
group: Reference
audience: everyone
order: 1
generated: true
---
# Reference · Screens and sections

> Written by `scripts/docs_generate.py` from the code on every release. Do not edit by hand: change the code and run the script.

Every item of the left bar, in its order, with the sections inside it and the one-line hint each section shows behind its ⓘ. Sections built at run time (from your data) are listed on each page of the manual under "On screen now".

## Overview

Sections are built at run time; see the page of the manual for this item.

## Command

| Section id | Section | What it is for |
|---|---|---|
| `attention` | Needs attention | What needs action first, across every account you may see |
| `person` | By person | Each holder, their accounts and everything on them |
| `broker` | By broker | Brokers, connections, logins, feeds and their accounts |
| `strategy` | By strategy | Strategy runs and cockpit watches across accounts |
| `risk` | By risk | Every limit used, per account: amber at 80 %, red at 100 % |
| `execution` | By execution | One order blotter across accounts: unknown first |
| `views` | Saved views | Your views and the ones shared with you |

## My Workspaces

Sections are built at run time; see the page of the manual for this item.

## Market data

| Section id | Section | What it is for |
|---|---|---|
| `workspace` | All panels | Every item of market data on one page — sources, live table, plans, quality, events, backfill, controls, archive — each opens and closes. |
| `dashboard` | Dashboard | Stage 1 · collect and watch: workspaces › sources › instruments. Add instruments per source, pause, backfill, details. Comparing and charting across sources is Stage 2 · Market intelligence. |
| `live` | Table | Latest price per account and symbol, its age and quality, and each collector. |
| `plans` | Collection plans | What is collected, from which account, when, and how long it is kept. |
| `backfill` | Backfill | Fetch bars from the broker’s history. Live bars are never overwritten. |
| `quality` | Quality | Latency, gaps, frozen prices, spreads, spikes and deviation from other sources — compare brokers. |
| `gaps` | Gaps & collector | Nightly scan: minutes the market was open with no stored bar, and their backfill. Which collector holds the lease. |
| `events` | Events | Outages, gaps, feed switches, backfills, archive, fingerprint checks, backups and disk. |
| `formulas` | Calculations & formulas | How bars, latency, the feed quality score, spikes and deviation are calculated. |
| `controls` | Controls | Pause collection for everything or one account. Separate from order sending. |
| `archive` | Archive | History files with fingerprints, and backups. Query history under Infrastructure › History. |

## Intelligence

| Section id | Section | What it is for |
|---|---|---|
| `workspace` | All panels | Every panel of market intelligence on one page — dashboard, screener, analysis, monitors and settings — each opens and closes. |
| `dashboard` | Dashboard | Coverage, regime mix per timeframe, what needs history (one click, or all at once), top attention, biggest moves, events and fired rules. |
| `screener` | Screener | Every collected instrument ranked for attention, from the shared feature store (closed bars). Choose the columns: trend, momentum, volatility, volume, cost, feed quality and your own indicators. |
| `instrument` | Instrument | One instrument across every timeframe: regime and the reasons, every feature (standard and custom) on the chosen timeframe, chart with price, EMAs, Bollinger, volume and RSI; CSV of the history. |
| `sources` | Sources | One instrument from every broker account side by side: price, deviation from the other sources, spread, feed quality, latency; the cheapest, fastest and cleanest source. |
| `correlation` | Correlation | How the collected instruments move together (correlation of returns), per timeframe and window. |
| `strength` | Currency strength | Currency strength: each currency's average move against the others, from every FX pair collected. |
| `sessions` | Sessions | Which trading centres are open now, overlaps, rollover and the weekend close, and the next changes. |
| `compare` | Select & compare | Choose sources and instruments, compare them side by side, chart and overlay sources. Data comes from Stage 1 · Market data. |
| `watchlists` | Watchlists | Named groups of instruments across brokers and accounts; filter the screener and scope rules with them. |
| `rules` | Rules & alerts | Conditions on any feature, against a number or another feature (EMA 9 crosses above EMA 21, RSI below 30, regime becomes trend…), checked on every closed bar; fired rules and alerts. |
| `calendar` | Calendar | Economic events and holidays (add or import CSV); high-impact events flag event risk on the instruments in those currencies. |
| `indicators` | Indicators | The standard set every screen shares, and your own indicators with the lengths each strategy needs (EMA 9/21, Bollinger 20/2.5, MACD 8/21/5…), per timeframe. |
| `settings` | Engine settings | The feature engine: on or paused, how often it runs, which timeframes, which instruments, how long history is kept, the event-risk window. |
| `formulas` | Calculations & formulas | Every feature and regime formula (EMA, RSI, ATR, Bollinger, ADX, efficiency ratio, volatility, MACD, stochastic, Donchian, z-score, VWAP, OBV, regime, attention) with its value on the instrument you choose. |
| `graphs` | Calculation graphs | Features as calculation graphs (n8n-style): every step with its value on the chosen bar; draft your own, check, propose and approve. |
| `stage` | Stage map | What this stage does, its components and how far each is built. |

## Option chain

| Section id | Section | What it is for |
|---|---|---|
| `chain` | Option chain | Calls and puts by strike with OI bars, change in OI, build-up tags, COREI vs broker IV and greeks — updated on a timer; click an LTP to check an order. |
| `intel` | Option chain intelligence | What the chain implies: score with its components, regime, levels, gamma map, build-ups, unusual volume, data quality and how it has done. |
| `builder` | Strategy builder | Legs from templates or the chain: exact expiry payoff, breakevens, max profit and loss, net premium; model curve by date and IV, probability of profit, greeks and the 1σ/2σ range. |
| `charts` | Charts and history | OI, change in OI, gamma and IV smile by strike; term structure across expiries; spot vs walls, score, PCR and ATM IV over stored reads. |
| `participants` | Participant OI | FII, DII, Pro and Client index futures and options positions from the NSE daily file. |
| `rules` | Rules and contracts | Dated exchange rules (lot, expiry weekday, freeze) and the broker contract master. |
| `formulas` | Calculations | How every number on this screen is calculated, and its limits. |

## Signals

| Section id | Section | What it is for |
|---|---|---|
| `overview` | Dashboard | What the library says now: long, short and flat scores, the strongest scores, the composite of each instrument and the latest flips. |
| `board` | Live signal board | Every collected instrument × every library signal with its composite: filter, sort, click a score for its equation with this bar’s numbers. |
| `graphs` | Signal graphs | Every signal as nodes and wires (n8n-style) with each node’s value on the bar you choose: inspect, copy, change, check, propose, approve, put to use. |
| `explain` | Explain an instrument | One instrument: each signal’s formula, its inputs on the last bar, the arithmetic, the side, and a chart against price. |
| `timeframes` | Across timeframes | One instrument: every signal on every timeframe and the composite of each — do the horizons agree? |
| `proof` | Formula proof | The home of research proof: 1 pick an instrument, timeframes and formulas; 2 run (progress shown); 3 the result grouped by what to do (approve, in use, close, the rest), each opening its card. Every run and cell stays under "advanced". |
| `research` | Signal research | Does one signal predict? Information coefficient, t-stat, hit rate, quintiles, turnover and cost over several horizons. |
| `rank` | Rank every signal | Every active signal researched on the same bars and ranked: the candidates for a strategy’s signal blend. |
| `correlation` | Signal correlation | How alike the signals are on one instrument: redundant pairs count twice in a blend. |
| `flips` | Signal flips | Every time a signal changed side on a closed bar. |
| `proof-settings` | Proof settings | How formulas are proven and traded: barriers, costs, validation bars, history, the Brain and the plan (the same settings as Signal cockpit › Research settings). |
| `library` | Signal library | Every signal formula with its parameters, threshold and timeframes: tune, pause or add your own. |
| `formulas` | Calculations & formulas | Every signal formula, the side rule, the composite, flips, correlation and how research measures prediction. |

## Cockpit

| Section id | Section | What it is for |
|---|---|---|
| `instrument` | Instrument cockpit | Every formula on one instrument: strength, measured probability, the Brain, the plan and the chart |
| `decisions` | Decisions | Plans held for approval, placed, rejected, expired |
| `research` | Research factory | Runs and every formula × instrument × timeframe with its status |
| `watches` | Watches | Which instruments are decided on every bar, and Show / Ask / Auto |
| `settings` | Research settings | Barriers, costs, validation bars, the Brain and the plan |
| `grades` | Evidence grades | A institutional or peer-reviewed · B practitioner · C unproven |

## Strategies

| Section id | Section | What it is for |
|---|---|---|
| `registry` | Strategies & evidence | Create, version and review strategies. Open an approved version to start a deployment. |
| `deployments` | Deployments | Configure Paper and broker deployments with their instrument, account and feed. |
| `overview` | Dashboard | Every strategy at once: position and P&L, last signal and decision, drift, and how its decisions reach execution — pause, resume, change handoff. |
| `runtime` | Runtime | Every deployment: is it running, on which bar, what target, and what needs attention. |
| `library` | Strategy library | Every strategy formula (100 and growing): search, read its equation and range, try it on an instrument, add it as a signal or create a draft strategy. |
| `signals` | Strategy signals | Signals raised by running strategies (and by hand) with their state and reasons; open one for its history; raise one by hand. |
| `intents` | Trade decisions | What each signal decided: target, position held, the order needed, and how it went to execution. |
| `backtest` | Backtest | A version, or an idea, on stored history with costs; trades, equity and metrics. |
| `research` | Research campaigns | Batch backtests, cost scenarios, holdouts and portfolio comparisons. |
| `compare` | Compare backtests | Up to six saved backtests side by side: every metric and the equity curves. |
| `validation` | Validation | Does an intelligence predict, on data it never saw? Shadow → advisory → gating, only on evidence. |
| `optimise` | Optimise | Every combination of parameter values, and walk-forward: chosen on one part, tested on the next. |
| `performance` | Performance | Live results per strategy, instrument and account (paper and real). |
| `quality` | Signal quality | Were the strategies\ |
| `drift` | Drift | Is each running strategy still behaving like its backtest? |
| `checks` | Checks and decision | The checks every strategy signal passes, and how signals become a decision. |
| `drift-settings` | Drift settings | When live results count as drift. |
| `algorithms` | Strategy rules | The rule sets a version can use, each with its equation, strength formula and parameters. |
| `formulas` | Calculations & formulas | Every algorithm’s rule, sizing (fixed, value, % of equity at an ATR stop), protective exits, backtest fills and metrics, walk-forward and drift. |
| `graphs` | Calculation graphs | Strategy rules, sizing and stop/target as graphs (n8n-style): draft, check on stored bars, propose and approve; an approved rule graph runs as a strategy (Strategies › Strategies & evidence › algorithm Calculation graph). |
| `si-cockpit` | Strategy book | Every strategy\ |
| `si-leaderboard` | Leaderboard | Strategies ranked on evidence with admission tests. |
| `si-portfolio` | Strategy portfolio | Strategies as a book: correlation, diversification and allocation proposals. |
| `si-settings` | Strategy intelligence settings | Mode (retail / professional / institutional), gate thresholds, decay, regime check, allocation, assistant. |
| `runtime-settings` | Runtime switch | Pause or resume every strategy at once. |

## Strategy Studio

| Section id | Section | What it is for |
|---|---|---|
| `flow-start` | Ideas | New strategy from answers, words or a copy; the idea and how it could fail |
| `flow-build` | Build | One definition: universe, timeframes, context, logic, plan, sizing, risk, execution, test settings |
| `flow-test` | Test | Preview every condition on closed bars, backtest with the saved test settings |
| `flow-prove` | Prove | Robustness funnel, regime, capacity, other markets, walk-forward |
| `flow-live` | Go live | Gates and approvals, paper / pilot / live runs, decision pipeline, overrides, options on paper |
| `flow-watch` | Watch | Health and decay, why it traded, challenger |
| `flow-review` | Review | Revisions, versions, research jobs, case history, desks as groups of runs |

## Risk

| Section id | Section | What it is for |
|---|---|---|
| `cockpit` | Risk cockpit | Utilisation of every watched limit, trading states, approvals, cases and the monitor on one screen. |
| `overview` | Dashboard | Review active controls, today’s refusals and account exposure. |
| `states` | Trading states | Caution, reducing, halted or flatten per firm, account, strategy, instrument, run, desk, broker or user. |
| `approvals` | Approvals | Playbook steps waiting for a Risk approver, and every step taken. |
| `playbooks` | Playbooks | What happens on a warning, breach or signal: notify, cut size, reduce only, cancel, halt, flatten, open a case. |
| `limit-options` | Limit options | Warning ladder, warn-only, adaptive to volatility, start and end times, manual or strategy orders. |
| `profile` | Profiles & budgets | Retail, professional or institutional limit sets; risk budgets allocated firm → desk → strategy. |
| `whatif` | What-if | Check a trade, a basket or a limit change against the real gate before doing it. |
| `cases` | Cases | Every breach and halt as a case: owner, cause, lessons. |
| `utilisation` | Utilisation | How close each limit is, with the warning ladder and the projected time to breach. |
| `explain` | Explain a refusal | Each refusal in plain words, with what to do next. |
| `concentration` | Concentration | HHI, effective number of positions and the share of each. |
| `brokers` | Brokers & liquidity | Exposure per broker (counterparty); spread against normal and slippage of what is held. |
| `span` | SPAN margin | Indian F&O margin, SPAN-style: 16 scenarios, short-option minimum and exposure margin, with editable parameters. |
| `correlation` | Correlation | How positions move together, diversification ratio, and correlation-aware sizing. |
| `models` | Risk models | Parametric vs historical VaR, Monte Carlo VaR, VaR backtest (Kupiec, traffic light), stressed VaR, reverse stress, gap risk. |
| `risk-attribution` | Risk attribution | Realised and open P&L per strategy and manual trading. |
| `reports` | Risk reports | Daily and on-demand reports: breaches, states, refusals, cases, attribution. |
| `risk-settings` | Risk settings | Risk mode, monitor, degraded behaviour, operational signals, behaviour guard, no-trade windows, square-off, events, reports. |
| `health` | Monitor health | Is the continuous risk monitor running and current? |
| `kill` | Kill switches | Stop new orders for the firm, an account, a strategy, an instrument or one deployment. |
| `limits` | Limits | Order size and value, position, working orders, orders per minute, daily loss, drawdown, exposure, margin, leverage, VaR, price deviation — per scope. |
| `decisions` | Risk checks | Every pre-trade check with its result and reasons. |
| `exposure` | Exposure | Net and gross position value per account and instrument. |
| `factors` | Factors & correlation | Exposure per currency, asset class, underlying and sector across all accounts; correlation of what is held. |
| `options-risk` | Options risk | Delta, gamma, vega, theta and a spot × volatility grid per underlying. |
| `var` | VaR and margin | How much each account could lose in a bad bar, and the margin in use. |
| `stress` | Stress tests | Today\ |
| `trading-day` | Trading day & firm | When the daily loss resets; the firm-wide currency; how fresh the broker’s permission must be. |
| `var-settings` | VaR settings | Confidence, horizon and look-back of the VaR. |
| `formulas` | Calculations & formulas | Every pre-trade check: limits, loss and drawdown, exposure, margin and leverage, price deviation, stale price, VaR, ES and stress. |
| `graphs` | Calculation graphs | Draft, test, approve and put to use your own risk checks: an approved graph bound to the firm, an account, a run, a desk, a strategy or an instrument refuses new risk in the pre-trade gate (or only warns, if advisory). |

## Portfolio

| Section id | Section | What it is for |
|---|---|---|
| `accounts` | Accounts | Equity, P&L today and drawdown per account. |
| `paper` | Paper accounts | Simulated accounts, each with its own currency, amount, markets and costs. Open one to see balance, equity, positions, orders, history, performance and to place paper orders. Nothing reaches a broker. |
| `positions` | Positions | Inspect a position’s valuation and fills, or request closes by execution mode. |
| `allocation` | Allocation | Capital partitions per account, deployment weights, and rebalancing. |
| `copy` | Copy trading | Follower accounts that mirror a master account\ |
| `attribution` | Performance | P&L, win rate and profit factor per strategy, instrument and account. |
| `contribution` | Attribution | Where the result came from: by strategy, deployment, instrument, account, order source. |
| `exposure` | Exposure | Net and gross value per account and instrument. |
| `broker` | Broker positions | What the broker itself holds for a real account. |
| `capital` | Estimate capital | Starting equity COREI assumes for a broker account that has no amount of its own (used only for COREI’s equity estimate; paper accounts have their own amount). |
| `formulas` | Calculations & formulas | Average cost, realised and unrealised P&L, equity, drawdown, partitions, allocation, copy size and attribution. |
| `graphs` | Calculation graphs | Draft and test portfolio graphs. The portfolio engine uses its built-in calculations. |

## Execution

| Section id | Section | What it is for |
|---|---|---|
| `today` | Dashboard | Orders today, working orders and anything that needs a person. |
| `flow` | From strategies | Every decision coming from the strategies: signal → decision → risk → order → fill, with what waits for you. |
| `queue` | Decision queue | Decisions waiting for a trader: execute (full or smaller, market or limit) or decline — one or all. |
| `orders` | Orders | Every order with its full history: open one to see each step, the risk check and the fills. |
| `algos` | Execution algorithms | Work an order over time as child orders: TWAP, VWAP, POV or iceberg, with a price cap; progress, average against arrival in bp, pause, resume, cancel. |
| `ticket` | Order ticket | Place a paper or real order by hand, on one account or routed; same risk check. |
| `waiting` | Waiting | Real orders waiting for a second person (four-eyes) or for the dispatcher. |
| `unknown` | Unknown | Orders sent with no answer: looked up at the broker, never sent again. |
| `fills` | Fills | Every fill with the price at the time, the slippage and the latency. |
| `connections` | Broker connections | The dispatcher, order sending, and which accounts can take real orders through what. |
| `routing` | Routing | Compare accounts for one order: price, spread, slippage, eligibility. |
| `policy` | Execution policy | Per strategy: automatic, trader approves or signal only; market or limit, offset, time in force, approval window. |
| `execution` | Execution settings | Paper fills, real orders (pre-check, four-eyes, timeouts, magic number), reconciliation. |
| `formulas` | Calculations & formulas | Client order ID, paper fill price, slippage, latency, routing scores and the UNKNOWN look-up. |
| `graphs` | Calculation graphs | Execution measures as graphs (slippage, cost, fill quality) on stored bars. |

## Post-trade

| Section id | Section | What it is for |
|---|---|---|
| `overview` | Dashboard | Open breaks, unknown orders, today\ |
| `breaks` | Breaks | Every difference between COREI and the broker, and what to do about it. |
| `journal` | Trade journal | Round trips with entry, exit, P&L, costs and how far the price went for and against. |
| `statements` | Statements | Per account and day: fills, turnover, P&L, costs, COREI and broker equity. |
| `tca` | Execution quality | Slippage against the arrival price, latency, fill and refusal rates, commission — by any dimension. |
| `cash` | Cash ledger | The cash check: anchor, broker money rows, movements you record, and re-anchoring on a verified balance. |
| `broker` | Broker book | What the broker holds: money, positions, working orders and deals. |
| `runs` | Reconciliation runs | Every run, what it checked and what it found. |
| `audit` | Order audit trail | Every order event, searchable by order, tag, state, person or account. |
| `exports` | Exports | CSV of every post-trade report. |
| `formulas` | Calculations & formulas | Reconciliation, TCA slippage in bp and money, fill and refusal rates, latency and the trade journal. |
| `graphs` | Calculation graphs | Post-trade measures as graphs. |

## Flow

| Section id | Section | What it is for |
|---|---|---|
| `flow` | Platform flow | The whole platform as one workflow: Market data → Features → Signals → Strategy → Risk → Portfolio → Execution → Post-trade, every calculation a node, live values on one instrument. |
| `formulas` | Every formula | Every calculation of every stage as its own graph: inputs → steps → result; type numbers into the inputs and see each step worked out. |
| `graphs` | Bar-by-bar graphs | Executable graphs that run on stored bars: every node\ |

## Operations

Sections are built at run time; see the page of the manual for this item.

## Configuration

| Section id | Section | What it is for |
|---|---|---|
| `operate` | Operate path | One list from an empty installation to a reconciled trade: the mode, set-up, deploy, run, first order, first fill, reconciled — the next step marked |
| `guide` | Setup path | The steps from nothing to a first trade, per track (Paper, DEMO, LIVE): checked from your real data, with what to do next |
| `gates` | Gates & overrides | How strictly each step holds actions (off · warn · soft · supervised · hard), scoped time-boxed overrides, the setup report |
| `paper` | Paper accounts | Simulated accounts, each with its own currency, amount, markets and costs; any strategy; nothing reaches a broker |
| `fx` | FX rates | Rates entered by a person, used only when no collected pair converts a currency |
| `health` | Readiness per account | Can each account collect data and trade right now; what to set up next |
| `brokers` | Connectivity | Provider › account › server. Select a level to add the next one |
| `providers` | Providers | Step 1 · who you deal with: broker, exchange, ECN, feed … legal entity, regulator, contacts, exposure |
| `accounts` | Accounts | Step 2 · the accounts you hold at each provider: login, credentials, permission, the server each uses, readiness |
| `connections` | Servers | Step 3 · where accounts connect: MT5 servers in use, FIX sessions, APIs — environment, addresses, clock, order limits |
| `bridges` | Bridge nodes | Windows machines (VPS, PC) running the COREI MT5 bridge: connect one with a one-time code, then use it for any number of accounts |
| `groups` | Account groups | Named sets of accounts, e.g. a desk or a client book |
| `instruments` | Instruments | Canonical instruments and contract specifications |
| `mappings` | Symbol mappings | Broker symbol for each instrument on a connection |
| `strategies` | Strategies | Strategy rules and their approved versions |
| `deployments` | Deployments | Which strategy version trades which instrument on which account, and from which data source |
| `approvals` | Approvals | LIVE changes waiting for a second person (four-eyes) |
| `reference` | Reference data | Markets, closed days, corporate actions and versioned fee schedules |
| `capabilities` | Provider capabilities | What each broker adapter supports: orders, amendments, depth, rates, regulatory rules |
| `evidence` | Readiness evidence | What each readiness claim rests on (not the strategy evidence of an approval): test runs, drills, DEMO runs and reviews per gap ID |
| `controls` | Order sending | Firm-wide switch per environment, and control policies |
| `alerts` | Alerts | E-mail, Telegram and webhook notifications |
| `users` | Users | Who can sign in and what each role may do |
| `integrations` | Integrations | CORE-AI, n8n and other applications: connections, API keys, permissions, webhooks, usage, API explorer |
| `mode` | Platform mode | Development (build and test) or Production (real trading): gates, LIVE, passwords, test data reset |
| `audit` | Audit log | Every configuration and control change |
| `database` | Database | Every table: add, edit and delete rows; add, change and drop columns; create and drop tables (Administrator; reason and password; audited) |

## Access

| Section id | Section | What it is for |
|---|---|---|
| `me` | My account | Your profile, password, two-factor sign-in, devices, sign-in history, organisations and roles. |
| `notifications` | My notifications | Connect your Telegram and e-mail; choose what reaches you, for which accounts, and quiet hours. |
| `members` | Team | People in this organisation: roles, accounts, limits, invitations and groups. Open someone for their page. |
| `roles` | Roles | What each role can and cannot do; adjust built-in roles; custom roles; compare roles. |
| `approvals` | Approvals | Everything waiting for a decision, and the decisions taken. |
| `delegations` | Family & delegates | Share named accounts with family, a delegate or an advisor: view, or view and trade. |
| `reviews` | Access reviews | Roles due for confirmation, upcoming reviews, history and campaigns. |
| `activity` | Activity | Who changed access, and every sign-in, in this organisation. |
| `recovery` | Two-factor recovery | People who lost their authenticator and proved it with codes: approve or reject the reset. |
| `settings` | Settings | Organisation details, security, approvals and duties, invitations, developer team access, history. |
| `platform-orgs` | Organisations | Every organisation: create with its owner, open, edit, enter (logged), plan and limits, isolation, delete. |
| `platform-users` | Logins | Every login: organisations, developer roles, lock, reset, delete. |
| `platform-invites` | Invitations | Every invitation on the platform: pending, used, expired, revoked. |
| `platform-settings` | Platform settings | Onboarding, legal links, developer access, ceilings, catalogue, reviews, plans, jurisdictions, history. |
| `platform-tiers` | Isolation tiers | Each organisation's tier and every move to an own schema or a dedicated database. |
| `platform-notify` | Notifications | The COREI Telegram bot, the e-mail service, test sends and every delivery across organisations. |
| `platform-signin` | Sign-in security | Two-factor for everyone, developer logins, step-up and recovery codes, sign-in monitor, recovery requests, emergency. |
| `platform-log` | Access log | Every developer-team entry into an organisation, with its reason. |
| `permissions` | Permission map | Developer tool: every API action, the permission it needs and whether you can do it here. |

## Infrastructure

| Section id | Section | What it is for |
|---|---|---|
| `health` | Health | Database, services, host, clock, network and broker tools. |
| `tables` | Tables | One database console: a spreadsheet of rows, and an editor for rows, columns and tables (in Production, structure changes become a checked migration file). |
| `history` | History | Archived market data (Parquet files with fingerprints), read-only with DuckDB. |
| `sql` | SQL console | Read-only queries: one statement, 5-second limit. |
| `database` | Database | Server facts and live sessions. |
| `edits` | Edit log | Every row changed from this console, before and after. Cannot be edited. |

## Manual

Sections are built at run time; see the page of the manual for this item.

