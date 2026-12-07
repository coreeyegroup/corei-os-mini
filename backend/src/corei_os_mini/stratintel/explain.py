"""Decisions, context and the assistant (1.30.0, SI-19/SI-20/SI-22): why a strategy did or didn't trade, what the
market looked like, and a plain-language reading of a strategy case.

Why it exists: "why didn't it trade?" is the most common question and the hardest to answer from logs. Every decision is
now traced with its context (signals._trace). The assistant turns a case into plain words — deterministically, and with
the desk's AI analyst when one is configured and the mode allows it. It drafts; it never changes anything.
Purpose: traces(db, deployment_id, limit) with the nearest miss (the latest refusal and its stage); context(db,
deployment_id) → regime, volatility, session, spread, depth, option-chain read, data freshness; assistant(actor,
strategy_id, question) → {text, source DETERMINISTIC | AI, facts}.
Must never: send a secret or a client identity to the AI; act on the AI's text; hide that a statement came from AI.
Dependencies: stratintel.cases / research / settings, riskintel.depth, trading.decision. Consumers: stratintel_api.
Architectural position: Stage 4 explanation.
"""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException

from .. import config_store as store
from ..trading.common import DEPLOYMENT_SELECT
from . import cases, settings


def traces(db, deployment_id: UUID, limit: int = 100) -> dict:
    rows = [store.clean(r) for r in db.execute('SELECT * FROM si_traces WHERE deployment_id=%s ORDER BY at DESC LIMIT %s',
                                               (str(deployment_id), max(1, min(500, limit)))).fetchall()]
    miss = next((r for r in rows if r['outcome'] == 'REFUSED'), None)
    counts: dict = {}
    for r in rows:
        counts[f"{r['outcome']}:{r['stage']}"] = counts.get(f"{r['outcome']}:{r['stage']}", 0) + 1
    return {'items': rows, 'nearest_miss': miss, 'counts': counts,
            'answer': ('No decisions recorded yet: the deployment has not produced a signal since 1.30.0.' if not rows else
                       f"Last decision: {rows[0]['outcome'].lower()} at the {rows[0]['stage']} stage"
                       + (f" — {'; '.join(rows[0]['reasons'])[:300]}" if rows[0]['reasons'] else '') + '.')}


def _dep(db, deployment_id):
    d = db.execute(DEPLOYMENT_SELECT + ' WHERE d.id=%s', (str(deployment_id),)).fetchone()
    if not d:
        raise HTTPException(404, 'Deployment not found.')
    return dict(d)


def context(db, deployment_id: UUID) -> dict:
    from ..trading.common import data_source, quote
    from . import research
    dep = _dep(db, deployment_id)
    out = {'deployment_id': str(deployment_id), 'symbol': dep['instrument_symbol'], 'strategy': dep['strategy_code']}
    try:
        with db.transaction():
            out['regime'] = research.regime_now(db, dep)
    except Exception as exc:  # noqa: BLE001
        out['regime'] = None
        out['regime_problem'] = str(exc)[:200]
    src = data_source(db, dep)
    q = quote(db, dep['account_id'], dep['instrument_id'], src)
    if q:
        out['quote'] = {k: str(q[k]) for k in ('bid', 'ask', 'mid') if q.get(k) is not None}
        if q.get('bid') and q.get('ask') and q.get('mid'):
            out['spread_bps'] = str(((q['ask'] - q['bid']) / q['mid'] * 10000).quantize(Decimal('0.1')))
    age = db.execute('SELECT EXTRACT(EPOCH FROM now() - received_at)::int AS age FROM md_latest WHERE broker_symbol=%s ORDER BY received_at DESC LIMIT 1',
                     (dep['data_symbol'],)).fetchone()
    out['data_age_s'] = age['age'] if age else None
    try:
        from ..riskintel import depth
        with db.transaction():
            book = depth.latest(db, dep['account_id'], dep['instrument_id'])
        out['depth'] = {'bid_levels': len(book.get('bids') or []), 'ask_levels': len(book.get('asks') or []), 'age_s': book.get('age')} if book else None
    except Exception:  # noqa: BLE001 - depth is optional (Upstox F&O / brokers with depth only)
        out['depth'] = None
    ins = db.execute('SELECT underlying FROM cfg_instruments WHERE id=%s', (str(dep['instrument_id']),)).fetchone()
    und = (ins or {}).get('underlying') or dep['instrument_symbol']
    oc = db.execute('SELECT metrics, taken_at FROM oc_snapshots WHERE underlying=%s ORDER BY taken_at DESC LIMIT 1', (und,)).fetchone()
    out['option_chain'] = {'taken_at': str(oc['taken_at']), **{k: (oc['metrics'] or {}).get(k) for k in ('atm_iv', 'pcr', 'max_pain', 'iv_rank')}} if oc else None
    from ..md import markets
    try:
        from datetime import datetime, timezone
        out['session_open'] = bool(markets.is_open(dep.get('instrument_market'), datetime.now(timezone.utc)))
    except Exception:  # noqa: BLE001
        out['session_open'] = None
    return out


def _facts(db, strategy_id) -> dict:
    d = cases.detail(db, strategy_id)
    return {'code': d['code'], 'stage': d['stage'], 'mode': d['mode_effective'], 'hypothesis': d['hypothesis'], 'failure_condition': d['failure_condition'],
            'next_action': d['next_action'],
            'gates': [{'gate': g['gate'], 'passed': g['passed'], 'failed': [x['name'] for x in g['checks'] if not x['passed']]} for g in d['gates']],
            'live': [{'symbol': m['symbol'], 'health': m.get('health'), 'decay': m.get('decay')} for m in d['deployments'] if m.get('health') is not None]}


def assistant(actor: str, strategy_id: UUID, question: str = '') -> dict:
    with store.transaction('read') as db:
        cfg = settings.get(db)
        facts = _facts(db, strategy_id)
    mode = facts['mode']
    lines = [f"{facts['code']} is at {facts['stage']} ({mode.lower()} mode)."]
    failed = [g for g in facts['gates'] if not g['passed']]
    if failed:
        lines.append(f"Gate {failed[0]['gate']} does not pass yet: {', '.join(failed[0]['failed']) or 'see its checks'}.")
    if facts['next_action']:
        lines.append(f"Next step: {facts['next_action']}")
    if any(x['decay'] == 'DECAY' for x in facts['live']):
        lines.append('A running deployment shows edge decay against its backtest: compare live vs backtest, then re-validate or pause.')
    if not (facts['hypothesis'] or '').strip():
        lines.append('Write down why it should make money and what would prove it wrong (G0): it keeps the research honest.')
    out = {'text': ' '.join(lines), 'source': 'DETERMINISTIC', 'facts': facts, 'drafts_only': True}
    if not question.strip():
        return out
    if not cfg['assistant'].get(mode, False):
        out['ai'] = f'the AI assistant is off in {mode.lower()} mode (Strategy settings › assistant)'
        return out
    from ..trading import decision
    if not decision.ai_status()['configured']:
        out['ai'] = 'no AI analyst configured on the server (COREI_AI_PROVIDER / key file)'
        return out
    try:   # facts only: no account, client or key leaves the server
        a = decision.ask_ai({'strategy_case': facts, 'question': question[:500]},
                            brief='Review this trading strategy case, not a trade. Decision WAIT. Put the answer to the question and what to check '
                                  'next in rationale, and the main risks in risks.')
        out |= {'source': 'AI', 'ai_text': a['rationale'], 'ai_risks': a['risks'], 'ai_model': f"{a['provider']} {a['model']}"}
    except Exception as exc:  # noqa: BLE001 - the deterministic reading stands
        out['ai'] = f'AI analyst unavailable: {str(exc)[:200]}'
    return out
