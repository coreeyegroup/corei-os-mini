"""Contract selector — which option to buy or sell (CE or PE, which strike), with entry, stop and target on its premium (0.93.0; selling 0.97.0).

Why it exists: the desk's intelligence (market and signal intelligence, strategies, engine, option chain score) says where
the index is going; the trader still has to choose the contract. This module ranks every call or put near the money on
its own data — premium, bid/ask, volume, OI and its change, IV, the four greeks, build-up and the premium's trend over the
stored reads — and turns the best one into a plan: entry at the premium, stop and target repriced (Black-76) at the index
levels the view implies, a reward/risk gate and a lot count sized on the rupee risk.
Purpose: `select(snap, recent, spec, s, now, engine_score)` → side, ranked candidates with every component and reason,
the chosen contract, its levels and decision (PLAN / HOLD / WAIT). Selling (0.97.0): in a bull view the put is written
(a bear view: the call), receiving the bid; scores are mirrored (falling premium, rich IV, decay and writers adding count
for it); the stop is above the entry, sized on the stop (the loss has no cap), and refused while "defined risk only" is on.
Responsibilities: filters (moneyness band, premium, spread, volume, OI, delta), six scored components with editable
weights, premium levels tied to index levels, sizing by risk, the desk's gates (data quality, read age, time of day).
Must never: send or stage an order, use the machine clock for market logic (prices and times come from the read; `now`
only measures read age), use binary float for a rupee amount it returns (model values are float, every returned price,
rupee figure and lot count is a Decimal rounded to the tick), or present a model estimate as a certainty.
Dependencies: fno.option_math (Black-76, year fraction), fno.options_engine (Settings, direction, vol_view, gates).
Consumers: oc_api (/api/oc/select), the Options desk's processing step 9 and its F&O output.
Architectural position: pure domain logic over one stored read and the reads before it; no database access.
"""
from __future__ import annotations

import math
from datetime import datetime
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import option_math as om

COMPONENTS = ('edge', 'flow', 'trend', 'iv', 'liquidity', 'theta')
LABELS = {'edge': 'Expected gain on the move', 'flow': 'OI flow (build-up)', 'trend': 'Premium trend', 'iv': 'IV value',
          'liquidity': 'Liquidity', 'theta': 'Time decay'}
BULLISH_TAGS = {'LONG_BUILDUP': 60, 'SHORT_COVERING': 100, 'SHORT_BUILDUP': -80, 'LONG_UNWINDING': -50}
WRITER_TAGS = {'SHORT_BUILDUP': 80, 'LONG_UNWINDING': 50, 'LONG_BUILDUP': -60, 'SHORT_COVERING': -100}   # 0.97.0: confirm a sold leg


class Weights(BaseModel):
    model_config = ConfigDict(extra='forbid')
    edge: float = Field(30, ge=0, le=100)
    flow: float = Field(20, ge=0, le=100)
    trend: float = Field(20, ge=0, le=100)
    iv: float = Field(10, ge=0, le=100)
    liquidity: float = Field(15, ge=0, le=100)
    theta: float = Field(5, ge=0, le=100)


class SelectorSettings(BaseModel):
    """Contract selection for buying one call or put (stored in the desk config under processing.options.selector)."""
    model_config = ConfigDict(extra='forbid')
    enabled: bool = True
    mode: Literal['BUY', 'SELL', 'AUTO'] = 'BUY'     # 0.97.0: SELL writes the option the view says expires cheaper; AUTO sells when the volatility view is SELL
    sell_delta_min: float = Field(0.15, ge=0.01, le=0.99)   # a sold leg sits further out of the money than a bought one
    sell_delta_max: float = Field(0.35, ge=0.01, le=0.99)
    sell_stop_pct: float = Field(60, gt=0, le=300)   # a sold leg's stop: the premium rises by at most this % (and at the index stop level)
    strikes_around: int = Field(6, ge=1, le=30)      # candidates: ATM ± this many strikes
    min_premium: Decimal = Field(Decimal('10'), ge=0)
    max_premium: Decimal = Field(Decimal('1000'), gt=0)
    max_spread_pct: float = Field(3.0, gt=0, le=50)  # (ask − bid) / mid, %
    min_volume: int = Field(1000, ge=0)
    min_oi: int = Field(10000, ge=0)
    delta_min: float = Field(0.30, ge=0.01, le=0.99)
    delta_max: float = Field(0.65, ge=0.01, le=0.99)
    hold_minutes: int = Field(60, ge=5, le=60 * 24 * 5)   # the horizon the move and the time decay are measured over
    target_sigma: float = Field(1.5, gt=0, le=6)     # target: this many σ of the index over the horizon (capped at the wall)
    stop_sigma: float = Field(0.75, gt=0, le=6)      # stop: this many σ against the view
    use_walls: bool = True                           # cap the target at the opposite OI wall
    max_sl_pct: float = Field(35, gt=0, le=90)       # the stop never risks more than this % of the premium
    min_rr: float = Field(1.5, ge=0, le=20)
    lookback_reads: int = Field(10, ge=2, le=200)    # reads the trend and the short OI change are measured over
    avoid_rich_iv: bool = True                       # hold a buy when the volatility view says sell premium
    size_on: Literal['PREMIUM', 'STOP'] = 'PREMIUM'  # PREMIUM: the whole premium paid is the max loss (a gap can jump the stop); STOP: entry − stop
    weights: Weights = Field(default_factory=Weights)


def _f(v) -> float | None:
    try:
        x = None if v is None else float(v)
        return x if x is None or math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _clamp(x: float, lo: float = -100.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def _tick(v: float, tick: Decimal, down: bool = False) -> Decimal:
    q = (Decimal(str(v)) / tick).quantize(Decimal(1), rounding=ROUND_DOWN if down else ROUND_HALF_UP)
    return max(q * tick, tick)


def _mid(s: dict) -> float | None:
    b, a, l_ = _f(s.get('bid')), _f(s.get('ask')), _f(s.get('ltp'))
    return (a + b) / 2 if b and a and a >= b > 0 else l_


def _g(s: dict, k: str) -> float | None:
    v = _f((s.get('corei') or {}).get(k))
    return v if v is not None else _f((s.get('broker') or {}).get(k))


def _series(recent: list[dict], k: float, kind: str) -> list[tuple[float, float | None, float | None]]:
    """(premium, oi, volume) of one contract over the reads, oldest first."""
    out = []
    for r in recent:
        for x in r.get('rows') or []:
            if _f(x.get('strike')) == k and x.get(kind):
                s = x[kind]
                p = _mid(s)
                if p is not None:
                    out.append((p, _f(s.get('oi')), _f(s.get('volume'))))
                break
    return out


def _slope_pct(ps: list[float]) -> float | None:
    """Least-squares slope of the premium per read, as % of its mean (positive: rising)."""
    n = len(ps)
    if n < 3:
        return None
    mx, my = (n - 1) / 2, sum(ps) / n
    den = sum((i - mx) ** 2 for i in range(n))
    return None if not den or not my else sum((i - mx) * (p - my) for i, p in enumerate(ps)) / den / my * 100


def _reprice(kind: str, f: float, k: float, t: float, vol: float, f_new: float, dt: float) -> float:
    return om.black76(kind, f_new, k, max(t - dt, 1.0 / (365 * 24 * 60)), vol)


def select(snap: dict, recent: list[dict], spec: dict, s, now: datetime, engine_score: float | None = None) -> dict:
    """Rank the calls (bull view) or puts (bear view) near the money and plan the best one. `s` is options_engine.Settings."""
    from . import options_engine as oe   # the desk's own direction, volatility view and gates (one source of truth)

    sel: SelectorSettings = s.selector
    intel = snap.get('intel') or {}
    m, lv = intel.get('metrics') or {}, intel.get('levels') or {}
    rows = snap.get('rows') or []
    spot = _f(snap.get('spot')) or _f(m.get('spot'))
    fwd = _f(snap.get('forward')) or _f(m.get('forward')) or spot
    taken = snap['taken_at']
    t = om.year_fraction(taken, snap['expiry'])
    side, dscore, why_d = oe.direction(intel, engine_score, s)
    view, why_v = oe.vol_view(m, s)
    held = oe.gates(snap, intel, s, now, snap['expiry'])
    lot = Decimal(str(spec.get('lot_size') or 0))
    tick = Decimal(str(spec.get('tick_size') or '0.05'))
    atm_iv = _f(m.get('atm_iv'))
    base = {'underlying': snap['underlying'], 'expiry': snap['expiry'], 'snapshot_id': str(snap['id']), 'taken_at': taken, 'spot': spot,
            'direction': side, 'direction_score': dscore, 'vol_view': view, 'reasons': why_d + why_v, 'held': held, 'lot_size': str(lot),
            'reads_used': len(recent), 'candidates': [], 'chosen': None, 'mode': sel.mode}
    if not sel.enabled:
        return {**base, 'decision': 'WAIT', 'held': held + ['SELECTOR_OFF']}
    if side == 'NEUTRAL':
        return {**base, 'decision': 'WAIT', 'reasons': base['reasons'] + ['neutral view: no single call or put to buy (see step 8 for structures)']}
    if not spot or not fwd or not rows or not lot:
        return {**base, 'decision': 'WAIT', 'held': held + ['DATA: spot, chain rows or lot size missing']}
    selling = sel.mode == 'SELL' or (sel.mode == 'AUTO' and view == 'SELL')
    # buying: the call in a bull view, the put in a bear view; selling: the put in a bull view (it decays and the index moves away), the call in a bear view
    kind = ('CE' if side == 'BULL' else 'PE') if not selling else ('PE' if side == 'BULL' else 'CE')
    key = kind.lower()
    sgn = 1 if side == 'BULL' else -1
    if not selling and sel.avoid_rich_iv and view == 'SELL':
        held = held + ['RICH_IV: the volatility view says sell premium; buying now pays for rich IV (turn off "avoid rich IV" or choose Sell / Auto)']
    if selling and s.defined_risk_only:
        held = held + ['NAKED_SELL: a single sold option has no defined loss; turn off "defined risk only" (step 8) to allow it, or use a spread']
    if selling and view == 'BUY':
        held = held + ['CHEAP_IV: the volatility view says buy premium; selling now collects little']
    dmin, dmax = (sel.sell_delta_min, sel.sell_delta_max) if selling else (sel.delta_min, sel.delta_max)
    # the index move the view implies over the horizon, and the levels it maps to
    vol = (atm_iv or 15.0) / 100.0
    sigma = spot * vol * math.sqrt(sel.hold_minutes / (365 * 24 * 60))
    tgt_move = sel.target_sigma * sigma
    wall = _f(lv.get('call_wall' if side == 'BULL' else 'put_wall'))
    capped = False
    if sel.use_walls and wall and (wall - spot) * sgn > 0 and abs(wall - spot) < tgt_move:
        tgt_move, capped = abs(wall - spot), True
    u_target, u_stop = spot + sgn * tgt_move, spot - sgn * sel.stop_sigma * sigma
    dt = sel.hold_minutes / (365 * 24 * 60)
    strikes = sorted({_f(x.get('strike')) for x in rows if _f(x.get('strike')) is not None})
    atm = min(strikes, key=lambda k: abs(k - spot))
    i0 = strikes.index(atm)
    band = set(strikes[max(0, i0 - sel.strikes_around): i0 + sel.strikes_around + 1])
    past = recent[-sel.lookback_reads:]
    cands, w = [], sel.weights
    for x in rows:
        k = _f(x.get('strike'))
        sd = x.get(key)
        if k not in band or not sd:
            continue
        prem = _mid(sd)
        b, a = _f(sd.get('bid')), _f(sd.get('ask'))
        vol_k, oi, poi = _f(sd.get('volume')) or 0.0, _f(sd.get('oi')) or 0.0, _f(sd.get('prev_oi'))
        iv = _g(sd, 'iv')
        dlt, gam, th, vg = _g(sd, 'delta'), _g(sd, 'gamma'), _g(sd, 'theta'), _g(sd, 'vega')
        out = []
        if prem is None:
            out.append('no price')
        else:
            if prem < float(sel.min_premium):
                out.append(f'premium {prem:.2f} < {sel.min_premium}')
            if prem > float(sel.max_premium):
                out.append(f'premium {prem:.2f} > {sel.max_premium}')
        spread = (a - b) / ((a + b) / 2) * 100 if b and a and a >= b > 0 else None
        if spread is not None and spread > sel.max_spread_pct:
            out.append(f'spread {spread:.1f}% > {sel.max_spread_pct:g}%')
        if vol_k < sel.min_volume:
            out.append(f'volume {vol_k:,.0f} < {sel.min_volume:,}')
        if oi < sel.min_oi:
            out.append(f'OI {oi:,.0f} < {sel.min_oi:,}')
        if dlt is not None and not (dmin <= abs(dlt) <= dmax):
            out.append(f'delta {abs(dlt):.2f} outside {dmin:g}–{dmax:g}')
        if iv is None or dlt is None:
            out.append('no IV or greeks')
        row = {'strike': k, 'kind': kind, 'premium': prem, 'bid': b, 'ask': a, 'spread_pct': None if spread is None else round(spread, 2),
               'volume': vol_k, 'oi': oi, 'oi_chg_day': None if poi is None else oi - poi, 'iv': iv, 'delta': dlt, 'gamma': gam, 'theta': th,
               'vega': vg, 'buildup': sd.get('buildup'), 'excluded': out}
        if out:
            cands.append(row)
            continue
        ser = _series(past, k, key)
        ps = [p for p, _, _ in ser] + ([prem] if not ser or ser[-1][0] != prem else [])
        oi0 = next((o for _, o, _ in ser if o is not None), None)
        oi_chg_short = None if oi0 is None else oi - oi0
        p0 = ps[0] if len(ps) > 1 else None
        # 1 edge: Black-76 repriced at the target index level after the horizon, against the premium paid (mid + half the spread)
        pay = (b if b and spread is not None else prem) if selling else (a if a and spread is not None else prem)   # a seller receives the bid
        p_tgt = _reprice(kind, fwd, k, t, iv / 100, fwd + (u_target - spot), dt)
        p_stp = _reprice(kind, fwd, k, t, iv / 100, fwd + (u_stop - spot), dt)
        edge_pct = ((pay - p_tgt) if selling else (p_tgt - pay)) / pay * 100 if pay else 0.0
        c_edge = _clamp(edge_pct * 2)
        # 2 flow: this contract's build-up (premium and OI over the short window, else the day), plus the opposite side's writers
        tag = None
        if p0 is not None and oi_chg_short is not None and oi0:
            dp, doi = prem - p0, oi_chg_short
            if dp and doi:
                tag = {(True, True): 'LONG_BUILDUP', (False, True): 'SHORT_BUILDUP', (True, False): 'SHORT_COVERING', (False, False): 'LONG_UNWINDING'}[(dp > 0, doi > 0)]
        tag = tag or sd.get('buildup')
        opp = x.get('pe' if key == 'ce' else 'ce') or {}
        opp_oi, opp_poi = _f(opp.get('oi')), _f(opp.get('prev_oi'))
        writers = None if opp_oi is None or not opp_poi else (opp_oi - opp_poi) / opp_poi * 100
        c_flow = _clamp((WRITER_TAGS if selling else BULLISH_TAGS).get(tag or '', 0) * 0.7 + (0 if writers is None else _clamp(writers, -30, 30) * (-1 if selling else 1)))
        # 3 trend: least-squares slope of the premium over the reads, and where it stands against its own average
        sl = _slope_pct(ps)
        avg = sum(ps) / len(ps)
        c_trend = 0.0 if sl is None else _clamp((sl * 20 + (prem - avg) / avg * 200) * (-1 if selling else 1))   # a seller wants the premium falling
        # 4 IV value: cheaper than the ATM IV is better for a buyer; rich IV rank is a cost
        c_iv = _clamp(((atm_iv - iv) / atm_iv * 300 if atm_iv else 0.0) - max(0.0, (_f(m.get('iv_rank')) or 50.0) - 50.0))
        c_iv = -c_iv if selling else c_iv   # rich IV is the seller's edge
        # 5 liquidity: tight spread, traded volume against the band's best
        c_liq = _clamp(100 - (spread if spread is not None else 2.0) * 25)
        # 6 time decay over the horizon as % of the premium
        burn = abs(th or 0.0) * (sel.hold_minutes / (24 * 60)) / prem * 100 if prem else 0.0
        c_theta = _clamp(burn * 20) if selling else _clamp(100 - burn * 20)   # decay is the seller's income
        comp = {'edge': c_edge, 'flow': c_flow, 'trend': c_trend, 'iv': c_iv, 'liquidity': c_liq, 'theta': c_theta}
        tw = sum(getattr(w, n) for n in COMPONENTS) or 1.0
        score = sum(comp[n] * getattr(w, n) for n in COMPONENTS) / tw
        why = [(f'{"sell" if selling else "buy"}: +{edge_pct:.0f}% at {u_target:,.0f} in {sel.hold_minutes} min' if edge_pct >= 0
                else f'{edge_pct:.0f}% at {u_target:,.0f}' + ('' if selling else ' (time decay wins)')),
               f'{(tag or "no build-up").replace("_", " ").lower()}' + ('' if writers is None else f', {("PE" if kind == "CE" else "CE")} OI {writers:+.0f}% today'),
               'premium trend n/a (needs reads)' if sl is None else f'premium {"rising" if sl > 0 else "falling"} {sl:+.1f}%/read',
               f'IV {iv:.1f} vs ATM {atm_iv:.1f}' if atm_iv else f'IV {iv:.1f}',
               'spread n/a' if spread is None else f'spread {spread:.1f}%', f'decay {burn:.1f}% over the horizon']
        row.update(score=round(score, 1), components={n: round(v, 1) for n, v in comp.items()}, why=why, buildup=tag, oi_chg_short=oi_chg_short,
                   premium_slope_pct=None if sl is None else round(sl, 2), p_target=p_tgt, p_stop=p_stp, pay=pay, reads=len(ps))
        cands.append(row)
    ok = sorted((c for c in cands if not c['excluded']), key=lambda c: (-c['score'], abs(c['strike'] - atm)))
    excluded = [c for c in cands if c['excluded']]
    ranked = ok + sorted(excluded, key=lambda c: abs(c['strike'] - atm))
    base.update(kind=kind, side='SELL' if selling else 'BUY', atm=atm, sigma_points=round(sigma, 1), index_target=round(u_target, 2), index_stop=round(u_stop, 2), target_capped_at_wall=capped,
                candidates=[_public(c, tick) for c in ranked])
    if not ok:
        return {**base, 'decision': 'WAIT', 'held': held + [f'NO_CONTRACT: no {kind} within ATM ± {sel.strikes_around} passes the filters']}
    best = ok[0]
    if selling:   # short premium: the stop is above the entry (premium rises against us), the target below it
        entry = _tick(best['pay'], tick, down=True)
        stop = min(_tick(best['p_stop'], tick), _tick(float(entry) * (1 + sel.sell_stop_pct / 100), tick))
        target = _tick(best['p_target'], tick)
        risk, reward = stop - entry, entry - target
    else:
        entry = _tick(best['pay'], tick)
        stop = max(_tick(best['p_stop'], tick, down=True), _tick(float(entry) * (1 - sel.max_sl_pct / 100), tick))
        target = _tick(best['p_target'], tick, down=True)
        risk, reward = entry - stop, target - entry
    rr = (reward / risk).quantize(Decimal('0.01')) if risk > 0 else Decimal(0)
    chosen = {'strike': _k(best['strike']), 'kind': kind, 'side': 'SELL' if selling else 'BUY', 'contract': f"{snap['underlying']} {snap['expiry']} {_k(best['strike'])} {kind}",
              'entry': str(entry), 'stop': str(stop), 'target': str(target), 'rr': str(rr), 'score': best['score'],
              'trail': (f'move the stop to {entry} once the premium falls to {entry - risk} (1R); exit by {s.time_exit} IST' if selling
                        else f'move the stop to {entry} once the premium reaches {entry + risk} (1R); exit by {s.time_exit} IST'),
              'index_levels': f'target index {u_target:,.0f}{" (OI wall)" if capped else ""} · stop index {u_stop:,.0f} · σ({sel.hold_minutes} min) {sigma:.0f} pts'}
    if risk <= 0:
        return {**base, 'chosen': chosen, 'decision': 'WAIT', 'held': held + [f'STOP: the stop premium is not {"above" if selling else "below"} the entry']}
    if reward <= 0:
        return {**base, 'chosen': chosen, 'decision': 'WAIT', 'held': held + ['TARGET: the target premium is not beyond the entry']}
    # a bought option's whole premium can be lost (size on it by default); a sold option's loss has no cap, so it is sized on the stop
    per_lot = (entry if sel.size_on == 'PREMIUM' and not selling else risk) * lot
    lots = int(min(Decimal(s.max_lots), (s.max_loss / per_lot).to_integral_value(rounding=ROUND_DOWN)))
    if lots < 1:
        what = 'its premium' if sel.size_on == 'PREMIUM' else 'its stop'
        return {**base, 'chosen': chosen, 'decision': 'WAIT', 'held': held + [f'BUDGET: one lot loses ₹{per_lot} at {what} > ₹{s.max_loss}']}
    if rr < Decimal(str(sel.min_rr)):
        held = held + [f'REWARD_RISK: {rr} < {sel.min_rr:g}']
    chosen.update(lots=lots, qty=str(lot * lots), risk_rupees=str(risk * lot * lots), reward_rupees=str(reward * lot * lots),
                  outlay_rupees=str(entry * lot * lots), sized_on='STOP' if selling else sel.size_on,
                  worst_case_rupees=None if selling else str(entry * lot * lots),
                  worst_case=('UNLIMITED: a gap can take the premium far past the stop; the broker blocks margin for it' if selling else 'the premium paid'))
    return {**base, 'chosen': chosen, 'decision': 'HOLD' if held else 'PLAN', 'held': held}


def _k(k: float) -> str:
    return str(int(k)) if float(k).is_integer() else str(k)


def _public(c: dict, tick: Decimal) -> dict:
    """A candidate as returned: prices as tick-rounded decimal strings, model figures rounded."""
    r = lambda v, d=4: None if v is None else round(v, d)   # noqa: E731
    px = lambda v: None if v is None else str(_tick(v, tick))   # noqa: E731
    return {'strike': _k(c['strike']), 'kind': c['kind'], 'premium': px(c['premium']), 'bid': px(c['bid']), 'ask': px(c['ask']),
            'spread_pct': c['spread_pct'], 'volume': c['volume'], 'oi': c['oi'], 'oi_chg_day': c['oi_chg_day'], 'oi_chg_short': c.get('oi_chg_short'),
            'iv': r(c['iv'], 2), 'delta': r(c['delta']), 'gamma': r(c['gamma'], 6), 'theta': r(c['theta'], 2), 'vega': r(c['vega'], 2),
            'buildup': c['buildup'], 'premium_slope_pct': c.get('premium_slope_pct'), 'score': c.get('score'), 'components': c.get('components'),
            'why': c.get('why', []), 'excluded': c['excluded'], 'reads': c.get('reads'),
            'p_target': px(c.get('p_target')), 'p_stop': px(c.get('p_stop'))}
