# COREI workflow: eight stages, each with one job

Data moves one way: **collect (1) → select and compare (2) → signal (3) → strategy (4) → risk (5) → allocate (6) → execute (7) → review (8)**.
Each stage reads what the previous stage produced and does not repeat its work.

| # | Stage (screen) | Its one job | Main features, options and controls | State |
|---|---|---|---|---|
| 0 | **Setup › Connectivity** | Connect providers and accounts | Technology › who › accounts; MT5 server and fastest route per account; FIX sessions; broker APIs; credentials (write-only); approvals | Built |
| 1 | **Market data** | Collect, store and watch prices; no analysis | Dashboard: workspaces › sources › instruments (add instrument with every plan option, pause/resume source and instrument, backfill, details, columns, filters, sort, CSV); collection plans; quality; events; backfill; collection switches; archive and backups | Built |
| 2 | **Market intelligence** | Select the collected data for analysis and compare it | Select & compare: source and instrument pickers, filters, 26 columns, grouping, 1/2/4 charts with source overlay, time & sales, same instrument from every source, CSV. Next: analysis sets (instrument × chosen sources → the feed strategies use), features, sessions, regimes, screening | Built (features, regimes, trend strength per timeframe) |
| 3 | **Signal intelligence** | Turn the selected data into signals | Indicators and features, timeframes, signal rules, lifecycle, history | Built (signal board, 100-formula library, research) |
| 4 | **Strategy intelligence** | Combine signals into strategies and test them | Builder, parameters, versions, backtest, paper run, deployments | Built (library, desks, strategy pipeline, trade ideas, selection) |
| 5 | **Risk intelligence** | Decide what is allowed | Limits per account/instrument/portfolio, pre-trade checks, kill switches, margin | Built |
| 6 | **Portfolio intelligence** | Decide which accounts trade and what size | Account groups, allocation rules, lot sizing per account, symbol mapping | Built |
| 7 | **Execution** | Send orders to accounts | Order adapters (MT5 terminal bridge, Upstox), routing, slippage control, order-sending switch | Built (OMS, paper book, configured adapters; LIVE off by default) |
| 8 | **Post-trade** | Check what happened | Fills, positions, reconciliation, P&L, TCA, reports, audit | Built |

## Order adapter capabilities and qualification

The dispatcher uses the account capability in `trading/brokers.py`. Execution › Connections shows the configured route and explains configuration failures. Broker certification and account eligibility require separate evidence.

| Route | Environments and operations wired in COREI | Qualification evidence |
|---|---|---|
| COREI Paper | Internal simulation for eligible mapped instruments. No broker calls. | Local integration tests exercise order placement, fills, position and cancellation accounting. |
| MT5 terminal bridge | Demo and live, through bridge 0.43+. Pre-check, submit, cancel, price modification and broker protection, tag lookup, account book and up to 90 days of trade deals. Direct MT5 SDK routes are for data collection. | A scripted bridge covers transport uncertainty and lifecycle paths. Capture a real demo trace for each used operation, with bridge version, terminal account type, symbol mapping, stable ticket and broker evidence. Qualify each broker and live account class before activation. |
| Upstox | Live connection configuration only. Domestic V3 place, cancel and pending price modification, with V2 lookup, trades, current-day order and trade books, short-term positions and equity-segment margin. COREI's connected route does not accept the vendor sandbox endpoint. | HTTP fixtures cover supported write contracts and read evidence. Vendor sandbox or authorized recordings for each used operation are still required. Match sanitized request and broker response, IDs, exchange/product, status and the outcomes of retries, timeouts and rate limits. [Upstox sandbox](https://upstox.com/developer/api-documentation/sandbox/) |
| FIX | The implemented FIX reader provides market data. FIX sessions can be configured. | An order adapter and venue qualification would be required for order dispatch. |

## Broker reconciliation coverage

MT5 compares the current working set. Upstox compares domestic orders present or expected in the current IST day's order book, and reads only current-day deals. Cached deal comparisons verify linkages to COREI fills. The working-order comparison checks presence, side, broker symbol and remaining quantity for stable COREI orders with an unambiguous broker ticket or tag. Transitional, ambiguous, changing or out-of-interval orders stay unverified. Unrelated broker orders remain visible in the book. An unavailable or out-of-interval observation cannot clear a prior break.

Cash and fee closure are open. MT5 reports account balance and margin. Upstox V2 reports equity-segment used margin and available margin. COREI's starting capital plus fill-derived P&L uses a different basis from a broker cash ledger. A cash comparison needs the opening and closing statement in the same account currency and interval, with complete trade settlements, deposits, withdrawals, transfers, credit, adjustments and fees. Upstox previous-day execution history also needs independently obtained broker evidence. [Upstox order book](https://upstox.com/developer/api-documentation/get-order-book/) · [Upstox V2 funds and margin](https://upstox.com/developer/api-documentation/get-user-fund-margin/)

## India production eligibility

Sources checked 2 December 2026. SEBI's retail algorithmic trading framework took effect on 1 April 2026. NSE's 20 November 2026 circular limits the self-hosted static-IP path to tech-savvy retail clients who develop their own algorithms and requires the broker to obtain an undertaking. The broker-hosted path applies to other retail algorithms under the referenced NSE modalities. [SEBI circular 2025/132](https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html) · [NSE circular INSP/77559](https://archives.nseindia.com/content/circulars/INSP77559.pdf)

Upstox requires registered user-level static egress IPs for order APIs. Its documentation specifies the configured `X-Algo-Name` header for Algo Apps and distinct per-user, shared rate windows across order endpoints. Upstox's current usage policy pauses new Business API onboarding and limits its market data to private use. A multi-holder or third-party workflow needs written provider classification and appropriate data rights. [Upstox API Usage Policy](https://upstox.com/developer/api-documentation/api-usage-policy/) · [Upstox registration and static IP](https://upstox.com/developer/api-documentation/announcements/algo-trading-circular/) · [Upstox rate limits](https://upstox.com/developer/api-documentation/rate-limiting/)

Provider and compliance owners must document the account holder, operator and application classification, broker and exchange approvals applicable to each enabled segment and order flow, identity and consent, the permitted hosting model, and broker-confirmed registered egress and algo identity where applicable. Collect authorized test evidence for the intended routing environment, aggregate throttling across workers and connections by broker user, rejection and unknown-order recovery, and settlement reconciliation. COREI's V3 header and connection-level throttle implement parts of the request contract. The account-specific production qualification remains open.
