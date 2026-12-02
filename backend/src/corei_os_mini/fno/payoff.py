"""Strategy builder: payoff, risk profile and probability (release 0.89.0).

Why it exists: before an option position is opened the trader must see what it can make and lose, where it breaks even,
how likely that is, and how time and volatility change it (thinkorswim's Analyze tab, Sensibull's builder). Others show the
model curve only; COREI shows the exact expiry outcome beside the model and says which is which.
Purpose: payoff(legs, chain snapshot) → expiry P&L curve (exact Decimal: intrinsic minus premium × quantity), breakevens,
maximum profit and loss (or "unlimited"), net premium, a model P&L curve at a chosen date and volatility shift (Black-76,
analytics), probability of profit and of each breakeven being crossed under a lognormal with the ATM IV (analytics),
position greeks, and the 1σ / 2σ probability cone to expiry.
Responsibilities: price legs at the chain's mid unless a price is given; quantity = lots × the contract's lot; refuse legs
whose strike is not in the chain or whose price is unknown, saying which.
Must never: place or size an order, or present the model curve or probabilities as exact (they carry `model: true`);
use the machine clock (the caller passes `now`).
Dependencies: fno.option_math. Consumers: oc_api (/api/oc/payoff), Option chain › Strategy builder.
Architectural position: analytics under Stage 2 for derivatives; read-only.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException

from . import option_math as om

D = Decimal
SIGN = {'BUY': 1, 'SELL': -1}


def _d(v) -> Decimal | None:
    if v is None or v == '':
        return None
    try:
        x = D(str(v))
        return x if x.is_finite() else None
    except Exception:  # noqa: BLE001 - a bad number is "unknown", never a crash
        return None


def _mid(side: dict | None) -> Decimal | None:
    if not side:
        return None
    b, a, l_ = _d(side.get('bid')), _d(side.get('ask')), _d(side.get('ltp'))
    if b and a and a >= b > 0:
        return ((a + b) / 2).quantize(D('0.05'), ROUND_HALF_UP)
    return l_ if l_ and l_ > 0 else None


def intrinsic(kind: str, s: Decimal, k: Decimal | None) -> Decimal:
    if kind == 'FUT':
        return s
    return max(D(0), s - k) if kind == 'CE' else max(D(0), k - s)


def _lognormal_cdf(x: float, f: float, sig_t: float) -> float:
    """P(S_T ≤ x) for S_T lognormal with mean F and volatility σ√T (risk-neutral, no drift beyond the forward)."""
    if x <= 0:
        return 0.0
    if sig_t <= 0:
        return 1.0 if x >= f else 0.0
    return om._n((math.log(x / f) + 0.5 * sig_t * sig_t) / sig_t)


def payoff(rows: list[dict], spot: float, forward: float | None, expiry: date, now: datetime, legs: list[dict], lot: Decimal,
           *, atm_iv: float | None, iv_shift: float = 0.0, days_forward: int = 0, points: int = 161) -> dict:
    if not legs:
        raise HTTPException(422, 'Add at least one leg.')
    if not lot or lot <= 0:
        raise HTTPException(409, 'The lot size of this contract is unknown — sync contracts or add a LOT_SIZE rule first.')
    f = float(forward or spot or 0)
    if f <= 0:
        raise HTTPException(409, 'The chain has no spot or forward.')
    by_k = {D(str(r['strike_text'] if r.get('strike_text') else r['strike'])): r for r in rows}
    out_legs, problems = [], []
    for i, lg in enumerate(legs, 1):
        kind, side, lots = lg['kind'], lg['side'], int(lg['lots'])
        k = _d(lg.get('strike')) if kind != 'FUT' else None
        row = by_k.get(k) if k is not None else None
        if kind != 'FUT' and row is None:
            problems.append(f'Leg {i}: strike {lg.get("strike")} is not in this chain.')
            continue
        price = _d(lg.get('price'))
        if price is None:
            price = _mid(row['ce' if kind == 'CE' else 'pe']) if kind != 'FUT' else D(str(round(f, 2)))
        if price is None:
            problems.append(f'Leg {i}: {k} {kind} has no price in the chain — type one.')
            continue
        side_row = (row or {}).get('ce' if kind == 'CE' else 'pe') or {}
        iv = (side_row.get('corei') or {}).get('iv') or (side_row.get('broker') or {}).get('iv') or atm_iv
        out_legs.append({'n': i, 'kind': kind, 'side': side, 'lots': lots, 'qty': lot * lots, 'strike': k, 'price': price,
                         'iv': float(iv) if iv else None, 'greeks': side_row.get('corei') or {}})
    if problems:
        raise HTTPException(422, ' '.join(problems))

    t = om.year_fraction(now, expiry)
    sig = (atm_iv or 15.0) / 100.0
    lo_f, hi_f = f * math.exp(-3.5 * sig * math.sqrt(t)), f * math.exp(3.5 * sig * math.sqrt(t))
    strikes = sorted({lg['strike'] for lg in out_legs if lg['strike'] is not None})
    if strikes:
        lo_f, hi_f = min(lo_f, float(strikes[0]) * 0.97), max(hi_f, float(strikes[-1]) * 1.03)
    step = (hi_f - lo_f) / (points - 1)
    grid = sorted({D(str(round(lo_f + i * step))) for i in range(points)} | set(strikes) | {D(str(round(f)))})
    grid = [g for g in grid if g > 0]

    def pnl_exp(s: Decimal) -> Decimal:
        return sum((SIGN[lg['side']] * lg['qty'] * (intrinsic(lg['kind'], s, lg['strike']) - lg['price']) for lg in out_legs), D(0))

    t2 = max(om.year_fraction(now + timedelta(days=days_forward), expiry), 0.0) if days_forward else t
    at_expiry = days_forward and now + timedelta(days=days_forward) >= datetime.combine(expiry, om.CLOSE, om.IST)

    def pnl_model(s: float) -> float:
        tot = 0.0
        for lg in out_legs:
            if lg['kind'] == 'FUT':
                v = s
            else:
                vol = max(0.01, ((lg['iv'] or sig * 100) + iv_shift) / 100.0)
                v = om.black76(lg['kind'], s, float(lg['strike']), t2, vol) if not at_expiry else float(intrinsic(lg['kind'], D(str(s)), lg['strike']))
            tot += SIGN[lg['side']] * float(lg['qty']) * (v - float(lg['price']))
        return tot

    curve = [{'s': str(g), 'expiry': str(pnl_exp(g).quantize(D('0.01'))), 'model': round(pnl_model(float(g)), 2)} for g in grid]
    # breakevens: the expiry curve is linear between grid points that include every strike, so interpolation is exact
    bes = []
    for a, b in zip(grid, grid[1:]):
        pa, pb = pnl_exp(a), pnl_exp(b)
        if pa == 0:
            bes.append(a)
        elif (pa < 0) != (pb < 0) and pb != 0:
            bes.append((a + (b - a) * (-pa) / (pb - pa)).quantize(D('0.01')))
    if grid and pnl_exp(grid[-1]) == 0:
        bes.append(grid[-1])
    up_slope = sum((SIGN[lg['side']] * lg['qty'] * (0 if lg['kind'] == 'PE' else 1) for lg in out_legs), D(0))
    checks = [D(0)] + strikes + [grid[-1]]
    vals = [pnl_exp(x) for x in checks]
    max_profit = 'UNLIMITED' if up_slope > 0 else str(max(vals).quantize(D('0.01')))
    max_loss = 'UNLIMITED' if up_slope < 0 else str(min(vals).quantize(D('0.01')))
    net = sum((-SIGN[lg['side']] * lg['qty'] * lg['price'] for lg in out_legs), D(0))
    # probability of profit at expiry under a lognormal around the forward with the ATM IV (model)
    sig_t = sig * math.sqrt(t)
    pop = 0.0
    edges = [0.0] + [float(g) for g in grid] + [float('inf')]
    for a, b in zip(edges, edges[1:]):
        mid = D(str(round((a + b) / 2, 2))) if b != float('inf') else D(str(round(a * 1.5 + 1, 2)))
        if pnl_exp(mid) > 0:
            pop += (1.0 if b == float('inf') else _lognormal_cdf(b, f, sig_t)) - _lognormal_cdf(a, f, sig_t)
    greeks = {g: round(sum(SIGN[lg['side']] * float(lg['qty']) * ((lg['greeks'] or {}).get(g) or (1.0 if g == 'delta' and lg['kind'] == 'FUT' else 0.0))
                           for lg in out_legs), 4) for g in ('delta', 'gamma', 'theta', 'vega')}
    dte = max(0, (expiry - now.date()).days)
    band = lambda d, k: f * math.exp(k * sig * math.sqrt(d / 365.0))   # noqa: E731
    cone = [{'day': d, 'up1': round(band(d, 1), 2), 'dn1': round(band(d, -1), 2), 'up2': round(band(d, 2), 2), 'dn2': round(band(d, -2), 2)} for d in range(dte + 1)]
    return {'legs': [{**{k: v for k, v in lg.items() if k != 'greeks'}, 'qty': str(lg['qty']), 'strike': None if lg['strike'] is None else str(lg['strike']),
                      'price': str(lg['price'])} for lg in out_legs],
            'lot_size': str(lot), 'spot': spot, 'forward': f, 'curve': curve, 'breakevens': [str(b) for b in bes],
            'max_profit': max_profit, 'max_loss': max_loss, 'net_premium': str(net.quantize(D('0.01'))),
            'premium_side': 'CREDIT' if net > 0 else 'DEBIT' if net < 0 else 'NONE',
            'pop': round(100 * pop, 1), 'greeks': greeks, 'cone': cone, 'atm_iv': atm_iv, 'iv_shift': iv_shift, 'days_forward': days_forward,
            'model': {'curve': 'model', 'pop': 'model', 'greeks': 'model', 'cone': 'model',
                      'note': 'The expiry line, breakevens, max profit/loss and premium are exact (Decimal). The dated curve, probability, greeks and cone '
                              'come from Black-76 / a lognormal with the ATM IV — estimates. Margin is not computed here (broker margin API: next).'}}
