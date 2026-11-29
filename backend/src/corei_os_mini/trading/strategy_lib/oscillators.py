"""Strategy library · momentum oscillators (24–27, 29, 30): Stochastic RSI, Williams %R, CCI, rate of change, Awesome
oscillator, True Strength Index.

Why it exists: the bounded and unbounded oscillators beyond the core RSI, Stochastic and momentum t-stat (21–23, 28).
Purpose: one registered function per formula, scored −100…+100. Must never: look at a later bar.
Dependencies: strategy_lib.series. Consumers: the strategy_lib registry. Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

from . import strategy
from .series import atr, cols, ema, highest, lowest, rsi, score_rows, sma


@strategy(no=24, code='STOCH_RSI', label='Stochastic RSI', family='Oscillator', role='SIGNAL', markets='Crypto FX',
          params={'rsi_period': (14, 2, 200), 'period': (14, 2, 200)},
          equation='StochRSI = (RSI − min RSIₙ) ÷ (max RSIₙ − min RSIₙ); score = −2·(100·StochRSI − 50)',
          range='StochRSI 0…1 → score −100…+100', reading='StochRSI < 0.2 oversold (score > +60, buy); > 0.8 overbought (sell); fast, use with a trend filter')
def stoch_rsi(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r, n = rsi(c, p['rsi_period']), p['period']

    def f(i):
        w = r[max(0, i - n + 1): i + 1]
        if len(w) < n or any(x is None for x in w):
            return None
        lo, hi = min(w), max(w)
        k = 0.5 if hi == lo else (r[i] - lo) / (hi - lo)
        return -2 * (100 * k - 50), {'stoch_rsi': k, 'rsi': r[i]}
    return score_rows(len(c), f)


@strategy(no=25, code='WILLIAMS_R', label='Williams %R', family='Oscillator', role='SIGNAL', markets='FX Idx Eq',
          params={'period': (14, 2, 200)},
          equation='%R = −100·(HHₙ − C) ÷ (HHₙ − LLₙ); score = −2·(%R + 50)',
          range='%R −100…0 → score −100…+100', reading='%R −100…−80 oversold (score ≥ +60, buy); −20…0 overbought (sell)')
def williams_r(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    n = p['period']

    def f(i):
        hh, ll = highest(h, n, i), lowest(lo, n, i)
        if hh is None:
            return None
        wr = -50.0 if hh == ll else -100 * (hh - c[i]) / (hh - ll)
        return -2 * (wr + 50), {'williams_r': wr}
    return score_rows(len(c), f)


@strategy(no=26, code='CCI', label='Commodity Channel Index', family='Oscillator', role='SIGNAL', markets='Cmd FX Idx',
          params={'period': (20, 2, 300)},
          equation='TP = (H+L+C)/3; CCI = (TP − SMAₙ(TP)) ÷ (0.015 × mean absolute deviation); score = CCI ÷ 2',
          range='CCI unbounded (≈70% within ±100) → score −100…+100', reading='CCI > +100 = strong up (score > +50, trend entry); < −100 = strong down; ±200 = extreme')
def cci(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    n = p['period']
    tp = [(h[i] + lo[i] + c[i]) / 3 for i in range(len(c))]
    m = sma(tp, n)

    def f(i):
        if m[i] is None:
            return None
        md = sum(abs(x - m[i]) for x in tp[i - n + 1: i + 1]) / n
        v = 0.0 if md == 0 else (tp[i] - m[i]) / (0.015 * md)
        return v / 2, {'cci': v}
    return score_rows(len(c), f)


@strategy(no=27, code='RATE_OF_CHANGE', label='Rate of change / momentum', family='Oscillator', role='SIGNAL', markets='FX Idx Eq F&O Cmd Crypto',
          params={'period': (12, 1, 500), 'scale_pct': (5.0, 0.01, 100.0)},
          equation='ROC = 100·(C − C₋ₙ) ÷ C₋ₙ; score = 100·ROC ÷ scale_pct',
          range='ROC unbounded % → score −100…+100', reading='> 0 rising (long bias), < 0 falling; a zero cross is the signal; ±100 = a move of scale_pct %')
def roc(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n = p['period']
    return score_rows(len(c), lambda i: None if i < n or not c[i - n] else
                      (100 * (100 * (c[i] - c[i - n]) / c[i - n]) / p['scale_pct'], {'roc_pct': 100 * (c[i] - c[i - n]) / c[i - n]}))


@strategy(no=29, code='AWESOME_OSCILLATOR', label='Awesome oscillator', family='Oscillator', role='SIGNAL', markets='FX Crypto',
          params={'fast': (5, 2, 100), 'slow': (34, 3, 400), 'scale': (1.0, 0.1, 10.0)},
          equation='AO = SMA5(median) − SMA34(median), median = (H+L)/2; score = 100·AO ÷ (scale·ATR14)',
          range='−100…+100', reading='above 0 = bullish, below = bearish; the zero cross marks the trend change')
def awesome(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    med = [(h[i] + lo[i]) / 2 for i in range(len(c))]
    f, s, a = sma(med, p['fast']), sma(med, p['slow']), atr(h, lo, c, 14)
    return score_rows(len(c), lambda i: None if s[i] is None or not a[i] else
                      (100 * (f[i] - s[i]) / (p['scale'] * a[i]), {'ao': f[i] - s[i]}))


@strategy(no=30, code='TSI', label='True Strength Index', family='Oscillator', role='SIGNAL', markets='FX Idx',
          params={'long': (25, 2, 200), 'short': (13, 1, 100), 'signal': (7, 1, 50), 'scale': (50.0, 5.0, 100.0)},
          equation='TSI = 100·EMA13(EMA25(ΔC)) ÷ EMA13(EMA25(|ΔC|)); signal = EMA7(TSI); score = 100·TSI ÷ scale',
          range='TSI −100…+100 (rarely beyond ±50) → score −100…+100', reading='> 0 bullish, < 0 bearish; TSI crossing its signal line = entry; ±25 = stretched')
def tsi(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    d = [0.0] + [c[i] - c[i - 1] for i in range(1, len(c))]
    num = ema(ema(d, p['long']), p['short'])
    den = ema(ema([abs(x) for x in d], p['long']), p['short'])
    t = [None if a is None or not b else 100 * a / b for a, b in zip(num, den)]
    sig = ema(t, p['signal'])
    return score_rows(len(c), lambda i: None if t[i] is None else (100 * t[i] / p['scale'], {'tsi': t[i], 'signal_line': sig[i]}))
