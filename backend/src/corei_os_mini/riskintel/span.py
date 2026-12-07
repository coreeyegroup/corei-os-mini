"""India F&O margin, SPAN style (1.29.0, RI-09): the worst loss over the standard risk scenarios plus exposure margin.

Why it exists: margin for index and stock derivatives in India is set by the clearing corporation with SPAN — a
portfolio is revalued under 16 scenarios of price and volatility moves and the worst loss is the initial margin
(floored by a short-option minimum), with exposure margin on top. Notional / leverage, which COREI used before,
is badly wrong for options (a short straddle and a long call of the same notional need very different margin).
Purpose: params (per underlying, editable, versioned), compute(db, account_id, mode, extra) → per underlying: the 16
scenario P&Ls, scan risk, short-option minimum, exposure margin, total; account total; used by trading.risk.margin()
and the MAX_SPAN_MARGIN_PCT limit when the setting india_span.gate is on.
Must never: claim to be the exchange's figure — seeded parameters are illustrative until the owner loads the exchange's
SPAN risk parameter file values, and every result says which source its parameters came from; use binary floating
point (Black-76 and the normal distribution are computed in Decimal); guess a price — a position without a price is
listed as not margined and makes the result incomplete.
Dependencies: trading.portfolio / common, oc_snapshots (forward and ATM IV). Consumers: trading.risk, riskintel_api,
riskintel.whatif. Architectural position: Stage 5, margin model.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, localcontext

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..trading import portfolio
from ..trading.common import D, ZERO, instrument

IST = timezone(timedelta(hours=5, minutes=30))
ONE, TWO = Decimal(1), Decimal(2)
C2 = Decimal('0.01')
# The 16 SPAN risk arrays: (price move as a fraction of the scan range, volatility up?, share of the loss counted)
SCENARIOS = [(Decimal(0), True, ONE), (Decimal(0), False, ONE),
             (Decimal(1) / 3, True, ONE), (Decimal(1) / 3, False, ONE), (-Decimal(1) / 3, True, ONE), (-Decimal(1) / 3, False, ONE),
             (Decimal(2) / 3, True, ONE), (Decimal(2) / 3, False, ONE), (-Decimal(2) / 3, True, ONE), (-Decimal(2) / 3, False, ONE),
             (ONE, True, ONE), (ONE, False, ONE), (-ONE, True, ONE), (-ONE, False, ONE),
             (None, None, None), (None, None, None)]   # the two extreme moves: ± extreme_multiple × scan, cover share


def _erf(x: Decimal) -> Decimal:
    """Abramowitz & Stegun 7.1.26 (|error| < 1.5e-7), in Decimal."""
    sign = -1 if x < 0 else 1
    x = abs(x)
    t = ONE / (ONE + Decimal('0.3275911') * x)
    y = ONE - (((((Decimal('1.061405429') * t - Decimal('1.453152027')) * t) + Decimal('1.421413741')) * t - Decimal('0.284496736')) * t
               + Decimal('0.254829592')) * t * (-x * x).exp()
    return sign * y


def ncdf(x: Decimal) -> Decimal:
    return (ONE + _erf(x / TWO.sqrt())) / 2


def black76(kind: str, f: Decimal, k: Decimal, t: Decimal, vol: Decimal) -> Decimal:
    """Undiscounted Black-76 price (Decimal). CE call, PE put."""
    with localcontext() as ctx:
        ctx.prec = 28
        if f <= 0 or k <= 0 or t <= 0 or vol <= 0:
            return max(ZERO, (f - k) if kind == 'CE' else (k - f))
        sd = vol * t.sqrt()
        d1 = ((f / k).ln() + sd * sd / 2) / sd
        d2 = d1 - sd
        if kind == 'CE':
            return f * ncdf(d1) - k * ncdf(d2)
        return k * ncdf(-d2) - f * ncdf(-d1)


def years(now: datetime, expiry: date) -> Decimal:
    end = datetime.combine(expiry, time(15, 30), IST)
    secs = Decimal(int((end - now).total_seconds()))
    return max(secs / Decimal(365 * 86400), Decimal(1) / Decimal(365 * 24 * 60))


class ParamsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    underlying: str = Field(pattern=r'^(\*|[A-Z0-9&_-]{1,40})$')
    price_scan_pct: Decimal = Field(gt=0, le=50)
    vol_scan_pct: Decimal = Field(ge=0, le=100)
    short_option_min_pct: Decimal = Field(ge=0, le=50)
    exposure_pct: Decimal = Field(ge=0, le=50)
    extreme_multiple: Decimal = Field(default=Decimal(2), ge=1, le=5)
    extreme_cover: Decimal = Field(default=Decimal('0.35'), gt=0, le=1)
    default_vol_pct: Decimal = Field(default=Decimal(15), gt=0, le=300)
    source: str = Field(default='OWNER', min_length=2, max_length=120)
    reason: str = Field(min_length=5, max_length=500)


def params(db) -> list[dict]:
    return [store.clean(r) for r in db.execute("SELECT * FROM risk_span_params ORDER BY underlying = '*', underlying").fetchall()]


def save_params(actor: str, data: ParamsIn) -> dict:
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM risk_span_params WHERE underlying=%s FOR UPDATE', (data.underlying,)).fetchone()
        vals = data.model_dump(exclude={'reason'})
        cols = list(vals)
        row = db.execute(f"INSERT INTO risk_span_params({', '.join(cols)}, updated_by) VALUES ({', '.join(['%s'] * len(cols))}, %s) "
                         f"ON CONFLICT (underlying) DO UPDATE SET {', '.join(f'{c}=EXCLUDED.{c}' for c in cols if c != 'underlying')}, "
                         'version=risk_span_params.version+1, updated_by=EXCLUDED.updated_by, updated_at=now() RETURNING *',
                         [*vals.values(), actor]).fetchone()
        store.audit(db, actor, 'SAVE_SPAN_PARAMS', 'risk_span_params', None, dict(before) if before else None, dict(row), data.reason)
        return store.clean(row)


def _param(db, underlying: str) -> dict:
    r = db.execute("SELECT * FROM risk_span_params WHERE underlying IN (%s, '*') ORDER BY underlying = '*' LIMIT 1", (underlying,)).fetchone()
    if not r:
        raise HTTPException(409, 'No SPAN parameters: add a default (*) row in Risk › SPAN margin.')
    return dict(r)


def _market(db, underlying: str) -> tuple[Decimal | None, Decimal | None, str]:
    """(forward, ATM IV as a fraction, where from) from the latest option-chain read of the underlying (≤ 15 min)."""
    s = db.execute("SELECT forward, spot, metrics, taken_at FROM oc_snapshots WHERE underlying=%s AND taken_at > now() - interval '15 minutes' "
                   'ORDER BY taken_at DESC LIMIT 1', (underlying,)).fetchone()
    if not s:
        return None, None, 'no option-chain read in the last 15 minutes'
    f = D(s['forward']) or D(s['spot'])
    iv = (s['metrics'] or {}).get('atm_iv')
    return f, (D(iv) / 100 if iv not in (None, '') else None), f"option chain read {s['taken_at']:%H:%M}"


def is_fno(ins: dict) -> bool:
    return ins.get('asset_class') in ('FUTURE', 'OPTION') and bool(ins.get('underlying')) and (ins.get('quote_currency') or 'INR') == 'INR'


def scan(p: dict, f: Decimal, vol: Decimal, cur: list) -> dict:
    """The 16 scenarios, short-option minimum and exposure margin of legs [(ins, signed units, years or None, price)]
    (1.30.0: shared with the strategy options-structure preview)."""
    scan_r = D(p['price_scan_pct']) / 100 * f
    vscan = D(p['vol_scan_pct']) / 100
    pnls = []
    for i, (move, up, cover) in enumerate(SCENARIOS):
        if move is None:
            move, up, cover = (D(p['extreme_multiple']) * (1 if i == 14 else -1)), None, D(p['extreme_cover'])
        f2 = f + move * scan_r
        v2 = vol if up is None else max(vol + (vscan if up else -vscan), Decimal('0.01'))
        pnl = ZERO
        for ins, units, t, price in cur:
            new = black76(ins['option_type'], f2, D(ins['strike']), t, v2) if t is not None else f2
            pnl += (new - price) * units
        pnls.append({'scenario': i + 1, 'price_move_pct': str((move * D(p['price_scan_pct'])).quantize(C2)),
                     'vol': 'same' if up is None else ('up' if up else 'down'), 'pnl': str((pnl * cover).quantize(C2))})
    scan_risk = max(ZERO, max(-D(x['pnl']) for x in pnls))
    short_min = sum((abs(u) * f * D(p['short_option_min_pct']) / 100 for ins, u, t, _ in cur if t is not None and u < 0), ZERO)
    exposure = sum((abs(u) * f * D(p['exposure_pct']) / 100 for ins, u, t, _ in cur if t is None or u < 0), ZERO)
    premium = sum((u * pr for ins, u, t, pr in cur if t is not None), ZERO)
    return {'scenarios': pnls, 'scan_risk': scan_risk, 'short_min': short_min, 'span': max(scan_risk, short_min), 'exposure': exposure, 'premium': premium}


def compute(db, account_id, mode: str | None = None, extra: list | None = None, now: datetime | None = None) -> dict:
    """SPAN-style margin of the account's Indian F&O positions (with extra [(instrument_id, signed qty)] added)."""
    now = now or datetime.now(timezone.utc)
    net: dict[str, Decimal] = {}
    for p in portfolio.positions(db, account_id, mode=mode):
        net[str(p['instrument_id'])] = net.get(str(p['instrument_id']), ZERO) + D(p['quantity'])
    for iid, q in extra or []:
        net[str(iid)] = net.get(str(iid), ZERO) + D(q)
    groups: dict[str, list] = {}
    others = []
    for iid, q in net.items():
        if q == 0:
            continue
        ins = instrument(db, iid)
        (groups.setdefault(ins['underlying'], []) if is_fno(ins) else others).append((ins, q))
    out, total, incomplete = [], ZERO, []
    for und, legs in sorted(groups.items()):
        p = _param(db, und)
        f, iv, src = _market(db, und)
        if f is None:   # a future's own price can stand in for the forward
            fut = next((i for i, _ in legs if i['asset_class'] == 'FUTURE'), None)
            if fut:
                from ..trading.common import quote
                qq = quote(db, account_id, fut['id'])
                f, src = (qq['mid'], 'future price') if qq and qq.get('mid') else (None, src)
        if f is None:
            incomplete.append(f'{und}: {src}')
            out.append({'underlying': und, 'complete': False, 'problem': src, 'legs': [{'symbol': i['symbol'], 'quantity': str(q)} for i, q in legs]})
            continue
        vol = iv or D(p['default_vol_pct']) / 100
        cur = []
        for ins, q in legs:
            units = q * (D(ins.get('contract_size')) or ONE)
            if ins['asset_class'] == 'OPTION':
                t = years(now, ins['expiry']) if ins.get('expiry') else Decimal('0.0833')
                cur.append((ins, units, t, black76(ins['option_type'], f, D(ins['strike']), t, vol)))
            else:
                cur.append((ins, units, None, f))
        r = scan(p, f, vol, cur)
        pnls, scan_risk, short_min, span, exposure, premium = r['scenarios'], r['scan_risk'], r['short_min'], r['span'], r['exposure'], r['premium']
        g = span + exposure
        total += g
        out.append({'underlying': und, 'complete': True, 'forward': str(f.quantize(C2)), 'vol_pct': str((vol * 100).quantize(C2)),
                    'market_source': src if iv or f else 'default volatility', 'params_source': p['source'], 'params_version': p['version'],
                    'scan_risk': str(scan_risk.quantize(C2)), 'short_option_minimum': str(short_min.quantize(C2)), 'span': str(span.quantize(C2)),
                    'exposure_margin': str(exposure.quantize(C2)), 'total': str(g.quantize(C2)), 'net_option_value': str(premium.quantize(C2)),
                    'worst_scenario': max(pnls, key=lambda x: -D(x['pnl']))['scenario'], 'scenarios': pnls,
                    'legs': [{'symbol': i['symbol'], 'quantity': str(u / (D(i.get('contract_size')) or ONE)), 'units': str(u)} for i, u, _, _ in cur]})
    return {'account_id': str(account_id), 'mode': mode, 'currency': 'INR', 'total': str(total.quantize(C2)), 'total_exact': total,
            'underlyings': out, 'complete': not incomplete, 'problems': incomplete, 'other_positions': len(others),
            'note': 'SPAN-style: 16 scenarios (price ±1/3, 2/3, 3/3 of the scan range × volatility up/down, two extreme moves at the '
                    'cover share) + short-option minimum + exposure margin. Parameters marked ILLUSTRATIVE are not the exchange\'s.'}
