"""F&O contract rolls (1.32.0, U5): a run that trades by a contract rule (underlying, expiry rule, strike rule) moves to the
next contract when the rule points somewhere new — automatically for flat paper runs, by a person's decision for real
money.

Why it exists: weekly and monthly expiries change the contract under a strategy; a run left on an expiring contract trades
the wrong thing or nothing. 1.31.0 resolved the contract read-only.
Purpose: due(holder) (strategy monitor, every minute): for each active RUN whose version's definition has a contract rule,
resolve today's contract; if it differs from the run's instrument: a flat PAPER run is rolled (new run on the new
contract with the same settings, activated; the old run ended; both audited, linked by rolled_from) when
Strategy settings › rolls.auto_paper is on; otherwise a roll proposal goes to the case history (once a day).
roll_now(actor, deployment_id, roles) — the same roll on request: the new run is created PROPOSED (real money waits for
a Risk approver's activation; a flat paper run is activated).
Must never: roll a run that holds a position (it is proposed: close it first — this module never trades); activate a
real-money run; roll without a price-source mapping for the new contract.
Dependencies: studio.service (contract resolution), studio.runs, trading.portfolio, stratintel.cases / settings.
Consumers: stratintel.live, studio_api.
Architectural position: Stage 4/5 boundary, run maintenance.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException

from .. import config_store as store
from . import definition as defn
from . import runs


def _plan(db, dep: dict) -> dict:
    from ..trading import portfolio
    from . import service
    row = db.execute('SELECT definition FROM si_definitions WHERE strategy_version_id=%s', (str(dep['strategy_version_id']),)).fetchone()
    d = (row or {}).get('definition') or {}
    rule = (d.get('universe') or {}).get('contract_rule')
    if not rule:
        return {'due': False}
    res = service.resolve_contract(db, defn.ContractRule.model_validate(rule))
    if not res.get('found'):
        return {'due': False, 'problem': res.get('detail')}
    new_id = res['instrument']['id']
    if str(new_id) == str(dep['instrument_id']):
        return {'due': False}
    held = portfolio.position_qty(db, dep['account_id'], dep['instrument_id'], dep['id'], dep.get('mode') or 'PAPER')
    m = db.execute("""SELECT m2.id FROM cfg_symbol_mappings m1 JOIN cfg_symbol_mappings m2 ON m2.connection_id=m1.connection_id AND m2.instrument_id=%s
                      WHERE m1.id=%s LIMIT 1""", (str(new_id), str(dep['data_mapping_id']))).fetchone()
    return {'due': True, 'to': res['instrument'], 'expiry': res['expiry'], 'held': str(held), 'flat': held == 0, 'mapping_id': str(m['id']) if m else None}


def _roll(db, actor: str, dep: dict, plan: dict, activate: bool) -> dict:
    new = runs.insert_run(db, actor, {
        'strategy_id': dep['strategy_id'], 'strategy_version_id': dep['strategy_version_id'], 'instrument_id': plan['to']['id'],
        'account_id': dep['account_id'], 'data_mapping_id': plan['mapping_id'], 'mode': dep['mode'], 'timeframe': dep['timeframe'],
        'sizing': dep['sizing'], 'protect': dep['protect'], 'execution': dep['execution'], 'selection': dep.get('selection'),
        'pipeline': dep.get('pipeline') or {}, 'weight': dep['weight'], 'signal_expiry_bars': dep['signal_expiry_bars'],
        'note': f"Rolled from {dep.get('symbol') or dep['instrument_id']} to {plan['to']['symbol']} (expiry {plan['expiry']})"[:1000],
        'proposed_by': actor, 'rolled_from': dep['id']}, origin='ROLL', audit_reason=f"contract roll to {plan['to']['symbol']}")
    if activate:
        after = db.execute("UPDATE cfg_deployments SET status='ACTIVE', activated_by=%s, activated_at=now(), version=version+1 WHERE id=%s RETURNING *",
                           (actor, str(new['id']))).fetchone()
        store.audit(db, actor, 'ACTIVATE', 'deployment', new['id'], store.clean(new), store.clean(dict(after)), 'contract roll of a flat paper run')
        old = db.execute("UPDATE cfg_deployments SET status='ENDED', version=version+1, updated_at=now() WHERE id=%s RETURNING *", (str(dep['id']),)).fetchone()
        store.audit(db, actor, 'END', 'deployment', dep['id'], None, store.clean(dict(old)), f"rolled to {plan['to']['symbol']}")
    from ..stratintel import cases
    cases.event(db, dep['strategy_id'], 'NOTE', actor, f"contract roll: {plan['to']['symbol']} (expiry {plan['expiry']})"
                + ('' if activate else ' — new run proposed; activate it, then end the old one'), data={'from': str(dep['id']), 'to': str(new['id'])})
    return store.clean(new)


def due(holder: str = 'strategy-monitor') -> int:
    from ..stratintel import cases
    from ..stratintel import settings as sis
    n = 0
    with store.transaction('write') as db:
        auto = sis.get(db).get('rolls', {}).get('auto_paper', True)
        deps = [dict(r) for r in db.execute("""SELECT d.*, i.symbol FROM cfg_deployments d JOIN cfg_instruments i ON i.id=d.instrument_id
                                               JOIN si_definitions sd ON sd.strategy_version_id=d.strategy_version_id
                                               WHERE d.status='ACTIVE' AND d.role='RUN' AND sd.definition->'universe'->'contract_rule' IS NOT NULL
                                               AND sd.definition->'universe'->>'contract_rule' <> 'null'""").fetchall()]
        for dep in deps:
            with db.transaction():
                plan = _plan(db, dep)
                if not plan.get('due'):
                    continue
                if auto and dep['mode'] == 'PAPER' and plan['flat'] and plan['mapping_id']:
                    _roll(db, holder, dep, plan, activate=True)
                    n += 1
                    continue
                why = ('close the position first' if not plan['flat'] else 'no price-source mapping for the new contract' if not plan['mapping_id']
                       else 'real money: a person rolls it (Studio › Go live › Roll)')
                if not db.execute("SELECT 1 FROM si_case_events WHERE strategy_id=%s AND kind='PROPOSAL' AND data->>'type'='ROLL' "
                                  "AND data->>'deployment_id'=%s AND at > now() - interval '1 day'", (str(dep['strategy_id']), str(dep['id']))).fetchone():
                    cases.event(db, dep['strategy_id'], 'PROPOSAL', holder, f"roll {dep['symbol']} → {plan['to']['symbol']} (expiry {plan['expiry']}): {why}",
                                data={'type': 'ROLL', 'deployment_id': str(dep['id']), 'to': str(plan['to']['id'])})
                    n += 1
    return n


def roll_now(actor: str, deployment_id: UUID, roles: frozenset) -> dict:
    with store.transaction('write') as db:
        dep = db.execute('SELECT d.*, i.symbol FROM cfg_deployments d JOIN cfg_instruments i ON i.id=d.instrument_id WHERE d.id=%s FOR UPDATE',
                         (str(deployment_id),)).fetchone()
        if not dep:
            raise HTTPException(404, 'Run not found.')
        dep = dict(dep)
        plan = _plan(db, dep)
        if not plan.get('due'):
            raise HTTPException(409, plan.get('problem') or 'No roll due: the contract rule still points at this contract.')
        if not plan['flat']:
            raise HTTPException(409, f"The run holds {plan['held']}: close the position before rolling (rolling never trades).")
        if not plan['mapping_id']:
            raise HTTPException(409, f"No price-source mapping for {plan['to']['symbol']} on this connection: add it in Setup › Symbol mappings.")
        return {'rolled_to': _roll(db, actor, dep, plan, activate=dep['mode'] == 'PAPER'), 'plan': plan}
