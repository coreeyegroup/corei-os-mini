"""Strategies as a book, and champion/challenger (1.30.0, SI-14/SI-15).

Why it exists: three strategies that win and lose on the same days are one bet. Institutional desks allocate across
strategies by risk and correlation, and improve a running strategy by letting a challenger prove itself beside the
champion before it replaces it. Retail benefits too: two correlated strategies on one account double the risk.
Purpose: book(db, mode, days) → per running deployment its daily realised P&L series (per currency), volatility,
correlation matrix, diversification ratio; propose(actor, method) → weights (EQUAL, EQUAL_RISK, RISK_PARITY,
KELLY_CAPPED, OWNER) with the cap per strategy and the correlation cap; decide(actor, id, approve) → applies the
weights to the deployments' weight multiplier; challengers: start, evaluate (the challenger version replayed on the
champion's data since the start, against the champion's live results), decide.
Must never: raise a BROKER deployment's size without a second person (the approver must differ from the proposer);
mix currencies in one series; promote a challenger by itself (promotion is the owner's version change).
Dependencies: config_store, stratintel.settings / cases, trading.backtest. Consumers: stratintel_api.
Architectural position: Stage 4 / Stage 6 boundary (strategy allocation).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..trading.common import D, ZERO
from . import cases, settings

C4 = Decimal('0.0001')


def _series(db, days: int) -> tuple[list[dict], dict]:
    deps = [dict(r) for r in db.execute("""SELECT d.id, d.mode, d.weight, s.code, i.symbol, a.code AS account, a.base_currency AS ccy
                                            FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_instruments i ON i.id=d.instrument_id
                                            JOIN cfg_accounts a ON a.id=d.account_id WHERE d.status='ACTIVE' ORDER BY s.code, i.symbol""").fetchall()]
    since = datetime.now(timezone.utc) - timedelta(days=days)
    series: dict = {}
    for d in deps:
        rows = db.execute("SELECT date_trunc('day', at) AS day, sum(realised_pnl) AS p FROM oms_fills WHERE deployment_id=%s AND at >= %s GROUP BY 1",
                          (str(d['id']), since)).fetchall()
        series[str(d['id'])] = {r['day'].date().isoformat(): D(r['p']) for r in rows}
    return deps, series


def _vol(x: dict) -> Decimal:
    v = list(x.values())
    if len(v) < 2:
        return ZERO
    m = sum(v, ZERO) / len(v)
    return (sum(((a - m) ** 2 for a in v), ZERO) / (len(v) - 1)).sqrt()


def _corr(a: dict, b: dict) -> Decimal | None:
    keys = sorted(set(a) | set(b))
    if len(keys) < 10:
        return None
    xa, xb = [a.get(k, ZERO) for k in keys], [b.get(k, ZERO) for k in keys]
    ma, mb = sum(xa, ZERO) / len(xa), sum(xb, ZERO) / len(xb)
    va, vb = sum(((x - ma) ** 2 for x in xa), ZERO), sum(((y - mb) ** 2 for y in xb), ZERO)
    if va <= 0 or vb <= 0:
        return None
    return (sum(((x - ma) * (y - mb) for x, y in zip(xa, xb)), ZERO) / (va * vb).sqrt()).quantize(Decimal('0.001'))


def book(db, days: int | None = None) -> dict:
    cfg = settings.get(db)['portfolio']
    deps, series = _series(db, int(days or cfg['lookback_days']))
    ids = [str(d['id']) for d in deps]
    vols = {i: _vol(series[i]) for i in ids}
    matrix = {i: {j: (_corr(series[i], series[j]) if i != j else Decimal(1)) for j in ids} for i in ids}
    out = []
    for d in deps:
        i = str(d['id'])
        net = sum(series[i].values(), ZERO)
        out.append({'deployment_id': i, 'strategy': d['code'], 'symbol': d['symbol'], 'account': d['account'], 'currency': d['ccy'], 'mode': d['mode'],
                    'weight': str(d['weight']), 'days': len(series[i]), 'net': str(net.quantize(Decimal('0.01'))), 'daily_vol': str(vols[i].quantize(Decimal('0.01')))})
    pairs = [{'a': x['strategy'] + ' ' + x['symbol'], 'b': y['strategy'] + ' ' + y['symbol'], 'corr': str(matrix[x['deployment_id']][y['deployment_id']])}
             for n, x in enumerate(out) for y in out[n + 1:] if matrix[x['deployment_id']][y['deployment_id']] is not None]
    by_ccy: dict = {}
    for x in out:
        by_ccy.setdefault(x['currency'], []).append(x['deployment_id'])
    div = {}
    for ccy, members in by_ccy.items():
        undiv = sum((vols[i] for i in members), ZERO)
        var = sum((vols[i] * vols[j] * (matrix[i][j] if matrix[i][j] is not None else ZERO) for i in members for j in members), ZERO)
        div[ccy] = str((undiv / var.sqrt()).quantize(Decimal('0.01'))) if var > 0 else None
    # 1.31.0 (SI-14): each run's marginal contribution to its currency book's daily volatility (book with it − book without it)
    for x in out:
        members = by_ccy[x['currency']]
        i = x['deployment_id']
        days = sorted({k for m in members for k in series[m]})

        def vol_of(ids):
            tot = [sum((series[m].get(k, ZERO) for m in ids), ZERO) for k in days]
            if len(tot) < 2:
                return None
            mean = sum(tot, ZERO) / len(tot)
            return (sum(((t - mean) ** 2 for t in tot), ZERO) / (len(tot) - 1)).sqrt()
        full, without = vol_of(members), vol_of([m for m in members if m != i]) if len(members) > 1 else ZERO
        x['marginal_vol'] = str((full - without).quantize(Decimal('0.01'))) if full is not None and without is not None else None
    return {'items': out, 'pairs': sorted(pairs, key=lambda p: -abs(D(p['corr']))), 'diversification_ratio': div,
            'matrix': {k: {j: (str(v) if v is not None else None) for j, v in row.items()} for k, row in matrix.items()},
            'note': 'Daily realised P&L per running deployment, per currency; correlation needs 10 shared days.'}


class ProposeIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    method: Literal['EQUAL', 'EQUAL_RISK', 'RISK_PARITY', 'KELLY_CAPPED', 'OWNER'] | None = None
    owner_weights: dict[str, Decimal] | None = None   # deployment id → weight %
    reason: str = Field(min_length=5, max_length=500)


def propose(actor: str, data: ProposeIn) -> dict:
    with store.transaction('write') as db:
        cfg = settings.get(db)['portfolio']
        method = data.method or cfg['method']
        b = book(db)
        items = b['items']
        if not items:
            raise HTTPException(409, 'No running deployments to allocate.')
        ids = [x['deployment_id'] for x in items]
        vol = {x['deployment_id']: D(x['daily_vol']) for x in items}
        if method == 'EQUAL':
            raw = {i: Decimal(1) for i in ids}
        elif method in ('EQUAL_RISK', 'RISK_PARITY'):
            raw = {i: (Decimal(1) / vol[i]) if vol[i] > 0 else Decimal(1) for i in ids}
            if method == 'RISK_PARITY':   # inverse volatility, then down-weighted by the average correlation with the others
                for i in ids:
                    cs = [abs(D(b['matrix'][i][j])) for j in ids if j != i and b['matrix'][i][j] is not None]
                    raw[i] = raw[i] / (1 + (sum(cs, ZERO) / len(cs) if cs else ZERO))
        elif method == 'KELLY_CAPPED':
            raw = {}
            for x in items:
                net, v, n = D(x['net']), vol[x['deployment_id']], max(1, x['days'])
                mean = net / n
                raw[x['deployment_id']] = max(ZERO, mean / (v * v)) if v > 0 else ZERO
            if not any(raw.values()):
                raw = {i: Decimal(1) for i in ids}
        else:
            if not data.owner_weights:
                raise HTTPException(422, 'Give the owner weights (deployment → %).')
            raw = {i: D(data.owner_weights.get(i, 0)) for i in ids}
        cap = max(Decimal(int(cfg['max_share_pct'])) / 100, Decimal(1) / len(ids))   # with few strategies the cap cannot be below an equal share
        total = sum(raw.values(), ZERO) or Decimal(1)
        w = {i: raw[i] / total for i in ids}
        for _ in range(10):   # the cap per strategy; the excess spread over the others
            over = {i: v for i, v in w.items() if v > cap}
            if not over:
                break
            excess = sum((v - cap for v in over.values()), ZERO)
            for i in over:
                w[i] = cap
            free = [i for i in ids if w[i] < cap]
            if not free:
                break
            fsum = sum((w[i] for i in free), ZERO) or Decimal(1)
            for i in free:
                w[i] += excess * w[i] / fsum
        ccap = D(cfg['corr_cap'])
        flagged = [p for p in b['pairs'] if abs(D(p['corr'])) > ccap]
        mean_w = sum(w.values(), ZERO) / len(w)
        weights = [{'deployment_id': x['deployment_id'], 'strategy': x['strategy'], 'symbol': x['symbol'], 'mode': x['mode'], 'current_weight': x['weight'],
                    'weight_pct': str((w[x['deployment_id']] * 100).quantize(Decimal('0.1'))),
                    'applied_weight': str((w[x['deployment_id']] / mean_w * D(x['weight'])).quantize(C4)) if mean_w else x['weight']} for x in items]
        row = db.execute('INSERT INTO si_portfolio(id, method, weights, stats, proposed_by, reason) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), method, Jsonb(weights), Jsonb({'diversification_ratio': b['diversification_ratio'], 'correlated_pairs': flagged}),
                          actor, data.reason)).fetchone()
        store.audit(db, actor, 'PROPOSE_STRATEGY_ALLOCATION', 'si_portfolio', row['id'], None, store.clean(dict(row)), data.reason)
        return store.clean(row)


def proposals(db) -> list[dict]:
    return [store.clean(r) for r in db.execute('SELECT * FROM si_portfolio ORDER BY created_at DESC LIMIT 30').fetchall()]


def decide(actor: str, proposal_id: UUID, approve: bool, reason: str) -> dict:
    with store.transaction('write') as db:
        p = db.execute("SELECT * FROM si_portfolio WHERE id=%s AND status='PROPOSED' FOR UPDATE", (str(proposal_id),)).fetchone()
        if not p:
            raise HTTPException(404, 'No open proposal with that id.')
        if approve:
            for w in p['weights']:
                d = db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (w['deployment_id'],)).fetchone()
                if not d:
                    continue
                new = D(w['applied_weight']).quantize(Decimal('0.000001'))
                if d['mode'] == 'BROKER' and new > D(d['weight']) and p['proposed_by'] == actor:
                    raise HTTPException(409, f"Four-eyes: raising the real-money size of {w['strategy']} {w['symbol']} needs an approver other than the proposer.")
                new = max(Decimal('0.000001'), min(Decimal(100), new))
                after = db.execute('UPDATE cfg_deployments SET weight=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *', (new, w['deployment_id'])).fetchone()
                store.audit(db, actor, 'UPDATE', 'deployment', d['id'], store.clean(dict(d)), store.clean(dict(after)), f'strategy allocation: {reason}')
                s = db.execute('SELECT strategy_id FROM cfg_deployments WHERE id=%s', (w['deployment_id'],)).fetchone()
                cases.event(db, s['strategy_id'], 'PORTFOLIO', actor, reason, data={'deployment_id': w['deployment_id'], 'weight': str(new)})
        row = db.execute('UPDATE si_portfolio SET status=%s, decided_by=%s, decided_at=now() WHERE id=%s RETURNING *',
                         ('APPROVED' if approve else 'REJECTED', actor, str(proposal_id))).fetchone()
        store.audit(db, actor, 'APPROVE_STRATEGY_ALLOCATION' if approve else 'REJECT_STRATEGY_ALLOCATION', 'si_portfolio', proposal_id, store.clean(dict(p)),
                    store.clean(dict(row)), reason)
        return store.clean(row)


# ---------- champion / challenger ----------

class ChallengerIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    champion_deployment_id: UUID
    challenger_version_id: UUID
    reason: str = Field(min_length=5, max_length=500)


def start_challenger(actor: str, data: ChallengerIn) -> dict:
    with store.transaction('write') as db:
        dep = db.execute('SELECT * FROM cfg_deployments WHERE id=%s', (str(data.champion_deployment_id),)).fetchone()
        v = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(data.challenger_version_id),)).fetchone()
        if not dep or not v:
            raise HTTPException(404, 'Champion deployment or challenger version not found.')
        if str(v['id']) == str(dep['strategy_version_id']):
            raise HTTPException(422, 'The challenger is the champion\'s own version.')
        row = db.execute('INSERT INTO si_challengers(id, champion_deployment_id, challenger_version_id, created_by, reason) VALUES (%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), str(dep['id']), str(v['id']), actor, data.reason)).fetchone()
        cases.event(db, dep['strategy_id'], 'CHALLENGER', actor, data.reason, data={'challenger_version_id': str(v['id']), 'deployment_id': str(dep['id'])})
        store.audit(db, actor, 'START_CHALLENGER', 'si_challenger', row['id'], None, store.clean(dict(row)), data.reason)
        return store.clean(row)


def evaluate_challenger(actor: str, challenger_id: UUID) -> dict:
    """The challenger version replayed on the champion's data source since the start (a shadow run: nothing is traded),
    against the champion version replayed on the same bars and the champion's live trades. Promotion is proposed when
    the challenger is better on 3 of 4 measures (net, Sharpe, hit rate, profit factor) and not worse on drawdown."""
    from ..trading import backtest
    with store.transaction('read') as db:
        ch = db.execute('SELECT * FROM si_challengers WHERE id=%s', (str(challenger_id),)).fetchone()
        if not ch:
            raise HTTPException(404, 'Challenger not found.')
        from ..trading.common import DEPLOYMENT_SELECT, data_source
        dep = db.execute(DEPLOYMENT_SELECT + ' WHERE d.id=%s', (str(ch['champion_deployment_id']),)).fetchone()
        src = data_source(db, dict(dep)) if dep else None
        cfg = settings.get(db)['challenger']
    if not dep or not src:
        raise HTTPException(409, 'The champion has no collected data source to replay on.')
    dep = {**dict(dep), 'data_account': src[0], 'broker_symbol': src[1]}
    start = min(ch['started_at'], datetime.now(timezone.utc) - timedelta(days=int(cfg['days'])))
    res = {}
    for label, vid in (('champion', dep['strategy_version_id']), ('challenger', ch['challenger_version_id'])):
        try:
            r = backtest.run(actor, backtest.BacktestIn(strategy_version_id=vid, account_id=dep['data_account'], broker_symbol=dep['broker_symbol'],
                                                        range_from=start, range_to=datetime.now(timezone.utc)))
            res[label] = r['metrics']
        except HTTPException as exc:
            res[label] = {'error': exc.detail}
    a, b = res.get('champion') or {}, res.get('challenger') or {}
    verdict, better = 'KEEP', []
    if 'error' not in a and 'error' not in b:
        for k in ('net_pnl', 'sharpe', 'win_rate_pct', 'profit_factor'):
            if b.get(k) is not None and a.get(k) is not None and D(b[k]) > D(a[k]):
                better.append(k)
        not_worse_dd = D(b.get('max_drawdown_pct') or 0) <= D(a.get('max_drawdown_pct') or 0)
        verdict = 'PROMOTE' if len(better) >= 3 and not_worse_dd else 'KEEP'
    result = {'evaluated_at': datetime.now(timezone.utc).isoformat(), 'window_from': start.isoformat(), 'champion': a, 'challenger': b, 'better_on': better, 'verdict': verdict,
              'note': 'Shadow replay of both versions on the same bars (each run is in the research log); the owner promotes by approving the challenger version '
                      'and changing the deployment.'}
    with store.transaction('write') as db:
        db.execute('UPDATE si_challengers SET result=%s, status=CASE WHEN status=%s THEN %s ELSE status END WHERE id=%s',
                   (Jsonb(_j(result)), 'RUNNING', 'PROMOTE' if verdict == 'PROMOTE' else 'RUNNING', str(challenger_id)))
        s = db.execute('SELECT strategy_id FROM cfg_deployments WHERE id=%s', (str(ch['champion_deployment_id']),)).fetchone()
        cases.event(db, s['strategy_id'], 'CHALLENGER', actor, f'challenger evaluated: {verdict.lower()}', data={'challenger_id': str(challenger_id), 'better_on': better})
    return result


def end_challenger(actor: str, challenger_id: UUID, outcome: Literal['KEEP', 'ENDED', 'PROMOTE'], reason: str) -> dict:
    with store.transaction('write') as db:
        row = db.execute('UPDATE si_challengers SET status=%s, ended_at=now() WHERE id=%s RETURNING *', (outcome, str(challenger_id))).fetchone()
        if not row:
            raise HTTPException(404, 'Challenger not found.')
        store.audit(db, actor, 'END_CHALLENGER', 'si_challenger', challenger_id, None, store.clean(dict(row)), reason)
        return store.clean(row)


def challengers(db) -> list[dict]:
    return [store.clean(r) for r in db.execute("""SELECT c.*, s.code, i.symbol, v.number AS challenger_number, cv.number AS champion_number
                                                  FROM si_challengers c JOIN cfg_deployments d ON d.id=c.champion_deployment_id
                                                  JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_instruments i ON i.id=d.instrument_id
                                                  JOIN cfg_strategy_versions v ON v.id=c.challenger_version_id
                                                  JOIN cfg_strategy_versions cv ON cv.id=d.strategy_version_id ORDER BY c.started_at DESC""").fetchall()]


def _j(x):
    import json
    return json.loads(json.dumps(x, default=str))
