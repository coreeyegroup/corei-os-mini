"""Historical qualification using the same rule evaluator as the workstation.

Must never: place an order or change a strategy; it only evaluates history.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
from datetime import date, datetime, time, timezone
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import config_store as store
from .intel import engine
from .operator_auth import Principal, current_user, require_role
from .strategy_registry import applicable
from .strategy_scan_runs import evaluator_revision
from .trading import algorithms, backtest, signal_library

router = APIRouter(prefix='/api/trading/research-campaigns', tags=['strategy research'])
ops = require_role('TRADING_OPS', 'RISK_APPROVER')
risk = require_role('RISK_APPROVER')
log = logging.getLogger(__name__)

MARKETS = {'FX': 'FX', 'METAL': 'Cmd', 'COMMODITY': 'Cmd', 'INDEX': 'Idx', 'CRYPTO': 'Crypto',
           'EQUITY': 'Eq', 'FUTURE': 'F&O', 'OPTION': 'F&O'}
TIERS = ('Near zero', 'Low', 'Typical', 'High', 'Extreme')
COSTS = {
    'FX': [(0, 0, 0), (.5, .1, 0), (1, .25, .1), (2, .5, .3), (5, 1, 1)],
    'METAL': [(0, 0, 0), (1, .1, .1), (2, .25, .25), (5, .5, .5), (12, 1, 2)],
}
DEFAULT_COSTS = [(0, 0, 0), (1, .5, .25), (3, 1, .5), (8, 2, 1), (20, 4, 3)]
ResultStatus = Literal['CANDIDATE', 'HOLD', 'BLOCKED', 'INCOMPATIBLE', 'COMPONENT', 'ERROR']


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Cost(Input):
    label: str = Field(min_length=1, max_length=30)
    spread_bps: Decimal = Field(ge=0, le=1000)
    fee_bps: Decimal = Field(ge=0, le=1000)
    slippage_bps: Decimal = Field(ge=0, le=1000)


def profiles() -> dict:
    return {asset: [Cost(label=label, spread_bps=spread, fee_bps=fee, slippage_bps=slip).model_dump(mode='json')
                    for label, (spread, fee, slip) in zip(TIERS, COSTS.get(asset, DEFAULT_COSTS))]
            for asset in MARKETS}


class Campaign(Input):
    name: str = Field(min_length=1, max_length=100)
    instruments: list[str] = Field(default_factory=list, max_length=2000)
    timeframes: list[algorithms.TF] = Field(min_length=1, max_length=7)
    start: date
    end: date
    holdout: date
    capital: Decimal = Field(default=Decimal(10000), gt=0, le=1_000_000_000, decimal_places=2)
    min_trades: int = Field(default=20, ge=2, le=10000)
    max_drawdown: Decimal = Field(default=Decimal(20), gt=0, le=100)
    scope: Literal['CATALOGUE', 'SAVED', 'BOTH'] = 'BOTH'
    recipe_keys: list[str] = Field(default_factory=list, max_length=2000)
    preferred_account: UUID | None = None
    cost_overrides: dict[str, list[Cost]] = Field(default_factory=dict, max_length=len(MARKETS))

    @model_validator(mode='after')
    def validate_campaign(self):
        if not self.start < self.holdout < self.end or (self.end - self.start).days > 3660:
            raise ValueError('Choose a holdout start inside a history window no longer than ten years.')
        if len(set(self.timeframes)) != len(self.timeframes) or len(set(self.instruments)) != len(self.instruments):
            raise ValueError('Select each instrument and timeframe only once.')
        for asset, costs in self.cost_overrides.items():
            if asset not in MARKETS or [c.label for c in costs] != list(TIERS):
                raise ValueError('Cost overrides must include the five standard scenarios for a supported asset class.')
            vectors = [(c.spread_bps, c.fee_bps, c.slippage_bps) for c in costs]
            if any(a > b for low, high in zip(vectors, vectors[1:]) for a, b in zip(low, high)):
                raise ValueError('Spread, fee and slippage must rise or stay flat across scenarios.')
        return self


class Key(Input):
    instrument: str = Field(min_length=1, max_length=32)
    timeframe: algorithms.TF
    recipe: str = Field(min_length=1, max_length=100)


class Portfolio(Input):
    candidates: list[Key] = Field(min_length=2, max_length=12)


class Shortlist(Input):
    timeframe: algorithms.TF
    limit: int = Field(default=5, ge=2, le=12)


class Review(Input):
    candidate: Key
    decision: Literal['PAPER_CANDIDATE', 'HOLD']
    reason: str = Field(min_length=5, max_length=500)


@cache
def revision() -> str:
    digest = hashlib.sha256(evaluator_revision().encode())
    for path in [Path(__file__), Path(backtest.__file__), *sorted(Path(backtest.__file__).with_name('strategy_lib').glob('*.py'))]:
        digest.update(path.read_bytes())
    return digest.hexdigest()


def catalogue_recipes() -> list[dict]:
    recipes = []
    for item in signal_library.catalogue():
        if item['role'] == 'FILTER' and not item['needs']:
            common = [market for market in item['markets'] if market in ('FX', 'Idx', 'Eq', 'Cmd', 'Crypto')]
            if common:
                recipes.append({'key': f"EMA + {item['kind']}", 'label': item['label'], 'role': 'SIGNAL', 'markets': common,
                                'missing': [], 'algorithm': 'SIGNAL_BLEND', 'parameters': {
                                    'components': [{'kind': 'EMA_TREND', 'weight': 1, 'parameters': {'fast': 9, 'slow': 21, 'scale': 1}}],
                                    'entry': 40, 'exit': 10,
                                    'gates': [{'kind': item['kind'], 'parameters': item['defaults'], 'min_score': 0, 'max_score': 100}],
                                }})
        recipes.append({'key': item['kind'], 'label': item['label'], 'role': item['role'], 'markets': item['markets'],
                        'missing': item['needs'], 'algorithm': 'SIGNAL_BLEND',
                        'parameters': {'components': [{'kind': item['kind'], 'weight': 1, 'parameters': item['defaults']}],
                                       'entry': 40, 'exit': 10}})
    return recipes


def sources(db, preferred=None) -> list[dict]:
    return db.execute("""
        SELECT i.id AS instrument_id, i.symbol, i.asset_class, i.market, i.quote_currency, i.tick_size,
               i.contract_size, i.min_quantity, i.quantity_step,
               source.account_id, source.broker_symbol, source.account_code, source.platform
        FROM cfg_instruments i
        LEFT JOIN LATERAL (
            SELECT p.account_id, p.broker_symbol, a.code AS account_code, c.platform
            FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
            JOIN cfg_connections c ON c.id=a.connection_id
            WHERE p.instrument_id=i.id AND p.status <> 'ARCHIVED'
              AND (%s::uuid IS NULL OR p.account_id=%s::uuid)
            ORDER BY (p.status='ACTIVE') DESC, (c.environment='DEMO') DESC, a.code, p.broker_symbol, p.id LIMIT 1
        ) source ON true
        WHERE i.status='ACTIVE' ORDER BY i.symbol
    """, (preferred, preferred)).fetchall()


def campaign_recipes(db, scope, timeframes=None):
    recipes = catalogue_recipes() if scope != 'SAVED' else []
    if scope != 'CATALOGUE':
        saved = db.execute("""
            SELECT s.code, s.applies_to, v.id, v.algorithm, v.parameters, v.number
            FROM cfg_strategies s JOIN cfg_strategy_versions v ON v.strategy_id=s.id
            WHERE s.status='ACTIVE' AND v.state IN ('APPROVED','DRAFT')
            ORDER BY s.code, v.number
        """).fetchall()
        for v in saved:
            if timeframes is None or v['parameters'].get('timeframe', 'H1') in timeframes:
                recipes.append({'key': f"{v['code']} v{v['number']}", 'label': v['code'], 'role': 'SIGNAL', 'markets': [],
                                'missing': [], 'version_id': str(v['id']), 'applies_to': v['applies_to'],
                                'algorithm': v['algorithm'], 'parameters': v['parameters']})
    return recipes


@router.get('/options')
def options(_: Principal = Depends(current_user)):
    with store.transaction('read') as db:
        instruments = sources(db)
        rules = campaign_recipes(db, 'BOTH')
        accounts = db.execute("""
            SELECT DISTINCT a.id, a.code FROM cfg_accounts a
            JOIN md_collection_plans p ON p.account_id=a.id WHERE p.status <> 'ARCHIVED' ORDER BY a.code
        """).fetchall()
    return {'rules': [{'key': r['key'], 'label': r['label'], 'saved': bool(r.get('version_id')), 'version_id': r.get('version_id'),
                       'timeframe': r['parameters'].get('timeframe', 'H1') if r.get('version_id') else None} for r in rules],
            'instruments': [{'symbol': x['symbol'], 'asset_class': x['asset_class'], 'account_code': x['account_code']}
                            for x in instruments],
            'accounts': accounts, 'cost_profiles': profiles(), 'catalogue_count': len(signal_library.catalogue())}


def campaign_scope(db, payload):
    universe = sources(db, payload.preferred_account)
    selected = set(payload.instruments)
    if selected - {x['symbol'] for x in universe}:
        raise HTTPException(422, 'The selected universe contains an unknown or inactive instrument.')
    universe = [x for x in universe if not selected or x['symbol'] in selected]
    recipes = campaign_recipes(db, payload.scope, payload.timeframes)
    if payload.recipe_keys:
        keys = set(payload.recipe_keys)
        if keys - {r['key'] for r in recipes}:
            raise HTTPException(422, 'A selected rule is unavailable for this scope or timeframe.')
        recipes = [r for r in recipes if r['key'] in keys]
    pairs = len(universe) * len(payload.timeframes) * len(recipes)
    if not pairs:
        raise HTTPException(422, 'No instruments or rules match the campaign selection.')
    if pairs > 250000:
        raise HTTPException(422, f'{pairs:,} cases exceed the 250,000-case campaign limit. Use fewer timeframes or instruments.')
    return universe, recipes, pairs


@router.post('/preflight')
def preflight(payload: Campaign, check_history: bool = False, _: Principal = Depends(ops)):
    request = payload.model_dump(mode='json')
    reasons = {}
    pending = []
    with store.transaction('read') as db:
        universe, recipes, pairs = campaign_scope(db, payload)
        for instrument in universe:
            for tf in payload.timeframes:
                eligible_recipes = []
                for recipe in recipes:
                    issue = eligibility(recipe, instrument, tf)
                    if issue:
                        reasons[issue[1]] = reasons.get(issue[1], 0) + 1
                    elif check_history:
                        eligible_recipes.append(recipe)
                if eligible_recipes:
                    pending.append((instrument, tf, eligible_recipes))
        if not check_history:
            return {'cases': pairs, 'eligible': pairs - sum(reasons.values()), 'reasons': reasons}

        checked = 0
        ready = 0
        # Use the actual run's bar-source policy. Bound interactive reads for large campaigns.
        for instrument, tf, eligible_recipes in pending[:8]:
            bars, _ = backtest.load_bars(db, instrument['account_id'], instrument['broker_symbol'], tf,
                                        bound(request['start']), bound(request['end'], end=True))
            holdout = bound(request['holdout'])
            cut = next((i for i, bar in enumerate(bars) if bar['bar_time'] >= holdout), len(bars))
            for recipe in eligible_recipes:
                checked += 1
                try:
                    parameters = campaign_parameters(recipe, tf)
                    warmup = algorithms.warmup(recipe['algorithm'], parameters)
                    issue = history_issue(instrument, request, bars, cut, warmup)
                except (ValueError, HTTPException) as exc:
                    issue = str(exc.detail if isinstance(exc, HTTPException) else exc)[:500]
                if issue:
                    reasons[issue] = reasons.get(issue, 0) + 1
                else:
                    ready += 1

    return {'cases': pairs, 'eligible': pairs - sum(reasons.values()), 'reasons': reasons,
            'history_ready': ready, 'history_pending': sum(len(group[2]) for group in pending) - checked}


@router.post('', status_code=201)
def create(payload: Campaign, user: Principal = Depends(ops)):
    run_id = uuid4()
    settings = payload.model_dump(mode='json')
    settings['cost_profiles'] = {**profiles(), **settings.pop('cost_overrides')}
    settings['indicators'] = engine.custom_definitions()
    with store.transaction() as db:
        universe, recipes, pairs = campaign_scope(db, payload)
        db.execute('INSERT INTO research_campaigns(id, created_by, request, recipes, revision) VALUES (%s,%s,%s,%s,%s)',
                   (run_id, user.username, Jsonb(jsonable_encoder(settings, custom_encoder={Decimal: str})), Jsonb(recipes), revision()))
        with db.cursor() as cursor:
            cursor.executemany('INSERT INTO research_jobs(campaign_id, instrument, timeframe, source) VALUES (%s,%s,%s,%s)',
                               [(run_id, ins['symbol'], tf, Jsonb(store.clean(ins))) for ins in universe for tf in payload.timeframes])
    return {'id': str(run_id), 'cases': pairs}


def lookup(db, campaign_id):
    row = db.execute('SELECT * FROM research_campaigns WHERE id=%s', (campaign_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Research campaign not found.')
    return row


@router.get('')
def listing(strategy_version_id: UUID | None = None, _: Principal = Depends(current_user)):
    with store.transaction('read') as db:
        return {'items': db.execute("""
            SELECT id, status, created_at, request->>'name' AS name
            FROM research_campaigns c
            WHERE (%s::uuid IS NULL OR c.recipes @> jsonb_build_array(jsonb_build_object('version_id', %s::text))
                OR EXISTS (SELECT 1 FROM research_reviews r WHERE r.campaign_id=c.id AND r.kind='PAPER_DRAFT'
                             AND r.detail->>'version_id'=%s::text))
            ORDER BY created_at DESC, id DESC LIMIT 100
        """, (strategy_version_id, strategy_version_id, strategy_version_id)).fetchall()}


@router.get('/{campaign_id}')
def detail(campaign_id: UUID, _: Principal = Depends(current_user)):
    with store.transaction('read') as db:
        run = lookup(db, campaign_id)
        counts = db.execute('SELECT status, count(*) AS count FROM research_results WHERE campaign_id=%s GROUP BY status',
                            (campaign_id,)).fetchall()
        jobs = db.execute('SELECT count(*) AS total, count(*) FILTER (WHERE completed) AS done FROM research_jobs WHERE campaign_id=%s',
                          (campaign_id,)).fetchone()
        reviews = db.execute('SELECT kind, actor, detail, created_at FROM research_reviews WHERE campaign_id=%s ORDER BY created_at DESC LIMIT 50',
                             (campaign_id,)).fetchall()
    return {'id': run['id'], 'status': run['status'], 'request': run['request'], 'counts': counts,
            'jobs': jobs, 'cases': jobs['total'] * len(run['recipes']), 'reviews': reviews,
            'revision_matches': run['revision'] == revision()}


@router.get('/{campaign_id}/results')
def results(campaign_id: UUID, status: ResultStatus | None = None, instrument: str = Query('', max_length=32),
            offset: int = Query(0, ge=0), _: Principal = Depends(current_user)):
    with store.transaction('read') as db:
        lookup(db, campaign_id)
        rows = db.execute("""
            SELECT r.instrument, r.timeframe, r.recipe, r.status, r.detail, j.input_digest,
                   j.source->>'account_code' AS account_code, j.source->>'broker_symbol' AS broker_symbol,
                   (SELECT v.detail->>'decision' FROM research_reviews v
                    WHERE v.campaign_id=r.campaign_id AND v.kind='REVIEW'
                      AND v.detail->'candidate'=jsonb_build_object('instrument',r.instrument,'timeframe',r.timeframe,'recipe',r.recipe)
                    ORDER BY v.created_at DESC,v.id DESC LIMIT 1) AS paper_decision,
                   EXISTS (SELECT 1 FROM research_reviews v
                           WHERE v.campaign_id=r.campaign_id AND v.kind='PAPER_DRAFT'
                             AND v.detail->'candidate'=jsonb_build_object('instrument',r.instrument,'timeframe',r.timeframe,'recipe',r.recipe)) AS paper_draft
            FROM research_results r JOIN research_jobs j USING (campaign_id,instrument,timeframe)
            WHERE r.campaign_id=%s AND (%s::text IS NULL OR r.status=%s)
              AND (%s='' OR position(upper(%s) IN r.instrument)>0)
            ORDER BY (r.status='CANDIDATE') DESC,
                     (r.detail->'holdout'->'Typical'->>'return_pct')::numeric DESC NULLS LAST, r.instrument, r.timeframe, r.recipe
            LIMIT 51 OFFSET %s
        """, (campaign_id, status, status, instrument, instrument, offset)).fetchall()
    return {'items': rows[:50], 'more': len(rows) > 50}


@router.post('/{campaign_id}/control/{action}')
def control(campaign_id: UUID, action: Literal['pause', 'resume', 'retry'], _: Principal = Depends(ops)):
    with store.transaction() as db:
        row = db.execute('SELECT status, revision FROM research_campaigns WHERE id=%s FOR UPDATE', (campaign_id,)).fetchone()
        if row is None:
            raise HTTPException(404, 'Research campaign not found.')
        allowed = {'pause': ('QUEUED', 'RUNNING'), 'resume': ('PAUSED',), 'retry': ('COMPLETED', 'FAILED')}
        if row['status'] not in allowed[action]:
            raise HTTPException(409, 'This campaign cannot perform that action in its current state.')
        if action != 'pause' and row['revision'] != revision():
            raise HTTPException(409, 'The evaluator changed. Start a new campaign from the reviewed settings.')
        if action == 'retry':
            updated = db.execute("""
                UPDATE research_jobs j SET completed=false, error=NULL WHERE campaign_id=%s AND (
                  j.error IS NOT NULL OR EXISTS (SELECT 1 FROM research_results r
                    WHERE r.campaign_id=j.campaign_id AND r.instrument=j.instrument AND r.timeframe=j.timeframe AND r.status='ERROR'))
            """, (campaign_id,)).rowcount
            if not updated:
                raise HTTPException(409, 'This campaign has no failed cases to retry.')
        target = 'PAUSED' if action == 'pause' else 'QUEUED'
        db.execute('UPDATE research_campaigns SET status=%s WHERE id=%s', (target, campaign_id))
    return {'status': target}


def eligibility(recipe, source, tf):
    if recipe['missing']:
        return 'BLOCKED', 'Missing inputs: ' + ', '.join(recipe['missing'])
    if recipe['role'] != 'SIGNAL':
        return 'COMPONENT', f"{recipe['role'].title()} requires a complete recipe or portfolio."
    if recipe['markets'] and MARKETS[source['asset_class']] not in recipe['markets']:
        return 'INCOMPATIBLE', 'Formula is outside its catalogue market scope.'
    if recipe.get('applies_to') and not applicable(recipe['applies_to'], source['symbol']):
        return 'INCOMPATIBLE', 'Saved strategy excludes this instrument.'
    if recipe.get('version_id') and recipe['parameters'].get('timeframe', 'H1') != tf:
        return 'INCOMPATIBLE', 'Saved version pins a different timeframe.'
    if not source['account_id']:
        return 'BLOCKED', 'No collected source for this instrument on the selected account scope.'
    return None


def bound(value, end=False):
    return datetime.combine(date.fromisoformat(value), time.max if end else time.min, timezone.utc)


def snapshot(db, job, request):
    if job['snapshot']:
        raw = gzip.decompress(job['snapshot'])
        if hashlib.sha256(raw).hexdigest() != job['input_digest']:
            raise ValueError('Saved history fingerprint does not match')
        data = json.loads(raw)
    else:
        source, tf = job['source'], job['timeframe']
        bars, policy = backtest.load_bars(db, source['account_id'], source['broker_symbol'], tf,
                                          bound(request['start']), bound(request['end'], end=True))
        market = engine.market_of(db, source['account_id'], source['broker_symbol'])
        data = {'bars': jsonable_encoder(bars, custom_encoder={Decimal: str}), 'policy': policy, 'market': market}
        raw = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    for bar in data['bars']:
        bar['bar_time'] = datetime.fromisoformat(bar['bar_time'])
        for key in ('open', 'high', 'low', 'close', 'volume', 'spread_avg'):
            if bar.get(key) is not None:
                bar[key] = float(bar[key])
    return data, raw


def fresh_targets(walk):
    """Start a validation segment flat and wait for its first rule transition."""
    first = next((i for i, row in enumerate(walk) if row['change']), len(walk))
    return [{'target': 'FLAT', 'change': False, 'strength': 0, 'reason': ''}] * first + walk[first:]


def qualifies(metrics, request):
    return (metrics['trades'] >= request['min_trades']
            and Decimal(metrics['net_pnl']) > 0
            and Decimal(metrics['max_drawdown_pct']) <= Decimal(request['max_drawdown']))


def campaign_parameters(recipe, tf):
    schema = algorithms.ALGORITHMS[recipe['algorithm']]['model']
    return schema.model_validate({**recipe['parameters'], 'timeframe': tf}).model_dump(mode='json')


def history_issue(source, request, bars, cut, warmup):
    if cut < warmup + 3 or len(bars) - cut < 3 or len(bars) >= backtest.MAX_BARS:
        return 'Insufficient closed bars in the screening or holdout window, or the bar limit was reached.'
    if Decimal(source['min_quantity']) * Decimal(source['contract_size']) * Decimal(str(bars[0]['open'])) > Decimal(request['capital']):
        return 'Minimum order notional exceeds the research capital.'
    return None


def evaluate(recipe, source, tf, request, bars, rows, cut):
    parameters = campaign_parameters(recipe, tf)
    warmup = algorithms.warmup(recipe['algorithm'], parameters)
    if issue := history_issue(source, request, bars, cut, warmup):
        return 'BLOCKED', {'reason': issue}
    walk = algorithms.run(recipe['algorithm'], parameters, bars, rows)
    costs = [Cost.model_validate(c) for c in request['cost_profiles'][source['asset_class']]]
    capital = Decimal(request['capital'])
    qty = Decimal(source['min_quantity'])

    def segment(start, end, cost):
        target = walk[start:end]
        return backtest.simulate(bars[start:end], fresh_targets(target) if start else target,
                                 source, qty, 0, Decimal(0), capital, tf,
                                 spread_bps=cost.spread_bps, fee_bps=cost.fee_bps,
                                 slippage_bps=cost.slippage_bps, cash_limit=True)

    screen = {cost.label: segment(0, cut, cost)['metrics'] for cost in costs}
    profitable = [tier for tier, metrics in screen.items() if Decimal(metrics['net_pnl']) > 0]
    result = {'last_profitable_tier': profitable[-1] if profitable else None, 'parameters': parameters, 'algorithm': recipe['algorithm'], 'version_id': recipe.get('version_id'),
              'quantity': str(qty), 'screening': screen, 'holdout': {}}
    if not all(qualifies(screen[name], request) for name in ('Typical', 'High')):
        return 'HOLD', {**result, 'reason': 'Typical or high costs failed the screening P&L, trade-count or drawdown criteria.'}
    holdout = {cost.label: segment(cut, len(bars), cost)['metrics'] for cost in costs}
    result['holdout'] = holdout
    if not all(qualifies(holdout[name], request) for name in ('Typical', 'High')):
        return 'HOLD', {**result, 'reason': 'Typical or high costs failed the holdout P&L, trade-count or drawdown criteria.'}
    # Show consecutive forward windows separately. Parameters remain untouched throughout.
    first = max(warmup + 3, cut // 2)
    if cut - first >= 9:
        bounds = [first + (cut - first) * i // 3 for i in range(4)]
        result['forward_windows'] = [{
            'start': bars[lo]['bar_time'].isoformat(), 'end': bars[hi - 1]['bar_time'].isoformat(),
            'typical': segment(lo, hi, costs[2])['metrics'],
        } for lo, hi in zip(bounds, bounds[1:])]
    return 'CANDIDATE', {**result, 'reason': 'Screening and held-out results passed at typical and high costs.'}


def process_job(db, campaign, job):
    source, tf, request = job['source'], job['timeframe'], campaign['request']
    dispositions = [(recipe, eligibility(recipe, source, tf)) for recipe in campaign['recipes']]
    data, raw = (None, None)
    if any(not disposition for _, disposition in dispositions):
        data, raw = snapshot(db, job, request)
    bars = data['bars'] if data else []
    cut = next((i for i, bar in enumerate(bars) if bar['bar_time'] >= bound(request['holdout'])), len(bars))
    custom = [d for d in request['indicators'] if tf in (d.get('timeframes') or engine.TIMEFRAMES)]
    rows = engine.features(bars, tf, custom, data['market']) if bars else []
    values = []
    for recipe, disposition in dispositions:
        if disposition:
            status, reason = disposition
            outcome = {'reason': reason}
        else:
            try:
                status, outcome = evaluate(recipe, source, tf, request, bars, rows, cut)
            except (ValueError, HTTPException) as exc:
                status, outcome = 'BLOCKED', {'reason': str(exc.detail if isinstance(exc, HTTPException) else exc)[:500]}
            except Exception:
                log.exception('Research case failed: %s %s %s', source['symbol'], tf, recipe['key'])
                status, outcome = 'ERROR', {'reason': 'Evaluation failed. Retry this input group or inspect the service log.'}
        values.append((campaign['id'], job['instrument'], tf, recipe['key'], status, Jsonb(outcome)))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO research_results(campaign_id, instrument, timeframe, recipe, status, detail)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (campaign_id,instrument,timeframe,recipe)
            DO UPDATE SET status=EXCLUDED.status, detail=EXCLUDED.detail
        """, values)
    if raw is not None and not job['snapshot']:
        db.execute('UPDATE research_jobs SET snapshot=%s, input_digest=%s WHERE campaign_id=%s AND instrument=%s AND timeframe=%s',
                   (gzip.compress(raw, mtime=0), hashlib.sha256(raw).hexdigest(), campaign['id'], job['instrument'], tf))


def step():
    # One group commits atomically. Rollback on interruption leaves it eligible for another worker.
    with store.transaction() as db:
        campaign = db.execute("""
            SELECT * FROM research_campaigns WHERE status IN ('QUEUED','RUNNING')
            ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        """).fetchone()
        if not campaign:
            return False
        cid = campaign['id']
        if campaign['revision'] != revision():
            db.execute("UPDATE research_campaigns SET status='FAILED' WHERE id=%s", (cid,))
            return True
        job = db.execute("""
            SELECT * FROM research_jobs WHERE campaign_id=%s AND NOT completed ORDER BY instrument,timeframe LIMIT 1
        """, (cid,)).fetchone()
        if job is None:
            db.execute("UPDATE research_campaigns SET status='COMPLETED' WHERE id=%s", (cid,))
            return True
        error = None
        try:
            with db.transaction():
                process_job(db, campaign, job)
        except Exception:
            log.exception('Research group failed: %s %s %s', cid, job['instrument'], job['timeframe'])
            error = 'Group failed while preparing inputs. Retry or inspect the service log.'
            with db.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO research_results(campaign_id,instrument,timeframe,recipe,status,detail)
                    VALUES (%s,%s,%s,%s,'ERROR',%s) ON CONFLICT (campaign_id,instrument,timeframe,recipe)
                    DO UPDATE SET status=EXCLUDED.status, detail=EXCLUDED.detail
                """, [(cid, job['instrument'], job['timeframe'], r['key'], Jsonb({'reason': error})) for r in campaign['recipes']])
        db.execute('UPDATE research_jobs SET completed=true,error=%s WHERE campaign_id=%s AND instrument=%s AND timeframe=%s',
                   (error, cid, job['instrument'], job['timeframe']))
        status = 'RUNNING' if db.execute('SELECT 1 FROM research_jobs WHERE campaign_id=%s AND NOT completed LIMIT 1', (cid,)).fetchone() else 'COMPLETED'
        db.execute('UPDATE research_campaigns SET status=%s WHERE id=%s', (status, cid))
    return True


async def run_forever():
    while True:
        try:
            worked = await asyncio.to_thread(step)
        except Exception:
            log.exception('Could not poll research campaigns')
            await asyncio.sleep(15)
        else:
            await asyncio.sleep(.15 if worked else 3)


def candidate(db, campaign_id, key):
    row = db.execute("""
        SELECT r.status,r.detail,j.source,j.input_digest FROM research_results r
        JOIN research_jobs j USING (campaign_id,instrument,timeframe)
        WHERE r.campaign_id=%s AND r.instrument=%s AND r.timeframe=%s AND r.recipe=%s
    """, (campaign_id, key.instrument, key.timeframe, key.recipe)).fetchone()
    if not row or row['status'] != 'CANDIDATE':
        raise HTTPException(422, 'Select a qualified candidate from this campaign.')
    return row


def save_review(db, campaign_id, actor, kind, detail):
    ident = uuid4()
    db.execute('INSERT INTO research_reviews(id,campaign_id,actor,kind,detail) VALUES (%s,%s,%s,%s,%s)',
               (ident, campaign_id, actor, kind, Jsonb(store.clean(detail))))
    return {'id': str(ident), **detail}


def completed(db, campaign_id):
    row = db.execute('SELECT * FROM research_campaigns WHERE id=%s FOR UPDATE', (campaign_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Research campaign not found.')
    if row['status'] != 'COMPLETED':
        raise HTTPException(409, 'Wait until the campaign completes.')
    return row


@router.post('/{campaign_id}/review', status_code=201)
def review(campaign_id: UUID, payload: Review, user: Principal = Depends(risk)):
    with store.transaction() as db:
        run = completed(db, campaign_id)
        result = candidate(db, campaign_id, payload.candidate)
        return save_review(db, campaign_id, user.username, 'REVIEW', {
            **payload.model_dump(mode='json'), 'source': result['source'], 'input_digest': result['input_digest'],
            'revision': run['revision'], 'parameters': result['detail']['parameters'],
            'version_id': result['detail']['version_id'], 'holdout': result['detail']['holdout'],
        })


def combine_equity(curves, capital, sleeve=None):
    """Equal, fixed capital sleeves. Carry equity across market holidays without filling future data."""
    dates = sorted({day for curve in curves for day in curve})
    allocated = sleeve if sleeve is not None else capital
    marks = [allocated] * len(curves)
    equity = []
    peak, drawdown = capital, Decimal(0)
    for day in dates:
        marks = [Decimal(curve[day]) if day in curve else mark for curve, mark in zip(curves, marks)]
        value = capital - allocated * len(curves) + sum(marks) if sleeve is not None else sum(marks) / len(marks)
        peak = max(peak, value)
        drawdown = max(drawdown, (peak - value) * 100 / peak)
        equity.append({'date': day, 'equity': str(value.quantize(Decimal('.01')))})
    end = Decimal(equity[-1]['equity']) if equity else capital
    return {'equity': equity, 'net_change': str(end - capital),
            'return_pct': str(((end - capital) * 100 / capital).quantize(Decimal('.01'))),
            'daily_drawdown_pct': str(drawdown.quantize(Decimal('.01')))}


@router.post('/{campaign_id}/shortlist')
def shortlist(campaign_id: UUID, payload: Shortlist, _: Principal = Depends(ops)):
    with store.transaction('read') as db:
        run = lookup(db, campaign_id)
        if run['status'] != 'COMPLETED':
            raise HTTPException(409, 'Wait until the campaign completes.')
        rows = db.execute("""
            WITH ranked AS (
                SELECT r.instrument,r.timeframe,r.recipe,j.source->>'quote_currency' AS currency,
                       (r.detail->'screening'->'High'->>'return_pct')::numeric AS score,
                       row_number() OVER (PARTITION BY r.instrument ORDER BY
                         (r.detail->'screening'->'High'->>'return_pct')::numeric DESC, r.recipe) AS rank
                FROM research_results r JOIN research_jobs j USING (campaign_id,instrument,timeframe)
                WHERE r.campaign_id=%s AND r.timeframe=%s AND r.status='CANDIDATE'
            ), eligible_currency AS (
                SELECT currency FROM ranked WHERE rank=1 GROUP BY currency HAVING count(*)>1
                ORDER BY count(*) DESC,currency LIMIT 1
            )
            SELECT instrument,timeframe,recipe FROM ranked JOIN eligible_currency USING (currency)
            WHERE rank=1 ORDER BY score DESC,instrument LIMIT %s
        """, (campaign_id, payload.timeframe, payload.limit)).fetchall()
    return {'items': rows}


@router.post('/{campaign_id}/portfolio', status_code=201)
def portfolio(campaign_id: UUID, payload: Portfolio, user: Principal = Depends(ops)):
    keys = payload.candidates
    if len({k.instrument for k in keys}) != len(keys) or len({k.timeframe for k in keys}) != 1:
        raise HTTPException(422, 'Choose distinct instruments on the same timeframe.')
    with store.transaction() as db:
        run = completed(db, campaign_id)
        data = [candidate(db, campaign_id, k) for k in keys]
        currencies = {r['source']['quote_currency'] for r in data}
        if len(currencies) != 1:
            raise HTTPException(422, 'Use one quote currency per portfolio comparison.')
        if run['revision'] != revision():
            raise HTTPException(409, 'Requalify this portfolio under the current evaluator.')
        configuration = run['request']
        capital = Decimal(configuration['capital'])
        sleeve = (capital // Decimal('0.01') // len(keys)) * Decimal('0.01')
        if not sleeve:
            raise HTTPException(422, 'Portfolio capital is too small to allocate to every instrument.')
        costs: dict[str, list] = {'Typical': [], 'High': []}
        members = []
        for key, row in zip(keys, data):
            source, recipe = row['source'], row['detail']
            frozen, walk = replay(db, run['id'], key, configuration, row)
            bars = frozen['bars']
            first = next(i for i, bar in enumerate(bars) if bar['bar_time'] >= bound(configuration['holdout']))
            held = fresh_targets(walk[first:])
            sizes = {}
            for label, index in (('Typical', 2), ('High', 3)):
                cost = Cost.model_validate(configuration['cost_profiles'][source['asset_class']][index])
                test = backtest.simulate(bars[first:], held, source, Decimal(recipe['quantity']), 0, Decimal(0), sleeve,
                                         key.timeframe, spread_bps=cost.spread_bps, fee_bps=cost.fee_bps,
                                         slippage_bps=cost.slippage_bps, daily=True, cash_limit=True)
                costs[label].append(test['daily_equity'])
                sizes[label] = {'trades': test['metrics']['trades'], 'unaffordable_entries': test['metrics']['unaffordable_entries']}
            members.append({**key.model_dump(mode='json'), 'input_digest': row['input_digest'],
                            'standalone': recipe['holdout']['Typical']['return_pct'], 'allocation': sizes})
        summary = {label: combine_equity(curves, capital, sleeve) for label, curves in costs.items()}
        return save_review(db, campaign_id, user.username, 'PORTFOLIO', {
            **summary['Typical'], 'high_cost': summary['High'], 'currency': next(iter(currencies)),
            'capital': str(capital), 'capital_per_instrument': str(sleeve), 'members': members,
        })


def replay(db, campaign_id, key, configuration, row):
    job = db.execute('SELECT * FROM research_jobs WHERE campaign_id=%s AND instrument=%s AND timeframe=%s',
                     (campaign_id, key.instrument, key.timeframe)).fetchone()
    if not job or not job['snapshot']:
        raise HTTPException(409, 'Frozen price history is unavailable.')
    frozen, _ = snapshot(db, job, configuration)
    indicators = [d for d in configuration['indicators'] if key.timeframe in (d.get('timeframes') or engine.TIMEFRAMES)]
    features = engine.features(frozen['bars'], key.timeframe, indicators, frozen['market'])
    recipe = row['detail']
    return frozen, algorithms.run(recipe['algorithm'], recipe['parameters'], frozen['bars'], features)



@router.post('/{campaign_id}/paper-draft', status_code=201)
def paper_draft(campaign_id: UUID, key: Key, user: Principal = Depends(ops)):
    """An explicit handoff to Setup. The created instrument-scoped version remains a draft."""
    with store.transaction() as db:
        run = completed(db, campaign_id)
        row = candidate(db, campaign_id, key)
        identity = key.model_dump(mode='json')
        reviewed = db.execute("""
            SELECT detail FROM research_reviews WHERE campaign_id=%s AND kind='REVIEW' AND detail->'candidate'=%s
            ORDER BY created_at DESC, id DESC LIMIT 1
        """, (campaign_id, Jsonb(identity))).fetchone()
        if not reviewed or reviewed['detail']['decision'] != 'PAPER_CANDIDATE':
            raise HTTPException(422, 'A Risk approver must record the candidate for Paper first.')
        existing = db.execute("""
            SELECT detail FROM research_reviews WHERE campaign_id=%s AND kind='PAPER_DRAFT' AND detail->'candidate'=%s
        """, (campaign_id, Jsonb(identity))).fetchone()
        if existing:
            return existing['detail']
        if run['revision'] != revision():
            raise HTTPException(409, 'The evaluator changed. Requalify this candidate in a new campaign.')
        source = row['source']
        if not db.execute("SELECT 1 FROM cfg_instruments WHERE id=%s AND symbol=%s AND status='ACTIVE'",
                          (source['instrument_id'], key.instrument)).fetchone():
            raise HTTPException(422, 'This instrument is no longer active under the tested symbol.')
        configuration, recipe = run['request'], row['detail']
        frozen, walk = replay(db, campaign_id, key, configuration, row)
        bars = frozen['bars']
        cost = Cost.model_validate(configuration['cost_profiles'][source['asset_class']][2])
        sim = backtest.simulate(
            bars, walk, source, Decimal(recipe['quantity']), 0, Decimal(0), Decimal(configuration['capital']), key.timeframe,
            spread_bps=cost.spread_bps, fee_bps=cost.fee_bps, slippage_bps=cost.slippage_bps, cash_limit=True,
        )
        stamp = hashlib.sha256(f'{campaign_id}:{key.instrument}:{key.timeframe}:{key.recipe}'.encode()).hexdigest()[:20].upper()
        code, strategy_id, version_id, backtest_id = f'RC_{stamp}', uuid4(), uuid4(), uuid4()
        strategy = db.execute("""
            INSERT INTO cfg_strategies(id,code,name,description,applies_to)
            VALUES (%s,%s,%s,%s,%s) RETURNING *
        """, (strategy_id, code, f'{key.instrument} {key.timeframe} · {key.recipe}'[:120],
              f'Research campaign {campaign_id}. For Paper evidence review.', [key.instrument])).fetchone()
        version = db.execute("""
            INSERT INTO cfg_strategy_versions(id,strategy_id,number,algorithm,parameters,notes,created_by)
            VALUES (%s,%s,1,%s,%s,%s,%s) RETURNING *
        """, (version_id, strategy_id, recipe['algorithm'], Jsonb(recipe['parameters']),
              f'Campaign {campaign_id} · {key.instrument} {key.timeframe} · {key.recipe}', user.username)).fetchone()
        settings = {'research_campaign': str(campaign_id), 'input_digest': row['input_digest'], 'quantity': recipe['quantity'],
                    'starting_capital': configuration['capital'], 'cash_limit': True, **cost.model_dump(mode='json')}
        db.execute("""
            INSERT INTO tr_backtests(id,strategy_version_id,algorithm,parameters,account_id,broker_symbol,instrument_id,timeframe,
              range_from,range_to,settings,metrics,trades,equity,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (backtest_id, version_id, recipe['algorithm'], Jsonb(recipe['parameters']), source['account_id'],
              source['broker_symbol'], source['instrument_id'], key.timeframe, bars[0]['bar_time'], bars[-1]['bar_time'],
              Jsonb(settings), Jsonb(sim['metrics']), Jsonb(sim['trades']), Jsonb(sim['equity']), user.username))
        store.audit(db, user.username, 'CREATE', 'strategy', strategy_id, None, strategy, 'Research candidate for Paper')
        store.audit(db, user.username, 'CREATE', 'strategy version', version_id, None, version, 'Frozen campaign evidence')
        return save_review(db, campaign_id, user.username, 'PAPER_DRAFT', {
            'candidate': identity, 'strategy_code': code, 'version_id': str(version_id),
            'backtest_id': str(backtest_id), 'input_digest': row['input_digest'],
        })
