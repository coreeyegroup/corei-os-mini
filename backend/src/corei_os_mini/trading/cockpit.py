"""Instrument cockpit (1.39.0, DEC-191, MW-87): one instrument, every formula's truth, the Brain's decision, the trade plan,
the chart, and execution under control (Steps 1–6 of the signal cockpit design).

Why it exists: the platform had the pieces — scores, research, ideas with a stop and a target, a decision engine — spread
over many screens, each in its own words. An operator needs one place per instrument and timeframe that answers: what
does every formula say now, how often has that worked here in conditions like now, what do the proven views decide
together and why, what exactly is the trade (entry, SL, TP1, TP2, size, with the odds of each level), what did this
look like in the past on the chart — and then lets the person show, ask or (after paper) automate it, with every
decision recorded.
Purpose:
  GRADES / grade(kind)          the evidence grade of each formula: A institutional or peer-reviewed, B widely used by
                                practitioners, C unproven; with the source for A; overridable in the settings.
  targets(db)                   the instruments the cockpit can open (collection plans) and their timeframes.
  view(db, ...)                 the whole cockpit for one instrument × timeframe (cached per last closed bar).
  plan(...)                     Step 4: entry, SL (structure, never tighter than the learned stop or wider than the cap),
                                TP1 (learned or the nearest level), TP2, size from risk % × the Brain's multiplier, cut by the
                                account limits; and the odds of each level at exactly these distances from history.
  watches: save_watch / set_mode / delete_watch   Step 6 controls: SHOW (alert only), ASK (one-click approve) and AUTO
                                (only with every active view in PRODUCTION; on a broker account also only after enough live
                                predictions without drift — paper first).
  decisions: approve / reject   placing an approved plan as two legs (TP1 part and TP2 part, both with the stop) through the
                                normal order engine (source COCKPIT): risk checks and kill switches always apply.
  tick(now)                     per watch, on each new closed bar: decide, record, alert / hold for approval / place;
                                expire held decisions; resolve live predictions and run the drift check; a TP1 reached on a
                                placed plan raises an alert to move the second leg's stop to entry (the order engine has no
                                amend for a filled order's protective stop yet: said, not done silently).
Must never: place an order outside oms.place (risk and kill switches always decide), execute a research-only decision
(candidates or a manual pick), turn AUTO on without the conditions above, use the machine clock for a trading decision
(decisions are made on closed bars; `now` only expires held decisions and throttles the loop), or build prices from
floats (plan prices and quantities are exact decimals at the instrument's tick and step).
Dependencies: trading.truth, brain, truth_events, truth_context, strategy_lib, oms, risk, portfolio, common, alerts,
config_store. Consumers: cockpit_api; trading.runtime (tick).
Architectural position: Stage 3–7 read model plus the cockpit's own controls (watches, decisions).
"""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from . import brain, strategy_lib, truth, truth_context as tc, truth_events as te

log = logging.getLogger(__name__)
UTC = timezone.utc
TF_MINUTES = {'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30, 'H1': 60, 'H4': 240, 'D1': 1440, 'W1': 10080}

A_SOURCES = {
    'TSMOM': 'Moskowitz, Ooi, Pedersen, Time Series Momentum, JFE 2012',
    'CTA_MULTI_SPEED': 'Hurst, Ooi, Pedersen, A Century of Evidence on Trend-Following Investing, JPM 2017',
    'XS_MOMENTUM': 'Jegadeesh & Titman 1993; Asness, Moskowitz, Pedersen, Value and Momentum Everywhere, JF 2013',
    'DUAL_MOMENTUM': 'Asness, Moskowitz, Pedersen 2013 (time-series + cross-sectional momentum)',
    'FX_CARRY': 'Koijen, Moskowitz, Pedersen, Vrugt, Carry, JFE 2018',
    'FX_VALUE': 'Asness, Moskowitz, Pedersen, Value and Momentum Everywhere, JF 2013',
    'PAIRS_DISTANCE': 'Gatev, Goetzmann, Rouwenhorst, Pairs Trading, RFS 2006',
    'COINTEGRATION_PAIRS': 'Gatev, Goetzmann, Rouwenhorst 2006; Engle & Granger 1987',
    'RELATIVE_STRENGTH': 'Jegadeesh & Titman, JF 1993',
    'HIGH_52W': 'George & Hwang, The 52-Week High and Momentum Investing, JF 2004',
    'TURTLE': 'Park & Irwin review (technical rules profitable in futures and FX), J. Econ. Surveys 2007',
}
C_KINDS = {'TRIANGLE_BREAKOUT', 'FIB_RETRACEMENT', 'CAMARILLA', 'CPR', 'FLOOR_PIVOTS', 'MAX_PAIN', 'HEIKIN_ASHI', 'MARKET_STRUCTURE',
           'GAP_STRATEGY', 'INSIDE_BAR_BREAKOUT', 'NR7_BREAKOUT', 'AWESOME_OSCILLATOR', 'ASIAN_RANGE_BREAKOUT', 'PREV_DAY_HIGH_LOW',
           'OI_SUPPORT_RESISTANCE', 'VOLUME_PROFILE', 'SEASONALITY'}
_MEMO: dict = {}


def grade(kind: str, overrides: dict | None = None) -> dict:
    if overrides and kind in overrides and overrides[kind] in ('A', 'B', 'C'):
        return {'grade': overrides[kind], 'source': 'set by the organisation'}
    if kind in A_SOURCES:
        return {'grade': 'A', 'source': A_SOURCES[kind]}
    if kind in C_KINDS:
        return {'grade': 'C', 'source': 'no peer-reviewed evidence found; practitioner pattern'}
    return {'grade': 'B', 'source': 'widely used practitioner indicator; no institutional study of this exact rule'}


def grades(overrides: dict | None = None) -> list[dict]:
    reg = strategy_lib._ensure()
    return [{'kind': k, 'label': e['label'], 'family': e['family'], 'role': e['role'], **grade(k, overrides)}
            for k, e in sorted(reg.items(), key=lambda kv: kv[1]['no'])]


def _bt(b) -> datetime:
    return truth._bt(b)


def targets(db) -> list[dict]:
    """Every instrument with a collection plan, researched ones first (1.40.6: the cockpit opened on the first plan by
    account id, an instrument never researched, while the proven formulas sat on another account's EURUSD)."""
    rows = db.execute("""SELECT DISTINCT ON (p.account_id, p.broker_symbol) p.account_id, p.broker_symbol, p.instrument_id, a.code AS account_code,
                                i.symbol AS instrument, i.asset_class, i.market, p.status
                         FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id LEFT JOIN cfg_instruments i ON i.id=p.instrument_id
                         WHERE p.status <> 'ARCHIVED' ORDER BY p.account_id, p.broker_symbol, p.created_at""").fetchall()
    counts = {(str(r['account_id']), r['broker_symbol']): r for r in db.execute(
        """SELECT account_id, broker_symbol, count(*) FILTER (WHERE status IN ('VALIDATED','PRODUCTION')) AS proven,
                  count(*) FILTER (WHERE status <> 'NEEDS_DATA') AS measured, max(updated_at) AS researched_at
           FROM truth_cells GROUP BY 1, 2""").fetchall()}
    out = []
    for r in rows:
        c = counts.get((str(r['account_id']), r['broker_symbol']))
        out.append({**store.clean(r), 'proven': int(c['proven']) if c else 0, 'measured': int(c['measured']) if c else 0,
                    'researched_at': c['researched_at'].isoformat() if c and c['researched_at'] else None})
    out.sort(key=lambda t: (-t['proven'], -t['measured'], t['broker_symbol'], t['account_code']))
    return out


def instrument_of(db, account_id, symbol: str) -> dict:
    r = db.execute("""SELECT i.* FROM md_collection_plans p JOIN cfg_instruments i ON i.id=p.instrument_id
                      WHERE p.account_id=%s AND p.broker_symbol=%s AND p.status <> 'ARCHIVED' ORDER BY p.created_at LIMIT 1""",
                   (str(account_id), symbol)).fetchone()
    if not r:
        r = db.execute('SELECT * FROM cfg_instruments WHERE symbol=%s', (symbol,)).fetchone()
    return dict(r) if r else {'symbol': symbol}


def _cells(db, account_id, symbol: str, tf: str) -> dict[str, dict]:
    rows = db.execute("SELECT * FROM truth_cells WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s AND params_hash='default'",
                      (str(account_id), symbol, tf)).fetchall()
    return {r['kind']: dict(r) for r in rows}


def open_positions(db, account_id) -> list[dict]:
    if not account_id:
        return []
    rows = db.execute("""SELECT p.quantity, i.symbol, i.base_currency, i.quote_currency, i.asset_class FROM pf_positions p
                         JOIN cfg_instruments i ON i.id=p.instrument_id WHERE p.account_id=%s AND p.quantity <> 0""", (str(account_id),)).fetchall()
    return [{**dict(r), 'side': 'BUY' if Decimal(r['quantity']) > 0 else 'SELL'} for r in rows]


def _side(score: float | None, threshold: float) -> str | None:
    if score is None:
        return None
    return 'BUY' if score >= threshold else 'SELL' if score <= -threshold else None


def compute_all(bars: list[dict], key: tuple) -> dict[str, list]:
    """Every signal formula's scores on these bars (cached per instrument × timeframe × last bar)."""
    if key in _MEMO:
        return _MEMO[key]
    out = {}
    for kind in truth.signal_kinds({'kinds': []}):
        if truth.needs_data(kind):
            continue
        sc, err = truth.scores_for(kind, bars)
        if sc is not None:
            out[kind] = sc
    _MEMO[key] = out
    while len(_MEMO) > 24:
        _MEMO.pop(next(iter(_MEMO)))
    return out


def _since(series: dict[str, list], kinds: list[str], side: str, threshold: float, n: int) -> int | None:
    last = None
    for k in kinds:
        evs = [e for e in te.events(series[k], threshold) if e['side'] == side]
        if evs:
            last = max(last or 0, evs[-1]['i'])
    return None if last is None else n - 1 - last


def _q(x: Decimal, step: Decimal) -> Decimal:
    return (x / step).to_integral_value(rounding=ROUND_DOWN) * step if step and step > 0 else x


def _qp(x: float, tick: Decimal) -> Decimal:
    d = Decimal(str(x))
    return (d / tick).to_integral_value() * tick if tick and tick > 0 else d


def history_odds(bars: list[dict], atrs: list, views: list[dict], bar_index: dict, side: str, sl_m: float, tp1_m: float, tp2_m: float,
                 horizon: int, cfg: dict) -> dict:
    """How the views' past events on this side would have done at exactly these stop / target distances (in ATR)."""
    n = tp1 = tp2 = sl = 0
    rs = []
    for v in views:
        for e in v['events']:
            if e['side'] != side:
                continue
            i = bar_index.get(e['t'])
            if i is None:
                continue
            sim = te.simulate(bars, i, side, atrs[i], sl_atr=sl_m, tp1_atr=tp1_m, tp2_atr=tp2_m, horizon=horizon, partial=cfg['partial'],
                              breakeven=cfg['breakeven'], slippage_bps=cfg['slippage_bps'], commission_bps=cfg['commission_bps'])
            if not sim or not sim.get('complete'):
                continue
            n += 1
            tp1 += sim['tp1_before_sl']
            tp2 += sim['tp2']
            sl += sim['sl']
            rs.append(sim['r'])
    if not n:
        return {'n': 0}
    return {'n': n, 'p_tp1': round(tp1 / n, 4), 'p_tp2': round(tp2 / n, 4), 'p_sl': round(sl / n, 4), 'exp_r': round(sum(rs) / n, 4)}


def plan_gate(dec: dict, the_plan: dict | None, cfg: dict) -> dict:
    """1.40.9: the plan re-measures the views' history at its own stop and targets (`odds`); a TAKE whose own expected
    result is not above min_plan_r becomes a SKIP with the reason (a 55 % TP1 at a 3-ATR stop against a 1-ATR target
    lost 0.03 R a trade on the owner's EURUSD H1, 15 Dec)."""
    odds = (the_plan or {}).get('odds') or {}
    floor_r = float(cfg.get('min_plan_r', 0.0))
    if dec.get('decision') != 'TAKE' or not odds.get('n') or odds.get('exp_r') is None or odds['exp_r'] > floor_r:
        return dec
    why = f"this plan's own expected result is {odds['exp_r']:+.3f} R a trade (stop {the_plan.get('sl_atr')} ATR, TP1 " \
          f"{the_plan.get('tp1_atr')} ATR): not above {floor_r:+.2f} R"
    return {**dec, 'decision': 'SKIP', 'why': [*dec.get('why', []), why]}


def plan(db, *, bars: list[dict], atrs: list, side: str, views: list[dict], bar_index: dict, cfg: dict, instrument: dict, tf: str,
         account: dict | None, risk_pct: float, multiplier: float, lines_now: dict) -> dict:
    a = atrs[-1]
    if not a:
        return {'note': 'no ATR yet'}
    d = 1 if side == 'BUY' else -1
    tick = Decimal(str(instrument.get('tick_size') or '0.00001'))
    last = bars[-1]
    close = float(last['close'])
    sugg = [v for v in views if v.get('suggest')]
    sw = sum(v['weight'] for v in sugg) or 1.0

    def avg(key, default):
        vals = [(v['weight'], v['suggest'].get(key)) for v in sugg if v['suggest'].get(key)]
        return sum(w * x for w, x in vals) / sum(w for w, _ in vals) if vals else default
    sl_learned = avg('sl_atr', cfg['sl_atr'])
    tp1_learned = avg('tp1_atr', cfg['tp1_atr'])
    tp2_learned = avg('tp2_atr', cfg['tp2_atr'])
    entry = close
    entry_basis = 'market: the next bar opens near the last close'
    if cfg['entry'] == 'LIMIT_LINE':
        line = next((x for x in lines_now.values() if x is not None and (x - close) * d < 0), None)
        if line is not None:
            entry, entry_basis = line, 'limit at the formula line'
    n = int(cfg['structure_bars'])
    window = bars[-n:]
    swing = min(float(b['low']) for b in window) if d == 1 else max(float(b['high']) for b in window)
    struct = abs(entry - swing) + 0.1 * a
    lo_dist = max(cfg['sl_min_atr'], sl_learned) * a
    hi_dist = cfg['sl_max_atr'] * a
    if cfg.get('sl_mode', 'LEARNED') == 'STRUCTURE':
        sl_dist = min(max(struct, lo_dist), hi_dist)
        sl_basis = ('recent swing' if lo_dist <= struct <= hi_dist else
                    f'learned stop {sl_learned:.2f} ATR (the swing is closer)' if struct < lo_dist else f'capped at {cfg["sl_max_atr"]} ATR')
    else:   # 1.40.9: the stop research measured; the swing stop (3 ATR) made a 55 % TP1 plan lose 0.03 R a trade
        sl_dist = min(max(sl_learned, cfg['sl_min_atr']), cfg['sl_max_atr']) * a
        sl_basis = f'learned stop {sl_learned:.2f} ATR (the stop research measured)'
    lv = tc._prev_day_levels(bars, len(bars) - 1)
    tp1_dist = tp1_learned * a
    tp1_basis = f'learned target {tp1_learned:.2f} ATR (typical best move)'
    swing_far = max(float(b['high']) for b in window) if d == 1 else min(float(b['low']) for b in window)
    levels = [x for x in ([swing_far] + ([lv[0] if d == 1 else lv[1]] if lv else [])) if (x - entry) * d > 0]
    near = min(levels, key=lambda x: abs(x - entry), default=None)
    if near is not None and 0.5 * sl_dist <= abs(near - entry) < tp1_dist:
        tp1_dist, tp1_basis = abs(near - entry), 'nearest level ahead (closer than the learned target)'
    tp2_dist = max(tp2_learned * a, tp1_dist * 1.2)
    tp2_basis = f'learned target {tp2_learned:.2f} ATR'
    farther = [x for x in levels if abs(x - entry) > tp1_dist * 1.2]
    if farther:
        nxt = min(farther, key=lambda x: abs(x - entry))
        if abs(nxt - entry) < tp2_dist:
            tp2_dist, tp2_basis = abs(nxt - entry), 'next level ahead'
    horizon = int(cfg['horizon'].get(tf, 24))
    odds = history_odds(bars, atrs, views, bar_index, side, sl_dist / a, tp1_dist / a, tp2_dist / a, horizon, cfg)
    entry_p = _qp(entry, tick)
    sl_p, tp1_p, tp2_p = _qp(entry - d * sl_dist, tick), _qp(entry + d * tp1_dist, tick), _qp(entry + d * tp2_dist, tick)
    out = {'side': side, 'entry': str(entry_p), 'entry_basis': entry_basis, 'order_type': 'LIMIT' if 'limit' in entry_basis else 'MARKET',
           'sl': str(sl_p), 'sl_basis': sl_basis, 'tp1': str(tp1_p), 'tp1_basis': tp1_basis, 'tp2': str(tp2_p), 'tp2_basis': tp2_basis,
           'invalidation': str(sl_p), 'atr': round(a, 8), 'sl_atr': round(sl_dist / a, 3), 'tp1_atr': round(tp1_dist / a, 3),
           'tp2_atr': round(tp2_dist / a, 3), 'r_tp1': round(tp1_dist / sl_dist, 3), 'r_tp2': round(tp2_dist / sl_dist, 3),
           'odds': odds, 'partial': cfg['partial'], 'valid_bars': cfg['valid_bars'], 'horizon': horizon,
           'valid_until': (_bt(last) + timedelta(minutes=TF_MINUTES.get(tf, 60) * (cfg['valid_bars'] + 1))).isoformat(),
           'learned': {'sl_atr': round(sl_learned, 3), 'tp1_atr': round(tp1_learned, 3), 'tp2_atr': round(tp2_learned, 3)}}
    if odds.get('n'):
        out['expected_r'] = odds['exp_r']
    # size
    if not account:
        out['size'] = {'note': 'choose the account the orders go to (Watch › trade account) to size the trade'}
        return out
    from . import common, portfolio as pf
    eq = pf.equity(db, account['id'])
    equity = Decimal(str(eq.get('equity') or '0'))
    ccy = account.get('base_currency') or eq.get('currency')
    size_ccy = instrument.get('quote_currency') or ccy
    rate = common.fx_rate(db, size_ccy, ccy) if size_ccy and ccy else Decimal(1)
    contract = Decimal(str(instrument.get('contract_size') or '1'))
    step = Decimal(str(instrument.get('quantity_step') or '0.01'))
    min_q = Decimal(str(instrument.get('min_quantity') or step))
    risk_money = equity * Decimal(str(risk_pct)) / Decimal(100) * Decimal(str(round(multiplier, 4)))
    per_unit = abs(entry_p - sl_p) * contract * (rate or Decimal(0))
    notes = []
    if rate is None:
        notes.append(f'no {size_ccy}→{ccy} rate: size not computed')
        qty = Decimal(0)
    elif per_unit <= 0:
        qty = Decimal(0)
    else:
        qty = _q(risk_money / per_unit, step)
    from . import risk as rk
    for lim in rk.limits(db):
        if not lim.get('enabled', True) or lim['kind'] not in ('MAX_ORDER_QTY', 'MAX_POSITION_QTY'):
            continue
        if lim['scope'] == 'FIRM' or (lim['scope'] == 'ACCOUNT' and str(lim['target_id']) == str(account['id'])) or \
                (lim['scope'] == 'INSTRUMENT' and instrument.get('id') and str(lim['target_id']) == str(instrument['id'])):
            cap = Decimal(str(lim['value']))
            if qty > cap:
                qty = _q(cap, step)
                notes.append(f"cut to {cap.normalize()} by {lim['kind'].replace('_', ' ').lower()} ({lim['scope'].lower()})")
    if qty < min_q:
        notes.append(f'below the smallest order {min_q.normalize()}: no trade at this risk')
        qty = Decimal(0)
    leg1 = _q(qty * Decimal(str(cfg['partial'])), step)
    leg2 = qty - leg1
    if qty and (leg1 < min_q or leg2 < min_q):
        leg1, leg2 = Decimal(0), qty
        notes.append('too small to split: one order with TP2')
    out['size'] = {'account': account['code'], 'currency': ccy, 'equity': str(equity), 'risk_pct': risk_pct, 'multiplier': round(multiplier, 3),
                   'risk_money': str(risk_money.quantize(Decimal('0.01'))), 'quantity': str(qty.normalize()) if qty else '0',
                   'legs': [{'quantity': str(leg1.normalize()), 'take_profit': out['tp1']}] * bool(leg1) +
                           [{'quantity': str(leg2.normalize()), 'take_profit': out['tp2']}] * bool(leg2),
                   'notional': str((qty * entry_p * contract * (rate or Decimal(0))).quantize(Decimal('0.01'))), 'notes': notes}
    return out


def view(db, *, account_id, symbol: str, tf: str, include_candidates: bool = False, manual: list[str] | None = None,
         trade_account_id=None, risk_pct: float | None = None, chart_bars: int = 300) -> dict:
    cfg = truth.settings(db)
    bars, feats, market = truth.load(db, account_id, symbol, tf)
    instrument = instrument_of(db, account_id, symbol)
    if len(bars) < 50:
        return {'instrument': store.clean(instrument), 'timeframe': tf, 'bars': len(bars),
                'note': f'{len(bars)} closed {tf} bars stored — at least 50 are needed. Collect or backfill history in Market data.'}
    key = (str(account_id), symbol, tf, _bt(bars[-1]).isoformat(), len(bars))
    series = compute_all(bars, key)
    atrs = te.atr(bars, int(cfg['atr_period']))
    cells = _cells(db, account_id, symbol, tf)
    reg = strategy_lib._ensure()
    n = len(bars)
    events_at, expiry = truth.calendar(db, market, bars)
    cross = truth.cross_series(db, account_id, symbol, tf, market, bars, cfg)
    th = float(cfg['threshold'])
    side_kinds = {s: [k for k, sc in series.items() if _side(te.score_of(sc[-1]), th) == s] for s in ('BUY', 'SELL')}
    ctx_now = {s: tc.fingerprint(bars, feats, n - 1, s, atr_value=atrs[-1], scores=[None] * n, market=market,
                                 since=_since(series, side_kinds[s], s, th, n), events_at=events_at,
                                 event_window_h=cfg['event_window_hours'], expiry_days=expiry, cross=cross, bucket_value=None)
               for s in ('BUY', 'SELL')}
    overrides = cfg.get('grade_overrides') or {}
    rows = []
    views_all = []
    for kind, e in sorted(reg.items(), key=lambda kv: kv[1]['no']):
        if e['role'] != 'SIGNAL':
            continue
        cell = cells.get(kind)
        sc = series.get(kind)
        s_now = te.score_of(sc[-1]) if sc else None
        side = _side(s_now, th)
        row = {'kind': kind, 'no': e['no'], 'label': e['label'], 'family': e['family'], **grade(kind, overrides),
               'score': None if s_now is None else round(s_now, 1), 'side': side,
               'computable': sc is not None, 'needs': [x for x in e['data'] if x not in strategy_lib.COLLECTED]}
        if cell:
            row.update(truth.cell_summary(cell))
            row['stats_brief'] = {'best_session': (cell['stats'] or {}).get('best_session'), 'worst_session': (cell['stats'] or {}).get('worst_session'),
                                  'works_when': (cell['stats'] or {}).get('works_when', [])[:3], 'fails_when': (cell['stats'] or {}).get('fails_when', [])[:3],
                                  'labels': (cell['stats'] or {}).get('labels'), 'oos': {k: v for k, v in ((cell['stats'] or {}).get('oos') or {}).items() if k != 'calibration'},
                                  'ece': cell.get('ece')}
            if side:
                ctx = dict(ctx_now[side])
                ctx['bucket'] = str(te.bucket(s_now, tuple(cfg['buckets'])))
                pr = truth.predict(cell, ctx)
                row['now'] = {k: {'p': round(v['p'], 4), 'own_n': v['own_n'], 'borrowed': v['borrowed']} for k, v in pr.items()}
        else:
            row['status'] = 'NEEDS_DATA' if row['needs'] else 'NOT_MEASURED'
        rows.append(row)
        if sc is not None:
            views_all.append({'kind': kind, 'label': e['label'], 'family': e['family'], 'score': row['score'], 'side': side,
                              'cell': cell and {**cell, 'stats': cell['stats'], 'events': cell['events']}})
    bar_index = {_bt(b).isoformat(): i for i, b in enumerate(bars)}
    trade_account = None
    if trade_account_id:
        ta = db.execute('SELECT id, code, base_currency FROM cfg_accounts WHERE id=%s', (str(trade_account_id),)).fetchone()
        trade_account = dict(ta) if ta else None
    dec = brain.decide(views_all=views_all, series=series, bar_index=bar_index, ctx_now=ctx_now, cfg=cfg, instrument=instrument,
                       open_positions=open_positions(db, trade_account_id), include_candidates=include_candidates, manual=manual)
    the_plan = None
    if dec.get('side'):
        on = [v for v in dec['views'] if v.get('active') and v['side'] == dec['side']]
        full = {x['kind']: x for x in views_all}
        for v in on:
            c = full[v['kind']]['cell']
            v['events'] = list(c.get('events') or [])
            v['suggest'] = (c.get('stats') or {}).get('suggest') or {}
        rep = full[on[0]['kind']] if on else None
        lines_now = {}
        if rep and series.get(rep['kind']) and series[rep['kind']][-1]:
            inputs = series[rep['kind']][-1][1] if isinstance(series[rep['kind']][-1], (tuple, list)) else {}
            for ln in reg[rep['kind']].get('price_lines') or ():
                if inputs and inputs.get(ln) is not None:
                    lines_now[ln] = float(inputs[ln])
        the_plan = plan(db, bars=bars, atrs=atrs, side=dec['side'], views=on, bar_index=bar_index, cfg=cfg, instrument=instrument, tf=tf,
                        account=trade_account, risk_pct=risk_pct or 0.5, multiplier=dec.get('size_multiplier') or 0.0, lines_now=lines_now)
        for v in on:
            v.pop('events', None)
        dec = plan_gate(dec, the_plan, cfg)
    # chart: bars, the representative's lines, past events with outcomes, plan levels
    start = max(0, n - chart_bars)
    chart = {'bars': [{'t': _bt(b).isoformat(), 'o': float(b['open']), 'h': float(b['high']), 'l': float(b['low']), 'c': float(b['close'])}
                      for b in bars[start:]], 'lines': {}, 'events': []}
    reps = [v['kind'] for v in dec.get('views', []) if v.get('active')] or [v['kind'] for v in dec.get('views', [])][:1]
    for k in reps[:3]:
        for ln in reg[k].get('price_lines') or ():
            chart['lines'][f'{k} · {ln}'] = [None if not (x and isinstance(x, (tuple, list)) and x[1] and x[1].get(ln) is not None)
                                             else float(x[1][ln]) for x in series[k][start:]]
        cell = cells.get(k)
        first_t = chart['bars'][0]['t'] if chart['bars'] else ''
        for e in (cell or {}).get('events') or []:
            if e['t'] >= first_t:
                chart['events'].append({'t': e['t'], 'kind': k, 'side': e['side'], 'first': e['first'], 'r': e['r']})
    filters = []
    for kind, e in sorted(reg.items(), key=lambda kv: kv[1]['no']):
        if e['role'] != 'FILTER' or truth.needs_data(kind) or kind in ('VOL_REGIME_HMM', 'GARCH_VOL'):
            continue
        sc, err = truth.scores_for(kind, bars[-600:])
        s_now = te.score_of(sc[-1]) if sc else None
        filters.append({'kind': kind, 'label': e['label'], 'score': None if s_now is None else round(s_now, 1), 'reading': e.get('reading'), 'error': err})
    runs = db.execute('SELECT id, trigger, status, started_at, finished_at, stats->>\'cells\' AS cells FROM truth_runs ORDER BY started_at DESC LIMIT 1').fetchone()
    watch = db.execute('SELECT * FROM cockpit_watches WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s', (str(account_id), symbol, tf)).fetchone()
    measured = [r for r in rows if r.get('status') not in ('NEEDS_DATA', 'NOT_MEASURED')]
    return {
        'instrument': store.clean(instrument), 'account_id': str(account_id), 'symbol': symbol, 'timeframe': tf, 'market': market,
        'bars': n, 'last_bar': _bt(bars[-1]).isoformat(), 'close': float(bars[-1]['close']), 'atr': atrs[-1],
        'context': ctx_now, 'context_labels': tc.LABELS, 'formulas': rows, 'filters': filters, 'brain': dec, 'plan': the_plan, 'chart': chart,
        'counts': {'formulas': len(rows), 'computable': sum(1 for r in rows if r['computable']), 'measured': len(measured),
                   **{s.lower(): sum(1 for r in rows if r.get('status') == s) for s in truth.STATUSES}},
        'last_run': store.clean(runs) if runs else None, 'watch': store.clean(watch) if watch else None,
        'settings': {k: cfg[k] for k in ('threshold', 'take_p', 'brain_statuses', 'sl_atr', 'tp1_atr', 'tp2_atr', 'partial', 'entry', 'valid_bars')},
    }


def formula_card(db, *, account_id, symbol: str, tf: str, kind: str) -> dict:
    cell = db.execute("SELECT * FROM truth_cells WHERE kind=%s AND account_id=%s AND broker_symbol=%s AND timeframe=%s AND params_hash='default'",
                      (kind, str(account_id), symbol, tf)).fetchone()
    e = strategy_lib.get(kind)
    out = {'kind': kind, 'label': e['label'], 'family': e['family'], 'equation': e['equation'], 'reading': e.get('reading'),
           'data': e['data'], 'defaults': e['defaults'], **grade(kind, (truth.settings(db).get('grade_overrides') or {}))}
    if not cell:
        return {**out, 'status': 'NOT_MEASURED', 'note': 'not measured yet: run the research factory (Research › Run now)'}
    out.update(truth.cell_summary(cell, with_events=True))
    out['events'] = cell['events'][-120:]
    out['log'] = [store.clean(r) for r in db.execute('SELECT * FROM truth_status_log WHERE cell_id=%s ORDER BY at DESC LIMIT 50', (cell['id'],)).fetchall()]
    out['live'] = truth.live_check(db, cell_id=cell['id'])
    return out


# ---------- watches (Step 6 controls) ----------

class WatchIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    broker_symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(pattern=r'^(M1|M5|M15|M30|H1|H4|D1|W1)$')
    trade_account_id: UUID | None = None
    mode: str = Field('SHOW', pattern=r'^(SHOW|ASK|AUTO)$')
    pick: str = Field('AUTO', pattern=r'^(AUTO|MANUAL)$')
    kinds: list[str] = Field(default_factory=list, max_length=50)
    include_candidates: bool = False
    risk_pct: Decimal = Field(Decimal('0.5'), gt=0, le=5, max_digits=8, decimal_places=4)
    order_mode: str = Field('PAPER', pattern=r'^(PAPER|BROKER)$')
    status: str = Field('ACTIVE', pattern=r'^(ACTIVE|PAUSED)$')
    reason: str = Field(min_length=5, max_length=500)
    version: int | None = None


def _auto_blockers(db, w: dict, cfg: dict) -> list[str]:
    why = []
    if w['include_candidates'] or w['pick'] == 'MANUAL':
        why.append('AUTO needs the automatic pick of proven views (no candidates, no manual pick)')
    if not w.get('trade_account_id'):
        why.append('choose the account the orders go to')
    cells = db.execute("SELECT kind, status FROM truth_cells WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s",
                       (str(w['account_id']), w['broker_symbol'], w['timeframe'])).fetchall()
    if not any(c['status'] == 'PRODUCTION' for c in cells):
        why.append('no formula on this instrument and timeframe is in Production (a Risk approver promotes Validated formulas)')
    if w['order_mode'] == 'BROKER':
        if w.get('id'):
            z = truth.live_check(db, watch_id=w['id'])
        else:
            z = {'n': 0, 'z': None}
        if z['n'] < cfg['live_min']:
            why.append(f"broker orders on AUTO need {cfg['live_min']} resolved live decisions first (has {z['n']}): run it on ASK or paper first")
        elif z['z'] is not None and z['z'] <= -cfg['live_z_alarm']:
            why.append(f"live results drift below the predictions (z {z['z']})")
    return why


def save_watch(actor: str, data: WatchIn, watch_id: UUID | None = None) -> dict:
    with store.transaction('write') as db:
        cfg = truth.settings(db)
        if data.pick == 'MANUAL' and not data.kinds:
            raise HTTPException(422, 'A manual pick needs at least one formula.')
        for k in data.kinds:
            strategy_lib.get(k)
        row = {**data.model_dump(exclude={'reason', 'version'}), 'id': watch_id}
        if data.mode == 'AUTO':
            why = _auto_blockers(db, row, cfg)
            if why:
                raise HTTPException(409, 'AUTO is not allowed yet: ' + '; '.join(why) + '.')
        vals = (data.account_id, data.broker_symbol, data.timeframe, data.trade_account_id, data.mode, data.pick, data.kinds,
                data.include_candidates, data.risk_pct, data.order_mode, data.status)
        if watch_id:
            before = db.execute('SELECT * FROM cockpit_watches WHERE id=%s FOR UPDATE', (watch_id,)).fetchone()
            if not before:
                raise HTTPException(404, 'Watch not found.')
            if data.version is not None and before['version'] != data.version:
                raise HTTPException(409, 'The watch changed meanwhile; reload and try again.')
            after = db.execute("""UPDATE cockpit_watches SET account_id=%s, broker_symbol=%s, timeframe=%s, trade_account_id=%s, mode=%s, pick=%s, kinds=%s,
                                  include_candidates=%s, risk_pct=%s, order_mode=%s, status=%s, mode_reason=%s, version=version+1, updated_by=%s, updated_at=now()
                                  WHERE id=%s RETURNING *""", (*vals, data.reason, actor, watch_id)).fetchone()
            store.audit(db, actor, 'UPDATE', 'cockpit watch', watch_id, store.clean(before), store.clean(after), data.reason)
        else:
            if db.execute('SELECT 1 FROM cockpit_watches WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s',
                          (data.account_id, data.broker_symbol, data.timeframe)).fetchone():
                raise HTTPException(409, 'This instrument and timeframe is already watched; change that watch instead.')
            after = db.execute("""INSERT INTO cockpit_watches(id, account_id, broker_symbol, timeframe, trade_account_id, mode, pick, kinds, include_candidates,
                                  risk_pct, order_mode, status, mode_reason, created_by, updated_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                  RETURNING *""", (uuid4(), *vals, data.reason, actor, actor)).fetchone()
            store.audit(db, actor, 'CREATE', 'cockpit watch', after['id'], None, store.clean(after), data.reason)
    return store.clean(after)


def delete_watch(actor: str, watch_id: UUID, reason: str) -> None:
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM cockpit_watches WHERE id=%s', (watch_id,)).fetchone()
        if not before:
            raise HTTPException(404, 'Watch not found.')
        held = db.execute("SELECT count(*) AS n FROM cockpit_decisions WHERE watch_id=%s AND state='PLACED'", (watch_id,)).fetchone()['n']
        if held:
            raise HTTPException(409, f'{held} placed plan(s) came from this watch: pause it instead, so their record stays.')
        db.execute('DELETE FROM cockpit_watches WHERE id=%s', (watch_id,))
        store.audit(db, actor, 'DELETE', 'cockpit watch', watch_id, store.clean(before), None, reason)


def watches(db) -> list[dict]:
    rows = db.execute("""SELECT w.*, a.code AS account_code, t.code AS trade_account_code,
                                (SELECT count(*) FROM cockpit_decisions d WHERE d.watch_id=w.id AND d.state='PENDING') AS pending
                         FROM cockpit_watches w JOIN cfg_accounts a ON a.id=w.account_id LEFT JOIN cfg_accounts t ON t.id=w.trade_account_id
                         ORDER BY w.broker_symbol, w.timeframe""").fetchall()
    out = []
    for r in rows:
        x = store.clean(r)
        x['live'] = truth.live_check(db, watch_id=r['id'])
        out.append(x)
    return out


# ---------- decisions ----------

def decisions(db, state: str | None = None, limit: int = 200) -> list[dict]:
    rows = db.execute("""SELECT d.*, w.broker_symbol, w.timeframe, w.mode, w.trade_account_id, a.code AS trade_account_code
                         FROM cockpit_decisions d JOIN cockpit_watches w ON w.id=d.watch_id LEFT JOIN cfg_accounts a ON a.id=w.trade_account_id
                         WHERE (%s::text IS NULL OR d.state=%s) ORDER BY d.created_at DESC LIMIT %s""", (state, state, limit)).fetchall()
    return [store.clean(r) for r in rows]


def _place(db, actor: str, d: dict, w: dict) -> list[dict]:
    from . import oms, risk as rk
    p = d['plan'] or {}
    size = p.get('size') or {}
    legs = size.get('legs') or []
    if not legs:
        raise HTTPException(409, 'The plan has no size: ' + '; '.join(size.get('notes') or [size.get('note') or 'quantity 0']))
    ins = db.execute("""SELECT p.instrument_id FROM md_collection_plans p WHERE p.account_id=%s AND p.broker_symbol=%s AND p.instrument_id IS NOT NULL
                        ORDER BY p.created_at LIMIT 1""", (str(w['account_id']), w['broker_symbol'])).fetchone()
    if not ins:
        raise HTTPException(409, 'The collection plan of this symbol has no instrument: map it in Market data first.')
    rk.lock_book(db, str(w['trade_account_id']), w['order_mode'])
    out = []
    for n, leg in enumerate(legs, start=1):
        o = oms.place(db, account_id=w['trade_account_id'], instrument_id=ins['instrument_id'], side=p['side'], quantity=Decimal(leg['quantity']),
                      order_type=p.get('order_type') or 'MARKET', limit_price=Decimal(p['entry']) if p.get('order_type') == 'LIMIT' else None,
                      stop_loss=Decimal(p['sl']), take_profit=Decimal(leg['take_profit']), mode=w['order_mode'], seed=f"cockpit:{d['id']}:{n}",
                      actor=actor, source='COCKPIT', ticket_origin={'kind': 'COCKPIT', 'decision_id': str(d['id']), 'leg': n})
        store.audit(db, actor, 'PLACE_ORDER', 'order', o['id'], None, o, f"cockpit decision {d['id']} leg {n}")
        out.append(o)
    return out


def approve(actor: str, decision_id: UUID, reason: str) -> dict:
    with store.transaction('write') as db:
        d = db.execute('SELECT * FROM cockpit_decisions WHERE id=%s FOR UPDATE', (decision_id,)).fetchone()
        if not d:
            raise HTTPException(404, 'Decision not found.')
        if d['decision'] != 'TAKE':
            raise HTTPException(409, f"The Brain said {d['decision']}: nothing to place.")
        if d['state'] not in ('PENDING', 'SHOWN'):
            raise HTTPException(409, f"This decision is {d['state'].lower()}.")
        if (d['why'] or {}).get('research_only'):
            raise HTTPException(409, 'A research-only decision (candidates or a manual pick) is never executed.')
        w = db.execute('SELECT * FROM cockpit_watches WHERE id=%s', (d['watch_id'],)).fetchone()
        if not w['trade_account_id']:
            raise HTTPException(409, 'Choose the account the orders go to on this watch first.')
        orders = _place(db, actor, dict(d), dict(w))
        state = 'PLACED' if any(o['state'] not in ('REJECTED',) for o in orders) else 'FAILED'
        row = db.execute('UPDATE cockpit_decisions SET state=%s, state_reason=%s, orders=%s, decided_by=%s, decided_at=now() WHERE id=%s RETURNING *',
                         (state, reason if state == 'PLACED' else '; '.join(str(o.get('reasons')) for o in orders)[:2000],
                          [UUID(str(o['id'])) for o in orders], actor, decision_id)).fetchone()
        store.audit(db, actor, 'APPROVE', 'cockpit decision', decision_id, {'state': d['state']}, {'state': state}, reason)
    if w['order_mode'] == 'BROKER':
        from . import execution
        execution.dispatch_soon()
    return {**store.clean(row), 'placed': [store.clean(o) for o in orders]}


def reject(actor: str, decision_id: UUID, reason: str) -> dict:
    with store.transaction('write') as db:
        d = db.execute('SELECT * FROM cockpit_decisions WHERE id=%s FOR UPDATE', (decision_id,)).fetchone()
        if not d:
            raise HTTPException(404, 'Decision not found.')
        if d['state'] not in ('PENDING', 'SHOWN'):
            raise HTTPException(409, f"This decision is {d['state'].lower()}.")
        row = db.execute("UPDATE cockpit_decisions SET state='REJECTED', state_reason=%s, decided_by=%s, decided_at=now() WHERE id=%s RETURNING *",
                         (reason, actor, decision_id)).fetchone()
        store.audit(db, actor, 'REJECT', 'cockpit decision', decision_id, {'state': d['state']}, {'state': 'REJECTED'}, reason)
    return store.clean(row)


# ---------- the loop ----------

_LAST: dict = {'tick': 0.0, 'live': 0.0}


def _alert(db, severity: str, title: str, body: str, refs: dict) -> None:
    try:
        from .. import alerts
        alerts.enqueue(db, 'TRADING', severity, title, body, refs)
    except Exception:  # noqa: BLE001 - never stop the loop for an alert
        pass


def _no_new_bar(db, w: dict) -> bool:
    """True when no bar newer than the watch's last decided bar can have closed (1.40.6). The loop runs every minute but a
    new H1 bar closes once an hour: the full view (every formula on 3 000 bars, about 7 s of CPU in the web process) was
    computed 59 times an hour for nothing and slowed every screen. One indexed lookup decides; when it cannot (no
    decided bar yet) the view is computed as before."""
    if not w.get('last_bar'):
        return False
    r = db.execute("SELECT max(bar_time) AS t FROM md_bars WHERE account_id=%s AND broker_symbol=%s AND timeframe IN (%s, 'M1')",
                   (str(w['account_id']), w['broker_symbol'], w['timeframe'])).fetchone()
    latest = r['t'] if r else None
    return latest is None or latest < w['last_bar'] + timedelta(minutes=TF_MINUTES.get(w['timeframe'], 60))


def decide_watch(db, w: dict, cfg: dict, auto: bool = True) -> dict | None:
    """The Brain on the watch's last closed bar; recorded once per bar. Returns the decision row or None (no new bar)."""
    if _no_new_bar(db, w):
        return None
    v = view(db, account_id=w['account_id'], symbol=w['broker_symbol'], tf=w['timeframe'], include_candidates=w['include_candidates'],
             manual=w['kinds'] if w['pick'] == 'MANUAL' else None, trade_account_id=w['trade_account_id'], risk_pct=float(w['risk_pct']))
    if 'last_bar' not in v:
        return None
    bar_time = datetime.fromisoformat(v['last_bar'])
    if w['last_bar'] and bar_time <= w['last_bar']:
        return None
    b = v['brain']
    why = {k: b.get(k) for k in ('why', 'contributions', 'counterfactual', 'meta', 'portfolio', 'agreement', 'baseline_p', 'edge_p', 'research_only',
                                  'independent_views', 'size_multiplier', 'confidence')}
    why['views'] = [{k: x.get(k) for k in ('kind', 'side', 'p', 'weight', 'active', 'mute', 'status')} for x in b.get('views', [])]
    state = 'SKIPPED'
    reason = '; '.join(b.get('why') or [])
    if b['decision'] == 'TAKE':
        if w['mode'] == 'SHOW' or b.get('research_only'):
            state = 'SHOWN'
        elif w['mode'] == 'ASK':
            state = 'PENDING'
        else:
            blockers = _auto_blockers(db, dict(w), cfg)
            active = [x for x in b.get('views', []) if x.get('active')]
            if any(x['status'] != 'PRODUCTION' for x in active):
                blockers.append('a view on this decision is not in Production')
            if not auto:
                blockers.append('the trading runtime is paused: AUTO waits, the plan is held for approval')
            state = 'PENDING' if blockers else 'AUTO'
            reason = '; '.join(blockers) if blockers else 'AUTO'
    plan_ = v.get('plan') or {}
    expires = datetime.fromisoformat(plan_['valid_until']) if plan_.get('valid_until') else None
    row = db.execute("""INSERT INTO cockpit_decisions(id, watch_id, bar_time, decision, side, p_final, edge_r, plan, why, state, state_reason, expires_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (watch_id, bar_time) DO NOTHING RETURNING *""",
                     (uuid4(), w['id'], bar_time, b['decision'], b.get('side'), b.get('p'), plan_.get('expected_r'), Jsonb(plan_),
                      Jsonb(why), 'PENDING' if state == 'AUTO' else state, reason[:2000], expires)).fetchone()
    db.execute('UPDATE cockpit_watches SET last_bar=%s WHERE id=%s', (bar_time, w['id']))
    if not row:
        return None
    sym = f"{w['broker_symbol']} {w['timeframe']}"
    if b['decision'] == 'TAKE':
        truth.record_live(db, account_id=w['account_id'], symbol=w['broker_symbol'], tf=w['timeframe'], bar_time=bar_time, side=b['side'],
                          p=float(b['p']), cfg=cfg, watch_id=w['id'], sl_atr=plan_.get('sl_atr'), tp1_atr=plan_.get('tp1_atr'), tp2_atr=plan_.get('tp2_atr'))
        if state == 'AUTO':
            try:
                orders = _place(db, w['updated_by'], dict(row), dict(w))
                db.execute("UPDATE cockpit_decisions SET state='PLACED', state_reason='AUTO', orders=%s, decided_by=%s, decided_at=now() WHERE id=%s",
                           ([UUID(str(o['id'])) for o in orders], f"auto ({w['updated_by']})", row['id']))
                _alert(db, 'INFO', f"Cockpit AUTO placed {b['side']} {sym}", f"p {b['p']} · plan {plan_.get('entry')} SL {plan_.get('sl')} "
                       f"TP1 {plan_.get('tp1')} TP2 {plan_.get('tp2')}", {'symbol': w['broker_symbol']})
            except HTTPException as exc:
                db.execute("UPDATE cockpit_decisions SET state='FAILED', state_reason=%s WHERE id=%s", (str(exc.detail)[:2000], row['id']))
        elif state == 'PENDING':
            _alert(db, 'WARNING', f"Cockpit: approve {b['side']} {sym}?", f"p {b['p']} · entry {plan_.get('entry')} SL {plan_.get('sl')} "
                   f"TP1 {plan_.get('tp1')} TP2 {plan_.get('tp2')} · {reason}", {'symbol': w['broker_symbol']})
        else:
            _alert(db, 'INFO', f"Cockpit signal {b['side']} {sym}", f"p {b['p']} · entry {plan_.get('entry')} SL {plan_.get('sl')} TP1 {plan_.get('tp1')}",
                   {'symbol': w['broker_symbol']})
    # formula-level live truth: every proven view that acted on this bar
    for x in b.get('views', []):
        if x.get('side') and x.get('cell_id') and x.get('status') in truth.EXECUTABLE and x.get('p') is not None:
            truth.record_live(db, account_id=w['account_id'], symbol=w['broker_symbol'], tf=w['timeframe'], bar_time=bar_time, side=x['side'],
                              p=float(x['p']), cfg=cfg, cell_id=x['cell_id'])
    return dict(row)


def _tp1_alerts(db) -> int:
    n = 0
    for d in db.execute("SELECT d.*, w.account_id, w.broker_symbol, w.timeframe FROM cockpit_decisions d JOIN cockpit_watches w ON w.id=d.watch_id "
                        "WHERE d.state='PLACED' AND (d.outcome IS NULL OR NOT (d.outcome ? 'tp1_at')) AND d.created_at > now() - interval '30 days'").fetchall():
        p = d['plan'] or {}
        if not p.get('tp1'):
            continue
        rows = db.execute("SELECT bar_time, high, low FROM md_bars WHERE account_id=%s AND broker_symbol=%s AND bar_time > %s AND complete "
                          "AND timeframe IN ('M1', %s) ORDER BY bar_time LIMIT 5000", (d['account_id'], d['broker_symbol'], d['bar_time'], d['timeframe'])).fetchall()
        tp1, sl = Decimal(p['tp1']), Decimal(p['sl'])
        for r in rows:
            hi, lo = Decimal(str(r['high'])), Decimal(str(r['low']))
            if (p['side'] == 'BUY' and lo <= sl) or (p['side'] == 'SELL' and hi >= sl):
                db.execute('UPDATE cockpit_decisions SET outcome=%s WHERE id=%s', (Jsonb({'tp1_at': None, 'sl_at': r['bar_time'].isoformat()}), d['id']))
                break
            if (p['side'] == 'BUY' and hi >= tp1) or (p['side'] == 'SELL' and lo <= tp1):
                db.execute('UPDATE cockpit_decisions SET outcome=%s WHERE id=%s', (Jsonb({'tp1_at': r['bar_time'].isoformat()}), d['id']))
                if p.get('partial') and len((p.get('size') or {}).get('legs') or []) > 1:
                    _alert(db, 'WARNING', f"TP1 reached on {d['broker_symbol']} {d['timeframe']}: move the second leg's stop to entry",
                           f"Entry {p['entry']} · the order engine does not amend a filled order's protective stop yet: do it in Execution › Orders.",
                           {'symbol': d['broker_symbol']})
                n += 1
                break
    return n


def tick(now: datetime, *, force: bool = False, auto: bool = True) -> dict:
    """The cockpit's loop step (called by the runtime cycle). Throttled: watches once a minute, live truth every 5 minutes."""
    out = {'decisions': 0, 'expired': 0, 'resolved': 0, 'drift': 0, 'tp1': 0, 'errors': []}
    mono = _time.monotonic()
    if not force and mono - _LAST['tick'] < 60:
        return out
    _LAST['tick'] = mono
    with store.transaction('read') as db:
        cfg = truth.settings(db)
        ws = [dict(r) for r in db.execute("SELECT * FROM cockpit_watches WHERE status='ACTIVE'").fetchall()]
    for w in ws:
        try:
            with store.transaction('write') as db:
                if decide_watch(db, w, cfg, auto=auto):
                    out['decisions'] += 1
        except Exception as exc:  # noqa: BLE001 - one watch never stops the others
            log.exception('Cockpit watch %s failed', w['id'])
            out['errors'].append(f"{w['broker_symbol']} {w['timeframe']}: {type(exc).__name__}: {exc}"[:300])
    with store.transaction('write') as db:
        out['expired'] = len(db.execute("UPDATE cockpit_decisions SET state='EXPIRED', state_reason='not approved in time' "
                                        "WHERE state='PENDING' AND expires_at IS NOT NULL AND expires_at < %s RETURNING id", (now,)).fetchall())
    if force or mono - _LAST['live'] >= 300:
        _LAST['live'] = mono
        try:
            with store.transaction('write') as db:
                out['resolved'] = truth.resolve_live(db, cfg)
                out['drift'] = len(truth.drift(db, cfg))
                out['tp1'] = _tp1_alerts(db)
        except Exception as exc:  # noqa: BLE001
            log.exception('Live truth failed')
            out['errors'].append(f'live truth: {type(exc).__name__}: {exc}'[:300])
    try:
        if force:   # a person's "run now" never starts the nightly research run as a side effect
            return out
        with store.transaction('read') as db:
            start = truth.due(db, now)
        if start:
            truth.start_background('NIGHTLY', 'factory')
    except Exception as exc:  # noqa: BLE001
        out['errors'].append(f'nightly run: {type(exc).__name__}: {exc}'[:300])
    return out
