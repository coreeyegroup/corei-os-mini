"""Options strategy structures (1.30.0, SI-13): the multi-leg structures Indian F&O traders run, defined once, priced
and margined before anything is traded.

Why it exists: an options strategy is a structure (legs, strikes, expiries, ratios), not one signal on one symbol.
Sensibull / Opstra-style builders show the payoff, the breakevens and the margin before the trade; institutional desks
add the scenario risk. COREI already has Black-76 and SPAN-style margin (riskintel.span); this module defines the
catalogue and previews any structure with them.
Purpose: CATALOGUE; build(kind, forward, step, width, expiry_days, lots, lot_size) → legs; preview(db, data) → legs with
Black-76 prices, net premium, payoff at expiry over a price grid, breakevens, max profit / loss (None = unlimited),
SPAN-style margin with the scenarios (the underlying's SPAN parameters).
Must never: place an order (live execution of structures is not part of 1.30.0 — the preview says so); use float.
Dependencies: riskintel.span. Consumers: stratintel_api, UI Strategies › Options structures.
Architectural position: Stage 4 research tool.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..riskintel import span
from ..trading.common import ZERO

C2 = Decimal('0.01')
CATALOGUE = {
    'LONG_CALL': 'Buy one call: limited loss (the premium), open upside.',
    'LONG_PUT': 'Buy one put: limited loss, profits on a fall.',
    'BULL_CALL_SPREAD': 'Buy a call, sell a higher call: limited loss and profit, cheaper than a call.',
    'BEAR_PUT_SPREAD': 'Buy a put, sell a lower put.',
    'BULL_PUT_SPREAD': 'Sell a put, buy a lower put: a credit, profits if the price stays above the short strike.',
    'BEAR_CALL_SPREAD': 'Sell a call, buy a higher call: a credit, profits if the price stays below.',
    'LONG_STRADDLE': 'Buy a call and a put at the money: profits on a large move either way.',
    'SHORT_STRADDLE': 'Sell a call and a put at the money: profits if the price stays near; unlimited loss.',
    'LONG_STRANGLE': 'Buy an out-of-the-money call and put.',
    'SHORT_STRANGLE': 'Sell an out-of-the-money call and put; unlimited loss.',
    'IRON_CONDOR': 'Sell a strangle, buy wider wings: a credit with limited loss.',
    'IRON_FLY': 'Sell a straddle, buy wings: a larger credit, narrower profit zone.',
    'CALL_CALENDAR': 'Sell a near call, buy a far call at the same strike (needs two expiries).',
    'CUSTOM': 'Any legs you enter.',
}


class LegIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['CE', 'PE', 'FUT']
    strike: Decimal | None = Field(None, gt=0)
    lots: int = Field(ge=-1000, le=1000)            # + buy, − sell
    expiry_days: int = Field(7, ge=0, le=800)


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    underlying: str = Field(pattern=r'^[A-Z0-9&_-]{1,40}$')
    structure: str = 'CUSTOM'
    forward: Decimal | None = Field(None, gt=0)       # none = the latest option-chain read
    vol_pct: Decimal | None = Field(None, gt=0, le=300)
    strike_step: Decimal = Field(Decimal(50), gt=0)
    width_steps: int = Field(2, ge=1, le=50)
    wing_steps: int = Field(4, ge=1, le=100)
    expiry_days: int = Field(7, ge=0, le=800)
    far_expiry_days: int = Field(35, ge=1, le=800)
    lots: int = Field(1, ge=1, le=1000)
    lot_size: Decimal = Field(Decimal(1), gt=0)
    legs: list[LegIn] | None = None


def build(kind: str, atm: Decimal, step: Decimal, width: int, wing: int, exp: int, far: int, lots: int) -> list[LegIn]:
    w, g = step * width, step * wing
    L = lambda k, s, n, e=exp: LegIn(kind=k, strike=s, lots=n, expiry_days=e)  # noqa: E731
    table = {
        'LONG_CALL': [L('CE', atm, lots)], 'LONG_PUT': [L('PE', atm, lots)],
        'BULL_CALL_SPREAD': [L('CE', atm, lots), L('CE', atm + w, -lots)], 'BEAR_PUT_SPREAD': [L('PE', atm, lots), L('PE', atm - w, -lots)],
        'BULL_PUT_SPREAD': [L('PE', atm, -lots), L('PE', atm - w, lots)], 'BEAR_CALL_SPREAD': [L('CE', atm, -lots), L('CE', atm + w, lots)],
        'LONG_STRADDLE': [L('CE', atm, lots), L('PE', atm, lots)], 'SHORT_STRADDLE': [L('CE', atm, -lots), L('PE', atm, -lots)],
        'LONG_STRANGLE': [L('CE', atm + w, lots), L('PE', atm - w, lots)], 'SHORT_STRANGLE': [L('CE', atm + w, -lots), L('PE', atm - w, -lots)],
        'IRON_CONDOR': [L('CE', atm + w, -lots), L('PE', atm - w, -lots), L('CE', atm + w + g, lots), L('PE', atm - w - g, lots)],
        'IRON_FLY': [L('CE', atm, -lots), L('PE', atm, -lots), L('CE', atm + g, lots), L('PE', atm - g, lots)],
        'CALL_CALENDAR': [L('CE', atm, -lots), L('CE', atm, lots, far)],
    }
    if kind not in table:
        raise HTTPException(422, f'Unknown structure {kind}; give the legs for CUSTOM.')
    return table[kind]


def _payoff(legs: list[LegIn], prem: list[Decimal], lot_size: Decimal, s: Decimal, horizon: int) -> Decimal:
    """Value at the nearest expiry of the legs (legs expiring later are valued at intrinsic — a simplification shown in the note)."""
    v = ZERO
    for leg, p in zip(legs, prem):
        if leg.kind == 'FUT':
            val = s
        else:
            val = max(ZERO, s - leg.strike) if leg.kind == 'CE' else max(ZERO, leg.strike - s)
        v += (val - p) * leg.lots * lot_size
    return v


def preview(db, data: PreviewIn) -> dict:
    f, iv, src = span._market(db, data.underlying)
    f = data.forward or f
    if f is None:
        raise HTTPException(409, f'No forward price for {data.underlying} ({src}): give one.')
    p = span._param(db, data.underlying)
    vol = (data.vol_pct / 100) if data.vol_pct else (iv or Decimal(p['default_vol_pct']) / 100)
    atm = (f / data.strike_step).quantize(Decimal(1)) * data.strike_step
    legs = data.legs if data.structure == 'CUSTOM' else build(data.structure, atm, data.strike_step, data.width_steps, data.wing_steps,
                                                              data.expiry_days, data.far_expiry_days, data.lots)
    if not legs:
        raise HTTPException(422, 'A structure needs at least one leg.')
    for leg in legs:
        if leg.kind != 'FUT' and leg.strike is None:
            raise HTTPException(422, 'Every option leg needs a strike.')
    now = datetime.now(timezone.utc)
    prem, cur, out_legs = [], [], []
    for leg in legs:
        if leg.kind == 'FUT':
            price, t = f, None
        else:
            t = span.years(now, (now + timedelta(days=leg.expiry_days)).date())
            price = span.black76(leg.kind, f, leg.strike, t, vol)
        prem.append(price)
        units = Decimal(leg.lots) * data.lot_size
        ins = {'option_type': leg.kind if leg.kind != 'FUT' else None, 'strike': leg.strike, 'asset_class': 'OPTION' if leg.kind != 'FUT' else 'FUTURE'}
        cur.append((ins, units, t, price))
        out_legs.append({'kind': leg.kind, 'strike': str(leg.strike) if leg.strike else None, 'lots': leg.lots, 'expiry_days': leg.expiry_days,
                         'price': str(price.quantize(C2)), 'side': 'BUY' if leg.lots > 0 else 'SELL'})
    net = sum((Decimal(leg.lots) * data.lot_size * pr for leg, pr in zip(legs, prem)), ZERO)   # + paid (debit), − received (credit)
    strikes = [leg.strike for leg in legs if leg.strike]
    lo, hi = min(strikes + [f]) * Decimal('0.8'), max(strikes + [f]) * Decimal('1.2')
    stepg = (hi - lo) / 80
    grid = [lo + stepg * i for i in range(81)]
    pay = [(s, _payoff(legs, prem, data.lot_size, s, data.expiry_days)) for s in grid]
    be = []
    for (s1, v1), (s2, v2) in zip(pay, pay[1:]):
        if (v1 <= 0 < v2) or (v1 >= 0 > v2) or (v1 < 0 <= v2) or (v1 > 0 >= v2):
            be.append(str((s1 + (s2 - s1) * (-v1) / (v2 - v1)).quantize(C2)) if v2 != v1 else str(s1.quantize(C2)))
    calls_net = sum((leg.lots for leg in legs if leg.kind in ('CE', 'FUT')), 0)
    puts_net = sum((leg.lots for leg in legs if leg.kind in ('PE',)), 0)
    unlimited_loss_up = calls_net < 0
    unlimited_profit_up = calls_net > 0
    unlimited_loss_down = any(leg.kind == 'FUT' and leg.lots > 0 for leg in legs)
    vals = [v for _, v in pay]
    m = span.scan(p, f, vol, cur)
    return {'underlying': data.underlying, 'structure': data.structure, 'description': CATALOGUE.get(data.structure, ''), 'forward': str(f), 'atm': str(atm),
            'vol_pct': str((vol * 100).quantize(C2)), 'market_source': src if not data.forward else 'given', 'legs': out_legs,
            'net_premium': str(net.quantize(C2)), 'credit': net < 0,
            'max_profit': None if unlimited_profit_up else str(max(vals).quantize(C2)),
            'max_loss': None if (unlimited_loss_up or unlimited_loss_down) else str(min(vals).quantize(C2)),
            'breakevens': be, 'payoff': [{'price': str(s.quantize(C2)), 'pnl': str(v.quantize(C2))} for s, v in pay],
            'margin': {'span': str(m['span'].quantize(C2)), 'exposure': str(m['exposure'].quantize(C2)), 'total': str((m['span'] + m['exposure']).quantize(C2)),
                       'scan_risk': str(m['scan_risk'].quantize(C2)), 'scenarios': m['scenarios'], 'params_source': p['source']},
            'puts_net_lots': puts_net,
            'note': 'Payoff at the nearest expiry (a later-expiry leg is valued at intrinsic there). Margin is COREI\'s SPAN-style estimate, not the '
                    'exchange\'s file. A structure is researched and previewed here; running a structure live is not in this release.'}
