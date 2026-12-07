"""Market regime of an index from its option-chain features (release 1.0.0).

Why it exists: the same signal means opposite things in a range and in a trend (a wall caps a damped market and breaks
in an amplified one). The regime picks the playbook: buy direction in a trend, sell premium inside the walls in a
range, stay flat into an event, respect the pin on expiry day.
Purpose: `classify(features)` → one regime (TREND_UP, TREND_DOWN, RANGE, BREAKOUT_PENDING, VOL_EXPANSION, PIN, MIXED),
a confidence 0–100, the playbook it implies and every rule that fired, so the call can be checked by hand.
Responsibilities: deterministic, ordered rules over the features; say which inputs were missing.
Must never: read the clock or the database, or call a regime with an input it lacks (it falls to MIXED with the reason).
Dependencies: none (features come from fno.features).
Consumers: fno.forecast (volatility multiplier, trend vs fade), fno.ev (allowed playbook), the cockpit's signal card.
Architectural position: pure domain logic. Rules are a stated prior, measured per regime in the signal report.
"""
from __future__ import annotations

PLAYBOOK = {
    'TREND_UP': 'buy calls or bull debit spreads with the move; do not sell calls',
    'TREND_DOWN': 'buy puts or bear debit spreads with the move; do not sell puts',
    'RANGE': 'sell premium inside the walls with defined risk (credit spreads, iron condor); fade moves to the walls',
    'BREAKOUT_PENDING': 'compressed near a wall: wait for the break, then trade it with a debit spread; avoid short premium at that wall',
    'VOL_EXPANSION': 'volatility rising: prefer long premium (debit spreads, straddles); avoid new short premium',
    'PIN': 'expiry pin: price drawn to the high-OI strike; short premium around it near the close, small size',
    'MIXED': 'no clear regime: wait, or trade only the strongest signal small',
    'EVENT': 'a scheduled event falls inside the holding horizon: no new directional trade before it; long premium only if IV is not already rich',
}

# 1.26.0 (CR-37): the options regimes mapped to the platform's general regimes (intel.regime: TREND_UP, TREND_DOWN,
# RANGE, TRANSITION, WARMING_UP), so a strategy, filter or report can use one vocabulary across instruments, while the
# options screens keep their finer label. `volatility` adds what the general regime carries separately.
GENERAL = {
    'TREND_UP': ('TREND_UP', None), 'TREND_DOWN': ('TREND_DOWN', None), 'RANGE': ('RANGE', None),
    'BREAKOUT_PENDING': ('TRANSITION', 'LOW'), 'VOL_EXPANSION': ('TRANSITION', 'HIGH'), 'PIN': ('RANGE', None),
    'MIXED': ('TRANSITION', None), 'EVENT': ('TRANSITION', 'HIGH'),
}


def classify(f: dict) -> dict:
    why, need = [], []
    g = lambda k: f.get(k)   # noqa: E731
    r60, r30, r2 = g('ret_60_sigma'), g('ret_30_sigma'), g('trend_r2')
    iv, rv, ivc = g('atm_iv'), g('rv_intraday'), g('iv_chg_30')
    gam = g('gamma_regime')
    tcw, tpw = g('to_call_wall_sigma'), g('to_put_wall_sigma')
    for k in ('ret_60_sigma', 'trend_r2', 'rv_intraday', 'iv_chg_30', 'to_call_wall_sigma', 'to_put_wall_sigma'):
        if f.get(k) is None:
            need.append(k)

    def out(reg: str, conf: float) -> dict:
        return {'regime': reg, 'general_regime': GENERAL[reg][0], 'general_volatility': GENERAL[reg][1],
                'confidence': int(max(0, min(100, round(conf)))), 'playbook': PLAYBOOK[reg], 'why': why, 'missing': need}

    # 0 event (1.1.0): a high- or medium-impact event from the calendar inside the holding horizon
    if f.get('event_in_horizon') and f.get('event_impact') in ('HIGH', 'MEDIUM'):
        why.append(f"{f['event']} in {f['event_minutes']:.0f} min")
        return out('EVENT', 80 if f['event_impact'] == 'HIGH' else 65)
    # 1 expiry pin: expiry day, afternoon, price within 0.4σ(60) of the pin strike
    if f.get('expiry_day') and f.get('pin') and f.get('spot') and f.get('sigma_60') and (f.get('min_to_close') or 999) <= 210:
        d = abs(f['spot'] - f['pin']) / f['sigma_60']
        if d <= 0.4:
            why.append(f'expiry day, {f["min_to_close"]:.0f} min to close, {d:.2f}σ from the pin at {f["pin"]:g}')
            return out('PIN', 60 + (0.4 - d) * 75)
    # 2 volatility expansion: ATM IV up ≥ 1 point in 30 min, or realised running ≥ 1.3 × implied
    if (ivc is not None and ivc >= 1.0) or (iv and rv and rv >= 1.3 * iv):
        why.append(f'ATM IV {ivc:+.2f} pts in 30 min' if ivc is not None and ivc >= 1.0 else f'realised {rv:.1f}% ≥ 1.3 × implied {iv:.1f}%')
        return out('VOL_EXPANSION', 55 + min(35, (ivc or 0) * 10 + max(0.0, ((rv or 0) / (iv or 1) - 1.3) * 50)))
    # 3 trend: ≥ 0.75σ in 60 min, the 30-min leg agreeing, a clean slope (R² ≥ 0.5); stronger when gamma amplifies
    if r60 is not None and abs(r60) >= 0.75 and (r30 is None or r30 * r60 > 0) and (r2 is None or r2 >= 0.5):
        up = r60 > 0
        why.append(f'{r60:+.2f}σ in 60 min' + (f', slope R² {r2:.2f}' if r2 is not None else '') + (', amplifying gamma' if gam == 'AMPLIFYING' else ''))
        beyond = (up and tcw is not None and tcw < 0) or (not up and tpw is not None and tpw < 0)
        if beyond:
            why.append('beyond the ' + ('call' if up else 'put') + ' wall: breakout')
        return out('TREND_UP' if up else 'TREND_DOWN', 50 + min(30, (abs(r60) - 0.75) * 40) + (10 if gam == 'AMPLIFYING' else 0) + (10 if beyond else 0))
    # 4 breakout pending: quiet (realised ≤ 0.6 × implied) and within 0.3σ of a wall
    near = [(n, d) for n, d in (('call', tcw), ('put', tpw)) if d is not None and 0 <= d <= 0.3]
    if near and iv and rv is not None and rv <= 0.6 * iv:
        n, d = min(near, key=lambda x: x[1])
        why.append(f'{d:.2f}σ from the {n} wall, realised {rv:.1f}% vs implied {iv:.1f}% (compressed)')
        return out('BREAKOUT_PENDING', 50 + (0.3 - d) * 100)
    # 5 range: inside both walls, small 60-min move, damping gamma
    if tcw is not None and tpw is not None and tcw > 0 and tpw > 0 and (r60 is None or abs(r60) < 0.5):
        why.append(f'inside the walls ({tpw:.2f}σ above the put wall, {tcw:.2f}σ below the call wall)'
                   + ('' if r60 is None else f', {r60:+.2f}σ in 60 min') + (', damping gamma' if gam == 'DAMPENING' else ''))
        return out('RANGE', 45 + (20 if gam == 'DAMPENING' else 0) + (10 if r60 is not None else 0) + min(15, min(tcw, tpw) * 10))
    why.append('no rule fired' + (f' (missing: {", ".join(need)})' if need else ''))
    return out('MIXED', 30)
