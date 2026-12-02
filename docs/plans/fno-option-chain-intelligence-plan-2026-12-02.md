# COREI-OS-MINI · Indian F&O, Option Chain Intelligence, live Processing, decision on chart — plan (2 Dec 2026)

Status: PROPOSAL for owner approval. Nothing here is built yet. Labels: **Fact** (sourced), **Inference** (reasoned from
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
| 0.88 | F&O foundation: versioned rules & contract master, expiry calendar, VIX/rate, Upstox V3 WebSocket reader, chain snapshot store, COREI IV/greeks | Upstox login (exists) |
| 0.89 | Option Chain screen + chain charts (§5 G–H) | 0.88 |
| 0.90 | Option Chain Intelligence L1–L5, L7; `oc` engine group; chart levels; report cards | 0.88–0.89 |
| 0.91 | Options trading: strike/expiry rules, baskets & leg risk, slicing, margins/ELM, Greeks & FutEq limits, static IP/Algo-ID/OPS, paper options simulator | static IP on the server |
| 0.92 | Participant data (L6), point-in-time options backtesting | historical options data source (to verify) |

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

## Sources

- SEBI expiry framework: business-standard.com (26 May 2025); businesstoday.in (17 Jun 2025); kotaksecurities.com
- Lot sizes: zerodha.com/marketintel/bulletin/429705; upstox.com/announcements (Nov 2025); venturasecurities.com
- Freeze limits: nsearchives.nseindia.com FAOP75521, FAOP76693; tradingqna.com (31 Oct 2026); 5paisa.com
- FutEq limits: nsearchives SURV70553; business-standard.com (2 Sep 2025); support.zerodha.com delta-based limits
- Expiry ELM / upfront premium / calendar spread: zerodha.com/z-connect; upstox.com explainer
- Algo rules: Upstox developer announcements (algo-trading-circular, static-ip-apis); fyers.in; zerodha.com/z-connect
- Upstox APIs: upstox.com/developer/api-documentation (option chain, v3 market data feed, v3 place order)
- Sensibull: blog.sensibull.com (option chain tutorial), sensibull.com; Opstra: strike.money review; Quantsapp: quantsapp.com
- SpotGamma: spotgamma.com/gamma-exposure-explained, support.spotgamma.com
- Participant-wise OI: niftytrader.in/participant-wise-oi; algotest.in
