"""Closed-bar suitability scans, workflow research and versioned strategy drafts.

Saving and handing off a draft use the existing operator roles. A handoff creates
a calculation graph draft for review through the governed lifecycle.
0.74.0: a scan reads bars like the runtime (engine.choose and the exchange calendar: a shortened session bar counts at
the session close; a closed market is not stale), and a desk Test run evaluates the desk's exact pairs (ScanPair: its
version in any state and its data source) instead of the latest approved version on the freshest feed.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import cache
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .calc_api import _bars as load_stored_bars
from .strategy_preview import preview
from .strategy_templates import template_list, template_get

from .strategy_workflow import Workflow, compile_workflow, catalog

from . import config_store as store, strategy_drafts
from .operator_auth import Principal, require_operator, require_role
from .intel import engine
from .trading import algorithms, runtime, signals
from .trading.common import D, TIMEFRAME_SECONDS, data_source, deployments, quantize

router = APIRouter(prefix='/api/trading/studio', tags=['strategy-studio'])


def classify(dep: dict, bars: list[dict], features: list[dict]) -> dict:
    """Pure decision projection; never converts a target into an executable order."""
    need = algorithms.warmup(dep['algorithm'], dep['parameters'] or {})
    if len(bars) < need + 2:
        return {'status': 'WAIT', 'reason': f'Insufficient closed bars: {len(bars)} of {need + 2} required'}
    walk = algorithms.run(dep['algorithm'], dep['parameters'], bars, features)
    last = walk[-1]
    target = last['target']
    return {
        'status': 'QUALIFIED' if target in ('LONG', 'SHORT') else 'WAIT',
        'target': target,
        'side': {'LONG': 'BUY', 'SHORT': 'SELL'}.get(target),
        'changed_on_last_bar': bool(last['change']),
        'strength': last['strength'] if last['change'] else None,
        'reason': last['reason'] if last['change'] else ('Existing position target; no new entry trigger' if target != 'FLAT' else 'No qualifying entry'),
        'bar_time': bars[-1]['bar_time'].isoformat(),
        'reference_close': str(bars[-1]['close']),
    }


@router.get('/scan')
def scan(response: Response, strategy_code: str | None = Query(None, max_length=32),
         instrument_symbol: str | None = Query(None, max_length=64),
         limit: int = Query(50, ge=1, le=100),
         _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    if not strategy_code and not instrument_symbol:
        return {'items': [], 'scope': 'ACTIVE_DEPLOYMENTS_ONLY', 'notice': 'Select an instrument or strategy to scan.'}
    out = []
    with store.transaction('read') as db:
        candidates = [d for d in deployments(db) if
                      (not strategy_code or d['strategy_code'] == strategy_code) and
                      (not instrument_symbol or d['instrument_symbol'] == instrument_symbol)][:limit]
        for dep in candidates:
            base = {'deployment_id': str(dep['id']), 'strategy_code': dep['strategy_code'],
                    'instrument_symbol': dep['instrument_symbol'], 'account_code': dep['account_code'],
                    'algorithm': dep['algorithm'], 'timeframe': (dep['parameters'] or {}).get('timeframe', 'H1')}
            try:
                src = data_source(db, dep)
                if not src:
                    result = {'status': 'WAIT', 'reason': 'No collected market-data source'}
                else:
                    bars, features = runtime.series(db, src, base['timeframe'])
                    result = classify(dep, bars, features)
            except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
                result = {'status': 'ERROR', 'reason': f'Cannot evaluate: {type(exc).__name__}'}
            out.append({**base, **result})
    return {'items': out, 'scope': 'ACTIVE_DEPLOYMENTS_ONLY',
            'notice': 'Read-only closed-bar evaluation. Target is not an entry signal; no entry, stop, target, sizing or order is implied.'}


InstrumentSymbol = Annotated[str, Field(pattern=r'^[A-Z0-9][A-Z0-9._/-]{0,31}$')]
StrategyCode = Annotated[str, Field(pattern=r'^[A-Z][A-Z0-9_]{1,31}$')]


class ScanPair(BaseModel):
    """0.74.0: one exact pair a desk Test run evaluates — its strategy version (pinned, approved or an Observe shadow draft)
    and its data source — so the result answers the question the desk asked, not the scanner's own default."""
    model_config = ConfigDict(extra='forbid')
    instrument_symbol: InstrumentSymbol
    strategy_code: StrategyCode
    strategy_version_id: UUID
    account_id: UUID
    broker_symbol: str = Field(min_length=1, max_length=64)


class SignalScanIn(BaseModel):
    model_config = ConfigDict(extra='forbid')

    instrument_symbol: InstrumentSymbol | None = None
    instrument_symbols: list[InstrumentSymbol] | None = Field(None, min_length=1)
    strategy_code: StrategyCode | None = None
    strategy_codes: list[StrategyCode] | None = Field(None, min_length=1)
    entry_lookback: int = Field(1, ge=1, le=20)
    stop_atr: Decimal = Field(Decimal('1.5'), ge=Decimal('0.1'), le=Decimal('20'), decimal_places=2)
    reward_risk: Decimal = Field(Decimal('2'), ge=Decimal('0.1'), le=Decimal('20'), decimal_places=2)
    pairs: list[ScanPair] | None = Field(None, min_length=1, max_length=20000)   # 0.74.0: exact desk pairs; None = automatic

    @model_validator(mode='after')
    def validate_scope(self):
        if self.instrument_symbol and self.instrument_symbols:
            raise ValueError('Provide instrument_symbol or instrument_symbols.')
        if self.strategy_code and (self.strategy_codes or self.instrument_symbol or self.instrument_symbols):
            raise ValueError('Provide strategy_code by itself for a single strategy scan.')
        if not (self.instrument_symbol or self.instrument_symbols or self.strategy_code or self.strategy_codes):
            raise ValueError('Select instruments or strategies to scan.')
        return self


def _fresh(bar_time: datetime, timeframe: str, market: str | None, now: datetime) -> str | None:
    """None when the latest bar may be used as of `now` (0.74.0: the exchange calendar, as the runtime: a shortened session
    bar counts once the session closes, and a closed market keeps its last bar); else the reason it may not."""
    if engine.bar_end(bar_time, timeframe, market) > now:
        return 'Latest bar has not closed yet'
    state, ended = engine.freshness(bar_time, timeframe, market, now)
    if state in ('FRESH', 'CLOSED'):
        return None
    return f'Latest closed bar is outside the scan freshness window ({state.lower()}: it ended {ended:%Y-%m-%d %H:%M} UTC)'


def _plan_signal(strategy: dict, instrument: dict, bars: list[dict], features: list[dict],
                 payload: SignalScanIn, now: datetime, market: str | None = None) -> dict:
    """Price a qualifying entry at its trigger close using the runtime's protective levels."""
    timeframe = strategy['parameters']['timeframe']
    base = {'bar_time': bars[-1]['bar_time'], 'reference_close': str(bars[-1]['close'])}
    stale = _fresh(bars[-1]['bar_time'], timeframe, market, now)
    if stale:
        return {**base, 'status': 'WAIT', 'reason': stale}

    walk = algorithms.run(strategy['algorithm'], strategy['parameters'], bars, features)
    latest = walk[-1]
    side = {'LONG': 'BUY', 'SHORT': 'SELL'}.get(latest['target'])
    if side is None:
        return {**base, 'status': 'WAIT', 'reason': 'No active long or short setup'}

    # A recent entry remains a candidate only while the strategy keeps its direction.
    trigger = next((index for index in range(len(walk) - 1, max(-1, len(walk) - 1 - payload.entry_lookback), -1)
                    if walk[index]['change']), None)
    if trigger is None:
        return {**base, 'status': 'WAIT', 'reason': f'No new entry trigger in the last {payload.entry_lookback} closed bar(s)'}

    decision = walk[trigger]
    close = D(bars[trigger]['close'])
    atr = D(features[trigger].get('atr14'))
    tick = D(instrument['tick_size'])
    if close is None or not close.is_finite() or close <= 0 or atr is None or not atr.is_finite() or atr <= 0:
        return {**base, 'status': 'WAIT', 'reason': 'A positive closed-bar price and ATR14 are required for protective levels'}
    entry = quantize(close, tick)
    direction = Decimal(1) if side == 'BUY' else Decimal(-1)
    stop, _ = signals.protective_levels({'protect': {'stop_atr': payload.stop_atr}}, decision['target'],
                                       direction, Decimal(0), {'ask': entry, 'bid': entry}, atr)
    if stop is not None:
        stop = quantize(stop, tick)
    if not stop or min(entry, stop) <= 0 or (entry - stop) * direction <= 0:
        return {**base, 'status': 'WAIT', 'reason': 'Stop loss does not fit the instrument tick size or price range'}
    risk_distance = abs(entry - stop)
    take = quantize(entry + direction * risk_distance * payload.reward_risk, tick)
    if take <= 0 or (take - entry) * direction <= 0:
        return {**base, 'status': 'WAIT', 'reason': 'Take profit does not fit the instrument tick size or price range'}
    # Discard a carried setup after its original stop or target has been touched.
    for bar in bars[trigger + 1:]:
        low, high = D(bar['low']), D(bar['high'])
        touched = (low <= stop or high >= take) if side == 'BUY' else (high >= stop or low <= take)
        if touched:
            return {**base, 'status': 'WAIT', 'reason': 'The entry plan already touched its stop or target'}

    precision = tick.normalize()
    return {
        **base, 'status': 'SIGNAL', 'side': side, 'trigger_bar_time': bars[trigger]['bar_time'],
        'bars_since_trigger': len(bars) - 1 - trigger, 'strength': max(0, min(100, decision['strength'])),
        'entry': format(entry.quantize(precision), 'f'), 'stop_loss': format(stop.quantize(precision), 'f'),
        'take_profit': format(take.quantize(precision), 'f'),
        'reward_risk': str(round(abs(take - entry) / risk_distance, 2)),
        'risk_per_contract': format((risk_distance * D(instrument['contract_size'])).normalize(), 'f'),
        'quote_currency': instrument['quote_currency'], 'reason': decision['reason'],
    }


@router.get('/scan-universe')
def scan_universe(response: Response, _: str = Depends(require_operator)):
    """The complete active registry, using the same eligibility as the scanner."""
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        instruments = db.execute("""
            SELECT i.id, i.symbol, i.name, i.asset_class, i.aliases,
                   EXISTS (SELECT 1 FROM md_collection_plans p WHERE p.instrument_id=i.id
                       AND p.status<>'ARCHIVED') AS has_source
            FROM cfg_instruments i WHERE i.status='ACTIVE' ORDER BY i.symbol
        """).fetchall()
        strategies = db.execute("""
            SELECT s.code, s.name, EXISTS (SELECT 1 FROM cfg_strategy_versions v WHERE v.strategy_id=s.id AND v.state='APPROVED') AS approved
            FROM cfg_strategies s WHERE s.status='ACTIVE' ORDER BY s.code
        """).fetchall()
        # 0.74.0: the broker universe beside the registered one — a scan reads registered instruments only, so say how
        # many symbols each source offers and how many are registered and collected (counts, never auto-registration).
        catalogues = db.execute("""
            SELECT a.id AS account_id, a.code AS account_code, count(c.*) AS catalogue, max(c.refreshed_at) AS refreshed_at,
                   (SELECT count(DISTINCT p.instrument_id) FROM md_collection_plans p WHERE p.account_id=a.id AND p.status<>'ARCHIVED') AS collected
            FROM md_symbol_catalog c JOIN cfg_accounts a ON a.id=c.account_id GROUP BY a.id, a.code ORDER BY a.code
        """).fetchall()
    return {'instruments': instruments, 'strategies': strategies, 'catalogues': catalogues,
            'counts': {'registered': len(instruments), 'with_source': sum(1 for i in instruments if i['has_source']),
                       'strategies': len(strategies), 'approved': sum(1 for x in strategies if x['approved'])}}


@router.post('/signal-scan')
def signal_scan(payload: SignalScanIn, response: Response, _: str = Depends(require_operator)):
    """Evaluate registered strategies on stored market data, with no deployment or order writes."""
    response.headers['Cache-Control'] = 'no-store'
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        instruments, strategies = resolve_scan_scope(db, payload)
        out = evaluate_scan_pairs(db, instruments, strategies, payload, now)
    out.sort(key=lambda row: (row['status'] != 'SIGNAL', -row.get('strength', 0), row['instrument_symbol'], row['strategy_code']))
    return {'items': out, 'scanned_at': now, 'stop_atr': payload.stop_atr, 'reward_risk': payload.reward_risk}


def resolve_scan_scope(db, payload):
    if payload.pairs:
        return _pinned_scope(db, payload)
    symbols = [payload.instrument_symbol] if payload.instrument_symbol else payload.instrument_symbols
    codes = [payload.strategy_code] if payload.strategy_code else payload.strategy_codes
    instruments = db.execute("""
        SELECT id, symbol, tick_size, contract_size, quote_currency FROM cfg_instruments
        WHERE status='ACTIVE' AND (%s::text[] IS NULL OR symbol=ANY(%s::text[])) ORDER BY symbol
    """, (symbols, symbols)).fetchall()
    strategies = db.execute("""
        SELECT s.code, s.applies_to, v.id AS strategy_version_id, v.number, v.algorithm, v.parameters
        FROM cfg_strategies s LEFT JOIN LATERAL (
            SELECT id, number, algorithm, parameters FROM cfg_strategy_versions
            WHERE strategy_id=s.id AND state='APPROVED' ORDER BY number DESC LIMIT 1
        ) v ON true WHERE s.status='ACTIVE' AND (%s::text[] IS NULL OR s.code=ANY(%s::text[]))
        ORDER BY s.code
    """, (codes, codes)).fetchall()

    if symbols and set(symbols) - {i['symbol'] for i in instruments}:
        raise HTTPException(404, 'One or more selected instruments are no longer active or could not be found.')
    if codes and set(codes) - {s['code'] for s in strategies}:
        raise HTTPException(404, 'One or more selected strategies are no longer active or could not be found.')
    return instruments, strategies


def _fingerprint(bars: list[dict]) -> str:
    """0.75.0: a short hash of the exact closed bars a pair was evaluated on (time and OHLC). Two runs with the same
    fingerprint read identical inputs; a different one means the bars changed (new bars, a backfill or a broker correction)."""
    h = hashlib.sha256()
    for b in bars:
        h.update(f"{b['bar_time'].isoformat()}|{b['open']}|{b['high']}|{b['low']}|{b['close']}\n".encode())
    return h.hexdigest()[:16]


def _pinned_scope(db, payload):
    """The exact versions named by the pairs (any state: a desk may test a pinned or Observe-shadow draft)."""
    symbols = sorted({p.instrument_symbol for p in payload.pairs})
    ids = sorted({str(p.strategy_version_id) for p in payload.pairs})
    instruments = db.execute("""SELECT id, symbol, tick_size, contract_size, quote_currency FROM cfg_instruments
                                WHERE status='ACTIVE' AND symbol=ANY(%s::text[]) ORDER BY symbol""", (symbols,)).fetchall()
    strategies = db.execute("""SELECT s.code, s.applies_to, v.id AS strategy_version_id, v.number, v.algorithm, v.parameters, v.state AS version_state
                               FROM cfg_strategy_versions v JOIN cfg_strategies s ON s.id=v.strategy_id
                               WHERE v.id=ANY(%s::uuid[]) ORDER BY s.code""", (ids,)).fetchall()
    if set(symbols) - {i['symbol'] for i in instruments}:
        raise HTTPException(404, 'One or more selected instruments are no longer active or could not be found.')
    if set(ids) - {str(s['strategy_version_id']) for s in strategies}:
        raise HTTPException(404, 'One or more selected strategy versions could not be found.')
    if len({s['code'] for s in strategies}) != len(strategies):
        raise HTTPException(422, 'A test names one version per strategy.')
    return instruments, strategies


def evaluate_scan_pairs(db, instruments, strategies, payload, now, *, freeze_bars=False, readiness=False):
    out = []
    pinned = {(p.instrument_symbol, p.strategy_code): p for p in (payload.pairs or [])}
    sources = defaultdict(list)
    for row in db.execute("""
        SELECT p.instrument_id, p.account_id, a.code AS account_code, p.broker_symbol
        FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
        WHERE p.instrument_id=ANY(%s::uuid[]) AND p.status<>'ARCHIVED'
        ORDER BY CASE p.status WHEN 'ACTIVE' THEN 0 ELSE 1 END,
                 CASE p.feed_role WHEN 'PRIMARY' THEN 0 WHEN 'BACKUP' THEN 1 ELSE 2 END, p.created_at, p.id
    """, ([i['id'] for i in instruments],)).fetchall():
        sources[str(row['instrument_id'])].append(row)

    custom = [] if readiness else engine.custom_definitions()

    labels: dict = {}

    @cache
    def market(account_id, symbol):
        return engine.market_of(db, account_id, symbol)

    @cache
    def closed_bars(account_id, symbol, timeframe, window):
        """0.74.0: the runtime's bar-source policy (engine.choose, exchange-aware buckets), as of `now`: only bars whose
        session-aware close is at or before `now`, so a scan, its readiness and the runtime see the same closed bar."""
        mk = market(account_id, symbol)
        cutoff = now if freeze_bars else None
        m1 = engine._load(db, account_id, symbol, 'M1', cutoff=cutoff)
        native = engine._load(db, account_id, symbol, timeframe, window, cutoff=cutoff) if timeframe != 'M1' else []
        bars, used = engine.choose(m1, native, timeframe, mk, None)
        labels[(account_id, symbol, timeframe, window)] = {'BROKER': 'NATIVE', 'M1': 'RESAMPLED_M1'}.get(used, used)
        bars = [b for b in bars if engine.bar_end(b['bar_time'], timeframe, mk) <= now][-window:]
        return (bars,)

    @cache
    def features_for(account_id, symbol, timeframe, window, series_index):
        definitions = [d for d in custom if timeframe in (d.get('timeframes') or engine.TIMEFRAMES)]
        return engine.features(closed_bars(account_id, symbol, timeframe, window)[series_index], timeframe, definitions)

    for instrument in instruments:
        for strategy in strategies:
            pair = pinned.get((instrument['symbol'], strategy['code']))
            if pinned and not pair:
                continue                                   # a desk test evaluates its own pairs only
            tf = (strategy['parameters'] or {}).get('timeframe')
            base = {'instrument_symbol': instrument['symbol'], 'strategy_code': strategy['code'],
                    'version': strategy['number'], 'timeframe': tf,
                    'strategy_version_id': strategy.get('strategy_version_id'),
                    'selection': 'PINNED' if pair else 'AUTOMATIC'}
            if strategy.get('version_state') and strategy['version_state'] != 'APPROVED':
                base['version_state'] = strategy['version_state']   # a shadow draft: evaluated, never ordered
            try:
                if strategy.get('applies_to') and instrument['symbol'] not in strategy['applies_to']:
                    result = {'status': 'WAIT', 'blocked': 'APPLICABILITY',
                              'reason': f"Not applicable: {strategy['code']} runs only on {', '.join(strategy['applies_to'][:6])}"}
                elif strategy['number'] is None:
                    result = {'status': 'WAIT', 'reason': 'Strategy has no approved version', 'blocked': 'VERSION'}
                else:
                    needed = max(15, algorithms.warmup(strategy['algorithm'], strategy['parameters']) + 2)
                    window = max(engine.WINDOW, needed + payload.entry_lookback - 1)
                    pool = ([s for s in sources[str(instrument['id'])]
                             if str(s['account_id']) == str(pair.account_id) and s['broker_symbol'] == pair.broker_symbol]
                            if pair else sources[str(instrument['id'])])
                    candidates = [
                        (bars, source, index)
                        for source in pool
                        for index, bars in enumerate(closed_bars(source['account_id'], source['broker_symbol'], tf, window))
                    ]
                    available = [candidate for candidate in candidates if len(candidate[0]) >= needed]
                    if not available:
                        count = max((len(bars) for bars, _, _ in candidates), default=0)
                        reason = (f'Insufficient closed bars: {count} of {needed} required' if candidates
                                  else f'The selected source {pair.broker_symbol} has no collection plan' if pair else 'No mapped market-data source')
                        result = {'status': 'WAIT', 'reason': reason, 'blocked': 'HISTORY' if candidates else 'MAPPING'}
                    else:
                        bars, source, index = max(available, key=lambda candidate: candidate[0][-1]['bar_time'])
                        mk = market(source['account_id'], source['broker_symbol'])
                        if readiness:
                            stale = _fresh(bars[-1]['bar_time'], tf, mk, now)
                            result = {'status': 'READY'} if not stale else {'status': 'WAIT', 'reason': stale, 'blocked': 'FRESHNESS'}
                        else:
                            rows = features_for(source['account_id'], source['broker_symbol'], tf, window, index)
                            result = _plan_signal(strategy, instrument, bars, rows, payload, now, mk)
                        result.update(account_id=source['account_id'], account_code=source['account_code'],
                                      broker_symbol=source['broker_symbol'], bar_time=bars[-1]['bar_time'],
                                      series=labels.get((source['account_id'], source['broker_symbol'], tf, window)), available_bars=len(bars),
                                      input_fingerprint=_fingerprint(bars),
                                      required_bars=needed)
            except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
                result = {'status': 'ERROR', 'reason': f'Cannot evaluate: {type(exc).__name__}'}
            out.append({**base, **result})
        features_for.cache_clear()
        closed_bars.cache_clear()
    return out


@router.post('/scan-readiness')
def scan_readiness(payload: SignalScanIn, response: Response, _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        instruments, strategies = resolve_scan_scope(db, payload)
        pairs = evaluate_scan_pairs(db, instruments, strategies, payload, now, freeze_bars=True, readiness=True)
    groups = {}
    strategy_checks = {}
    for pair in pairs:
        check = strategy_checks.setdefault(pair['strategy_code'], {
            'strategy': pair['strategy_code'], 'version': pair['version'], 'timeframe': pair['timeframe'],
            'ready': 0, 'blocked': 0,
        })
        check['ready' if pair['status'] == 'READY' else 'blocked'] += 1
        instrument = pair['instrument_symbol']
        if instrument not in groups:
            groups[instrument] = {'instrument': instrument, 'ready': 0, 'blocked': 0, 'reasons': {}, 'sources': set()}
        group = groups[instrument]
        if pair.get('broker_symbol'):
            group['sources'].add(f"{pair['account_code']} · {pair['broker_symbol']}")
        if pair['status'] == 'READY':
            group['ready'] += 1
        else:
            group['blocked'] += 1
            reason = pair['reason']
            group['reasons'][reason] = group['reasons'].get(reason, 0) + 1
    for group in groups.values():
        group['sources'] = sorted(group['sources'])
    return {'requested': len(pairs), 'ready': sum(group['ready'] for group in groups.values()),
            'items': list(groups.values()), 'strategies': list(strategy_checks.values()), 'checked_at': now}


@router.get('/builder/nodes')
def builder_nodes(response: Response, _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    return catalog()


@router.post('/builder/validate')
def validate_builder(payload: Workflow, response: Response,
                     _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return compile_workflow(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class DraftPreviewIn(BaseModel):
    workflow: Workflow
    bars: list[dict] = Field(min_length=2, max_length=5000)


@router.post('/builder/preview')
def preview_builder(payload: DraftPreviewIn, response: Response,
                    _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return preview(payload.workflow, payload.bars)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class StoredDraftPreviewIn(BaseModel):
    workflow: Workflow
    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] = 'H1'
    bars: int = Field(default=300, ge=10, le=5000)


@router.post('/builder/preview-stored')
def preview_stored_builder(payload: StoredDraftPreviewIn, response: Response,
                           _: str = Depends(require_operator)):
    """Evaluate a draft against stored historical bars, without creating orders."""
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        bars, source = load_stored_bars(db, payload.account_id, payload.symbol,
                                        payload.timeframe, payload.bars)
    try:
        result = preview(payload.workflow, bars)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**result, 'source': source, 'symbol': payload.symbol,
            'timeframe': payload.timeframe, 'account_id': str(payload.account_id)}


@router.get('/builder/templates')
def builder_templates(response: Response, _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    return template_list()


@router.get('/builder/templates/{template_id}')
def builder_template(template_id: str, response: Response,
                     _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return template_get(template_id)
    except KeyError:
        raise HTTPException(status_code=404, detail='Unknown strategy template') from None


_draft_writer = require_role('TRADING_OPS', 'RISK_APPROVER')


class SaveDraftIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_version: int = Field(ge=0, le=2147483646)
    workflow: Workflow


class PromoteDraftIn(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    code: str = Field(pattern=r'^[A-Z][A-Z0-9_]{1,59}$')
    reason: str = Field(min_length=5, max_length=500)


@router.get('/drafts')
def list_drafts(response: Response, _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        return {'items': strategy_drafts.drafts(db)}


@router.get('/drafts/{draft_id}/versions')
def list_draft_versions(draft_id: UUID, response: Response, _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        return {'items': strategy_drafts.versions(db, draft_id)}


@router.get('/drafts/{draft_id}/versions/{number}')
def get_draft_version(draft_id: UUID, response: Response, number: int = Path(ge=1, le=2147483647),
                      _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        return strategy_drafts.version(db, draft_id, number)


@router.put('/drafts/{draft_id}')
def save_draft(draft_id: UUID, payload: SaveDraftIn, response: Response,
               user: Principal = Depends(_draft_writer)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('write') as db:
        return strategy_drafts.save(db, draft_id, payload.expected_version, payload.workflow, user.username)


@router.post('/drafts/{draft_id}/versions/{number}/promote')
def promote_draft(draft_id: UUID, payload: PromoteDraftIn, response: Response,
                  number: int = Path(ge=1, le=2147483647), user: Principal = Depends(_draft_writer)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('write') as db:
        return strategy_drafts.promote(db, draft_id, number, payload.code, payload.reason, user.username)
