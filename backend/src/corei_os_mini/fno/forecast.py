"""Index forecast for the options desk: direction probability, move distribution and volatility direction (release 1.0.0).

Why it exists: indicators say what the chain looks like; a trade needs a forecast — how likely the index is up over the
holding horizon, how far it may go, and whether option prices (IV) will rise or fall. Expected value, contract choice,
stop and target all come from this distribution instead of fixed rules.
Purpose: `forecast(features, regime, horizon_min, engine_score, calibration)` → p(up) raw and calibrated, the move
quantiles of the index at the horizon, the expected ATM IV change, the momentum baseline, and each input's contribution.
Responsibilities: a transparent prior model (stated coefficients, logistic link, capped at 0.35–0.65 so an unproven prior
never claims certainty); isotonic calibration once enough labelled signals exist (fno.signals); a normal move
distribution whose drift matches p(up) and whose width blends implied and realised volatility by regime.
Must never: read the clock or the database, claim calibration it does not have (the output says PRIOR or CALIBRATED on N),
or use a feature it lacks (missing inputs contribute zero and are listed).
Dependencies: statistics.NormalDist (standard library).
Consumers: fno.ev, fno.signals (stored with every signal), oc_api /intel, the cockpit's signal card.
Architectural position: pure domain logic. Coefficients are a hypothesis measured by the signal report against the
momentum and coin-flip baselines; a new model version is shadowed before it replaces this one.
"""
from __future__ import annotations

import math
from statistics import NormalDist

MODEL = 'prior-v1'
PRIOR_MAX = 0.65   # an unproven prior never claims more than 65% for one side over an intraday horizon
N = NormalDist()
from .features import TRADING_MIN_PER_YEAR   # 1.1.0: the index distribution over a session horizon is in trading time
VOL_MULT = {'EVENT': 1.4, 'VOL_EXPANSION': 1.25, 'TREND_UP': 1.1, 'TREND_DOWN': 1.1, 'RANGE': 0.85, 'PIN': 0.7, 'BREAKOUT_PENDING': 1.0, 'MIXED': 1.0}


def _c(x: float | None, lo: float, hi: float) -> float | None:
    return None if x is None else max(lo, min(hi, x))


def _sig(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def isotonic(samples: list[tuple[float, int]]) -> list[tuple[float, float]]:
    """Pool-adjacent-violators: (raw p, outcome 0/1) → monotone steps [(mean raw p of the block, observed rate)]."""
    blocks: list[list[float]] = []   # [sum_x, sum_y, n]
    for x, y in sorted(samples):
        blocks.append([x, float(y), 1.0])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] > blocks[-1][1] / blocks[-1][2]:
            b = blocks.pop()
            blocks[-1] = [blocks[-1][0] + b[0], blocks[-1][1] + b[1], blocks[-1][2] + b[2]]
    return [(sx / n, sy / n) for sx, sy, n in blocks]


def apply_calibration(p: float, steps: list[tuple[float, float]]) -> float:
    if not steps:
        return p
    if p <= steps[0][0]:
        return steps[0][1]
    for (x0, y0), (x1, y1) in zip(steps, steps[1:]):
        if p <= x1:
            return y0 + (y1 - y0) * (p - x0) / (x1 - x0) if x1 > x0 else y1
    return steps[-1][1]


def forecast(f: dict, reg: dict, horizon_min: int, engine_score: float | None = None, calibration: dict | None = None,
             model: tuple[str, float, int] | None = None) -> dict:
    """`model` (1.1.0): (id, p(up), labels trained on) of a trained model that drives the decision instead of the prior."""
    regime = reg.get('regime', 'MIXED')
    trend_w = 0.35 if regime in ('TREND_UP', 'TREND_DOWN') else -0.25 if regime in ('RANGE', 'PIN') else 0.0 if regime == 'EVENT' else 0.15
    near_expiry = (f.get('days_to_expiry') or 99) <= 1
    terms = [
        ('trend', 'Index move over 30 min (σ units; follow in a trend, fade in a range)', _c(f.get('ret_30_sigma'), -3, 3), trend_w),
        ('oc_score', 'Option-chain score (positioning, room, build-up, participants, skew)', _c((f.get('oc_score') or 0) / 100 if f.get('oc_score') is not None else None, -1, 1), 0.6),
        ('buildup', 'Writers adding / covering near the money', _c((f.get('buildup') or 0) / 100 if f.get('buildup') is not None else None, -1, 1), 0.3),
        ('wall_room', 'Room to the call wall vs the put wall', _c(f.get('wall_room'), -1, 1), 0.3),
        ('pcr_change', 'Near PCR change over 30 min (put writing: +)', _c(f.get('pcr_chg_30') * 5 if f.get('pcr_chg_30') is not None else None, -1, 1), 0.2),   # 1.1.0: ±1 (the near window shifts with the spot)
        ('max_pain', 'Pull toward max pain' + (' (expiry near)' if near_expiry else ''), _c(f.get('to_max_pain_sigma'), -2, 2), 0.15 if near_expiry else 0.05),
        ('engine', "Desk engine (market + signal intelligence + strategies)", _c(engine_score / 100 if engine_score is not None else None, -1, 1), 0.5),
    ]
    z, contrib, missing = 0.0, [], []
    for key, label, x, w in terms:
        if x is None:
            missing.append(key)
            continue
        z += x * w
        contrib.append({'key': key, 'label': label, 'value': round(x, 3), 'weight': w, 'contribution': round(x * w, 3)})
    contrib.sort(key=lambda c: -abs(c['contribution']))
    p_raw = min(PRIOR_MAX, max(1 - PRIOR_MAX, _sig(z)))
    steps = (calibration or {}).get('steps') or []
    p = apply_calibration(p_raw, steps) if steps else p_raw
    if model:
        p = min(0.95, max(0.05, model[1]))
    r30 = f.get('ret_30_sigma')
    p_mom = 0.5 + (_c(r30 * 0.1, -0.15, 0.15) if r30 is not None else 0.0)
    # move distribution at the horizon: width from implied blended with realised, by regime; drift matches p(up)
    spot, iv, rv = f.get('spot'), f.get('atm_iv'), f.get('rv_intraday')
    dist = None
    if spot and iv:
        vol = (0.6 * iv + 0.4 * rv if rv else iv) / 100 * VOL_MULT.get(regime, 1.0)
        sig = spot * vol * math.sqrt(horizon_min / TRADING_MIN_PER_YEAR)
        pp = min(0.97, max(0.03, p))
        mu = sig * N.inv_cdf(pp)
        dist = {'sigma': round(sig, 2), 'mean': round(mu, 2), 'vol_used': round(vol * 100, 2),
                'quantiles': {str(q): round(spot + mu + sig * N.inv_cdf(q / 100), 2) for q in (5, 25, 50, 75, 95)}}
    # volatility direction
    ivc, ivr, vrp = f.get('iv_chg_30'), f.get('iv_rank'), f.get('iv_vs_rv') if f.get('iv_vs_rv') is not None else f.get('vrp')
    zv = 0.6 * (_c(ivc, -3, 3) or 0) - 0.3 * (_c((ivr - 50) / 25, -2, 2) if ivr is not None else 0) - 0.1 * (_c(vrp / 2 if vrp is not None else None, -3, 3) or 0) \
        + (0.3 if regime in ('VOL_EXPANSION', 'EVENT') else -0.2 if regime in ('RANGE', 'PIN') else 0)
    p_iv = min(PRIOR_MAX, max(1 - PRIOR_MAX, _sig(zv)))
    iv_move = (p_iv - 0.5) * 2 * max(0.5, min(2.0, abs(ivc or 0)))
    return {'model': MODEL, 'horizon_min': horizon_min, 'p_up_raw': round(p_raw, 4), 'p_up': round(p, 4),
            'calibration': ({'state': 'MODEL', 'model': model[0], 'n': model[2], 'note': f'{model[0]} trained on {model[2]} labelled signals'} if model
                            else {'state': 'CALIBRATED', 'n': calibration.get('n'), 'brier': calibration.get('brier')} if steps
                            else {'state': 'PRIOR', 'n': (calibration or {}).get('n', 0),
                                  'note': 'Uncalibrated prior (capped 0.35–0.65): measured in the signal report; calibrated once enough signals are labelled.'}),
            'p_momentum': round(p_mom, 4), 'contributions': contrib, 'missing': missing, 'distribution': dist,
            'p_iv_up': round(p_iv, 4), 'iv_change_expected': round(iv_move, 3),
            'direction': 'UP' if p >= 0.55 else 'DOWN' if p <= 0.45 else 'FLAT'}
