"""Strategy intelligence settings: one policy row (cfg_policies 'strategy_intelligence'), validated and audited.

Why it exists: the gate thresholds, the path to live, the regime check, decay response, robustness tests, portfolio and
challenger rules must be set in one place, per mode (Retail, Professional, Institutional), and changed with a reason.
Purpose: DEFAULTS (owner defaults of DEC-179), get(db), mode_of(db, case), thresholds(db, mode), validate, save.
Must never: accept an unknown key, a threshold outside its range, or save without an audit row.
Dependencies: config_store. Consumers: every stratintel module, stratintel_api.
Architectural position: Stage 4 configuration.
"""
from __future__ import annotations

import copy
import json

from fastapi import HTTPException

from .. import config_store as store

KEY = 'strategy_intelligence'
MODES = ('RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL')
STAGES = ('IDEA', 'DRAFT', 'RESEARCH', 'VALIDATED', 'PAPER', 'PILOT', 'LIVE', 'PAUSED', 'RETIRED')
DEFAULTS: dict = {
    'mode': 'PROFESSIONAL',
    # Per mode: what each gate needs. Proposed defaults (design doc section 7); the owner can change any value.
    # 1.49.0 (Part 3C): paper_days counts ACTIVE days (a day with an evaluated closed bar; paused days do not count);
    # paper_trades = closed trades the Paper record needs (0 = none); paper_require_decay = an unmeasured edge-decay
    # reading fails G4 (where False it is shown as "not measured" and does not decide).
    'thresholds': {
        'RETAIL': {'min_trades': 30, 'min_days': 180, 'robustness_min': 50, 'pbo_max': '0.5', 'dsr_min': None, 'wfe_min': None,
                   'corr_warn': '0.8', 'corr_refuse': None, 'paper_days': 10, 'pilot_days': 0, 'require_costs': True, 'four_eyes': False,
                   'paper_trades': 5, 'paper_require_decay': False},
        'PROFESSIONAL': {'min_trades': 100, 'min_days': 365, 'robustness_min': 60, 'pbo_max': '0.4', 'dsr_min': '0.5', 'wfe_min': 40,
                         'corr_warn': '0.7', 'corr_refuse': None, 'paper_days': 20, 'pilot_days': 5, 'require_costs': True, 'four_eyes': False,
                         'paper_trades': 10, 'paper_require_decay': True},
        'INSTITUTIONAL': {'min_trades': 200, 'min_days': 730, 'robustness_min': 70, 'pbo_max': '0.3', 'dsr_min': '0.95', 'wfe_min': 50,
                          'corr_warn': '0.7', 'corr_refuse': '0.7', 'paper_days': 20, 'pilot_days': 10, 'require_costs': True, 'four_eyes': True,
                          'paper_trades': 30, 'paper_require_decay': True},
    },
    'enforce_live_gates': {'RETAIL': False, 'PROFESSIONAL': False, 'INSTITUTIONAL': True},   # refuse a broker activation before PILOT/LIVE
    'regime': {'check': {'RETAIL': 'WARN', 'PROFESSIONAL': 'REFUSE', 'INSTITUTIONAL': 'REFUSE'},
               'min_trades_cell': 10, 'trend_threshold': '1.0', 'event_minutes': 60},
    'decay': {'window_trades': 30, 'k': 0.5, 'h': 5.0, 'action': {'RETAIL': 'PAUSE', 'PROFESSIONAL': 'NOTIFY', 'INSTITUTIONAL': 'CASE'},
              'retire_after_days': 60},
    'health': {'weights': {'data': 30, 'signals': 20, 'rejects': 20, 'slippage': 15, 'decay': 15}, 'warn_below': 60},
    'robustness': {'mc_runs': 1000, 'noise_runs': 12, 'noise_spread_mult': '0.5', 'cost_mult': '2', 'sensitivity_pct': 20, 'seed': 11,
                   'weights': {'wfe': 20, 'pbo': 20, 'dsr': 15, 'mc': 15, 'noise': 10, 'cost': 10, 'sensitivity': 10}},
    'portfolio': {'method': 'EQUAL_RISK', 'max_share_pct': 40, 'corr_cap': '0.7', 'lookback_days': 90},
    'challenger': {'days': 20},
    'revalidate_days': 30,
    'traces_keep_days': 90,
    'waivers': {'modes': ['PROFESSIONAL', 'INSTITUTIONAL'], 'max_days': 30},
    'assistant': {'RETAIL': True, 'PROFESSIONAL': True, 'INSTITUTIONAL': False},
    'compliance': {'require_box_type_for_api': True},
    'monitor_seconds': 60,
    # 1.31.0 Strategy Studio (DEC-180)
    'studio': {'view_default': {'RETAIL': 'SIMPLE', 'PROFESSIONAL': 'PRO', 'INSTITUTIONAL': 'PRO'}, 'logic_default': 'RULES',
               'options_live': False, 'leg_order': 'HEDGES_FIRST'},
    'revalidate_auto': True,            # run the robustness test again for LIVE cases every revalidate_days (not only propose it)
    'recalibrate': {'enabled': True, 'min_fills': 30, 'ratio': '1.5'},   # propose new slippage when live slippage exceeds the test settings × ratio
    'retire_triggers': {'regime_extinct_days': 30, 'regime_min_refusals': 10, 'shortfall_days': 30},
    'override_max_hours': 720,
    'challenger_every_days': 7,
    # 1.32.0
    'context': {'oc_max_age_minutes': 1440},
    'rolls': {'auto_paper': True, 'days_before_expiry': 1},
    'structures': {'auto_entry': True},
}
_NUM_KEYS = ('min_trades', 'min_days', 'robustness_min', 'paper_days', 'pilot_days', 'paper_trades')


def _merge(base: dict, over: dict) -> dict:
    """Deep merge: a partial section (one mode's thresholds, one weight) changes only what it names."""
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


def get(db) -> dict:
    stored = store.policy(db, KEY, {}) or {}
    if isinstance(stored, str):
        stored = json.loads(stored)
    return _merge(copy.deepcopy(DEFAULTS), {k: v for k, v in stored.items() if k in DEFAULTS})


def mode_of(db, case: dict | None = None) -> str:
    return (case or {}).get('mode') or get(db)['mode']


def thresholds(db, mode: str) -> dict:
    return get(db)['thresholds'][mode]


def validate(values: dict) -> dict:
    unknown = set(values) - set(DEFAULTS)
    if unknown:
        raise HTTPException(422, f"Unknown strategy setting(s): {', '.join(sorted(unknown))}.")
    v = _merge(copy.deepcopy(DEFAULTS), values)
    if v['mode'] not in MODES:
        raise HTTPException(422, f"Mode is one of {', '.join(MODES)}.")
    for m in MODES:
        t = v['thresholds'].get(m) or {}
        for key in _NUM_KEYS:
            if not (0 <= int(t.get(key, 0)) <= 100000):
                raise HTTPException(422, f'{m}: {key} must be a whole number from 0.')
        if not (0 <= int(t.get('robustness_min', 0)) <= 100):
            raise HTTPException(422, f'{m}: the robustness score to pass is 0 to 100.')
        for key in ('pbo_max', 'dsr_min', 'corr_warn', 'corr_refuse'):
            if t.get(key) not in (None, '') and not (0 <= float(t[key]) <= 1):
                raise HTTPException(422, f'{m}: {key} is between 0 and 1 (or empty).')
    for m, a in v['decay']['action'].items():
        if a not in ('PAUSE', 'NOTIFY', 'CASE'):
            raise HTTPException(422, f'Decay action for {m} is PAUSE, NOTIFY or CASE.')
    for m, c in v['regime']['check'].items():
        if c not in ('OFF', 'WARN', 'REFUSE'):
            raise HTTPException(422, f'Regime check for {m} is OFF, WARN or REFUSE.')
    if v['portfolio']['method'] not in ('EQUAL', 'EQUAL_RISK', 'RISK_PARITY', 'KELLY_CAPPED', 'OWNER'):
        raise HTTPException(422, 'Portfolio method is EQUAL, EQUAL_RISK, RISK_PARITY, KELLY_CAPPED or OWNER.')
    if not (5 <= int(v['portfolio']['max_share_pct']) <= 100):
        raise HTTPException(422, 'The largest share of one strategy is 5 to 100%.')
    if v['studio']['logic_default'] not in ('RULES', 'GRAPH'):
        raise HTTPException(422, 'The default logic form is RULES or GRAPH.')
    for m, x in v['studio']['view_default'].items():
        if x not in ('SIMPLE', 'PRO'):
            raise HTTPException(422, f'Studio view for {m} is SIMPLE or PRO.')
    if v['studio']['leg_order'] not in ('HEDGES_FIRST',):
        raise HTTPException(422, 'Options legs are sent hedges first (a short before its hedge is never allowed).')
    if not (1 <= int(v['override_max_hours']) <= 720):
        raise HTTPException(422, 'An override lasts 1 to 720 hours at most.')
    if not (1.0 <= float(v['recalibrate']['ratio']) <= 10):
        raise HTTPException(422, 'Recalibration ratio is 1 to 10.')
    if not (10 <= int(v['monitor_seconds']) <= 3600):
        raise HTTPException(422, 'The strategy monitor runs every 10 to 3600 seconds.')
    if not (100 <= int(v['robustness']['mc_runs']) <= 20000) or not (2 <= int(v['robustness']['noise_runs']) <= 100):
        raise HTTPException(422, 'Robustness: 100 to 20,000 Monte Carlo runs; 2 to 100 noise runs.')
    return v


def save(actor: str, values: dict, reason: str) -> dict:
    with store.transaction('write') as db:
        before = get(db)
        v = validate(_merge(before, values) if set(values) <= set(DEFAULTS) else values)   # a partial save keeps the rest
        db.execute("""INSERT INTO cfg_policies(key, value, updated_by) VALUES (%s, %s, %s)
                      ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_by=EXCLUDED.updated_by, version=cfg_policies.version+1,
                      updated_at=now()""", (KEY, json.dumps(v), actor))
        store.audit(db, actor, 'UPDATE_STRATEGY_SETTINGS', 'policy', KEY, before, v, reason)
    return v
