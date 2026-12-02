"""F&O order guards (release 0.88.0): the Indian exchange rules an option or future order must meet before it is sent.

Why it exists: an order that is not a whole number of lots, or larger than the exchange's freeze quantity, is rejected by
the exchange; a short option held into expiry day carries an extra 2% extreme-loss margin (SEBI, from 20 Nov 2024); a new
short option late on expiry day is the riskiest order there is. Checked here, before sending, with the rule of the day.
Purpose: check(db, ins, side, qty, reducing, now, policy) → (reasons that refuse, notes that inform, inputs) for
trading.risk; preview() for the option chain's ticket (slices, ELM estimate, lots).
Rules: lot multiple (contract master, else dated rule); freeze quantity — larger orders are refused with the number of
orders they need (COREI does not slice: one OMS order is one exchange order, so nothing is ever half-known); expiry day: a
new short option after the cut-off (Trading settings, default 15:00 IST) is refused; before it, a note with the 2% ELM on
the contract value. Reducing orders are never blocked by these rules.
Must never: change the quantity silently, send anything, or block a closing order.
Dependencies: fno.rules. Consumers: trading.risk.check (F&O section), oc_api (/api/oc/order-check).
Architectural position: Stage 5 (risk), Indian derivatives.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from decimal import ROUND_CEILING, Decimal

from . import rules

IST = timezone(timedelta(hours=5, minutes=30))
ELM_EXPIRY = Decimal('0.02')


def _ul(ins: dict) -> str:
    return (ins.get('underlying') or ins.get('symbol') or '').upper()


def check(db, ins: dict, side: str, qty: Decimal, reducing: bool, now: datetime, cutoff: time = time(15, 0)) -> tuple[list[str], list[str], dict]:
    if ins.get('market') not in ('NSE_FO', 'BSE_FO'):
        return [], [], {}
    ul = _ul(ins)
    spec = rules.contract_spec(db, ul, ins.get('expiry'), now.astimezone(IST).date())
    lot = Decimal(str(ins.get('lot_size') or spec.get('lot_size') or 0))
    frz = spec.get('freeze_qty')
    reasons, notes = [], []
    inputs = {'fno_lot_size': str(lot) if lot else None, 'fno_lot_from': 'instrument' if ins.get('lot_size') else spec.get('lot_from'),
              'fno_freeze_qty': str(frz) if frz is not None else None, 'fno_freeze_from': spec.get('freeze_from')}
    if lot and qty % lot:
        reasons.append(f'FNO_LOT_MULTIPLE: {qty} is not a whole number of lots of {lot} ({inputs["fno_lot_from"]})')
    if frz is not None and qty > Decimal(str(frz)):
        n = int((qty / Decimal(str(frz))).to_integral_value(ROUND_CEILING))
        reasons.append(f'FNO_FREEZE_QTY: {qty} is above the exchange freeze quantity {frz} ({spec.get("freeze_from")}); send it as {n} orders of at most {frz}')
    local = now.astimezone(IST)
    exp = ins.get('expiry')
    short_option = ins.get('option_type') in ('CE', 'PE') and side == 'SELL' and not reducing
    if exp and exp == local.date() and short_option:
        if local.time() >= cutoff:
            reasons.append(f'FNO_EXPIRY_CUTOFF: no new short option after {cutoff.strftime("%H:%M")} IST on its expiry day')
        else:
            k = Decimal(str(ins.get('strike') or 0))
            notes.append(f'FNO_EXPIRY_ELM: an extra 2% extreme-loss margin applies on expiry day (about {(k * qty * ELM_EXPIRY).quantize(Decimal("1"))} on the contract value)')
    return ([] if reducing else reasons), notes, inputs


def preview(db, underlying: str, expiry, option_type: str, strike: Decimal, side: str, lots: int, now: datetime) -> dict:
    spec = rules.contract_spec(db, underlying, expiry, now.astimezone(IST).date())
    lot = Decimal(str(spec.get('lot_size') or 0))
    qty = lot * lots
    ins = {'market': 'NSE_FO' if rules.exchange_of(underlying) == 'NSE' else 'BSE_FO', 'underlying': underlying, 'symbol': underlying, 'expiry': expiry,
           'option_type': option_type, 'strike': strike, 'lot_size': lot}
    reasons, notes, inputs = check(db, ins, side, qty, False, now)
    frz = spec.get('freeze_qty')
    return {'quantity': str(qty), 'lots': lots, 'lot_size': str(lot) if lot else None, 'lot_from': spec.get('lot_from'),
            'freeze_qty': str(frz) if frz is not None else None, 'orders_needed': int((qty / Decimal(str(frz))).to_integral_value(ROUND_CEILING)) if frz and qty else 1,
            'refused': reasons, 'notes': notes, 'note': spec.get('note')}
