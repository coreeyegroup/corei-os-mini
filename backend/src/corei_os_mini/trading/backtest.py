"""Backtest (Stage 4 · Strategy intelligence): a strategy version's rules on stored history, point-in-time.

Why it exists: before a version is approved or deployed, the desk needs to see how its exact rules behaved on the
data COREI collected — with costs — using the same code the live runtime uses.
Purpose: load closed bars of the source (the broker's own timeframe, else built from M1) for a period, compute the
same features as the feature store, run the algorithm, and trade its target changes: an order on a bar's close is
filled at the NEXT bar's open (no look-ahead); buys pay the spread (bars are bid prices) and every fill a commission per lot. Returns
trades, an equity curve and metrics (net P&L, trades, win rate, profit factor, average trade, largest drawdown,
Sharpe and exposure), and stores the run.
Responsibilities: tr_backtests.
1.15.0 (S-4.1, S-4.2): fill models (recorded spread, latency in bars, slippage fixed or calibrated from our own fills,
volume participation cap); every run records the exact data (fingerprint), the release and the number of earlier tries,
with the probabilistic and deflated Sharpe ratios; runs compare side by side with a confidence interval.
Must never: read the clock for a decision, use a bar after the decision bar for the decision, or touch orders,
positions or risk (a backtest is a separate, simulated book).
Dependencies: intel.engine, trading.algorithms, trading.common. Consumers: trading_api.
Architectural position: Stage 4, beside the runtime.
Conventions: prices are converted to exact decimals with the instrument's precision; P&L is in the instrument's
quote currency; the Sharpe ratio is descriptive (per-bar returns, annualised by the timeframe's bars per year).
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .. import config_store as store
from ..intel import engine
from . import algorithms
from .common import D, ZERO, instrument, quantize


class BacktestIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    strategy_version_id: UUID | None = None   # or algorithm + parameters for a draft idea
    # 1.19.0 (S-4.6): run a strategy version on another timeframe (evidence for a deployment that overrides it).
    timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] | None = None
    algorithm: str | None = None
    parameters: dict | None = None
    account_id: UUID                           # the collected source: account + broker symbol
    broker_symbol: str = Field(min_length=1, max_length=64)
    range_from: datetime
    range_to: datetime
    quantity: Decimal = Field(Decimal(1), gt=0, max_digits=38, decimal_places=12)
    spread_ticks: int = Field(0, ge=0, le=100000, description='Spread in ticks paid on each buy (bars are bid prices); 0 = no spread cost')
    commission_per_lot: Decimal = Field(Decimal(0), ge=0, max_digits=20, decimal_places=6)
    # S-3.2: FLAT = commission per lot above; SCHEDULE = the cost engine (fee schedule in force on each fill's day,
    # Indian option charges, overnight swap with its triple day).
    cost_model: Literal['FLAT', 'SCHEDULE'] = 'FLAT'
    starting_capital: Decimal = Field(Decimal(100000), gt=0, max_digits=20, decimal_places=2)
    direction: Literal['AS_STRATEGY', 'BOTH', 'LONG_ONLY', 'SHORT_ONLY'] = 'AS_STRATEGY'
    # S-4.1 realism (1.15.0): the spread recorded on each bar, a delay in bars, slippage (fixed or from our own fills),
    # and a cap on an entry's share of the bar's volume.
    fill_model: Literal['NEXT_OPEN', 'RECORDED_SPREAD'] = 'NEXT_OPEN'
    latency_bars: int = Field(0, ge=0, le=50)
    slippage_model: Literal['NONE', 'BPS', 'TCA'] = 'NONE'
    slippage_bps: Decimal = Field(Decimal(0), ge=0, le=1000, max_digits=10, decimal_places=4)
    max_participation_pct: Decimal | None = Field(None, gt=0, le=100, max_digits=7, decimal_places=4)

    @model_validator(mode='after')
    def _what(self) -> 'BacktestIn':
        if not self.strategy_version_id and not (self.algorithm and self.parameters is not None):
            raise ValueError('give a strategy version, or an algorithm and its parameters')
        if self.range_to <= self.range_from:
            raise ValueError('the period must end after it starts')
        return self


MAX_BARS = 200_000
TCA_DAYS = 180


def tca_slippage_bps(db, instrument_id) -> Decimal:
    """S-4.1: the median slippage of our own broker fills on this instrument (last TCA_DAYS days), in basis points."""
    row = db.execute("""SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY abs(slippage) / NULLIF(price, 0) * 10000) AS bps, count(*) AS n
                         FROM oms_fills WHERE instrument_id=%s AND mode='BROKER' AND slippage IS NOT NULL AND at > now() - make_interval(days => %s)""",
                      (str(instrument_id), TCA_DAYS)).fetchone()
    if not row or not row['n'] or row['bps'] is None:
        raise HTTPException(422, f'No own fills on this instrument in the last {TCA_DAYS} days to calibrate slippage from (TCA): '
                                 'choose a fixed slippage in basis points, or trade it first (DEMO counts).')
    return Decimal(str(row['bps'])).quantize(Decimal('0.0001'))


def trials(db, account_id, symbol: str, tf: str, algo: str) -> tuple[int, list[float]]:
    """S-4.2: how many tries on this account, symbol, timeframe and algorithm already exist (backtests plus every
    combination of every optimisation), and their per-bar Sharpe ratios."""
    rows = db.execute("""SELECT metrics->>'sharpe_bar' AS s FROM tr_backtests WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s AND algorithm=%s""",
                      (str(account_id), symbol, tf, algo)).fetchall()
    combos = db.execute("""SELECT COALESCE(sum(jsonb_array_length(results)), 0) AS n FROM tr_optimisations
                           WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s AND algorithm=%s""", (str(account_id), symbol, tf, algo)).fetchone()['n']
    return len(rows) + int(combos), [float(r['s']) for r in rows if r['s'] is not None]


def release() -> str:
    from pathlib import Path
    try:
        return (Path(__file__).resolve().parents[4] / 'VERSION').read_text().strip()
    except OSError:
        return 'unknown'


def load_bars(db, account_id, symbol: str, tf: str, start: datetime, end: datetime) -> tuple[list[dict], str]:
    rows = db.execute('SELECT bar_time, open, high, low, close, ticks, volume, spread_avg FROM md_bars WHERE account_id=%s AND broker_symbol=%s '
                      'AND timeframe=%s AND complete AND bar_time BETWEEN %s AND %s ORDER BY bar_time LIMIT %s',
                      (str(account_id), symbol, tf, start, end, MAX_BARS)).fetchall()
    native = [dict(r) for r in rows]
    if tf == 'M1':
        return native, 'BROKER'
    m1 = [dict(r) for r in db.execute('SELECT bar_time, open, high, low, close, ticks, volume, spread_avg FROM md_bars WHERE account_id=%s AND '
                                      "broker_symbol=%s AND timeframe='M1' AND complete AND bar_time BETWEEN %s AND %s ORDER BY bar_time LIMIT %s",
                                      (str(account_id), symbol, start, end, MAX_BARS)).fetchall()]
    market = engine.market_of(db, account_id, symbol)
    bars, used = engine.choose(m1, native, tf, market, window=None)   # the same bar-source policy as the runtime
    return bars, {'BROKER': 'BROKER', 'M1': 'BUILT_FROM_M1', 'MIXED': 'BROKER_THEN_M1'}[used]


def simulate(bars: list[dict], walk: list[dict], ins: dict, qty: Decimal, spread_ticks: int, commission: Decimal, capital: Decimal,
             tf: str, *, spread_bps: Decimal = ZERO, fee_bps: Decimal = ZERO, slippage_bps: Decimal = ZERO,
             daily: bool = False, cash_limit: bool = False, fee_fn=None, hold_fn=None,
             fill_model: str = 'NEXT_OPEN', latency_bars: int = 0, max_participation_pct: Decimal | None = None,
             lot_step: Decimal | None = None) -> dict:
    """Trade the target changes: decided on bar i's close, filled at bar i+1+latency_bars's open (S-4.1).
    fill_model NEXT_OPEN pays spread_ticks; RECORDED_SPREAD pays the spread the collector recorded on the fill bar
    (spread_ticks where a bar has none). max_participation_pct caps an entry at that share of the fill bar's volume
    (in the units the source reports; exits are filled whole)."""
    if latency_bars:   # decisions reach the market latency_bars later: the walk is shifted, nothing is decided early
        walk = [{'target': 'FLAT', 'reason': 'latency', 'change': False}] * latency_bars + walk[:len(walk) - latency_bars]
    step_lot = lot_step or Decimal('0.01')
    tick = D(ins.get('tick_size')) or Decimal('0.00001')
    contract = D(ins.get('contract_size')) or Decimal(1)
    pos, entry, entry_time = ZERO, None, None
    cash, entry_fee = ZERO, ZERO
    trades, equity = [], []
    daily_equity = {}
    peak, max_dd = capital, ZERO
    rets, prev_eq = [], capital
    bars_in_market = unaffordable = partial = limited = fallback = 0
    current = 'FLAT'

    def px(i: int, side: int) -> Decimal:
        # Bars are bid prices (MT5 convention): a buy pays the spread (ask = bid + spread), a sell gets the bid.
        nonlocal fallback
        o = quantize(D(bars[i]['open']), tick)
        recorded = D(bars[i].get('spread_avg')) if fill_model == 'RECORDED_SPREAD' and bars[i].get('spread_avg') is not None else None
        if fill_model == 'RECORDED_SPREAD' and recorded is None:
            fallback += 1
        spread = (quantize(recorded, tick) if recorded is not None else tick * spread_ticks) + quantize(o * spread_bps / 10000, tick)
        slippage = quantize(o * slippage_bps / 10000, tick)
        return o + (spread + slippage if side > 0 else -slippage)

    def fee(price: Decimal, size: Decimal, when=None) -> Decimal:
        # fee_fn (cost model SCHEDULE, S-3.2): the cost engine's figure for this fill on its day; otherwise the flat model.
        if fee_fn is not None:
            return fee_fn(price, size, when)
        return (commission + abs(price) * contract * fee_bps / 10000) * abs(size)

    for i in range(len(bars) - 1):
        target = walk[i]['target']
        if target != current:
            current = target
            want = {'LONG': qty, 'SHORT': -qty, 'FLAT': ZERO}[target]
            j = i + 1
            if pos != 0:  # close
                exit_px = px(j, -1 if pos > 0 else 1)
                exit_net = (exit_px - entry) * pos * contract - fee(exit_px, pos, bars[j]['bar_time'])
                if hold_fn is not None:   # overnight swap / funding / borrowing over the holding period
                    exit_net += hold_fn(pos, entry, entry_time, bars[j]['bar_time'])
                cash += exit_net
                pnl = exit_net - entry_fee
                trades.append({'side': 'LONG' if pos > 0 else 'SHORT', 'entry_time': entry_time.isoformat(), 'entry': str(entry),
                               'exit_time': bars[j]['bar_time'].isoformat(), 'exit': str(exit_px), 'quantity': str(abs(pos)),
                               'pnl': str(pnl.quantize(Decimal('0.01'))), 'reason': walk[i]['reason']})
            pos = want
            if pos != 0 and max_participation_pct and bars[j].get('volume') is not None:
                cap = (D(bars[j]['volume']) * max_participation_pct / 100 / step_lot).to_integral_value(rounding='ROUND_FLOOR') * step_lot
                if cap <= 0:
                    pos, limited = ZERO, limited + 1
                elif cap < abs(pos):
                    pos, partial = (cap if pos > 0 else -cap), partial + 1
            if pos != 0:
                price = px(j, 1 if pos > 0 else -1)
                cost = fee(price, pos, bars[j]['bar_time'])
                if cash_limit and price * contract * abs(pos) + cost > capital + cash:
                    pos = ZERO
                    unaffordable += 1
                else:
                    entry, entry_time = price, bars[j]['bar_time']
                    entry_fee = cost
                    cash -= entry_fee
        mark = quantize(D(bars[i + 1]['close']), tick)
        eq = capital + cash + ((mark - entry) * pos * contract if pos != 0 else ZERO)
        if pos != 0:
            bars_in_market += 1
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100 if peak > 0 else ZERO)
        if prev_eq:
            rets.append(float(eq / prev_eq - 1))
        prev_eq = eq
        at = bars[i + 1]['bar_time']
        equity.append((at, eq))
        if daily:
            daily_equity[at.date().isoformat()] = str(eq.quantize(Decimal('0.01')))
    wins = [D(t['pnl']) for t in trades if D(t['pnl']) > 0]
    losses = [D(t['pnl']) for t in trades if D(t['pnl']) < 0]
    net = sum((D(t['pnl']) for t in trades), ZERO)
    mean = sum(rets) / len(rets) if rets else 0.0
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)) if len(rets) > 1 else 0.0
    per_year = engine.BARS_PER_YEAR.get(tf, 252)
    step = max(1, len(equity) // 400)
    return {**({'daily_equity': daily_equity} if daily else {}), 'metrics': {'bars': len(bars), 'trades': len(trades), 'net_pnl': str(net.quantize(Decimal('0.01'))),
                        'return_pct': str((net / capital * 100).quantize(Decimal('0.01'))),
                        'win_rate_pct': round(100 * len(wins) / len(trades), 1) if trades else None,
                        'profit_factor': round(float(sum(wins) / -sum(losses)), 2) if losses else None,
                        'avg_trade': str((net / len(trades)).quantize(Decimal('0.01'))) if trades else None,
                        'max_drawdown_pct': str(max_dd.quantize(Decimal('0.01'))),
                        'sharpe': round(mean / sd * math.sqrt(per_year), 2) if sd else None,
                        'exposure_pct': round(100 * bars_in_market / max(1, len(bars) - 1), 1),
                        'open_position_at_end': str(pos), 'unaffordable_entries': unaffordable,
                        'fill_model': fill_model, 'latency_bars': latency_bars, 'partial_entries': partial, 'volume_limited_entries': limited,
                        **({'spread_fallback_bars': fallback} if fill_model == 'RECORDED_SPREAD' else {}),
                        'currency': ins.get('quote_currency') or ''},
            'returns': rets, 'trades': trades[-1000:], 'equity': [{'t': t.isoformat(), 'equity': str(e.quantize(Decimal('0.01')))} for t, e in equity[::step]]}


def run(actor: str, data: BacktestIn) -> dict:
    with store.transaction('read') as db:
        algo, params = data.algorithm, data.parameters
        if data.strategy_version_id:
            v = db.execute('SELECT algorithm, parameters FROM cfg_strategy_versions WHERE id=%s', (data.strategy_version_id,)).fetchone()
            if not v:
                raise HTTPException(404, 'Strategy version not found.')
            algo, params = v['algorithm'], dict(v['parameters'])
            if data.timeframe:
                params['timeframe'] = data.timeframe
        if algo not in algorithms.ALGORITHMS:
            raise HTTPException(422, f'Unknown algorithm {algo}.')
        if algo == 'GRAPH' and not params.get('definition'):
            params = algorithms.resolve_graph(db, params)
        try:
            params = algorithms.ALGORITHMS[algo]['model'].model_validate(params).model_dump(mode='json')
        except Exception as exc:  # noqa: BLE001 - pydantic
            raise HTTPException(422, f'Parameters: {exc}') from None
        if data.direction != 'AS_STRATEGY':
            params['direction'] = data.direction
        tf = params['timeframe']
        plan = db.execute('SELECT instrument_id FROM md_collection_plans WHERE account_id=%s AND broker_symbol=%s ORDER BY created_at LIMIT 1',
                          (str(data.account_id), data.broker_symbol)).fetchone()
        ins = instrument(db, plan['instrument_id']) if plan and plan['instrument_id'] else {}
        bars, source = load_bars(db, data.account_id, data.broker_symbol, tf, data.range_from, data.range_to)
        market = engine.market_of(db, data.account_id, data.broker_symbol)
        slippage = data.slippage_bps if data.slippage_model == 'BPS' else ZERO
        if data.slippage_model == 'TCA':
            if not ins.get('id'):
                raise HTTPException(422, 'TCA slippage needs a COREI instrument linked to this symbol (no own fills can be matched).')
            slippage = tca_slippage_bps(db, ins['id'])
        before, sharpes = trials(db, data.account_id, data.broker_symbol, tf, algo)
    realism = dict(slippage_bps=slippage, fill_model=data.fill_model, latency_bars=data.latency_bars,
                   max_participation_pct=data.max_participation_pct, lot_step=D(ins.get('quantity_step')) or None)
    need = algorithms.warmup(algo, params) + 3
    if len(bars) < need:
        raise HTTPException(422, f'Only {len(bars)} closed {tf} bars of {data.broker_symbol} in that period; at least {need} are needed. '
                                 'Collect or backfill more history (Market data › Backfill, or Market intelligence › Get history).')
    custom = [d for d in engine.custom_definitions() if tf in (d.get('timeframes') or engine.TIMEFRAMES)]
    rows = engine.features(bars, tf, custom, market)
    from ..studio import context   # 1.32.0 (SI-18): the same context features as the runtime
    with store.transaction('read') as cdb:
        rows = context.enrich(cdb, data.account_id, data.broker_symbol, bars, rows, tf, market)
    walk = algorithms.run(algo, params, bars, rows)
    if data.cost_model == 'SCHEDULE' and ins.get('id'):
        from . import costs
        with store.transaction('read') as cdb:
            result = simulate(bars, walk, ins, data.quantity, data.spread_ticks, data.commission_per_lot, data.starting_capital, tf,
                              fee_fn=lambda price, size, when: costs.fill_cost(cdb, data.account_id, ins['id'], 'BUY' if size > 0 else 'SELL', abs(size), price,
                                                                               when.date())['total'],
                              hold_fn=lambda size, entry, start, end: costs.holding_cost(
                                  costs.schedule_for(cdb, data.account_id, ins['id'], start.date()), 'BUY' if size > 0 else 'SELL', abs(size), start, end,
                                  abs(size) * entry * (D(ins.get('contract_size')) or Decimal(1))), **realism)
        result['metrics']['cost_model'] = 'SCHEDULE'
    else:
        result = simulate(bars, walk, ins, data.quantity, data.spread_ticks, data.commission_per_lot, data.starting_capital, tf, **realism)
        result['metrics']['cost_model'] = 'FLAT'
    # S-4.2 registry: the exact data, the release, how many tries preceded this one, and how much the Sharpe can be trusted.
    from . import overfit
    returns = result.pop('returns')
    n_trials = before + 1
    var = None
    if len(sharpes) >= 2:
        mean_s = sum(sharpes) / len(sharpes)
        var = sum((x - mean_s) ** 2 for x in sharpes) / (len(sharpes) - 1)
    result['metrics']['slippage_model'] = data.slippage_model
    result['metrics']['slippage_bps'] = str(slippage)
    result['metrics']['sharpe_bar'] = overfit.sharpe(returns)
    result['metrics']['overfit'] = overfit.deflated_sharpe(returns, n_trials, var)
    registry = {'data_hash': overfit.fingerprint(bars), 'release': release(), 'trials': n_trials}
    result['metrics']['bars_source'] = source
    if not ins:
        result['metrics']['note'] = 'No COREI instrument is linked to this symbol: contract size 1 and tick 0.00001 were assumed.'
    run_id = uuid4()
    settings = data.model_dump(mode='json', exclude={'strategy_version_id', 'algorithm', 'parameters', 'account_id', 'broker_symbol', 'range_from', 'range_to'})
    with store.transaction('write') as db:
        db.execute('INSERT INTO tr_backtests(id, strategy_version_id, algorithm, parameters, account_id, broker_symbol, instrument_id, timeframe, range_from, range_to, '
                   'settings, metrics, trades, equity, created_by, data_hash, release) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                   (run_id, str(data.strategy_version_id) if data.strategy_version_id else None, algo, json.dumps(params), str(data.account_id), data.broker_symbol,
                    ins.get('id'), tf, data.range_from, data.range_to, json.dumps(settings), json.dumps(result['metrics']), json.dumps(result['trades']),
                    json.dumps(result['equity']), actor, registry['data_hash'], registry['release']))
    return {'id': str(run_id), 'algorithm': algo, 'parameters': params, 'timeframe': tf, 'registry': registry, **result}


def listing(db, limit: int = 100, strategy_version_id=None) -> list[dict]:
    rows = db.execute("""SELECT b.id, b.algorithm, b.parameters, b.broker_symbol, b.timeframe, b.range_from, b.range_to, b.metrics, b.created_by, b.created_at,
                                s.code AS strategy_code, v.number AS version_number, a.code AS account_code
                         FROM tr_backtests b LEFT JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id LEFT JOIN cfg_strategies s ON s.id=v.strategy_id
                         JOIN cfg_accounts a ON a.id=b.account_id
                         WHERE (%s::uuid IS NULL OR b.strategy_version_id=%s::uuid)
                         ORDER BY b.created_at DESC, b.id DESC LIMIT %s""", (strategy_version_id, strategy_version_id, limit)).fetchall()
    return [store.clean(r) for r in rows]


def compare(db, ids: list[UUID]) -> list[dict]:
    """S-4.2: runs side by side — settings, metrics, overfitting measures, data fingerprint and a 95 % interval of the
    mean trade (a wide interval means the result could easily be luck)."""
    from . import overfit
    out = []
    for run_id in ids:
        r = detail(db, run_id)
        pnl = [D(t['pnl']) for t in (r.get('trades') or [])]
        out.append({'id': str(r['id']), 'algorithm': r['algorithm'], 'parameters': r['parameters'], 'broker_symbol': r['broker_symbol'],
                    'timeframe': r['timeframe'], 'range_from': r['range_from'], 'range_to': r['range_to'], 'settings': r['settings'],
                    'metrics': r['metrics'], 'data_hash': r.get('data_hash'), 'release': r.get('release'), 'trade_ci': overfit.mean_ci(pnl)})
    return out


def _flat(prefix: str, value, out: dict) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flat(f'{prefix}.{k}' if prefix else str(k), v, out)
    else:
        out[prefix] = value


INPUT_KEYS = ('strategy_version_id', 'algorithm', 'broker_symbol', 'account_id', 'instrument_id', 'timeframe', 'range_from', 'range_to',
              'data_hash', 'release')


def differences(items: list[dict], raw: list[dict]) -> dict:
    """1.26.0 (CR-32): every input that differs between the compared runs, and what that means for the result.
    Inputs = the identity of the run (version, symbol, source account, timeframe, dates), its parameters, its settings
    (capital, quantity, spread, costs, realism) and the data fingerprint and release it ran on."""
    flat = []
    for r in raw:
        f: dict = {k: (str(r.get(k)) if r.get(k) is not None else None) for k in INPUT_KEYS}
        _flat('parameters', r.get('parameters') or {}, f)
        _flat('settings', r.get('settings') or {}, f)
        flat.append(f)
    keys = sorted(set().union(*[f.keys() for f in flat])) if flat else []
    diff = [{'input': k, 'values': [None if f.get(k) is None else str(f.get(k)) for f in flat]}
            for k in keys if len({repr(f.get(k)) for f in flat}) > 1]
    metrics = [(i.get('metrics') or {}) for i in items]
    same_result = len({(m.get('trades'), m.get('net_pnl')) for m in metrics}) <= 1
    names = {d['input'] for d in diff}
    if len(raw) < 2:
        verdict = 'Choose two or more runs to compare.'
    elif not diff:
        verdict = ('Identical inputs, identical results: reproducible.' if same_result else
                   'Identical inputs but different results: a determinism defect — report both run IDs.')
    elif names <= {'data_hash'}:
        verdict = 'Same settings, different price data: bars were added, backfilled or revised between the runs.'
    elif names <= {'release'}:
        verdict = 'Same settings and data, different COREI release: a calculation changed between releases (see CHANGELOG).'
    else:
        verdict = f'{len(diff)} input(s) differ; the results are not directly comparable until only the input under test differs.'
    return {'inputs': diff, 'verdict': verdict}


def detail(db, run_id: UUID) -> dict:
    r = db.execute('SELECT * FROM tr_backtests WHERE id=%s', (run_id,)).fetchone()
    if not r:
        raise HTTPException(404, 'Backtest not found.')
    return store.clean(r)
