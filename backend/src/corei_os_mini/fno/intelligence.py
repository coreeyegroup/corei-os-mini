"""Options intelligence pipeline: read → features → regime → forecast → expected-value trade (release 1.0.0).

Why it exists: one place runs the whole decision for an underlying, the same way for the desk (on demand), for the
scheduler's shadow signals (every read) and for tests, so what the screen shows, what is recorded and what is measured
are the same computation.
Purpose: `evaluate(db, underlying, s, now, engine_score)` → the read used, features, regime, forecast, the ranked trades
and the decision; `shadow(db, snap)` → the same with the desk defaults, recorded as a SHADOW signal.
Responsibilities: resolve the desk's expiry, load the newest read and the day's reads of that expiry, the contract spec,
the calibration (when enabled and enough labels exist), the desk's gates; return everything with its provenance.
Must never: send or stage an order (a chosen trade becomes a basket only through the desk, risk and the order engine),
or use the machine clock for market logic (`now` only measures read age and picks today's expiry).
Dependencies: fno.calendar, fno.chain, fno.rules, fno.features, fno.regime, fno.forecast, fno.ev, fno.signals,
fno.options_engine.
Consumers: oc_api (/api/oc/intel), fno.scheduler (shadow signals).
Architectural position: application service over the F&O domain modules; reads the database, writes only via signals.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException

from . import calendar as fcal
from . import events as fev
from . import chain, ev, regime, rules
from . import features as ft
from . import models as fm
from . import forecast as ff
from . import options_engine as oe
from . import signals


def run(db, snap: dict, s: oe.Settings, now: datetime, engine_score: float | None = None) -> dict:
    """The pipeline on one stored read (with rows and intel)."""
    hist = chain.history(db, snap['underlying'], snap['expiry'], limit=400, with_intel=False)
    spec = rules.contract_spec(db, snap['underlying'], snap['expiry'], snap['taken_at'].astimezone(fcal.IST).date())
    ev_near = fev.near(db, snap['underlying'], snap['taken_at'], s.intel.horizon_min)
    fx = ft.compute(snap, hist, ev_near)
    reg = regime.classify(fx['features'])
    cal = signals.calibration(db, snap['underlying'], s.intel.horizon_min, ff.MODEL, s.intel.min_samples) if s.intel.use_calibration else None
    fc = ff.forecast(fx['features'], reg, s.intel.horizon_min, engine_score, cal)
    scores = fm.score_all(db, snap['underlying'], s.intel.horizon_min, s.intel.min_samples, fc['contributions'], fc['p_up_raw'])
    use = fm.pick(db, snap['underlying'], s.intel.horizon_min, s.intel.min_samples, s.intel.model)
    if use != 'prior-v1':   # a trained model drives the decision; the prior's view stays in `models` for the report
        n = fm.train(db, snap['underlying'], s.intel.horizon_min, s.intel.min_samples)['n']
        fc = ff.forecast(fx['features'], reg, s.intel.horizon_min, engine_score, cal, (use, scores[use], n))
    fc['models'] = scores
    fc['model_used'] = use
    held = oe.gates(snap, snap.get('intel') or {}, s, now, snap['expiry'])
    if reg['regime'] == 'EVENT' and not s.intel.trade_through_events:
        held = held + [f"EVENT: {fx['features']['event']} in {fx['features']['event_minutes']:.0f} min (trade through events is off)"]
    trade = ev.rank(snap, spec, fc, s, snap['taken_at'].astimezone(fcal.IST).date(), held)
    trade['evidence'] = fc['calibration']['state']   # PRIOR: the value rests on an unmeasured forecast — paper until the report shows an edge
    return {'underlying': snap['underlying'], 'expiry': snap['expiry'], 'snapshot_id': str(snap['id']), 'taken_at': snap['taken_at'],
            'read_age_s': round((now - snap['taken_at']).total_seconds()), 'features': fx['features'], 'missing': fx['missing'],
            'regime': reg, 'forecast': fc, 'trade': trade, 'decision': trade['decision'],
            'levels': (snap.get('intel') or {}).get('levels') or {}, 'events': ev_near}


def evaluate(db, underlying: str, s: oe.Settings, now: datetime, engine_score: float | None = None) -> dict:
    exp = fcal.resolve(db, underlying, s.rule_for(underlying), now.astimezone(fcal.IST).date())
    if not exp.get('expiry'):
        raise HTTPException(409, exp.get('reason') or 'No expiry.')
    snap = chain.latest(db, underlying, exp['expiry'])
    if not snap:
        raise HTTPException(409, f"No {underlying} {exp['expiry']} chain has been read yet — schedule a read of the desk's expiry (Read coverage).")
    if not snap.get('rows'):
        raise HTTPException(409, 'The newest read has no per-strike rows (pruned or empty): read the chain again.')
    return {**run(db, snap, s, now, engine_score), 'expiry_source': exp['source']}


def shadow(db, snap: dict, now: datetime) -> str | None:
    """A shadow signal on a fresh read with the desk defaults: the learning data, recorded whether or not anyone trades."""
    s = oe.Settings(underlyings=[snap['underlying']])
    if not s.intel.record_shadow or not snap.get('rows'):
        return None
    out = run(db, snap, s, now)
    return signals.record(db, 'SHADOW', snap, out, 'scheduler')
