"""Signal Truth Engine · the research factory and live truth (1.39.0, DEC-191, MW-87): layers 6–7.

Why it exists: "does this formula work here?" needs a lot of research and back-testing, and doing it by hand for a
hundred formulas × instruments × timeframes never happens. The factory does it every night for every signal formula on
every collected instrument, records what it found as one cell per formula × instrument × timeframe, and moves each cell
through written statuses so that only formulas that proved themselves can reach execution. Live results are then
checked against what was predicted, and a formula that stops working is put on Watch by itself.
Purpose:
  DEFAULTS, SettingsIn, settings(db), save_settings(...)   the research configuration (barriers, horizon, costs, folds,
      embargo, shrinkage strength, promotion bars, Brain parameters), versioned and audited.
  analyse(bars, feats, scores, ...)    one cell from bars and a formula's scores (pure: used by the factory and the tests):
      events → trade replay on the formula's side and on the opposite side (the random-direction baseline) →
      uniqueness weights → context fingerprints → shrunk rates of TP1/TP2/SL/time-out with bands → purged walk-forward
      calibration → edge over random and its t-statistic → stability by year and market state → stop/targets learned
      from MAE/MFE → when it works and when it fails → a stored count tree for "conditions like now".
  run(trigger, actor, scope)           the factory: every instrument × timeframe × signal formula, priors pooled across
      instruments (all → asset class → cell), Benjamini–Hochberg across the run, then the status rules:
        NEEDS_DATA  the formula needs data the platform does not collect;
        CANDIDATE   measured, not (yet) proven;
        VALIDATED   n_eff ≥ min cases, edge over random > 0 after costs, t ≥ t_min, q ≤ FDR, calibration error ≤ max,
                    edge positive in ≥ stability share of years;
        PRODUCTION  only by a person (Risk approver), from VALIDATED, with a reason;
        WATCH       a VALIDATED/PRODUCTION cell that failed a run or drifted live; recovers when it passes again;
        RETIRED     after `retire_after` failed runs on Watch, or by a person.
  set_status(actor, cell_id, status, reason)   a person's move (audited; log insert-only).
  predict(cell, ctx)                   the cell's probabilities in a given context (the count tree).
  record_live / resolve_live / drift   L7: every live prediction stored, resolved from later bars, checked with a
      sequential z-test; a drifting cell goes to Watch and every AUTO watch using it drops to ASK.
  due / start_background               the nightly run (after the configured hour, once a day, never two at once).
Must never: change a strategy, place an order, promote a cell to PRODUCTION by itself, use a bar after the event bar to
find the event, or hide how many tests were made (q-values are across the whole run).
Dependencies: trading.truth_events, truth_context, truth_stats, trading.ideas (history: the runtime's own bars and
features), trading.strategy_lib (the formulas), config_store, alerts.
Consumers: trading.brain, trading.cockpit, cockpit_api, trading.runtime (nightly start and live resolution).
Architectural position: Stage 3/4 research service with its own tables (truth_*).
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import config_store as store
from . import strategy_lib, truth_context as tc, truth_events as te, truth_stats as ts

log = logging.getLogger(__name__)
UTC = timezone.utc
STATUSES = ('NEEDS_DATA', 'CANDIDATE', 'VALIDATED', 'PRODUCTION', 'WATCH', 'RETIRED')
EXECUTABLE = ('VALIDATED', 'PRODUCTION')
HISTORY_ALL = 1_000_000   # upper bound on bars read when history_bars is 0 (every stored bar)
LABEL_KEYS = {'tp1': 'tp1_before_sl', 'tp2': 'tp2', 'sl': 'sl', 'timeout': 'timeout'}

DEFAULTS: dict = {
    # trade replay (L2)
    'sl_atr': 1.0, 'tp1_atr': 1.0, 'tp2_atr': 2.0, 'partial': 0.5, 'breakeven': True, 'atr_period': 14,
    'horizon': {'M5': 48, 'M15': 32, 'M30': 24, 'H1': 24, 'H4': 20, 'D1': 15, 'W1': 10},
    'slippage_bps': 1.0, 'commission_bps': 0.0,
    # events (L1)
    'threshold': 40.0, 'buckets': [50.0, 70.0, 90.0],
    # context (L3)
    'path': ['bucket', 'regime', 'vol', 'session'], 'event_window_hours': 2.0, 'context_symbols': {},
    # estimation and validation (L4–L5)
    'prior_strength': 20.0, 'folds': 5, 'embargo_bars': 10, 'min_cases': 30, 't_min': 3.0, 'fdr_q': 0.10,
    'ece_max': 0.05, 'stability_min': 0.6, 'retire_after': 2, 'events_kept': 300,
    # factory (L6)
    'enabled': True, 'run_hour_utc': 22, 'timeframes': ['M15', 'H1', 'H4', 'D1'], 'max_instruments': 10,
    'instruments': [], 'kinds': [], 'history_bars': 0,
    # live (L7)
    'live_min': 20, 'live_z_alarm': 2.5,
    # Combination Brain (Step 3)
    'brain_statuses': ['VALIDATED', 'PRODUCTION'], 'cluster_corr': 0.7, 'cluster_window': 500, 'min_regime_cases': 10,
    'conflict_min_p': 0.55, 'conflict_margin': 0.06, 'weight_cap': 0.4, 'weight_halflife': 50, 'weight_shrink': 0.5,
    'take_p': 0.55, 'kelly_fraction': 0.25, 'size_cap': 1.0, 'currency_budget': 3.0, 'top_k': [1, 2, 3, 5], 'meta_l2': 1.0,
    'meta_min_events': 30,
    # plan (Step 4)
    'entry': 'MARKET', 'valid_bars': 3, 'structure_bars': 20, 'sl_min_atr': 0.5, 'sl_max_atr': 3.0, 'grade_overrides': {},
    'sl_mode': 'LEARNED', 'min_plan_r': 0.0,
    # 1.47.0 (Part 2): a plan made on a bar that closed more than max_bar_age bars ago is never placed; the orders of a
    # plan end with the plan's validity (PLAN) or follow their own time in force (GTC).
    'max_bar_age': 2, 'order_lifetime': 'PLAN',
    # The size of a plan uses the book's equity. When the oldest price behind that equity is older than this many
    # minutes (0 = never asked) the size line says so (WARN) or no size is computed (REFUSE).
    'valuation_max_age_min': 60, 'valuation_stale': 'WARN',
    # 1.48.0 (Part 3): once exit fills confirm TP1, the stop of the entry still open is moved (MOVE) or only an alert
    # and a manual step are raised (ALERT, the behaviour before 1.48.0); to the entry's own fill price (ENTRY) or that
    # price plus the entry's cost counted twice (ENTRY_PLUS_COSTS).
    'tp1_stop': 'MOVE', 'tp1_stop_basis': 'ENTRY',
}


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sl_atr: float = Field(1.0, ge=0.2, le=10)
    tp1_atr: float = Field(1.0, ge=0.2, le=20)
    tp2_atr: float = Field(2.0, ge=0.3, le=40)
    partial: float = Field(0.5, ge=0, le=1)
    breakeven: bool = True
    atr_period: int = Field(14, ge=2, le=200)
    horizon: dict[str, int] = Field(default_factory=lambda: dict(DEFAULTS['horizon']))
    slippage_bps: float = Field(1.0, ge=0, le=500)
    commission_bps: float = Field(0.0, ge=0, le=500)
    threshold: float = Field(40.0, ge=1, le=99)
    buckets: list[float] = Field(default_factory=lambda: list(DEFAULTS['buckets']), min_length=1, max_length=6)
    path: list[str] = Field(default_factory=lambda: list(DEFAULTS['path']), max_length=6)
    event_window_hours: float = Field(2.0, ge=0, le=72)
    context_symbols: dict[str, str] = Field(default_factory=dict)
    prior_strength: float = Field(20.0, ge=0, le=1000)
    folds: int = Field(5, ge=3, le=20)
    embargo_bars: int = Field(10, ge=0, le=1000)
    min_cases: int = Field(30, ge=5, le=10000)
    t_min: float = Field(3.0, ge=0, le=10)
    fdr_q: float = Field(0.10, gt=0, le=1)
    ece_max: float = Field(0.05, gt=0, le=1)
    stability_min: float = Field(0.6, ge=0, le=1)
    retire_after: int = Field(2, ge=1, le=50)
    events_kept: int = Field(300, ge=50, le=2000)
    enabled: bool = True
    run_hour_utc: int = Field(22, ge=0, le=23)
    timeframes: list[str] = Field(default_factory=lambda: list(DEFAULTS['timeframes']), min_length=1, max_length=8)
    max_instruments: int = Field(10, ge=1, le=200)
    history_bars: int = Field(0, ge=0, le=1_000_000)   # 0 = every stored bar (1.40.4)
    instruments: list[str] = Field(default_factory=list, max_length=200)   # 'ACCOUNT_ID|SYMBOL'; empty = active plans
    kinds: list[str] = Field(default_factory=list, max_length=200)          # empty = every signal formula
    live_min: int = Field(20, ge=5, le=10000)
    live_z_alarm: float = Field(2.5, ge=1, le=10)
    brain_statuses: list[str] = Field(default_factory=lambda: list(DEFAULTS['brain_statuses']), min_length=1)
    cluster_corr: float = Field(0.7, ge=0.1, le=0.99)
    cluster_window: int = Field(500, ge=50, le=5000)
    min_regime_cases: int = Field(10, ge=1, le=1000)
    conflict_min_p: float = Field(0.55, ge=0.5, le=0.95)
    conflict_margin: float = Field(0.06, ge=0, le=0.5)
    weight_cap: float = Field(0.4, gt=0, le=1)
    weight_halflife: int = Field(50, ge=2, le=5000)
    weight_shrink: float = Field(0.5, ge=0, le=1)
    take_p: float = Field(0.55, ge=0.5, le=0.99)
    kelly_fraction: float = Field(0.25, gt=0, le=1)
    size_cap: float = Field(1.0, gt=0, le=3)
    currency_budget: float = Field(3.0, gt=0, le=100)
    top_k: list[int] = Field(default_factory=lambda: list(DEFAULTS['top_k']), min_length=1, max_length=8)
    meta_l2: float = Field(1.0, ge=0, le=1000)
    meta_min_events: int = Field(30, ge=10, le=10000)
    entry: str = Field('MARKET', pattern=r'^(MARKET|LIMIT_LINE)$')
    sl_mode: str = Field('LEARNED', pattern=r'^(LEARNED|STRUCTURE)$')   # 1.40.9: LEARNED = the stop research measured
    min_plan_r: float = Field(0.0, ge=-1, le=5)                        # 1.40.9: a TAKE needs the plan's expected R above this
    valid_bars: int = Field(3, ge=1, le=100)
    max_bar_age: int = Field(2, ge=0, le=100)
    order_lifetime: str = Field('PLAN', pattern=r'^(PLAN|GTC)$')
    valuation_max_age_min: int = Field(60, ge=0, le=100000)
    valuation_stale: str = Field('WARN', pattern=r'^(WARN|REFUSE)$')
    tp1_stop: str = Field('MOVE', pattern=r'^(MOVE|ALERT)$')
    tp1_stop_basis: str = Field('ENTRY', pattern=r'^(ENTRY|ENTRY_PLUS_COSTS)$')
    structure_bars: int = Field(20, ge=3, le=500)
    sl_min_atr: float = Field(0.5, ge=0.1, le=10)
    sl_max_atr: float = Field(3.0, ge=0.2, le=20)
    grade_overrides: dict[str, str] = Field(default_factory=dict)


class SaveSettingsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    value: dict
    version: int = Field(ge=1)
    reason: str = Field(min_length=5, max_length=500)


def _merge(value: dict | None) -> dict:
    out = json.loads(json.dumps(DEFAULTS))
    for k, v in (value or {}).items():
        if k in out:
            out[k] = v
    return out


def settings(db) -> dict:
    row = db.execute('SELECT value, version, updated_by, updated_at FROM truth_settings WHERE id=1').fetchone()
    if not row:
        return {**_merge(None), '_version': 1}
    return {**_merge(row['value']), '_version': row['version'], '_updated_by': row['updated_by'],
            '_updated_at': row['updated_at'].isoformat() if row['updated_at'] else None}


def save_settings(actor: str, data: SaveSettingsIn) -> dict:
    merged = _merge(data.value)
    try:
        checked = SettingsIn(**merged).model_dump()
    except ValidationError as exc:   # 1.47.0: a value outside its range is the person's mistake (422), not a server fault
        first = exc.errors()[0]
        raise HTTPException(422, f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}") from None
    bad = [s for s in checked['brain_statuses'] if s not in STATUSES]
    if bad:
        raise HTTPException(422, f'Unknown status: {", ".join(bad)}.')
    if checked['sl_min_atr'] > checked['sl_max_atr']:
        raise HTTPException(422, 'The smallest stop must not be wider than the widest stop.')
    unknown = [p for p in checked['path'] if p not in tc.FEATURES]
    if unknown:
        raise HTTPException(422, f'Unknown context feature: {", ".join(unknown)}.')
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM truth_settings WHERE id=1 FOR UPDATE').fetchone()
        if before['version'] != data.version:
            raise HTTPException(409, 'The research settings changed meanwhile; reload and try again.')
        after = db.execute('UPDATE truth_settings SET value=%s, version=version+1, updated_by=%s, updated_at=now() WHERE id=1 RETURNING *',
                           (Jsonb(checked), actor)).fetchone()
        store.audit(db, actor, 'UPDATE', 'truth settings', 1, store.clean(before), store.clean(after), data.reason)
    return {**checked, '_version': after['version']}


# ---------- one cell (pure) ----------

def _bt(bar) -> datetime:
    t = bar['bar_time']
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def replay(bars: list[dict], scores: list, atrs: list, cfg: dict, tf: str) -> list[dict]:
    """Every event of a score series with the trade on its side and on the opposite side (for the random baseline)."""
    horizon = int(cfg['horizon'].get(tf, 24))
    kw = dict(sl_atr=cfg['sl_atr'], tp1_atr=cfg['tp1_atr'], tp2_atr=cfg['tp2_atr'], horizon=horizon, partial=cfg['partial'],
              breakeven=cfg['breakeven'], slippage_bps=cfg['slippage_bps'], commission_bps=cfg['commission_bps'])
    out = []
    prev_i = None
    for ev in te.events(scores, cfg['threshold'], tuple(cfg['buckets'])):
        i = ev['i']
        sim = te.simulate(bars, i, ev['side'], atrs[i], **kw)
        if not sim or not sim.get('complete'):
            prev_i = i
            continue
        opp = te.simulate(bars, i, 'SELL' if ev['side'] == 'BUY' else 'BUY', atrs[i], **kw)
        if not opp or not opp.get('complete'):
            prev_i = i
            continue
        out.append({**ev, **sim, 'since': None if prev_i is None else i - prev_i, 'opp': opp})
        prev_i = i
    return out


def enrich(evs: list[dict], bars: list[dict], feats: list[dict] | None, scores: list, atrs: list, cfg: dict, market: str | None,
           events_at: list[datetime] | None, expiry_days: set | None, cross: list | None) -> list[dict]:
    """Weights (uniqueness), context fingerprints and the baseline per event."""
    w = te.uniqueness([(e['i'], e['exit']) for e in evs], len(bars))
    out = []
    for e, wt in zip(evs, w):
        ctx = tc.fingerprint(bars, feats, e['i'], e['side'], atr_value=atrs[e['i']], scores=scores, market=market, since=e['since'],
                             events_at=events_at, event_window_h=cfg['event_window_hours'], expiry_days=expiry_days, cross=cross,
                             bucket_value=e['bucket'])
        opp = e['opp']
        out.append({**{k: v for k, v in e.items() if k != 'opp'}, 'w': wt, 'ctx': ctx, 't': _bt(bars[e['i']]).isoformat(),
                    'year': _bt(bars[e['i']]).year,
                    'hit_base': (float(e['tp1_before_sl']) + float(opp['tp1_before_sl'])) / 2,
                    'r_base': (e['r'] + opp['r']) / 2})
    return out


def counts(evs: list[dict]) -> dict:
    return {lb: {'h': sum(e['w'] for e in evs if e[lb]), 'n': sum(e['w'] for e in evs)} for lb in ts.LABELS}


def analyse(evs: list[dict], cfg: dict, priors: dict | None = None) -> dict:
    """Statistics of one cell from its enriched events. `priors` per label (the level above); 0.5 / chance otherwise."""
    k = float(cfg['prior_strength'])
    path = tuple(cfg['path'])
    if not evs:
        return {'n_events': 0, 'n_eff': 0.0, 'stats': {'note': 'no events: the formula never acted on these bars'}}
    sw = sum(e['w'] for e in evs)
    priors = priors or {}
    labels = {}
    for short, lb in LABEL_KEYS.items():
        h = sum(e['w'] for e in evs if e[lb])
        prior = priors.get(lb, 0.5 if lb == 'tp1_before_sl' else h / sw if sw else 0.0)
        p = ts.shrink(h, sw, prior, k)
        lo, hi = ts.wilson(h, sw)
        labels[short] = {'p': round(p, 4), 'raw': round(h / sw, 4) if sw else None, 'band': [None if lo is None else round(lo, 4),
                                                                                           None if hi is None else round(hi, 4)],
                         'prior': round(prior, 4), 'borrowed': round(k / (sw + k), 4) if sw + k else 1.0}
    base_p = sum(e['w'] * e['hit_base'] for e in evs) / sw
    base_r = sum(e['w'] * e['r_base'] for e in evs) / sw
    exp_r = sum(e['w'] * e['r'] for e in evs) / sw
    tt = ts.weighted_t([e['r'] - e['r_base'] for e in evs], [e['w'] for e in evs])
    prior1 = priors.get('tp1_before_sl', 0.5)
    oos = ts.walk_forward(evs, 'tp1_before_sl', path, prior1, k, folds=int(cfg['folds']), embargo=int(cfg['embargo_bars']))
    cal = ts.calibration([p for _, p in oos], [e['tp1_before_sl'] for e, _ in oos], [e['w'] for e, _ in oos])
    oos_r = [e['r'] - e['r_base'] for e, _ in oos]
    oos_t = ts.weighted_t(oos_r, [e['w'] for e, _ in oos]) if oos else {'mean': None, 't': None, 'n_eff': 0}
    years = ts.stability(evs, lambda e: str(e['year']))
    states = ts.stability(evs, lambda e: e['ctx'].get('regime', 'NA'))
    lifts = {f: ts.lifts(evs, f, labels['tp1']['p'], k) for f in tc.FEATURES}
    pool = [x for f in tc.FEATURES for x in lifts[f] if x['enough'] and x['value'] != 'NA']
    works = sorted(pool, key=lambda x: -x['lift'])[:4]
    fails = sorted(pool, key=lambda x: x['lift'])[:4]
    sess = [x for x in lifts['session'] if x['enough']]
    return {
        'n_events': len(evs), 'n_eff': round(tt['n_eff'], 2),
        'p_tp1': labels['tp1']['p'], 'p_tp2': labels['tp2']['p'], 'p_sl': labels['sl']['p'], 'p_timeout': labels['timeout']['p'],
        'baseline_p': round(base_p, 4), 'edge_p': round(labels['tp1']['raw'] - base_p, 4) if labels['tp1']['raw'] is not None else None,
        'exp_r': round(exp_r, 4), 'edge_r': None if tt['mean'] is None else round(tt['mean'], 4),
        't_stat': None if tt['t'] is None else round(tt['t'], 3), 'p_value': tt['p'],
        'ece': cal['ece'], 'brier': cal['brier'], 'stability': years['share'],
        'stats': {
            'labels': labels, 'baseline': {'p_tp1': round(base_p, 4), 'r': round(base_r, 4)},
            'oos': {'n': len(oos), 'calibration': cal, 'edge_r': None if oos_t['mean'] is None else round(oos_t['mean'], 4),
                    't': None if oos_t['t'] is None else round(oos_t['t'], 3)},
            'years': years, 'states': states, 'suggest': ts.suggest(evs, sl_min=cfg['sl_min_atr'], sl_max=cfg['sl_max_atr']),
            'lifts': lifts, 'works_when': works, 'fails_when': fails,
            'best_session': sess[0] if sess else None, 'worst_session': sess[-1] if sess else None,
            'trie': ts.trie(evs, path), 'path': list(path), 'priors': {lb: round(v, 4) for lb, v in priors.items()},
            'config': {k2: cfg[k2] for k2 in ('sl_atr', 'tp1_atr', 'tp2_atr', 'partial', 'breakeven', 'threshold', 'slippage_bps',
                                              'commission_bps', 'prior_strength', 'folds', 'embargo_bars')},
            'kinds': {x: sum(1 for e in evs if e['kind'] == x) for x in ('ENTRY', 'FLIP', 'STEP')},
        },
    }


def kept_events(evs: list[dict], n: int) -> list[dict]:
    keep = ('t', 'side', 'kind', 'score', 'bucket', 'first', 'r', 'r_base', 'mfe', 'mae', 'bars_tp1', 'bars_tp2', 'bars_sl', 'w', 'ctx',
            'tp1_before_sl', 'tp2', 'sl', 'timeout', 'hit_base')
    return [{k: (round(e[k], 4) if isinstance(e.get(k), float) else e.get(k)) for k in keep} for e in evs[-n:]]


def validate(cell: dict, cfg: dict) -> list[str]:
    """Why a measured cell is not (yet) proven; empty = it passes every promotion bar."""
    why = []
    if (cell.get('n_eff') or 0) < cfg['min_cases']:
        why.append(f"{cell.get('n_eff') or 0:.0f} independent cases (need {cfg['min_cases']})")
    if cell.get('edge_r') is None or cell['edge_r'] <= 0:
        why.append('no edge over random after costs')
    if cell.get('t_stat') is None or cell['t_stat'] < cfg['t_min']:
        why.append(f"t {cell.get('t_stat')} below {cfg['t_min']}")
    if cell.get('q_value') is None or cell['q_value'] > cfg['fdr_q']:
        why.append(f"false-discovery q {None if cell.get('q_value') is None else round(cell['q_value'], 3)} above {cfg['fdr_q']}")
    if cell.get('ece') is not None and cell['ece'] > cfg['ece_max']:
        why.append(f"calibration error {cell['ece']} above {cfg['ece_max']}")
    if cell.get('stability') is not None and cell['stability'] < cfg['stability_min']:
        why.append(f"edge positive in only {round(100 * cell['stability'])} % of years")
    return why


def next_status(prev: str | None, fails: int, why: list[str], cfg: dict, needs_data: bool) -> tuple[str, int, str]:
    if needs_data:
        return ('RETIRED' if prev == 'RETIRED' else 'NEEDS_DATA'), 0, 'needs data the platform does not collect'
    ok = not why
    if prev == 'RETIRED':
        return 'RETIRED', fails, 'retired: a person resets it to Candidate'
    if prev == 'PRODUCTION':
        return ('PRODUCTION', 0, 'passed the run') if ok else ('WATCH', 1, 'failed the run: ' + '; '.join(why))
    if prev == 'WATCH':
        if ok:
            return 'VALIDATED', 0, 'recovered: passed the run again'
        fails += 1
        if fails >= cfg['retire_after']:
            return 'RETIRED', fails, f'failed {fails} runs on Watch: ' + '; '.join(why)
        return 'WATCH', fails, 'still failing: ' + '; '.join(why)
    if prev == 'VALIDATED':
        return ('VALIDATED', 0, 'passed the run') if ok else ('WATCH', 1, 'failed the run: ' + '; '.join(why))
    return ('VALIDATED', 0, 'passed every promotion bar') if ok else ('CANDIDATE', 0, '; '.join(why))


def predict(cell: dict, ctx: dict, k: float | None = None) -> dict:
    """The cell's probabilities in a context, from its stored count tree, shrunk toward its own unconditional rates."""
    st = cell.get('stats') or {}
    tr = st.get('trie')
    if not tr:
        return {}
    k = float(k if k is not None else st.get('config', {}).get('prior_strength', 20))
    path = tuple(st.get('path') or DEFAULTS['path'])
    out = {}
    for short, lb in LABEL_KEYS.items():
        prior = (st.get('priors') or {}).get(lb, (st.get('labels') or {}).get(short, {}).get('p', 0.5))
        out[short] = ts.trie_predict(tr, path, ctx, lb, prior, k)
    return out


# ---------- the factory (database) ----------

def _params_hash(params: dict | None) -> str:
    return 'default' if not params else hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]


def signal_kinds(cfg: dict) -> list[str]:
    reg = strategy_lib._ensure()
    kinds = [k for k, e in reg.items() if e['role'] == 'SIGNAL']
    if cfg.get('kinds'):
        kinds = [k for k in kinds if k in set(cfg['kinds'])]
    return sorted(kinds, key=lambda k: reg[k]['no'])


def needs_data(kind: str) -> bool:
    e = strategy_lib.get(kind)
    return any(d not in strategy_lib.COLLECTED for d in e['data'])


def instruments(db, cfg: dict) -> list[dict]:
    rows = db.execute("""SELECT DISTINCT ON (p.account_id, p.broker_symbol) p.account_id, p.broker_symbol, p.code, i.asset_class, i.symbol AS instrument,
                                i.market, i.base_currency, i.quote_currency
                         FROM md_collection_plans p LEFT JOIN cfg_instruments i ON i.id=p.instrument_id
                         WHERE p.status <> 'ARCHIVED' ORDER BY p.account_id, p.broker_symbol, p.created_at""").fetchall()
    items = [dict(r) for r in rows]
    if cfg.get('instruments'):
        want = set(cfg['instruments'])
        items = [r for r in items if f"{r['account_id']}|{r['broker_symbol']}" in want or r['broker_symbol'] in want]
    return items[: int(cfg['max_instruments'])]


def _market(db, account_id, symbol: str) -> str | None:
    from ..intel import engine
    try:
        return engine.market_of(db, account_id, symbol)
    except Exception:  # noqa: BLE001
        return None


def calendar(db, market: str | None, bars: list[dict]) -> tuple[list[datetime] | None, set | None]:
    """High-impact events and expiry days in the bars' range (fno_events); None when the calendar holds nothing there."""
    if not bars:
        return None, None
    lo, hi = _bt(bars[0]), _bt(bars[-1])
    rows = db.execute("SELECT at, kind, impact FROM fno_events WHERE at BETWEEN %s AND %s", (lo - timedelta(days=1), hi + timedelta(days=1))).fetchall()
    if not rows:
        return None, None
    india = tc.is_india(market)
    global_kinds = {'FED', 'CENTRAL_BANK', 'INFLATION', 'GDP', 'GLOBAL', 'ELECTION', 'BUDGET'}
    evs = [r['at'] for r in rows if r['impact'] == 'HIGH' and r['kind'] != 'EXPIRY' and (india or r['kind'] in global_kinds)]
    exp = {r['at'].astimezone(tc.IST).date() for r in rows if r['kind'] == 'EXPIRY'} if india else None
    return evs, exp


def cross_series(db, account_id, symbol: str, tf: str, market, bars: list[dict], cfg: dict) -> list | None:
    other = (cfg.get('context_symbols') or {}).get(symbol)
    if not other:
        return None
    from . import ideas
    ob, _ = ideas.history(db, account_id, other, tf, market)
    if not ob:
        return None
    by_t = {_bt(b): float(b['close']) for b in ob}
    return [by_t.get(_bt(b)) for b in bars]


def load(db, account_id, symbol: str, tf: str, history_bars: int | None = None) -> tuple[list[dict], list[dict], str | None]:
    """Closed bars and features. The cockpit and the live check read the platform's usual window; the research run
    passes `history_bars` (1.40.4): 0 = every stored bar, otherwise the newest that many. Before 1.40.4 research read only
    the newest 3 000 bars (about six months of H1), too few events for any formula to pass the validation rules."""
    from . import ideas
    market = _market(db, account_id, symbol)
    if history_bars is None:
        bars, feats = ideas.history(db, account_id, symbol, tf, market)
        return bars, feats, market
    from ..intel import engine
    keep = int(history_bars) or None
    native = engine._load(db, str(account_id), symbol, tf, keep or HISTORY_ALL) if tf != 'M1' else []
    m1 = engine._load(db, str(account_id), symbol, 'M1', keep or HISTORY_ALL) if tf == 'M1' else engine._load(db, str(account_id), symbol, 'M1')
    bars, _used = engine.choose(m1, native, tf, market, window=keep)
    return bars, (engine.features(bars, tf, None, market) if bars else []), market


def scores_for(kind: str, bars: list[dict], params: dict | None = None) -> tuple[list | None, str | None]:
    try:
        return strategy_lib.compute(kind, params, bars), None
    except Exception as exc:  # noqa: BLE001 - one formula's failure never stops the run
        return None, f'{type(exc).__name__}: {str(getattr(exc, "detail", exc))[:200]}'


def _upsert(db, run_id, cell: dict) -> dict:
    prev = db.execute('SELECT id, status, fails FROM truth_cells WHERE kind=%s AND account_id=%s AND broker_symbol=%s AND timeframe=%s AND params_hash=%s',
                      (cell['kind'], cell['account_id'], cell['broker_symbol'], cell['timeframe'], cell['params_hash'])).fetchone()
    cols = ('n_events', 'n_eff', 'p_tp1', 'p_tp2', 'p_sl', 'p_timeout', 'baseline_p', 'edge_p', 'exp_r', 'edge_r', 't_stat', 'q_value',
            'ece', 'brier', 'stability')
    vals = [cell.get(c) for c in cols]
    if prev:
        row = db.execute(f"""UPDATE truth_cells SET {', '.join(f'{c}=%s' for c in cols)}, status=%s, status_reason=%s, fails=%s, stats=%s,
                              events=%s, last_bar=%s, run_id=%s, updated_at=now() WHERE id=%s RETURNING *""",
                         (*vals, cell['status'], cell['status_reason'][:2000], cell['fails'], Jsonb(cell['stats']), Jsonb(cell['events']),
                          cell.get('last_bar'), run_id, prev['id'])).fetchone()
    else:
        row = db.execute(f"""INSERT INTO truth_cells(id, kind, account_id, broker_symbol, timeframe, params_hash, {', '.join(cols)}, status,
                              status_reason, fails, stats, events, last_bar, run_id) VALUES (%s,%s,%s,%s,%s,%s,{','.join(['%s'] * len(cols))},%s,%s,%s,%s,%s,%s,%s)
                              RETURNING *""",
                         (uuid4(), cell['kind'], cell['account_id'], cell['broker_symbol'], cell['timeframe'], cell['params_hash'], *vals,
                          cell['status'], cell['status_reason'][:2000], cell['fails'], Jsonb(cell['stats']), Jsonb(cell['events']),
                          cell.get('last_bar'), run_id)).fetchone()
    if not prev or prev['status'] != row['status']:
        db.execute('INSERT INTO truth_status_log(cell_id, status_from, status_to, reason, actor) VALUES (%s,%s,%s,%s,%s)',
                   (row['id'], prev['status'] if prev else None, row['status'], cell['status_reason'][:2000] or 'measured', 'factory'))
    return dict(row)


def run(trigger: str = 'MANUAL', actor: str = 'factory', scope: dict | None = None, run_id: UUID | None = None) -> dict:
    """One factory run over the scope (instruments, timeframes, kinds; empty = the settings' scope). Returns the summary."""
    scope = scope or {}
    with store.transaction('write') as db:
        cfg = settings(db)
        for k in ('timeframes', 'instruments', 'kinds', 'max_instruments'):
            if scope.get(k):
                cfg[k] = scope[k]
        if run_id is None:
            run_id = uuid4()
            db.execute("INSERT INTO truth_runs(id, trigger, status, scope, started_by) VALUES (%s,%s,'RUNNING',%s,%s)",
                       (run_id, trigger, Jsonb(scope), actor))
        targets = instruments(db, cfg)
    stats = {'instruments': len(targets), 'cells': 0, 'validated': 0, 'needs_data': 0, 'errors': [], 'by_status': {},
             'targets': [t['broker_symbol'] for t in targets][:20], 'timeframes': list(cfg['timeframes']), 'proven': [], 'close': [],
             'progress': {'done': 0, 'total': len(targets) * len(cfg['timeframes']), 'now': ''}}

    def progress(now: str) -> None:   # 1.43.1: the page shows "M15 done · H1 running" while a run goes
        stats['progress']['now'] = now
        with store.transaction('write') as db:
            db.execute('UPDATE truth_runs SET stats=%s WHERE id=%s', (Jsonb({**stats, 'errors': stats['errors'][:50]}), run_id))
    try:
        kinds = signal_kinds(cfg)
        stats['formulas'] = len(kinds)
        for tf in cfg['timeframes']:
            pending: list[dict] = []
            for tgt in targets:
                progress(f"{tgt['broker_symbol']} {tf}")
                stats['progress']['done'] += 1
                with store.transaction('read') as db:
                    bars, feats, market = load(db, tgt['account_id'], tgt['broker_symbol'], tf, int(cfg.get('history_bars') or 0))
                    if len(bars) < 100:
                        continue
                    events_at, expiry = calendar(db, market, bars)
                    cross = cross_series(db, tgt['account_id'], tgt['broker_symbol'], tf, market, bars, cfg)
                atrs = te.atr(bars, int(cfg['atr_period']))
                for kind in kinds:
                    base = {'kind': kind, 'account_id': tgt['account_id'], 'broker_symbol': tgt['broker_symbol'], 'timeframe': tf,
                            'params_hash': 'default', 'asset_class': tgt.get('asset_class') or 'NA', 'last_bar': _bt(bars[-1])}
                    if needs_data(kind):
                        pending.append({**base, 'needs': True, 'evs': []})
                        continue
                    sc, err = scores_for(kind, bars)
                    if sc is None:
                        stats['errors'].append(f"{kind} {tgt['broker_symbol']} {tf}: {err}")
                        pending.append({**base, 'needs': True, 'evs': [], 'error': err})
                        continue
                    evs = enrich(replay(bars, sc, atrs, cfg, tf), bars, feats, sc, atrs, cfg, market, events_at, expiry, cross)
                    pending.append({**base, 'needs': False, 'evs': evs})
            # priors pooled across instruments: every instrument → asset class → cell
            k = float(cfg['prior_strength'])
            by_kind: dict[str, list[dict]] = {}
            for c in pending:
                if not c['needs']:
                    by_kind.setdefault(c['kind'], []).append(c)
            for kind, cells in by_kind.items():
                tot = counts([e for c in cells for e in c['evs']])
                glob = {lb: ts.shrink(v['h'], v['n'], 0.5 if lb == 'tp1_before_sl' else (v['h'] / v['n'] if v['n'] else 0.0), k)
                        for lb, v in tot.items()}
                for c in cells:
                    same = [e for c2 in cells if c2['asset_class'] == c['asset_class'] for e in c2['evs']]
                    cl = counts(same)
                    c['priors'] = {lb: ts.shrink(v['h'], v['n'], glob[lb], k) for lb, v in cl.items()}
            measured = []
            for c in pending:
                if c['needs']:
                    c['an'] = {'n_events': 0, 'n_eff': 0.0, 'stats': {'note': c.get('error') or 'needs data the platform does not collect',
                                                                        'needs': strategy_lib.get(c['kind'])['data']}}
                else:
                    c['an'] = analyse(c['evs'], cfg, c.get('priors'))
                    measured.append(c)
            qs = ts.bh([c['an'].get('p_value') for c in measured])
            for c, q in zip(measured, qs):
                c['an']['q_value'] = None if q is None else round(q, 6)
            with store.transaction('write') as db:
                for c in pending:
                    an = c['an']
                    prev = db.execute('SELECT status, fails FROM truth_cells WHERE kind=%s AND account_id=%s AND broker_symbol=%s AND timeframe=%s '
                                      "AND params_hash='default'", (c['kind'], c['account_id'], c['broker_symbol'], tf)).fetchone()
                    why = [] if c['needs'] else validate(an, cfg)
                    status, fails, reason = next_status(prev['status'] if prev else None, prev['fails'] if prev else 0, why, cfg, c['needs'])
                    cell = {**{k2: v for k2, v in c.items() if k2 in ('kind', 'account_id', 'broker_symbol', 'timeframe', 'params_hash', 'last_bar')},
                            **{k2: an.get(k2) for k2 in ('n_events', 'n_eff', 'p_tp1', 'p_tp2', 'p_sl', 'p_timeout', 'baseline_p', 'edge_p',
                                                         'exp_r', 'edge_r', 't_stat', 'q_value', 'ece', 'brier', 'stability')},
                            'stats': {**an.get('stats', {}), 'why_not': why, 'p_value': an.get('p_value')},
                            'events': kept_events(c['evs'], int(cfg['events_kept'])), 'status': status, 'status_reason': reason, 'fails': fails}
                    _upsert(db, run_id, cell)
                    stats['cells'] += 1
                    stats['by_status'][status] = stats['by_status'].get(status, 0) + 1
                    stats['validated'] += status in EXECUTABLE
                    stats['needs_data'] += status == 'NEEDS_DATA'
                    t_val = float(an['t_stat']) if an.get('t_stat') is not None else None
                    if status in EXECUTABLE:   # 1.43.1: the result banner names what passed and what came close
                        stats['proven'].append({'kind': c['kind'], 'symbol': c['broker_symbol'], 'tf': tf, 'status': status, 't': t_val})
                    elif status == 'CANDIDATE' and t_val is not None and t_val >= 2.5 and len(why) <= 2:
                        stats['close'].append({'kind': c['kind'], 'symbol': c['broker_symbol'], 'tf': tf, 't': t_val, 'why': why[:2]})
        stats['proven'].sort(key=lambda x: -(x['t'] or 0))
        stats['close'] = sorted(stats['close'], key=lambda x: -(x['t'] or 0))[:10]
        stats['progress']['now'] = ''
        with store.transaction('write') as db:
            db.execute("UPDATE truth_runs SET status='DONE', stats=%s, finished_at=now() WHERE id=%s", (Jsonb({**stats, 'errors': stats['errors'][:50]}), run_id))
    except Exception as exc:
        log.exception('Truth run failed')
        with store.transaction('write') as db:
            db.execute("UPDATE truth_runs SET status='FAILED', error=%s, stats=%s, finished_at=now() WHERE id=%s",
                       (f'{type(exc).__name__}: {exc}'[:2000], Jsonb({**stats, 'errors': stats['errors'][:50]}), run_id))
        raise
    return {'id': str(run_id), 'status': 'DONE', **stats}


_LOCK = threading.Lock()


def start_background(trigger: str, actor: str, scope: dict | None = None) -> dict:
    """Start a run in the background (the API answers at once); refused while another run is going."""
    with store.transaction('write') as db:
        busy = db.execute("SELECT id FROM truth_runs WHERE status='RUNNING' AND started_at > now() - interval '6 hours'").fetchone()
        if busy:
            raise HTTPException(409, 'A research run is already going; wait for it to finish.')
        rid = uuid4()
        db.execute("INSERT INTO truth_runs(id, trigger, status, scope, started_by) VALUES (%s,%s,'RUNNING',%s,%s)", (rid, trigger, Jsonb(scope or {}), actor))

    def work():
        if not _LOCK.acquire(blocking=False):
            return
        try:
            run(trigger, actor, scope, rid)
        except Exception:  # noqa: BLE001 - recorded on the run
            pass
        finally:
            _LOCK.release()
    threading.Thread(target=work, daemon=True, name=f'truth-{rid}').start()
    return {'id': str(rid), 'status': 'RUNNING'}


def due(db, now: datetime) -> bool:
    cfg = settings(db)
    if not cfg['enabled'] or now.hour < int(cfg['run_hour_utc']):
        return False
    last = db.execute("SELECT started_at FROM truth_runs WHERE trigger='NIGHTLY' ORDER BY started_at DESC LIMIT 1").fetchone()
    busy = db.execute("SELECT 1 FROM truth_runs WHERE status='RUNNING' AND started_at > now() - interval '6 hours'").fetchone()
    return not busy and (not last or last['started_at'].astimezone(UTC).date() < now.date())


def set_status(actor: str, cell_id: UUID, status: str, reason: str, may_promote: bool) -> dict:
    if status not in ('PRODUCTION', 'CANDIDATE', 'RETIRED', 'WATCH'):
        raise HTTPException(422, 'A person can move a cell to Production, Watch, Retired or back to Candidate.')
    with store.transaction('write') as db:
        cell = db.execute('SELECT * FROM truth_cells WHERE id=%s FOR UPDATE', (cell_id,)).fetchone()
        if not cell:
            raise HTTPException(404, 'Research cell not found.')
        if status == 'PRODUCTION':
            if not may_promote:
                raise HTTPException(403, 'Promoting to Production needs the strategy approval permission (Risk approver).')
            if cell['status'] != 'VALIDATED':
                raise HTTPException(409, f"Only a Validated cell can go to Production (this one is {cell['status'].title()}).")
        if status == cell['status']:
            raise HTTPException(409, f'The cell is already {status.title()}.')
        row = db.execute('UPDATE truth_cells SET status=%s, status_reason=%s, fails=0, updated_at=now() WHERE id=%s RETURNING *',
                         (status, f'{actor}: {reason}'[:2000], cell_id)).fetchone()
        db.execute('INSERT INTO truth_status_log(cell_id, status_from, status_to, reason, actor) VALUES (%s,%s,%s,%s,%s)',
                   (cell_id, cell['status'], status, reason, actor))
        store.audit(db, actor, 'STATUS', 'truth cell', cell_id, {'status': cell['status']}, {'status': status}, reason)
        if status in ('WATCH', 'RETIRED', 'CANDIDATE'):
            _downgrade_watches(db, row, f'{cell["kind"]} moved to {status.title()} by {actor}')
    return cell_summary(row)


def cell_summary(row: dict, with_events: bool = False) -> dict:
    out = store.clean({k: v for k, v in dict(row).items() if k not in ('stats', 'events') or with_events})
    st = row.get('stats') or {}
    out['why_not'] = st.get('why_not') or []
    out['suggest'] = st.get('suggest') or {}
    if with_events:
        out['stats'] = st
    return out


# ---------- live truth (L7) ----------

def record_live(db, *, account_id, symbol: str, tf: str, bar_time: datetime, side: str, p: float, cfg: dict,
                cell_id=None, watch_id=None, sl_atr=None, tp1_atr=None, tp2_atr=None) -> None:
    db.execute("""INSERT INTO truth_live(id, cell_id, watch_id, account_id, broker_symbol, timeframe, bar_time, side, p_pred, sl_atr, tp1_atr, tp2_atr, horizon)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
               (uuid4(), cell_id, watch_id, account_id, symbol, tf, bar_time, side, round(p, 6), sl_atr or cfg['sl_atr'],
                tp1_atr or cfg['tp1_atr'], tp2_atr or cfg['tp2_atr'], int(cfg['horizon'].get(tf, 24))))


def resolve_live(db, cfg: dict | None = None) -> int:
    """Resolve open live predictions whose horizon has passed (or whose stop or target was reached) from stored bars."""
    cfg = cfg or settings(db)
    rows = db.execute('SELECT * FROM truth_live WHERE resolved_at IS NULL ORDER BY bar_time LIMIT 500').fetchall()
    done = 0
    cache: dict = {}
    for r in rows:
        key = (str(r['account_id']), r['broker_symbol'], r['timeframe'])
        if key not in cache:
            bars, _f, _m = load(db, r['account_id'], r['broker_symbol'], r['timeframe'])
            cache[key] = (bars, te.atr(bars, int(cfg['atr_period'])))
        bars, atrs = cache[key]
        idx = next((i for i, b in enumerate(bars) if _bt(b) == r['bar_time']), None)
        if idx is None:
            continue
        sim = te.simulate(bars, idx, r['side'], atrs[idx], sl_atr=float(r['sl_atr']), tp1_atr=float(r['tp1_atr']), tp2_atr=float(r['tp2_atr']),
                          horizon=int(r['horizon']), partial=cfg['partial'], breakeven=cfg['breakeven'], slippage_bps=cfg['slippage_bps'],
                          commission_bps=cfg['commission_bps'])
        if not sim or not sim.get('complete') or (sim['first'] == 'TP1' and sim['exit'] >= len(bars) - 1 and idx + int(r['horizon']) >= len(bars)):
            continue
        db.execute('UPDATE truth_live SET outcome=%s, hit=%s, r=%s, resolved_at=now() WHERE id=%s',
                   (sim['first'], sim['tp1_before_sl'], sim['r'], r['id']))
        done += 1
    return done


def live_check(db, cell_id=None, watch_id=None) -> dict:
    rows = db.execute('SELECT p_pred, hit FROM truth_live WHERE resolved_at IS NOT NULL AND (cell_id=%s OR watch_id=%s) ORDER BY bar_time',
                      (cell_id, watch_id)).fetchall()
    return ts.live_z([float(r['p_pred']) for r in rows], [bool(r['hit']) for r in rows])


def _downgrade_watches(db, cell: dict, reason: str) -> int:
    rows = db.execute("""UPDATE cockpit_watches SET mode='ASK', mode_reason=%s, version=version+1, updated_by='factory', updated_at=now()
                         WHERE mode='AUTO' AND account_id=%s AND broker_symbol=%s AND timeframe=%s
                           AND (pick='AUTO' OR %s = ANY(kinds)) RETURNING id""",
                      (reason[:500], cell['account_id'], cell['broker_symbol'], cell['timeframe'], cell['kind'])).fetchall()
    for r in rows:
        store.audit(db, 'factory', 'MODE', 'cockpit watch', r['id'], {'mode': 'AUTO'}, {'mode': 'ASK'}, reason[:500])
    return len(rows)


def drift(db, cfg: dict | None = None) -> list[dict]:
    """Cells (and watches) whose live results fell below their predictions: cells go to Watch, AUTO watches to ASK."""
    cfg = cfg or settings(db)
    out = []
    for c in db.execute("SELECT * FROM truth_cells WHERE status IN ('VALIDATED', 'PRODUCTION')").fetchall():
        z = live_check(db, cell_id=c['id'])
        if z['n'] >= cfg['live_min'] and z['z'] is not None and z['z'] <= -cfg['live_z_alarm']:
            reason = f"live drift: {z['hits']} of {z['n']} reached TP1 against {z['expected']} expected (z {z['z']})"
            db.execute("UPDATE truth_cells SET status='WATCH', status_reason=%s, updated_at=now() WHERE id=%s", (reason, c['id']))
            db.execute('INSERT INTO truth_status_log(cell_id, status_from, status_to, reason, actor) VALUES (%s,%s,%s,%s,%s)',
                       (c['id'], c['status'], 'WATCH', reason, 'live-check'))
            _downgrade_watches(db, dict(c), f"{c['kind']}: {reason}")
            try:
                from .. import alerts
                alerts.enqueue(db, 'TRADING', 'WARNING', f"Signal truth: {c['kind']} {c['broker_symbol']} {c['timeframe']} drifted",
                               reason, {'cell_id': c['id']})
            except Exception:  # noqa: BLE001
                pass
            out.append({'cell_id': str(c['id']), 'kind': c['kind'], **z})
    for w in db.execute("SELECT * FROM cockpit_watches WHERE mode='AUTO'").fetchall():
        z = live_check(db, watch_id=w['id'])
        if z['n'] >= cfg['live_min'] and z['z'] is not None and z['z'] <= -cfg['live_z_alarm']:
            reason = f"live drift of the combined decision: {z['hits']} of {z['n']} against {z['expected']} expected (z {z['z']})"
            db.execute("UPDATE cockpit_watches SET mode='ASK', mode_reason=%s, version=version+1, updated_by='live-check', updated_at=now() WHERE id=%s",
                       (reason, w['id']))
            store.audit(db, 'live-check', 'MODE', 'cockpit watch', w['id'], {'mode': 'AUTO'}, {'mode': 'ASK'}, reason)
            out.append({'watch_id': str(w['id']), **z})
    return out
