"""One readiness engine (1.26.0, simplification P-A): every "is this ready?" answer in one place and one vocabulary.

Why it exists: readiness was answered by five screens with five shapes — setup gates (per track), the operate path
(set-up to a reconciled trade), the pre-LIVE policy (limits, second person, approvers, alerts), deployment readiness
(why a deployment cannot run) and account readiness. A person (or an agent) had to know all five to answer "what is
left before I can trade on DEMO?". This engine asks each rule owner once and returns one list.
Purpose: `summary(db, track)` → {track, ready, blocking, items:[{source, code, title, state, detail, fix, goto}],
counts by source, next}. States: DONE, OVERRIDDEN (time-boxed audited override), WAIVED (recorded exception), OPEN,
BLOCKED. The existing screens stay as views of their own source.
Must never: hold a rule of its own (each rule stays with its owner: setup_gates, operate, readiness, strategy_registry,
config_store — so nothing can disagree); write anything; report ready while any source blocks; hide an override or
waiver (they are listed, not counted as met).
Dependencies: trading.setup_gates, trading.operate, trading.readiness, strategy_registry. Consumers: GET
/api/trading/readiness; Setup › Operate path (summary strip), agents.
Architectural position: read-only composition over the readiness rule owners.
"""
from __future__ import annotations

from . import operate, readiness, setup_gates

SOURCES = ('SETUP_GATES', 'OPERATE_PATH', 'LIVE_POLICY', 'DEPLOYMENTS')


def _item(source: str, code: str, title: str, state: str, detail: str = '', fix: str = '', goto: dict | None = None, **extra) -> dict:
    return {'source': source, 'code': code, 'title': title, 'state': state, 'detail': detail or '', 'fix': fix or '', 'goto': goto, **extra}


def summary(db, track: str | None = None) -> dict:
    track = track or setup_gates.policy(db)['target_track']
    items: list[dict] = []
    gates = setup_gates.status(db, (track,))['tracks'][track]
    for g in gates['gates']:
        first = (g['open_items'] or [{}])[0]
        items.append(_item('SETUP_GATES', g['id'], g['name'], g['state'], first.get('text', ''), first.get('fix', ''), g['goto'], level=g['level']))
    for s in operate.path(db, track)['steps']:
        items.append(_item('OPERATE_PATH', s['key'], s['title'], s['state'], s['detail'], s['fix'], s['goto']))
    if track == 'LIVE':
        pol = readiness.live_policy(db)
        for u in pol['unmet']:
            items.append(_item('LIVE_POLICY', u['code'], u['title'], 'BLOCKED', u['detail'], u['fix'], u.get('goto'), account=u.get('account')))
        for w in pol['waived']:
            items.append(_item('LIVE_POLICY', w['code'], w['title'], 'WAIVED', w['detail'], '', w.get('goto'), exception=w['exception']))
    from ..strategy_registry import DEPLOYMENT_SELECT, _with_readiness
    scope = "d.mode='PAPER'" if track == 'PAPER' else "d.mode='BROKER' AND c.environment=%s"
    rows = db.execute(f"{DEPLOYMENT_SELECT} WHERE d.status='ACTIVE' AND {scope} LIMIT 2000", () if track == 'PAPER' else (track,)).fetchall()
    for d in _with_readiness(db, rows):
        name = f"{d.get('strategy_code')} · {d.get('instrument_symbol')} · {d.get('account_code')}"
        items.append(_item('DEPLOYMENTS', f"DEPLOYMENT:{d['id']}", f'Deployment {name}', 'BLOCKED' if d['blockers'] else 'DONE',
                           ', '.join(d['blockers']), 'Open the deployment and fix the listed reason.' if d['blockers'] else '',
                           {'view': 'Strategies', 'section': 'deployments'}, advisories=d.get('advisories') or []))
    blocking = [i for i in items if i['state'] in ('OPEN', 'BLOCKED')]
    counts = {src: {st: sum(1 for i in items if i['source'] == src and i['state'] == st) for st in ('DONE', 'OVERRIDDEN', 'WAIVED', 'OPEN', 'BLOCKED')}
              for src in SOURCES}
    nxt = blocking[0] if blocking else None
    return {'track': track, 'ready': not blocking, 'blocking': len(blocking), 'items': items, 'counts': counts,
            'overridden': sum(i['state'] == 'OVERRIDDEN' for i in items), 'waived': sum(i['state'] == 'WAIVED' for i in items),
            'next': {k: nxt[k] for k in ('source', 'code', 'title', 'detail', 'fix', 'goto')} if nxt else None}
