"""Closed-bar suitability scans, workflow research and versioned strategy drafts.

Saving and handing off a draft use the existing operator roles. A handoff creates
a calculation graph draft for review through the governed lifecycle.
0.74.0: a scan reads bars like the runtime (engine.choose and the exchange calendar: a shortened session bar counts at
the session close; a closed market is not stale), and a desk Test run evaluates the desk's exact pairs (ScanPair: its
version in any state and its data source) instead of the latest approved version on the freshest feed.
Must never: place orders, approve or activate anything; scans and drafts only.
"""
from __future__ import annotations

import hashlib
import json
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
from .md import markets
from .trading import algorithms, runtime, signal_library, signals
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
    # 1.26.0 (CR-17): which version of each strategy is scanned. APPROVED (default, as before) = the latest approved;
    # LATEST = the newest version in any state (research on a draft); versions = exact versions by ID, which win over
    # the mode for their strategy. A scan never activates or approves anything.
    version_mode: Literal['APPROVED', 'LATEST'] = 'APPROVED'
    strategy_version_ids: list[UUID] | None = Field(None, min_length=1, max_length=500)

    @model_validator(mode='after')
    def validate_scope(self):
        if self.instrument_symbol and self.instrument_symbols:
            raise ValueError('Provide instrument_symbol or instrument_symbols.')
        if self.strategy_code and (self.strategy_codes or self.instrument_symbol or self.instrument_symbols):
            raise ValueError('Provide strategy_code by itself for a single strategy scan.')
        if not (self.instrument_symbol or self.instrument_symbols or self.strategy_code or self.strategy_codes or self.pairs):
            raise ValueError('Select instruments or strategies to scan.')
        if self.pairs:
            identities = {(pair.instrument_symbol, pair.strategy_code) for pair in self.pairs}
            if len(identities) != len(self.pairs):
                raise ValueError('Choose one version and source for each exact instrument and strategy pair.')
            symbols = [self.instrument_symbol] if self.instrument_symbol else self.instrument_symbols
            codes = [self.strategy_code] if self.strategy_code else self.strategy_codes
            if symbols and set(symbols) != {pair.instrument_symbol for pair in self.pairs}:
                raise ValueError('Selected instruments must match the pinned pairs.')
            if codes and set(codes) != {pair.strategy_code for pair in self.pairs}:
                raise ValueError('Selected strategies must match the pinned pairs.')
        return self


def _fresh(bar_time: datetime, timeframe: str, market: str | None, now: datetime, holidays=frozenset()) -> str | None:
    """None when the latest bar may be used as of `now` (0.74.0: the exchange calendar, as the runtime: a shortened session
    bar counts once the session closes, and a closed market keeps its last bar); else the reason it may not."""
    if engine.bar_end(bar_time, timeframe, market) > now:
        return 'Latest bar has not closed yet'
    state, ended = engine.freshness(bar_time, timeframe, market, now, holidays)
    if state in ('FRESH', 'CLOSED'):
        return None
    return f'Latest closed bar is outside the scan freshness window ({state.lower()}: it ended {ended:%Y-%m-%d %H:%M} UTC)'


def _plan_signal(strategy: dict, instrument: dict, bars: list[dict], features: list[dict],
                 payload: SignalScanIn, now: datetime, market: str | None = None, *, check_freshness=True) -> dict:
    """Price a qualifying entry at its trigger close using the runtime's protective levels."""
    timeframe = strategy['parameters']['timeframe']
    base = {'bar_time': bars[-1]['bar_time'], 'reference_close': str(bars[-1]['close'])}
    stale = check_freshness and _fresh(bars[-1]['bar_time'], timeframe, market, now)
    if stale:
        return {**base, 'status': 'WAIT', 'reason': stale, 'blocked': 'FRESHNESS'}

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
        return {**base, 'status': 'WAIT', 'reason': 'A positive closed-bar price and ATR14 are required for protective levels', 'blocked': 'CONTRACT'}
    entry = quantize(close, tick)
    direction = Decimal(1) if side == 'BUY' else Decimal(-1)
    stop, _ = signals.protective_levels({'protect': {'stop_atr': payload.stop_atr}}, decision['target'],
                                       direction, Decimal(0), {'ask': entry, 'bid': entry}, atr)
    if stop is not None:
        stop = quantize(stop, tick)
    if not stop or min(entry, stop) <= 0 or (entry - stop) * direction <= 0:
        return {**base, 'status': 'WAIT', 'reason': 'Stop loss does not fit the instrument tick size or price range', 'blocked': 'CONTRACT'}
    risk_distance = abs(entry - stop)
    take = quantize(entry + direction * risk_distance * payload.reward_risk, tick)
    if take <= 0 or (take - entry) * direction <= 0:
        return {**base, 'status': 'WAIT', 'reason': 'Take profit does not fit the instrument tick size or price range', 'blocked': 'CONTRACT'}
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
            SELECT i.id, i.symbol, i.name, i.asset_class, i.aliases, i.tick_size, i.contract_size, i.quote_currency,
                   sources.mapped > 0 AS has_source, sources.active > 0 AS has_active_source,
                   sources.usable > 0 AS has_usable_key
            FROM cfg_instruments i CROSS JOIN LATERAL (
                SELECT count(*) AS mapped,
                       count(*) FILTER (WHERE a.status='ACTIVE' AND c.status='ACTIVE') AS active,
                       count(*) FILTER (WHERE a.status='ACTIVE' AND c.status='ACTIVE'
                           AND h.state IS DISTINCT FROM 'INVALID_SYMBOL') AS usable
                FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
                JOIN cfg_connections c ON c.id=a.connection_id LEFT JOIN md_plan_health h ON h.plan_id=p.id
                WHERE p.instrument_id=i.id AND p.status<>'ARCHIVED'
            ) sources WHERE i.status='ACTIVE' ORDER BY i.symbol
        """).fetchall()
        strategies = db.execute("""
            SELECT s.code, s.name,
                   (SELECT count(*) FROM cfg_strategy_versions v WHERE v.strategy_id=s.id AND v.state='APPROVED') AS approved_versions
            FROM cfg_strategies s WHERE s.status='ACTIVE' ORDER BY s.code
        """).fetchall()
        # 0.74.0: the broker universe beside the registered one — a scan reads registered instruments only, so say how
        # many symbols each source offers and how many are registered and collected (counts, never auto-registration).
        catalogues = db.execute("""
            SELECT a.id AS account_id, a.code AS account_code, count(c.*) AS catalogue, max(c.refreshed_at) AS refreshed_at,
                   (SELECT count(DISTINCT p.instrument_id) FROM md_collection_plans p WHERE p.account_id=a.id AND p.status<>'ARCHIVED') AS collected
            FROM md_symbol_catalog c JOIN cfg_accounts a ON a.id=c.account_id GROUP BY a.id, a.code ORDER BY a.code
        """).fetchall()
    library = signal_library.catalogue()
    return {'instruments': instruments, 'strategies': [{**s, 'approved': s['approved_versions'] > 0} for s in strategies],
            'catalogues': catalogues,
            'counts': {'registered': len(instruments), 'with_source': sum(1 for i in instruments if i['has_source']),
                       'with_active_source': sum(1 for i in instruments if i['has_active_source']),
                       'with_usable_key': sum(1 for i in instruments if i['has_usable_key']),
                       'strategies': len(strategies), 'approved': sum(1 for s in strategies if s['approved_versions']),
                       'approved_versions': sum(s['approved_versions'] for s in strategies),
                       'library': len(library),
                       'eligible_formulas': sum(item['role'] == 'SIGNAL' and item['status'] == 'READY' for item in library)}}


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
        SELECT id, symbol, tick_size, contract_size, quote_currency, market, asset_class, version FROM cfg_instruments
        WHERE status='ACTIVE' AND (%s::text[] IS NULL OR symbol=ANY(%s::text[])) ORDER BY symbol
    """, (symbols, symbols)).fetchall()
    pinned = [str(v) for v in (getattr(payload, 'strategy_version_ids', None) or [])]
    latest = getattr(payload, 'version_mode', 'APPROVED') == 'LATEST'
    strategies = db.execute("""
        WITH chosen AS (SELECT %s::text[] AS codes, %s::uuid[] AS pinned, %s::boolean AS latest)
        SELECT s.code, s.applies_to, v.id AS strategy_version_id, v.number, v.algorithm, v.parameters, v.state AS version_state
        FROM cfg_strategies s CROSS JOIN chosen c LEFT JOIN LATERAL (
            SELECT id, number, algorithm, parameters, state FROM cfg_strategy_versions
            WHERE strategy_id=s.id AND (id = ANY(c.pinned)
                   OR (NOT EXISTS (SELECT 1 FROM cfg_strategy_versions p WHERE p.strategy_id=s.id AND p.id = ANY(c.pinned))
                       AND (state='APPROVED' OR (c.latest AND state <> 'RETIRED'))))
            ORDER BY (id = ANY(c.pinned)) DESC, number DESC LIMIT 1
        ) v ON true WHERE s.status='ACTIVE' AND (c.codes IS NULL OR s.code=ANY(c.codes))
        ORDER BY s.code
    """, (codes, pinned, latest)).fetchall()
    if pinned and set(pinned) - {str(s['strategy_version_id']) for s in strategies if s['strategy_version_id']}:
        raise HTTPException(404, 'A chosen strategy version was not found among the selected active strategies.')

    if symbols and set(symbols) - {i['symbol'] for i in instruments}:
        raise HTTPException(404, 'One or more selected instruments are no longer active or could not be found.')
    if codes and set(codes) - {s['code'] for s in strategies}:
        raise HTTPException(404, 'One or more selected strategies are no longer active or could not be found.')
    return instruments, strategies


def scan_digest(value) -> str:
    return hashlib.sha256(json.dumps(value, default=str, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _fingerprint(bars: list[dict]) -> str:
    return scan_digest(bars)[:16]


def _pinned_scope(db, payload):
    """The exact versions named by the pairs (any state: a desk may test a pinned or Observe-shadow draft)."""
    symbols = sorted({p.instrument_symbol for p in payload.pairs})
    ids = sorted({str(p.strategy_version_id) for p in payload.pairs})
    instruments = db.execute("""SELECT id, symbol, tick_size, contract_size, quote_currency, market, asset_class, version FROM cfg_instruments
                                WHERE status='ACTIVE' AND symbol=ANY(%s::text[]) ORDER BY symbol""", (symbols,)).fetchall()
    strategies = db.execute("""SELECT s.code, s.applies_to, v.id AS strategy_version_id, v.number, v.algorithm, v.parameters, v.state AS version_state
                               FROM cfg_strategy_versions v JOIN cfg_strategies s ON s.id=v.strategy_id
                               WHERE v.id=ANY(%s::uuid[]) ORDER BY s.code""", (ids,)).fetchall()
    if set(symbols) - {i['symbol'] for i in instruments}:
        raise HTTPException(404, 'One or more selected instruments are no longer active or could not be found.')
    if set(ids) - {str(s['strategy_version_id']) for s in strategies}:
        raise HTTPException(404, 'One or more selected strategy versions could not be found.')
    codes_by_version = {str(row['strategy_version_id']): row['code'] for row in strategies}
    if any(codes_by_version[str(pair.strategy_version_id)] != pair.strategy_code for pair in payload.pairs):
        raise HTTPException(422, 'A pinned strategy version does not belong to the requested strategy.')
    if len({s['code'] for s in strategies}) != len(strategies):
        raise HTTPException(422, 'A test names one version per strategy.')
    return instruments, strategies


def scan_context(db, now):
    custom = db.execute("""
        SELECT key, kind, params, timeframes, version FROM intel_indicators WHERE enabled ORDER BY key
    """).fetchall()
    days = defaultdict(list)
    for row in db.execute("""
        SELECT DISTINCT currency,
            (at AT TIME ZONE CASE WHEN currency IN ('INR', 'NSE', 'BSE', 'MCX')
                THEN 'Asia/Kolkata' ELSE 'UTC' END)::date AS day
        FROM intel_events WHERE impact='HOLIDAY' AND at BETWEEN %s - interval '11 days' AND %s
        ORDER BY currency, day
    """, (now, now)).fetchall():
        days[row['currency']].append(row['day'])
    return {'custom_indicators': custom, 'holidays': dict(days)}


def _scan_inputs(db, instruments, strategies, payload, now, context, *, source_account_ids=None):
    """Resolve pair eligibility and copy the selected closed series once per input revision."""
    out, series = [], {}
    pinned = {(p.instrument_symbol, p.strategy_code): p for p in (payload.pairs or [])}
    sources = defaultdict(list)
    for row in db.execute("""
        SELECT p.instrument_id, p.id AS plan_id, p.version AS plan_version, p.status AS plan_status,
               p.account_id, a.code AS account_code, a.version AS account_version, a.status AS account_status,
               a.connection_id, c.platform, c.version AS connection_version, c.status AS connection_status,
               p.broker_symbol, p.feed_role, h.state AS health, i.market, i.asset_class
        FROM md_collection_plans p
        JOIN cfg_accounts a ON a.id=p.account_id
        JOIN cfg_connections c ON c.id=a.connection_id
        JOIN cfg_instruments i ON i.id=p.instrument_id
        LEFT JOIN md_plan_health h ON h.plan_id=p.id
        WHERE p.instrument_id=ANY(%s::uuid[]) AND p.status<>'ARCHIVED'
            AND (%s::uuid[] IS NULL OR p.account_id=ANY(%s::uuid[]))
        ORDER BY CASE p.status WHEN 'ACTIVE' THEN 0 ELSE 1 END,
                 CASE p.feed_role WHEN 'PRIMARY' THEN 0 WHEN 'BACKUP' THEN 1 ELSE 2 END, p.created_at, p.id
    """, ([i['id'] for i in instruments], source_account_ids, source_account_ids)).fetchall():
        sources[str(row['instrument_id'])].append(row)

    @cache
    def load(account_id, symbol, timeframe, limit):
        rows = engine._load(db, account_id, symbol, timeframe, limit, cutoff=now)
        return rows, scan_digest(rows)

    @cache
    def closed_bars(account_id, symbol, timeframe, window, market):
        m1, m1_revision = load(account_id, symbol, 'M1', engine.M1_LIMIT)
        native, native_revision = load(account_id, symbol, timeframe, window) if timeframe != 'M1' else ([], None)
        bars, used = engine.choose(m1, native, timeframe, market, None)
        bars = [b for b in bars if engine.bar_end(b['bar_time'], timeframe, market) <= now][-window:]
        return {
            'bars': bars, 'market': market, 'series': {'BROKER': 'NATIVE', 'M1': 'RESAMPLED_M1'}.get(used, used),
            'bar_revision': scan_digest(bars), 'm1_revision': m1_revision, 'native_revision': native_revision,
        }

    for instrument in instruments:
        for strategy in strategies:
            pair = pinned.get((instrument['symbol'], strategy['code']))
            if pinned and not pair:
                continue
            tf = (strategy['parameters'] or {}).get('timeframe')
            base = {'instrument_symbol': instrument['symbol'], 'strategy_code': strategy['code'],
                    'version': strategy['number'], 'timeframe': tf, 'strategy_version_id': strategy.get('strategy_version_id'),
                    'selection': 'PINNED' if pair else 'AUTOMATIC'}
            if strategy.get('version_state') and strategy['version_state'] != 'APPROVED':
                base['version_state'] = strategy['version_state']
            try:
                if strategy.get('applies_to') and instrument['symbol'] not in strategy['applies_to']:
                    result = {'status': 'WAIT', 'blocked': 'APPLICABILITY',
                              'reason': f"Not applicable: {strategy['code']} runs only on {', '.join(strategy['applies_to'][:6])}"}
                elif strategy['number'] is None:
                    result = {'status': 'WAIT', 'reason': 'Strategy has no approved version', 'blocked': 'VERSION'}
                elif not all(D(instrument[key]) > 0 for key in ('tick_size', 'contract_size')):
                    result = {'status': 'WAIT', 'reason': 'Set a positive tick and contract size for the canonical instrument',
                              'blocked': 'CONTRACT'}
                else:
                    pool = sources[str(instrument['id'])]
                    if pair:
                        pool = [s for s in pool if str(s['account_id']) == str(pair.account_id)
                                and s['broker_symbol'] == pair.broker_symbol]
                    active = [s for s in pool if s['account_status'] == s['connection_status'] == 'ACTIVE']
                    usable = [s for s in active if s['health'] != 'INVALID_SYMBOL']
                    needed = max(15, algorithms.warmup(strategy['algorithm'], strategy['parameters']) + 2)
                    window = max(engine.WINDOW, needed + payload.entry_lookback - 1)
                    candidates = []
                    for source in usable:
                        mk = markets.market_for(source['market'], source['broker_symbol'], source['platform'], source['asset_class'])
                        read = closed_bars(source['account_id'], source['broker_symbol'], tf, window, mk)
                        candidates.append((read, source))
                    available = [(read, src) for read, src in candidates if len(read['bars']) >= needed]
                    if not available:
                        count = max((len(read['bars']) for read, _ in candidates), default=0)
                        if candidates:
                            blocked, reason = 'HISTORY', f'Insufficient closed bars: {count} of {needed} required'
                        elif active:
                            blocked, reason = 'CANONICAL_KEY', 'No usable broker key. Correct the invalid symbol in Collection plans.'
                        elif pool:
                            blocked, reason = 'ACCOUNT', 'The mapped source account or connection is inactive.'
                        else:
                            blocked = 'MAPPING'
                            reason = (f'The selected source {pair.broker_symbol} has no collection plan' if pair
                                      else 'No mapped market-data source')
                        result = {'status': 'WAIT', 'reason': reason, 'blocked': blocked,
                                  'available_bars': count, 'required_bars': needed,
                                  'candidate_sources': [str(src['plan_id']) for src in pool]}
                    else:
                        read, source = max(available, key=lambda candidate: candidate[0]['bars'][-1]['bar_time'])
                        bars, mk = read['bars'], read['market']
                        exchange = markets.MARKETS.get(mk or '')
                        holidays = (set(context['holidays'].get(exchange.currency, ()))
                                    | set(context['holidays'].get(mk.split('_')[0], ()))) if exchange else set()
                        end = engine.bar_end(bars[-1]['bar_time'], tf, mk)
                        stale = _fresh(bars[-1]['bar_time'], tf, mk, now, holidays)
                        result = {'status': 'READY'} if not stale else {'status': 'WAIT', 'reason': stale, 'blocked': 'FRESHNESS'}
                        revision = scan_digest({
                            'identity': [source['account_id'], source['broker_symbol'], tf, window],
                            'input_revisions': [read['bar_revision'], read['m1_revision'], read['native_revision']],
                            'market': mk, 'series': read['series'],
                        })
                        series.setdefault(revision, read)
                        result.update(account_id=source['account_id'], account_code=source['account_code'],
                                      broker_symbol=source['broker_symbol'], bar_time=bars[-1]['bar_time'],
                                      series=read['series'], available_bars=len(bars), required_bars=needed,
                                      input_fingerprint=read['bar_revision'][:16], source_revision=revision,
                                      source_plan_id=source['plan_id'], source_plan_version=source['plan_version'],
                                      account_version=source['account_version'], connection_version=source['connection_version'],
                                      market=mk, bar_closed_at=end, calendar_holidays=sorted(holidays))
            except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
                result = {'status': 'ERROR', 'reason': f'Cannot evaluate: {type(exc).__name__}'}
            out.append({**base, **result})
        closed_bars.cache_clear()
        load.cache_clear()
    return {'pairs': out, 'series': series}


def score_scan_inputs(instrument, strategies, payload, now, snapshot, context):
    strategies = {row['code']: row for row in strategies}

    @cache
    def features_for(revision, tf):
        read = snapshot['series'][revision]
        bars = [{**b, 'bar_time': datetime.fromisoformat(b['bar_time'])} if isinstance(b['bar_time'], str) else b
                for b in read['bars']]
        definitions = [d for d in context['custom_indicators'] if tf in (d['timeframes'] or engine.TIMEFRAMES)]
        return bars, engine.features(bars, tf, definitions, read['market'])

    rows = []
    for pair in snapshot['pairs']:
        strategy = strategies.get(pair['strategy_code'])
        if strategy is None:
            continue
        result = pair.copy()
        if pair['status'] == 'READY':
            try:
                bars, features = features_for(pair['source_revision'], pair['timeframe'])
                result.update(_plan_signal(strategy, instrument, bars, features, payload, now, check_freshness=False))
            except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
                result.update(status='ERROR', reason=f'Cannot evaluate: {type(exc).__name__}')
        result['disposition'] = {'WAIT': 'BLOCKED' if result.get('blocked') else 'NO_TRIGGER'}.get(
            result['status'], result['status'])
        rows.append(result)
    return rows


def evaluate_scan_pairs(db, instruments, strategies, payload, now, *, readiness=False):
    context = scan_context(db, now)
    rows = []
    for instrument in instruments:
        snapshot = _scan_inputs(db, [instrument], strategies, payload, now, context)
        rows.extend(snapshot['pairs'] if readiness else score_scan_inputs(instrument, strategies, payload, now, snapshot, context))
    return rows


@router.post('/scan-readiness')
def scan_readiness(payload: SignalScanIn, response: Response, _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        instruments, strategies = resolve_scan_scope(db, payload)
        pairs = evaluate_scan_pairs(db, instruments, strategies, payload, now, readiness=True)
    groups = {}
    outcomes = defaultdict(int)
    strategy_checks = {}
    for pair in pairs:
        outcomes[pair['status'] if pair['status'] != 'WAIT' else pair['blocked']] += 1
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
    return {'requested': len(pairs), 'ready': outcomes['READY'], 'outcomes': dict(outcomes),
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
