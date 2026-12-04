"""Expected-value optimiser: which option trade has the best risk-adjusted value after Indian costs (release 1.0.0).

Why it exists: a contract that "looks good" (cheap IV, nice build-up) can still lose on average once time decay, the
bid/ask spread, STT and charges are paid. The professional question is: over the forecast distribution of the index and
of IV at the holding horizon, which structure — a call or put, a debit or credit spread, a straddle, an iron condor —
has the highest expected profit per rupee at risk, after every cost? This module answers it for every candidate.
Purpose: `rank(snap, spec, fc, s, on)` → candidates with expected value per lot, probability of profit, max loss (exact at
expiry for defined risk; a stress loss for naked legs), costs, position greeks, exit levels and why each lost; the best
one sized to the desk's budget, or WAIT with the reason.
Responsibilities: candidate generation from the desk's allowed structures (naked selling only when "defined risk only" is
off), entry at the side of the quote we would pay (ask to buy, bid to sell), exit at the model price less half the spread
and the slippage ticks, a 41-point normal grid with IV moved by the forecast, charges from fno.costs at the trade date.
Must never: send an order, read the clock or the database, return a rupee figure as binary float (Decimal strings,
rounded to the paisa / tick), or rank a candidate whose legs have no price or IV (it is listed with the reason).
Dependencies: fno.option_math (Black-76, greeks), fno.costs, fno.forecast output, fno.options_engine.Settings.
Consumers: oc_api /intel, fno.signals (the chosen trade is stored with the signal), the cockpit's trade ticket.
Architectural position: pure domain logic over one stored read.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from statistics import NormalDist

from pydantic import BaseModel, ConfigDict, Field

from . import costs as fc
from . import option_math as om
from .features import TRADING_MIN_PER_YEAR

MIN_PER_YEAR = 365 * 24 * 60
GRID = [i / 5 for i in range(-20, 21)]   # z from −4 to +4 in 0.2 steps
_W = [NormalDist().pdf(z) for z in GRID]
WEIGHTS = [w / sum(_W) for w in _W]
DIRECTIONAL = {'LONG_CALL': 1, 'BULL_CALL_SPREAD': 1, 'BULL_PUT_SPREAD': 1, 'SHORT_PUT': 1,
               'LONG_PUT': -1, 'BEAR_PUT_SPREAD': -1, 'BEAR_CALL_SPREAD': -1, 'SHORT_CALL': -1}
LABEL = {'LONG_CALL': 'Buy call', 'LONG_PUT': 'Buy put', 'BULL_CALL_SPREAD': 'Bull call spread (debit)', 'BEAR_PUT_SPREAD': 'Bear put spread (debit)',
         'BULL_PUT_SPREAD': 'Bull put spread (credit)', 'BEAR_CALL_SPREAD': 'Bear call spread (credit)', 'LONG_STRADDLE': 'Long straddle',
         'LONG_STRANGLE': 'Long strangle', 'IRON_CONDOR': 'Iron condor', 'SHORT_STRADDLE': 'Short straddle', 'SHORT_STRANGLE': 'Short strangle',
         'SHORT_PUT': 'Sell put', 'SHORT_CALL': 'Sell call'}
NAKED = {'SHORT_PUT', 'SHORT_CALL', 'SHORT_STRADDLE', 'SHORT_STRANGLE'}


class IntelSettings(BaseModel):
    """The cockpit's intelligence settings (stored in the desk config under processing.options.intel)."""
    model_config = ConfigDict(extra='forbid')
    enabled: bool = True
    horizon_min: int = Field(60, ge=5, le=375)          # the holding horizon the forecast and the value are measured over
    strikes_around: int = Field(8, ge=2, le=30)          # candidates: ATM ± this many strikes
    brokerage_per_order: Decimal = Field(Decimal('20'), ge=0, le=1000)
    slippage_ticks: int = Field(1, ge=0, le=50)          # beyond half the spread, on exit
    min_ev: Decimal = Field(Decimal('0'), ge=-100000)     # ₹ per lot after costs; below: not traded
    min_prob_edge: float = Field(0.55, ge=0.5, le=0.95)  # directional trades need p(up) ≥ this (or ≤ 1 − this)
    top_n: int = Field(3, ge=1, le=10)
    use_calibration: bool = True
    min_samples: int = Field(200, ge=30, le=100000)      # labelled signals before calibration replaces the prior
    record_shadow: bool = True                           # the scheduler stores a shadow signal on every read (the learning data)
    trade_through_events: bool = False                  # 1.1.0: off: no new trade while a high/medium event is inside the horizon
    model: str = Field('prior-v1', pattern=r'^(prior-v1|logit-v1|sklearn-gbm|auto)$')   # 1.1.0: which model drives decisions (fno.models)


def _f(v) -> float | None:
    try:
        x = None if v is None else float(v)
        return x if x is not None and math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _q(v: float, tick: Decimal) -> Decimal:
    return ((Decimal(str(v)) / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP) * tick) if v is not None else Decimal(0)


def _r(v: float) -> Decimal:
    return Decimal(str(round(v, 2))).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


class _Quote:
    __slots__ = ('kind', 'k', 'bid', 'ask', 'mid', 'iv', 'oi', 'spread_pct', 'greeks')

    def __init__(self, kind: str, k: float, s: dict):
        self.kind, self.k = kind, k
        self.bid, self.ask, ltp = _f(s.get('bid')), _f(s.get('ask')), _f(s.get('ltp'))
        ok = self.bid and self.ask and self.ask >= self.bid > 0
        self.mid = (self.bid + self.ask) / 2 if ok else ltp
        self.spread_pct = (self.ask - self.bid) / self.mid * 100 if ok and self.mid else None
        cg = s.get('corei') or {}
        bg = s.get('broker') or {}
        self.iv = _f(cg.get('iv')) or _f(bg.get('iv'))
        self.oi = _f(s.get('oi')) or 0.0
        self.greeks = {g: _f(cg.get(g)) if _f(cg.get(g)) is not None else _f(bg.get(g)) for g in ('delta', 'gamma', 'theta', 'vega')}

    def pay(self, side: int) -> float | None:   # +1 buy (we pay the ask), −1 sell (we receive the bid)
        if side > 0:
            return self.ask if self.ask and self.spread_pct is not None else self.mid
        return self.bid if self.bid and self.spread_pct is not None else self.mid

    def half_spread(self) -> float:
        return (self.ask - self.bid) / 2 if self.spread_pct is not None else (self.mid or 0) * 0.005


def _legs(st: str, ks: list[float], i: int, w: int, atm_i: int) -> list[tuple[str, float, int]] | None:
    """(kind, strike, +1 buy / −1 sell) of structure `st` anchored at strike index i."""
    def k(j):
        return ks[j] if 0 <= j < len(ks) else None
    a = k(i)
    if a is None:
        return None
    if st == 'LONG_CALL':
        return [('CE', a, 1)]
    if st == 'LONG_PUT':
        return [('PE', a, 1)]
    if st == 'SHORT_CALL':
        return [('CE', a, -1)]
    if st == 'SHORT_PUT':
        return [('PE', a, -1)]
    if st == 'BULL_CALL_SPREAD':
        b = k(i + w)
        return b and [('CE', a, 1), ('CE', b, -1)]
    if st == 'BEAR_PUT_SPREAD':
        b = k(i - w)
        return b and [('PE', a, 1), ('PE', b, -1)]
    if st == 'BULL_PUT_SPREAD':
        b = k(i - w)
        return b and [('PE', b, 1), ('PE', a, -1)]
    if st == 'BEAR_CALL_SPREAD':
        b = k(i + w)
        return b and [('CE', b, 1), ('CE', a, -1)]
    if st in ('LONG_STRADDLE', 'SHORT_STRADDLE'):
        sg = 1 if st == 'LONG_STRADDLE' else -1
        return [('CE', a, sg), ('PE', a, sg)] if i == atm_i else None
    if st in ('LONG_STRANGLE', 'SHORT_STRANGLE'):   # i = steps out from ATM on both sides
        n = i - atm_i
        if n < 1:
            return None
        c, p = k(atm_i + n), k(atm_i - n)
        sg = 1 if st == 'LONG_STRANGLE' else -1
        return c and p and [('CE', c, sg), ('PE', p, sg)]
    if st == 'IRON_CONDOR':
        n = i - atm_i
        if n < 1:
            return None
        sc, sp, lc, lp = k(atm_i + n), k(atm_i - n), k(atm_i + n + w), k(atm_i - n - w)
        return sc and sp and lc and lp and [('PE', lp, 1), ('CE', lc, 1), ('PE', sp, -1), ('CE', sc, -1)]
    return None


def _expiry_payoff(legs, prices, s: float) -> float:
    return sum(sg * (max(0.0, (s - k) if kind == 'CE' else (k - s)) - px) for (kind, k, sg), px in zip(legs, prices))


def rank(snap: dict, spec: dict, fc_out: dict, s, on: date, held: list[str] | None = None) -> dict:
    """Every allowed candidate valued over the forecast; `s` is options_engine.Settings (with .intel and .selector)."""
    it: IntelSettings = s.intel
    sel = s.selector
    held = list(held or [])
    rows = snap.get('rows') or []
    m = (snap.get('intel') or {}).get('metrics') or {}
    spot = _f(snap.get('spot')) or _f(m.get('spot'))
    fwd = _f(snap.get('forward')) or _f(m.get('forward')) or spot
    lot = Decimal(str(spec.get('lot_size') or 0))
    tick = Decimal(str(spec.get('tick_size') or '0.05'))
    exch = 'BSE' if snap['underlying'] in ('SENSEX', 'BANKEX', 'SENSEX50') else 'NSE'
    dist = fc_out.get('distribution')
    base = {'candidates': [], 'chosen': None, 'evaluated': 0, 'lot_size': str(lot), 'horizon_min': it.horizon_min, 'exchange': exch}
    if not it.enabled:
        return {**base, 'decision': 'WAIT', 'held': held + ['INTEL_OFF']}
    if not (spot and fwd and rows and lot and dist):
        return {**base, 'decision': 'WAIT', 'held': held + ['DATA: spot, chain rows, lot size or ATM IV missing — no distribution to value against']}
    quotes: dict[tuple[str, float], _Quote] = {}
    for x in rows:
        k = _f(x.get('strike'))
        for kind in ('CE', 'PE'):
            sd = x.get(kind.lower())
            if k is not None and sd:
                quotes[(kind, k)] = _Quote(kind, k, sd)
    ks = sorted({k for _, k in quotes})
    atm_i = min(range(len(ks)), key=lambda j: abs(ks[j] - spot))
    t = om.year_fraction(snap['taken_at'], snap['expiry'])
    # 1.1.0: one time scale for the index and the options — a session hour consumes the variance of 1/94,500 of a year (trading
    # time), the same σ the forecast spreads the index over, so a fair price under a neutral forecast has no edge
    h = it.horizon_min / TRADING_MIN_PER_YEAR
    t_exit = max(t - h, 0.0)
    sig, mu = dist['sigma'], dist['mean']
    dv = (fc_out.get('iv_change_expected') or 0.0) / 100
    slip = float(tick) * it.slippage_ticks
    scen = [spot + mu + z * sig for z in GRID]
    allowed = [st for st in s.allowed if st in LABEL]
    out = []
    for st in allowed:
        if st in NAKED and s.defined_risk_only:
            continue
        lo, hi = max(0, atm_i - it.strikes_around), min(len(ks) - 1, atm_i + it.strikes_around)
        anchors = range(lo, hi + 1) if st not in ('LONG_STRANGLE', 'SHORT_STRANGLE', 'IRON_CONDOR') else range(atm_i + 1, hi + 1)
        for i in anchors:
            legs = _legs(st, ks, i, s.wing_steps, atm_i)
            if not legs:
                continue
            qs = [quotes.get((kind, k)) for kind, k, _ in legs]
            why_out = []
            if any(q is None for q in qs):
                continue
            for q in qs:
                if q.mid is None or q.iv is None:
                    why_out.append(f'{q.k:g} {q.kind}: no price or IV')
                elif q.spread_pct is not None and q.spread_pct > sel.max_spread_pct:
                    why_out.append(f'{q.k:g} {q.kind}: spread {q.spread_pct:.1f}% > {sel.max_spread_pct:g}%')
                elif q.oi < sel.min_oi:
                    why_out.append(f'{q.k:g} {q.kind}: OI {q.oi:,.0f} < {sel.min_oi:,}')
                else:   # value each leg at the IV its own mid implies, so a scenario with no move returns the market price (no "edge" from a stale or broker IV)
                    iv_mid = om.implied_vol(q.kind, q.mid, fwd, q.k, t)
                    if iv_mid is None:
                        why_out.append(f'{q.k:g} {q.kind}: no IV implied by its price {q.mid:.2f}')
                    else:
                        q.iv = iv_mid * 100
            legs_pub = [{'kind': kind, 'strike': (str(int(k)) if float(k).is_integer() else str(k)), 'side': 'BUY' if sg > 0 else 'SELL'} for kind, k, sg in legs]
            if why_out:
                out.append({'structure': st, 'label': LABEL[st], 'legs': legs_pub, 'excluded': why_out})
                continue
            entry = [q.pay(sg) for q, (_, _, sg) in zip(qs, legs)]
            net_entry = sum(sg * px for px, (_, _, sg) in zip(entry, legs))   # + debit paid, − credit received (per unit)
            pnl = []
            for st_px in scen:
                f2 = fwd + (st_px - spot)
                v = 0.0
                for q, (kind, k, sg) in zip(qs, legs):
                    val = om.black76(kind, f2, k, t_exit, max(0.005, q.iv / 100 + dv)) if t_exit > 0 else max(0.0, (f2 - k) if kind == 'CE' else (k - f2))
                    exit_px = max(0.0, val - (q.half_spread() + slip) * sg)   # we sell what we bought below the model, buy back above it
                    v += sg * exit_px
                pnl.append(v - net_entry)
            ev_unit = sum(w * p for w, p in zip(WEIGHTS, pnl))
            # costs per lot at the median exit
            mid_exit = [max(0.0, om.black76(kind, fwd + mu, k, t_exit, max(0.005, q.iv / 100 + dv)) if t_exit > 0 else 0.0) for q, (kind, k, _) in zip(qs, legs)]
            buy_t = sum(px for px, (_, _, sg) in zip(entry, legs) if sg > 0) + sum(px for px, (_, _, sg) in zip(mid_exit, legs) if sg < 0)
            sell_t = sum(px for px, (_, _, sg) in zip(entry, legs) if sg < 0) + sum(px for px, (_, _, sg) in zip(mid_exit, legs) if sg > 0)
            ch = fc.charges(_r(buy_t * float(lot)), _r(sell_t * float(lot)), 2 * len(legs), exch, snap['underlying'], on, it.brokerage_per_order)
            cost_lot = Decimal(ch['total'])
            ev_lot = _r(ev_unit * float(lot)) - cost_lot
            cost_unit = float(cost_lot) / float(lot)
            pop = sum(w for w, p in zip(WEIGHTS, pnl) if p - cost_unit > 0)
            # max loss: exact at expiry for defined risk (wide grid), the 1-in-100 scenario for naked legs
            if st in NAKED:
                worst = min(pnl[GRID.index(-2.4)], pnl[GRID.index(2.4)])
                max_loss_unit, defined = max(0.0, -worst) * 1.5, False
            else:
                lo_s, hi_s = min(k for _, k, _ in legs) * 0.5, max(k for _, k, _ in legs) * 1.5
                grid = [lo_s + (hi_s - lo_s) * j / 400 for j in range(401)] + [k for _, k, _ in legs]
                max_loss_unit, defined = max(0.0, -min(_expiry_payoff(legs, entry, x) for x in grid)), True
            max_loss_lot = _r(max_loss_unit * float(lot)) + cost_lot
            risk = float(max_loss_lot) or 1.0
            gre = {g: sum(sg * (q.greeks[g] or 0.0) for q, (_, _, sg) in zip(qs, legs)) * float(lot) for g in ('delta', 'gamma', 'theta', 'vega')}
            out.append({'structure': st, 'label': LABEL[st], 'legs': legs_pub, 'excluded': [],
                        'net_entry': str(_q(abs(net_entry), tick)), 'debit': net_entry > 0,
                        'ev_lot': str(ev_lot), 'ev_per_risk': round(float(ev_lot) / risk, 4), 'pop': round(pop, 4),
                        'max_loss_lot': str(max_loss_lot), 'defined_risk': defined, 'costs_lot': ch,
                        'greeks_lot': {g: round(v, 4) for g, v in gre.items()},
                        'direction': DIRECTIONAL.get(st, 0), '_pnl': pnl, '_qs': qs, '_legs': legs, '_entry': entry})
    base['evaluated'] = sum(1 for c in out if not c['excluded'])
    ok = sorted((c for c in out if not c['excluded']), key=lambda c: -c['ev_per_risk'])
    p = fc_out.get('p_up') or 0.5
    for c in ok:
        why = []
        if Decimal(c['ev_lot']) < it.min_ev:
            why.append(f'expected value ₹{c["ev_lot"]} per lot after ₹{c["costs_lot"]["total"]} costs is below ₹{it.min_ev}')
        d = c['direction']
        if d and ((d > 0 and p < it.min_prob_edge) or (d < 0 and p > 1 - it.min_prob_edge)):
            why.append(f'p(up) {p:.2f} does not reach {it.min_prob_edge:.2f} for a {"bullish" if d > 0 else "bearish"} trade')
        c['why_not'] = why
    top = [c for c in ok if not c['why_not']]
    ranked = top + [c for c in ok if c['why_not']]
    base['candidates'] = [{k: v for k, v in c.items() if not k.startswith('_')} for c in ranked[:max(it.top_n, 12)]]
    seen: dict = {}
    for c in ranked:   # the best of each structure, so "why not a condor?" is always answered
        seen.setdefault(c['structure'], {k: c[k] for k in ('structure', 'label', 'legs', 'ev_lot', 'ev_per_risk', 'pop', 'max_loss_lot', 'defined_risk', 'why_not')})
    base['by_structure'] = list(seen.values())
    base['excluded'] = [{k: v for k, v in c.items() if not k.startswith('_')} for c in out if c['excluded']][:20]
    if not top:
        reason = ok[0]['why_not'][0] if ok else 'no candidate has priced, liquid legs'
        return {**base, 'decision': 'WAIT', 'held': held + [f'NO_EDGE: {reason}']}
    best = top[0]
    # exits from the forecast: target / stop where the index reaches its favourable / adverse quantile, valued at half the horizon
    d = best['direction'] or (1 if p >= 0.5 else -1)
    t_half = max(t - h / 2, 0.0)

    def value_at(sx: float) -> float:
        f2 = fwd + (sx - spot)
        return sum(sg * (om.black76(kind, f2, k, t_half, max(0.005, q.iv / 100 + dv / 2)) if t_half > 0 else max(0.0, (f2 - k) if kind == 'CE' else (k - f2)))
                   for q, (kind, k, sg) in zip(best['_qs'], best['_legs']))
    neutral = best['direction'] == 0
    if neutral:   # straddle / condor: exit on a move to either 10% / 90% quantile, or take the forecast median value
        adverse = [spot + mu + sig * NormalDist().inv_cdf(q) for q in (0.1, 0.9)]
        vals = [value_at(x) for x in adverse]
        stop_v = min(vals) if best['debit'] else max(vals)
        tgt_v = value_at(spot + mu)
        idx_t, idx_s = spot + mu, adverse
    else:
        idx_t = spot + mu + d * sig * 0.67
        idx_s = spot + mu - d * sig * 1.28
        tgt_v, stop_v = value_at(idx_t), value_at(idx_s)
    entry_net = Decimal(best['net_entry'])
    max_loss_lot = Decimal(best['max_loss_lot'])
    lots = int(min(Decimal(s.max_lots), (s.max_loss / max_loss_lot).to_integral_value(rounding=ROUND_DOWN))) if max_loss_lot > 0 else 0
    chosen = {k: v for k, v in best.items() if not k.startswith('_')}
    chosen.update(entry=str(entry_net), target_value=str(_q(abs(tgt_v), tick)), stop_value=str(_q(abs(stop_v), tick)),
                  index_target=round(idx_t, 2) if not isinstance(idx_t, list) else None,
                  index_stop=round(idx_s, 2) if not isinstance(idx_s, list) else [round(x, 2) for x in idx_s],
                  time_exit_min=it.horizon_min, lots=lots, qty=str(lot * lots),
                  max_loss_rupees=str(max_loss_lot * lots), ev_rupees=str(Decimal(best['ev_lot']) * lots),
                  exit_rule=(f'exit at {"value ≥" if best["debit"] else "value ≤"} {_q(abs(tgt_v), tick)} (target), '
                             f'{"value ≤" if best["debit"] else "value ≥"} {_q(abs(stop_v), tick)} (stop), or after {it.horizon_min} min; '
                             f'no later than {s.time_exit} IST'))
    if lots < 1:
        return {**base, 'chosen': chosen, 'decision': 'WAIT', 'held': held + [f'BUDGET: one lot can lose ₹{max_loss_lot} > ₹{s.max_loss}']}
    return {**base, 'chosen': chosen, 'decision': 'HOLD' if held else 'PLAN', 'held': held}
