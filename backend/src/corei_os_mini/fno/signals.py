"""The options intelligence's learning record: store each signal, label its outcome, measure and calibrate (release 1.0.0).

Why it exists: an intelligence that never checks itself is an opinion. Every forecast is stored with the exact inputs it
used; when the horizon has passed, the first stored read at or after it labels the outcome. The report compares the model
with two baselines (a coin flip and 30-minute momentum) by Brier score, per regime and per probability bucket, and the
calibration that replaces the prior is fitted from these labels alone.
Purpose: `record`, `label_due`, `calibration`, `report`.
Responsibilities: insert-only signal and label rows (a label is a new row, never an edit); labels from market event time
(read times), same IST session only; a calibration only after `min_samples` labels; an honest verdict ("not enough
labels", "does not beat momentum", …).
Must never: label from the machine clock, use a read later than the label window, change a stored signal, or claim an
edge the numbers do not show.
Dependencies: config_store (via the caller's transaction), fno.forecast (isotonic), fno.option_math (IST).
Consumers: fno.intelligence, the option-chain scheduler (shadow signals and labelling), oc_api /intel and /intel/report.
Architectural position: persistence and evaluation of the intelligence layer.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from psycopg.types.json import Jsonb

from . import forecast as ff
from . import option_math as om

LABEL_WINDOW_MIN = 30   # the first read up to this many minutes after the horizon labels the signal


def _js(x):
    return Jsonb(json.loads(json.dumps(x, default=str)))


def record(db, source: str, snap: dict, out: dict, actor: str, desk_id=None) -> str | None:
    """Store one evaluated signal (fno.intelligence.evaluate output). Returns its id, or None when this read, horizon and
    desk already has one (the first stays: a signal is never rewritten)."""
    fc, ev = out['forecast'], out['trade']
    sid = uuid4()
    r = db.execute("""INSERT INTO fno_signals(id, source, desk_id, underlying, expiry, snapshot_id, taken_at, horizon_min, spot, model,
                      p_up_raw, p_up, p_momentum, regime, features, forecast, chosen, decision, actor)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                   (sid, source, str(desk_id) if desk_id else None, snap['underlying'], snap['expiry'], snap['id'], snap['taken_at'], fc['horizon_min'],
                    Decimal(str(out['features']['spot'])), fc.get('model_used', fc['model']), fc['p_up_raw'], fc['p_up'], fc['p_momentum'], out['regime']['regime'],
                    _js(out['features']), _js({k: v for k, v in fc.items() if k != 'contributions'} | {'contributions': fc['contributions']}),
                    _js(ev.get('chosen')) if ev.get('chosen') else None, ev['decision'], actor)).fetchone()
    return str(r['id']) if r else None


def _mid(s: dict | None) -> float | None:
    if not s:
        return None
    b, a, l_ = s.get('bid'), s.get('ask'), s.get('ltp')
    try:
        b, a, l_ = (None if v is None else float(v) for v in (b, a, l_))
    except (TypeError, ValueError):
        return None
    return (a + b) / 2 if b and a and a >= b > 0 else l_


def _chosen_pnl(chosen: dict | None, rows: list[dict], lot: float) -> Decimal | None:
    """The chosen trade's value change per lot at the label read, from mid prices (model mark, before costs)."""
    if not chosen or not rows:
        return None
    by = {(str(x.get('strike_text') or x.get('strike')), k): x.get(k.lower()) for x in rows for k in ('CE', 'PE')}
    by |= {(str(int(float(x['strike']))) if float(x['strike']).is_integer() else str(x['strike']), k): x.get(k.lower()) for x in rows for k in ('CE', 'PE')}
    now_v = 0.0
    for lg in chosen.get('legs') or []:
        m = _mid(by.get((lg['strike'], lg['kind'])))
        if m is None:
            return None
        now_v += m if lg['side'] == 'BUY' else -m
    entry = float(chosen['entry']) * (1 if chosen.get('debit') else -1)
    return Decimal(str(round((now_v - entry) * lot, 2)))


def label_due(db, limit: int = 500) -> int:
    """Label every signal whose horizon has passed, from the first read of the same underlying within the label window
    (same IST day). Signals with no such read stay unlabelled and are counted in the report."""
    rs = db.execute("""SELECT s.id, s.tenant_id, s.underlying, s.expiry, s.taken_at, s.horizon_min, s.spot, s.chosen, (s.features->>'reads') AS reads
                       FROM fno_signals s LEFT JOIN fno_signal_labels l ON l.signal_id=s.id
                       WHERE l.signal_id IS NULL AND EXISTS (SELECT 1 FROM oc_snapshots o WHERE o.underlying=s.underlying AND o.tenant_id=s.tenant_id
                             AND o.taken_at >= s.taken_at + make_interval(mins => s.horizon_min)
                             AND o.taken_at <= s.taken_at + make_interval(mins => s.horizon_min + %s))
                       ORDER BY s.taken_at LIMIT %s""", (LABEL_WINDOW_MIN, limit)).fetchall()
    n = 0
    for s in rs:
        due = s['taken_at'] + timedelta(minutes=s['horizon_min'])
        day = s['taken_at'].astimezone(om.IST).date()
        snap = db.execute("""SELECT id, taken_at, spot, expiry, rows, metrics FROM oc_snapshots WHERE underlying=%s AND taken_at >= %s AND taken_at <= %s
                             AND spot IS NOT NULL AND tenant_id=%s ORDER BY (expiry = %s) DESC, taken_at LIMIT 1""",
                          (s['underlying'], due, due + timedelta(minutes=LABEL_WINDOW_MIN), str(s['tenant_id']), s['expiry'])).fetchone()   # 1.42.0: its own organisation's reads
        if not snap or snap['taken_at'].astimezone(om.IST).date() != day:
            continue
        spot0, spot1 = float(s['spot']), float(snap['spot'])
        lot = float(((snap.get('metrics') or {}).get('lot_size')) or (s['chosen'] or {}).get('lot_size') or 0) or None
        pnl = _chosen_pnl(s['chosen'], snap['rows'] or [], lot) if lot and snap['expiry'] == s['expiry'] else None
        db.execute("""INSERT INTO fno_signal_labels(signal_id, label_snapshot_id, label_taken_at, spot_after, up, move_pct, chosen_pnl_lot)
                      VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                   (s['id'], snap['id'], snap['taken_at'], snap['spot'], spot1 > spot0, Decimal(str(round((spot1 - spot0) / spot0 * 100, 4))), pnl))
        n += 1
    return n


def _labelled(db, underlying: str | None, horizon: int | None, days: int, model: str | None = None, source: str | None = None) -> list[dict]:
    return [dict(r) for r in db.execute(
        """SELECT s.source, s.underlying, s.horizon_min, s.model, s.regime, s.p_up_raw::float AS p_raw, s.p_up::float AS p, s.p_momentum::float AS p_mom,
                  s.decision, s.chosen IS NOT NULL AS has_trade, s.forecast->'models' AS models, l.up, l.move_pct::float AS move_pct, l.chosen_pnl_lot::float AS pnl
           FROM fno_signals s JOIN fno_signal_labels l ON l.signal_id=s.id
           WHERE (%s::text IS NULL OR s.underlying=%s) AND (%s::int IS NULL OR s.horizon_min=%s) AND (%s::text IS NULL OR s.model=%s)
             AND (%s::text IS NULL OR s.source=%s) AND s.taken_at > (SELECT max(taken_at) FROM fno_signals) - make_interval(days => %s)""",
        (underlying, underlying, horizon, horizon, model, model, source, source, days)).fetchall()]


def calibration(db, underlying: str, horizon: int, model: str, min_samples: int, days: int = 120) -> dict:
    rows = _labelled(db, underlying, horizon, days, model)
    out = {'n': len(rows), 'min_samples': min_samples}
    if len(rows) < min_samples:
        return out
    steps = ff.isotonic([(r['p_raw'], int(r['up'])) for r in rows])
    out['steps'] = steps
    out['brier'] = round(sum((ff.apply_calibration(r['p_raw'], steps) - int(r['up'])) ** 2 for r in rows) / len(rows), 4)
    return out


def _brier(rows: list[dict], k: str) -> float | None:
    return round(sum((r[k] - int(r['up'])) ** 2 for r in rows) / len(rows), 4) if rows else None


def report(db, underlying: str | None, horizon: int | None, days: int = 30, source: str | None = None) -> dict:
    rows = _labelled(db, underlying, horizon, days, source=source)
    pending = db.execute("""SELECT count(*) AS n FROM fno_signals s LEFT JOIN fno_signal_labels l ON l.signal_id=s.id
                            WHERE l.signal_id IS NULL AND (%s::text IS NULL OR s.underlying=%s) AND (%s::int IS NULL OR s.horizon_min=%s)
                              AND s.taken_at > (SELECT max(taken_at) FROM fno_signals) - make_interval(days => %s)""", (underlying, underlying, horizon, horizon, days)).fetchone()['n']
    n = len(rows)
    called = [r for r in rows if r['p'] >= 0.55 or r['p'] <= 0.45]
    hit = round(100 * sum(1 for r in called if (r['p'] >= 0.55) == r['up']) / len(called), 1) if called else None
    b_model, b_raw, b_mom = _brier(rows, 'p'), _brier(rows, 'p_raw'), _brier(rows, 'p_mom')
    b_coin = 0.25 if rows else None
    bins = []
    for lo in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7):
        bucket = [r for r in rows if lo <= r['p'] < lo + 0.1 or (lo == 0.7 and r['p'] >= 0.8)]
        if bucket:
            bins.append({'from': lo, 'to': round(lo + 0.1, 1), 'n': len(bucket), 'predicted': round(sum(r['p'] for r in bucket) / len(bucket), 3),
                         'observed': round(sum(1 for r in bucket if r['up']) / len(bucket), 3)})
    regimes = {}
    for r in rows:
        g = regimes.setdefault(r['regime'], [])
        g.append(r)
    per_regime = [{'regime': k, 'n': len(v), 'brier': _brier(v, 'p'), 'brier_momentum': _brier(v, 'p_mom'),
                   'hit_rate': (lambda c: round(100 * sum(1 for x in c if (x['p'] >= 0.55) == x['up']) / len(c), 1) if c else None)(
                       [x for x in v if x['p'] >= 0.55 or x['p'] <= 0.45])} for k, v in sorted(regimes.items(), key=lambda kv: -len(kv[1]))]
    trades = [r['pnl'] for r in rows if r['pnl'] is not None and r['decision'] == 'PLAN']
    per_model = {}   # 1.1.0: every model scored every signal: compared on identical data
    for r in rows:
        for mid, pm in (r.get('models') or {}).items():
            per_model.setdefault(mid, []).append((float(pm) - int(r['up'])) ** 2)
    models = sorted(({'model': k, 'n': len(v), 'brier': round(sum(v) / len(v), 4)} for k, v in per_model.items()), key=lambda m: m['brier'])
    if n < 100:
        verdict = f'NOT_ENOUGH: {n} labelled signal(s); at least 100 are needed before any conclusion (the prior stays capped at 0.35–0.65).'
    elif b_model is not None and b_mom is not None and b_model < min(b_coin, b_mom):
        verdict = f'EDGE: the model (Brier {b_model}) beats momentum ({b_mom}) and a coin flip (0.25) over {n} signals — still paper only until the owner approves.'
    else:
        verdict = f'NO_EDGE: the model (Brier {b_model}) does not beat momentum ({b_mom}) and a coin flip (0.25) over {n} signals — treat its direction as noise.'
    return {'n': n, 'pending': pending, 'days': days, 'models': models, 'brier': {'model': b_model, 'prior_raw': b_raw, 'momentum': b_mom, 'coin_flip': b_coin},
            'hit_rate': hit, 'called': len(called), 'bins': bins, 'regimes': per_regime,
            'trades': {'n': len(trades), 'avg_pnl_lot': round(sum(trades) / len(trades), 2) if trades else None,
                       'win_rate': round(100 * sum(1 for x in trades if x > 0) / len(trades), 1) if trades else None,
                       'note': 'Mark-to-model at the label read, before costs.'},
            'verdict': verdict, 'as_of': datetime.now().isoformat(timespec='seconds')}
