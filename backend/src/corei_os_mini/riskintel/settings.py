"""Risk intelligence settings: one policy row (cfg_policies 'risk_intelligence'), validated, every value editable.

Why it exists: the loop's behaviour (mode, monitor interval, warning channel level, fail-closed state, operational
signal mapping, behaviour guard, time controls, event block, report time) must be set in one place, audited.
Purpose: DEFAULTS, get(db), save(actor, values, reason) with validation; mode-based defaults.
Must never: accept a degraded state other than REDUCING or HALTED; accept an unknown key; save without an audit row.
Dependencies: config_store. Consumers: every riskintel module, trading.risk (time controls), trading_api.
Architectural position: Stage 5 configuration.
"""
from __future__ import annotations

import copy
import json
import re
from decimal import Decimal

from fastapi import HTTPException

from .. import config_store as store

KEY = 'risk_intelligence'
MODES = ('RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM')
DEFAULTS: dict = {
    'mode': 'PROFESSIONAL',
    'monitor_seconds': 5,
    'warn_channels_level': 80,
    'projection': True,
    'degraded_state': 'REDUCING',
    'auto_release_next_day': False,
    'release_needs_second_person_live': True,
    'default_cancel_on_halt': 'RISK_ADDING',
    'ops_signals': {'UNKNOWN_ORDER': 'REDUCING', 'RECON_BREAK': 'REDUCING', 'FEED_FROZEN': 'REDUCING'},
    'behaviour': {'on': False, 'trades_per_hour': 10, 'losing_streak': 3, 'cooldown_minutes': 30},
    'no_trade_windows': [],      # [{"start": "HH:MM", "end": "HH:MM", "zone": "Asia/Kolkata", "days": [1..7], "label": ""}]
    'square_off': [],            # [{"scope": "ACCOUNT"|"FIRM"|..., "target_id": uuid|None, "time": "HH:MM", "zone": "...", "days": [1..7]}]
    'event_block': {'on': False, 'before_minutes': 15, 'after_minutes': 15, 'importance': 'HIGH'},
    'adaptive_lookback': {'short': 20, 'long': 250},
    'report_time': '18:00',
    'monitor_required': True,          # a stale monitor puts new risk in degraded_state (owner default)
    'degraded_after_seconds': 60,
    'approval_timeout_minutes': 15,    # a playbook step waiting longer is escalated (CRITICAL alert)
    'backtest_days': 250,
    # 1.29.0
    'india_span': {'gate': False},     # True: Indian F&O margin in the gate is SPAN-style (Risk › SPAN margin) instead of notional / leverage
    'correlation_sizing': {'on': False, 'strength': '0.5', 'floor': '0.25', 'min_corr': '0.3'},
    'monte_carlo': {'paths': 5000, 'seed': 7, 'distribution': 'NORMAL', 'df': 5},
    'depth': {'max_age_seconds': 10, 'participation_pct': 10},
    'risk_graphs': {'on': True, 'timeframe': 'H1', 'bars': 300, 'on_error': 'REFUSE'},
}
_HHMM = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]$')


def get(db) -> dict:
    stored = store.policy(db, KEY, {}) or {}
    if isinstance(stored, str):
        stored = json.loads(stored)
    out = copy.deepcopy(DEFAULTS)
    for k, v in stored.items():
        if k in out:
            out[k] = {**out[k], **v} if isinstance(out[k], dict) and isinstance(v, dict) else v
    return out


def validate(values: dict) -> dict:
    unknown = set(values) - set(DEFAULTS)
    if unknown:
        raise HTTPException(422, f"Unknown risk setting(s): {', '.join(sorted(unknown))}.")
    v = {**copy.deepcopy(DEFAULTS), **values}
    if v['mode'] not in MODES:
        raise HTTPException(422, f"Mode is one of {', '.join(MODES)}.")
    if not (1 <= int(v['monitor_seconds']) <= 60):
        raise HTTPException(422, 'The monitor runs every 1 to 60 seconds.')
    if v['degraded_state'] not in ('REDUCING', 'HALTED'):
        raise HTTPException(422, 'When the risk system is degraded the state is REDUCING or HALTED (never left active).')
    if v['default_cancel_on_halt'] not in ('NONE', 'RISK_ADDING', 'ALL'):
        raise HTTPException(422, 'Cancel on halt is NONE, RISK_ADDING or ALL.')
    if not (0 < int(v['warn_channels_level']) <= 100):
        raise HTTPException(422, 'The channel warning level is a percentage of the limit.')
    for name, state in (v.get('ops_signals') or {}).items():
        if name not in ('UNKNOWN_ORDER', 'RECON_BREAK', 'FEED_FROZEN') or state not in ('NONE', 'REDUCING', 'HALTED'):
            raise HTTPException(422, f'Operational signal {name} maps to NONE, REDUCING or HALTED.')
    for w in v['no_trade_windows']:
        if not (_HHMM.match(str(w.get('start', ''))) and _HHMM.match(str(w.get('end', '')))):
            raise HTTPException(422, 'A no-trade window needs start and end as HH:MM.')
    for sq in v['square_off']:
        if not _HHMM.match(str(sq.get('time', ''))) or sq.get('scope', 'FIRM') not in ('FIRM', 'ACCOUNT', 'DESK', 'BROKER', 'STRATEGY'):
            raise HTTPException(422, 'A square-off needs a time (HH:MM) and a scope (FIRM, ACCOUNT, DESK, BROKER or STRATEGY).')
    if not (15 <= int(v['degraded_after_seconds']) <= 3600):
        raise HTTPException(422, 'The monitor counts as behind after 15 to 3600 seconds.')
    if not (1 <= int(v['approval_timeout_minutes']) <= 1440):
        raise HTTPException(422, 'An approval waits 1 to 1440 minutes before it is escalated.')
    cs = v['correlation_sizing']
    try:
        ok = 0 <= Decimal(str(cs.get('strength', '0.5'))) <= 1 and 0 < Decimal(str(cs.get('floor', '0.25'))) <= 1 and 0 <= Decimal(str(cs.get('min_corr', '0.3'))) < 1
    except ArithmeticError:
        ok = False
    if not ok:
        raise HTTPException(422, 'Correlation sizing: strength 0–1, floor above 0 up to 1, minimum correlation 0 to below 1.')
    mc = v['monte_carlo']
    if not (500 <= int(mc.get('paths', 5000)) <= 20000) or mc.get('distribution', 'NORMAL') not in ('NORMAL', 'STUDENT_T') or not (3 <= int(mc.get('df', 5)) <= 30):
        raise HTTPException(422, 'Monte Carlo: 500 to 20,000 paths, NORMAL or STUDENT_T, 3 to 30 degrees of freedom.')
    dp = v['depth']
    if not (1 <= int(dp.get('max_age_seconds', 10)) <= 300) or not (1 <= int(dp.get('participation_pct', 10)) <= 100):
        raise HTTPException(422, 'Depth: fresh for 1 to 300 seconds; participation 1 to 100% of volume.')
    rg = v['risk_graphs']
    if rg.get('on_error', 'REFUSE') not in ('REFUSE', 'WARN') or rg.get('timeframe', 'H1') not in ('M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1') \
            or not (50 <= int(rg.get('bars', 300)) <= 5000):
        raise HTTPException(422, 'Risk graphs: on error REFUSE or WARN; a timeframe M1 to D1; 50 to 5000 bars.')
    if not _HHMM.match(str(v['report_time'])):
        raise HTTPException(422, 'The report time is HH:MM.')
    return v


def save(actor: str, values: dict, reason: str) -> dict:
    v = validate(values)
    with store.transaction('write') as db:
        before = get(db)
        db.execute("""INSERT INTO cfg_policies(key, value, updated_by) VALUES (%s, %s, %s)
                      ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_by=EXCLUDED.updated_by, version=cfg_policies.version+1,
                      updated_at=now()""", (KEY, json.dumps(v), actor))
        store.audit(db, actor, 'UPDATE_RISK_SETTINGS', 'policy', KEY, before, v, reason)
    return v
