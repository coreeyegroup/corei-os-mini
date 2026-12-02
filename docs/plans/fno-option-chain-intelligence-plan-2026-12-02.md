# COREI-OS-MINI · Indian F&O, Option Chain Intelligence, live Processing, decision on chart — plan (2 Dec 2026)

Status: 0.87 (live Processing, decision indicator), 0.88 (F&O foundation, Option chain, OCI), 0.89 (strategy builder, term structure, VIX, report cards) and 0.91 (Options desk, calendar, providers, scheduled reads) shipped — see §3c and §9 for what is and is not built. Labels: **Fact** (sourced), **Inference** (reasoned from
facts), **Hypothesis** (to be proved by a test before it is claimed).

## 0. Objective and success test

The platform must show what other tools do not: the *reason, quality and risk underneath* every number and decision.
Success = a trader can answer, for any instrument at any moment: what the market and the options market say now, how
reliable each number is (age, source, measured hit rate), what the desk will do and why, what it costs and risks under the
Indian rules in force today — and later replay exactly why it acted.

## 1. Current state (from the repo, 0.86.0)

- Instruments support `asset_class OPTION`, `market NSE_FO/BSE_FO`, `lot_size`, `expiry`, `strike`, `option_type` (model only).
- Upstox: OAuth daily login, order placement, quote reader (REST `/v2/market-quote/quotes` polled 1/s), candles, holiday import.
  Zerodha, Dhan, Angel One, Fyers: listed as PLANNED.
- No option chain, no greeks/IV, no contract-master sync, no expiry calendar, no options risk/margins, no multi-leg orders.
- Desk Processing refreshes by polling (`useDeskFlow`, every 20 s); no server push. Decision board is a table window only.

## 2. Indian F&O rules that must drive the design (facts, Dec 2026)

| Rule | Fact | Source |
|---|---|---|
| Expiry days | One weekly benchmark index option per exchange; NSE expiries moved to Tuesday, BSE to Thursday (contracts expiring from 1 Sep 2025). | SEBI circular 26 May 2025; Business Today / Kotak, Jun 2025 |
| Lot sizes | NIFTY 75→65, BANKNIFTY 35→30, FINNIFTY 65→60, MIDCPNIFTY 140→120 from Jan 2026 expiries. | NSE circular 3 Oct 2025 (Zerodha, Upstox notices) |
| Freeze quantity | Revised repeatedly in 2026 (Mar 2, Aug 3, Sep 1, Oct 5 — NIFTY 3,510 — and again Nov 2). Single-order cap; larger orders must be sliced. | NSE circulars FAOP 75521, 76693; tradingqna 31 Oct 2026 |
| Delta-based OI / limits | FutEq (delta) OI; index options EOD net ₹1,500 cr, gross ₹10,000 cr; intraday net ₹5,000 cr (from 1 Oct 2025). Exposure changes as delta changes, without new trades. | SEBI circulars 29 May / 1 Sep 2025; Zerodha support |
| Expiry-day margins | +2% ELM on short options on expiry day; no calendar-spread benefit on expiry day; option premium collected upfront. | SEBI Oct 2024 framework (Zerodha, Upstox explainer) |
| Retail algo / API | From 1 Apr 2026: orders only from whitelisted static IP (primary + secondary), Algo-ID tagging, daily 2FA login; ≤10 orders/s per exchange without strategy registration. Upstox applies static IP to place/modify/cancel/multi/GTT/exit-all. | NSE/INVG/67858; Upstox developer announcements |
| Participant OI | NSE publishes participant-wise OI (Client, DII, FII, Pro; long/short; index/stock futures and options) once a day after close. | NSE reports; marketcalls / niftytrader |

**Unseen-core inference:** every one of these changes during the year. A platform that hard-codes lot size, freeze limit or
expiry weekday is silently wrong after the next circular, and any backtest that uses *today's* lot size and weekday on
*past* data misstates P&L (e.g., 2025 NIFTY trades at 65 instead of 75, Thursday instead of Tuesday). COREI must store these
as dated, versioned reference data and every calculation must use the rules in force on that date.

## 3. Benchmark — leading option-chain platforms

| Reference | Excels at | How | Evidence | Core Eye: adopt / adapt / leave out |
|---|---|---|---|---|
| Sensibull (India) | Retail-friendly chain + OI analysis + strategy builder; live options charts (11 charts), multi straddle/strangle, OI profile on chart, positions on chain | Broker-integrated, curated summaries (PCR, max pain, ATM IV, IVP), strike-range selectors | sensibull.com feature list; Sensibull blog | **Adopt** chain layout, strike-range selector, straddle charts, OI profile on chart. **Adapt**: Sensibull itself says PCR / max pain / IVP have low predictive power → COREI shows each with its *measured* hit rate. |
| Opstra (Definedge) | Depth: IV charts, skew, volatility surface, backtesting, simulator | Historical IV store, what-if engine | Opstra app notes; strike.money review | **Adopt** IV history, surface, simulator; **adapt** backtests to point-in-time rules (lot/expiry/freeze as of date). |
| Quantsapp | OI build-up labelling per strike (long/short build-up, covering, unwinding), trap indicator, sector OI | Price% × OI% quadrant per contract | quantsapp.com; Quantsapp library | **Adopt** build-up tags; **adapt** with data age and minimum-change thresholds so noise is not labelled. |
| Zerodha Kite / Fyers / Dhan chains | Trading from the chain, Greeks, custom columns & strike counts, straddle chain one-click | Broker-native data and order flow | Zerodha support; Fyers 2025 recap | **Adopt** configurable columns/strikes, trade-from-chain into the desk's risk path (never bypassing risk). |
| SpotGamma (US specialist) | Positioning levels: call wall, put wall, zero-gamma flip, regime | Gamma per strike × OI with a sign convention; flip found by re-pricing over hypothetical spots | SpotGamma methodology pages | **Adapt**: SpotGamma states dealer hedging is *estimated, not observed*. India's participant-wise OI shows who is long/short options → calibrate the sign convention per participant instead of the naive "dealers short puts, long calls". Label as estimate. |
| Upstox API (data source) | Chain REST with greeks/PCR/POP; WebSocket V3 option_greeks / full modes | `/v2/option/chain`; V3 feed: option_greeks up to 3,000 keys, full 2,000, full_d30 50/connection (Plus) | Upstox docs; community threads report empty chain / missing WS greeks at times | **Adopt** as first source; **never depend on it alone**: compute IV/greeks in COREI (Black-76 on the future) and flag divergence. |

### 3b. Global benchmark — forex and international platforms (added 2 Dec 2026, owner: "consider all world top platforms")

What each does best, how, and the gap COREI targets. "Observed" = vendor documentation or help pages read this session;
"inference" = our reading of what follows from it.

| Reference | Excels at | How | Evidence | Gap COREI targets (adopt / adapt / leave out) |
|---|---|---|---|---|
| MetaTrader 5 (forex/CFD) | Ubiquity, multi-threaded Strategy Tester with remote/cloud agents, DOM, MQL5 events, built-in MCP for AI agents (2026) | Broker-hosted servers, MQL5 EAs, tester modes from open-prices to real ticks | metatrader5.com help (Strategy Testing), release notes Jul 2026, news Oct 2026 | **Adopt**: MT5 stays a COREI execution venue (adapter exists). **Gap**: DOM is live only — MT5 gives no order-book history (observed in MQL5 Market "book player" listing); tester results are not tied to the account's real decisions. COREI: every live decision replayed with the same code (decision indicator), stored chain snapshots replayable. |
| cTrader (forex/CFD) | Three DOM views (standard, price, VWAP), cloud cBots in C#/Python, trade receipts with slippage | Spotware STP model, cTrader Algo cloud execution | spotware.com product page; help.ctrader.com glossary; reviews | **Adopt**: execution receipts (COREI TCA has slippage). **Gap**: cBot vendors themselves state DOM is not recorded for backtests (observed). COREI: record what it decides on (chain snapshots append-only) so tests use what was actually seen. |
| TradingView (global charts) | Charting, Pine strategies, Bar Replay, huge community | Broker emulator on chart OHLC; replay depth by plan | TradingView support (repainting page; Bar Replay page); Pine docs | **Adopt**: on-chart strategy marks, replay. **Gap**: TradingView documents that historical and real-time bars can differ ("repainting") and that its emulator fills from chart data. COREI: closed-bar decisions are deterministic and the forming bar is labelled *provisional* and never ordered (0.87); option levels are point-in-time. |
| NinjaTrader (futures) | ATM order brackets, Order Flow+ volumetric bars | Bracket templates attached to entries; footprint data | NinjaTrader forum (imbalance not exposed to NinjaScript, feature request SFT-3586) | **Adopt**: bracket templates = COREI plan (entry/SL/T1/T2). **Gap**: analytics shown on screen but not available to the strategy (observed for imbalance). COREI rule: every number on screen is an engine input (OC score → `oc_score`). |
| Bookmap (order flow) | Liquidity heatmap: historical limit-order book, absorption/iceberg trackers | Continuous order-book snapshots | bookmap.com features / why-bookmap | **Adapt**: the same "show what candles hide" idea applied to options — OI walls, gamma, build-ups per strike over time. **Leave out** tick-level DOM heatmap for now (no exchange L3 feed in scope). |
| thinkorswim (US options) | Analyze tab: simulated trades, risk profile (today vs expiry), probability analysis, thinkBack | Option model over price/time/IV slices | toslc.thinkorswim.com Analyze manual; Schwab learn pages | **Adopt** next (0.89+): risk profile and probability cone from COREI greeks; **adapt**: thinkorswim's probabilities are theoretical (Schwab says so) — COREI adds the measured report card beside them. |
| Interactive Brokers TWS Risk Navigator | What-if portfolios, margin under alternative regimes, VaR, scenario plots | Portfolio re-priced under scenarios | IBKR FAQ and Campus lessons | **Adopt** next: what-if F&O exposure (FutEq, ELM on expiry day) before an order; 0.88 already checks lot, freeze and cut-off pre-trade. |
| QuantConnect (LEAN) | Open-source engine, many asset classes, cloud research | Event-driven backtests, universe selection | QuantConnect forum threads on survivorship/delisting | **Adopt**: one engine for research and live (COREI already). **Gap**: users report universe/data drift between runs (forum, unverified as systemic). COREI: dated rules (lot, expiry weekday) and append-only snapshots make reruns identical. |
| Bloomberg / SpotGamma (institutional / specialist) | Cross-asset data; dealer-gamma levels | Proprietary data, positioning estimates | Not re-checked this session (SpotGamma methodology in §3) | **Adapt**: SpotGamma-style walls/flip, but signed from NSE participant OI where available and labelled as estimate. |

**Synthesis (inference).** Leading platforms are strong at *showing* (charts, DOM, chains) and *testing* (strategy
testers). The recurring weakness is the gap between what is shown, what is tested and what is traded: live-only data that
cannot be replayed (MT5/cTrader DOM), repainting or emulated fills (TradingView), screen analytics a strategy cannot read
(NinjaTrader), theoretical probabilities with no record of how they did (thinkorswim). COREI's position is to close that
gap: one recorded, point-in-time decision path from data → intelligence → plan → risk → order, every number with its
source and age, and every indicator with its own measured report card.

### 3c. Differentiators — status after 0.88

| # | Differentiator | Where it lives | Status |
|---|---|---|---|
| 1 | Point-in-time F&O rules (lot, expiry weekday) | `fno_rules`, `rules.rule()`; Option chain › Rules | Built (tested: NIFTY 75 → 65 across Jan 2026, NSE Thursday → Tuesday from 1 Sep 2025) |
| 2 | Every number carries its truth (COREI vs broker IV, quality score) | `chain.enrich`, chain table ⚠, Data quality | Built; per-strike staleness needs the V3 stream (not built) |
| 3 | Indicators with a report card | `oc_intel.report_card`; Option chain › intelligence | Built: walls held, score direction, PCR direction, max-pain pull, move inside straddle, gamma regime (0.89) |
| 4 | Participant-calibrated gamma map | `oc_intel.analyse(participants=…)`; Participant OI upload | Built (sign convention stated); 60-session validation vs naive baseline: pending data |
| 5 | Regulation-aware pre-trade checks | `fno.guards` in `risk.check` | Partly built: lots, freeze (refuse + orders needed), expiry cut-off, ELM note. FutEq limits, OPS throttle, static IP: not built |
| 6 | Decision provenance on the chart | Decision indicator (0.87) + OC levels on the chart (0.88) | Built |
| 7 | Expiry-day intelligence | pin risk in regime label, hours to expiry, straddle range | Partly built; theta clock and max-pain migration chart: next |
| 8 | Analytics are engine inputs (no "screen-only" numbers) | `oc_score` engine input (`use_oc`, `weight_oc`), point-in-time per bar | Built |

## 4. What COREI will have that others do not (differentiators)

Each is a **hypothesis** until its acceptance test passes.

1. **Rules as dated data (point-in-time F&O rules).** Lot size, freeze qty, expiry weekday, tick, margins and charges are
   versioned by effective date and used by live trading, paper fills and backtests. *Test:* a 2025 backtest reproduces the
   lot and weekday then in force; changing today's rule does not change past results.
2. **Every number carries its truth.** Each chain value shows source, age, and whether COREI's own IV/greeks agree with the
   broker's. Stale strikes are greyed, never silently used. *Test:* kill the feed for one strike → it is marked stale within
   one refresh and excluded from intelligence.
3. **Indicators with a report card.** PCR, max pain, OI walls, build-ups, gamma flip each show their measured hit rate on
   this underlying's own history (how often the wall held, how often expiry settled near max pain). *Test:* report card
   recomputes deterministically from stored snapshots.
4. **Participant-calibrated gamma map (India-specific).** Net gamma by strike using participant-wise OI to sign who is
   short options, giving walls, flip and regime (dampening vs amplifying). *Test:* walls/flip vs subsequent price over ≥ 60
   sessions beat a naive max-OI baseline; otherwise demoted.
5. **Regulation-aware exposure across brokers.** Live FutEq (delta) exposure per index across every account/broker, against
   your own limits and the SEBI caps; expiry-day ELM forecast; freeze-qty slicing; ≤10 OPS throttle; static-IP readiness.
   *Test:* a simulated OTM→ITM move raises FutEq exposure without new trades and trips the configured limit.
6. **Decision provenance on the chart.** The desk's live plan (side, entry, stop, targets, invalidation) drawn on the chart,
   provisional on the forming bar and confirmed on close, with every past decision's outcome — so the chart shows *why* and
   *how well*, not only price.
7. **Expiry-day intelligence.** Theta/gamma clock, pin risk around high-OI strikes, max-pain migration, straddle decay vs
   theoretical — tuned to the Tuesday (NSE) / Thursday (BSE) cycle.

## 5. Indian F&O setup — what must be built

A. **Reference data (daily, versioned):** contract master per broker (underlying → expiries → strikes → CE/PE keys, lot,
   tick, freeze qty); exchange expiry calendar with holiday shifts; India VIX; risk-free rate (91-day T-bill) for IV; F&O ban
   list / MWPL; participant-wise OI (EOD); results & events calendar; Indian cost table (STT, exchange, SEBI, stamp, GST) by date.
B. **Market data:** Upstox V3 WebSocket reader (ltpc for spot/futures, option_greeks/full for chain strikes, auto-subscribe
   ATM ± N strikes and re-centre as spot moves); chain snapshot via `/v2/option/chain`; COREI IV/greeks calculator
   (Black-76 on the synthetic/actual future, exact decimals for prices); snapshot store (per minute) for history/report cards.
C. **Option instruments in the desk:** underlying-level selection (NIFTY, BANKNIFTY, SENSEX, stocks) with strike rules
   (ATM ± n, by delta, by premium) resolved at decision time; expiry rule (current week / next / monthly).
D. **Orders:** product NRML/MIS, LIMIT/SL/SL-M, market price protection; v3 auto-slicing by freeze qty; multi-leg baskets
   (buy legs before sell legs for margin; leg-failure policy: hedge, retry within band, or flatten); GTT; static IP + Algo-ID
   + OPS throttle; idempotent client IDs (existing UNKNOWN-state rules apply).
E. **Risk:** margin pre-check (broker margin API) incl. expiry-day ELM and lost calendar benefit; position Greeks limits
   (Δ, Γ, ν, θ) per desk/account/underlying; FutEq exposure monitor; ban-list block; physical-settlement warning for
   stock options ITM near expiry; expiry-day cut-off and auto-flatten options.
F. **Paper options simulator:** fills at bid/ask with depth, upfront premium debit, intrinsic settlement at expiry,
   Indian charges, lot/freeze rules of the date.
G. **Option Chain screen:** expiry selector (multi-expiry), strikes count and range, spot/future ATM basis, configurable
   columns (OI, ΔOI, volume, LTP, change, bid/ask, IV, Δ Γ Θ ν, build-up tag, data age), in-cell OI bars, ATM/ITM shading,
   summary strip (spot, future, ATM IV, IVR/IVP, VIX, PCR, max pain, straddle price, expected move, days/hours to expiry),
   trade-from-chain into a basket (through risk), live positions on the chain.
H. **Chain charts:** OI and ΔOI by strike (range selector), multi-strike OI over time, PCR and ATM IV over time, IV smile &
   skew, term structure, IV surface, ATM/multi straddle-strangle charts, payoff & what-if (date/IV/spot shift).

## 6. Option Chain Intelligence (OCI) — the core

A new Intelligence stage between Signal intelligence and Strategies, with its own output in Processing and as an engine
input group `oc` (−100…+100 with components), plus levels for the chart and strategies.

| Layer | Computes | Output |
|---|---|---|
| L1 Truth | Freshness per strike, gaps, broker vs COREI IV/greeks divergence, liquidity (spread, volume) | quality score; excluded strikes |
| L2 Positioning | Call/put OI walls, ΔOI build-up per strike (price%×OI% with thresholds), writer zones, wall migration events | support/resistance with strength; events |
| L3 Volatility | ATM IV, IVR/IVP, 25Δ risk reversal (skew), term structure, IV − realised (VRP), event premium, expected move | vol regime (cheap/rich, expanding/contracting) |
| L4 Gamma map | Net gamma by strike (participant-calibrated), flip level, walls, pin risk near expiry | regime: dampening / amplifying; key levels |
| L5 Flow | Volume/OI spikes, fresh positions, bid/ask-side aggression from depth | unusual activity list |
| L6 Participants | FII / Pro / Client net options & futures (EOD) and change | positioning bias (daily) |
| L7 Synthesis | Weighted, deterministic OCI score + regime label + confidence; each component with measured hit rate | `oc_score`, `oc_regime`, levels → engine, strategies, chart, AI evidence |

Rules: closed snapshots only for decisions (deterministic); provisional values shown live but never traded; every output
stores its input fingerprint in the decision log.

## 7. Processing becomes live (owner point 4)

- Server push (Server-Sent Events from FastAPI; no new infrastructure) per desk: new tick, bar, signal, MI/SI/OCI result,
  decision, order. Polling stays as fallback.
- "Live" control on Processing: Live (as data arrives) / every 1 s / 5 s / on bar close / Paused; each card shows "as of" time
  and age, flashes changed values, and shows a stale badge when its source is late.
- Two states per step: **provisional** (forming bar, dashed, never ordered) and **confirmed** (closed bar, solid, the only
  input to orders) — avoids the repainting trap while still showing everything moving.
- Step cards get small sparklines (score over the session).

## 8. Decision board on the chart (owner point 5)

- New chart window "Decision" (like Indicators / Signals & trades): show side & score label, entry line, stop line, target
  lines (R and level targets), shaded risk/reward boxes, invalidation level, gate status on hover, AI verdict badge.
- Provisional (forming bar, dashed) and confirmed (bar close, solid); updates live with Processing.
- History: past board/run decisions as markers with outcome (target hit / stop hit / expired / WAIT) and the running hit rate.
- With OCI: walls, gamma flip and max pain as labelled horizontal levels; optional OI profile on the price axis.

## 9. Delivery sequence (each a release: build → test → PR → CI → merge)

| Release | Scope | Depends on |
|---|---|---|
| 0.87 | Live Processing (SSE, provisional/confirmed, Live control, sparklines) + Decision on chart | nothing external |
| 0.88 (shipped) | F&O foundation + Option Chain screen + OCI: dated rules & contract master, chain snapshots (REST, append-only), COREI IV/greeks, OCI L1–L7, report card, participant OI upload, pre-trade F&O guards, `oc` engine input, OC levels on chart and in Processing. **Not in 0.88:** V3 WebSocket, VIX feed, slicing, FutEq limits | Upstox login (exists) |
| 0.89 (shipped) | Strategy builder (exact expiry payoff + model curve, PoP, greeks, cone), term structure across expiries, India VIX, per-indicator report cards (PCR, max pain pull, straddle, gamma regime). **Deferred:** V3 WebSocket (needs protobuf dependency — owner decision), IV surface, broker margin | 0.88 |
| 0.91 (shipped) | Options desk (India): calendar, providers, scheduled reads, basis, options engine and plan log (DEC-135) | 0.89 |
| 0.92 | Option baskets through risk and the OMS: instruments from the contract master, buy legs first, leg-failure rule, margin; Upstox V3 stream (if approved); strike/expiry rules in desks (ATM ± n, by delta) and trade-from-chain into a basket through risk | 0.89 |
| 0.93 | Options risk: slicing, margins/ELM, Greeks & FutEq limits, static IP/Algo-ID/OPS throttle, paper options simulator | static IP on the server |
| 0.94 | Point-in-time options backtesting | historical options data source (to verify) |

## 10. Owner decisions needed

1. Sequence: 0.87 first (live Processing + decision on chart), then F&O from 0.88 — recommended.
2. First F&O data source: Upstox (reader exists). Zerodha / Dhan / Fyers next, behind the same adapter.
3. Static IP for the server (needed before any F&O order via API, demo or live).
4. Historical option data for backtests: source to be chosen (Upstox expired-instrument history to be verified).

## 11. Acceptance criteria (summary)

- Rules: a dated rule change never alters a past result; current rules come from the daily contract master.
- Chain: every value shows age and source; stale strikes excluded; COREI greeks within tolerance of broker or flagged.
- OCI: deterministic from stored snapshots; each component has a measured hit rate; engine input `oc` logged with fingerprint.
- Live Processing: cards update within one push interval; provisional never reaches orders (test).
- Chart decision: entry/stop/target lines equal the board's plan values exactly; outcome markers match the decision log.
- Risk: FutEq/Greeks limits block before order; freeze-qty slicing and ≤10 OPS throttle proven in tests.

## 12. Gap audit of the live screen (2 Dec 2026, after 0.89.0)

Live check: the screen could not load any data (public shell 403 on `/api/oc/*`) — fixed in 0.89.1. Every item below is
judged against Sensibull, Opstra, Quantsapp, Kite/Fyers/Dhan, thinkorswim and IBKR (§3, §3b).

| Pri | Area | Gap | Proposed |
|---|---|---|---|
| P0 | Access | `/api/oc/*` blocked by Caddy; route test vacuous; generic 403 text; picker repeated per panel; no "sync first" step | **Fixed 0.89.1** |
| P1 | Live data | No per-strike streaming or per-strike age; chain refreshes by REST every 15–180 s | Upstox V3 WebSocket reader (needs `protobuf` — owner decision) |
| P1 | Basis | ATM and expected move use the parity forward only; no futures price, basis or choice "ATM on spot / future" | Read the near future with the chain; show basis; ATM choice |
| P1 | Intraday history | No ATM straddle chart, multi-strike OI-over-time, PCR/max-pain intraday from stored reads per expiry | Scheduled reads (every N min while market open) + charts from `oc_snapshots` |
| P1 | Scheduled reads | Reads happen only while the screen is open; report cards and history stay thin | Server-side read schedule per underlying/expiry (collector job), market hours only |
| P1 | Trade from chain | Order check only; option contracts are not instruments, so the ticket cannot take them | Create the instrument from the contract master on demand; send through risk; basket of legs (0.90) |
| P2 | Chain controls | No strike filter by % / delta, no LTP change %, OI change %, bid/ask qty, hide illiquid, column presets, positions at strikes | Column presets + filters; positions overlay from Portfolio |
| P2 | Builder | One expiry only (no calendars), no margin, no save/load, no P&L table at spot slices, no live positions import | Multi-expiry legs; broker margin API; saved strategies |
| P2 | Volatility | No IV surface/skew over time, no VIX history chart | Surface from term + smile reads; VIX series |
| P2 | Alerts | None on wall shift, PCR threshold, IV spike, gamma-flip cross | Alerts on OC metrics through the existing alert path |
| P3 | Regulation | FutEq/greeks limits, 10 OPS throttle, static-IP readiness, ban list, physical-settlement warning, expiry auto-square | 0.91 |
| P3 | Paper / backtest | No options paper simulator; no options history for backtests | 0.91–0.92 (data source to choose) |
| P3 | Participants | Upload only (NSE blocks automated download) | Keep upload; add reminder after 18:00 IST |

## Sources

- SEBI expiry framework: business-standard.com (26 May 2025); businesstoday.in (17 Jun 2025); kotaksecurities.com
- Lot sizes: zerodha.com/marketintel/bulletin/429705; upstox.com/announcements (Nov 2025); venturasecurities.com
- Freeze limits: nsearchives.nseindia.com FAOP75521, FAOP76693; tradingqna.com (31 Oct 2026); 5paisa.com
- FutEq limits: nsearchives SURV70553; business-standard.com (2 Sep 2025); support.zerodha.com delta-based limits
- Expiry ELM / upfront premium / calendar spread: zerodha.com/z-connect; upstox.com explainer
- Algo rules: Upstox developer announcements (algo-trading-circular, static-ip-apis); fyers.in; zerodha.com/z-connect
- Upstox APIs: upstox.com/developer/api-documentation (option chain, v3 market data feed, v3 place order)
- Sensibull: blog.sensibull.com (option chain tutorial), sensibull.com; Opstra: strike.money review; Quantsapp: quantsapp.com
- Global platforms (2 Dec 2026): metatrader5.com help and release notes; spotware.com, help.ctrader.com; tradingview.com support (repainting, Bar Replay); forum.ninjatrader.com; bookmap.com; toslc.thinkorswim.com, schwab.com/learn; interactivebrokers.com FAQ and Campus; quantconnect.com forum
- SpotGamma: spotgamma.com/gamma-exposure-explained, support.spotgamma.com
- Participant-wise OI: niftytrader.in/participant-wise-oi; algotest.in
