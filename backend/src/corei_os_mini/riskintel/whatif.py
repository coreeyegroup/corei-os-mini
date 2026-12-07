"""What-if (1.28.0, R13): "what happens to my risk if I trade this, these, or change that limit?" — before doing it.

Why it exists: the pre-trade preview answered for one order. Desks size a hedge or a basket against the whole book —
VaR, expected shortfall, stress, concentration, every limit — and retail users want to know whether a trade fits
before they press buy. The answer must equal the real gate, so the gate itself runs: each change is placed through
trading.oms inside a database savepoint that is always rolled back (nothing is kept, nothing reaches a broker).
Purpose: run(actor, WhatIfIn) → per change the gate verdict (with explain), then the book before/after: VaR, ES,
gross, concentration, each stress scenario; and limit what-ifs (current measure against a proposed limit value).
Optionally saved (risk_whatifs) for review.
Must never: keep an order, a fill, an audit row or an alert from the simulation; send anything to a broker; report a
figure it could not compute as zero (it reports why instead).
Dependencies: config_store, trading.oms / risk / var / portfolio, riskintel.monitor (measure), explain.
Consumers: trading_api (Risk › What-if, the order ticket's "check against my risk").
Architectural position: Stage 5, decision support.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..trading import portfolio, var
from ..trading.common import D, ZERO


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    instrument_id: UUID
    side: Literal['BUY', 'SELL']
    quantity: Decimal = Field(gt=0, max_digits=38, decimal_places=12)
    order_type: Literal['MARKET', 'LIMIT'] = 'MARKET'
    limit_price: Decimal | None = Field(default=None, gt=0)
    stop_loss: Decimal | None = Field(default=None, gt=0)


class LimitChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: str
    value: Decimal = Field(gt=0, max_digits=38, decimal_places=12)


class WhatIfIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    mode: Literal['PAPER', 'BROKER'] = 'PAPER'
    changes: list[Change] = Field(default_factory=list, max_length=25)
    limit_changes: list[LimitChange] = Field(default_factory=list, max_length=25)
    save_as: str | None = Field(default=None, max_length=120)


def _book_view(db, account_id, mode: str, extra: list) -> dict:
    book = var._book(db, account_id, extra or None, mode)
    valued = [b for b in book if b['value'] is not None]
    gross = sum((abs(b['value']) for b in valued), ZERO)
    top = max(valued, key=lambda b: abs(b['value']), default=None)
    v = var.account_var(db, account_id, extra=extra or None, mode=mode)
    stress = []
    for s in var.scenarios(db):
        pnl = ZERO
        for b in valued:
            pct = var._shock(b, s['shocks'])
            if pct is not None:
                pnl += b['value'] * pct / 100
        stress.append({'name': s['name'], 'pnl': str(pnl.quantize(Decimal('0.01')))})
    return {'gross': str(gross.quantize(Decimal('0.01'))), 'positions': len(valued),
            'largest': {'symbol': top['symbol'], 'share_pct': str((abs(top['value']) / gross * 100).quantize(Decimal('0.1')))} if top and gross else None,
            'var': str(v['var']) if not v.get('error') else None, 'es': str(v['es']) if not v.get('error') else None,
            'var_problem': v.get('error'), 'stress': stress,
            'unvalued': [f"{b['symbol']}: no {b['missing']}" for b in book if b['value'] is None]}


def run(actor: str, data: WhatIfIn) -> dict:
    from ..trading import oms
    from . import monitor
    verdicts, extras = [], []
    with store.transaction('write') as db:
        acc = db.execute('SELECT code, base_currency FROM cfg_accounts WHERE id=%s', (str(data.account_id),)).fetchone()
        if not acc:
            from fastapi import HTTPException
            raise HTTPException(404, 'Account not found.')
        before = _book_view(db, data.account_id, data.mode, [])
        try:
            with db.transaction():   # the real gate, then always rolled back
                for i, c in enumerate(data.changes):
                    o = oms.place(db, account_id=data.account_id, instrument_id=c.instrument_id, side=c.side, quantity=c.quantity,
                                  order_type=c.order_type, limit_price=c.limit_price, stop_loss=c.stop_loss, mode=data.mode,
                                  seed=f'whatif:{uuid4()}', actor=actor, source='MANUAL')
                    d = db.execute('SELECT approved, reasons, inputs, explain FROM risk_decisions WHERE order_id=%s ORDER BY at DESC LIMIT 1',
                                   (str(o['id']),)).fetchone()
                    verdicts.append({'change': i + 1, 'instrument_id': str(c.instrument_id), 'side': c.side, 'quantity': str(c.quantity),
                                     'approved': bool(d and d['approved']), 'reasons': (d or {}).get('reasons') or [],
                                     'explain': (d or {}).get('explain'), 'soft_warnings': ((d or {}).get('inputs') or {}).get('soft_warnings', []),
                                     'state': o['state']})
                    if d and d['approved']:
                        extras.append((str(c.instrument_id), c.quantity if c.side == 'BUY' else -c.quantity))
                raise psycopg.Rollback()
        except psycopg.Rollback:
            pass
        after = _book_view(db, data.account_id, data.mode, extras)
        limits_out = []
        if data.limit_changes:
            from ..trading import risk
            now = datetime.now(timezone.utc)
            values = monitor.measure(db, str(data.account_id), data.mode, now, {lc.kind for lc in data.limit_changes})
            for lc in data.limit_changes:
                v = values.get(lc.kind)
                limits_out.append({'kind': lc.kind, 'plain': risk.PLAIN.get(lc.kind, lc.kind), 'now': str(v) if v is not None else None,
                                   'proposed': str(lc.value), 'used_pct': str((v / lc.value * 100).quantize(Decimal('0.1'))) if v is not None else None,
                                   'would_breach': bool(v is not None and v > lc.value),
                                   'note': None if v is not None else 'not measured continuously for this kind; checked at order time'})
        from . import span as _span   # 1.29.0: Indian F&O margin before and after, SPAN-style
        s0 = _span.compute(db, data.account_id, data.mode)
        s1 = _span.compute(db, data.account_id, data.mode, extras)
        span_view = {'before': s0['total'], 'after': s1['total'], 'complete': s1['complete'], 'problems': s1['problems']} \
            if (s0['underlyings'] or s1['underlyings']) else None
        eq = portfolio.equity(db, data.account_id, data.mode)
        result = {'account': acc['code'], 'currency': acc['base_currency'], 'mode': data.mode, 'equity': str(D(eq['equity']).quantize(Decimal('0.01'))),
                  'verdicts': verdicts, 'all_pass': all(v['approved'] for v in verdicts), 'before': before, 'after': after, 'limits': limits_out,
                  'span': span_view,
                  'note': 'Simulated with the real pre-trade gate and rolled back: nothing was kept or sent.'}
        if data.save_as:
            row = db.execute('INSERT INTO risk_whatifs(id, name, created_by, input, result) VALUES (%s,%s,%s,%s,%s) RETURNING id',
                             (uuid4(), data.save_as, actor, Jsonb(data.model_dump(mode='json')), Jsonb(result))).fetchone()
            result['saved_id'] = str(row['id'])
    return result


def saved(db, limit: int = 50) -> list[dict]:
    return [store.clean(r) for r in db.execute('SELECT id, name, created_by, created_at, input, result FROM risk_whatifs ORDER BY created_at DESC LIMIT %s',
                                               (limit,)).fetchall()]
