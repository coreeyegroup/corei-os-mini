"""Exposure by risk factor across accounts (S-5.2) and options risk per underlying (S-5.3) — release 1.17.0.

Why it exists: limits per account and per instrument miss what the firm actually carries — every EUR position in every
account is one EUR risk; every NIFTY option and future is one NIFTY risk. Options add delta, gamma, vega and theta that a
notional figure does not show.
Purpose:
  factor_keys(instrument)  the factors a position belongs to and its sign on each: ASSET_CLASS, UNDERLYING (the
      instrument's underlying, else itself), CURRENCY (an FX pair is long its base and short its quote currency; any
      other instrument carries its quote currency), SECTOR when the instrument has one.
  exposures(db, mode)  every open position of every account of a book, valued at the live price in the firm currency,
      aggregated per factor: net (signed) and gross; positions that cannot be valued are listed, never guessed.
  ewma_correlation(series)  exponentially weighted correlation (λ = 0.94, the RiskMetrics convention) of return series.
  option_underlying(spot, legs, linear_units)  delta (units of the underlying and option lots), gamma, vega, theta and a
      spot × volatility scenario grid (full revaluation, Black-76 on the spot as forward, r = 0).
  option_book(db, mode, now)  option positions grouped by underlying, with implied volatility from each option's own
      mid; linear positions in the same underlying add their delta; unpriced options are listed.
  check(...)  the pre-trade test of FIRM factor limits and option greek limits (positions + working orders + this order).
Conventions: notional and limits in the firm currency are exact decimals; greeks and scenario P&L are model estimates
(binary floating point in the model, rounded decimals in the output), as in fno.option_math.
Must never: value a position without a price or FX rate (it is reported instead), or treat a model figure as a ledger amount.
Dependencies: trading.portfolio, trading.common, trading.var (returns), fno.option_math. Consumers: trading.risk, trading_api.
Architectural position: Stage 5 (risk intelligence).
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from decimal import Decimal

from . import portfolio
from .common import D, ZERO, fx_rate, instrument
from .common import quote as live_quote

LAMBDA = 0.94
SPOT_PCT = (-5, -2, -1, 0, 1, 2, 5)
VOL_PTS = (-10, -5, 0, 5, 10)
FACTOR_LIMITS = ('MAX_FACTOR_GROSS', 'MAX_FACTOR_NET')
GREEK_LIMITS = ('MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA')


def factor_keys(ins: dict) -> list[tuple[str, int]]:
    out = [(f"ASSET_CLASS:{ins['asset_class']}", 1), (f"UNDERLYING:{ins.get('underlying') or ins['symbol']}", 1)]
    if ins['asset_class'] == 'FX' and ins.get('base_currency') and ins['base_currency'] != ins['quote_currency']:
        out += [(f"CURRENCY:{ins['base_currency']}", 1), (f"CURRENCY:{ins['quote_currency']}", -1)]
    else:
        out.append((f"CURRENCY:{ins['quote_currency']}", 1))
    if ins.get('sector'):
        out.append((f"SECTOR:{ins['sector']}", 1))
    return out


def firm_currency(db) -> str | None:
    return (db.execute('SELECT firm_currency FROM tr_settings WHERE id').fetchone() or {}).get('firm_currency')


def exposures(db, mode: str = 'BROKER') -> dict:
    ccy = firm_currency(db)
    if not ccy:
        return {'currency': None, 'factors': [], 'problems': ['FIRM_CURRENCY_MISSING: set the firm reporting currency (Risk › Trading day & firm)']}
    agg: dict[str, dict] = {}
    problems: list[str] = []
    for p in portfolio.positions(db, None, mode=mode):
        rate = fx_rate(db, p['account_currency'], ccy)
        if p['notional_account'] is None or rate is None or p['valuation'] != 'OK':
            problems.append(f"{p['symbol']} in {p['account_code']}: {p['valuation'] if rate is not None else 'NO_FX'} — not counted")
            continue
        value = D(p['notional_account']) * rate
        signed = value if D(p['quantity']) > 0 else -value
        for f, sign in factor_keys(instrument(db, p['instrument_id'])):
            e = agg.setdefault(f, {'factor': f, 'kind': f.split(':')[0], 'net': ZERO, 'gross': ZERO, 'positions': 0})
            e['net'] += signed * sign
            e['gross'] += value
            e['positions'] += 1
    rows = sorted(agg.values(), key=lambda e: (e['kind'], -abs(e['net'])))
    for e in rows:
        e['net'], e['gross'] = e['net'].quantize(Decimal('0.01')), e['gross'].quantize(Decimal('0.01'))
    return {'currency': ccy, 'book': mode, 'factors': rows, 'problems': problems}


def ewma_correlation(series: dict[str, list[float]], lam: float = LAMBDA) -> dict[str, dict[str, float]]:
    names = list(series)
    n = min((len(v) for v in series.values()), default=0)
    if n < 2:
        return {a: {b: (1.0 if a == b else None) for b in names} for a in names}
    s = {k: v[-n:] for k, v in series.items()}
    w = [(1 - lam) * lam ** (n - 1 - i) for i in range(n)]
    tw = sum(w)
    mean = {k: sum(wi * x for wi, x in zip(w, v)) / tw for k, v in s.items()}

    def cov(a, b):
        return sum(wi * (x - mean[a]) * (y - mean[b]) for wi, x, y in zip(w, s[a], s[b])) / tw
    var = {k: cov(k, k) for k in names}
    return {a: {b: (1.0 if a == b else (round(cov(a, b) / math.sqrt(var[a] * var[b]), 12) if var[a] > 0 and var[b] > 0 else None))
                for b in names} for a in names}


def correlation(db, mode: str = 'BROKER', tf: str = 'D1', n: int = 250) -> dict:
    from .var import _returns
    held = {}
    for p in portfolio.positions(db, None, mode=mode):
        held.setdefault(p['symbol'], (p['account_id'], p['instrument_id']))
    series, missing = {}, []
    for sym, (aid, iid) in held.items():
        r, problem = _returns(db, aid, iid, tf, n)
        if problem or not r:
            missing.append(sym)
        else:
            series[sym] = r
    common = sorted(set.intersection(*(set(v) for v in series.values()))) if series else []
    aligned = {k: [float(v[t]) for t in common] for k, v in series.items()}
    return {'timeframe': tf, 'observations': len(common), 'lambda': LAMBDA, 'matrix': ewma_correlation(aligned) if len(common) >= 30 else None,
            'note': None if len(common) >= 30 else f'{len(common)} shared returns: at least 30 are needed', 'missing': missing}


# ---------- options ----------

def option_underlying(spot: float, legs: list[dict], linear_units: Decimal = ZERO) -> dict:
    from ..fno.option_math import black76, greeks
    tot = {'delta_units': float(linear_units), 'delta_lots': 0.0, 'gamma_units': 0.0, 'vega': 0.0, 'theta': 0.0}
    for leg in legs:
        q, m = float(leg['quantity']), float(leg['multiplier'])
        g = greeks(leg['kind'], spot, leg['strike'], leg['years'], leg['vol'])
        if g['delta'] is None:
            continue
        tot['delta_units'] += g['delta'] * q * m
        tot['delta_lots'] += g['delta'] * q
        tot['gamma_units'] += g['gamma'] * q * m
        tot['vega'] += g['vega'] * q * m
        tot['theta'] += g['theta'] * q * m
    grid = []
    for sp in SPOT_PCT:
        for vp in VOL_PTS:
            s2 = spot * (1 + sp / 100)
            pnl = float(linear_units) * spot * sp / 100
            for leg in legs:
                v0 = leg['vol']
                pnl += (black76(leg['kind'], s2, leg['strike'], leg['years'], max(v0 + vp / 100, 0.01))
                        - black76(leg['kind'], spot, leg['strike'], leg['years'], v0)) * float(leg['quantity']) * float(leg['multiplier'])
            grid.append({'spot_pct': sp, 'vol_pts': vp, 'pnl': Decimal(str(round(pnl, 2)))})
    return {**{k: round(v, 6) for k, v in tot.items()}, 'grid': grid}


def _legs(db, mode: str, now: datetime, extra: list[dict] | None = None) -> tuple[dict, list]:
    """{underlying: {'spot', 'legs', 'linear_units'}} from positions (+ extra hypothetical rows)."""
    from ..fno.option_math import implied_vol, year_fraction
    rows = [{'account_id': p['account_id'], 'instrument_id': p['instrument_id'], 'quantity': D(p['quantity'])} for p in portfolio.positions(db, None, mode=mode)]
    rows += extra or []
    book, unpriced = {}, []
    for r in rows:
        ins = instrument(db, r['instrument_id'])
        und = ins.get('underlying') or ins['symbol']
        entry = book.setdefault(und, {'legs': [], 'linear_units': ZERO, 'spot': None})
        if entry['spot'] is None:
            u = db.execute('SELECT id FROM cfg_instruments WHERE symbol=%s', (und,)).fetchone()
            uq = live_quote(db, r['account_id'], u['id']) if u else None
            entry['spot'] = float(uq['mid']) if uq else None
        if ins['asset_class'] != 'OPTION':
            entry['linear_units'] += D(r['quantity']) * (D(ins.get('contract_size')) or Decimal(1))
            continue
        q = live_quote(db, r['account_id'], r['instrument_id'])
        if not q or entry['spot'] is None or not ins.get('expiry') or not ins.get('strike'):
            unpriced.append(f"{ins['symbol']}: no option price, underlying price or contract terms")
            continue
        years = year_fraction(now, ins['expiry'])
        vol = implied_vol(ins['option_type'], float(q['mid']), entry['spot'], float(ins['strike']), years)
        if not vol:
            unpriced.append(f"{ins['symbol']}: implied volatility not solvable from its price")
            continue
        entry['legs'].append({'kind': ins['option_type'], 'strike': float(ins['strike']), 'years': years, 'vol': vol, 'quantity': D(r['quantity']),
                              'multiplier': D(ins.get('contract_size')) or Decimal(1), 'symbol': ins['symbol']})
    return book, unpriced


def option_book(db, mode: str = 'BROKER', now: datetime | None = None) -> dict:
    book, unpriced = _legs(db, mode, now or datetime.now(timezone.utc))
    out = []
    for und, e in sorted(book.items()):
        if not e['legs'] or e['spot'] is None:
            continue
        out.append({'underlying': und, 'spot': e['spot'], 'options': len(e['legs']), **option_underlying(e['spot'], e['legs'], e['linear_units'])})
    return {'book': mode, 'underlyings': out, 'unpriced': unpriced}


# ---------- pre-trade ----------

def check(db, order: dict, mode: str, qty: Decimal, now: datetime) -> list[str]:
    """FIRM factor limits and option greek limits after this order (and every working order, as if filled)."""
    limits = db.execute("SELECT kind, factor, value FROM risk_limits WHERE scope='FIRM' AND enabled AND factor IS NOT NULL "
                          "AND tenant_id = (SELECT tenant_id FROM cfg_accounts WHERE id=%s)", (str(order['account_id']),)).fetchall()
    if not limits:
        return []
    from .risk import WORKING_STATES
    ins = instrument(db, order['instrument_id'])
    reasons: list[str] = []
    working = [dict(r) for r in db.execute('SELECT account_id, instrument_id, side, quantity - filled_qty AS rem FROM oms_orders '
                                           'WHERE mode=%s AND state = ANY(%s) AND id IS DISTINCT FROM %s', (mode, list(WORKING_STATES), order.get('id'))).fetchall()]
    working.append({'account_id': order['account_id'], 'instrument_id': order['instrument_id'], 'side': order['side'], 'rem': qty})
    keys = {f for f, _s in factor_keys(ins)}
    flim = [l for l in limits if l['kind'] in FACTOR_LIMITS and l['factor'] in keys]
    if flim:
        ex = exposures(db, mode)
        if ex['currency'] is None:
            return ex['problems']
        now_f = {e['factor']: e for e in ex['factors']}
        up: dict[str, Decimal] = {}
        down: dict[str, Decimal] = {}
        added: dict[str, Decimal] = {}
        for w in working:
            wi = instrument(db, w['instrument_id'])
            q = live_quote(db, w['account_id'], w['instrument_id'])
            rate = fx_rate(db, wi.get('quote_currency'), ex['currency'])
            if q is None or rate is None:
                reasons.append(f"VALUATION_INCOMPLETE: a working order in {wi.get('symbol')} cannot be valued in {ex['currency']} for factor limits")
                continue
            value = D(w['rem']) * q['mid'] * (D(wi.get('contract_size')) or Decimal(1)) * rate
            for f, sign in factor_keys(wi):
                c = value * sign * (1 if w['side'] == 'BUY' else -1)
                (up if c > 0 else down)[f] = (up if c > 0 else down).get(f, ZERO) + abs(c)
                added[f] = added.get(f, ZERO) + value
        for l in flim:
            f = l['factor']
            net, gross = D(now_f.get(f, {}).get('net')) or ZERO, D(now_f.get(f, {}).get('gross')) or ZERO
            after = max(abs(net + up.get(f, ZERO)), abs(net - down.get(f, ZERO))) if l['kind'] == 'MAX_FACTOR_NET' else gross + added.get(f, ZERO)
            if after > D(l['value']):
                reasons.append(f"{l['kind']} {f}: {after.quantize(Decimal('0.01'))} {ex['currency']} after this order and working orders, above {D(l['value']).normalize()}")
    und = ins.get('underlying') or ins['symbol']
    glim = [l for l in limits if l['kind'] in GREEK_LIMITS and l['factor'] == f'UNDERLYING:{und}']
    if glim:
        extra = [{'account_id': w['account_id'], 'instrument_id': w['instrument_id'], 'quantity': D(w['rem']) * (1 if w['side'] == 'BUY' else -1)}
                 for w in working if (instrument(db, w['instrument_id']).get('underlying') or instrument(db, w['instrument_id'])['symbol']) == und]
        book, unpriced = _legs(db, mode, now, extra)
        e = book.get(und)
        if not e or e['spot'] is None:
            return reasons + [f'OPTION_RISK_UNKNOWN: {und} has no price, so its greek limits cannot be checked']
        if unpriced:
            return reasons + ['OPTION_RISK_INCOMPLETE: ' + '; '.join(unpriced[:3])]
        g = option_underlying(e['spot'], e['legs'], e['linear_units'])
        for l in glim:
            v = {'MAX_OPTION_DELTA': g['delta_units'], 'MAX_OPTION_GAMMA': g['gamma_units'], 'MAX_OPTION_VEGA': g['vega']}[l['kind']]
            if abs(v) > float(l['value']):
                reasons.append(f"{l['kind']} {und}: {round(v, 2)} after this order and working orders, above {D(l['value']).normalize()}")
    return reasons
