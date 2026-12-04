"""Options desk engine (release 0.91.0): from option-chain intelligence to an options plan.

Why it exists: an options trader decides three things a stock trader does not — the volatility view (buy or sell premium),
the structure (single leg, spread, straddle, condor) and the strikes/expiry. Most platforms leave these to the trader and
show a chain; COREI decides them from measured inputs, says why, and sizes by exact maximum loss.
Purpose: Settings (the desk's options configuration), vol_view(), direction(), structure(), pick_strike(), legs(), plan().
Responsibilities: deterministic plan from one stored chain read (same read + same settings → same plan); defined-risk
structures by default; size so the exact expiry max loss of the whole position stays within budget; exits stated up front;
every gate that held the plan back is named.
Must never: send or size an order beyond what the payoff proves (an unlimited-loss structure is refused unless naked
selling is allowed AND a premium stop is set), use the machine clock for the decision (the read's time is the clock), or
present model numbers (PoP, greeks) as exact.
Dependencies: fno.payoff (exact payoff), fno.option_math (delta), pydantic. Consumers: oc_api (/plan), the Options desk.
Architectural position: Stage 4 decision for derivatives — upstream of risk (Stage 5) and the OMS (Stage 7).
"""
from __future__ import annotations

import math
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from typing import Annotated

from pydantic import StringConstraints, BaseModel, ConfigDict, Field

from . import payoff as po
from .ev import IntelSettings
from .selector import SelectorSettings

IST = timezone(timedelta(hours=5, minutes=30))
Structure = Literal['LONG_CALL', 'LONG_PUT', 'BULL_CALL_SPREAD', 'BEAR_PUT_SPREAD', 'BULL_PUT_SPREAD', 'BEAR_CALL_SPREAD',
                    'LONG_STRADDLE', 'LONG_STRANGLE', 'IRON_CONDOR', 'SHORT_STRANGLE', 'SHORT_STRADDLE', 'SHORT_PUT', 'SHORT_CALL']
UNLIMITED = {'SHORT_STRANGLE', 'SHORT_STRADDLE', 'SHORT_CALL'}   # SHORT_PUT is bounded (S ≥ 0) but large: treated as naked too
NAKED = UNLIMITED | {'SHORT_PUT'}


class StrikeRule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['ATM_OFFSET', 'DELTA', 'PREMIUM', 'WALL'] = 'ATM_OFFSET'
    offset: int = Field(0, ge=-20, le=20)          # steps from ATM toward out-of-the-money (+) or in-the-money (−)
    delta: float = Field(0.30, gt=0, lt=1)
    premium: Decimal = Field(Decimal('100'), gt=0)


class Settings(BaseModel):
    """The Options desk's processing settings (stored in the desk config; every field has a safe default)."""
    model_config = ConfigDict(extra='forbid')
    underlyings: list[str] = Field(default_factory=lambda: ['NIFTY'], min_length=1, max_length=10)
    expiry_rule: str = Field('NEAREST', pattern=r'^(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:[0-9]{1,3}|DATE:[0-9]{4}-[0-9]{2}-[0-9]{2})$')
    # 1.1.0: a rule per underlying when one desk mixes weekly and monthly-only indices (e.g. NIFTY next week, NIFTYNXT50 current month)
    expiry_overrides: dict[Annotated[str, StringConstraints(pattern=r'^[A-Z0-9]{2,20}$')],
                           Annotated[str, StringConstraints(pattern=r'^(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:[0-9]{1,3}|DATE:[0-9]{4}-[0-9]{2}-[0-9]{2})$')]] = Field(default_factory=dict, max_length=20)

    def rule_for(self, underlying: str) -> str:
        return self.expiry_overrides.get(underlying, self.expiry_rule)
    direction_from: Literal['OC', 'ENGINE', 'BOTH'] = 'OC'
    direction_threshold: float = Field(20, ge=1, le=100)
    sell_iv_rank: float = Field(60, ge=0, le=100)   # IV rank at or above: premium rich
    buy_iv_rank: float = Field(30, ge=0, le=100)    # at or below: premium cheap
    vrp_sell: float = Field(2.0)                    # IV − realised (vol points) at or above: sell
    vrp_buy: float = Field(-1.0)                    # at or below: buy
    allowed: list[Structure] = Field(default_factory=lambda: ['LONG_CALL', 'LONG_PUT', 'BULL_CALL_SPREAD', 'BEAR_PUT_SPREAD', 'BULL_PUT_SPREAD',
                                                                  'BEAR_CALL_SPREAD', 'LONG_STRADDLE', 'IRON_CONDOR'])
    defined_risk_only: bool = True
    entry_strike: StrikeRule = Field(default_factory=StrikeRule)
    short_strike: StrikeRule = Field(default_factory=lambda: StrikeRule(mode='DELTA', delta=0.25))
    wing_steps: int = Field(4, ge=1, le=40)          # spread / condor width in strike steps
    max_loss: Decimal = Field(Decimal('10000'), gt=0)  # ₹ budget for the exact expiry max loss of the whole position
    max_lots: int = Field(10, ge=1, le=1000)
    stop_pct: float = Field(50, gt=0, le=100)        # exit when the loss reaches this % of the max loss (credit: % of premium)
    target_pct: float = Field(60, gt=0, le=100)      # exit when the profit reaches this % of the max profit
    time_exit: str = Field('15:10', pattern=r'^([01][0-9]|2[0-3]):[0-5][0-9]$')
    no_entry_after: str = Field('14:30', pattern=r'^([01][0-9]|2[0-3]):[0-5][0-9]$')
    no_entry_first_min: int = Field(15, ge=0, le=120)
    min_quality: float = Field(80, ge=0, le=100)
    max_read_age_s: int = Field(180, ge=15, le=3600)
    min_days: int = Field(0, ge=0, le=60)            # 0: expiry-day trading allowed
    min_report_rate: float = Field(0, ge=0, le=100)  # 0: off; else the score-direction hit rate must reach this (≥ 10 checks)
    selector: SelectorSettings = Field(default_factory=SelectorSettings)   # 0.93.0: which call or put to buy (fno.selector)
    intel: IntelSettings = Field(default_factory=IntelSettings)   # 1.0.0: forecast, regime and expected-value trade choice (fno.ev)


def _f(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def vol_view(m: dict, s: Settings) -> tuple[str, list[str]]:
    """SELL premium when IV is rich (rank or IV − realised) and moves are damped; BUY when IV is cheap or moves are amplified."""
    why, sell, buy = [], 0, 0
    ivr, vrp, reg = _f(m.get('iv_rank')), _f(m.get('vrp')), m.get('gamma_regime')
    if ivr is not None:
        if ivr >= s.sell_iv_rank:
            sell += 1
            why.append(f'IV rank {ivr:.0f} ≥ {s.sell_iv_rank:.0f} (rich)')
        elif ivr <= s.buy_iv_rank:
            buy += 1
            why.append(f'IV rank {ivr:.0f} ≤ {s.buy_iv_rank:.0f} (cheap)')
    else:
        why.append('IV rank not known yet (needs stored days)')
    if vrp is not None:
        if vrp >= s.vrp_sell:
            sell += 1
            why.append(f'IV − realised {vrp:+.1f} ≥ {s.vrp_sell:+.1f}')
        elif vrp <= s.vrp_buy:
            buy += 1
            why.append(f'IV − realised {vrp:+.1f} ≤ {s.vrp_buy:+.1f}')
    if reg == 'DAMPENING':
        sell += 1
        why.append('gamma dampening (moves held)')
    elif reg == 'AMPLIFYING':
        buy += 1
        why.append('gamma amplifying (moves extended)')
    view = 'SELL' if sell > buy and sell >= 2 else 'BUY' if buy > sell and buy >= 2 else 'NEUTRAL'
    return view, why


def direction(intel: dict, engine_score: float | None, s: Settings) -> tuple[str, float | None, list[str]]:
    oc = _f(intel.get('score'))
    src = {'OC': [oc], 'ENGINE': [engine_score], 'BOTH': [oc, engine_score]}[s.direction_from]
    vals = [v for v in src if v is not None]
    if not vals:
        return 'NEUTRAL', None, [f'no {s.direction_from.lower()} score']
    sc = sum(vals) / len(vals)
    side = 'BULL' if sc >= s.direction_threshold else 'BEAR' if sc <= -s.direction_threshold else 'NEUTRAL'
    return side, round(sc, 1), [f'direction score {sc:+.1f} ({s.direction_from.lower()}) vs ±{s.direction_threshold:g}']


MATRIX = {('BULL', 'BUY'): ['LONG_CALL', 'BULL_CALL_SPREAD'], ('BULL', 'NEUTRAL'): ['BULL_CALL_SPREAD', 'LONG_CALL'],
          ('BULL', 'SELL'): ['BULL_PUT_SPREAD', 'SHORT_PUT'], ('BEAR', 'BUY'): ['LONG_PUT', 'BEAR_PUT_SPREAD'],
          ('BEAR', 'NEUTRAL'): ['BEAR_PUT_SPREAD', 'LONG_PUT'], ('BEAR', 'SELL'): ['BEAR_CALL_SPREAD', 'SHORT_CALL'],
          ('NEUTRAL', 'BUY'): ['LONG_STRADDLE', 'LONG_STRANGLE'], ('NEUTRAL', 'SELL'): ['IRON_CONDOR', 'SHORT_STRANGLE', 'SHORT_STRADDLE'],
          ('NEUTRAL', 'NEUTRAL'): []}


def structure(side: str, view: str, s: Settings) -> tuple[str | None, list[str]]:
    for st in MATRIX[(side, view)]:
        if st not in s.allowed:
            continue
        if s.defined_risk_only and st in NAKED:
            continue
        return st, [f'{side.lower()} + {view.lower()} premium → {st.replace("_", " ").lower()}']
    return None, [f'{side.lower()} + {view.lower()} premium: no allowed structure (allowed: {", ".join(s.allowed)})']


def _mid(side: dict | None) -> float | None:
    p = po._mid(side)
    return float(p) if p is not None else None


def pick_strike(rows: list[dict], kind: str, rule: StrikeRule, atm: float, levels: dict) -> float | None:
    """A strike for kind CE/PE: offset from ATM toward OTM, nearest |delta|, nearest premium, or the wall."""
    strikes = [r['strike'] for r in rows if r.get(kind.lower())]
    if not strikes:
        return None
    ks = sorted(strikes)
    ai = min(range(len(ks)), key=lambda i: abs(ks[i] - atm))
    if rule.mode == 'ATM_OFFSET':
        i = ai + rule.offset if kind == 'CE' else ai - rule.offset
        return ks[max(0, min(len(ks) - 1, i))]
    if rule.mode == 'WALL':
        w = levels.get('call_wall' if kind == 'CE' else 'put_wall')
        return min(ks, key=lambda k: abs(k - w)) if w is not None else None
    best, bk = None, None
    for r in rows:
        sd = r.get(kind.lower())
        if not sd:
            continue
        if rule.mode == 'DELTA':
            d = _f((sd.get('corei') or {}).get('delta'))
            if d is None:
                continue
            dist = abs(abs(d) - rule.delta)
        else:
            p = _mid(sd)
            if p is None:
                continue
            dist = abs(p - float(rule.premium))
        if best is None or dist < best:
            best, bk = dist, r['strike']
    return bk


def _step(ks: list[float], k: float, n: int, up: bool) -> float:
    i = ks.index(k)
    j = i + n if up else i - n
    return ks[max(0, min(len(ks) - 1, j))]


def legs(st: str, rows: list[dict], atm: float, levels: dict, s: Settings) -> list[dict]:
    ks = sorted(r['strike'] for r in rows)
    e = lambda kind: pick_strike(rows, kind, s.entry_strike, atm, levels)   # noqa: E731
    sh = lambda kind: pick_strike(rows, kind, s.short_strike, atm, levels)   # noqa: E731
    L = lambda kind, side, k: {'kind': kind, 'side': side, 'strike': _k(k), 'lots': 1}   # noqa: E731
    w = s.wing_steps
    if st == 'LONG_CALL':
        return [L('CE', 'BUY', e('CE'))]
    if st == 'LONG_PUT':
        return [L('PE', 'BUY', e('PE'))]
    if st == 'BULL_CALL_SPREAD':
        k = e('CE')
        return [L('CE', 'BUY', k), L('CE', 'SELL', _step(ks, k, w, True))]
    if st == 'BEAR_PUT_SPREAD':
        k = e('PE')
        return [L('PE', 'BUY', k), L('PE', 'SELL', _step(ks, k, w, False))]
    if st == 'BULL_PUT_SPREAD':
        k = sh('PE')
        return [L('PE', 'SELL', k), L('PE', 'BUY', _step(ks, k, w, False))]
    if st == 'BEAR_CALL_SPREAD':
        k = sh('CE')
        return [L('CE', 'SELL', k), L('CE', 'BUY', _step(ks, k, w, True))]
    if st == 'LONG_STRADDLE':
        k = min(ks, key=lambda x: abs(x - atm))
        return [L('CE', 'BUY', k), L('PE', 'BUY', k)]
    if st == 'LONG_STRANGLE':
        return [L('CE', 'BUY', e('CE')), L('PE', 'BUY', e('PE'))]
    if st == 'IRON_CONDOR':
        c, p = sh('CE'), sh('PE')
        return [L('PE', 'BUY', _step(ks, p, w, False)), L('PE', 'SELL', p), L('CE', 'SELL', c), L('CE', 'BUY', _step(ks, c, w, True))]
    if st == 'SHORT_STRANGLE':
        return [L('CE', 'SELL', sh('CE')), L('PE', 'SELL', sh('PE'))]
    if st == 'SHORT_STRADDLE':
        k = min(ks, key=lambda x: abs(x - atm))
        return [L('CE', 'SELL', k), L('PE', 'SELL', k)]
    if st == 'SHORT_PUT':
        return [L('PE', 'SELL', sh('PE'))]
    if st == 'SHORT_CALL':
        return [L('CE', 'SELL', sh('CE'))]
    raise HTTPException(422, f'Unknown structure {st}')


def _k(k: float) -> str:
    d = Decimal(str(k)).normalize()
    return format(d + 0, 'f')


def _hm(v: str) -> time:
    h, m = v.split(':')
    return time(int(h), int(m))


def gates(snap: dict, intel: dict, s: Settings, now: datetime, expiry) -> list[str]:
    """Why a plan is held (empty: none). Read age is measured against `now`; time-of-day gates use the read's own time."""
    held = []
    q = _f((intel.get('quality') or {}).get('score'))
    if q is None or q < s.min_quality:
        held.append(f'DATA_QUALITY: {q if q is not None else "unknown"} < {s.min_quality:g}')
    age = (now - snap['taken_at']).total_seconds()
    if age > s.max_read_age_s:
        held.append(f'STALE_READ: the chain was read {age:.0f} s ago (max {s.max_read_age_s} s) — add a scheduled read')
    t = snap['taken_at'].astimezone(IST)
    if t.time() > _hm(s.no_entry_after):
        held.append(f'NO_ENTRY_AFTER {s.no_entry_after} IST')
    if t.time() < (datetime.combine(t.date(), time(9, 15)) + timedelta(minutes=s.no_entry_first_min)).time():
        held.append(f'OPENING_MINUTES: no entry in the first {s.no_entry_first_min} min')
    days = (expiry - t.date()).days
    if days < s.min_days:
        held.append(f'MIN_DAYS: {days} day(s) to expiry < {s.min_days}')
    rc = (intel.get('report') or {}).get('score_direction') or {}
    if s.min_report_rate and (rc.get('n') or 0) >= 10 and (rc.get('rate') or 0) < s.min_report_rate:
        held.append(f'REPORT_CARD: the score called {rc.get("rate")}% of {rc.get("n")} moves (< {s.min_report_rate:g}%)')
    return held


def plan(snap: dict, spec: dict, s: Settings, now: datetime, engine_score: float | None = None) -> dict:
    """One options plan from one stored chain read. Deterministic for the same read, settings and engine score."""
    intel = snap.get('intel') or {}
    m, lv = intel.get('metrics') or {}, intel.get('levels') or {}
    rows = snap.get('rows') or []
    if not rows:
        raise HTTPException(409, 'This read has no per-strike rows (pruned or empty): read the chain again.')
    atm = _f(m.get('atm')) or _f(snap.get('spot'))
    side, dscore, why_d = direction(intel, engine_score, s)
    view, why_v = vol_view(m, s)
    st, why_s = structure(side, view, s)
    held = gates(snap, intel, s, now, snap['expiry'])
    out = {'underlying': snap['underlying'], 'expiry': snap['expiry'], 'snapshot_id': str(snap['id']), 'taken_at': snap['taken_at'],
           'spot': snap.get('spot'), 'future': m.get('future'), 'basis': m.get('basis'), 'atm': atm, 'direction': side, 'direction_score': dscore,
           'vol_view': view, 'structure': st, 'reasons': why_d + why_v + why_s, 'held': held, 'oc_score': intel.get('score'),
           'regime': intel.get('regime'), 'confidence': intel.get('confidence'), 'levels': lv,
           # 0.92.1: the desk's header ribbon (read-only figures of the same read)
           'market': {'pcr': m.get('pcr_oi'), 'atm_iv': m.get('atm_iv'), 'iv_rank': m.get('iv_rank'), 'vix': m.get('vix'),
                      'max_pain': lv.get('max_pain'), 'days_to_expiry': m.get('days_to_expiry')}}
    if not st:
        return {**out, 'decision': 'WAIT'}
    lg = legs(st, rows, atm, lv, s)
    if any(x['strike'] in (None, 'None') for x in lg):
        return {**out, 'decision': 'WAIT', 'held': held + ['STRIKES: a leg has no strike for the chosen rule (delta or premium not available)']}
    lot = spec.get('lot_size')
    one = po.payoff(rows, float(snap.get('spot') or 0), _f(snap.get('forward')), snap['expiry'], snap['taken_at'], lg, lot, atm_iv=_f(m.get('atm_iv')))
    if one['max_loss'] == 'UNLIMITED':
        return {**out, 'decision': 'WAIT', 'legs': one['legs'], 'held': held + ['UNLIMITED_LOSS: refused while defined-risk sizing is the rule']}
    per_lot_loss = -Decimal(one['max_loss'])
    if per_lot_loss <= 0:
        lots = s.max_lots
    else:
        lots = int(min(s.max_lots, math.floor(s.max_loss / per_lot_loss)))
    if lots < 1:
        return {**out, 'decision': 'WAIT', 'legs': one['legs'], 'per_lot_max_loss': str(per_lot_loss),
                'held': held + [f'BUDGET: one lot can lose ₹{per_lot_loss} > budget ₹{s.max_loss}']}
    for x in lg:
        x['lots'] = lots
    full = po.payoff(rows, float(snap.get('spot') or 0), _f(snap.get('forward')), snap['expiry'], snap['taken_at'], lg, lot, atm_iv=_f(m.get('atm_iv')))
    mp = None if full['max_profit'] == 'UNLIMITED' else Decimal(full['max_profit'])
    ml = -Decimal(full['max_loss'])
    credit = full['premium_side'] == 'CREDIT'
    stop = (Decimal(full['net_premium']) if credit else ml) * Decimal(str(s.stop_pct)) / 100
    exits = {'stop_loss_rupees': str(stop.quantize(Decimal('0.01'))), 'target_rupees': None if mp is None else str((mp * Decimal(str(s.target_pct)) / 100).quantize(Decimal('0.01'))),
             'time_exit_ist': s.time_exit, 'expiry_day_exit_ist': s.time_exit,
             'rule': f'exit at a loss of {s.stop_pct:g}% of the {"premium received" if credit else "max loss"}, a profit of {s.target_pct:g}% of the max profit, or {s.time_exit} IST'}
    return {**out, 'decision': 'HOLD' if held else 'PLAN', 'lots': lots, 'lot_size': str(lot), 'legs': full['legs'], 'net_premium': full['net_premium'],
            'premium_side': full['premium_side'], 'max_profit': full['max_profit'], 'max_loss': full['max_loss'], 'breakevens': full['breakevens'],
            'pop': full['pop'], 'greeks': full['greeks'], 'exits': exits, 'per_lot_max_loss': str(per_lot_loss),
            'model': 'max profit / loss, breakevens and premium are exact; PoP and greeks are model estimates'}
