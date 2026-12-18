---
id: ref-formulas
title: Reference · Formulas (strategy library)
group: Reference
audience: everyone
order: 3
generated: true
---
# Reference · Formulas (strategy library)

> Written by `scripts/docs_generate.py` from the code on every release. Do not edit by hand: change the code and run the script.

Every formula the platform can compute, in catalogue order: what it measures, its default settings and allowed ranges, the data it needs and whether it can run now.

100 formulas in 10 families.

## Trend

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 1 | `EMA_TREND` | EMA trend | SIGNAL | > 0 uptrend (long), < 0 downtrend (short); a cross through 0 is the entry; larger \|score\| = stronger trend | fast 9 (1–100000), slow 21 (1–100000), scale 1.0 (0.01–100000) | bars | READY |
| 2 | `SMA_TREND` | SMA trend | SIGNAL | fast SMA above slow = bull (golden cross on 50/200), below = bear (death cross) | fast 20 (1–100000), slow 50 (1–100000), scale 1.0 (0.01–100000) | bars | READY |
| 3 | `MACD_MOMENTUM` | MACD momentum | SIGNAL | MACD above its signal line and rising = bullish momentum; below = bearish | fast 12 (1–100000), slow 26 (1–100000), signal 9 (1–100000), scale 0.5 (0.01–100000) | bars | READY |
| 4 | `TRIPLE_MA` | Triple moving average | SIGNAL | +100 = fast > mid > slow (strong uptrend, long only); −100 = fully bearish order; 0 or ±50 = mixed, no trade | fast 5 (2–200), mid 20 (3–400), slow 50 (4–1000) | bars | READY |
| 5 | `SUPERTREND` | Supertrend | SIGNAL | positive = price above the line (long, the line is the trailing stop); negative = below (short); sign flip = entry/exit | period 10 (2–200), multiplier 3.0 (0.5–10.0) | bars | READY |
| 6 | `PARABOLIC_SAR` | Parabolic SAR | SIGNAL | positive = dots below price (uptrend), negative = above (downtrend); a flip reverses the side | step 0.02 (0.001–0.2), max_af 0.2 (0.01–1.0) | bars | READY |
| 7 | `ICHIMOKU` | Ichimoku Kinko Hyo | SIGNAL | +100 = above the cloud, Tenkan > Kijun, Chikou above price (strong long); −100 = all bearish; inside the cloud = weak | tenkan 9 (2–100), kijun 26 (3–200), senkou 52 (4–400) | bars | READY |
| 8 | `HULL_MA` | Hull moving average | SIGNAL | positive = HMA rising (long), negative = falling (short); reacts faster than an EMA, so more whipsaw | period 21 (4–400), scale 1.0 (0.1–10.0) | bars | READY |
| 9 | `KAMA` | Kaufman adaptive moving average | SIGNAL | large \|score\| = clean trend in the KAMA slope direction; near 0 = noise (stand aside) | period 10 (2–200), fast 2 (1–50), slow 30 (3–200) | bars | READY |
| 10 | `LINREG_TREND` | Linear regression trend | SIGNAL | > +70 = steady uptrend (R² > 0.7); < −70 = steady downtrend; \|score\| < 30 = no reliable trend | period 50 (5–500) | bars | READY |

## Breakout

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 11 | `DONCHIAN_BREAKOUT` | Donchian breakout | SIGNAL | near +100 = at the channel high (breakout long); near −100 = at the low (short) | period 20 (1–100000) | bars | READY |
| 12 | `TURTLE` | Turtle trading system | SIGNAL | +100 = in a long breakout, −100 = in a short breakout, 0 = flat (no position) | entry 20 (5–300), exit 10 (2–200), atr_period 20 (2–200) | bars | READY |
| 13 | `KELTNER_BREAKOUT` | Keltner channel breakout | SIGNAL | +100 = at or beyond the upper band (strong up-momentum); −100 = beyond the lower band; near 0 = inside, ranging | period 20 (2–300), atr_period 10 (2–200), multiplier 2.0 (0.5–6.0) | bars | READY |
| 14 | `BOLLINGER_BREAKOUT` | Bollinger breakout | SIGNAL | +100 = closing at or above the upper band (breakout long); −100 = at or below the lower band (breakdown short) | period 20 (2–300), deviations 2.0 (0.5–5.0) | bars | READY |
| 15 | `WILLIAMS_VOL_BREAKOUT` | Volatility breakout (Larry Williams) | SIGNAL | +100 = the buy stop has been hit (long for the day); −100 = the sell stop hit (short); in between = waiting | k 0.6 (0.1–2.0), session_offset_min 0 (-720–720) | bars | READY |
| 16 | `NR7_BREAKOUT` | Narrow range 7 breakout | SIGNAL | a narrow bar marks compression; its break starts the move: +100 long, −100 short, 0 still inside | period 7 (3–50), look 5 (1–50) | bars | READY |
| 17 | `INSIDE_BAR_BREAKOUT` | Inside-bar breakout | SIGNAL | +100 = upside break of the mother bar (long, stop at its low); −100 = downside break | look 5 (1–50) | bars | READY |
| 18 | `CHANDELIER` | ATR channel / Chandelier exit | SIGNAL | +100 = long side (trail with the long stop); −100 = short side; a flip is the exit and reversal | period 22 (2–300), multiplier 3.0 (0.5–10.0) | bars | READY |
| 19 | `HIGH_52W` | 52-week high breakout | SIGNAL | +100 = at a new 52-week high (momentum long); −100 = at or below `floor` of the high (avoid longs) | period 252 (20–1000), floor 0.7 (0.3–0.95) | bars | READY |
| 20 | `TRIANGLE_BREAKOUT` | Triangle / flag breakout | SIGNAL | a volume-confirmed close outside a narrowing pattern = entry in that direction; 0 = still inside or no volume | period 40 (10–300), volume_mult 1.5 (1.0–5.0) | bars, volume | READY |

## Oscillator

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 21 | `RSI_REVERSION` | RSI reversion | SIGNAL | RSI < 30 oversold (score > +40, buy in a range); > 70 overbought (sell) | period 14 (1–100000) | bars | READY |
| 22 | `RSI_MOMENTUM` | RSI momentum | SIGNAL | RSI above 50 and rising = bullish momentum; below 50 = bearish | period 14 (1–100000) | bars | READY |
| 23 | `STOCHASTIC_REVERSION` | Stochastic reversion | SIGNAL | %K < 20 oversold (buy), > 80 overbought (sell) | period 14 (1–100000), smooth 3 (1–100000) | bars | READY |
| 24 | `STOCH_RSI` | Stochastic RSI | SIGNAL | StochRSI < 0.2 oversold (score > +60, buy); > 0.8 overbought (sell); fast, use with a trend filter | rsi_period 14 (2–200), period 14 (2–200) | bars | READY |
| 25 | `WILLIAMS_R` | Williams %R | SIGNAL | %R −100…−80 oversold (score ≥ +60, buy); −20…0 overbought (sell) | period 14 (2–200) | bars | READY |
| 26 | `CCI` | Commodity Channel Index | SIGNAL | CCI > +100 = strong up (score > +50, trend entry); < −100 = strong down; ±200 = extreme | period 20 (2–300) | bars | READY |
| 27 | `RATE_OF_CHANGE` | Rate of change / momentum | SIGNAL | > 0 rising (long bias), < 0 falling; a zero cross is the signal; ±100 = a move of scale_pct % | period 12 (1–500), scale_pct 5.0 (0.01–100.0) | bars | READY |
| 28 | `MOMENTUM_TSTAT` | Momentum (t-stat) | SIGNAL | \|t\| > 2 = statistically significant drift in its direction; \|t\| < 1 = noise | period 20 (1–100000), scale 2.0 (0.01–100000) | bars | READY |
| 29 | `AWESOME_OSCILLATOR` | Awesome oscillator | SIGNAL | above 0 = bullish, below = bearish; the zero cross marks the trend change | fast 5 (2–100), slow 34 (3–400), scale 1.0 (0.1–10.0) | bars | READY |
| 30 | `TSI` | True Strength Index | SIGNAL | > 0 bullish, < 0 bearish; TSI crossing its signal line = entry; ±25 = stretched | long 25 (2–200), short 13 (1–100), signal 7 (1–50), scale 50.0 (5.0–100.0) | bars | READY |

## Mean reversion

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 31 | `ZSCORE_REVERSION` | Z-score reversion | SIGNAL | z < −2 cheap (buy), z > +2 rich (sell); exit near z = 0 | period 20 (1–100000), zmax 2.0 (0.01–100000) | bars | READY |
| 32 | `BOLLINGER_REVERSION` | Bollinger reversion | SIGNAL | below the lower band = buy back to the middle; above the upper band = sell | period 20 (1–100000), deviations 2.0 (0.01–100000) | bars | READY |
| 33 | `VWAP_REVERSION` | VWAP reversion | SIGNAL | far below VWAP = buy back toward it; far above = sell | period 20 (1–100000), scale 1.0 (0.01–100000) | bars, volume | READY |
| 34 | `OU_REVERSION` | Ornstein–Uhlenbeck reversion (half-life) | SIGNAL | positive = below its fitted mean with a fast enough pull back (buy); negative = above (sell); 0 = too slow to revert | period 100 (20–2000), zmax 2.0 (0.5–5.0), max_half_life 20.0 (1.0–500.0) | bars | READY |
| 35 | `HURST_REGIME` | Hurst exponent regime | FILTER | H < 0.5 (negative) = mean-reverting, use reversion formulas; ≈ 0.5 = random walk; H > 0.5 (positive) = trending | period 128 (32–2000) | bars | READY |
| 36 | `VARIANCE_RATIO` | Variance ratio test | FILTER | VR < 1 (negative) = mean reversion; VR > 1 (positive) = momentum; choose the family accordingly | period 100 (20–2000), q 4 (2–50) | bars | READY |
| 37 | `ENVELOPE` | Moving-average envelope | SIGNAL | +100 = at or below the lower band (fade back up to the SMA); −100 = at or above the upper band | period 20 (2–400), pct 2.0 (0.05–20.0) | bars | READY |
| 38 | `CONNORS_RSI2` | Connors RSI-2 | SIGNAL | positive = buy the dip in an uptrend (exit when C > SMA5); negative = sell the rip in a downtrend; 0 = no setup | rsi_period 2 (2–10), trend 200 (20–500), buy 10.0 (1.0–40.0), sell 90.0 (60.0–99.0) | bars | READY |
| 39 | `KALMAN_FAIR_VALUE` | Kalman filter fair value | SIGNAL | positive = price below its filtered fair value (buy); negative = above (sell); adapts faster than a moving average | responsiveness 0.01 (0.0001–1.0), period 50 (10–1000), zmax 2.0 (0.5–5.0) | bars | READY |
| 40 | `MA_DEVIATION` | Distance from the moving average | SIGNAL | −100 = the most stretched above the average in the look-back (fade or take profit); +100 = most washed-out below | period 50 (5–500), lookback 250 (50–2000) | bars | READY |

## Volatility & regime

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 41 | `ADX_DIRECTION` | ADX direction | SIGNAL | ADX > 25 = trend in the +DI/−DI direction (score sign); ADX < 20 = no trend (score near 0) | period 14 (1–100000), full_at 30.0 (0.01–100000) | bars | READY |
| 42 | `ATR_SIZING` | ATR volatility sizing | SIZING | higher ATR = wider stop and a smaller position; the base of every volatility-scaled stop and size | period 14 (2–200), risk_pct 1.0 (0.05–10.0), stop_atr 2.0 (0.5–10.0) | bars | READY |
| 43 | `TTM_SQUEEZE` | Bollinger / Keltner squeeze (TTM) | SIGNAL | 0 with squeeze on = energy building; when it fires, positive = breakout long, negative = short | period 20 (5–200), deviations 2.0 (0.5–5.0), keltner 1.5 (0.5–5.0), scale 1.0 (0.1–10.0) | bars | READY |
| 44 | `BOLLINGER_BANDWIDTH` | Bollinger bandwidth | FILTER | −100 = the tightest bands in the look-back (compression: a breakout is near); +100 = widest (expansion, possible exhaustion) | period 20 (2–300), deviations 2.0 (0.5–5.0), lookback 125 (20–2000) | bars | READY |
| 45 | `IV_VS_HV` | Implied vs historical volatility | FILTER | positive = options rich vs realised moves (sell premium, #95–96); negative = cheap (buy options, #97–98) | period 20 (5–252), bars_per_year 252 (1–100000) | bars, options | NEEDS_DATA |
| 46 | `GARCH_VOL` | GARCH(1,1) volatility forecast | FILTER | positive = volatility rising above normal (cut size, widen stops); negative = calmer than normal (room to add) | alpha 0.08 (0.01–0.3), beta 0.9 (0.5–0.99), period 250 (50–5000), bars_per_year 252 (1–100000) | bars | READY |
| 47 | `INDIA_VIX_REGIME` | India VIX regime | FILTER | +100 calm (option selling and trend trades fit); −100 fear (smaller size, wider stops, buy protection) | calm 13.0 (5.0–40.0), fear 20.0 (8.0–80.0) | bars, second | NEEDS_DATA |
| 48 | `VOL_TERM_STRUCTURE` | Volatility term structure | FILTER | positive = contango (normal, risk-on); negative = backwardation (stress, cut long exposure) | band 0.2 (0.05–1.0) | bars, second, third | NEEDS_DATA |
| 49 | `CHOPPINESS` | Choppiness index | FILTER | CHOP < 38.2 (score ≥ +100) = trending, use trend formulas; > 61.8 (≤ −100) = choppy, use range formulas | period 14 (2–200) | bars | READY |
| 50 | `VOL_REGIME_HMM` | Two-state volatility regime (HMM) | FILTER | −100 = almost surely the high-volatility state (defensive: smaller size, hedge); +100 = calm state (full size) | period 250 (60–2000), refit 50 (5–500) | bars | READY |

## Volume & order flow

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 51 | `SESSION_VWAP` | Session VWAP trend | SIGNAL | positive = holding above VWAP (buyers in control, buy pullbacks to it); negative = below (sellers); ±100 = at the ±kσ band, stretched | deviations 2.0 (0.5–5.0), session_offset_min 0 (-720–720) | bars, volume, intraday | READY |
| 52 | `ANCHORED_VWAP` | Anchored VWAP | SIGNAL | positive = above the anchored VWAP (trend intact, the line is support); negative = lost it (trend broken) | period 100 (10–2000), scale 2.0 (0.2–10.0) | bars, volume | READY |
| 53 | `OBV_TREND` | On-balance volume | SIGNAL | positive = volume flowing in (confirms a rise, or accumulation before it); negative = distribution; divergence from price = warning | period 20 (5–500) | bars, volume | READY |
| 54 | `CHAIKIN_AD` | Accumulation/distribution (Chaikin) | SIGNAL | positive = closes near the highs on volume (buying); negative = selling; zero cross = signal | fast 3 (1–50), slow 10 (2–200) | bars, volume | READY |
| 55 | `MONEY_FLOW_INDEX` | Money flow index | SIGNAL | MFI < 20 oversold (score > +60, buy); > 80 overbought (sell); a volume-weighted RSI | period 14 (2–200) | bars, volume | READY |
| 56 | `RELATIVE_VOLUME` | Relative volume (RVOL) | SIGNAL | a large \|score\| = unusual participation in the bar direction (confirms a breakout); 0 = ordinary volume, ignore | days 20 (3–200), threshold 2.0 (1.0–10.0) | bars, volume | READY |
| 57 | `VOLUME_PROFILE` | Volume profile (POC, value area) | SIGNAL | near 0 = at the point of control (range day, fade the value-area edges); ±100 = accepted outside the value area (trend toward the next volume node) | period 100 (20–2000), bins 24 (6–200), value_area 70.0 (50.0–95.0) | bars, volume | READY |
| 58 | `INITIAL_BALANCE` | Market profile initial balance | SIGNAL | ±100 = the initial balance has broken (trend day: trade the break); small \|score\| = inside it (range day: fade its edges) | session_start_min 225 (0–1439), ib_minutes 60 (5–240) | bars, intraday | READY |
| 59 | `VOLUME_DELTA` | Cumulative volume delta (bar estimate) | SIGNAL | positive = net buying; price up while the score falls = absorption (reversal risk); price down while it rises = hidden buying | period 20 (5–500) | bars, volume | READY |
| 60 | `ORDER_BOOK_IMBALANCE` | Order-book imbalance | SIGNAL | > +0.3 = buy pressure (short-term up); < −0.3 = sell pressure; a seconds-to-minutes signal, best for execution timing | full_at 0.5 (0.1–1.0) | bars, depth | NEEDS_DATA |

## Intraday & levels

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 61 | `OPENING_RANGE_BREAKOUT` | Opening range breakout (ORB) | SIGNAL | +100 = upside break of the opening range (long for the day); −100 = downside break; 0 = still inside | session_start_min 225 (0–1439), minutes 15 (1–240) | bars, intraday | READY |
| 62 | `CPR` | Central pivot range (CPR) | SIGNAL | narrow CPR (< ~0.25%) = trending day likely: trade the side price holds; wide CPR = range day (smaller score) | narrow_pct 0.25 (0.02–2.0), session_offset_min 0 (-720–720) | bars | READY |
| 63 | `FLOOR_PIVOTS` | Classic floor pivots | SIGNAL | positive = above the pivot (bullish bias), +100 at R1 or beyond; negative = below, −100 at S1 or beyond; R2/S2 breaks = trend day | session_offset_min 0 (-720–720) | bars | READY |
| 64 | `CAMARILLA` | Camarilla pivots | SIGNAL | ±100 = breakout beyond H4/L4 (go with it); between H3 and L3 = range (fade the edges) | session_offset_min 0 (-720–720) | bars | READY |
| 65 | `FIB_RETRACEMENT` | Fibonacci retracement | SIGNAL | +100 = a pullback holding the 38.2–61.8% zone in an uptrend (continuation buy); −100 = deeper than 78.6% (trend in doubt) | period 100 (10–2000) | bars | READY |
| 66 | `ASIAN_RANGE_BREAKOUT` | Asian range / London breakout | SIGNAL | +100 = London has broken the Asian high (long, stop mid-range); −100 = broken the low (short); 0 = inside | range_start_min 0 (0–1439), range_end_min 420 (1–1440) | bars, intraday | READY |
| 67 | `PREV_DAY_HIGH_LOW` | Previous day high / low | SIGNAL | ±100 = a break of the previous day range (trend); a failed break back inside points to the other side | session_offset_min 0 (-720–720) | bars | READY |
| 68 | `GAP_STRATEGY` | Gap fill / gap and go | SIGNAL | small gaps tend to fill (trade back to the previous close); large gaps on volume tend to run (trade in their direction) | small_pct 0.5 (0.05–5.0), session_offset_min 0 (-720–720) | bars | READY |
| 69 | `HEIKIN_ASHI` | Heikin-Ashi trend | SIGNAL | +100 = strong green candles without lower wicks (strong up); −100 = strong red; near 0 = small bodies, indecision | period 3 (1–20) | bars | READY |
| 70 | `MARKET_STRUCTURE` | Market structure (break of structure) | SIGNAL | +100 = bullish structure (higher highs; buy pullbacks); −100 = bearish (lower lows); the flip is a change of character | k 3 (1–20) | bars | READY |

## Institutional quant

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 71 | `TSMOM` | Time-series momentum | SIGNAL | +100 = the past year rose (long), −100 = fell (short); size each market by `weight`; rebalance monthly | lookback 252 (20–2000), vol_period 60 (10–500), target_vol_pct 40.0 (1.0–100.0), bars_per_year 252 (1–100000) | bars | READY |
| 72 | `XS_MOMENTUM` | Cross-sectional momentum | SIGNAL | +100 = the strongest of the universe (long); −100 = the weakest (short); the last month is skipped because it tends to reverse | lookback 252 (20–2000), skip 21 (0–250) | bars, universe | NEEDS_DATA |
| 73 | `FX_CARRY` | FX carry | SIGNAL | positive = the base currency pays more (long the pair and earn it); negative = short; crashes in risk-off, so gate it with #48 or #50 | vol_period 60 (10–500), full_at 0.5 (0.05–5.0), bars_per_year 252 (1–100000) | bars, rates | NEEDS_DATA |
| 74 | `FX_VALUE` | FX value (real exchange rate) | SIGNAL | +100 = the currency is cheap vs its own history (long over months); −100 = expensive (short); a slow, years-long signal | lookback 1260 (60–5000), zmax 2.0 (0.5–5.0) | bars, macro | NEEDS_DATA |
| 75 | `DUAL_MOMENTUM` | Dual momentum | SIGNAL | +100 = hold this asset; 0 = switch to the alternative; −100 = hold cash / bonds (risk-off) | lookback 252 (20–2000), cash_pct 4.0 (0.0–20.0), bars_per_year 252 (1–100000) | bars, second | NEEDS_DATA |
| 76 | `VOL_TARGET` | Volatility targeting | SIZING | volatility up = smaller position, down = larger; keeps risk steady and improves the Sharpe ratio of trend strategies | period 60 (10–500), target_vol_pct 10.0 (1.0–100.0), max_leverage 3.0 (0.1–20.0), bars_per_year 252 (1–100000) | bars | READY |
| 77 | `RISK_PARITY` | Risk parity (inverse volatility) | PORTFOLIO | the share of capital this instrument gets so that each one carries the same risk | period 60 (10–500), bars_per_year 252 (1–100000) | bars, universe | NEEDS_DATA |
| 78 | `CTA_MULTI_SPEED` | Multi-speed CTA trend | SIGNAL | positive = blended trend up (long), negative = down; the response cuts size when a trend is extremely stretched | price_vol 63 (10–500), norm 252 (50–2000) | bars | READY |
| 79 | `KELLY_SIZING` | Kelly / fractional Kelly sizing | SIZING | the growth-optimal exposure; full Kelly is too volatile in practice, so desks use a quarter to a half | period 100 (20–2000), fraction 0.5 (0.05–1.0), cap 5.0 (0.1–20.0) | bars | READY |
| 80 | `SEASONALITY` | Calendar seasonality (day of month) | SIGNAL | a bias, not an entry: positive = historically strong day (e.g. turn of the month), negative = weak; needs years of daily bars | min_samples 3 (2–100), scale 1.0 (0.1–10.0) | bars | READY |

## Relative value

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 81 | `PAIRS_DISTANCE` | Pairs trading (distance method) | SIGNAL | −100 = this leg rich vs its pair (short it, long the pair); +100 = cheap (the reverse); exit near 0, stop if \|z\| > 4 | period 250 (20–2000), zmax 2.0 (0.5–5.0) | bars, second | NEEDS_DATA |
| 82 | `COINTEGRATION_PAIRS` | Cointegration pairs (Engle–Granger) | SIGNAL | trade only while cointegrated: −100 = this leg rich (short it, long β of the pair), +100 = cheap; 0 = not cointegrated now | period 250 (50–2000), zmax 2.0 (0.5–5.0), adf_critical -3.34 (-6.0–-1.0) | bars, second | NEEDS_DATA |
| 83 | `KALMAN_PAIRS` | Kalman filter hedge-ratio pairs | SIGNAL | as cointegration pairs, but the hedge ratio adapts every bar, so fewer pairs break | delta 0.0001 (1e-07–0.1), zmax 2.0 (0.5–5.0), warmup 50 (10–1000) | bars, second | NEEDS_DATA |
| 84 | `TRIANGULAR_ARBITRAGE` | Triangular arbitrage (FX) | SIGNAL | a gap beyond spreads and costs: −100 = the cross is rich (sell it, buy the legs); +100 = cheap; at banks it lasts milliseconds | threshold_bp 2.0 (0.1–100.0) | bars, second, third | NEEDS_DATA |
| 85 | `COVERED_INTEREST_PARITY` | Covered interest parity (forward basis) | FILTER | near 0 = parity holds (normal funding); toward −100 = a wide basis: dollar funding stress, a risk-off warning | days 90 (1–730), threshold_bp 20.0 (1.0–500.0) | bars, second, rates | NEEDS_DATA |
| 86 | `CASH_FUTURES_BASIS` | Cash-futures arbitrage (index basis) | SIGNAL | −100 = futures rich (sell futures, buy cash: cash-and-carry); +100 = cheap (the reverse); converges by expiry | rate_pct 6.5 (0.0–30.0), dividend_pct 1.3 (0.0–10.0), days_to_expiry 20 (0–400), threshold_pct 0.3 (0.01–5.0) | bars, second | NEEDS_DATA |
| 87 | `CALENDAR_SPREAD` | Calendar spread / rollover | SIGNAL | +100 = next month unusually rich (buy near, sell next); −100 = unusually cheap (the reverse); near expiry watch rollover | period 60 (10–1000), zmax 2.0 (0.5–5.0) | bars, second | NEEDS_DATA |
| 88 | `FUNDING_RATE` | Crypto funding rate | SIGNAL | −100 = crowded longs paying a lot (contrarian sell, or earn it: long spot, short perpetual); +100 = crowded shorts | threshold_pct 0.05 (0.001–1.0) | bars, funding | NEEDS_DATA |
| 89 | `RELATIVE_STRENGTH` | Relative strength vs benchmark | SIGNAL | positive = outperforming the benchmark (a leader: buy pullbacks); negative = lagging (avoid or short) | period 60 (5–1000), scale_pct 10.0 (0.5–100.0) | bars, second | NEEDS_DATA |
| 90 | `INTERMARKET_LEAD_LAG` | Inter-market correlation and lead-lag | SIGNAL | positive = the leader moved first in a way that has pulled this market up (buy the laggard); 0 = the link is too weak now | period 60 (10–1000), min_corr 0.5 (0.1–0.95) | bars, second | NEEDS_DATA |

## Options & F&O

| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |
|---|---|---|---|---|---|---|---|
| 91 | `PUT_CALL_RATIO` | Put-call ratio (open interest) | SIGNAL | positive = put writers building support (bullish); negative = call writing (bearish); beyond the extremes the crowd is usually wrong | extreme_high 1.6 (1.1–5.0), extreme_low 0.5 (0.1–0.9) | bars, options | NEEDS_DATA |
| 92 | `OI_BUILDUP` | Open-interest build-up | SIGNAL | ±100 = new positions in that direction (strong); ±50 = positions closing (weaker moves) | — | bars, oi | NEEDS_DATA |
| 93 | `MAX_PAIN` | Max pain | SIGNAL | a weak drift toward max pain into expiry: positive = below it (pull up), negative = above; not an entry on its own | window_days 3 (0–30), full_pct 1.0 (0.1–10.0) | bars, options | NEEDS_DATA |
| 94 | `OI_SUPPORT_RESISTANCE` | Option-chain support and resistance | SIGNAL | ±100 = the writers' level has broken (trend); inside = the expected range (fade the edges) | — | bars, options | NEEDS_DATA |
| 95 | `SHORT_STRADDLE` | Short straddle / strangle | STRUCTURE | positive = implied volatility above realised (selling premium pays on average); always hedge or stop: the loss is unlimited | hv_period 20 (5–252) | bars, options | NEEDS_DATA |
| 96 | `IRON_CONDOR` | Iron condor | STRUCTURE | best with IV above realised in a range (no strong trend); exit at half the credit or when price nears a short strike | short_pct 2.0 (0.2–20.0), wing_pct 1.0 (0.1–20.0), hv_period 20 (5–252) | bars, options | NEEDS_DATA |
| 97 | `VERTICAL_SPREAD` | Vertical spread (bull call / bear put) | STRUCTURE | expresses a directional signal (#1–30) with defined risk: ≥ +100 = at least 2:1 reward to risk; the bear put mirrors it | width_pct 1.0 (0.1–20.0) | bars, options | NEEDS_DATA |
| 98 | `DELTA_NEUTRAL` | Delta-neutral / gamma scalping | STRUCTURE | positive = realised volatility above implied (own options and re-hedge); negative = the reverse (sell options and hedge) | hv_period 20 (5–252) | bars, options | NEEDS_DATA |
| 99 | `IV_RANK` | IV rank and IV percentile | FILTER | positive (rank > 50) = options expensive (sell premium, #95–96); negative (< 20 → −60) = cheap (buy options, #97–98) | period 252 (20–2000) | bars, options | NEEDS_DATA |
| 100 | `SKEW_RISK_REVERSAL` | Skew / 25-delta risk reversal | SIGNAL | strongly negative = paying up for downside protection (bearish positioning); a move back toward 0 = fear easing | full_at 2.0 (0.1–20.0) | bars, options | NEEDS_DATA |

