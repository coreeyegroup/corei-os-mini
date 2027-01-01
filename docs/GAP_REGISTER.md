# COREI-OS-MINI — Gap Register

**Baseline compared:** Blueprint v1.2, Process Flow v1.4, Technology Inventory v1.3, as amended by `DECISIONS.md` (DEC-18 … DEC-22)
**Last updated:** 7 Dec 2026 — release 1.27.0 (whole-project counselling, `CR-n` rows below)
**Status values:** OPEN, DONE, PARTIAL, SUPERSEDED, BLOCKED (needs an owner decision)

## Current status — read this first (1.27.0)

Agents: this table is the current truth. The sections after it are history from earlier audits; a row there may be
older than the release that closed it. When you close a gap, update its row here **and** in its own section.

| What | Where it stands | Proof / next |
|---|---|---|
| Release built vs deployed | Repository 1.27.0; the running site shows its release, commit and migration in `/api/workstation` | Owner: compare after each update |
| Order lifecycle, risk, execution, reconciliation | Built and tested (OMS with UNKNOWN, idempotent client order IDs, layered risk, dispatcher, three-way reconciliation). **Not yet proven on a broker account** | Gate E on one MT5 DEMO account (CR-08) |
| Research → deployment lineage | 1.25.0: each deployment stores its evidence run and shows deviations; drift compares with it | CR-06 DONE |
| LIVE evidence | 1.25.0: per instrument and timeframe on every path (deployment, desk start, setup gates) | CR-04 DONE |
| Operate path honesty | 1.25.0: overridden gates shown as overridden; STRATEGY_ORDER needs a strategy-created fill; paper book checked | CR-05 DONE |
| Time base | 1.25.0: every database session in UTC; CI runs the suite with the database in Asia/Kolkata | CR-41 DONE |
| Owner actions still open | Prove one MT5 DEMO route (CR-08), off-site backup (CR-09), Upstox algo-ID and rate limit (CR-24), load test on the host (CR-33), compliance check of the Indian scope (CR-23). Decided 7 Dec (DEC-176): soft freeze, definition of done and starting choices, exact-price option A | CR-08, CR-09, CR-24, CR-33, CR-23 |
| Simplifications P-A … P-G | 1.26.0: one readiness engine, one home per record, glossary, role layouts, one database console, documentation map (`docs/README.md`) | CR-26, CR-27, CR-28, CR-38, CR-11 |
| Owner-side qualification | Off-site backup and restore, Upstox static IP and algo tagging, bridge enrolment, 100 × 100 load test | CR-09, CR-24, CR-08, CR-33 |

### Whole-project counselling (7 Dec 2026) — CR rows

Source: `claude/ai-counselling-report-2026-12-07.md` in the project (gaps G-01 … G-43 there are CR-01 … CR-43 here).

| ID | Gap | Status |
|---|---|---|
| CR-01 | Building outruns verification (33 releases in 4 days) | DECIDED 1.27.0 (DEC-176) — soft freeze: fixes, verification and the agreed build list only until the first DEMO trade is reconciled |
| CR-02 | Built vs deployed not visible | DONE before 1.25.0 — `/api/workstation` already returns release, commit and migration (the report missed it) |
| CR-03 | Approval evidence: any instrument, newest of several tries, no overfitting check | DONE 1.25.0 (DEC-174) — evidence `scope` (instrument, symbol, timeframe, runs of these parameters, runs net positive) recorded on approval; DEFLATED_SHARPE check (`min_dsr`: PROFESSIONAL 0.50, INSTITUTIONAL 0.90, RETAIL/NONE off, overridable) |
| CR-04 | Desk LIVE start checked evidence without instrument or timeframe | DONE 1.25.0 — workspace plan, desk activation and setup gates pass the instrument and timeframe |
| CR-05 | Operate path green without a strategy-created trade | DONE 1.25.0 — STRATEGY_ORDER step, OVERRIDDEN state, paper book check |
| CR-06 | Deployment does not store the backtest that justified it | DONE 1.25.0 — migration 089, `evidence_backtest_id` (CHOSEN / MATCHED / BACKFILLED), deviations shown, drift baseline |
| CR-07 | No written definition of done; owner decisions 2–5 open | DECIDED 1.27.0 (DEC-176) — definition of done adopted as recommended (paper, DEMO, LIVE pilot); first instrument XAUUSD on VT Markets MT5 DEMO; first strategy EMA crossover M15; pre-live 10 DEMO days + drills; starting risk Professional, minimum lot, 1 position, ~1% daily loss — every option stays adjustable |
| CR-08 | No broker route qualified | OPEN — owner: one MT5 DEMO route first |
| CR-09 | Off-site backup not configured | OPEN — owner (`setup-operations.sh` with a remote) |
| CR-10 | Capital, cash anchor and contract changes are overwritten values, not dated events | DONE 1.26.0 — capital as dated, insert-only events (INITIAL, RESET, DEPOSIT, WITHDRAWAL; migration 090); deposits and withdrawals never count as profit, loss or drawdown |
| CR-11 | In-app database editors can change structure outside migrations | DONE 1.26.0 — structure changes: Automatic (a checked migration file in Production, applied in Development), Apply now, or Migration file; drafts are run and rolled back, audited DB_MIGRATION_DRAFTED |
| CR-12 | Prices stored as DOUBLE PRECISION | PARTIAL — DECIDED 1.27.0 (DEC-176): option A — exact views now (095); converting stored columns stays available for later |
| CR-13 | Risk graphs look enforced | DONE 1.25.0 — catalogue says advisory (`enforced: false`); enforcement stays a proposal |
| CR-14 | DEMO risk minimum enforced at dispatch only for INSTITUTIONAL | DONE 1.25.0 — PROFESSIONAL too; RETAIL keeps switch-on only (override available) |
| CR-15 | Default size FIXED_QTY 1 | DONE 1.26.0 — sizing_source DEFAULT/EXPLICIT (migration 091); SIZE_DEFAULT advisory; the INSTITUTIONAL profile refuses activation on the default size (require_explicit_size, any profile can switch it) |
| CR-16 | Timeframe copy and timeframe override overlap | DONE 1.27.0 — override (same version, evidence on that timeframe; institutional profiles require it, option require_timeframe_evidence) vs copy to timeframe (own strategy and approval), one rule for both activation doors, glossary |
| CR-17 | Scans use the latest approved version only | DONE 1.26.0 — scan by version: latest approved (default), newest including drafts, or pinned version ids |
| CR-18 | Manual / E2E signal stamped with the server clock | DONE 1.25.0 — last closed bar of the deployment (clock only when none, and the explanation says so) |
| CR-19 | E2E check covers buy → close only | DONE 1.27.0 — FLOW, RISK_REFUSAL and Paper drills PARTIAL_FILL, UNKNOWN_OUTCOME, RESTART (migration 097); broker-side drill stays the owner's DEMO run (CR-08) |
| CR-20 | This register contradicts itself | DONE 1.27.0 — older rows re-verified against code (G-P2/P3/P4, A-, SI-, WS-, PO-, IG-, MD-); history sections carry a note that this table wins |
| CR-21 | Sessions Mon–Fri; market clock without NSE holidays | DONE 1.26.0 — exchange holidays in paper fills, signals and the market clock; per-instrument trading hours (migration 096) checked with the market session |
| CR-22 | No data failover for a running deployment | DONE 1.26.0 — backup feed per deployment with switch-after seconds (migration 093); DATA_ON_BACKUP advisory; switches back when the primary is fresh |
| CR-23 | Indian multi-account / copy trading regulatory scope | DONE 1.26.0 — firm policy india_account_scope: OWN_ONLY, OWN_AND_FAMILY (default), CLIENTS_REGISTERED; every option kept (DEC-176: registration later). Owner: confirm with compliance |
| CR-24 | Upstox algo tagging and order-rate limit not confirmed with the broker | OPEN — owner |
| CR-25 | Two `FORMULAS` catalogues | DONE 1.26.0 — one catalogue: GET /api/trading/formulas returns each formula with graph_id; a test keeps every formula joined to its graph |
| CR-26 | Same component under several labels (Performance, Broker book, Paper accounts, Deployments, Strategies, Database) | DONE 1.26.0 — one home per record: duplicate views link to their home (Portfolio › Performance, Portfolio › Paper accounts, Strategies › Deployments, Strategies › Strategies & evidence, Infrastructure › Tables); all views kept |
| CR-27 | Words with two meanings (signals, algorithms, workspace, evidence) | DONE 1.26.0 — Settings › Glossary (25 terms, with "not to be confused with" and former names); "Strategy rules" and "Execution algorithms" labels; old words kept in search |
| CR-28 | Eight guidance surfaces over three engines | DONE 1.26.0 — one readiness engine GET /api/trading/readiness (setup gates, operate path, pre-LIVE policy, deployments in one list); shown on Operate path; each source keeps its own rules |
| CR-29 | Header rule not checked | DONE 1.27.0 — every backend file has a "Must never" line; release_check fails on a missing one |
| CR-30 | Very large files | DONE 1.27.0 — StrategyConfig.tsx (1.26.0), workspace_plan.py (from workspace_control.py 1,571 → 1,158) and venue_setup.py (from config_store.py 1,276 → 936) |
| CR-31 | Signal blend references formula kinds | DONE 1.26.0 — a signal blend pins each library definition (code, version, kind, parameters) at save |
| CR-32 | Same inputs, different backtest results | DONE 1.26.0 — Compare shows "Why they differ": each input that differs and a verdict (reproducible, data only, release only, determinism defect) |
| CR-33 | 100 × 100 and concurrent desks unmeasured | OPEN — owner host |
| CR-34 | Intelligence engine inside the web process | DONE 1.26.0 — optional separate service corei-os-mini-intel (COREI_INTEL_SERVICE=on); one lease keeps one engine; the API loop stays as standby |
| CR-35 | Gateway outbound, stream, backtests | DONE 1.27.0 — SSE stream and backtests (1.26.0); COREI asks CORE-AI request/response (int_outbound_calls, migration 098) |
| CR-36 | Ticket draft lost on refresh | DONE 1.26.0 — ticket draft and its idempotency key kept across a refresh of the tab; a re-send reuses the key (refused as a duplicate, never sent twice) |
| CR-37 | Options stack partly parallel (regime labels, costs) | DONE 1.26.0 — options regimes carry general_regime / general_volatility; Indian option fills take brokerage from the account fee schedule (statutory charges from one dated table) |
| CR-38 | Layout per browser | DONE 1.26.0 — "Layout follows: this browser / my account" and role layouts (pin only, never hide) |
| CR-39 | Loading shown as zero | DONE 1.26.0 — shared tables show "Loading…" until the server answers; "empty" only when it answered with nothing |
| CR-40 | Compare: server 6 runs, screen 4 | DONE 1.25.0 — screen allows 6 |
| CR-41 | Results depended on the database server's time zone | DONE 1.25.0 — UTC session; CI in Asia/Kolkata |
| CR-42 | Three meanings of "evidence" | DONE 1.26.0 — "Readiness evidence", "Strategy evidence", "Evidence run", "End-to-end evidence" named apart in the glossary and labels |
| CR-43 | Stale rows (conflict rule, option-chain collection) | DONE 1.25.0 — G-P2-04 and IG-G3 corrected |

## Position (history: 0.21.0, 12 Nov 2026 — superseded by the table above)

> Sections below are history. Rows were re-verified against the code on 7 Dec 2026 (release 1.27.0, CR-20); where a row
> and the current-status table differ, the current-status table is right.

| Area | Present | Status |
|---|---|---|
| Configuration | Providers, connections (MT5 with full server description and selectable access points, REST API), accounts, instruments, symbol mappings, encrypted credentials, order-sending switch, audit log, readiness | DONE |
| Users and roles | Database users, four roles, server-side sessions, lockout, forced password change | DONE |
| Strategies and deployments | Versioned strategies with approval; deployment matrix with data source and readiness; four-eyes on LIVE | DONE |
| 1. Connections and market data | MT5 read-only adapter, live price stream, collection plans, journal → PostgreSQL → Parquet, quality, feed switching, backups | ~70% — live login blocked by SDK (A-01) |
| 2. Strategies and signals | Strategy registry and deployments done; signal generation from live data not yet | ~35% |
| 3. Risk and allocation | Four dispatch modes; per-child risk using request-supplied state | ~15% |
| 4. Execution and reconciliation | Nothing operational | ~0% |

(History, 12 Nov 2026: no order could be sent then. Orders, risk and execution were built from 0.30 onwards; see the current-status table.)

## A. Defects in earlier code

| ID | Defect | Status |
|---|---|---|
| D-01 | REPLICATE copied the full parent quantity | DONE (0.7.0) |
| D-02 | Live accounts selectable while documents said paper-only | SUPERSEDED — owner decided production platform (DEC-18); governed by order-sending switch (DEC-19) |
| D-03 | SELECT_ONE had no routing rule | DONE (0.7.0) |
| D-04 | Every broker account created its own connection | SUPERSEDED — configuration rebuilt (DEC-20); accounts are created under an explicit connection |
| D-05 | Risk uses request-supplied state | Moved to G-P3-01 … G-P3-03 |
| D-06 | No trading-core tests | DONE (0.7.0) |
| D-07 | README out of date | DONE |

## B. Missing capabilities

### Configuration and cross-cutting
| ID | Gap | Status |
|---|---|---|
| G-C-01 | Clean provider / connection / account / instrument / mapping model | DONE (0.8.0) |
| G-X-01 | Audit trail | PARTIAL — configuration, order-sending, user, sign-in, strategy and deployment changes audited; order and execution events come with Phase 4 |
| G-X-02 | Users and roles with separation of duties | DONE (0.9.0) — DEC-23, DEC-24 |
| G-X-03 | Trading screens (market data, signals, risk, orders, positions, reconciliation) | DONE (verified 1.27.0) — Market data, Signals, Risk, Execution, Portfolio, Post-trade pages exist |
| G-X-04 | Documented backup/restore and operator runbook | DONE 1.14.0 (DEC-159): runbook in docs/BACKUP_RESTORE.md; restore drills recorded in the database and shown in Health (owner runs the first one) |
| G-X-05 | Live site stuck on 8 Nov build; duplicate `n8n.coreeye.in` in server Caddyfile | OPEN — server-side |
| G-X-06 | Demo paper-run route and synthetic strategy still in code (disabled by default) | STILL TRUE (1.27.0) — the demo paper-run route (/api/demo/paper-runs) is still in api.py; the real pipeline runs beside it. Removal is a proposal |

### Phase 1 — Connect and collect
| ID | Gap | Status |
|---|---|---|
| G-P1-01 | No working provider adapter; MT5 connection method not chosen (licensed mtapi direct connection vs terminal bridge) | PARTIAL (0.13.0) — read-only MT5 data through the licensed SDK (account reads, price stream, history); order sending open; terminal bridge kept as an option |
| G-P1-02 | Common adapter contract (capabilities, session, subscribe, account state, orders) | DONE 1.9.0 (DEC-153): trading/adapters.py, conformance kit, generated capability matrix |
| G-P1-03 | Connection status lifecycle and reconnect handling | PARTIAL (0.13.0) — market-data stream: status, reconnect through the account addresses, outage backfill; order sessions open |
| G-P1-04 | Tick/quote storage | DONE (0.13.0) — DEC-41..44: journal, PostgreSQL by day, Parquet history, fingerprints, backups |
| G-P1-05 | Feed assessment on a live stream | DONE (0.13.0) — per-minute quality on the live stream, broker comparison, feed switching, price check before orders |
| G-P1-06 | Instrument contract details | DONE (0.8.0) |
| G-P1-07 | MT5 server discovery: broker directory search, servers.dat, per-account address choice, latency test | DONE (0.10.0) — DEC-26..28 |
| G-P1-08 | Refresh a connection's addresses from what the broker sends after login; record order round-trip and slippage per account × address | OPEN (needs G-P1-01) |
| G-C-02 | Audit 11 Nov 2026: provider legal entity/regulator, connection clock/rate/static IP, account broker facts, ownership/mandate, groups, archive, per-account symbols | DONE (0.11.0) — DEC-29, DEC-30, DEC-34, DEC-35 |
| G-C-03 | Four-eyes on LIVE changes, step-up re-authentication, credential-use log, investor passwords, key rotation | DONE (0.11.0) — DEC-31..33 |
| G-C-04 | Health board, set-up checklist, links between records, sortable lists, CSV import/export, per-user window positions | DONE (0.11.0) |
| G-C-05 | Alerts (e-mail, Telegram, webhook) | DONE (0.11.0) — DEC-37; needs SMTP settings or a bot token on the server |
| G-C-06 | Upstox daily login (OAuth and TOTP), static-IP check, rate limiter, pre-send order check | DONE as building blocks (0.11.0) — DEC-36; used by the adapters when built |
| G-C-07 | Facts read at login (margin mode, symbol rules, leverage), live connection status, Test login | DONE for MT5 (0.12.0) — DEC-39, *Log in and read now* on the account; Upstox reads come with its adapter |
| G-C-08 | Credential key on a separate host or hardware key | DONE 1.13.0 (DEC-158): COREI_BROKER_KEY_COMMAND fetches the key from an external key service (Vault, cloud KMS, key host) into memory; choosing and running that service is the owner's infrastructure step |
| G-C-09 | Infrastructure console: health, PostgreSQL table view/editor, read-only SQL console, edit log | DONE (0.12.0) — DEC-40 |
| G-C-10 | Scheduled broker reads (e.g. at each session open) and alert when broker limits change | OPEN |
| G-MD-01 | MT5 price stream, collection plans, bars, backfill, quality, feed switch, archive, verify, backups, History console | DONE (0.13.0) |
| G-MD-02 | Order-book depth from MT5 (stored when the broker publishes it) | OPEN — plans accept DEPTH; the reader does not stream it yet |
| G-MD-03 | Upstox / other API feeds through the same plans | OPEN — plans are kept, collector reports UNSUPPORTED |
| G-MD-04 | Per-symbol trading-session hours from the broker (SESSIONS schedule uses Mon–Fri and provider holidays until then) | DONE 1.27.0 — COREI_Push EA 1.02 sends SymbolInfoSessionTrade; stored in the catalogue (migration 099); "Use the broker's hours" applies them to the instrument |
| G-MD-05 | Second collector on another machine (live redundancy) | DONE 1.11.0 (DEC-155): collector lease; owner runs the second machine |

### Phase 2 — Strategy and signal
| ID | Gap | Status |
|---|---|---|
| G-P2-01 | Strategy registry, versions, lifecycle | DONE (0.9.0) |
| G-P2-02 | Deployment matrix (Blueprint §8.5), viewable from provider, account, instrument or strategy | DONE (0.9.0) |
| G-P2-03 | Stored signals, decisions, TradeIntents with frozen inputs | DONE (verified 1.27.0) — tr_signals and tr_intents (migration 033) with frozen inputs |
| G-P2-04 | Conflict rule between strategies | DONE — the desk selection setting `conflict` (SKIP refuses an opening that conflicts with another strategy on the same account and instrument, `trading.ideas.conflict`); corrected in 1.25.0 (CR-43) |
| G-P2-05 | First real strategy | BLOCKED — decision 3 |

### Phase 3 — Risk and allocation
| ID | Gap | Status |
|---|---|---|
| G-P3-01 | Stored risk limits (units, scope, version, firm → instrument) | DONE (verified 1.27.0) — risk_limits (033) with scopes; starting values are owner decision CR-07 |
| G-P3-02 | Stored position/exposure state | DONE (verified 1.27.0) — pf_positions (033) |
| G-P3-03 | Atomic per-account capacity reservation | DONE (verified 1.27.0) — risk.lock_book serialises each account book per order (no double use of capacity) |
| G-P3-04 | Kill controls | PARTIAL — firm-wide order-sending switch per environment (0.8.0); account/strategy/instrument scopes open |
| G-P3-05 | Group policy when one child fails | OPEN |
| G-P3-06 | Position sizing per order (strategy, signal strength, portfolio risk), rounded to the broker's step | DONE (verified 1.27.0) — deployment Sizing (strategy_registry.Sizing), rounded to the broker step; explicit size CR-15 |

### Phase 4 — Execution and reconciliation
| ID | Gap | Status |
|---|---|---|
| G-P4-01 | Orders table and state machine | DONE (verified 1.27.0) — oms_orders (033) and the state machine in trading/oms.py |
| G-P4-02 | Idempotent submission and dispatch worker | DONE (verified 1.27.0) — client_order_id from the intent; a duplicate is returned, never re-sent; Paper drill RESTART (CR-19) |
| G-P4-03 | UNKNOWN-outcome handling | DONE (verified 1.27.0) — UNKNOWN state, operator resolution, never re-sent; Paper drill UNKNOWN_OUTCOME (CR-19) |
| G-P4-04 | Fill/fee ledger, positions, P&L | DONE 1.12.0 (DEC-156): cash ledger (anchor + broker deals + recorded movements), fee check against schedules, P&L net of costs |
| G-P4-05 | Reconciliation and break workflow | DONE (0.53.0 breaks; 1.12.0 cash, fees, fill confirmation — DEC-156) |

## E. Audit 12 Nov 2026 (release 0.18.0)

Full report: Claude Doc "COREI-OS-MINI — Full Audit and Completion Plan". Status here is authoritative.

| ID | Sev | Finding | Status |
|---|---|---|---|
| A-01 | Critical | Live MT5 login refused (OLD_VERSION / 1035), then on VT Markets accepted but unreadable: the direct SDK is behind the protocol | RESOLVED BY DESIGN 0.23.0 — terminal bridge (DEC-54); owner: set up the bridge per docs/MT5_TERMINAL_BRIDGE.md |
| A-02 | Critical | Login storm: up to 12 addresses × 9 builds per attempt, retried within seconds (lockout risk) | DONE 0.17.0 |
| A-03 | Critical | Order sending ON for DEMO and LIVE with no order adapter, risk limits or reconciliation; LIVE account permission TRADING | PARTIAL — warning + chip 0.18.0; owner to switch off |
| A-04 | High | Backups failing (pg_dump 14 vs PostgreSQL 18) | DONE 0.17.0; restore drill recorded and monitored from 1.14.0 (DEC-159) |
| A-05 | High | Connection marked LIVE on a demo server; nothing stopped it | DONE 0.16/0.17 (warning, environment from server name) |
| A-06 | High | Collector raised TimeoutExpired: reader lingered after a failed login | DONE 0.17.0 |
| A-07 | High | Stored paper runs / assessments readable without sign-in; demo POSTs without session | DONE 0.18.0 |
| A-08 | High | Unnamed refusal codes treated as transient and retried fast; not explained | DONE 0.17.1 |
| A-09 | High | CI red on every push since 10 Nov (ran unittest; setup lives in pytest conftest) | DONE 0.18.0 — run 43127003373 green |
| A-22 | High | On PostgreSQL 18 a blocked delete (23001 restrict) returned 503 "database unavailable" instead of 409 | DONE 0.18.0 |
| A-10 | High | Single price source per instrument; feed switching has nothing to switch to | DONE 1.11.0 (DEC-155): ranked N-source failover with outlier guard and freeze; owner adds backup plans |
| A-11 | High | Credential key on the same host as the data (G-C-08) | DONE 1.13.0 (DEC-158): key provider COMMAND |
| A-12 | Medium | /api/workstation capability text stale ("no provider adapter", "no live feed") | DONE 0.18.0 |
| A-13 | Medium | Gap register last updated at 0.9.0 | DONE 0.18.0 |
| A-14 | Medium | Backup location on the same disk / not off-site | DONE 1.14.0 (DEC-159): nightly encrypted off-site copy via COREI_OFFSITE_COMMAND; the remote is the owner's choice |
| A-15 | Medium | Readiness screen used large tiles; detail window not movable; blockers listed twice | DONE 0.17–0.18 |
| A-16 | Medium | Connection clock, DST rule and order rate limit unset | OPEN — owner data; clock measured at login when it succeeds |
| A-17 | Medium | Data model: platform "Meta Trader" stored as a broker; "UPSTOK" typo; empty Upstox connection | OPEN — owner data |
| A-18 | Medium | Demo paper-run route and synthetic strategy still in code (G-X-06) | OPEN — remove when Phase 2 lands |
| A-19 | Medium | No dependency audit for Python | PARTIAL — pip-audit in CI (report only) |
| A-20 | Low | Wide tables hide columns on narrow windows | OPEN |
| A-21 | Low | No end-to-end test against a real broker (stub SDK only) | OPEN — superseded by CR-08 (first DEMO route proof, owner) |
| A-23 | High | Refused broker login shown without the broker's reason; not audited | DONE 0.21.0 |
| A-24 | High | Collector supported MT5 only; Upstox data could not flow | DONE 0.19.0 |
| A-25 | High | Four-eyes deadlock for a single-user firm | DONE 0.20.0 (sole approver self-approves with reason) |
| A-26 | Medium | Three set-up entry points, no stated order; plans demanded an instrument | DONE 0.20.0–0.20.1 |
| A-27 | High | VT Markets LIVE account TRADING, never logged in; LIVE order sending ON | OPEN — owner: log in and read now; Read only; LIVE orders OFF |
| A-28 | Medium | Server egress IP not Indian: Upstox edge may block; SEBI static IP | PARTIAL 1.9.0 — orders refused unless egress IP = registered IP (DEC-153); owner: Indian static-IP egress |
| A-29 | Low | Collector list kept stale rows of archived accounts | DONE 0.21.0 |
| A-30 | High | Data model narrowed to MT5 and Upstox; no provider-agnostic adapter list, no data/execution split | DONE 0.24.0 (adapter catalogue, connection roles, FIX 4.4) |
| A-31 | High | mtapi SDK behind the MT5 servers (1035; IndexOutOfRange after login) | OPEN — owner: current mtapi licence with update subscription; compare mt5api.dll versions |
| A-32 | Medium | Order adapters (MT5, FIX, Upstox) not built | DONE (verified 1.27.0) — order adapters MT5_BRIDGE (DEMO, LIVE) and UPSTOX (LIVE) in trading/brokers.py; FIX order adapter not built |
| A-33 | High | Set-up organised by record type, not by how a firm thinks (technology › who › accounts) | DONE 0.25.0 (Connectivity tree) |
| A-34 | High | Strategy, allocation and risk run only in the paper workflow on synthetic prices; not fed by collected prices | DONE (verified 1.27.0) — strategies run on collected bars through the runtime (trading/runtime.py) |
| A-35 | High | Fills, positions and P&L reconciliation | DONE 1.12.0 (DEC-156): positions, deals and working orders (earlier releases) plus cash balance, broker charges and fill confirmation; DEMO evidence is the owner's Gate C |
| A-36 | Medium | One collector node: no standby for prices | DONE 1.11.0 (DEC-155): PostgreSQL lease, standby takes over; owner runs a second node |
| A-37 | Low | Configuration.tsx (1,750 lines) and config_store.py (1,100 lines) to split by domain | PARTIAL (1.26.0–1.27.0) — Configuration.tsx, workspace_control.py and config_store.py split (CR-30) |
| A-38 | Low | UI bundle 555 kB in one chunk | OPEN |
| A-39 | High | MT5 server level in the tree; servers added by hand; latency order only on request | DONE 0.26.0 |
| A-40 | Medium | No market dashboard; live prices only as a table | DONE 0.27.0 (workspaces dashboard) |
| A-41 | Medium | Generic "database unavailable" message hid the real cause (seen on the Upstox login callback, 14 Nov) | DONE 0.27.0 (specific messages); OPEN: owner to read the log line if it recurs |
| A-42 | High | Symbols typed by hand; provider symbol lists not loaded (Upstox file, MT5 list beyond 2,000, FIX security list) | DONE 0.30.0 (symbol catalogue) |

## C. Owner decisions

| # | Decision | Status |
|---|---|---|
| 1 | MT5 connection method: licensed mtapi direct connection or terminal bridge; plus which REST broker first | DECIDED DEC-55: direct SDK with updates, bridge fallback; Upstox first |
| 2 | First instrument and session | DECIDED 1.27.0 (DEC-176): XAUUSD on the VT Markets MT5 DEMO; others stay open |
| 3 | First real strategy rules | DECIDED 1.27.0 (DEC-176): one simple tested rule (EMA crossover, M15) approved by a second person |
| 4 | Pre-live test method: broker demo accounts, own simulator, or both | DECIDED 1.27.0 (DEC-176): both — Paper drills, then 10 DEMO trading days reconciled |
| 5 | Initial risk limit values and units | DECIDED 1.27.0 (DEC-176): Professional profile, minimum lot, 1 open position, daily loss ≈1% of equity — adjustable |
| 6 | Production vs paper | DECIDED — production (DEC-18) |
| 7 | Live order control | DECIDED — firm-wide switch per environment, off by default (DEC-19) |
| 8 | Launch platforms | DECIDED — MT5 and broker REST/WebSocket API (DEC-21) |

## D. Completion order

1. Configuration foundation — **done (0.8.0)**.
2. User roles (G-X-02) and strategy deployments (G-P2-01, G-P2-02) — **done (0.9.0)**.
3. Signals and intents (G-P2-03), risk limits (G-P3-01 … 03), order lifecycle, risk limits and reservations, fill ledger (G-P3-01 … 03, G-P4-01 … 04), all tested.
4. First adapter once decision 1 is made, behind the adapter contract (G-P1-02).
5. One real feed through to a reconciled order on DEMO accounts; then the LIVE switch can be considered.
6. Trading screens on real data.

## E. Wave 0 — 23 Nov 2026 audits (release 0.53.0)

Source: Claude end-to-end audit and build specification, ChatGPT lifecycle audit, commit 673ccf3. Evidence: `backend/tests/test_wave0.py`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| C-01 / L-1 | LIVE order sending possible with no limit policy | DONE 0.53.0 (switch refused; dispatch refuses new LIVE risk) | test_live_policy_gates_switch_dispatch_and_home |
| C-03 / C-21 | Reconciliation read 3 days by wall clock; aged-out breaks closed as matched | DONE 0.53.0 | test_old_deal_is_still_checked_and_aged_break_stays_open, test_verified_interval_drives_history_read, test_broker_read_failure_clears_nothing |
| C-04 | Setup › Database could edit the trading ledger | DONE 0.53.0 | test_db_admin.test_trading_ledger_is_never_edited_here |
| C-12 | Working orders not reserved against limits | DONE 0.53.0 | test_working_orders_count_against_position_limit, test_concurrent_checks_cannot_both_pass |
| C-14 | Home did not flag unsafe LIVE state | DONE 0.53.0 | test_live_policy_gates_switch_dispatch_and_home |
| C-16 | Release identity inconsistent | DONE 0.53.0 | test_workstation_reports_release_commit_and_schema |
| C-17 | Paper book mixed into broker risk | DONE 0.53.0 | test_paper_results_never_reach_the_broker_book; test_trading.test_broker_mode_refused_and_loss_limit_stops |
| C-18 | Unvalued holding counted as zero / dropped | DONE 0.53.0 | test_unvalued_holding_refuses_risk_increase_but_allows_reduction |
| C-19 | Broker sizing fell back to internal equity | DONE 0.53.0 | test_broker_sizing_never_falls_back_to_paper_equity |
| C-20 | Fill with no position row invisible | DONE 0.53.0 | test_fill_without_position_row_is_a_break |
| C-23 | Manual resolution could overfill | DONE 0.53.0 | test_manual_resolution_capped_and_overfill_recorded |
| C-28 / C-13 | Order rate limiter never called; no Upstox Algo Name | DONE 0.53.0 (single-process limiter) | test_dispatch_respects_the_connection_order_rate, test_upstox_algo_name_header_on_sending_calls |
| C-22 | "Brokers agree" without working orders or cash compared | PARTIAL 0.53.0 (coverage recorded, text corrected; UI per-account coverage in W1-3) | run coverage in test_old_deal… |
| C-25 | Daily loss adds all current unrealised P&L (UTC day) | DONE 1.4.0 (DEC-148): owner-set trading day (time zone + start); unrealised counted from the day-start mark; runs keep full unrealised (shortcut) | — |
| C-05 | No pending-replace state for amendments | DONE 1.4.0 (DEC-148): REPLACE_PENDING with look-up and operator resolution; tested with the scripted MT5 broker | — |
| C-02 | No paper-to-live promotion gate | DONE (verified 1.5.0, DEC-149; 1.16.0, DEC-163): evidence profile enforced on activation; LIVE pilot caps (largest order, loss cap) and automatic demotion (pause) on pilot loss or drift | test_live_pilot_caps_size_and_demotes_on_loss, test_drift_sequential_test_and_auto_pause |
| C-06 | Approved risk/sizing graphs not executed | DONE 1.16.0 (DEC-163) for sizing: an approved SIZING graph bound to a deployment or strategy decides the quantity; a failing graph refuses. Risk-check graphs: still recorded only | test_sizing_graph_bound_to_a_deployment_is_executed |
| C-24 | No account entitlements | DONE 1.5.0 (DEC-149): per-user trading accounts enforced in the order engine's transaction (default every account) | — |

Waves 1–3 and their acceptance criteria: COREI-OS-MINI Final Build Specification (claude.ai artifact LcgAGcpqD6fTsWWgEW9Har).

## F. Stage 1 · Market data — 23 Nov 2026 audit (release 0.54.0)

Source: COREI-OS-MINI Stage 1 Market Data: Deep Audit and Polish Plan (claude.ai doc Py38xF5fdsmfxqodMzh1Ab). Evidence:
`backend/tests/test_market_data_stage1.py`. Migration `045_market_data_integrity.sql`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| MD-C1 / LM-1 | Plan symbol never re-checked against the source's list (NIFTY50 "Nifty 50") | DONE 0.54.0 (INVALID_SYMBOL, unsubscribed, suggestions, CRITICAL event) | test_unlisted_symbol_is_caught_left_out_and_explained |
| MD-C2 / LM-3 | Broken plan shown green "collecting"; header counted collectors | DONE 0.54.0 (md_plan_health; header and KPI count plan problems) | same |
| MD-C3 | Bars by receipt time | DONE 0.54.0 (exchange time when within 2 min of receipt; basis stored) | test_bars_use_exchange_time_when_plausible |
| MD-C4 | Bars UTC-aligned for NSE/BSE/MCX | DONE 0.54.0 for new bars (session-anchored; old bars kept, labels NULL) | test_nse_bars_align_to_the_session_open |
| MD-C5 / MD-C6 | Upstox day volume summed; exchange bars from bid | DONE 0.54.0 | test_exchange_instruments_use_last_price_and_day_volume_increase |
| MD-C7 | Feed quality never reached trading | DONE 0.54.0 (risk check gate: md_block_states, md_min_quality_score) | test_feed_gate |
| MD-C8 / LM-2 | Failed automatic backfill re-queued forever | DONE 0.54.0 (backoff after md_backfill_max_failures) | test_failed_automatic_backfills_wait_and_events_name_the_symbol |
| MD-C9 / LM-5 | Clock offset fixed by the first tick | DONE 0.54.0 (median, re-measured every 15 min; Upstox stated) | collector code; covered by end-to-end tests |
| MD-C10 | Journal replay never existed | DONE 0.54.0 (read-only check `python -m corei_os_mini.md.replay`) | test_journal_replay_rebuilds_the_stored_bars |
| MD-C14 | Events without symbol | DONE 0.54.0 | test_failed_automatic_backfills_wait_and_events_name_the_symbol |
| MD-C15 / LM-6 | Old score shown as today's quality | DONE 0.54.0 (score only from the last 5 min on the dashboard) | store.latest |
| — | One Upstox key rejected failed every key's quotes; old trade time read as latency | DONE 0.54.0 | test_bad_key_is_set_aside_and_others_keep_flowing |
| D-MD-7 / D-MD-8 / D-MD-9 | Misleading words; negative latency; silent "Live" filter | DONE 0.54.0 (health words, "clock?", hidden-row message) | UI scenarios |
| MD-C17 | Float price storage | PARTIAL (1.26.0) — exact NUMERIC views; owner chose to keep stored columns for now (DEC-176, CR-12) | — |
| MD-C11 / MD-C12 | Exchange holiday feed; F&O roll; corporate actions | PARTIAL (1.26.0) — exchange holidays used in fills, signals and the clock (CR-21); F&O roll and corporate actions open | — |
| MD-C13 / C4 / C6 | Depth; Upstox WebSocket; standby collector | PARTLY — Upstox WebSocket DONE 1.20.0 (V3 stream: last trade, best bid/ask, volume; checked against REST, polling fallback); standby collector DONE 1.11.0 (MW-49); depth levels beyond the best still OPEN (MD-12) | MW-62 |
| D-MD-1..5 | Instrument discovery in four places; explorer/tab duplication | OPEN — MD-11 (screen consolidation) | — |
| F3 | Nightly gap scan of stored history | DONE 1.11.0 (DEC-155): md/gaps.py, md_gaps, backfill queued | — |

## G. Stage 2 · Market intelligence — 23 Nov 2026 audit (release 0.55.0)

Source: COREI-OS-MINI Stage 2 Market Intelligence: Deep Audit and Polish Plan (claude.ai doc JZc1YUzEQq66yzMJhX8cJe).
Evidence: `backend/tests/test_intelligence_stage2.py`. Migration `046_market_intelligence_integrity.sql`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| MI-C1 / LI-3 | Stage 2 re-bucketed session markets at UTC | DONE 0.55.0 (shared Stage 1 buckets; bar ends at the session close; feature version 4) | test_nse_hours_follow_the_session_and_end_at_the_close |
| MI-C2 / MI-C3 / LI-1 | Stale broker bars preferred by count; same rule in runtime and backtest | DONE 0.55.0 (bar-source policy: BROKER, M1, MIXED; broker grid followed) | test_broker_grid_is_followed_and_a_stopped_broker_series_is_continued; runtime parity test |
| MI-C4 / LI-2 | Freshness by recompute time | DONE 0.55.0 (FRESH, LAGGING, STALE, CLOSED by market hours and holidays) | test_fresh_lagging_stale_and_closed |
| MI-C5 | Regime unused by trading | DONE 0.55.0 (allowed_regimes, blocked_volatility per strategy; off by default; backtest and live alike) | test_entries_only_in_allowed_states_and_exits_always |
| MI-C6 | Wrong-symbol plans screened; no feed health | DONE 0.55.0 | screener feed_health |
| MI-C7 / LI-4 / LI-5 | FX year, FX sessions for every market | DONE 0.55.0 (trading year per market, exchange session label, session VWAP) | test_trading_year_session_vwap_and_label |
| MI-C8 / LI-6 | No exchange holidays | DONE 0.55.0 (Upstox import; Stage 1 and event risk use them) | test_upstox_holidays_import |
| MI-C9 / MI-C10 | Event window hard-coded; no event risk for NSE | DONE 0.55.0 | test_exchange_markets_have_event_risk |
| MI-C12 | Signals not traceable to features | DONE 0.55.0 (feature_version, bars_source on the signal's feature row) | runtime parity test |
| MI-C13 | Overlapping runs | DONE 0.55.0 (one run at a time; incremental: unchanged bars only refresh freshness) | test_one_run_at_a_time |
| LI-7 | Rules that never fire | DONE 0.55.0 (preview on 30 days; warnings) | test_rule_preview_and_strength_warning |
| MI-C16 / LI-8 | Strength from one pair | DONE 0.55.0 (warning under 3 currencies) | same |
| MI-C11 | Rule fires cannot drive a strategy | OPEN — MI-8 part 2 (the RULES algorithm already takes the same conditions) | — |
| MI-C14 / H2 | Feature loop and trading cycle share one loop; engine in the API process | DONE 1.26.0 — optional separate service with one lease (CR-34); the loop itself is still shared | — |
| MI-C15 / LI-9 | One screener row per source | OPEN — MI-9 (instrument roll-up) | — |
| — | Economic-calendar provider | OPEN — owner decision (CSV until chosen) | — |
| — | Volatility risk-limit multiplier | OPEN — MI-4 part 2 | — |

## H. Stage 3 · Signal intelligence — 24 Nov 2026 audit (release 0.56.0)

Source: COREI-OS-MINI Stage 3 Signal Intelligence: Deep Audit and Build (claude.ai doc 3fyTWBacW6JJF8fM7ZurtN).
Evidence: `backend/tests/test_signal_stage3.py`. Migration `047_signal_intelligence_integrity.sql`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| SI-C1 / LS-1 | ~900 M5 flips a day: scores wobble around the threshold | DONE 0.56.0 (exit threshold per definition = hysteresis; off by default; dashboard warns) | test_exit_threshold_holds_a_side_and_cuts_flips; test_exit_threshold_definition_and_fewer_flips |
| SI-C2 | Research t-stat overstated by overlapping returns | DONE 0.56.0 (n ÷ h) | test_overlap_adjusted_t_and_out_of_sample |
| SI-C3 | PREDICTIVE with no out-of-sample check; many signals tested on the same bars | DONE 0.56.0 (last 30% must agree; multiple-testing note) | same; research-all API test |
| SI-C4 | Edge shown gross of cost | DONE 0.56.0 (net edge per horizon) | same |
| SI-C5 | Scores on stale bars counted in the composite | DONE 0.56.0 (Stage 2 freshness; stale scores shown, left out) | test_stale_scores_leave_the_consensus |
| SI-C6 | Strategy signal quality gross of spread; manual signals never measured | DONE 0.56.0 (cost, net, hit after cost; bar the signal fell in) | test_quality_net_of_the_spread_and_manual_signals_measured |
| SI-C7 | Flips not traceable to a definition version | DONE 0.56.0 (definition_version on sig_events) | same |
| SI-C8 | SIGNAL_BLEND references formula kinds, not library definitions (a tuned or graph-bound definition cannot be blended) | DONE 1.26.0 — blends pin the definition code and version (CR-31) | — |
| SI-C9 | Signal horizon fixed at 10 bars for strategy-signal quality | OPEN — per-deployment horizon | — |
| SI-C10 | Library signals and strategy signals both called "signals" in different stages | DONE 1.26.0 — "Library score" vs "Strategy signal" in the glossary (CR-27) | — |


## I. My Workspace control desk — 25 Nov 2026 (release 0.57.0)

Source: owner request and the approved design (Input / Processing / Output, Start / Pause / Stop, Results; shared with an owner;
create and adopt). Evidence: `backend/tests/test_workspace_control.py`, `ui/tests/trading.cjs` (control desk scenario). Migration `048_workspace_control.sql`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| WS-1 | A workspace could not run anything (scan only) | DONE 0.57.0 (Start creates owned runs; Observe / Paper / DEMO / LIVE) | test_plan_checks_explain_and_start_creates_owned_runs |
| WS-2 | Two desks could drive the same strategy × account (duplicate orders) | DONE 0.57.0 (one controller per deployment, database-enforced; others watch) | test_one_controller_per_run_and_adoption_needs_confirmation |
| WS-3 | Existing deployments could not be brought under a desk | DONE 0.57.0 (adopt with confirmation; unconfirmed are watched, unchanged) | same |
| WS-4 | No Start / Pause / Stop for a desk; no stop policy | DONE 0.57.0 (keep / cancel orders / close positions with confirmation; UNKNOWN never cancelled) | test_pause_resume_stop_policies_never_touch_unknown |
| WS-5 | Editing a running desk changed it at once | DONE 0.57.0 (staged → review → apply) | test_staged_changes_apply_only_after_review |
| WS-6 | No readiness before running | DONE 0.57.0 (Validate: sources, plan health, approved versions, timeframes, accounts, order sending, risk, ownership; live check of unsaved settings) | plan tests; UI scenario |
| WS-7 | No one-click emergency for a desk | DONE 0.57.0 (deployment-scoped kill switches, audited) | test_emergency_stop_engages_scoped_kill_switches |
| WS-8 | Layouts were private per user only | DONE 0.57.0 (control desks shared with an owner; optionally private; layouts kept and importable) | test_private_desks_roles_and_results; test_import_saved_layout |
| WS-9 | Data-source backup does not switch automatically when the primary feed fails | DONE 1.26.0 — backup feed per deployment with automatic switch (CR-22) | — |
| WS-10 | One strategy on several timeframes for the same account and instrument | CLOSED 1.19.0 (DEC-166) — a deployment may override its version's timeframe; the key is strategy × instrument × account × timeframe | MW-60 |
| WS-11 | Workspace-level notifications (Telegram, e-mail) | OPEN — alerts are firm-wide today (proposal) | — |
| WS-12 | Per-desk P&L and schedule (start / stop at session times) | OPEN — proposal | — |

## J. Stage 4 Strategy and Stage 5 Risk · governance — 25 Nov 2026 (release 0.58.0)

Source: the live-site check of 25 Nov (8 of 9 strategies draft, no backtest, 0 risk limits with DEMO and LIVE sending on) and the owner's decisions.
Evidence: `backend/tests/test_governance.py`, `ui/tests/trading.cjs` (risk profiles, strategy evidence). Migration `049_strategy_risk_governance.sql`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| S1 | Approval needed no evidence | DONE 0.58.0 (profile gate on the exact backtest; exception recorded where allowed) | test_approval_needs_evidence_or_a_recorded_exception |
| S2 | No lifecycle from draft to live | DONE 0.58.0 (Draft → Backtested → Paper-proven → Approved, shown per version; LIVE needs the paper record) | test_live_activation_needs_the_paper_record |
| S2b | Edited draft kept old results | DONE 0.58.0 (evidence only from a backtest of the exact parameters) | test_editing_a_draft_voids_its_backtest |
| S4 | One strategy, one timeframe | DONE 0.58.0 (copy to timeframe as a new draft with its own evidence) | test_timeframe_copy_is_a_new_draft |
| R1 | Orders on with no limits | DONE 0.58.0 (DEMO switch and desk Start need the profile minimum; LIVE pre-LIVE policy now checked in desk plans too) | test_demo_switch_needs_minimum_limits_and_presets_never_loosen |
| R2 | Limits only as absolute numbers | DONE 0.58.0 (presets as % of equity, previewed, never loosen) | same |
| R3 | Loss stop only per account | DONE 0.58.0 (strategy and run daily-loss limits stop only those runs) | test_run_scope_loss_stops_only_that_run |
| R4 | Sizing not checked against limits before Start | DONE 0.58.0 (desk plan: order value and order quantity vs limits) | test_desk_says_before_start_when_limits_are_missing_or_size_is_refused |
| S3 | Backtest costs: no swap, no slippage model, no partial fills | DONE 1.10.0 swap (cost engine) + 1.15.0 (DEC-162): recorded spread, latency, slippage fixed or from our own fills (TCA), volume participation cap | test_learning.py, test_backtest_realism_registry_and_overfitting |
| S5 | Side-by-side comparison of versions | DONE 1.15.0 (DEC-162): compare up to 6 runs with data fingerprint, 95% interval of the mean trade, PSR and deflated Sharpe; PBO for optimisations | test_backtest_realism_registry_and_overfitting; UI trading.cjs |
| S7 | Live vs backtest drift alert and auto-pause | DONE 1.16.0 (DEC-163): CUSUM sequential test per trade; drift_action ALERT or PAUSE (risk engine pauses, audited, alerted; a person resumes) | test_drift_sequential_test_and_auto_pause |
| R5 | Net exposure and correlation across workspaces | DONE 1.17.0 (DEC-164): exposure per factor (currency, asset class, underlying, sector) across all accounts in the firm currency, EWMA correlation, FIRM factor limits pre-trade | test_factor_exposure_across_accounts_and_factor_limits |
| R6 | Second approver for LIVE limit changes | DONE 1.4.0 (DEC-148): loosening a LIVE limit is a change request | — |
| R2b | Workspace-scope limits | OPEN — proposal (strategy and run scopes exist) | — |

## K. Setup: systematic flow, gates and menus — 26 Nov 2026 (release 0.59.0)

Source: the owner's request for clarity ("all features but no systematic flow") and the final design (DEC-103).
Evidence: `backend/tests/test_setup_gates.py`, `ui/tests/configuration.cjs` (setup path, menus, override, gate levels). Migration `050_setup_gates.sql`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| SU-1 | No order and no "done" in Setup | DONE 0.59.0 (8 computed steps per track, next step, Do it) | test_status_is_computed_per_track |
| SU-2 | Safety steps could be skipped (orders on, no limits) | DONE 0.59.0 (gates at order sending, activation, workspace; hard at dispatch) | test_soft_gate_blocks_until_fixed_or_overridden; test_activation_and_workspace_plan_honour_the_gates |
| SU-3 | No controlled bypass | DONE 0.59.0 (soft / supervised / hard; scoped, time-boxed, revocable overrides) | test_supervised_needs_a_second_person_and_hard_takes_none; test_account_override_covers_only_that_account |
| SU-4 | Gate changes uncontrolled | DONE 0.59.0 (Admin / Risk approver, reason; LIVE loosening needs a second person) | test_loosening_live_waits_for_a_second_person |
| SU-5 | No landing and no setup indicator | DONE 0.59.0 (landing on Setup until the target track is set up; header chip) | test_landing_until_the_target_track_is_complete |
| SU-6 | Menus not in work order; duplicate homes | DONE 0.59.0 (8 ordered groups; stage-owned items are links) | configuration.cjs |
| SU-7 | Setup report for audit | DONE 0.59.0 (state per track, overrides, last 200 gate decisions; print) | test_landing_until_the_target_track_is_complete |
| SU-8 | Alert-channel test delivery as part of step 1 | OPEN — step 1 checks an active channel; proof of a delivered test is a proposal | — |
| SU-9 | Market-data history depth in step 4 | OPEN — history is checked by the evidence profile (step 6); a depth check per plan is a proposal | — |
| SU-10 | Choosing the target track in the screen | OPEN — set by API today (default DEMO); a selector is a small follow-up | — |

## L. Paper trading: multiple accounts, any currency, forex and India — 26 Nov 2026 (release 0.60.0)

Source: owner request (account 1, 2 … each any instrument, any strategy; currency and amount; international forex and Indian market).
Evidence: `backend/tests/test_paper_accounts.py`, `ui/tests/configuration.cjs` (paper accounts, FX rates). Migration `051_paper_accounts.sql`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| PA-1 | Paper needed a broker account | DONE 0.60.0 (standalone paper accounts on the COREI simulator) | test_paper_account_trades_on_the_feed_with_its_own_costs |
| PA-2 | One amount and currency for all paper books | DONE 0.60.0 (per account: any currency, any amount; funds; start again) | test_funds_clone_and_risk_profile |
| PA-3 | Paper fills cost nothing | DONE 0.60.0 (per lot, % of value, minimum; own slippage; gross vs net kept apart) | test_paper_account_trades_on_the_feed_with_its_own_costs |
| PA-4 | INR and other currencies could not value USD instruments without a direct pair | DONE 0.60.0 (cross through USD/EUR; rates entered by a person) | test_usd_and_inr_accounts_value_the_same_trade_in_their_own_currency |
| PA-5 | No market scope (forex vs India) | DONE 0.60.0 (any / forex / India / custom, enforced pre-trade) | test_scope_is_enforced_and_closing_is_always_allowed |
| PA-6 | Paper runs required a broker trading symbol | DONE 0.60.0 (a paper run needs only the data feed) | test_a_paper_account_never_reaches_a_broker |
| PA-7 | Indian lot sizes, F&O expiries, options chains | OPEN — instruments carry contract size and step today; an Upstox instrument import with lots and expiries is a proposal | — |
| PA-8 | Overnight financing (swap) and statutory charges itemised (STT, GST, stamp duty) | OPEN — one % of value covers them today; an itemised Indian charges model is a proposal | — |
| PA-9 | Performance P&L net of costs in the post-trade reports | DONE 1.12.0 (DEC-156): performance shows commission, broker charges, swap, slippage and net per strategy and account; time-weighted return per account | test_performance_is_net_of_costs_and_returns_are_time_weighted |
| PA-10 | Margin model for paper (leverage, margin calls) | OPEN — limits (leverage, gross exposure) refuse orders; a margin-call simulation is a proposal | — |

## M. Polishing: paper account page, settings, top bar — 26 Nov 2026 (release 0.61.0)

Source: owner request (paper page blank space and no account detail; Settings incomplete and unorganised; top ribbon
review against VS Code with layout toggles at the top right).
Evidence: `backend/tests/test_paper_accounts.py::test_account_page_shows_what_a_broker_terminal_shows`,
`ui/tests/configuration.cjs` (paper account page), `ui/tests/workbench.cjs` (top bar and Settings). No migration.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| PO-1 | Paper page: stretched button, blank space, tall rows | DONE 0.61.0 (KPI bar, compact clickable rows, grouped form) | configuration.cjs |
| PO-2 | A paper account could not be opened | DONE 0.61.0 (account page: KPIs, positions + close, orders + cancel, history, performance, runs, activity, ticket) | test_account_page_shows_what_a_broker_terminal_shows |
| PO-3 | Settings held only appearance | DONE 0.61.0 (time & region, trading, startup, top bar, shortcuts, firm links, about; per-account storage) | workbench.cjs |
| PO-4 | Top bar hid kill switches and unknown orders | DONE 0.61.0 (always shown) | workbench.cjs |
| PO-5 | No layout toggles / notifications / account menu in the top bar | DONE 0.61.0 | workbench.cjs |
| PO-6 | Settings sync across browsers for appearance and layout | DONE 1.26.0 — Settings › Layout › Layout follows: this browser (default) or my account (CR-38) | — |
| PO-7 | Market clock knows NSE holidays | DONE 1.26.0 — the market clock merges exchange holidays (CR-21) | — |
| PO-8 | Keyboard shortcuts can be re-bound | OPEN — the list is read-only today | — |
| PO-9 | Paper ticket shows a live bid/ask before sending | OPEN — fills use the live price; a quote line in the ticket is a proposal | — |

## N. Workbench polish to VS Code conventions — 26 Nov 2026 (release 0.62.0)

Source: owner request (duplicate explorer in Settings, layout break without side bar, always-on explanations, menu
names, right side bar, VS Code fonts and spacing). Evidence: `ui/tests/workbench.cjs`, `ui/tests/trading.cjs`; headless
Chrome screenshots of Market data, Risk and Settings with and without side bars. No backend change, no migration.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| WB-1 | Settings categories shown twice | DONE 0.62.0 (side bar is the table of contents) | workbench.cjs |
| WB-2 | Hiding the side bar stacked a section column above the content | DONE 0.62.0 (column removed; sub-tabs remain) | screenshots |
| WB-3 | Explanations always on screen | DONE 0.62.0 (ⓘ; "Always shown" setting) | workbench.cjs |
| WB-4 | Six custom menus | DONE 0.62.0 (View, Go, Window, Help; compact ☰) | workbench.cjs |
| WB-5 | Right side bar held only attention | DONE 0.62.0 (accounts, positions, orders, watchlist) | workbench.cjs |
| WB-6 | Mixed sizes and fonts | DONE 0.62.0 for the shell, headers, tabs, menus, settings; individual screens still carry older local styles — reviewed screen by screen as each is touched | — |
| WB-7 | About 480 short notes across screens | PARTIAL — long notes are one line with ⓘ automatically; rewriting each into the ⓘ of its control is a proposal | — |
| WB-8 | Views movable between side bars (VS Code drag and drop) | OPEN — proposal | — |

## O. Portfolio paper accounts and end-to-end visual audit — 27 Nov 2026 (release 0.63.0)

Evidence: `backend/tests/test_paper_accounts.py` (paper flag), `ui/tests/configuration.cjs` (Setup entry opens
Portfolio › Paper accounts), `ui/tests/workbench.cjs` (distinct activity icons, stage number in tooltip); headless
Chrome screenshots of Home, Market data, Strategies, Risk, Portfolio, Execution, Setup, My workspaces, Settings.

| ID | Gap | Status |
|---|---|---|
| VA-1 | Paper accounts in Setup; "Paper capital" mislabelled in Portfolio | DONE 0.63.0 |
| VA-2 | Activity bar icons repeated; tiny digits | DONE 0.63.0 |
| VA-3 | Editor tabs too small | DONE 0.63.0 (35px) |
| VA-4 | Uneven tile shapes and type sizes across screens | DONE 0.63.0 (one scale, one tile size) |
| VA-5 | "undefined" shown in Home stage cards and Execution when a count is missing | DONE 0.63.0 (0) |
| VA-6 | Market data dashboard tiles keep their own style (uppercase labels, monospace values) | OPEN — align when that screen is next changed |
| VA-7 | Remaining per-screen stylesheets still carry older sizes beneath the final layer | OPEN — consolidate into one stylesheet (proposal; large, no visible change expected) |

## P. Alignment pass — 27 Nov 2026 (release 0.63.1)

Source: owner review of Settings › Layout and Portfolio › Paper accounts after 0.63.0 ("spacing and gaps increased,
alignment missing"). Method: headless Chrome screenshots plus a script measuring, for 147 screens and sections, the
left edge of every top-level block and the vertical gap between blocks (all blocks share one left edge; no gap over
20px; the only flags were buttons sharing a toolbar row). Visual review of the densest panels found the issues below.

| ID | Gap | Status |
|---|---|---|
| AL-1 | Settings: each checkbox on its own line, title and rows on different left edges, reset link floating mid-page | DONE 0.63.1 (VS Code layout: checkbox on the description line, one left edge, "Reset all" beside the title, shortcuts as one-line rows) |
| AL-2 | Paper accounts: own tile style, actions floating right, long footer | DONE 0.63.1 (standard toolbar and tiles; footer behind ⓘ; account page tiles match) |
| AL-3 | Risk › Limits profile row: two-line label broke the row | DONE 0.63.1 |
| AL-4 | Home stage cards uneven (questions 4–6 lines) | DONE 0.63.1 (question in tooltip; shown again with Help text › Always shown) |
| AL-5 | Setup header repeated name, roles, password and sign-out | DONE 0.63.1 (account menu has Change password; header keeps two small links) |

## Q. Compact density pass — 27 Nov 2026 (release 0.64.0)

Evidence: live site inspected read-only in Chrome at the owner's window size; headless Chrome screenshots at 742×773 and
1600×900; layout measured on 147 screens/sections (one left edge everywhere; no gap over 20px; the only flag is the
Database screen's intended two-column layout). UI tests 77/77.

| ID | Gap | Status |
|---|---|---|
| CD-1 | Settings three lines per setting on narrow windows | DONE 0.64.0 (one row; description on hover) |
| CD-2 | Scrollbars covering tab labels; thick scrollbars | DONE 0.64.0 |
| CD-3 | Side bar 38% of a narrow window | DONE 0.64.0 (capped ≈ 26%) |
| CD-4 | Market data tiles with clipped labels and a grey filler cell | DONE 0.64.0 |
| CD-5 | Competing style layers | PARTIAL — Settings consolidated; consolidating every component into one stylesheet is a proposal (no visible change, removes the cause for good) |

## R. Production setup, stage 0 — 27 Nov 2026 (release 0.64.1)

Guided production setup started (plan: claude.ai project doc `claude/production-setup-plan-2026-11-27.md`). Read-only
check of the live system: Paper 5/5, DEMO 3/8, LIVE 4/8; LIVE held by trading permission, hard/supervised gates and
the pre-LIVE readiness policy.

| ID | Gap | Status |
|---|---|---|
| PS-1 | Setup path listed one missing trading symbol once per strategy (8× on the live system) | DONE 0.64.1 (`test_one_missing_trading_symbol_is_reported_once_not_per_strategy`, fails on 0.64.0 with 8 copies) |
| PS-2 | No exchange trading calendar for India LIVE (build spec W1-6) | DONE 1.10.0 (DEC-154): ref_holidays + F&O holidays + fixed national holidays in the pre-trade check |
| PS-3 | No per-account entitlements (W1-7) | DONE 1.5.0 (trading accounts per user) |
| PS-4 | No PENDING_REPLACE (W1-1) | DONE 1.4.0 (REPLACE_PENDING); a real-account amendment drill is still to be evidenced |

## S. Integration gateway — 27 Nov 2026 (release 0.65.0)

Acceptance criteria and evidence (backend `tests/test_integration_gateway.py`, UI `tests/configuration.cjs`):

| ID | Criterion | Status |
|---|---|---|
| IG-1 | Password minimum 2 characters (server, UI, setup script) | TESTED (`test_password_minimum_is_two_characters_without_complexity`) |
| IG-2 | Bearer refusals: missing, invalid, query-string, revoked, expired, disabled, network, rate limit | TESTED (`test_bearer_keys_every_refusal_has_a_reason_and_keys_are_never_stored`) |
| IG-3 | Permissions per endpoint; UNAVAILABLE and LIVE permissions cannot be granted; empty scope grants nothing | TESTED |
| IG-4 | Snapshot formats, quality, missing datasets, budget reduction, 413 | TESTED (AI_COMPACT; other formats share the shaping path) |
| IG-5 | Scan jobs 202, duplicate request, concurrency limit, isolation between connections, cancel, job notice | TESTED |
| IG-6 | Signals need provenance; risk assessment creates no order | TESTED |
| IG-7 | Paper orders idempotent; LIVE refused; DEMO needs permission + environment + DEMO account | TESTED (DEMO refusals; a DEMO order reaching a broker NOT tested — no adapter) |
| IG-8 | Webhooks: SSRF/http refusal, signature, event id, retry then send, alert fan-out | TESTED (local receiver mock) |
| IG-9 | OpenAPI lists only gateway paths, each with its required permissions | TESTED |
| IG-10 | Integrations screen: profile defaults, LIVE permission disabled, key shown once, real Bearer test without session cookie, explorer | TESTED (UI scenario with mocked server) |
| IG-11 | n8n workflows A–F importable, credential by name, no secrets, no LIVE | TESTED (`test_n8n_workflows_are_importable_and_hold_no_secrets`, structure only); import into a real n8n — NEEDS VERIFICATION by the owner |
| IG-12 | Bearer request through Caddy on the live site | NEEDS VERIFICATION after deploy (Test & setup tab) |

Open gaps:

| ID | Gap | Status |
|---|---|---|
| IG-G1 | Outbound COREI → CORE-AI calls | DONE 1.27.0 — COREI asks CORE-AI: signed request/response through an ask.request webhook, recorded (CR-35) |
| IG-G2 | Real-time stream (WebSocket/SSE) | DONE 1.26.0 — SSE quote stream `GET /market-data/stream` (CR-35) |
| IG-G3 | Open interest, Greeks, option chains, market depth not collected (Upstox reader is quote polling + candles) | PARTIAL — option chains with OI, IV and greeks are collected by `fno.chain` since 0.88.0; market depth is not (corrected in 1.25.0, CR-43) |
| IG-G4 | `market_data` prices stored as DOUBLE PRECISION (pre-existing); the gateway returns strings | PARTIAL (1.26.0) — exact views; owner chose to keep stored columns for now (DEC-176) |
| IG-G5 | Backtests through the gateway | DONE 1.26.0 — `POST /backtests`, `GET /backtests/{id}` (CR-35) |
| IG-G6 | LIVE, approvals, release and amend through integrations | NOT OFFERED by design (DEC-109) |
| IG-G7 | Rate limit counted from the usage table (one database) — fine for one server, not for several | ACCEPTED for the mini platform |

## T. Platform mode — 27 Nov 2026 (release 0.66.0)

| ID | Criterion | Status |
|---|---|---|
| PM-1 | Starts in Production; only an administrator switches; reason; typed PRODUCTION; stale version refused; audited | TESTED (`test_starts_in_production_and_only_an_administrator_switches`) |
| PM-2 | Passwords: 6 in Production, 2 in Development | TESTED (same test; gateway test runs in Development) |
| PM-3 | Entering Development turns LIVE off (audited); switch, pre-trade check and last check refuse LIVE; LIVE allowance needs typed LIVE; removing it turns LIVE off; Production never turns LIVE on | TESTED (`test_development_keeps_live_off_unless_allowed`) |
| PM-4 | Development: PAPER/DEMO gates warn only; LIVE gates and configured levels unchanged | TESTED (`test_development_gates_only_warn_but_live_gates_keep_their_levels`) |
| PM-5 | Reset: refused in Production, needs RESET, archives with history, fresh copies `_R2`/`_R3` | TESTED (`test_reset_test_data_only_in_development_and_keeps_history`); skipping an account with active runs relies on the existing clone check — not separately tested |
| PM-6 | TEST banner on every screen in Development; Platform mode page | TESTED (UI `workbench.cjs`, `configuration.cjs`, mocked server) |
| PM-7 | Behaviour on the live server after deploy | NEEDS VERIFICATION by the owner |

Open: reset covers paper accounts only (not DEMO broker positions, scan runs or signals) — PM-G1, by design for now.

### T-fix · 0.66.1 (27 Nov 2026)

| ID | Defect | Status |
|---|---|---|
| CF-1 | Any MT5 or FIX connection with a stored server credential (terminal bridge token, FIX login) could not be edited: every save was refused with "The stored credential does not match the new authentication method" because the check only knew REST authentication methods. Found by the owner editing clock and order rate on METAQUOTES_MT5_DEMO and VTMARKET_MT5_DEMO. | FIXED — checked per platform; TESTED (`test_mt5_connection_with_bridge_token_can_be_edited`, fails without the fix) |
| CF-2 | After Upstox refused a revoked login ("401 UDAPI100050 Invalid token" — e.g. after registering static IPs, which invalidates the token), a fresh daily login was not noticed: the feed waited out its 5-minute back-off. Found on the live system 27 Nov 22:41–22:46 IST. | FIXED in 0.66.2 — the setup stamp includes the account's session token; the feed retries within 30 s of a new login; TESTED (`test_new_session_token_changes_the_setup_stamp`, fails without the fix) |

## U. Settings › Update — 27 Nov 2026 (release 0.67.0)

| ID | Criterion | Status |
|---|---|---|
| UP-1 | Administrator only; nothing starts before the updater is installed or before a check | TESTED (`test_nothing_starts_before_install_or_check_and_only_administrators`) |
| UP-2 | Password again (428), typed UPDATE, exact latest commit, every acknowledgement; refused while an order's outcome is unknown; audited once per outcome | TESTED (`test_update_request_needs_password_confirmation_acknowledgements_and_quiet_orders`) |
| UP-3 | Unverified checks / missing backup need their own acknowledgement; failed checks and unclean checkouts block | TESTED (two tests) |
| UP-4 | Updater: lists commits and migrations; fast-forwards, builds, migrates, deploys, verifies | TESTED against real git repositories with build/migrate/deploy faked |
| UP-5 | Updater: rollback to the previous commit on failure; manual commands when the rollback fails too | TESTED (faked deploy failures) |
| UP-6 | Updater refusals change nothing (moved target, old request, local changes, failed/unknown checks, symlinked request) | TESTED |
| UP-7 | systemd units, folder permissions, `runuser`, real build and restart on the server | NEEDS VERIFICATION after the first deploy of 0.67.0 (first update from the screen) |
| UP-8 | Floating-window footer: one aligned row; help behind ⓘ (owner's screenshot 27 Nov) | Checked by screenshot; UI tests pass |
| UP-9 | 0.67.1: every check on the live server failed with "No such file or directory: 'runuser'" — the updater searched only /usr/local/bin:/usr/bin:/bin, and runuser is in /usr/sbin on Ubuntu; the screen also said "Up to date" after a failed check | FIXED — sbin folders searched; a failed check is shown as failed; TESTED (`test_commands_find_runuser_in_sbin`, fails without the fix; UI scenario) |
| UP-10 | 0.67.1: Update moved from Setup to the main Settings (Software update), with Help › Check for updates and About › Check for updates; Setup's "7 · Settings" renamed "7 · Team & alerts" (no two "Settings") | DONE — UI scenarios updated |

## V. Team or Single user; flexible configuration — 28 Nov 2026 (release 0.68.0)

| ID | Criterion | Status |
|---|---|---|
| FX-1 | Single user confirms own held LIVE order; Team refuses; "second approver" readiness only in Team; switch needs admin, SOLO typed, reason; audited; profile and mode independent | TESTED (`test_single_user_confirms_own_live_steps_team_needs_a_second_person`) |
| FX-2 | Only platform/environment/broker login stay fixed; codes and symbols change with a reason (refused without); audit keeps the reason; old instrument symbol becomes an alias | TESTED (`test_identity_changes_need_a_reason_and_only_platform_environment_login_stay_fixed`) |
| FX-3 | Account moves only to a server with the same platform and environment; its own mappings move | TESTED |
| FX-4 | Group-scoped mapping; resolution account → group → server | TESTED (`test_group_mapping_resolves_between_account_and_server`) |
| FX-5 | Strategy code rename with reason; deployment links change only while not active | TESTED |
| FX-6 | Plan display name; account/symbol change only while not collecting, with reason | TESTED |
| FX-7 | Plan save sends only plan fields (live error "Extra inputs are not permitted"); one-step instrument + mapping + plan | TESTED (UI `marketdata.cjs`) |
| FX-8 | ⓘ popover stays on screen (above when no room below), footer ⓘ 22 px | Checked by screenshot; UI tests pass |
| FX-9 | `test_collector_end_to_end` depended on the wall clock (failed weekends/nights after the FX close) | FIXED — session pinned in the test |
| FX-10 | Single-user self-confirmation in the remaining places where the code checks "different person" through a shared rule: change requests, LIVE deployments, workspace start/apply, held orders, gate loosening, calculation versions | Implemented through one rule; held orders and readiness TESTED end to end, others share the same function |
| FX-11 | 0.68.1: Settings › Software update › Start update seemed stuck: the server asked for the password again (428) but the password prompt was registered per screen and answered by the most recently opened one — absent in Settings, or open inside a hidden tab | FIXED — one prompt owned by the app shell, above every screen; per-screen copies removed; TESTED (UI `workbench.cjs`: prompt shown in Settings, not hidden, request retried) |

## W. Mode chip, simpler limits, tab strips — 28 Nov 2026 (release 0.69.0)

| ID | Criterion | Status |
|---|---|---|
| MW-1 | Top-bar Mode chip (DEV/PROD · TEAM/SINGLE); menu switches Development ⇄ Production, LIVE in Development, Team ⇄ Single user, reset test data, with the page's reasons and typed words; Platform mode also in the main Settings | TESTED (UI `workbench.cjs`) |
| MW-2 | Risk › Limits: pick who (firm/account/strategy/instrument/deployment), one grid of every limit kind with the firm fallback, change/add/remove with one reason and one save; copy from another target; the full list opens a target | TESTED (UI `trading.cjs`) |
| MW-3 | Tab strips: no native scrollbar over tab names (Chrome's `scrollbar-width` overrode the 2px styling); 2px see-through overlay on hover; the wheel scrolls tabs sideways | Checked by screenshot; overflow behaviour not testable in jsdom |
| MW-4 | E-mail alerts need COREI_SMTP_* on the server (owner saw "E-mail is not configured") | Documented (configuration, not code) |
| MW-5 | 0.69.1: limits at 10+ brokers / 100+ accounts — searchable list grouped by broker server with limit counts and a "no limits" filter; tick one, many or a whole server; several targets: only filled values are set (nothing removed); profile tools collapsed | TESTED (UI `trading.cjs`); screenshot with 32 accounts on 4 brokers |
| MW-6 | 0.69.2: risk intelligence end-to-end audit — Dashboard lists every account (own limits, kill state, exposure; "without own limits" filter) instead of only accounts with exposure; Kill switches reuse the Limits target list (tick one or many, one reason, one switch per target; release with an inline reason, no browser prompt; old dropdown removed); Risk checks show Result and Reasons first and add a text search; VaR is one row per account with instruments on click and a link to VaR settings (stale "Execution settings" pointer fixed); Stress P&L is totalled per currency (USD and INR never added together), accounts listed in a fold, currency shocks read "quoted in USD" | TESTED (backend `test_execution.py` per-currency totals; UI `trading.cjs` dashboard coverage, multi-target kill + inline release, risk-check search/columns, stress) |
| MW-7 | 0.69.3: Limits screen names each limit by its standard code (MAX_DAILY_LOSS…) with the plain description under it, in Set limits and All limits, so the screen, Risk checks, the audit log and the settings guide use the same names | TESTED (UI `trading.cjs` code shown with description) |
| MW-8 | 0.70.0: limits show their unit (account currency becomes the account's currency) | TESTED (backend `test_governance.py`; UI `trading.cjs`) |
| MW-9 | 0.70.0: MT5-style chart in My workspaces (saved layouts and every control desk): candles/bars/line/area, scroll and zoom with older history on demand, crosshair and data window, server-side studies from the strategies' own formulas (lines on price, others and the score in panes), signal/decision/order/fill markers, open-position entry/SL/TP lines, strategy-run filter, 1–4 charts with symbol/timeframe/crosshair/scroll linking, Local/UTC, drawings (trend, ray, horizontal, vertical, rectangle, text); DEC-113 | TESTED (backend `test_execution.py` chart data equals `signal_library.compute`, events, filters, schema incl. float price refused; UI `trading.cjs` workflow and save); real-browser check with mocked data (render, crosshair link, click-to-draw). Not yet viewed on live data |
| MW-10 | 0.71.0: strategy library — all 100 reference strategies in a plug-in registry (12 core + 88 new; 71 READY on collected data, 29 NEEDS_DATA), one path to signals, strategies (SIGNAL_BLEND with filter gates), backtests, runtime and the chart; Strategies › Strategy library (workflow, filters, details, try-it, add as signal, create draft strategy); docs/STRATEGY_LIBRARY.md; DEC-114 | TESTED (backend `test_strategy_library.py` contract over every formula: range, determinism, no look-ahead, data; API catalogue, chart pair formula, blend with gate, NEEDS_DATA refused; UI `trading.cjs` library workflow). Formulas needing uncollected data are not usable in strategies until collectors exist |
| MW-11 | 0.71.2: strategy library mapped end to end — (R1) My workspaces desks add any READY library signal through POST /trading/desks/library-strategy (LIB_<FORMULA>_<TF>, draft version, audited; runs once approved); (R2) SIGNAL_BLEND warm-up measured per formula on its timeframe (10 signals had no value on the deciding bar: runtime said ready, scans never scored, backtests lost their start); (R3) calculation-graph Signal score node offers every READY signal and filter with a measured warm-up (was 12 typed codes, flat 200); (R4) signal board shows library equation/family/label (were blank) and refuses filters and data-dependent formulas as signals; research refuses data-dependent formulas; (R5) gates no longer shown as raw JSON in backtest/optimise forms; (R6) a formula with no value on the chosen timeframe is refused (e.g. ORB on D1) | TESTED (backend `test_strategy_library.py` warm-up per signal + timeframe refusal, `test_calc.py` node, `test_signal_library.py` board, `test_workspace_control.py` desk endpoint, create/reuse/refuse/approve; UI `trading.cjs` desk library add through the desk endpoint) |
| MW-12 | 0.72.0: collect → signal → strategy → order on the desk — (P1) a draft runs in Observe as a shadow (recorded, never ordered; two barriers); (P2) desk Strategy pipeline: stage, unmet evidence, Backtest and Approve through the desk endpoints under the Strategies rules; (P3) readiness names scoped kill switches, accounts without limits and a missing alert channel | TESTED (backend `test_workspace_control.py` shadow + promote + readiness, `test_handoff.py` execute refused for a non-approved version; UI `trading.cjs` pipeline backtest and approve through the desk) |
| MW-13 | 0.73.0: trend → strategies → trade plan → selection → order — (I1) signed trend strength per timeframe; (I2) timeframe-combination odds, point-in-time; (I3) trade idea on every runtime decision: entry, stop (strategy line / swing / ATR), R target, R:R, measured hit rate and expected R per regime, confidence; (I4) desk selection policy: what to pass, which (conflicts), when (pullback limit), how much (confidence), filters entries only; (I5) desk trade-ideas board | TESTED (backend `test_ideas.py` strength, levels, no look-ahead, verdict, conflict, refused entry, pullback limit with idea levels, exits pass; `test_workspace_control.py` board and selection copied onto runs; UI `trading.cjs` selection saved, ideas board) |
| MW-14 | 0.74.0 audit fixes A01–A13 (DEC-117): exact desk pairs in Test runs, exchange-aware scanner, entry-and-cost-aware scorecard, one webhook event per order, n8n v2, broker/registered/collected counts, research-workspace outcomes and exact run links, numeric expected-R ranking, snapshot budget incl. metadata, phone drawer, one release identity, effective LIVE start rule, currency-safe TCA | TESTED (backend `test_audit_074.py`, `test_integration_gateway.py`, `test_strategy_workflow.py`; UI `trading.cjs` research workspace) |
| MW-15 | 0.75.0 audit follow-up (DEC-118): strategy applicability, scan input fingerprint, scan-first layout, start labels and saved-revision note, run links in the URL, limits before selection, broker-catalogue routing, draft-only marking, evidence explanation, phone-width layout, restore rehearsal | TESTED (backend `test_audit_075.py`; scripts `test_restore_rehearsal.py`; UI `trading.cjs`) |
| MW-16 | 0.76.0 step-level audit gaps (DEC-119): names on focus, next-step emphasis, focused stale quote, focus ring and touch targets, ranking basis, exact result links (page + pair), calendar-unavailable refusal, idempotency-key reuse refusal, snapshot batch plan, stable ids for every webhook event and order-event outbox, alert refs and exact-record links, stopped-run problems, allocation residual | TESTED (backend `test_audit_076.py`; UI `trading.cjs`) |
| MW-17 | 0.77.0 every block says what's next (DEC-120): What-to-fix panel for refusals, Go LIVE checklist fixed in place, plain words for limits and checks, Next lines on desks, workspaces, Studio runs, strategies, accounts and plans | TESTED (backend `test_audit_077.py`; UI `configuration.cjs` Go LIVE, `trading.cjs`, `marketdata.cjs`) |
| MW-18 | 0.78.0 execution intelligence (DEC-121): fused BUY/SELL/WAIT from market, signal and strategy intelligence with entry, stop, targets, S/R, measured odds; editable safe formula; versioned profiles; Execution intelligence workspace template | TESTED (backend `test_execution_intel.py`; UI `trading.cjs` execution intelligence) |
| MW-19 | 0.80.0 (DEC-123): several environments per desk; per-strategy confirmation timeframes; output fields always shown; My Workspaces explorer; density; MT5-style chart toolbar and markers | TESTED (backend `test_release_080.py`, `test_workspace_control.py`; UI `trading.cjs` desk + chart, `workbench.cjs` explorer) |
| MW-20 | 0.81.0 (DEC-124): chart first on desks; MT5-style chart toolbar with SVG icons, indicators window, One-Click Trading panel (opens the confirming ticket), maximize / chart tabs, zoom; pickers (dropdown / floating window) for long lists; visual system | TESTED (UI `trading.cjs` desk choosers, chart MT5 checks; headless screenshots of desk, chart, indicators, choosers) |
| MW-21 | 0.82.0 (DEC-125): desk decision engine (market + signal + strategy intelligence → rule-based engine), AI analyst (advise / confirm / veto, server-configured), route to execution, append-only decision log, Decision board, pinned price source per instrument, Signals & trades window | TESTED (backend `test_decision.py`, `test_workspace_control.py` decision / pins / engine strategy; UI `trading.cjs` pipeline, board, pins, chart window) |
| MW-22 | 0.83.0 (DEC-126): desk end-to-end flow across 8 stages (strip + window); Signal-intelligence and market outputs in Processing; decision program (PROGRAM method, editor, check, line errors); any strategy simulated on the chart; Processing full width | TESTED (backend `test_workspace_control` flow, `test_execution_intel` program, `test_execution` chart simulate; UI `trading.cjs` flow, outputs, program, chart simulate) |
| MW-23 | 0.84.0 (DEC-127): desk as a one-screen terminal — Market Watch, chart, Decision panel, Toolbox; settings window with sections | WITHDRAWN by DEC-128 (layout restored) — was TESTED (UI `trading.cjs` terminal, settings window, toolbox; headless screenshots at 1366 and 1600 px) |
| MW-24 | 0.85.0 (DEC-128): desk layout restored (chart; Input | Processing | Output); Processing as 7 step cards with live results, each opening a floating window; brokers per instrument in the chooser; Decision log and Flow result tabs | TESTED (UI `trading.cjs` steps, step windows, live results; headless screenshots at 1366 and 1600 px) |
| MW-25 | 0.86.0 (DEC-129): desk audit — Processing in stage order (MI → SI → strategies → engine → AI → plan & size); stop / entry / target and quality gates in one place each, written everywhere they are read; route in Output, disabled when it cannot work; one window level; board evaluations logged; names, time zone, counts and account hint made accurate; no sideways scroll; chart markers by timeframe | TESTED (UI `trading.cjs` new order, inline choosers, one plan and gate set reaching the board config, disabled AI roles / route; backend `test_board_evaluations_are_logged_once_per_inputs`; full suites; headless screenshots at 824 and 1366 px) |
| MW-26 | 0.87.0 (DEC-130): Decision indicator on the chart (recipe replayed per bar: risk/reward boxes, outcomes, plan on the axis, provisional forming bar, score pane); live Processing (server-sent events, Live/1 s/5 s/bar close/pause, age, flash, trend lines, confirmed vs provisional engine) | TESTED (backend `test_decision_indicator_trace`, flow live + stream in `test_end_to_end_flow_of_a_desk`; UI `trading.cjs` indicator window and live control; headless screenshots at 1366 px) |
| MW-27 | 0.88.0 (DEC-131): Indian F&O foundation (dated rules, contract master sync, append-only chain snapshots, COREI IV/greeks), option chain intelligence (walls, max pain, gamma map with stated convention, flip, IV rank, straddle range, build-ups, unusual volume, score/confidence, report card, participant OI), F&O pre-trade guards in risk, `oc_score` engine input, OC levels on chart and in Processing, Option chain screen | TESTED (backend `test_fno.py` 13 tests incl. point-in-time engine input and guards; UI `trading.cjs` option chain; headless screenshots at 1600 px). Open: V3 stream, slicing, FutEq limits, OPS throttle, static IP, ban list, options simulator, options backtests |
| MW-28 | 0.89.0 (DEC-132): strategy builder (exact expiry payoff, breakevens, max P/L or unlimited, net premium; model dated curve, PoP, greeks, cone), term structure across expiries, India VIX, per-indicator report cards | TESTED (backend `test_fno.py` Builder + API; UI `trading.cjs` builder and term; headless screenshot 1600 px). Open: V3 stream (owner decision: protobuf dependency), broker margin, IV surface |
| MW-29 | 0.91.0 (DEC-135): Options desk (India) template, options engine (volatility view, structure, strikes, exact sizing, exits, gates), plan log, exchange expiry calendar with holiday shifts and broker check, broker-agnostic F&O providers, scheduled chain reads in market hours, futures basis, retention, intraday series; Option chain screen reads stored data | TESTED (backend `test_options_desk.py` + full suite 825 passed; UI `trading.cjs` options desk; headless screenshots 1600 px with the real engine). Open: basket sending, slicing, margin, FutEq limits, V3 stream, paper simulator, backtests |
| MW-30 | 0.92.0 (DEC-136): Options desk is the full Custom desk (all inputs, steps 1–6, all outputs) with the F&O layer added in each column: F&O input block, Processing steps 7–8, Output 4 F&O plan, F&O strip under the chart; direction from chain + desk engine | TESTED (UI `trading.cjs` options desk: old steps kept, new steps, plan, record without order, one save; tsc; headless screenshots 1600 px). Open: basket sending, slicing, margin, V3 stream |
| MW-31 | 0.92.1 (DEC-137): F&O on IST (desk chart, bar table, intraday chart, plans, live clock), chart opens on the underlying's index, ribbon (session, PCR, max pain, ATM IV, IV rank, VIX, walls, expiry), steps 7–8 on the page, F&O input first | TESTED (UI `trading.cjs` options desk ribbon/IST/readout/zone buttons; backend `test_options_desk` plan.market + market_open; screenshots 1600 px). Next: contract selector (CE/PE, strike, premium entry/SL/TP) 0.93 |
| MW-32 | 0.93.0 (DEC-138): contract selector — CE/PE from the desk's direction, strikes ATM ± N ranked on premium, spread, volume, OI and ΔOI, IV, greeks, build-up and premium trend (six weighted scores); entry/stop/target on the premium repriced at index levels; R:R gate; sized on premium (or stop); premium chart; record. | TESTED (backend `test_contract_selector` 6 + `test_options_desk` API select/record; UI `trading.cjs` step 9, ranking, pick, record without order, live re-select; screenshots 1600 px). Next: 0.94 broker flow |
| MW-33 | 0.94.0 (DEC-139): broker flow — login state on the ribbon with Log in, daily preparation after 08:45 IST once logged in (contracts of every read underlying, holidays weekly), reads stop with LOGIN_NEEDED, broker panel, read-only F&O positions with own P&L | TESTED (backend `test_fno_prep` 3; UI `trading.cjs` ribbon, panel, run, positions without orders; screenshots). Next: 0.95 options orders through risk and the order engine, paper first |
| MW-34 | 0.95.0 (DEC-140): options baskets — review then place through risk and the order engine (paper first; broker with margin check), buy-first legs, freeze-quantity slices, LIMIT IOC from the read, all-or-nothing admission, protective stop/target on a single leg, option prices published from each read, unwind of incomplete baskets; chart keeps Upstox keys with '|' | TESTED (backend `test_fno_orders` 4; UI `trading.cjs` basket review/place/unwind, pipe symbol). Next: 0.96 overview layout, selector report cards and backtests |
| MW-35 | 0.96.0 (DEC-141): Options desk Overview (ribbon; chart | chain around ATM | decision card; baskets and positions) with Full desk one click away; selector backtest (no look-ahead, one position at a time) and recorded-selection report card | TESTED (backend `test_selector_backtest` 3: target on a rising tape, stop on a falling one, no look-ahead, report card, API; UI `trading.cjs` overview and backtest; screenshots 1600 px). Next: selling single legs, V3 stream, more brokers |
| MW-36 | 0.97.0 (DEC-142): selling single legs (Sell / Auto, mirrored scores, stop above, sized on stop, naked held while defined-risk-only), fixed national holidays in the expiry calendar, ALWAYS-collected index flagged | TESTED (backend selector sell + sold-leg walk, calendar Jan 2027, sold-leg basket levels; UI sell mode and data check; screenshot). Open: flat index bars during market hours (to check live), V3 stream, more brokers |
| MW-37 | 0.98.0 (DEC-143): read coverage of the desk's expiry with one-click fix, exchange session on the ribbon, COREI paper option book with Exit all (paper, typed confirm), desk journal, six workspace tabs | TESTED (backend session/holiday skip, coverage NO_WATCH→NO_READ→COVERED, paper book, exit-all short-first and confirm, journal; UI coverage fix, session, tabs Alt+1…6, journal, paper book exit; screenshots 1600/708). Open: modify/cancel per order, enforced trailing stop, per-contract OI/IV history charts, IV skew, whole-position Greeks, broker exit, V3 stream, more brokers, narrow-width desk header |
| MW-38 | 1.0.0 (DEC-144): options intelligence — point-in-time features, regime engine, forecast (p(up), move distribution, IV direction), expected-value optimiser over every allowed structure after dated Indian costs, learning record (desk + shadow signals, labels, Brier vs baselines, isotonic calibration); Options cockpit with signal card, trade ticket, dock and one settings drawer with presets and diff | TESTED (backend costs by date/exchange, regime rules, prior cap and monotonicity, isotonic, no edge on a neutral fair chain, trend → bullish PLAN sized to budget, naked only when allowed, signal stored once, labelled after the horizon, report NOT_ENOUGH; UI cockpit signal/ticket/record/report/inputs, drawer preset diff and revert, tabs Alt+1…7; screenshots 1600/1024). Open: calibration needs ≥ 200 labelled reads (weeks of scheduled reads), V3 stream, history data, events calendar, alerts, AI explanations, modify/cancel, enforced trailing, more brokers |
| MW-39 | 1.1.0 (DEC-145): trading-time volatility (live 47.6% vs 14.9% defect), monthly-only NEXT_WEEK + per-underlying expiry + ILLIQUID coverage, session-only intraday chart, Invalid time value fixed, events calendar (EVENT regime/hold), enforced basket exits (stop/target/trail/time, close now, cancel/modify), model registry (prior/logit/sklearn optional, auto), historical CSV import | TESTED (backend trading-time RV, EVENT first, overrides, NEXT_WEEK monthly-only, ILLIQUID, events add/import/remove audited and hold, stop exit closes once via flatten + alert, trail/time/credit rules, manual close, models train/pick/catalogue, history import once + labels; UI events dock, models table, event line, exit plan sent with basket, close/cancel/modify, per-underlying expiry in drawer and coverage). Open: V3 stream adapter (protobuf optional), broker adapters beyond Upstox, alert rules on signals, IV surface/skew views |
| MW-40 | 1.2.0 (DEC-146): expiry dropdown of the exchange's fixed dates (cockpit bar, drawer, input; DATE: rule in settings, coverage and scheduled reads, migration 072); steps 7–9 results inside their own Processing cards | TESTED (backend DATE resolve listed/expired/not listed, override, watch with DATE, coverage, 422; UI cockpit dropdown dates + rules, picked date sent to the intelligence, reset to desk rule, input per-underlying dropdown, steps 7–9 inside .pp-card; screenshots 708/1600; rejected close is not an exit and is retried; exits/unwind close only the basket's own quantity) |
| MW-41 | 1.3.0 (DEC-147): one expiry dropdown per index side by side in the cockpit, weekly/monthly groups, calendar-sourced dates marked, expiry in the watchlist; daily contract download includes every Options-desk index | TESTED (prep syncs watched + desk indices; UI expiry bar has one dropdown per index, weekly and monthly groups, trading expiry, picked date sent, reset; screenshots 1600/708) |
| MW-42 | 1.4.0 (DEC-148): REPLACE_PENDING for broker amendments (look-up + operator resolve), trading-day setting and day-start mark for daily loss, four-eyes on loosening LIVE limits, PR template | TESTED (backend: scripted MT5 amend paths, Upstox amend unit, LIVE limit approvals, trading-day boundary and basis; UI: pending amendment dialog) |
| MW-43 | 1.5.0 (DEC-149): trading accounts per user (C-24) enforced in the order engine; evidence register (insert-only, withdrawal, expiry, per-gap summary, Setup screen); C-02 confirmed built | TESTED (backend: place/ticket/cancel/modify refused outside assigned accounts, admin validation; evidence record/withdraw/expire/summary/insert-only/audit. UI: user form trading accounts, evidence screen) |
| MW-44 | 1.7.0 (DEC-150): AGENTS.md / CLAUDE.md rulebook, CHANGELOG (backfilled from 1.0.0), release check in CI (version identity and order, changelog agent, migration / DEC / MW uniqueness), release tags, PR template; LIVE sign-offs read from the evidence register | TESTED (scripts: release check rules; backend: sign-off states VERIFIED / EXPIRED / withdrawn; UI: sign-off shown with its evidence) |
| MW-45 | 1.7.1 (DEC-151): atomic Studio and Library strategy authoring with exact version and preview-source handoffs | Code and regression tests in PR. Production broker execution qualification tracked separately. |
| MW-46 | 1.8.0 (DEC-152): Phase 1 completed — firm-wide limits (G16) with concurrency proof, per-exchange order rate in PostgreSQL (S-5.7), Upstox unknown-outcome drills and broker order ID recorded on look-up (S-6.2), broker permission per account for LIVE orders (S-1.6) | TESTED (backend: firm gross/net/FX/concurrency, exchange rate across processes, three Upstox drills, permission unknown/stale/off/segment; UI: firm kinds only at Firm scope). Open: Gate A DEMO evidence (A-21, owner) |
| MW-47 | 1.9.0 (DEC-153): adapter contract for every provider with conformance kit and generated capability matrix (S-1.1); MT5 deal times converted from the measured server clock (S-1.4 defect); static IP checked before LIVE Indian API orders (S-1.5) | TESTED (backend: contract and kit, clock conversion, static IP; UI: capability matrix) |
| MW-48 | 1.10.0 (DEC-154): point-in-time contracts, closed days per market (FX honours holidays; US, LSE and XETRA sessions), corporate actions, versioned fee schedules and the cost engine (risk estimate, backtest SCHEDULE model); defect: MT5 CFDs treated as always open | TESTED (backend: versions, holidays in risk, split factors, schedule precedence and validity, swap triple day, risk estimate, backtest schedule; UI: reference data, backtest cost choice) |
| MW-67 | 1.24.1 (DEC-173): fixes found in the owner's site test (7 Dec) — a book's drawdown peak counts from its last capital change (a false 98.99% drawdown killed 7 deployments); the collector's feed is saved and shown | TESTED (DB: capital 100,000 → 1,000 with old equity history: peak 1,000 and drawdown 0 % for the book and the account, a later real fall still counts; feed saved and returned, absent feed shown as none) |
| MW-68 | 1.25.0 (DEC-174): evidence spine and honest guidance — UTC database sessions; evidence scope and deflated-Sharpe check; per-instrument LIVE evidence on desks and gates; deployments store their evidence run (migration 089) and drift uses it; Operate path shows overrides, needs a strategy-created fill and checks the paper book; manual signals on the last closed bar; PROFESSIONAL enforces the DEMO minimum at dispatch; risk graphs labelled advisory; compare up to six; register current-status table | TESTED (full suite against a PostgreSQL database in Asia/Kolkata; new tests for time zone, evidence scope and DSR, deployment evidence link, desk LIVE evidence per instrument, Operate path) |
| MW-69 | 1.26.0 (DEC-175): complete options without narrowing — capital events, explicit size, scan by version, backtest difference verdict, pinned blend definitions, E2E refusal scenario, holidays and instrument hours, backup feed, Indian account scope, exact price views, migration-file structure changes, formula catalogue, glossary, one home per record, readiness engine, layout sync and role layouts, ticket draft kept, loading state, options regime mapping and fee source, optional intelligence service, gateway stream and backtests, documentation map; migrations 090–096 | DONE (tests; deploy pending) |
| MW-70 | 1.27.0 (DEC-176): owner decisions recorded; Paper drills (partial fill, unknown outcome, restart); timeframe override vs copy; file splits; header rule enforced; COREI asks CORE-AI; broker session hours from MT5; register re-verified; migrations 097–099 | DONE (tests; deploy pending) |
| MW-71 | 1.28.0 (DEC-177): risk intelligence end to end — graded trading states (8 scopes), 11 new limit kinds and desk/broker/user scopes, warning ladder / warn-only / adaptive / scheduled / manual-vs-strategy limits, continuous monitor with utilisation, projection, operational signals, behaviour guard, square-off, holding time and degraded rule, playbooks with approvals, what-if through the real gate, explain, cases, profiles, budgets, model validation (parametric, Kupiec backtest, stressed, reverse, gap), concentration, broker exposure, liquidity, attribution, reports, 18 Risk sections; workspace tab close; option chain expiry chooser; migration 100 | DONE (tests; deploy pending) |
| MW-72 | 1.29.0 (DEC-178): SPAN-style India F&O margin, Monte Carlo VaR, order-book depth with depth-share and exit-time limits, live utilisation of desk/strategy/run/instrument/broker/user limits, correlation-aware sizing, enforced custom risk graphs, monitor projection overflow fix, adaptive-limit test; migration 101 | DONE (tests; deploy pending) |
| MW-73 | 1.30.0 (DEC-179): strategy intelligence — strategy case per strategy, gates G0–G6 with waivers and four-eyes, five-layer definitions, robustness / regime / capacity research, research log and leaderboard, strategy monitor (health, decay, shortfall, proposals), decision traces and context, live regime check, strategy portfolio, champion/challenger, options structures preview, assistant, 13 Strategies sections; migration 102 | DONE (tests; deploy pending) |
| MW-74 | 1.31.0 (DEC-180): Strategy Studio re-architecture — one definition per version, seven-stage flow, higher-timeframe confirmation, ensemble algorithm, research jobs and robustness funnel, tested-logic gate check, per-condition preview, go-live run service, decision pipeline per run, expiring overrides, options structures on paper, monitor re-validation / recalibration / retirement triggers; migration 103 | DONE (tests; deploy pending) |
| MW-84 | 1.36.2 (DEC-188): nightly database backup works again under organisation row-level security; content text 12 px on every screen; quiet (i) on section titles, no (i)-only rows; Access roles as a table | DONE (tests; deploy pending) |
| MW-83 | 1.36.1: instrument values split at the first "|" everywhere (shared splitSource), so Upstox symbols such as NSE_INDEX\|Nifty Bank reach the server whole in the Strategy library, Signal library, Market data, Quick start, Execution workspace and Trading views | DONE (tests; deploy pending) |
| MW-86 | 1.38.0 (DEC-190): Access & Organisations completed — the 118-item gap list: navigation, My account (QR two-factor, devices, history), people edit/delete/lock/two-factor/owner, invitations, groups, import, extended person limits, roles matrix and overrides, approvals, reviews, activity, organisation settings (sign-in two-factor, password policy, idle, addresses), platform organisations/logins/plans/limits, sign-in links, forgotten password, welcome flow, 756 px layout | DONE (tests; deploy pending; SSO and passkeys not built) |
| MW-88 | 1.40.0 (DEC-192): platform lock-down after the individual-login audit — installation-wide actions for the platform team only (gate + test over every route), per-organisation watchlists, rules, option-chain plans and evidence, organisation order pause, rename login, screens by audience with "Show advanced screens", owner invite keeps the chosen login | DONE (tests; deploy pending; "New client", sign-up approval and the Login details card not built) |
| MW-89 | 1.40.1 (DEC-193): fast repeat loads — Caddy compresses static files and caches hashed `/assets/*` for a year (index.html and API stay no-store); sign-in forms share one sign-up options / legal request | DONE (deploy pending; splitting the app per workspace not built) |
| MW-90 | 1.40.2 (DEC-194): one GET per path on its way at a time (`api()` joins pending requests) so slow answers do not pile up | DONE (deploy pending; Cloudflare Singapore → server ≈1.4 s per request is a network matter) |
| MW-91 | 1.40.3 (DEC-195): background tabs load nothing until first shown (`useData`, the boards' `usePoll`); research reads every stored bar (`history_bars`, default all); order tests pin market hours | DONE (deploy pending; screens with their own fetch effects not yet converted) |
| MW-92 | 1.40.4 (DEC-196): Upstox history requests split inside Upstox's per-request range limits (H4 backfill failed with UDAPI1148) | DONE (deploy pending) |
| MW-93 | 1.40.5 (DEC-197): research is linear in history (path model counted once per fold; SEASONALITY running totals); 61 000 bars in ~1 min | DONE (deploy pending; research still runs inside the web process) |
| MW-94 | 1.40.6 (DEC-198): Part B1/B2 — nightly archive keeps M15+ bars (research history was deleted after a year); watch loop computes only on a new bar; researched instrument first; loading note; every cockpit row opens its card; links to each home | DONE (deploy pending; B2-B6 open: data freshness, Signals as research home, Studio Brain blend, one order path, walkthrough) |
| MW-95 | 1.40.7 (DEC-199): bars off their grid are left out of research/cockpit; false validations reset (migration 115); broker clock accepted only near a whole/half hour; Brain Decimal crash fixed | DONE (deploy pending; off-grid rows still stored, quality finding proposed) |
| MW-96 | 1.40.8 (DEC-200): bar grid follows the market's clock (whole/half hour, or the exchange session), not the count; pending plans from the wrong grid expired (migration 116) | DONE (deploy pending) |
| MW-97 | 1.40.9 (DEC-201): cockpit plan stop = the stop research measured (swing stop optional); TAKE only when the plan's own expected R > min_plan_r; pending plans expired (migration 117) | DONE (deploy pending) |
| MW-98 | 1.41.0 (DEC-202): Part B3 — Signals is the home of formula proof (Formula proof, Proof settings); proof chip in Explain and Rank; status endpoint | DONE (deploy pending; Studio chips in B4) |
| MW-99 | 1.42.0 (DEC-203): option-chain reads per organisation (migration 118), Source with Auto and fallback, freshness on every read, stale guard in the strategy builder, shared exchange rules, platform-only participant upload, per-organisation gate cache, individual set-up path and screens | DONE (deploy pending; second provider and a licensed shared feed not built) |
| MW-101 | 1.43.1 (DEC-205): Formula proof in three steps (pick from lists with stored history, run with immediate feedback, progress and a one-run guard, result banner, cards grouped by action, advanced kept); run progress and summary; history per timeframe; Explain shows proven formulas outside the library with groups and a filter; Add to my library as proven (risk approver) | DONE (tests; deploy pending) |
| MW-112 | 1.50.1: build and test tools updated after `npm audit` reported 1 critical and 1 high advisory — vite 8.3.6 → 8.4.6 (GHSA-p4f5-76q4-ffq7, network-exposed development server; the deployment only builds) and parse5 8.1.0 → 8.1.1 (GHSA-wp8c-jm64-5g84, tests only); audit clean; all eight UI suites pass | DONE (tests; deploy pending) |
| MW-111 | 1.50.0 (DEC-215): completing Parts 1 and 3 — plans paused by the disk guard are listed with the disk level and resumed together by a person with a reason, refused at or above the pause level, never automatic (L-01); 41 controls on Cockpit, Execution, Risk, Portfolio, Post-trade, Strategies and Calculation graphs ask the server's own permission check, with a fixture against undeclared routes (AC-03, continued; about 96 controls remain for Part 7) | DONE (tests; deploy pending) |
| MW-110 | 1.49.0 (DEC-214): Part 3C · Strategy readiness and promotion evidence — every gate judges one exact candidate version on its own records (ADD-02); G4 measures active days, closed trades, result after costs, decay and health of the candidate's own Paper run and never passes on a missing measure where the mode requires it (ADD-01); two Paper runs need a named record; stored results say what they judged and read never evaluated, passed, failed, expired or waived (T2); one readiness answer with one next step on Strategy book, Strategies & evidence, Studio and desks (N7, T4, D3, D9, T3); health with its date beside the result after costs (D8); "Records differ" names the difference (T9); an approval without a stored snapshot says so (T6); both Retail / Professional / Institutional policies named (D10); one line about what is running (T12, readiness part); migration 125 | DONE (tests; deploy pending) |
| MW-109 | 1.48.0 (DEC-213): Part 3 · Protection, order evidence and access — entries of a position as legs and leg-by-leg paper exits (EX-04); the stop after a TP1 that fills confirm, once, with distinct applied, manual, refused and unanswered outcomes (EX-02); one outcome word per order and no "placed" for an all-refused batch (EX-05); evidence required to close an uncertain order by hand and late fills booked on the same order (EX-06); named-account grants as a database row rule (AC-01); buttons ask the server's own check (AC-03); route checks traced (D11). Open: a real broker, MT5 bridge action for a filled position's stop (proposal). | DONE (tests; deploy pending) |
| MW-108 | 1.47.1 (DEC-212): collector write safety after the outage of 28 Dec 2026 — `CLOCK_UNSURE` allowed (migration 123) and the kind list checked against the code; one refused event or row is set aside and reported instead of retried for ever; an unreachable database is retried with pauses up to 60 s; the writer thread cannot end; waiting events and quality rows bounded. Open: the burst's archive files (owner decision). | DONE (tests; deploy pending) |
| MW-107 | 1.47.0 (DEC-211): Part 2 · Decision safety and dispatch — one admission check for approval and Auto (validity, bar age, watch revision, account and book, shared pre-trade checks); plan identity and Superseded; manual buttons evaluate only; size per book; recheck before a real order is sent; order lifetime as its own field; append-only plan history (audit SG-01, SG-02, SG-03, RK-01, EX-01, EX-07, EX-09, D11 common). Closes the MW-105 open item "a Shown plan never expires" | DONE (tests; deploy pending) |
| MW-106 | 1.46.0 (DEC-210): Part 1 · Recovery and disk — safe archive writer, reader for plain and compressed files, verified base backups, expiry plan (report only), restore-to-a-time drill, Health rows from evidence, nightly step results and non-zero exit, alerts once and "Recovered", outside check, catch-up backup, owner set-up script (audit OPS-01, OPS-02, OPS-03, L-06). OPEN: switch expiry on (owner approval after drill); off-site for base backups and archive; L-01 collection resume | DONE in code (tests on PostgreSQL 16; server steps and PostgreSQL 18 proof pending with the owner) |
| MW-105 | 1.45.0 (DEC-209): detailed manual for Signals (13 sections) and Signal cockpit (6); charts and price ladders; "Needs detail" status for thin pages. OPEN: 18 pages still need detail; a Shown cockpit plan never expires; kelly_fraction unused | IN PROGRESS (this part done, tests; deploy pending) |
| MW-104 | 1.44.0 (DEC-208): the manual — Manual in the left bar and 📖 per page; first edition (start, 7 guides, 20 screen pages, 6 generated reference pages); server-side role filtering; review-pending status, documentation health, readers' reports; never blocks a release | DONE (tests; deploy pending) |
| MW-103 | 1.43.3 (DEC-207): slow pages — session read without a lock (last seen at most once a minute), notifications one message per transaction, every API request timed (Server-Timing, slow log), Health › Responsiveness and Background jobs, signed-out Access message | DONE (tests; deploy pending) |
| MW-102 | 1.43.2 (DEC-206): Platform › Notifications: Telegram and e-mail tests separate, labelled boxes, result beside the button, aligned settings; a failed test answers 422 with the reason (not 502, hidden by Cloudflare); swapped message colours fixed | DONE (tests; deploy pending) |
| MW-100 | 1.43.0 (DEC-204): alerts per organisation (leak fixed); people's own Telegram (one bot, one-time link) and verified e-mail; choices, accounts, quiet hours, inbox; e-mail service on screen; step-up and lost-authenticator codes; owner/developer recovery approval; platform sign-in floor and monitor | DONE (deploy pending; escalation, approver gate, reports, other channels next) |
| MW-87 | 1.39.0 (DEC-191): Signal Truth Engine (events, real-trade replay, context, shrinkage, purged walk-forward, calibration, random baseline, FDR, factory with statuses, live drift), Combination Brain (learned groups, specialists, meta-label, abstain, capped weights, selection test, portfolio, contributions), Instrument cockpit (formulas, plan with odds, chart, watches SHOW/ASK/AUTO, decisions, research, settings, grades) and Command view (attention, five lenses, drawer, saved views) | DONE (tests; deploy pending; breakeven move is an alert) |
| MW-85 | 1.37.0: strategy lifecycle (rename code with reason, archive/restore, admin delete with tombstone and kept trials, delete draft version) and Studio Build screen redesign (sections, pickers, scope badge, gate summary, JSON only in Advanced) | DONE (tests; deploy pending) |
| MW-82 | 1.36.0 (DEC-187): owner's rules D (density) and E (explain once) in AGENTS.md, enforced by scripts/check_density.py; 11 px type floor and spacing scale across every stylesheet; stat strips; one-line empty states; first-visit page explanations; long notes and field hints behind (i) | DONE (tests; deploy and visual sign-off pending) |
| MW-81 | 1.35.3: strategy library loads once under a lock and is marked full only after every family module registered; concurrent first use after a restart no longer leaves formulas such as SUPERTREND and TSMOM unknown until the next restart | DONE (tests; deploy pending) |
| MW-80 | 1.35.2 (DEC-186): password minimum 6 everywhere; one floating-window standard (surface, type, close button, fit to screen, sticky actions) | DONE (tests; deploy pending) |
| MW-79 | 1.35.1 (DEC-185): Access explorer list and Ctrl+K destinations (developer-only filtered), My account identity card with sign-in security and own sign-out, Owner grant for the platform owner in the home organisation (migration 109) | DONE (tests; deploy pending) |
| MW-78 | 1.35.0 (DEC-184): Access & Organisations task first — New organisation wizard with owner invitation or temporary password, organisation page, Team with counts and the person page (roles in words, limits, security, activity), enforced person limits (order value, daily loss as USER risk limits; live and markets in the order engine), roles as cards, one approvals inbox, reviews, activity export, settings and platform settings as cards, no browser pop-ups; migration 108 | DONE (tests; deploy pending) |
| MW-77 | 1.34.0 (DEC-183): fine permissions on all 724 endpoints with a permission map; codes and firm-wide controls per organisation (migration 106); organisation moves to its own schema or a dedicated database with verification and rollback (migration 107); Binance, Bybit, IBKR and FIX order adapters; the 1.33.0 deploy failure fixed (migration 105 no longer updates insert-only tables) and the deploy prints the database's own error | DONE (tests; deploy pending) |
| MW-76 | 1.33.0 (DEC-182): organisations and access — developer (platform) login with every access and control (each entry logged, OPEN/NOTIFY/CONSENT), individual and firm organisations, memberships, role grants with scope, approval, end dates and reviews, separation of duties, delegations, sign-up and invitations by onboarding mode and jurisdiction, organisation settings (self-approval, duty set, two-factor, sessions), platform settings and ceilings, jurisdiction profiles, row-level security on 118 organisation tables; migration 105 | DONE (tests; deploy pending) |
| MW-75 | 1.32.0 (DEC-181): Studio completion — one run service for every origin with SHADOW runs, go-live applies execution and risk, confirmation-timeframe fit, context features (event window, option chain), live-shadow challengers, options legs through the order engine with triggers, AI drafting with fallback, F&O contract rolls, navigation clean-up (Strategies is the book, one Studio stepper and sub-tabs); migration 104 | DONE (tests; deploy pending) |
| MW-66 | 1.24.0 (DEC-172): end-to-end check — one recorded run on an active deployment through the strategy path (fresh price and open market → BUY signal → decision → risk → order → fill → position → FLAT signal → fill → flat → reconciled), each step timed; a pass is evidence (E2E-FLOW); the operate path ends with it; refuses LIVE, a held position, a closed market, a stale price, or DEMO without the typed word and password | TESTED (DB: closed market and stale price stop before anything is sent, paper pass with two manual signals and two filled orders, evidence row, listing, operate step done, held position refused, broker without the word refused; UI: deployments without LIVE, DEMO word gate, live steps, past runs) |
| MW-65 | 1.23.0 (DEC-171): UX-04 — the operate path: mode → set-up gates (reused) → DEPLOYED → RUNNING → FIRST_ORDER → FIRST_FILL → RECONCILED per track, next step, where to act; top-bar Next chip | TESTED (DB: order and next on an empty installation, gates included, paper deployment/order/fill/runtime turn steps done, paper is not DEMO evidence, default track = target track, bad track refused; UI: Operate path list with next marked, Open navigates, track switch; Next chip shows and opens the step) |
| MW-64 | 1.22.0 (DEC-170): usability UX-01, UX-02, UX-03, UX-05 — first-run platform-mode choice; password-minimum refusal with why and the fix; confirmation window per mode (Development 60 min or off); tunnel address set and tested in COREI; guided Direct/Tunnel choice; one bridge per machine (routes taken over, old node switched off and marked) | TESTED (DB: unchosen mode reported, first switch marks chosen, Development 60-min and off, Production asks again, PASSWORD_BELOW_MINIMUM with the fix; machine take-over moves/switches routes and audits, keep_other_nodes keeps; tunnel address saved, proxy refused, reachability test both ways, cleared; UI: first-run bar one click, tunnel panel save/refuse/test, PC guided to Tunnel, mode texts) |
| MW-63 | 1.21.0 (DEC-169): Phase 5b — Upstox portfolio stream: one per account with today's login; each order update runs the dispatcher's own look-up at once (matched by Upstox order ID or COREI tag, on that account only); updates for orders COREI did not send and position/holding changes ask for a reconciliation (once a minute per account at most); the stream never writes order state; per-server switch; status on Broker connections | TESTED (DB: fill applied once from a pushed update, repeated update applies nothing, tag match for an unanswered send, other account never matches, manual order and position change → one reconciliation, unreadable messages ignored; eligible accounts: Upstox server + today's login + not switched off; one stream end to end against a local WebSocket with status; UI: stream table, order-updates choice saved) |
| MW-62 | 1.20.0 (DEC-168): Phase 5a — Upstox V3 market-data stream: protobuf frames decoded in COREI (no new package), standard-library WebSocket client (masking, fragments, ping/pong, close, resumable reads), reader streams full mode, cross-checks the first prices against REST (>1% apart: dropped), falls back to polling at once when the stream never comes up or keeps failing; feed choice per Upstox server; feed shown on the source | TESTED (decode: full equity and index, ltpc, market info, unknown fields, truncation, int64; client: handshake, masked binary subscribe, ping→pong, fragments, 64 KiB+ frames, close, refused handshake, timeout mid-frame; reader: stream quotes with trade time, disagreement → polling with no unchecked price published, no stream → polling at once, REST only; UI: feed choice saved, feed shown) |
| MW-61 | 1.19.1 (DEC-167): settings folder repaired on every deployment and never locked by the tunnel script; credential-key failures answer 503 with the fix (were 500) and fail the health check (were OK); bridge nodes refuse proxy (Cloudflare) addresses and switch Direct ↔ Tunnel with a new code, keeping their account routes; account routes switch their bridge node in place and label nodes that do not answer | TESTED (scripts: locked folder opened, key kept 0600, idempotent; DB: Upstox login 503 with the fix, summary names the reason, health FAIL; proxy host refused on create, update and enrolment; mode switch keeps routes, new tunnel code, audited; UI: node mode switch with code, route node switch, unreachable labels) |
| MW-60 | 1.19.0 (DEC-166): Phase 4c-3 — one strategy on several timeframes: deployment timeframe override (runtime, signals, ideas, health, chart, desks, paper), key with timeframe, change only paused and with a reason, LIVE evidence and signal gate on the deployment's timeframe, backtest of a version on another timeframe | TESTED (DB: two timeframes of one version on one account and instrument, duplicate and own-timeframe refused, runtime parameters, pause-and-reason rule; evidence per timeframe, backtest override; UI: Deployments timeframe column, field and save with reason) |
| MW-59 | 1.18.0 (DEC-165): Phase 4c-2 — intelligence validation (point-in-time forward and triple-barrier labels, purged walk-forward with embargo, IC/IR, hit rate, Brier skill, reliability), registry and stages (shadow → advisory → gating only on evidence), LIVE gate for signal blends; bar imports with vendor, licence and fingerprint (gaps only) | TESTED (pure: labels point-in-time, skill vs noise, suggestion; DB: signal validated, new subjects start in shadow, promotion past evidence refused, blend LIVE gate; bar import keeps broker bars, lineage, malformed file refused; UI: Validation page, Import bars) |
| MW-58 | 1.17.0 (DEC-164): Phase 4c-1 — factor exposure and correlation across accounts, factor limits; options risk per underlying (delta, gamma, vega, theta, spot × vol grid) and greek limits; Risk › Factors & correlation, Options risk, factor limits | TESTED (pure: factor keys, EWMA ±1, greeks and grid signs; DB: factors across two accounts, factor net limit refuses/allows, option delta in lots, grid 35 cells, delta limit refuses; UI: views and factor limit form) |
| MW-57 | 1.16.0 (DEC-163): Phase 4b — LIVE pilot caps and demotion, drift CUSUM and auto-pause option, SIZING graphs executed in the sizing step; drift view shows paused deployments, the sequential test and pilots | TESTED (DB: CUSUM alarm, ALERT keeps running, PAUSE pauses by risk-engine with audit; pilot caps size and pauses past its loss cap from a baseline; sizing graph decides, unknown target refused, failing graph refuses; UI: drift view and pilot form). Open: multi-timeframe deployments (WS-10) in 4c |
| MW-56 | 1.15.0 (DEC-162): Phase 4a — backtest realism (recorded spread, latency, TCA slippage, participation cap) in backtest and optimiser; experiment registry (data fingerprint, release, tries); probabilistic and deflated Sharpe; PBO; side-by-side comparison | TESTED (pure: fills, latency, partial entries, DSR falls with tries, PBO noise vs edge, CI, fingerprint; DB: TCA refused without fills then calibrated, trials counted incl. optimisation combinations, compare, PBO 70 splits; UI: realism sent, measures shown, compare, PBO warning) |
| MW-55 | 1.14.2 (DEC-161): WAL archiving on COREI's own cluster (port from COREI_DATABASE_URL), undo on the other cluster, restore drill reads the 0600 dump itself, key never printed, set-up runs the WAL step | TESTED (scripts: dump on stdin; WAL script run against two real PostgreSQL clusters reproducing the 1.14.0 mistake — other cluster reset, files moved aside, COREI cluster archiving, re-run idempotent; restore drill PASSED on port 5433 with a dump owned by another user) |
| MW-54 | 1.14.1 (DEC-160): scripts/setup-operations.sh (one command, re-runnable, status table); restore drill on the cluster's own port; scripts run with the platform Python | TESTED (scripts: ops_env one line per key, placeholders refused, mode kept; restore drill passes the live port to every tool; set-up script run end to end against stubs, status SQL against PostgreSQL). Open: owner runs it on the server |
| MW-53 | 1.14.0 (DEC-159): encrypted off-site backup copy (chunked AES-GCM, separate backup key), restore drills recorded and in Health (RPO/RTO, due monthly), point-in-time recovery script and Health check, external dead-man ping, escalation of undelivered CRITICAL alerts, retention of operational noise, load-test script | TESTED (backend test_operations.py: crypto round trip and tamper/truncation, off-site recorded/failed/not configured, drill and PITR in Health, dead-man and escalation, retention never touching the audit log, load test cleans up; scripts: drill record quoting, backup key never overwritten). Open: owner sets the remote, key, dead-man URL, runs WAL script and the first drill (Gate C) |
| MW-52 | 1.13.0 (DEC-158): operator two-factor sign-in (TOTP) at sign-in and step-up, one-time codes, recovery codes, admin reset, policy to require it for privileged roles; compromised-password check (policy); credential key provider COMMAND; key rotation covers two-factor secrets; tests in test_users.py that were never collected now run | TESTED (DB: sign-in, replay refused, recovery once, step-up, required policy, admin reset, disable, rotation; key provider unit tests; UI: sign-in code, set-up, step-up code). Open: owner turns the policies on when ready; external key service is owner infrastructure |
| MW-51 | 1.12.1 (DEC-157): COREI_TUNNEL_HOST for the tunnel's SSH address (site behind Cloudflare); bridge 0.44.1 closes empty connections quietly | TESTED (enrolment info with and without the setting; bridge empty connection). Open: owner sets the env, re-enrols the laptop as a Tunnel node |
| MW-50 | 1.12.0 (DEC-156): three-way reconciliation of cash (anchor + broker deals + recorded movements vs broker balance), broker charges vs fee schedule, fill confirmation; MT5 money rows kept with their kind (bridge 0.44.0) and never treated as trades; performance net of costs and time-weighted return; Cash ledger screen | TESTED (DB: deposit explained, unexplained cash break, recorded correction clears it, fee match and mismatch, unconfirmed fill, net performance, TWR with a deposit; bridge: money rows with kind and no side; UI: cash ledger, performance). Open: Upstox cash (margin only), bridge 0.44.0 install on the terminal host (owner), DEMO run (Gate C) |
| MW-49 | 1.11.0 (DEC-155): ranked failover with outlier guard and freeze (pre-trade refuses new risk on a frozen instrument; lineage recorded), collector lease with standby takeover, nightly gap scan with backfill, sequenced book for streams and depth | TESTED (pure: failover rules, sequenced book; DB: freeze in risk, lease takeover, gap scan and backfill; existing end-to-end feed switch; UI: gaps & collector). Open: Upstox V3 / crypto WebSocket clients (new dependency, owner), MT5 depth (EA) |



## Release 0.90.0 — End-to-end audit remediation

Baseline audit findings G01–G20 were rechecked against 0.83.0. This register distinguishes implemented changes from deployment-specific qualification. Retain the independent evidence for each open item before relying on that capability for production.

| ID | Change in this release | Closure boundary |
|---|---|---|
| G01 | Added account assignments for read-only Observers, a dedicated account view, and deny-by-default access to global financial, configuration, mutation and export routes for those users. Session revocation follows changes to account grants. | Two differently scoped observers can be tested in an isolated database. Existing platform-wide roles remain available deliberately. Institution-wide firm/portfolio segregation for trading, approval, exports and administration still requires a wider entitlement model. |
| G02 | Compare supported working-order identity, side, instrument and remaining quantity with comparable broker evidence. Report incomplete or ambiguous observations without clearing a break. | 1.12.0 (DEC-156): MT5 cash (balance vs anchored ledger), fees (vs schedule) and fill confirmation are compared. Upstox cash stays not comparable (margin only); prior-day Upstox execution still needs statements. |
| G03 | Carry server-resolved scan and Execution Intelligence origin, original and submitted terms, and decision quote into OMS and order evidence. | Covers the wired originating paths. A complete live broker lineage and any downstream report using a subset of fields still need acceptance. |
| G04 | Preserve Paper SL/TP and revalidate working paper orders against effective source, market, freshness, feed and risk controls. | Paper simulator covers the verified contract. Independent broker equivalence requires provider qualification. |
| G05 | Persist effective environment and activation result per controlled run. Resume reports held runs separately and supports retries without reactivating already-active runs. | Verify mixed-environment execution in an approved non-production desk. |
| G06 | Evaluate historical order plans with their own entry, barriers, sample information, modeled costs and chronological calibration evidence. | Modeled fills, out-of-sample performance and live/sandbox realized costs are separate evidence. |
| G07 | Persist scan manifest, selected versions, source/input snapshots and evaluator identity at the durable queue boundary. Keep prior failed pair evidence when retrying. | Historical runs lacking manifests retain explicitly reduced replay assurance. Provider-side evidence remains externally qualified. |
| G08 | Display setup and policy scope separately from order switch and signed release qualification. Include broker comparison coverage, breaks and unknown orders. | Provider and operations sign-offs remain open until the responsible owners verify evidence for the actual environment. |
| G09 | Restore record context via URL for supported order, account, risk, plan, run and deployment links. Ticket drafts carry intent across in-app navigation. | Permissions apply independently on every request. An exact saved-record URL and an unsaved ticket draft have different lifecycles. |
| G10 | Password minimum is 6 characters in both modes (DEC-186; was 15 in Production). A shorter existing password can sign in and be changed, and is refused for sensitive-action re-authentication. | 1.13.0 (DEC-158): two-factor sign-in (authenticator app) with step-up, recovery codes, admin reset and a policy to require it for privileged roles; compromised-password check (policy). Deployed identity assurance (SSO) is still separate. |
| G11 | Align UI and documentation with actual MT5 Bridge, Upstox and FIX dispatcher/market-data capabilities. | Qualify each real connection/environment. Direct FIX execution and Upstox sandbox order routing remain outside the current dispatcher support. |
| G12 | Tie governed evaluations to closed market bars and apply decimal comparison at revised threshold boundaries. | Full deterministic replay across code versions, clocks, providers and financial event inputs needs independent evidence. |
| G13 | Deduplicate canonical manual requests transactionally and reject changed terms on reused request keys. Preserve original legs and origin. | Synthetic concurrency and retries can be exercised without sending a broker order. |
| G14 | Show requested, evaluated, blocked, no-trigger and errored pair outcomes and distinguish catalogue, registered and eligible inputs. | Production-host workload, real provider quotas and service-level targets require a measured run. |
| G15 | Give every restore rehearsal its own scratch database, verify cleanup and document recovery exercises for workers, brokers, webhooks and backups. | 1.14.0 (DEC-159): drills recorded with RPO/RTO and shown in Health; off-site copy and its decryption documented (docs/BACKUP_RESTORE.md). Independently observed fault recovery and an off-site restore exercise remain the owner's Gate C. |
| G16 | Quantize routing splits in executable lots, retain unallocated residual and per-child outcomes, and correct worst-case per-instrument exposure aggregation within a book. | DONE 1.8.0 (DEC-152): MAX_FIRM_GROSS_EXPOSURE / MAX_FIRM_NET_EXPOSURE in the owner-set reporting currency, firm-wide lock, concurrency proof test; per-account limits unchanged. |
| G17 | Guide the approved timeframe-copy workflow in the desk. The copy retains applicability and has a distinct strategy identity, so two approved copies can use the same instrument and account under its shared cap. | Parallel entry horizons require a deployment/position identity migration and agreed aggregate exposure rules. This capability remains open. |
| G18 | Improve keyboard focus, section/tab semantics, narrow stacking and guided scan-first operation while preserving alternate layouts. | Measured load budgets, assistive-technology sign-off and persona testing require the target browser/host. |
| G19 | Document the standard systemd and PostgreSQL topology and identify optional MT5 container assets as a separate legacy path. | Verify the deployed host uses the approved topology before qualification. |
| G20 | Document provider and exchange qualification, operational responsibilities, broker routing boundaries and the evidence the owner must retain for an approved India deployment. | Account-specific regulatory/broker classification and permission require actual provider and compliance sign-off. |

For broker comparison and India evidence, see [Workflow](WORKFLOW.md). For recovery and release exercises, see [Updater and restore qualification](UPDATER.md). For the runtime topology, see [Architecture](ARCHITECTURE.md).

## UX backlog — after the last phase (owner decision, 5 Dec 2026)

The owner asked to keep building phase by phase and fix the operating experience at the end. Collected here so
nothing is lost; each item is a proposal until it is scheduled.

| ID | What was confusing or broken | Seen | Proposal |
|----|------------------------------|------|----------|
| UX-01 | An installation where Platform mode was never set behaves as Production (15-character passwords), so a sensitive action stopped with "change your password" during development | 5 Dec 2026, Confirm it is you | DONE 1.22.0 (DEC-170) — a mode nobody chose is reported (chosen=false) and a first-run bar asks once (Development / Production, audited reason); a password below the minimum is refused with why and the fix|
| UX-02 | Bridge node set-up: Direct vs Tunnel is not obvious; a Cloudflare/VPN address was accepted as a node's host; the tunnel's SSH address lives in a server env setting | 5 Dec 2026, my-laptop | DONE 1.22.0 (DEC-170; proxy refusal and Direct↔Tunnel switch in 1.19.1) — guided choice (PC → Tunnel, warning on PC + Direct); tunnel address set in Setup › Bridge nodes with a reachability test (proxy refused)|
| UX-03 | Several bridges on one machine share port 9443; updating one silently stops the others and their accounts lose the route | 5 Dec 2026, vps-nys update | DONE 1.22.0 (DEC-170) — a node enrolled from a machine takes over the other nodes of that machine: routes moved (or switched off where the account already uses it), old node switched off and marked replaced; keep_other_nodes keeps both|
| UX-04 | Operating flow from set-up to a running strategy needs too many screens and too much prior knowledge | 5 Dec 2026, owner feedback | DONE 1.23.0 (DEC-171) — Setup › Operate path: one list per track (mode, the eight set-up gates, deploy, running, first order, first fill, reconciled), computed from real data, each step opening its screen; the top bar's Next chip always shows the first step not done; advanced screens unchanged|
| UX-05 | Step-up confirmation interrupts quick actions | 5 Dec 2026 | DONE 1.22.0 (DEC-170) — Development: confirmation lasts 60 min (policy reauth_minutes_development, 0 = off); Production: reauth_minutes; the dialog says where it is set|

## RI. Risk intelligence — 7 Dec 2026 (release 1.28.0)
Gaps from the risk-intelligence counselling (claude/risk-intelligence-counselling-2026-12-07.md) and the end-to-end
design. Prefixed RI- here (R- is already used above for production setup).
| ID | Gap | Status | Evidence |
|---|---|---|---|
| RI-01 | No risk appetite / budget hierarchy | DONE 1.28.0 (profiles, budget trees applied as limits) | test_settings_profile_budgets_and_analytics |
| RI-02 | No utilisation or early warnings | DONE 1.28.0 (monitor, ladder, projection, events, RISK alerts) | test_monitor_breach_playbook_case_and_degraded |
| RI-03 | Binary state, no reduce-only, no cancel-working | DONE 1.28.0 (CAUTION/REDUCING/HALTED/FLATTEN, cancel NONE/RISK_ADDING/ALL) | test_states_gate_and_explain |
| RI-04 | Monitoring tied to the bar cycle | DONE 1.28.0 (5 s monitor, lease, optional service, degraded rule) | test_monitor_breach_playbook_case_and_degraded |
| RI-05 | No what-if portfolio | DONE 1.28.0 (real gate in a rolled-back savepoint, several changes) | test_whatif_equals_the_gate_and_keeps_nothing |
| RI-06 | Market intelligence not used by risk | DONE 1.29.0 (adaptive volatility limits, event window, spread, concentration, liquidity, depth, correlation-aware sizing) | test_adaptive_limit_tightens_and_never_loosens, test_correlation_factor_cuts_doubling_up_and_never_enlarges |
| RI-07 | Models not validated | DONE 1.28.0 + 1.29.0 (parametric, Kupiec backtest, Basel light, stressed, reverse stress, gap, Monte Carlo) | test_models_backtest_maths, test_monte_carlo_is_seeded_and_sensible |
| RI-08 | Custom risk graphs advisory only | DONE 1.29.0 (ENFORCE / ADVISORY bindings run in the gate; fail closed) | test_custom_risk_graph_enforced_and_advisory |
| RI-09 | Margin worst case, SPAN | DONE 1.29.0 (SPAN-style, illustrative parameters until the exchange file is loaded; gate use is a setting) | test_span_short_straddle_needs_more_than_long_straddle, test_black76_decimal_matches_the_float_model |
| RI-10 | No breach workflow, report, attribution | DONE 1.28.0 (cases, daily/on-demand reports, attribution) | tests above |
| RI-11 | Fragmented risk UX | DONE 1.28.0 (Risk cockpit and 18 sections; old ones kept) | UI suite |
| RI-12 | Operational risk not linked to state | DONE 1.28.0 (UNKNOWN / recon break / frozen feed → state, auto-release) | monitor code; covered indirectly |
| RI-13 | Time controls | DONE 1.28.0 (no-trade windows, square-off, event window, longest holding, cool-down) | test_cooldown_and_risk_per_trade |
| RI-14 | Counterparty / venue concentration | DONE 1.28.0 (MAX_BROKER_EXPOSURE, Brokers & liquidity) | code |
| RI-15 | No plain-language explanations | DONE 1.28.0 (explain stored on every decision, Explain a refusal) | test_states_gate_and_explain |
| RI-16 | Retail behaviour risk (over-trading, tilt) | DONE 1.28.0 (trades/day, losing streak, cool-down, behaviour guard) | test_new_limit_kinds_soft_and_ordering |
| RI-17 | Live utilisation of desk/strategy limits | DONE 1.29.0 (all non-account scopes, worst account shown) | test_instrument_scope_utilisation_is_live |
| RI-18 | Order-book depth for liquidity | DONE 1.29.0 (Upstox 5-level depth, depth API, depth-share and exit-time limits) | test_depth_share_limit, test_upstox_stream |

## SI. Strategy intelligence — 8 Dec 2026 (release 1.30.0)
Gaps from the design "COREI Strategy Intelligence — end-to-end design" (claude/strategy-intelligence-design-2026-12-08.md).
| ID | Gap | Status | Evidence |
|---|---|---|---|
| SI-1 | No single strategy lifecycle object | DONE 1.30.0 (one case per strategy over the existing records) | test_case_gates_waivers_and_live_move |
| SI-2 | Three ways to build logic | DONE 1.31.0 (Studio: one definition, Rules / guided / Code / Options views; rules convert to a graph draft; graph editing stays in Calculation graphs) | code; test_strategy_studio |
| SI-3 | Three research engines, not comparable | DONE 1.31.0 (studio_research_jobs: one record and API for every kind; older runs indexed; funnel) | test_research_robustness_regime_leaderboard; test_strategy_studio |
| SI-4 | Three decision layers | DONE 1.31.0 (decision pipeline per run: ON / ADVISORY / OFF per stage, steps in the trace) | test_live_monitor_traces_gate_portfolio; test_strategy_studio |
| SI-5 | Two run surfaces | DONE 1.32.0 (one run service `studio/runs.py` creates every run — Strategies, Studio, desk, challenger, roll — with its origin; a desk keeps its own start/stop record beside the run) | test_studio_completion; test_strategy_studio |
| SI-6 | "Ready" judged in four places | DONE 1.30.0 (gate engine G0–G6 moves the case; old judges kept) | test_case_gates_waivers_and_live_move |
| SI-7 | Duplicated screens | DONE 1.32.0 (Strategies is the book; the workflow, case, robustness, regime, capacity, research log, options, health, why and challenger screens moved into Studio stages; old addresses redirect) | UI suite |
| SI-8 | No standard strategy contract | DONE 1.32.0 (Studio go-live applies the execution layer to the run's handoff policy and the risk layer as strategy limits; a loosening waits for a second person; runs started outside the Studio keep their own settings) | test_studio_completion |
| SI-9 | No regime fitness | DONE 1.30.0 (results by regime, allowed regimes, live check REFUSE/WARN by mode) | test_research_robustness_regime_leaderboard |
| SI-10 | No edge-decay detection | DONE 1.30.0 (CUSUM against the evidence backtest, action by mode) | test_live_monitor_traces_gate_portfolio (no decay path drill) |
| SI-11 | Overfitting not a gate | DONE 1.30.0 (G3: PBO, DSR, walk-forward efficiency; minimum backtest length shown) | test_research_robustness_regime_leaderboard |
| SI-12 | No robustness score | DONE 1.30.0 | test_research_robustness_regime_leaderboard |
| SI-13 | Capacity not modelled | DONE 1.30.0 (slippage by size, depth walk, break-even) | code |
| SI-14 | No strategy portfolio view | DONE 1.31.0 (marginal volatility contribution per run added) | test_live_monitor_traces_gate_portfolio; test_strategy_studio |
| SI-15 | No champion/challenger | DONE 1.32.0 (the challenger runs live as a SHADOW run beside the champion — never orders — and is compared on its live signals as well as the replay) | test_studio_completion |
| SI-16 | No why-panel | DONE 1.31.0 (preview: every condition per bar and the nearest miss; live traces: steps and condition values on the decision bar) | test_live_monitor_traces_gate_portfolio; test_strategy_studio |
| SI-17 | Live vs backtest not reconciled | DONE 1.31.0 (recalibration proposals from live slippage) | code; test_strategy_studio |
| SI-18 | Market intelligence not a strategy input | DONE 1.32.0 (event window, minutes to/since event and the option-chain readings PCR, ATM IV, IV rank, max-pain gap are point-in-time rule inputs in runtime, backtest and optimise) | test_studio_completion |
| SI-19 | No multi-timeframe contract | DONE 1.31.0 (higher-timeframe confirmation in every algorithm, point-in-time) | –; test_strategy_studio |
| SI-20 | Options strategies outside the system | DONE 1.32.0 (legs as order tickets through the order engine on paper or a broker account — live only with studio.options_live and a Risk approver; triggers arm a structure on a run's target and close it on exit; the engine's answers are simulated in this test; not verified against a broker) | test_studio_completion; test_strategy_studio |
| SI-21 | No research log of trials | DONE 1.30.0 | test_research_robustness_regime_leaderboard |
| SI-22 | No hypothesis record | DONE 1.30.0 (G0) | test_case_gates_waivers_and_live_move |
| SI-23 | No ensemble layer (hypothesis) | DONE 1.31.0 (ENSEMBLE algorithm over approved versions) | –; test_strategy_studio |
| SI-24 | No AI research assistant | DONE 1.32.0 (AI drafting when an AI analyst is configured, validated into a RULES definition, the rule reader as fallback; nothing saved until the person saves it) | test_studio_completion |
| SI-25 | No retirement rule | DONE 1.31.0 (retirement proposals: decay, regime extinction, lasting shortfall) | code; test_strategy_studio |
| SI-26 | Compliance record per version | DONE 1.30.0 (G5: box type, algo ID, logic hash for Upstox real money) | code |
| SI-27 | Live parameter changes not governed uniformly | DONE 1.31.0 (every definition save is a revision; approved versions frozen; overrides expire) | –; test_strategy_studio |
| SI-28 | No strategy health | DONE 1.30.0 (health 0–100 with parts) | test_live_monitor_traces_gate_portfolio |
| SI-29 | Retail and institutional share one dense UI | DONE 1.31.0 (Studio Simple / Pro over the same stages and data) | UI suite; test_strategy_studio |
| SI-30 | No scheduled re-validation | DONE 1.31.0 (LIVE cases re-tested automatically every 30 days; failure proposes moving back) | code; test_strategy_studio |
| SI-31 | F&O contract does not roll | DONE 1.32.0 (a flat paper run rolls to the contract its rule points at by itself; a run with a position or on real money gets a roll proposal; a person can roll on request) | test_studio_completion |
| SI-32 | A run on another timeframe stops on a confirmation that is no longer higher | DONE 1.32.0 (refused when the run is created or changed; an existing run holds entries visibly, exits still pass) | test_studio_completion |


## AC. Organisations and access — 9 Dec 2026 (release 1.33.0)

| ID | Gap | Status | Evidence |
|---|---|---|---|
| AC-1 | One firm; no platform level above it | DONE 1.33.0 (organisations INDIVIDUAL/FIRM; the existing firm is HOME; platform roles: owner, engineer, operations, support, security, compliance) | test_access |
| AC-2 | Every trading user sees every account | DONE 1.33.0 (row-level security on every organisation table, forced; checked with a non-superuser role as production runs) | test_access |
| AC-3 | Only an admin connects a broker | DONE 1.33.0 (an individual or firm owner connects their own venues in their organisation; the instrument/provider catalogue stays shared and platform-edited unless catalogue_writes = ORG_ADMINS) | test_access |
| AC-4 | Four fixed roles | DONE 1.33.0 (permission catalogue, 12 duty templates + the 4 classic roles, custom roles per organisation, duty sets FULL/LEAN/SINGLE_OWNER/INDIVIDUAL/CUSTOM) | test_access |
| AC-5 | One person, several duties, admin-authorised | DONE 1.33.0 (grants: role + scope + approver + end date; second-person approval or DIRECT per organisation; separation of duties BLOCK/WARN/COMPENSATE; access reviews; unreviewed grants suspended) | test_access |
| AC-6 | Developer login with every control | DONE 1.33.0 (platform owner enters any organisation with every access; every entry logged; OPEN/NOTIFY/CONSENT per platform and organisation; emergency entry notifies; secrets stay write-only) | test_access |
| AC-7 | Family, delegate and advisor access | DONE 1.33.0 (delegations scoped to named accounts, view or trade, end dates; a firm trading for an individual needs its registration where the jurisdiction lists one) | test_access |
| AC-8 | Onboarding modes and jurisdictions | DONE 1.33.0 (owner/family, in-house, invited firms, public individuals, public firms; per-jurisdiction overrides; jurisdiction rule profiles as data) | test_access |
| AC-9 | Self-approval in small firms | DONE 1.33.0 (SECOND_PERSON, COOLING_OFF, PAPER_ONLY, DAILY_REVIEW; capped by platform ceilings; each self-approval recorded for review) | test_access |
| AC-10 | Endpoints check the four classic roles, not fine permissions | DONE 1.34.0 (every one of the 724 endpoints answers to one permission (access/routes.py); duty roles are checked against it, so a trader places orders but cannot edit limits or strategies and a quant edits strategies but cannot place orders; the four classic roles keep exactly the endpoints their guards allowed; the inline role checks became permission checks; Access › Permission map shows every action, its permission and whether you hold it) | test_permissions |
| AC-11 | Codes unique across organisations | DONE 1.34.0 (migration 106: account, connection, account-group, strategy, calculation, signal, playbook, execution-profile, integration codes, scenario names and risk-profile versions unique per organisation; one firm-wide limit / kill switch / trading state per organisation; firm-wide limits, switches, states, playbooks and firm exposure apply to the order's organisation only; code look-ups use the request's organisation even for a role that bypasses row-level security) | test_tiers |
| AC-12 | Schema or database per organisation | DONE 1.34.0 for SCHEMA (migration 107; pause, copy with structure, foreign keys, triggers and row-level security, verify rows and checksum of every table, switch, resume — copy/verify/switch in one transaction; rollback copies new and changed rows back; refused with an order in flight; order dispatch, look-ups, protection, algos and the risk monitor run once more inside each own schema) · PARTIAL for DATABASE (copy, verify, switch to a dedicated COREI instance and rollback work and are tested; running the dedicated instance itself — server, address, sign-in there — is an operations step; jobs on the home installation do not run for it) | test_tiers |
| AC-13 | Crypto exchange and multi-asset broker adapters | DONE 1.34.0 (Binance spot and USDⓈ-M futures, Bybit v5, Interactive Brokers Client Portal Web API, FIX 4.2/4.4 order routing; each passes the adapter kit and a full lifecycle through the order engine: lost answer → UNKNOWN, never resent, found by client ID, partial then full fill booked once each, refusal, unreachable venue; reconciliation reads their books) · not verified against the real venues (scripted venues in tests; a sandbox run is the next step) | test_venues |
| AC-14 | Firm reporting currency and risk settings are platform-wide | OPEN (tr_settings firm currency and the risk-monitor settings, incl. square-off times, are shared by every organisation; per-organisation values are follow-up work) | — |
| AC-15 | FIX order sessions are one session per action | OPEN (each place / cancel / amend / status logs on with ResetSeqNumFlag; venues that require one persistent session with stored sequence numbers and a drop copy need a session service) | — |
| AC-16 | Background jobs beyond orders and risk are not tier-aware | OPEN (the strategy monitor, intelligence, alerts and research loops run on the shared tables only; an organisation in its own schema gets order dispatch, look-ups, protection, algos and the risk monitor) | — |
| AC-17 | Access screens were configuration-first (prompts, raw JSON, role codes) | DONE 1.35.0 (DEC-184: task-first Team, person page, wizard, roles in words, dialogs with effect and reason; Advanced keeps every expert option) |
| AC-18 | No bulk import of people | OPEN (CSV import of people with roles and accounts; today one at a time or by invitation) |
| AC-19 | The developer cannot lock a login or reset its two-factor from Platform · Users | OPEN (needs an audited platform endpoint; today: organisation reset-password for its own people, and sign-out everywhere) |
| AC-20 | A family member or delegate does not accept the link | OPEN (the account holder's act is the consent; the spec's acceptance step is deferred) |
| AC-21 | Access explorer showed other screens' links; the login's identity was unclear | DONE 1.35.1 (DEC-185) |
