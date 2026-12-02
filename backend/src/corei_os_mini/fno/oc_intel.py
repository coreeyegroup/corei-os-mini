"""Option chain intelligence (release 0.88.0): what the options market says about an underlying, how reliable each part is,
and how often each part has been right here before.

Why it exists: chains are read everywhere, but the conclusions drawn from them (PCR, max pain, OI walls, build-ups) are
usually shown as facts with no data quality and no track record — Sensibull's own tutorial says PCR, max pain and IV
percentile have little predictive power. COREI computes the same and more, labels each with its data quality, and measures
each against this underlying's own stored snapshots before anyone leans on it.
Layers (all deterministic from one chain, the previous read of the same chain, the dated contract spec, NSE participant OI
and stored history):
  L1 truth        priced sides, broker IV missing, broker vs COREI IV disagreement, quotes without bid/ask → quality 0…100
  L2 positioning  PCR (OI, volume, near the money), max pain, call/put OI walls, build-up per strike (long / short build-up,
                  short covering, long unwinding from price % × OI %), unusual volume
  L3 volatility   ATM IV (COREI, else broker), IV rank / percentile from history, 25-delta risk reversal, straddle,
                  break-even and 1-sigma expected moves, realised volatility from history
  L4 gamma map    gamma exposure per strike (₹ per 1% move) under a stated sign convention — NAIVE (hedgers long calls, short
                  puts) or PARTICIPANTS (the sign of FII + Pro net index options from NSE participant OI); total, regime
                  (DAMPENING / AMPLIFYING), the gamma flip found by re-pricing over nearby spots, gamma walls, pin strike
  L6 participants FII / Pro / Client / DII net index futures and options (end of day)
  L7 synthesis    components −100…+100 (positioning, room between walls, build-up, participants, skew), their mean as the
                  OC score, agreement and confidence, a regime label, levels for charts and strategies, and report cards
Must never: present an estimate as observed (the gamma map says which convention it uses; dealers' books are not public);
use a snapshot taken after the one analysed; carry money in float (levels are strikes as given; exposures are analytics).
Dependencies: fno.option_math. Consumers: fno.chain (stored with each snapshot), oc_api, desk flow, execution_intel (oc
group), the chart's option levels.
Architectural position: Stage 2 (intelligence) for Indian derivatives.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from . import option_math as om

NEAR = 6                 # strikes either side of the money that count as "near"
OI_MOVE, PX_MOVE = 2.0, 1.0   # % changes that make a build-up label (below: no label)


def _f(v) -> float:
    try:
        x = float(v)
        return x if x == x else 0.0
    except (TypeError, ValueError):
        return 0.0


def _oi(s) -> float:
    return _f((s or {}).get('oi'))


def _iv(s) -> float | None:
    if not s:
        return None
    c = (s.get('corei') or {}).get('iv')
    return c if c is not None else (s.get('broker') or {}).get('iv')


def _px(s) -> float:
    if not s:
        return 0.0
    b, a = _f(s.get('bid')), _f(s.get('ask'))
    return (a + b) / 2 if a >= b > 0 else _f(s.get('ltp'))


def _clamp(x: float) -> float:
    return max(-100.0, min(100.0, x))


def max_pain(rows: list[dict]) -> float | None:
    best = None
    for c in rows:
        k = c['strike']
        pain = sum(_oi(x['ce']) * max(0.0, k - x['strike']) + _oi(x['pe']) * max(0.0, x['strike'] - k) for x in rows)
        if best is None or pain < best[0]:
            best = (pain, k)
    return best[1] if best else None


def buildup(price_pct: float | None, oi_pct: float | None) -> str | None:
    if price_pct is None or oi_pct is None or abs(oi_pct) < OI_MOVE or abs(price_pct) < PX_MOVE:
        return None
    return {(True, True): 'LONG_BUILDUP', (False, True): 'SHORT_BUILDUP', (True, False): 'SHORT_COVERING', (False, False): 'LONG_UNWINDING'}[(price_pct > 0, oi_pct > 0)]


def _pct(now: float, before: float) -> float | None:
    return None if not before else 100.0 * (now - before) / before


def _signs(participants: list[dict]) -> tuple[str, int, int]:
    """Gamma sign convention: NAIVE (+calls, −puts) or from FII + Pro net index options (long → +1, short → −1)."""
    pro = [p for p in participants or [] if p['participant'] in ('FII', 'PRO')]
    if not pro:
        return 'NAIVE', 1, -1
    call = sum(p['opt_index_call_long'] - p['opt_index_call_short'] for p in pro)
    put = sum(p['opt_index_put_long'] - p['opt_index_put_short'] for p in pro)
    return 'PARTICIPANTS', (1 if call >= 0 else -1), (1 if put >= 0 else -1)


def _gex_at(rows, spot_now: float, f_ratio: float, t: float, lot: float, sc: int, sp: int) -> float:
    tot = 0.0
    f = spot_now * f_ratio
    for x in rows:
        for k, sg in (('ce', sc), ('pe', sp)):
            s, iv = x[k], _iv(x[k])
            if s and iv:
                g = om.greeks(k.upper(), f, x['strike'], t, iv / 100.0)['gamma'] or 0.0
                tot += sg * g * _oi(s) * lot * spot_now * spot_now * 0.01
    return tot


def analyse(rows: list[dict], spot: float | None, meta: dict, expiry: date, now: datetime, *, prev_rows: list[dict] | None = None,
            spec: dict | None = None, participants: list[dict] | None = None, history: list[dict] | None = None) -> dict:
    spec, meta = spec or {}, meta or {}
    f = meta.get('forward') or spot or 0.0
    s0 = spot or f
    t = meta.get('t_years') or om.year_fraction(now, expiry)
    lot = _f(spec.get('lot_size')) or 1.0
    if not rows or not s0:
        return {'metrics': {}, 'components': [], 'score': None, 'quality': {'score': 0, 'notes': ['No priced chain.']}, 'levels': {}, 'regime': 'NO DATA'}
    strikes = [x['strike'] for x in rows]
    ai = min(range(len(rows)), key=lambda i: abs(strikes[i] - f))
    atm = rows[ai]
    near = rows[max(0, ai - NEAR): ai + NEAR + 1]
    # L1 truth
    sides = [x[k] for x in rows for k in ('ce', 'pe') if x[k]]
    priced = sum(1 for s in sides if _px(s) > 0)
    quoted = sum(1 for s in sides if _f(s.get('bid')) > 0 and _f(s.get('ask')) > 0)
    missing = sum(1 for s in sides if (s.get('broker') or {}).get('iv') is None)
    diverge = sum(1 for s in sides if s.get('diverge'))
    q = round(100 * (0.5 * priced / len(sides) + 0.3 * quoted / len(sides) + 0.2 * (1 - diverge / max(1, priced)))) if sides else 0
    qnotes = [n for n in (f'{len(sides) - priced} option(s) without a price' if priced < len(sides) else '',
                          f'{len(sides) - quoted} without both bid and ask' if quoted < len(sides) else '',
                          f'broker IV missing on {missing}' if missing else '',
                          f'broker and COREI IV differ by more than 2 points on {diverge}' if diverge else '') if n]
    # L2 positioning
    ce_oi, pe_oi = sum(_oi(x['ce']) for x in rows), sum(_oi(x['pe']) for x in rows)
    ce_v, pe_v = sum(_f((x['ce'] or {}).get('volume')) for x in rows), sum(_f((x['pe'] or {}).get('volume')) for x in rows)
    nce, npe = sum(_oi(x['ce']) for x in near), sum(_oi(x['pe']) for x in near)
    up = [x for x in rows if x['strike'] >= atm['strike']] or rows
    dn = [x for x in rows if x['strike'] <= atm['strike']] or rows
    call_wall = max(up, key=lambda x: _oi(x['ce']))['strike'] if ce_oi else None
    put_wall = max(dn, key=lambda x: _oi(x['pe']))['strike'] if pe_oi else None
    prev = {x['strike']: x for x in prev_rows or []}
    builds, bw = [], {'bull': 0.0, 'bear': 0.0}
    for x in rows:
        for k in ('ce', 'pe'):
            s = x[k]
            if not s:
                continue
            p = (prev.get(x['strike']) or {}).get(k) or {}
            oi_b = _oi(p) if p else _f(s.get('prev_oi'))
            px_b = _px(p) if p else _f(s.get('close'))
            tag = buildup(_pct(_px(s), px_b), _pct(_oi(s), oi_b))
            s['buildup'] = tag
            if tag:
                d = abs(_oi(s) - oi_b)
                builds.append({'strike': x['strike'], 'side': k.upper(), 'tag': tag, 'oi_change': _oi(s) - oi_b})
                if x in near:
                    bull = (k == 'ce' and tag in ('SHORT_COVERING', 'LONG_BUILDUP')) or (k == 'pe' and tag in ('SHORT_BUILDUP', 'LONG_UNWINDING'))
                    weight = d if tag.startswith('SHORT') else d / 2
                    bw['bull' if bull else 'bear'] += weight
    vols = sorted(_f((x[k] or {}).get('volume')) for x in rows for k in ('ce', 'pe') if x[k])
    med = vols[len(vols) // 2] if vols else 0.0
    unusual = sorted(({'strike': x['strike'], 'side': k.upper(), 'volume': _f(x[k].get('volume')), 'oi': _oi(x[k]),
                       'ratio': round(_f(x[k].get('volume')) / max(1.0, _oi(x[k])), 2)} for x in rows for k in ('ce', 'pe')
                      if x[k] and _f(x[k].get('volume')) >= max(1.0, 3 * med) and _f(x[k].get('volume')) > 1.5 * _oi(x[k])), key=lambda u: -u['volume'])[:6]
    # L3 volatility
    ivs = [v for v in (_iv(atm['ce']), _iv(atm['pe'])) if v]
    atm_iv = round(sum(ivs) / len(ivs), 2) if ivs else None
    straddle = _px(atm['ce']) + _px(atm['pe']) if atm['ce'] and atm['pe'] else None
    move_1sd = f * (atm_iv / 100.0) * math.sqrt(t) if atm_iv else None
    def by_delta(k, target):
        cand = [(abs((x[k].get('corei') or {}).get('delta', 9) - target), _iv(x[k])) for x in rows if x[k] and (x[k].get('corei') or {}).get('delta') is not None and _iv(x[k])]
        return min(cand)[1] if cand else None
    c25, p25 = by_delta('ce', 0.25), by_delta('pe', -0.25)
    rr = round(c25 - p25, 2) if c25 is not None and p25 is not None else None
    past = [h for h in history or [] if (h.get('metrics') or {}).get('atm_iv') is not None and h['taken_at'] < now and h['taken_at'] >= now - timedelta(days=365)]
    days_iv = {}
    for h in past:
        days_iv[h['taken_at'].date()] = float(h['metrics']['atm_iv'])
    ivr = ivp = None
    if atm_iv is not None and len(days_iv) >= 20:
        vals = list(days_iv.values())
        lo, hi = min(vals), max(vals)
        ivr = round(100 * (atm_iv - lo) / (hi - lo), 1) if hi > lo else None
        ivp = round(100 * sum(1 for v in vals if v < atm_iv) / len(vals), 1)
    daily_spot = {}
    for h in history or []:
        if h.get('spot') is not None and h['taken_at'] < now:
            daily_spot[h['taken_at'].date()] = float(h['spot'])
    rv = None
    sp = [daily_spot[d] for d in sorted(daily_spot)][-21:]
    if len(sp) >= 10:
        rets = [math.log(b / a) for a, b in zip(sp, sp[1:]) if a > 0 and b > 0]
        m = sum(rets) / len(rets)
        rv = round(100 * math.sqrt(sum((x - m) ** 2 for x in rets) / max(1, len(rets) - 1)) * math.sqrt(252), 2)
    # L4 gamma map
    conv, sc, sp_ = _signs(participants or [])
    gex_rows = []
    for x in rows:
        out = {'strike': x['strike']}
        for k, sg in (('ce', sc), ('pe', sp_)):
            s = x[k]
            g = (s or {}).get('corei', {}).get('gamma') if s else None
            out[k] = round(sg * g * _oi(s) * lot * s0 * s0 * 0.01, 0) if g else 0.0
        out['net'] = out['ce'] + out['pe']
        gex_rows.append(out)
    total = sum(g['net'] for g in gex_rows)
    ratio = f / s0 if s0 else 1.0
    flip = None
    grid = [s0 * (1 + d / 400.0) for d in range(-24, 25)]
    vals = [(s, _gex_at(rows, s, ratio, t, lot, sc, sp_)) for s in grid]
    for (a, va), (b, vb) in zip(vals, vals[1:]):
        if va == 0 or (va > 0) != (vb > 0):
            z = a if va == vb else a + (b - a) * (0 - va) / (vb - va)
            if flip is None or abs(z - s0) < abs(flip - s0):
                flip = z
    gwall_c = max(gex_rows, key=lambda g: g['ce'])['strike'] if any(g['ce'] for g in gex_rows) else None
    gwall_p = min(gex_rows, key=lambda g: g['pe'])['strike'] if any(g['pe'] for g in gex_rows) else None
    days = (expiry - now.date()).days
    pin = None
    if days <= 1:
        close = [x for x in rows if abs(x['strike'] - s0) <= 0.01 * s0]
        if close:
            pin = max(close, key=lambda x: _oi(x['ce']) + _oi(x['pe']))['strike']
    regime_g = 'DAMPENING' if total > 0 else 'AMPLIFYING' if total < 0 else 'NEUTRAL'
    # L6 participants
    part = {}
    for p in participants or []:
        part[p['participant']] = {'fut_index_net': p['fut_index_long'] - p['fut_index_short'],
                                  'call_net': p['opt_index_call_long'] - p['opt_index_call_short'],
                                  'put_net': p['opt_index_put_long'] - p['opt_index_put_short'], 'date': str(p['trade_date'])}
    # L7 synthesis
    comps = []
    if nce:
        comps.append({'key': 'positioning', 'label': 'Put vs call writing near the money (PCR near)', 'value': round(_clamp((npe / nce - 1) * 100), 1)})
    if call_wall is not None and put_wall is not None and call_wall > put_wall:
        if put_wall < s0 < call_wall:
            v = ((call_wall - s0) - (s0 - put_wall)) / (call_wall - put_wall) * 100
        else:
            v = 50.0 if s0 >= call_wall else -50.0
        comps.append({'key': 'room', 'label': 'Room to the call wall vs the put wall', 'value': round(_clamp(v), 1)})
    if bw['bull'] + bw['bear']:
        comps.append({'key': 'buildup', 'label': 'Build-up near the money (writers adding / covering)', 'value': round(_clamp(100 * (bw['bull'] - bw['bear']) / (bw['bull'] + bw['bear'])), 1)})
    fii = part.get('FII')
    if fii:
        gross = abs(fii['fut_index_net']) + abs(fii['call_net']) + abs(fii['put_net'])
        if gross:
            comps.append({'key': 'participants', 'label': 'FII net index futures and options (end of day)', 'value': round(_clamp(100 * (fii['fut_index_net'] + fii['call_net'] - fii['put_net']) / gross), 1)})
    if rr is not None:
        comps.append({'key': 'skew', 'label': '25-delta risk reversal (calls rich: +)', 'value': round(_clamp(rr * 10), 1)})
    score = round(sum(c['value'] for c in comps) / len(comps), 1) if comps else None
    agree = round(100 * sum(1 for c in comps if score and (c['value'] > 0) == (score > 0) and c['value']) / len(comps)) if comps and score else 0
    if s0 >= (call_wall or float('inf')):
        label = 'BREAKOUT above the call wall'
    elif s0 <= (put_wall or -1):
        label = 'BREAKDOWN below the put wall'
    elif regime_g == 'DAMPENING':
        label = 'RANGE: moves damped between the walls'
    elif regime_g == 'AMPLIFYING':
        label = 'TREND RISK: moves amplified'
    else:
        label = 'NEUTRAL'
    if pin is not None:
        label += f' · expiry pin risk at {pin:g}'
    metrics = {'spot': s0, 'forward': round(f, 2), 'atm': atm['strike'], 'pcr_oi': round(pe_oi / ce_oi, 3) if ce_oi else None,
               'pcr_vol': round(pe_v / ce_v, 3) if ce_v else None, 'pcr_near': round(npe / nce, 3) if nce else None, 'max_pain': max_pain(rows),
               'call_wall': call_wall, 'put_wall': put_wall, 'atm_iv': atm_iv, 'iv_rank': ivr, 'iv_percentile': ivp, 'iv_days': len(days_iv),
               'realised_vol': rv, 'vrp': round(atm_iv - rv, 2) if atm_iv is not None and rv is not None else None,
               'straddle': round(straddle, 2) if straddle else None, 'move_breakeven': round(straddle, 2) if straddle else None,
               'move_1sd': round(move_1sd, 2) if move_1sd else None, 'skew_rr25': rr, 'gex_total': round(total, 0), 'gamma_regime': regime_g,
               'gamma_flip': round(flip, 2) if flip else None, 'days_to_expiry': days, 'hours_to_expiry': round(t * 365 * 24, 1),
               'lot_size': spec.get('lot_size'), 'freeze_qty': spec.get('freeze_qty'), 'score': score, 'quality': q,
               'ce_oi': ce_oi, 'pe_oi': pe_oi, 'vix': meta.get('vix'), 'future': meta.get('future'), 'basis': meta.get('basis'),
               'provider': meta.get('provider')}
    levels = {'call_wall': call_wall, 'put_wall': put_wall, 'gamma_flip': metrics['gamma_flip'], 'max_pain': metrics['max_pain'], 'pin': pin,
              'gamma_call_wall': gwall_c, 'gamma_put_wall': gwall_p,
              'range_low': round(s0 - straddle, 2) if straddle else None, 'range_high': round(s0 + straddle, 2) if straddle else None}
    return {'metrics': metrics, 'levels': levels, 'components': comps, 'score': score, 'agreement': agree,
            'confidence': round(q * agree / 100) if score is not None else 0, 'regime': label,
            'quality': {'score': q, 'priced': priced, 'quoted': quoted, 'sides': len(sides), 'broker_iv_missing': missing, 'diverging': diverge, 'notes': qnotes},
            'gamma': {'convention': conv, 'sign_calls': sc, 'sign_puts': sp_, 'total': round(total, 0), 'regime': regime_g,
                      'note': 'Estimated: who holds each option is not public. ' + ('Signs from FII + Pro net index options (NSE participant OI).' if conv == 'PARTICIPANTS'
                              else 'Assumes hedgers are long calls and short puts (no participant OI imported).'),
                      'by_strike': [g for g in gex_rows if g['ce'] or g['pe']]},
            'buildups': sorted(builds, key=lambda b: -abs(b['oi_change']))[:20], 'unusual': unusual, 'participants': part,
            'report': report_card(history or [], now)}


def report_card(history: list[dict], now: datetime, horizon_h: int = 24) -> dict:
    """How the stored intelligence has done on this underlying: for each snapshot at least `horizon_h` hours old, the spot about
    `horizon_h` later (the nearest snapshot within ±6 h) — did it stay between the walls, did the score's sign call the move?"""
    hs = [h for h in history if h.get('spot') is not None and h['taken_at'] < now]
    times = [h['taken_at'] for h in hs]
    wall_n = wall_ok = dir_n = dir_ok = mp_n = 0
    pcr_n = pcr_ok = pull_n = pull_ok = mv_n = mv_ok = gr_n = gr_ok = 0
    mp_err = 0.0
    for i, h in enumerate(hs):
        target = h['taken_at'] + timedelta(hours=horizon_h)
        if target > now:
            break
        later = [j for j in range(i + 1, len(hs)) if abs((times[j] - target).total_seconds()) <= 6 * 3600]
        if not later:
            continue
        j = min(later, key=lambda j: abs((times[j] - target).total_seconds()))
        s0, s1 = float(h['spot']), float(hs[j]['spot'])
        m = h.get('metrics') or {}
        if m.get('call_wall') is not None and m.get('put_wall') is not None:
            wall_n += 1
            wall_ok += float(m['put_wall']) <= s1 <= float(m['call_wall'])
        sc = m.get('score')
        if sc is not None and abs(float(sc)) >= 20 and s1 != s0:
            dir_n += 1
            dir_ok += (float(sc) > 0) == (s1 > s0)
        pcr = m.get('pcr_near')   # 0.89.0: more put writing near the money (PCR > 1.2) read as support → up; < 0.8 → down
        if pcr is not None and (float(pcr) > 1.2 or float(pcr) < 0.8) and s1 != s0:
            pcr_n += 1
            pcr_ok += (float(pcr) > 1.2) == (s1 > s0)
        mp = m.get('max_pain')
        if mp is not None and float(mp) != s0:
            pull_n += 1   # did the spot move toward max pain?
            pull_ok += abs(s1 - float(mp)) < abs(s0 - float(mp))
        if m.get('straddle'):
            mv_n += 1     # did the move stay inside the ATM straddle (the market's own expected move)?
            mv_ok += abs(s1 - s0) <= float(m['straddle'])
        if m.get('gamma_regime') in ('DAMPENING', 'AMPLIFYING') and m.get('move_1sd'):
            gr_n += 1     # dampening: the move under the 1 SD move; amplifying: over it
            gr_ok += (abs(s1 - s0) <= float(m['move_1sd'])) == (m['gamma_regime'] == 'DAMPENING')
        if m.get('max_pain') is not None and m.get('days_to_expiry') == 1:
            mp_n += 1
            mp_err += abs(s1 - float(m['max_pain'])) / s0 * 100
    rate = lambda ok, n: round(100 * ok / n, 1) if n else None   # noqa: E731
    return {'horizon_hours': horizon_h, 'walls_held': {'rate': rate(wall_ok, wall_n), 'n': wall_n}, 'score_direction': {'rate': rate(dir_ok, dir_n), 'n': dir_n},
            'max_pain_miss_pct': {'mean': round(mp_err / mp_n, 2) if mp_n else None, 'n': mp_n},
            'pcr_direction': {'rate': rate(pcr_ok, pcr_n), 'n': pcr_n}, 'max_pain_pull': {'rate': rate(pull_ok, pull_n), 'n': pull_n},
            'move_within_straddle': {'rate': rate(mv_ok, mv_n), 'n': mv_n}, 'gamma_regime': {'rate': rate(gr_ok, gr_n), 'n': gr_n},
            'note': 'Measured on this underlying\'s stored snapshots only' + (' — building history (fewer than 10 checks).' if min(wall_n, 10) < 10 else '.')}
