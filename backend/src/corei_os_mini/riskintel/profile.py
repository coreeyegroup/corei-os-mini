"""Risk profiles and risk budgets (1.28.0, R10/R11/R12).

Why it exists: a retail user should not have to write twelve limits by hand, and an institution allocates its risk
top-down (firm → desk → strategy) rather than setting each number in isolation. A profile is a versioned set of
limits for one mode (Retail, Professional, Institutional, Custom) that is previewed and then applied through the
ordinary limit path. A budget tree splits a firm amount between children; a child never exceeds its parent, and
applying a node writes its limit (with budget_id) so the pre-trade gate enforces it.
Purpose: PRESETS, preview(values) (the changes, nothing written), save_version, apply(version), budgets CRUD with
validation, budget apply.
Must never: loosen a LIVE limit without the second person (save_limit decides and returns the change request);
let children's amounts exceed the parent; overwrite a limit of a different kind, factor or source.
Dependencies: config_store, trading.risk. Consumers: trading_api (Risk › Profile, Budgets).
Architectural position: Stage 5, risk configuration.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..trading import risk
from ..trading.common import D

# Percentages and counts only, so a preset fits any account size and currency. Money limits (daily loss, gross
# exposure) are set per account or by a budget. Illustrative starting points, not advice: the owner reviews them.
PRESETS: dict[str, dict[str, str]] = {
    'RETAIL': {'MAX_DRAWDOWN_PCT': '10', 'MAX_RISK_PER_TRADE_PCT': '1', 'MAX_LEVERAGE': '5', 'MAX_MARGIN_PCT': '50',
               'MAX_OPEN_POSITIONS': '5', 'MAX_TRADES_PER_DAY': '20', 'MAX_LOSING_STREAK': '3', 'MIN_SECONDS_BETWEEN_TRADES': '30',
               'MAX_CONCENTRATION_PCT': '60', 'MAX_SPREAD_PCT': '0.5'},
    'PROFESSIONAL': {'MAX_DRAWDOWN_PCT': '15', 'MAX_RISK_PER_TRADE_PCT': '2', 'MAX_LEVERAGE': '10', 'MAX_MARGIN_PCT': '70',
                     'MAX_OPEN_POSITIONS': '15', 'MAX_TRADES_PER_DAY': '100', 'MAX_CONCENTRATION_PCT': '50', 'MAX_VAR_PCT': '5'},
    'INSTITUTIONAL': {'MAX_DRAWDOWN_PCT': '8', 'MAX_RISK_PER_TRADE_PCT': '0.5', 'MAX_LEVERAGE': '4', 'MAX_MARGIN_PCT': '40',
                      'MAX_CONCENTRATION_PCT': '25', 'MAX_VAR_PCT': '2', 'MAX_ES_PCT': '3', 'MAX_STRESS_LOSS_PCT': '10'},
    'CUSTOM': {},
}


class ProfileLimit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: str
    value: Decimal = Field(ge=0, max_digits=38, decimal_places=12)
    hard: bool = True


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM']
    scope: Literal['FIRM', 'ACCOUNT', 'DESK', 'BROKER', 'USER', 'STRATEGY'] = 'FIRM'
    target_id: UUID | None = None
    limits: list[ProfileLimit] = Field(default_factory=list, max_length=60)
    reason: str = Field(min_length=5, max_length=500)


def _existing(db, scope: str, target_id, kind: str) -> dict | None:
    r = db.execute("SELECT * FROM risk_limits WHERE scope=%s AND target_id IS NOT DISTINCT FROM %s AND kind=%s AND factor IS NULL "
                   "AND (scope <> 'FIRM' OR tenant_id = corei_ctx_tenant()) "
                   "AND applies_to='BOTH' AND expires_at IS NULL", (scope, str(target_id) if target_id else None, kind)).fetchone()
    return dict(r) if r else None


def _limits_of(data: ProfileIn) -> list[ProfileLimit]:
    if data.limits:
        return data.limits
    return [ProfileLimit(kind=k, value=Decimal(v)) for k, v in PRESETS[data.mode].items()]


def preview(db, data: ProfileIn) -> dict:
    changes = []
    for lim in _limits_of(data):
        if lim.kind not in risk.KINDS:
            raise HTTPException(422, f'Unknown limit kind {lim.kind}.')
        cur = _existing(db, data.scope, data.target_id, lim.kind)
        if cur is None:
            what = 'ADD'
        elif D(cur['value']) == lim.value and cur['enabled'] and cur['hard'] == lim.hard:
            what = 'SAME'
        else:
            tighter = lim.value > D(cur['value']) if lim.kind.startswith('MIN_') else lim.value < D(cur['value'])
            what = 'TIGHTEN' if tighter else 'LOOSEN'
        changes.append({'kind': lim.kind, 'plain': risk.PLAIN.get(lim.kind, lim.kind), 'unit': risk.UNITS.get(lim.kind),
                        'from': str(cur['value']) if cur else None, 'to': str(lim.value), 'hard': lim.hard, 'change': what})
    return {'mode': data.mode, 'scope': data.scope, 'target_id': str(data.target_id) if data.target_id else None, 'changes': changes,
            'loosens': sum(1 for c in changes if c['change'] == 'LOOSEN')}


def save_version(actor: str, data: ProfileIn) -> dict:
    with store.transaction('write') as db:
        n = db.execute('SELECT COALESCE(max(version), 0) + 1 AS v FROM risk_profiles').fetchone()['v']
        values = {'scope': data.scope, 'target_id': str(data.target_id) if data.target_id else None,
                  'limits': [{'kind': x.kind, 'value': str(x.value), 'hard': x.hard} for x in _limits_of(data)]}
        row = db.execute('INSERT INTO risk_profiles(id, version, mode, values, reason, created_by) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), n, data.mode, Jsonb(values), data.reason, actor)).fetchone()
        store.audit(db, actor, 'SAVE_RISK_PROFILE', 'risk_profile', row['id'], None, dict(row), data.reason)
        return store.clean(row)


def versions(db) -> list[dict]:
    return [store.clean(r) for r in db.execute('SELECT * FROM risk_profiles ORDER BY version DESC LIMIT 100').fetchall()]


def _write(actor: str, scope: str, target_id, kind: str, value: Decimal, hard: bool, reason: str, budget_id=None) -> dict:
    with store.transaction('read') as db:
        cur = _existing(db, scope, target_id, kind)
    body = {'scope': scope, 'target_id': str(target_id) if target_id else None, 'kind': kind, 'value': str(value), 'enabled': True,
            'hard': hard, 'reason': reason}
    if cur:
        body |= {'note': cur.get('note') or '', 'warn_levels': [int(D(w)) for w in (cur.get('warn_levels') or [50, 80, 95])],
                 'adaptive': cur.get('adaptive'), 'applies_to': 'BOTH'}
    out = risk.save_limit(actor, risk.LimitIn.model_validate(body), UUID(str(cur['id'])) if cur else None, cur['version'] if cur else None)
    if budget_id and not out.get('change_request') and out.get('id'):
        with store.transaction('write') as db:
            db.execute('UPDATE risk_limits SET budget_id=%s WHERE id=%s', (str(budget_id), str(out['id'])))
    return out


def apply(actor: str, version: int, reason: str) -> dict:
    with store.transaction('read') as db:
        row = db.execute('SELECT * FROM risk_profiles WHERE version=%s', (version,)).fetchone()
    if not row:
        raise HTTPException(404, 'Profile version not found.')
    v = row['values']
    applied, pending, failed = [], [], []
    for lim in v['limits']:
        try:
            out = _write(actor, v['scope'], v.get('target_id'), lim['kind'], Decimal(lim['value']), lim.get('hard', True),
                         f"Profile v{version} ({row['mode'].lower()}): {reason}")
            (pending if out.get('change_request') else applied).append(lim['kind'])
        except HTTPException as exc:
            failed.append({'kind': lim['kind'], 'error': exc.detail})
    return {'version': version, 'applied': applied, 'pending_second_person': pending, 'failed': failed}


# ---------- budgets ----------

class BudgetIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    parent_id: UUID | None = None
    scope: Literal['FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER']
    target_id: UUID | None = None
    kind: Literal['MAX_DAILY_LOSS', 'MAX_GROSS_EXPOSURE', 'MAX_VAR_PCT', 'MAX_DRAWDOWN_PCT']
    amount: Decimal = Field(ge=0, max_digits=38, decimal_places=12)
    method: Literal['AMOUNT', 'PERCENT_OF_PARENT', 'EQUAL'] = 'AMOUNT'
    note: str = Field(default='', max_length=500)
    reason: str = Field(min_length=5, max_length=500)


def _resolved(rows: dict, node: dict) -> Decimal:
    """The node's amount in the parent's unit: AMOUNT as given, PERCENT_OF_PARENT of the parent's, EQUAL share."""
    if node['method'] == 'AMOUNT' or not node.get('parent_id'):
        return D(node['amount'])
    parent = rows[str(node['parent_id'])]
    base = _resolved(rows, parent)
    if node['method'] == 'PERCENT_OF_PARENT':
        return base * D(node['amount']) / 100
    siblings = [r for r in rows.values() if str(r.get('parent_id')) == str(node['parent_id'])]
    return base / len(siblings)


def budgets(db) -> list[dict]:
    rows = {str(r['id']): dict(r) for r in db.execute('SELECT * FROM risk_budgets ORDER BY updated_at').fetchall()}
    out = []
    for r in rows.values():
        kids = [k for k in rows.values() if str(k.get('parent_id')) == str(r['id'])]
        mine = _resolved(rows, r)
        used = sum((_resolved(rows, k) for k in kids), Decimal(0))
        additive = r['kind'] in ('MAX_DAILY_LOSS', 'MAX_GROSS_EXPOSURE')
        out.append({**store.clean(r), 'resolved': str(mine.quantize(Decimal('0.01'))), 'children': len(kids),
                    'allocated': str(used.quantize(Decimal('0.01'))) if additive else None,
                    'unallocated': str((mine - used).quantize(Decimal('0.01'))) if additive else None})
    return out


def _check(db, data: BudgetIn, budget_id: UUID | None) -> None:
    if (data.scope == 'FIRM') != (data.target_id is None):
        raise HTTPException(422, 'A firm budget has no target; every other scope needs one.')
    if data.method != 'AMOUNT' and not data.parent_id:
        raise HTTPException(422, 'Only a child budget is a percentage or an equal share of its parent.')
    if data.method == 'PERCENT_OF_PARENT' and data.amount > 100:
        raise HTTPException(422, 'A share of the parent is at most 100%.')
    if not data.parent_id:
        return
    rows = {str(r['id']): dict(r) for r in db.execute('SELECT * FROM risk_budgets').fetchall()}
    parent = rows.get(str(data.parent_id))
    if not parent:
        raise HTTPException(422, 'The parent budget does not exist.')
    if parent['kind'] != data.kind:
        raise HTTPException(422, 'A child budget has the same kind as its parent.')
    me = {'id': str(budget_id or uuid4()), 'parent_id': str(data.parent_id), 'amount': data.amount, 'method': data.method, 'kind': data.kind}
    rows[me['id']] = me
    node = parent
    seen = {me['id']}
    while node.get('parent_id'):   # no cycles
        if str(node['id']) in seen:
            raise HTTPException(422, 'A budget cannot be its own ancestor.')
        seen.add(str(node['id']))
        node = rows[str(node['parent_id'])]
    pa = _resolved(rows, parent)
    kids = [k for k in rows.values() if str(k.get('parent_id')) == str(data.parent_id)]
    if data.kind in ('MAX_DAILY_LOSS', 'MAX_GROSS_EXPOSURE'):
        total = sum((_resolved(rows, k) for k in kids), Decimal(0))
        if total > pa:
            raise HTTPException(422, f'The children add up to {total.normalize()}, more than the parent {pa.normalize()}.')
    elif _resolved(rows, me) > pa:
        raise HTTPException(422, f'A child percentage cannot exceed the parent ({pa.normalize()}).')


def save_budget(actor: str, data: BudgetIn, budget_id: UUID | None = None) -> dict:
    with store.transaction('write') as db:
        _check(db, data, budget_id)
        tid = str(data.target_id) if data.target_id else None
        if budget_id is None:
            row = db.execute('INSERT INTO risk_budgets(id, parent_id, scope, target_id, kind, amount, method, note, updated_by) '
                             'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *', (uuid4(), str(data.parent_id) if data.parent_id else None, data.scope,
                                                                                 tid, data.kind, data.amount, data.method, data.note, actor)).fetchone()
            store.audit(db, actor, 'CREATE_RISK_BUDGET', 'risk_budget', row['id'], None, dict(row), data.reason)
        else:
            before = db.execute('SELECT * FROM risk_budgets WHERE id=%s FOR UPDATE', (str(budget_id),)).fetchone()
            if not before:
                raise HTTPException(404, 'Budget not found.')
            row = db.execute('UPDATE risk_budgets SET parent_id=%s, scope=%s, target_id=%s, kind=%s, amount=%s, method=%s, note=%s, '
                             'version=version+1, updated_by=%s, updated_at=now() WHERE id=%s RETURNING *',
                             (str(data.parent_id) if data.parent_id else None, data.scope, tid, data.kind, data.amount, data.method, data.note, actor,
                              str(budget_id))).fetchone()
            store.audit(db, actor, 'UPDATE_RISK_BUDGET', 'risk_budget', budget_id, dict(before), dict(row), data.reason)
        return store.clean(row)


def delete_budget(actor: str, budget_id: UUID, reason: str) -> None:
    with store.transaction('delete') as db:
        before = db.execute('SELECT * FROM risk_budgets WHERE id=%s', (str(budget_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Budget not found.')
        db.execute('UPDATE risk_limits SET budget_id=NULL WHERE budget_id=%s', (str(budget_id),))
        db.execute('DELETE FROM risk_budgets WHERE id=%s', (str(budget_id),))
        store.audit(db, actor, 'DELETE_RISK_BUDGET', 'risk_budget', budget_id, dict(before), None, reason)


def apply_budget(actor: str, budget_id: UUID, reason: str) -> dict:
    """Write the node (and its whole subtree) as limits through the ordinary limit path."""
    with store.transaction('read') as db:
        rows = {str(r['id']): dict(r) for r in db.execute('SELECT * FROM risk_budgets').fetchall()}
    if str(budget_id) not in rows:
        raise HTTPException(404, 'Budget not found.')
    todo, out = [rows[str(budget_id)]], []
    while todo:
        n = todo.pop(0)
        value = _resolved(rows, n).quantize(Decimal('0.01'))
        try:
            r = _write(actor, n['scope'], n['target_id'], n['kind'], value, True, f'Budget: {reason}', n['id'])
            out.append({'budget_id': str(n['id']), 'kind': n['kind'], 'value': str(value), 'result': 'PENDING' if r.get('change_request') else 'APPLIED'})
        except HTTPException as exc:
            out.append({'budget_id': str(n['id']), 'kind': n['kind'], 'value': str(value), 'result': 'FAILED', 'error': exc.detail})
        todo += [k for k in rows.values() if str(k.get('parent_id')) == str(n['id'])]
    return {'applied': out}
