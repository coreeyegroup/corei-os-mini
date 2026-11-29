"""Strategy library · options and F&O (91–100): put-call ratio, open-interest build-up, max pain, option-chain support and
resistance, short straddle, iron condor, vertical spread, delta-neutral / gamma scalping, IV rank, skew (risk reversal).

Why it exists: option data shows where large writers stand and how much movement is priced in; the Indian market reads it
daily from the NSE option chain. Purpose: SIGNALs and FILTERs read the option chain of each bar from the context:
ctx['options'][i] = {'spot', 'atm_iv' (% a year), 'days' (to expiry), 'strikes': [{'k', 'call_oi', 'put_oi', 'call_iv',
'put_iv', 'call_price', 'put_price', 'call_delta', 'put_delta'}]}; ctx['oi'][i] = futures open interest. STRUCTUREs
price the structure from the chain and score how favourable conditions are for it. Must never: look at a later bar,
place an order, or score without a chain (None).
Dependencies: strategy_lib.series. Consumers: the strategy_lib registry. Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

import math

from . import strategy
from .series import align, atr, cols, logret, score_rows, sd

OPT = ('bars', 'options')


def _chain(ctx, n):
    return align(ctx.get('options'), n)


def _strikes(x):
    return sorted(x.get('strikes') or [], key=lambda s: float(s['k'])) if x else []


def _atm(x):
    ks, s = _strikes(x), float(x.get('spot') or 0)
    return min(ks, key=lambda r: abs(float(r['k']) - s)) if ks and s else None


def _near(ks, target):
    return min(ks, key=lambda r: abs(float(r['k']) - target)) if ks else None


def _hv(c, i, n=20, per=252):
    r = logret(c)
    w = r[i - n + 1: i + 1] if i >= n else None
    if not w or any(x is None for x in w):
        return None
    s = sd(w)
    return None if not s else 100 * s * math.sqrt(per)


@strategy(no=91, code='PUT_CALL_RATIO', label='Put-call ratio (open interest)', family='Options & F&O', role='SIGNAL', markets='F&O Idx',
          params={'extreme_high': (1.6, 1.1, 5.0), 'extreme_low': (0.5, 0.1, 0.9)}, data=OPT,
          equation='PCR = Σ put OI ÷ Σ call OI over the chain; score = 100·(PCR − 1) ÷ 0.3 (put writing = support), '
                   'reversed and halved beyond the extremes (over-hedged or complacent: contrarian)',
          range='PCR ≈ 0.6…1.5 → score −100…+100', reading='positive = put writers building support (bullish); negative = call writing (bearish); beyond the extremes the crowd is usually wrong')
def pcr(bars, p, ctx):
    ch = _chain(ctx, len(bars))

    def f(i):
        ks = _strikes(ch[i])
        co, po = sum(float(k.get('call_oi') or 0) for k in ks), sum(float(k.get('put_oi') or 0) for k in ks)
        if not co:
            return None
        x = po / co
        s = 100 * (x - 1) / 0.3
        if x >= p['extreme_high'] or x <= p['extreme_low']:
            s = -0.5 * s
        return s, {'pcr': x}
    return score_rows(len(bars), f)


@strategy(no=92, code='OI_BUILDUP', label='Open-interest build-up', family='Options & F&O', role='SIGNAL', markets='F&O Idx Crypto',
          params={}, data=('bars', 'oi'),
          equation='compare the change of price and of futures open interest from the previous bar: price↑ OI↑ long build-up (+100); price↓ OI↑ short '
                   'build-up (−100); price↑ OI↓ short covering (+50); price↓ OI↓ long unwinding (−50)',
          range='−100, −50, 0, +50, +100', reading='±100 = new positions in that direction (strong); ±50 = positions closing (weaker moves)')
def oi_buildup(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    oi = [None if x is None else float(x) for x in align(ctx.get('oi'), len(c))]

    def f(i):
        if i == 0 or oi[i] is None or oi[i - 1] is None:
            return None
        dp, do = c[i] - c[i - 1], oi[i] - oi[i - 1]
        s = (100 if do > 0 else 50) if dp > 0 else (-100 if do > 0 else -50) if dp < 0 else 0
        return s, {'oi': oi[i], 'oi_change_pct': 100 * do / oi[i - 1] if oi[i - 1] else 0.0}
    return score_rows(len(c), f)


@strategy(no=93, code='MAX_PAIN', label='Max pain', family='Options & F&O', role='SIGNAL', markets='F&O Idx',
          params={'window_days': (3, 0, 30), 'full_pct': (1.0, 0.1, 10.0)}, data=OPT, price_lines=('max_pain',),
          equation='max pain = strike K minimising Σ call OIₖ·max(K − k, 0) + put OIₖ·max(k − K, 0) over all strikes k; '
                   'score = 100·(max pain − spot) ÷ (full % of spot) within window_days of expiry, else 0',
          range='−100…+100', reading='a weak drift toward max pain into expiry: positive = below it (pull up), negative = above; not an entry on its own')
def max_pain(bars, p, ctx):
    ch = _chain(ctx, len(bars))

    def f(i):
        x, ks = ch[i], _strikes(ch[i])
        if not ks or not x.get('spot'):
            return None
        pain = lambda K: sum(float(k.get('call_oi') or 0) * max(K - float(k['k']), 0) + float(k.get('put_oi') or 0) * max(float(k['k']) - K, 0) for k in ks)  # noqa: E731
        mp, s = float(min(ks, key=lambda k: pain(float(k['k'])))['k']), float(x['spot'])
        near = x.get('days') is not None and float(x['days']) <= p['window_days']
        return (100 * (mp - s) / (p['full_pct'] / 100 * s) if near else 0.0), {'max_pain': mp}
    return score_rows(len(bars), f)


@strategy(no=94, code='OI_SUPPORT_RESISTANCE', label='Option-chain support and resistance', family='Options & F&O', role='SIGNAL', markets='F&O Idx',
          params={}, data=OPT, price_lines=('support', 'resistance'),
          equation='resistance = strike with the most call OI; support = strike with the most put OI; above resistance +100, below support −100, '
                   'between: −200·(position − 0.5) (fade toward the middle)',
          range='−100…+100', reading='±100 = the writers\' level has broken (trend); inside = the expected range (fade the edges)')
def oi_levels(bars, p, ctx):
    ch = _chain(ctx, len(bars))

    def f(i):
        x, ks = ch[i], _strikes(ch[i])
        if not ks or not x.get('spot'):
            return None
        r = float(max(ks, key=lambda k: float(k.get('call_oi') or 0))['k'])
        s = float(max(ks, key=lambda k: float(k.get('put_oi') or 0))['k'])
        sp = float(x['spot'])
        if sp > max(r, s):
            sc = 100
        elif sp < min(r, s):
            sc = -100
        else:
            sc = 0.0 if r == s else -200 * ((sp - min(r, s)) / abs(r - s) - 0.5)
        return sc, {'support': s, 'resistance': r}
    return score_rows(len(bars), f)


@strategy(no=95, code='SHORT_STRADDLE', label='Short straddle / strangle', family='Options & F&O', role='STRUCTURE', markets='F&O Idx',
          params={'hv_period': (20, 5, 252)}, data=OPT, price_lines=('breakeven_up', 'breakeven_down'),
          equation='sell the at-the-money call and put; premium = call + put; breakevens = strike ± premium; favourability = 100·(IV ÷ HV − 1) ÷ 0.5',
          range='favourability −100…+100', reading='positive = implied volatility above realised (selling premium pays on average); always hedge or stop: the loss is unlimited')
def straddle(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    ch = _chain(ctx, len(c))

    def f(i):
        a, hv = _atm(ch[i]), _hv(c, i, int(p['hv_period']))
        if not a or not hv or not ch[i].get('atm_iv'):
            return None
        prem, k = float(a.get('call_price') or 0) + float(a.get('put_price') or 0), float(a['k'])
        return 100 * (float(ch[i]['atm_iv']) / hv - 1) / 0.5, {'strike': k, 'premium': prem, 'breakeven_up': k + prem, 'breakeven_down': k - prem}
    return score_rows(len(c), f)


@strategy(no=96, code='IRON_CONDOR', label='Iron condor', family='Options & F&O', role='STRUCTURE', markets='F&O Idx',
          params={'short_pct': (2.0, 0.2, 20.0), 'wing_pct': (1.0, 0.1, 20.0), 'hv_period': (20, 5, 252)}, data=OPT,
          price_lines=('short_call', 'short_put'),
          equation='sell the call and put about short_pct % from spot, buy the wings wing_pct % further; credit = shorts − longs; max loss = wing width − credit; '
                   'favourability = 100·(IV ÷ HV − 1) ÷ 0.5, halved when the last 14 bars moved more than 2·ATR14 (trending)',
          range='favourability −100…+100', reading='best with IV above realised in a range (no strong trend); exit at half the credit or when price nears a short strike')
def iron_condor(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    ch, a14 = _chain(ctx, len(c)), atr(h, lo, c, 14)

    def f(i):
        x, ks = ch[i], _strikes(ch[i])
        hv = _hv(c, i, int(p['hv_period']))
        if not ks or not x.get('spot') or not x.get('atm_iv') or not hv:
            return None
        s = float(x['spot'])
        sc, sp = _near(ks, s * (1 + p['short_pct'] / 100)), _near(ks, s * (1 - p['short_pct'] / 100))
        lc, lp = _near(ks, s * (1 + (p['short_pct'] + p['wing_pct']) / 100)), _near(ks, s * (1 - (p['short_pct'] + p['wing_pct']) / 100))
        credit = sum(float(r.get(k) or 0) for r, k in ((sc, 'call_price'), (sp, 'put_price'))) - sum(float(r.get(k) or 0) for r, k in ((lc, 'call_price'), (lp, 'put_price')))
        width = max(float(lc['k']) - float(sc['k']), float(sp['k']) - float(lp['k']))
        trending = a14[i] is not None and i > 28 and abs(c[i] - c[i - 14]) > 2 * a14[i]
        fav = 100 * (float(x['atm_iv']) / hv - 1) / 0.5 * (0.5 if trending else 1)
        return fav, {'short_call': float(sc['k']), 'short_put': float(sp['k']), 'credit': credit, 'max_loss': width - credit}
    return score_rows(len(c), f)


@strategy(no=97, code='VERTICAL_SPREAD', label='Vertical spread (bull call / bear put)', family='Options & F&O', role='STRUCTURE', markets='F&O Idx Eq',
          params={'width_pct': (1.0, 0.1, 20.0)}, data=OPT,
          equation='bull call: buy the ATM call, sell the call width % higher; debit = long − short; max gain = width − debit; reward/risk = max gain ÷ debit; '
                   'favourability = 100·(reward/risk − 1)',
          range='−100…+100', reading='expresses a directional signal (#1–30) with defined risk: ≥ +100 = at least 2:1 reward to risk; the bear put mirrors it')
def vertical(bars, p, ctx):
    ch = _chain(ctx, len(bars))

    def f(i):
        x, ks = ch[i], _strikes(ch[i])
        a = _atm(x)
        if not a or not ks:
            return None
        hi = _near(ks, float(x['spot']) * (1 + p['width_pct'] / 100))
        debit = float(a.get('call_price') or 0) - float(hi.get('call_price') or 0)
        gain = float(hi['k']) - float(a['k']) - debit
        if debit <= 0:
            return None
        return 100 * (gain / debit - 1), {'debit': debit, 'max_gain': gain, 'reward_risk': gain / debit}
    return score_rows(len(bars), f)


@strategy(no=98, code='DELTA_NEUTRAL', label='Delta-neutral / gamma scalping', family='Options & F&O', role='STRUCTURE', markets='F&O Idx',
          params={'hv_period': (20, 5, 252)}, data=OPT,
          equation='long ATM straddle: net Δ = call Δ + put Δ, hedge = −net Δ in futures; P&L ≈ ½Γ(ΔS)² − Θ·Δt: long gamma wins when realised > implied; '
                   'favourability = 100·(HV ÷ IV − 1) ÷ 0.5',
          range='−100…+100', reading='positive = realised volatility above implied (own options and re-hedge); negative = the reverse (sell options and hedge)')
def delta_neutral(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    ch = _chain(ctx, len(c))

    def f(i):
        a, hv = _atm(ch[i]), _hv(c, i, int(p['hv_period']))
        if not a or not hv or not ch[i].get('atm_iv'):
            return None
        nd = float(a.get('call_delta') or 0) + float(a.get('put_delta') or 0)
        return 100 * (hv / float(ch[i]['atm_iv']) - 1) / 0.5, {'net_delta': nd, 'hedge': -nd, 'hv': hv, 'iv': float(ch[i]['atm_iv'])}
    return score_rows(len(c), f)


@strategy(no=99, code='IV_RANK', label='IV rank and IV percentile', family='Options & F&O', role='FILTER', markets='F&O Idx FX',
          params={'period': (252, 20, 2000)}, data=OPT,
          equation='IV rank = (IV − min IV) ÷ (max IV − min IV) × 100 and IV percentile = % of days with IV below today, over the last n bars; score = 2·(IV rank − 50)',
          range='0…100 → score −100…+100', reading='positive (rank > 50) = options expensive (sell premium, #95–96); negative (< 20 → −60) = cheap (buy options, #97–98)')
def iv_rank(bars, p, ctx):
    ch = _chain(ctx, len(bars))
    iv = [None if not x or x.get('atm_iv') is None else float(x['atm_iv']) for x in ch]
    n = int(p['period'])

    def f(i):
        w = [x for x in iv[max(0, i - n + 1): i + 1] if x is not None]
        if iv[i] is None or len(w) < min(n, 20):
            return None
        lo, hi = min(w), max(w)
        rank = 50.0 if hi == lo else 100 * (iv[i] - lo) / (hi - lo)
        return 2 * (rank - 50), {'iv': iv[i], 'iv_rank': rank, 'iv_percentile': 100 * sum(1 for x in w if x < iv[i]) / len(w)}
    return score_rows(len(bars), f)


@strategy(no=100, code='SKEW_RISK_REVERSAL', label='Skew / 25-delta risk reversal', family='Options & F&O', role='SIGNAL', markets='FX Idx F&O',
          params={'full_at': (2.0, 0.1, 20.0)}, data=OPT,
          equation='25-delta risk reversal = IV of the call with Δ ≈ +0.25 − IV of the put with Δ ≈ −0.25 (vol points); score = 100·RR ÷ full_at',
          range='RR around 0 → score −100…+100', reading='strongly negative = paying up for downside protection (bearish positioning); a move back toward 0 = fear easing')
def skew(bars, p, ctx):
    ch = _chain(ctx, len(bars))

    def f(i):
        ks = _strikes(ch[i])
        cs = [k for k in ks if k.get('call_delta') is not None and k.get('call_iv') is not None]
        ps = [k for k in ks if k.get('put_delta') is not None and k.get('put_iv') is not None]
        if not cs or not ps:
            return None
        cc = min(cs, key=lambda k: abs(float(k['call_delta']) - 0.25))
        pp = min(ps, key=lambda k: abs(float(k['put_delta']) + 0.25))
        rr = float(cc['call_iv']) - float(pp['put_iv'])
        return 100 * rr / p['full_at'], {'rr25': rr}
    return score_rows(len(bars), f)
