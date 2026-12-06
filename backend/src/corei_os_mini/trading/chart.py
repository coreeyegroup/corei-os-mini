"""Workspace chart data (0.70.0): one instrument's bars, its studies and every trading event on it, for the MT5-style chart.

Why it exists: an operator must see, on one chart, what a strategy saw and did: the bars it decided on, the indicator
lines and scores of the same formulas, its signals, its decisions, the orders and fills that followed and the position
that is open now. Drawn from other code, a chart could show a line the strategy never saw.
Purpose: data(db, ...) returns
  bars      the closed bars of the account's symbol through backtest.load_bars (the runtime's own bar-source policy),
            ending at the newest stored bar (market time, never the machine clock), plus the forming bar if one is stored;
  studies   per requested formula, signal_library.compute on those closed bars: the score (−100…+100) and every line the
            formula uses (EMA fast/slow, bands, RSI, MACD…), each tagged for the price pane or its own pane;
  events    signals, decisions, orders, fills and open positions of the instrument (all accounts, or only this one),
            optionally only for chosen deployments, with the strategy code that made them;
  quote     the latest bid/ask of the symbol.
Responsibilities: read only. Must never: write anything, place or change an order, compute a study on the forming bar
(strategies decide on closed bars only), or present indicator floats as money: lines are display analytics, every
price, quantity and P&L in events stays an exact decimal string.
Dependencies: trading.backtest (load_bars), trading.signal_library (LIBRARY, compute; linked symbols for pair formulas), md_* and trading tables.
Consumers: trading_api GET /api/trading/chart/data, the My workspaces chart (ui/src/WorkspaceChart.tsx).
Architectural position: read model across Stage 1 (market data), Stage 3 (signals) and Stages 4-8 (strategies to portfolio).
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException

from . import backtest, signal_library

TF_MIN = {'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30, 'H1': 60, 'H4': 240, 'D1': 1440}
# Lines drawn on the price pane (they are prices); every other line gets its own pane.
PRICE_LINES = {'ema_fast', 'ema_slow', 'sma_fast', 'sma_slow', 'middle', 'upper', 'lower', 'channel_high', 'channel_low', 'vwap'}
SKIP_LINES = {'close', 'close_n_ago'}   # the price itself, already on the chart
MAX_STUDIES = 12
MAX_EVENTS = 2000
MAX_OVERLAYS = 20


def _s(v) -> str | None:
    return None if v is None else str(v)


def _instrument(db, account_id: UUID, symbol: str) -> str | None:
    """The COREI instrument of an account's broker symbol: its collection plan, else the connection's mapping."""
    r = db.execute("""SELECT instrument_id FROM md_collection_plans WHERE account_id=%s AND broker_symbol=%s AND instrument_id IS NOT NULL
                      ORDER BY (status <> 'ARCHIVED') DESC LIMIT 1""", (str(account_id), symbol)).fetchone()
    if r:
        return str(r['instrument_id'])
    r = db.execute("""SELECT m.instrument_id FROM cfg_symbol_mappings m JOIN cfg_accounts a ON a.connection_id=m.connection_id
                      WHERE a.id=%s AND m.broker_symbol=%s AND m.status='ACTIVE' LIMIT 1""", (str(account_id), symbol)).fetchone()
    return str(r['instrument_id']) if r else None


def _bars(db, account_id: UUID, symbol: str, tf: str, count: int) -> tuple[list[dict], str, dict | None]:
    row = db.execute('SELECT max(bar_time) AS t FROM md_bars WHERE account_id=%s AND broker_symbol=%s', (str(account_id), symbol)).fetchone()
    if not row or not row['t']:
        raise HTTPException(409, f'There are no stored bars for {symbol} on this account yet.')
    end = row['t'] + timedelta(minutes=1)
    # Three times the span covers nights, weekends and holidays; the newest `count` closed bars are kept.
    start = end - timedelta(minutes=max(TF_MIN[tf] * (count + 1) * 3, 4 * 1440))
    bars, source = backtest.load_bars(db, account_id, symbol, tf, start, end)
    bars = bars[-count:]
    forming = db.execute("""SELECT bar_time, open, high, low, close, ticks, volume FROM md_bars WHERE account_id=%s AND broker_symbol=%s
                            AND timeframe=%s AND NOT complete ORDER BY bar_time DESC LIMIT 1""", (str(account_id), symbol, tf)).fetchone()
    if forming and bars and forming['bar_time'] <= bars[-1]['bar_time']:
        forming = None
    return bars, source, dict(forming) if forming else None


def _linked(db, account_id: UUID, symbol: str | None, tf: str, bars: list[dict]) -> list | None:
    """Another symbol of the same account (0.71.0: pairs, benchmarks, India VIX), aligned to the chart's bar times."""
    if not symbol or not bars:
        return None
    other, _src = backtest.load_bars(db, account_id, symbol, tf, bars[0]['bar_time'], bars[-1]['bar_time'] + timedelta(minutes=TF_MIN[tf]))
    by = {b['bar_time']: b for b in other}
    return [by.get(b['bar_time']) for b in bars]


def _study(spec: dict, bars: list[dict], ctx: dict | None = None) -> dict:
    kind = spec.get('kind')
    if kind not in signal_library.LIBRARY:
        raise HTTPException(422, f'Unknown study {kind}.')
    entry = signal_library.LIBRARY[kind]
    params = signal_library.params_of(kind, spec.get('params') or {})
    rows = signal_library.compute(kind, params, bars, ctx)
    price = PRICE_LINES | set(entry['price_lines'])
    names = [k for r in rows if r for k in r[1]]
    names = [k for k in dict.fromkeys(names) if k not in SKIP_LINES]
    return {'id': str(spec.get('id') or kind), 'kind': kind, 'label': entry['label'], 'params': params, 'role': entry['role'],
            'needs': [d for d in entry['data'] if not (ctx or {}).get(d) and d not in ('bars', 'volume', 'intraday')],
            'score': [None if r is None else round(r[0], 2) for r in rows],
            'lines': [{'name': n, 'pane': 'price' if n in price else 'own', 'values': [None if r is None else r[1].get(n) for r in rows]}
                      for n in names]}


def _events(db, instrument_id: str, account_id: UUID, since, all_accounts: bool, deployments: list[UUID]) -> dict:
    acc = '' if all_accounts else ' AND x.account_id=%(account)s'
    dep = ' AND x.deployment_id = ANY(%(deps)s)' if deployments else ''
    p = {'ins': instrument_id, 'account': str(account_id), 'since': since, 'deps': [str(d) for d in deployments], 'n': MAX_EVENTS}
    strat = 'LEFT JOIN cfg_deployments d ON d.id=x.deployment_id LEFT JOIN cfg_strategies s ON s.id=d.strategy_id LEFT JOIN cfg_accounts a ON a.id=x.account_id'
    signals = db.execute(f"""SELECT x.id, x.bar_time AS at, x.timeframe, x.side, x.strength, x.state, x.price, x.reasons, x.deployment_id,
                             s.code AS strategy, a.code AS account FROM tr_signals x {strat}
                             WHERE x.instrument_id=%(ins)s AND x.bar_time >= %(since)s{acc}{dep} ORDER BY x.bar_time LIMIT %(n)s""", p).fetchall()
    decisions = db.execute(f"""SELECT x.id, COALESCE(g.bar_time, x.created_at) AS at, x.target, x.outcome, x.side, x.quantity, x.stop_loss,
                               x.take_profit, x.reasons, x.deployment_id, x.order_id, s.code AS strategy, a.code AS account
                               FROM tr_intents x LEFT JOIN tr_signals g ON g.id=x.signal_id {strat}
                               WHERE x.instrument_id=%(ins)s AND x.created_at >= %(since)s{acc}{dep} ORDER BY x.created_at LIMIT %(n)s""", p).fetchall()
    orders = db.execute(f"""SELECT x.id, x.created_at AS at, x.side, x.order_type, x.quantity, x.limit_price, x.state, x.filled_qty,
                            x.avg_fill_price, x.mode, x.source, x.deployment_id, s.code AS strategy, a.code AS account FROM oms_orders x {strat}
                            WHERE x.instrument_id=%(ins)s AND x.created_at >= %(since)s{acc}{dep} ORDER BY x.created_at LIMIT %(n)s""", p).fetchall()
    fills = db.execute(f"""SELECT x.id, x.at, x.side, x.quantity, x.price, x.realised_pnl, x.currency, x.mode, x.order_id, x.deployment_id,
                           s.code AS strategy, a.code AS account FROM oms_fills x {strat}
                           WHERE x.instrument_id=%(ins)s AND x.at >= %(since)s{acc}{dep} ORDER BY x.at LIMIT %(n)s""", p).fetchall()
    positions = db.execute(f"""SELECT x.id, x.mode, x.quantity, x.avg_price, x.stop_loss, x.take_profit, x.currency, x.opened_at, x.deployment_id,
                               s.code AS strategy, a.code AS account FROM pf_positions x {strat}
                               WHERE x.instrument_id=%(ins)s AND x.quantity <> 0{acc}{dep} LIMIT %(n)s""", p).fetchall()
    money = ('price', 'quantity', 'stop_loss', 'take_profit', 'limit_price', 'filled_qty', 'avg_fill_price', 'realised_pnl', 'avg_price')
    clean = lambda rows: [{k: (_s(v) if k in money or k.endswith('_id') or k == 'id' else v) for k, v in dict(r).items()} for r in rows]
    return {'signals': clean(signals), 'decisions': clean(decisions), 'orders': clean(orders), 'fills': clean(fills), 'positions': clean(positions)}


def overlays(db, account_id: UUID, symbol: str, bars: list[dict], strategy_ids: list[UUID]) -> list[dict]:
    """0.83.0: any strategy's signals simulated on this chart's source (as the Strategy Tester's visual mode): its approved
    version (else the newest) run on its own timeframe over closed bars; each BUY / SELL / FLAT change placed on the chart
    bar that contains it. Read-only; nothing is stored or sent."""
    from . import algorithms, runtime
    if len(strategy_ids) > MAX_OVERLAYS:
        raise HTTPException(422, f'At most {MAX_OVERLAYS} simulated strategies per chart.')
    if not bars or not strategy_ids:
        return []
    times = [b['bar_time'] for b in bars]
    out, cache = [], {}
    for sid in strategy_ids:
        v = db.execute("""SELECT s.code, v.id, v.number, v.state, v.algorithm, v.parameters FROM cfg_strategies s JOIN cfg_strategy_versions v ON v.strategy_id=s.id
                          WHERE s.id=%s AND v.state <> 'RETIRED' ORDER BY (v.state='APPROVED') DESC, v.number DESC LIMIT 1""", (str(sid),)).fetchone()
        if not v:
            out.append({'strategy_id': str(sid), 'error': 'no version'})
            continue
        params = dict(v['parameters'] or {})
        try:
            if v['algorithm'] == 'GRAPH':
                params = algorithms.resolve_graph(db, params)
            tf = params.get('timeframe') or 'H1'
            if tf not in cache:
                cache[tf] = runtime.series(db, (str(account_id), symbol), tf)
            sb, rows = cache[tf]
            walk = algorithms.run(v['algorithm'], params, sb, rows) if sb else []
        except Exception as e:  # noqa: BLE001 - a strategy that cannot run on these bars says why, the chart goes on
            out.append({'strategy_id': str(sid), 'code': v['code'], 'error': str(getattr(e, 'detail', e))[:200]})
            continue
        marks = []
        for b, w in zip(sb, walk):
            if not w['change'] or b['bar_time'] < times[0]:
                continue
            j = bisect_right(times, b['bar_time']) - 1
            marks.append({'at': times[j].isoformat(), 'side': {'LONG': 'BUY', 'SHORT': 'SELL'}.get(w['target'], 'FLAT'), 'strength': w['strength'],
                          'reason': w['reason'][:120]})
        out.append({'strategy_id': str(sid), 'code': v['code'], 'version': v['number'], 'state': v['state'], 'timeframe': tf, 'marks': marks[-MAX_EVENTS:]})
    return out


def _oc(db, symbol: str, instrument_id: str | None) -> dict | None:
    """0.88.0: option-chain levels (walls, gamma flip, max pain, pin, straddle range) of the underlying this symbol stands for."""
    from ..fno import chain
    from .common import instrument
    try:
        ins = instrument(db, instrument_id) if instrument_id else None
        if ins and ins.get('option_type'):
            return None   # an option's chart is in premium, not in the underlying's price
        return chain.levels_for(db, symbol, ins)
    except Exception:  # noqa: BLE001 - levels are an extra: a chart never fails for them
        return None


def data(db, account_id: UUID, symbol: str, timeframe: str, count: int, studies: list[dict], all_accounts: bool = True,
         deployments: list[UUID] | None = None, simulate: list[UUID] | None = None) -> dict:
    if timeframe not in TF_MIN:
        raise HTTPException(422, f'Timeframe {timeframe} is not charted; use one of {", ".join(TF_MIN)}.')
    if len(studies) > MAX_STUDIES:
        raise HTTPException(422, f'At most {MAX_STUDIES} studies per chart.')
    bars, source, forming = _bars(db, account_id, symbol, timeframe, count)
    instrument_id = _instrument(db, account_id, symbol)
    since = bars[0]['bar_time'] if bars else None
    events = _events(db, instrument_id, account_id, since, all_accounts, deployments or []) if instrument_id and since else \
        {'signals': [], 'decisions': [], 'orders': [], 'fills': [], 'positions': []}
    deps = db.execute("""SELECT d.id, s.code AS strategy, a.code AS account, d.status, d.mode,
                                COALESCE(rs.timeframe, d.timeframe, v.parameters->>'timeframe') AS timeframe FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id
                         JOIN cfg_accounts a ON a.id=d.account_id LEFT JOIN tr_runtime_state rs ON rs.deployment_id=d.id
                         LEFT JOIN cfg_strategy_versions v ON v.id=d.strategy_version_id WHERE d.instrument_id=%s ORDER BY s.code""", (instrument_id,)).fetchall() if instrument_id else []
    q = db.execute('SELECT bid, ask, source_time FROM md_latest WHERE account_id=%s AND broker_symbol=%s', (str(account_id), symbol)).fetchone()
    bar = lambda b: {'t': b['bar_time'].isoformat(), 'o': _s(b['open']), 'h': _s(b['high']), 'l': _s(b['low']), 'c': _s(b['close']),
                     'v': _s(b.get('volume') or b.get('ticks'))}
    return {'symbol': symbol, 'timeframe': timeframe, 'source': source, 'instrument_id': instrument_id,
            'bars': [bar(b) for b in bars], 'forming': bar(forming) if forming else None,
            'studies': [_study(s, bars, {'second': _linked(db, account_id, s.get('second'), timeframe, bars),
                                         'third': _linked(db, account_id, s.get('third'), timeframe, bars)}) for s in studies], 'events': events,
            'deployments': [{**dict(d), 'id': str(d['id'])} for d in deps],
            'simulated': overlays(db, account_id, symbol, bars, simulate or []),
            'oc': _oc(db, symbol, instrument_id),
            'quote': {'bid': _s(q['bid']), 'ask': _s(q['ask']), 'at': q['source_time'].isoformat() if q['source_time'] else None} if q else None}
