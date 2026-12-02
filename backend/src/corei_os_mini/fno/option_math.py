"""Option model (release 0.88.0): Black-76 price, implied volatility and greeks for European index and stock options.

Why it exists: a broker's greeks can be missing, late or computed with assumptions nobody states (Upstox community threads
report empty chains and WebSocket greeks without ticks). COREI computes its own from the option's price, the forward and
the time to expiry, shows both, and flags where they disagree — the chain is never trusted blind.
Purpose: black76(), implied_vol(), greeks(), forward_from_parity(), year_fraction().
Conventions: Black-76 on the forward F (from put-call parity at the strike nearest the money, or the future); r is the
continuous risk-free rate (discount only); time in years of 365 days to the exchange's 15:30 IST close of the expiry day;
theta per calendar day; vega per 1 volatility point (0.01); gamma per 1 point of the underlying.
Must never: produce an order price, a quantity or money — these are model analytics in binary floating point; prices that
reach orders stay exact Decimals elsewhere. Never raise on bad input: an option without a solvable IV returns None.
Dependencies: math only. Consumers: fno.chain (COREI greeks per strike), fno.oc_intel (gamma map, skew, expected move).
Architectural position: pure analytics under Stage 2 (market intelligence) for derivatives.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
CLOSE = time(15, 30)


def _n(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def year_fraction(now: datetime, expiry: date) -> float:
    """Years (365-day) from now to the expiry day's 15:30 IST close; a small floor keeps expiry-day maths finite."""
    end = datetime.combine(expiry, CLOSE, IST)
    return max((end - now).total_seconds() / (365.0 * 86400.0), 1.0 / (365.0 * 24.0 * 60.0))


def black76(kind: str, f: float, k: float, t: float, vol: float, r: float = 0.0) -> float:
    if f <= 0 or k <= 0 or t <= 0 or vol <= 0:
        return max(0.0, (f - k) if kind == 'CE' else (k - f)) * math.exp(-r * max(t, 0.0))
    sd = vol * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    disc = math.exp(-r * t)
    return disc * (f * _n(d1) - k * _n(d2)) if kind == 'CE' else disc * (k * _n(-d2) - f * _n(-d1))


def implied_vol(kind: str, price: float, f: float, k: float, t: float, r: float = 0.0) -> float | None:
    """Bisection on [0.1%, 500%]; None when the price is at or below intrinsic value or above the model's bound."""
    if not price or price <= 0 or f <= 0 or k <= 0 or t <= 0:
        return None
    disc = math.exp(-r * t)
    intrinsic = disc * max(0.0, (f - k) if kind == 'CE' else (k - f))
    if price <= intrinsic + 1e-9:
        return None
    lo, hi = 0.001, 5.0
    if black76(kind, f, k, t, hi, r) < price:
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if black76(kind, f, k, t, mid, r) > price:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-7:
            break
    return 0.5 * (lo + hi)


def greeks(kind: str, f: float, k: float, t: float, vol: float, r: float = 0.0) -> dict:
    """delta (on the forward, discounted), gamma per point, theta per day, vega per vol point."""
    if f <= 0 or k <= 0 or t <= 0 or not vol or vol <= 0:
        return {'delta': None, 'gamma': None, 'theta': None, 'vega': None}
    sd = vol * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    disc = math.exp(-r * t)
    delta = disc * (_n(d1) if kind == 'CE' else _n(d1) - 1.0)
    gamma = disc * _pdf(d1) / (f * sd)
    vega = disc * f * _pdf(d1) * math.sqrt(t) / 100.0
    price = black76(kind, f, k, t, vol, r)
    theta_y = -disc * f * _pdf(d1) * vol / (2.0 * math.sqrt(t)) + r * price
    return {'delta': delta, 'gamma': gamma, 'theta': theta_y / 365.0, 'vega': vega}


def forward_from_parity(rows: list[dict], spot: float, t: float, r: float = 0.0) -> float:
    """F = K + (C − P)·e^{rT} at the strike where |C − P| is smallest (both sides priced); else the spot carried at r."""
    best = None
    for x in rows:
        c, p = x.get('ce_mid'), x.get('pe_mid')
        if c and p and c > 0 and p > 0:
            d = abs(c - p)
            if best is None or d < best[0]:
                best = (d, x['strike'] + (c - p) * math.exp(r * t))
    return best[1] if best else spot * math.exp(r * t)
