"""The five-layer strategy definition (1.30.0, SI-2/SI-8): universe, signal, sizing, risk and execution, one per version.

Why it exists: strategy logic was written three ways (Studio workflow JSON, the strategy workflow, calculation graphs)
and sizing, protection and execution lived on deployments. A version now has one definition with five named layers
(the pattern of QuantConnect's algorithm framework), hashed so the same logic is recognised wherever it runs; the
logic hash is also the compliance fingerprint (a changed black-box logic needs re-approval).
Purpose: build(db, version) → layers; ensure(db) (a definition for every version, recomputed while a version is a
draft); validate(layers) → problems; logic_hash(layers).
Must never: change a version (approved versions are immutable in the database); hold secrets; guess a missing layer
(an empty layer is reported, not filled).
Dependencies: strategy_registry (parameter validation), trading.algorithms. Consumers: stratintel.cases / gates,
stratintel_api (Builder), strategy_registry (approval records the hash).
Architectural position: Stage 4, definition contract.
"""
from __future__ import annotations

import hashlib
import json

from psycopg.types.json import Jsonb

LAYERS = ('universe', 'signal', 'sizing', 'risk', 'execution')


def logic_hash(layers: dict) -> str:
    """The hash of what decides trades: the signal layer (algorithm and parameters) and the universe rule."""
    core = {'signal': layers.get('signal'), 'universe': (layers.get('universe') or {}).get('applies_to')}
    return hashlib.sha256(json.dumps(core, sort_keys=True, default=str).encode()).hexdigest()[:32]


def build(db, version: dict) -> dict:
    sid = str(version['strategy_id'])
    s = db.execute('SELECT applies_to FROM cfg_strategies WHERE id=%s', (sid,)).fetchone()
    deps = db.execute("""SELECT d.id, d.mode, d.status, d.sizing, d.protect, d.execution, d.timeframe, i.symbol, a.code AS account
                         FROM cfg_deployments d JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id
                         WHERE d.strategy_version_id=%s ORDER BY i.symbol""", (str(version['id']),)).fetchall()
    limits = db.execute("SELECT kind, value, hard FROM risk_limits WHERE scope='STRATEGY' AND target_id=%s AND enabled ORDER BY kind", (sid,)).fetchall()
    params = dict(version['parameters'] or {})
    return {
        'universe': {'applies_to': list(s['applies_to'] or []) if s else [], 'deployed_on': sorted({d['symbol'] for d in deps})},
        'signal': {'algorithm': version['algorithm'], 'parameters': params, 'timeframe': params.get('timeframe')},
        'sizing': [{'deployment': str(d['id']), 'symbol': d['symbol'], 'sizing': d['sizing']} for d in deps] or {'note': 'set per deployment'},
        'risk': {'protect': [{'symbol': d['symbol'], 'protect': d['protect']} for d in deps if d['protect']],
                 'strategy_limits': [{'kind': r['kind'], 'value': str(r['value']), 'hard': r['hard']} for r in limits]},
        'execution': [{'symbol': d['symbol'], 'mode': d['mode'], 'execution': d['execution']} for d in deps if d['execution']] or {'note': 'direct market orders'},
    }


def ensure(db) -> int:
    n = 0
    rows = db.execute("""SELECT v.*, d.strategy_version_id AS has FROM cfg_strategy_versions v LEFT JOIN si_definitions d ON d.strategy_version_id=v.id
                         WHERE d.strategy_version_id IS NULL OR v.state='DRAFT'""").fetchall()
    for v in rows:
        layers = build(db, dict(v))
        kind = 'GRAPH' if v['algorithm'] == 'GRAPH' else ('OPTIONS_STRUCTURE' if v['algorithm'].startswith('OPTIONS_') else 'RULES')
        db.execute("""INSERT INTO si_definitions(strategy_version_id, kind, layers, hash) VALUES (%s,%s,%s,%s)
                      ON CONFLICT (strategy_version_id) DO UPDATE SET layers=EXCLUDED.layers, hash=EXCLUDED.hash, kind=EXCLUDED.kind""",
                   (v['id'], kind, Jsonb(json.loads(json.dumps(layers, default=str))), logic_hash(layers)))
        n += 1
    return n


def validate(layers: dict) -> list[str]:
    """Problems with a proposed definition (empty list = valid). The signal layer is checked by the registry's own rules."""
    from ..strategy_registry import validate_parameters
    problems = [f'missing layer: {k}' for k in LAYERS if k not in layers]
    sig = layers.get('signal') or {}
    if not sig.get('algorithm'):
        problems.append('signal: choose an algorithm (a built-in rule, a library strategy or an approved graph)')
    else:
        try:
            validate_parameters(sig['algorithm'], sig.get('parameters') or {})
        except Exception as exc:  # noqa: BLE001 - the registry raises HTTPException or ValueError with the reason
            problems.append(f"signal: {getattr(exc, 'detail', exc)}")
    risk = layers.get('risk') or {}
    if isinstance(risk, dict) and risk.get('require_stop') and not risk.get('stop'):
        problems.append('risk: a stop-loss rule is required in this mode')
    return problems
