"""Intelligence validation (S-4.8, release 1.18.0): is an intelligence's output worth acting on, measured on data it
never saw, and at which stage may it be used.

Why it exists: a score that looks clever can be noise. Every intelligence COREI runs (the signal library, the options
intelligence, the market engine, execution intelligence) should earn its influence: shadow (recorded only) →
advisory (shown with its measured reliability) → gating (may block or size), moving up only on evidence.
Purpose:
  forward_returns / triple_barrier  point-in-time labels: the forward return h bars ahead, and the first barrier touched
      within h bars (+1 up, −1 down, 0 neither) with barriers k × ATR(14) known at the event bar.
  evaluate(bars, scores, horizon, folds)  purged walk-forward: the period in consecutive folds; events whose label window
      crosses a fold's end are purged, and an embargo of `horizon` bars starts each later fold; per fold the
      information coefficient (Spearman); overall mean IC, its t-statistic and IR, hit rate, Brier score of the score read
      as a probability of an up move (p = (score + 100) / 200) against the base rate, the Brier skill score, and a
      10-bin reliability curve.
  suggest(metrics, thresholds)  the stage the evidence supports: GATING (enough events, positive skill, IC t ≥ 2),
      ADVISORY (enough events, positive mean IC with t ≥ 1.5), else SHADOW.
  validate / set_stage / stages / live_gate_problem  the registry (intel_validations, intel_stages), promotion only up to
      what a validation supports (demotion always), and the LIVE rule: a SIGNAL_BLEND strategy's signals must be at GATING.
Validators today: SIGNAL (any signal-library formula or definition on stored bars) and OPTIONS (the options intelligence's
own labelled forecasts). MARKET and EXECUTION have no validator yet: they can be held at SHADOW or ADVISORY, not GATING.
Must never: use a bar after the event to make the score or the barrier (only the label looks ahead, and only in research);
promote past the evidence; touch an order.
Dependencies: trading.signal_library (scores, ranks), trading.backtest (bars), trading.overfit (fingerprint), config_store.
Consumers: trading_api, strategy_registry (LIVE activation). Architectural position: Stage 3/4 research governance.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store

STAGES = ('SHADOW', 'ADVISORY', 'GATING')


def forward_returns(bars: list[dict], h: int) -> list[float | None]:
    c = [float(b['close']) for b in bars]
    return [c[i + h] / c[i] - 1 if i + h < len(c) and c[i] else None for i in range(len(c))]


def _atr(bars: list[dict], n: int = 14) -> list[float | None]:
    out, trs = [], []
    for i, b in enumerate(bars):
        pc = float(bars[i - 1]['close']) if i else float(b['close'])
        trs.append(max(float(b['high']) - float(b['low']), abs(float(b['high']) - pc), abs(float(b['low']) - pc)))
        out.append(sum(trs[-n:]) / n if len(trs) >= n else None)
    return out


def triple_barrier(bars: list[dict], h: int, k: float = 1.0) -> list[int | None]:
    atr = _atr(bars)
    out: list[int | None] = []
    for i in range(len(bars)):
        if atr[i] is None or i + h >= len(bars):
            out.append(None)
            continue
        c0 = float(bars[i]['close'])
        up, dn, lab = c0 + k * atr[i], c0 - k * atr[i], 0
        for j in range(i + 1, i + h + 1):
            hi, lo = float(bars[j]['high']), float(bars[j]['low'])
            if hi >= up and lo <= dn:
                lab = 1 if float(bars[j]['close']) >= c0 else -1   # both touched within one bar: the bar's close decides
                break
            if hi >= up:
                lab = 1
                break
            if lo <= dn:
                lab = -1
                break
        out.append(lab)
    return out


def _spearman(a: list[float], b: list[float]) -> float | None:
    from .signal_library import _corr, _rank
    return _corr(_rank(a), _rank(b)) if len(a) >= 3 else None


def evaluate(bars: list[dict], scores: list[float | None], horizon: int = 5, folds: int = 5) -> dict:
    fwd = forward_returns(bars, horizon)
    lab = triple_barrier(bars, horizon)
    n = len(bars)
    size = n // folds
    fold_out, keep, purged = [], [], 0
    for f in range(folds):
        lo, hi = f * size + (horizon if f else 0), (f + 1) * size if f < folds - 1 else n
        xs, ys = [], []
        for i in range(lo, hi):
            if scores[i] is None or fwd[i] is None:
                continue
            if i + horizon >= hi:            # its label window crosses into the next fold: purged
                purged += 1
                continue
            xs.append(float(scores[i])); ys.append(fwd[i]); keep.append(i)
        fold_out.append({'fold': f + 1, 'events': len(xs), 'ic': None if len(xs) < 10 else _round(_spearman(xs, ys))})
    ics = [x['ic'] for x in fold_out if x['ic'] is not None]
    ic_mean = sum(ics) / len(ics) if ics else None
    ic_sd = math.sqrt(sum((x - ic_mean) ** 2 for x in ics) / (len(ics) - 1)) if len(ics) > 1 else None
    hits = [(scores[i] > 0) == (fwd[i] > 0) for i in keep if scores[i] != 0 and fwd[i] != 0]
    probs = [(min(100.0, max(-100.0, float(scores[i]))) + 100) / 200 for i in keep if lab[i] in (1, -1)]
    outcome = [1 if lab[i] == 1 else 0 for i in keep if lab[i] in (1, -1)]
    brier = sum((p - o) ** 2 for p, o in zip(probs, outcome)) / len(probs) if probs else None
    base = sum(outcome) / len(outcome) if outcome else None
    brier_base = sum((base - o) ** 2 for o in outcome) / len(outcome) if outcome else None
    bins = []
    for b in range(10):
        pts = [(p, o) for p, o in zip(probs, outcome) if b / 10 <= p < (b + 1) / 10 or (b == 9 and p == 1.0)]
        bins.append({'bin': f'{b * 10}–{(b + 1) * 10}%', 'mean_p': _round(sum(p for p, _ in pts) / len(pts)) if pts else None,
                     'observed': _round(sum(o for _, o in pts) / len(pts)) if pts else None, 'count': len(pts)})
    return {'events': len(keep), 'purged': purged, 'horizon_bars': horizon, 'folds': fold_out,
            'ic_mean': _round(ic_mean), 'ic_t': _round(ic_mean / ic_sd * math.sqrt(len(ics))) if ic_sd else None,
            'ir': _round(ic_mean / ic_sd) if ic_sd else None, 'hit_rate': _round(sum(hits) / len(hits)) if hits else None,
            'brier': _round(brier), 'brier_baseline': _round(brier_base),
            'brier_skill': _round(1 - brier / brier_base) if brier is not None and brier_base else None,
            'labelled_events': len(probs), 'reliability': bins}


def _round(x, d: int = 4):
    return None if x is None else round(x, d)


def suggest(m: dict, th: dict) -> str:
    n = m.get('labelled_events') or m.get('events') or 0
    if n >= th['gating_min'] and (m.get('brier_skill') or 0) > 0 and (m.get('ic_t') or 0) >= 2:
        return 'GATING'
    if n >= th['advisory_min'] and (m.get('ic_mean') or 0) > 0 and (m.get('ic_t') or 0) >= 1.5:
        return 'ADVISORY'
    return 'SHADOW'


def thresholds(db) -> dict:
    return {'advisory_min': int(store.policy(db, 'validation_advisory_min', 200)), 'gating_min': int(store.policy(db, 'validation_gating_min', 1000))}


# ---------- registry ----------

class ValidationIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    intelligence: Literal['SIGNAL', 'OPTIONS']
    subject: str = Field(min_length=1, max_length=80, description='SIGNAL: a definition code or a formula kind; OPTIONS: an underlying')
    account_id: UUID | None = None
    broker_symbol: str | None = Field(None, max_length=64)
    timeframe: str | None = Field(None, pattern=r'^(M1|M5|M15|M30|H1|H4|D1)$')
    range_from: datetime | None = None
    range_to: datetime | None = None
    horizon_bars: int = Field(5, ge=1, le=500)
    folds: int = Field(5, ge=3, le=12)


def _signal_scores(db, subject: str, bars: list[dict], tf: str) -> list[float | None]:
    from . import signal_library as sl
    d = next((x for x in sl.definitions(db) if x['code'] == subject), None)
    if d is None:
        if subject not in sl.LIBRARY:
            raise HTTPException(404, f'No signal definition or formula {subject}.')
        series = sl.compute(subject, None, bars)
    else:
        series = sl.score_series(d, bars, tf)
    return [None if x is None else float(x[0]) for x in series]


def validate(actor: str, data: ValidationIn) -> dict:
    from . import overfit
    with store.transaction('read') as db:
        th = thresholds(db)
        if data.intelligence == 'SIGNAL':
            if not (data.account_id and data.broker_symbol and data.timeframe and data.range_from and data.range_to):
                raise HTTPException(422, 'A signal is validated on stored bars: give the account, symbol, timeframe and period.')
            from .backtest import load_bars
            bars, _src = load_bars(db, data.account_id, data.broker_symbol, data.timeframe, data.range_from, data.range_to)
            if len(bars) < data.folds * (data.horizon_bars + 20):
                raise HTTPException(422, f'Only {len(bars)} bars: too few for {data.folds} folds at a {data.horizon_bars}-bar horizon.')
            metrics = evaluate(bars, _signal_scores(db, data.subject, bars, data.timeframe), data.horizon_bars, data.folds)
            data_hash = overfit.fingerprint(bars)
        else:
            metrics, data_hash = _options_metrics(db, data.subject, data.horizon_bars)
    metrics['suggested'] = suggest(metrics, th)
    metrics['thresholds'] = th
    vid = uuid4()
    with store.transaction('write') as db:
        db.execute("""INSERT INTO intel_validations(id, intelligence, subject, account_id, broker_symbol, timeframe, range_from, range_to, horizon_bars,
                      data_hash, metrics, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (vid, data.intelligence, data.subject, str(data.account_id) if data.account_id else None, data.broker_symbol, data.timeframe,
                    data.range_from, data.range_to, data.horizon_bars, data_hash, Jsonb(metrics), actor))
        db.execute("INSERT INTO intel_stages(intelligence, subject, stage, set_by, reason) VALUES (%s,%s,'SHADOW',%s,'first validation') "
                   'ON CONFLICT DO NOTHING', (data.intelligence, data.subject, actor))
        store.audit(db, actor, 'VALIDATE_INTELLIGENCE', 'intelligence', f'{data.intelligence}:{data.subject}', None,
                    {'suggested': metrics['suggested'], 'events': metrics.get('events'), 'data_hash': data_hash}, '')
    return {'id': str(vid), 'intelligence': data.intelligence, 'subject': data.subject, 'data_hash': data_hash, 'metrics': metrics}


def _options_metrics(db, underlying: str, horizon_min: int) -> tuple[dict, str]:
    """The options intelligence's own forecasts (p_up) against their labels, in time order, folded the same way."""
    import hashlib
    rows = db.execute("""SELECT s.taken_at, s.p_up, l.up FROM fno_signals s JOIN fno_signal_labels l ON l.signal_id=s.id
                         WHERE s.underlying=%s AND s.horizon_min=%s ORDER BY s.taken_at""", (underlying, horizon_min)).fetchall()
    if len(rows) < 30:
        raise HTTPException(422, f'{len(rows)} labelled forecasts for {underlying} at {horizon_min} minutes: at least 30 are needed.')
    p = [float(r['p_up']) for r in rows]
    o = [1 if r['up'] else 0 for r in rows]
    brier = sum((a - b) ** 2 for a, b in zip(p, o)) / len(p)
    base = sum(o) / len(o)
    bb = sum((base - b) ** 2 for b in o) / len(o)
    folds, size = [], len(p) // 5
    for f in range(5):
        xs, ys = p[f * size:(f + 1) * size], o[f * size:(f + 1) * size]
        folds.append({'fold': f + 1, 'events': len(xs), 'ic': _round(_spearman(xs, [float(y) for y in ys]))})
    ics = [x['ic'] for x in folds if x['ic'] is not None]
    m = sum(ics) / len(ics) if ics else None
    sd = math.sqrt(sum((x - m) ** 2 for x in ics) / (len(ics) - 1)) if len(ics) > 1 else None
    bins = []
    for b in range(10):
        pts = [(a, c) for a, c in zip(p, o) if b / 10 <= a < (b + 1) / 10 or (b == 9 and a == 1.0)]
        bins.append({'bin': f'{b * 10}–{(b + 1) * 10}%', 'mean_p': _round(sum(a for a, _ in pts) / len(pts)) if pts else None,
                     'observed': _round(sum(c for _, c in pts) / len(pts)) if pts else None, 'count': len(pts)})
    h = hashlib.sha256(str([(r['taken_at'].isoformat(), str(r['p_up']), r['up']) for r in rows]).encode()).hexdigest()
    return ({'events': len(p), 'labelled_events': len(p), 'purged': 0, 'horizon_bars': horizon_min, 'folds': folds, 'ic_mean': _round(m),
             'ic_t': _round(m / sd * math.sqrt(len(ics))) if sd else None, 'ir': _round(m / sd) if sd else None, 'hit_rate': None,
             'brier': _round(brier), 'brier_baseline': _round(bb), 'brier_skill': _round(1 - brier / bb) if bb else None, 'reliability': bins}, h)


class StageIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    intelligence: Literal['SIGNAL', 'OPTIONS', 'MARKET', 'EXECUTION']
    subject: str = Field(min_length=1, max_length=80)
    stage: Literal['SHADOW', 'ADVISORY', 'GATING']
    validation_id: UUID | None = None
    reason: str = Field(min_length=5, max_length=500)


def set_stage(actor: str, data: StageIn) -> dict:
    with store.transaction('update') as db:
        before = db.execute('SELECT * FROM intel_stages WHERE intelligence=%s AND subject=%s FOR UPDATE', (data.intelligence, data.subject)).fetchone()
        current = before['stage'] if before else 'SHADOW'
        if STAGES.index(data.stage) > STAGES.index(current):
            v = db.execute('SELECT * FROM intel_validations WHERE id=%s AND intelligence=%s AND subject=%s',
                           (str(data.validation_id), data.intelligence, data.subject)).fetchone() if data.validation_id else None
            if not v:
                raise HTTPException(422, 'Promotion needs evidence: choose a validation of this subject.')
            supports = (v['metrics'] or {}).get('suggested', 'SHADOW')
            if STAGES.index(data.stage) > STAGES.index(supports):
                raise HTTPException(422, f'The evidence supports {supports}, not {data.stage}: validate on more or newer data first.')
        row = db.execute("""INSERT INTO intel_stages(intelligence, subject, stage, validation_id, set_by, reason) VALUES (%s,%s,%s,%s,%s,%s)
                            ON CONFLICT (intelligence, subject) DO UPDATE SET stage=EXCLUDED.stage, validation_id=EXCLUDED.validation_id,
                            set_by=EXCLUDED.set_by, reason=EXCLUDED.reason, set_at=now(), version=intel_stages.version+1 RETURNING *""",
                         (data.intelligence, data.subject, data.stage, str(data.validation_id) if data.validation_id else None, actor, data.reason)).fetchone()
        store.audit(db, actor, 'SET_INTELLIGENCE_STAGE', 'intelligence', f'{data.intelligence}:{data.subject}',
                    {'stage': current}, {'stage': data.stage, 'validation_id': str(data.validation_id) if data.validation_id else None}, data.reason)
    return store.clean(dict(row))


def stages(db) -> list[dict]:
    rows = db.execute("""SELECT s.*, v.metrics->>'suggested' AS evidence_supports, v.created_at AS validated_at FROM intel_stages s
                         LEFT JOIN LATERAL (SELECT metrics, created_at FROM intel_validations x WHERE x.intelligence=s.intelligence AND x.subject=s.subject
                                            ORDER BY created_at DESC LIMIT 1) v ON true ORDER BY s.intelligence, s.subject""").fetchall()
    return [store.clean(dict(r)) for r in rows]


def listing(db, limit: int = 100) -> list[dict]:
    return [store.clean(dict(r)) for r in db.execute('SELECT * FROM intel_validations ORDER BY created_at DESC LIMIT %s', (limit,)).fetchall()]


def live_gate_problem(db, algorithm: str, parameters: dict) -> str | None:
    """S-4.8: on LIVE, a SIGNAL_BLEND strategy's signals must be at GATING (as a definition of that formula or the formula)."""
    if algorithm != 'SIGNAL_BLEND':
        return None
    from .signal_library import core_params_of
    missing = []
    for c in (parameters.get('components') or []) + (parameters.get('gates') or []):
        kind = c.get('kind')
        ok = db.execute("SELECT 1 FROM intel_stages WHERE intelligence='SIGNAL' AND subject=%s AND stage='GATING'", (kind,)).fetchone()
        if not ok:
            for d in db.execute("SELECT d.code, d.parameters FROM sig_definitions d JOIN intel_stages s ON s.intelligence='SIGNAL' AND s.subject=d.code "
                                "AND s.stage='GATING' WHERE d.kind=%s", (kind,)).fetchall():
                if core_params_of(kind, d['parameters']) == core_params_of(kind, c.get('parameters')):
                    ok = True
                    break
        if not ok:
            missing.append(kind)
    if missing:
        return ('SIGNALS_NOT_VALIDATED: on LIVE every signal of a blend must be at the GATING stage (Strategies › Validation); not yet: '
                + ', '.join(sorted(set(missing))))
    return None
