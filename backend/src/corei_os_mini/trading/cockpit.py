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
1.47.0 (DEC-211, Part 2 · Decision safety and dispatch):
  plan identity                 every decision stores what it was made for: the watch revision, the source account and
                                symbol, the timeframe, the instrument, the account and the Paper or Broker book its
                                orders go to, the risk % and the pick. A material edit of the watch supersedes its
                                open plans, with the reason.
  admit(db, d, w, now)          the ONE check before any plan is placed — a person's approval and AUTO alike, under the
                                watch and decision locks: state, validity, bar age, watch state and revision, account
                                and book, and the common pre-trade checks every route shares (checks.common).
  manual buttons                "Decide now" and "Run the loop now" evaluate only; they never place.
  size                          from the equity, positions and limits of the exact account AND book, with the time of
                                the valuation; no size when a holding of that book cannot be valued.
  history                       cockpit_decision_events: every change of a plan appended with actor, reason and orders.
Must never: place a plan that admit() refuses, or from a manual evaluation; place an order outside oms.place (risk and kill switches always decide), execute a research-only decision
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


def open_positions(db, account_id, book: str | None = None) -> list[dict]:
    """Open positions of the account; of one book (PAPER or BROKER) when given — a Paper book's positions are not the
    Broker book's risk (1.47.0, RK-01)."""
    if not account_id:
        return []
    rows = db.execute("""SELECT p.quantity, i.symbol, i.base_currency, i.quote_currency, i.asset_class FROM pf_positions p
                         JOIN cfg_instruments i ON i.id=p.instrument_id WHERE p.account_id=%s AND p.quantity <> 0
                          AND (%s::text IS NULL OR p.mode=%s)""", (str(account_id), book, book)).fetchall()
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
    book = account.get('book') or 'PAPER'
    eq = pf.equity(db, account['id'], book)      # 1.47.0 (RK-01): this book's equity, not the whole account's
    valued_at = db.execute('SELECT now() AS t').fetchone()['t']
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
    # The prices the book's holdings are valued at: how old is the oldest (a stale valuation is said, and by the setting
    # "stale valuation" either only warned about or refused).
    marks = [p['mark_at'] for p in pf.positions(db, account['id'], mode=book) if p.get('mark_at')]
    oldest = min(marks) if marks else None
    age_min = (valued_at - oldest).total_seconds() / 60 if oldest else None
    max_age = int(cfg.get('valuation_max_age_min', 60))
    stale = bool(max_age and age_min is not None and age_min > max_age)
    refuse_stale = stale and cfg.get('valuation_stale', 'WARN') == 'REFUSE'
    if stale:
        notes.append(f"the {book.lower()} book's valuation uses a price {age_min:.0f} min old (limit {max_age}; oldest {oldest:%d %b %H:%M} UTC): "
                     + ('size not computed — check Market data › Feeds, or Cockpit › Settings › Plan › stale valuation' if refuse_stale
                        else 'the size may be slightly off — check Market data › Feeds'))
    if refuse_stale:
        qty = Decimal(0)
    elif not eq.get('complete', True):
        # A holding of this book that cannot be valued makes its equity unknown: no size on a guess.
        missing = ', '.join(eq.get('missing_fx') or []) or 'a price'
        notes.append(f"{len(eq.get('unvalued') or []) or 'some'} holding(s) of the {book.lower()} book cannot be valued (missing {missing}): "
                     'size not computed — Portfolio › Positions shows which')
        qty = Decimal(0)
    elif rate is None:
        notes.append(f'no {size_ccy}→{ccy} rate: size not computed')
        qty = Decimal(0)
    elif per_unit <= 0:
        qty = Decimal(0)
    else:
        qty = _q(risk_money / per_unit, step)
    from . import risk as rk
    # 1.47.0 (RK-01): what this book already holds in this instrument counts against a position limit — the room left,
    # not the whole limit. (The order engine's risk check stays the authority when the orders are placed.)
    held_row = db.execute('SELECT quantity FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s',
                          (str(account['id']), str(instrument['id']), book)).fetchone() if instrument.get('id') else None
    held_qty = Decimal(str(held_row['quantity'])) if held_row else Decimal(0)
    for lim in rk.limits(db):
        if not lim.get('enabled', True) or lim['kind'] not in ('MAX_ORDER_QTY', 'MAX_POSITION_QTY'):
            continue
        if lim['scope'] == 'FIRM' or (lim['scope'] == 'ACCOUNT' and str(lim['target_id']) == str(account['id'])) or \
                (lim['scope'] == 'INSTRUMENT' and instrument.get('id') and str(lim['target_id']) == str(instrument['id'])):
            cap = Decimal(str(lim['value']))
            if lim['kind'] == 'MAX_POSITION_QTY' and lim['scope'] != 'FIRM' and held_qty:
                room = max(cap - (held_qty if side == 'BUY' else -held_qty), Decimal(0))
                if qty > room:
                    qty = _q(room, step)
                    notes.append(f"cut to {room.normalize()}: the {book.lower()} book already holds {held_qty.normalize()} of the "
                                 f"{cap.normalize()} max position qty ({lim['scope'].lower()})")
                continue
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
    out['size'] = {'account': account['code'], 'account_id': str(account['id']), 'book': book, 'valued_at': valued_at.isoformat(),
                   'valuation': {'complete': bool(eq.get('complete', True)), 'holdings': len(marks), 'oldest_price_at': oldest.isoformat() if oldest else None,
                                 'stale': stale}, 'held': str(held_qty.normalize()),
                   'currency': ccy, 'equity': str(equity), 'risk_pct': risk_pct, 'multiplier': round(multiplier, 3),
                   'risk_money': str(risk_money.quantize(Decimal('0.01'))), 'quantity': str(qty.normalize()) if qty else '0',
                   'legs': [{'quantity': str(leg1.normalize()), 'take_profit': out['tp1']}] * bool(leg1) +
                           [{'quantity': str(leg2.normalize()), 'take_profit': out['tp2']}] * bool(leg2),
                   'notional': str((qty * entry_p * contract * (rate or Decimal(0))).quantize(Decimal('0.01'))), 'notes': notes}
    return out


def view(db, *, account_id, symbol: str, tf: str, include_candidates: bool = False, manual: list[str] | None = None,
         trade_account_id=None, risk_pct: float | None = None, chart_bars: int = 300, order_mode: str | None = None) -> dict:
    cfg = truth.settings(db)
    book = order_mode if order_mode in ('PAPER', 'BROKER') else 'PAPER'   # the book the orders would go to (a watch's order mode)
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
        trade_account = {**dict(ta), 'book': book} if ta else None
    dec = brain.decide(views_all=views_all, series=series, bar_index=bar_index, ctx_now=ctx_now, cfg=cfg, instrument=instrument,
                       open_positions=open_positions(db, trade_account_id, book), include_candidates=include_candidates, manual=manual)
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
            # 1.47.0 (SG-02): the open plans of this watch were made for the watch as it was. A change of what they were
            # made for (account, book, symbol, timeframe, risk %, pick) closes them, with the reason, in this transaction.
            diff = [k for k in MATERIAL if before[k] != after[k]]
            if diff:
                why = f"WATCH_CHANGED: {actor} changed the watch ({', '.join(diff).replace('_', ' ')}): {data.reason}"
                for d in db.execute("UPDATE cockpit_decisions SET state='SUPERSEDED', state_reason=%s WHERE watch_id=%s AND state IN ('SHOWN', 'PENDING') "
                                    'RETURNING *', (why[:2000], watch_id)).fetchall():
                    event(db, dict(d), 'SUPERSEDED', actor, why, state='SUPERSEDED', detail={'watch_version': after['version'], 'changed': diff})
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

OPEN_STATES = ('SHOWN', 'PENDING')
# What a plan was made for. A change of any of these on the watch makes its open plans describe something else.
MATERIAL = ('account_id', 'broker_symbol', 'timeframe', 'trade_account_id', 'order_mode', 'risk_pct', 'pick', 'kinds', 'include_candidates')
MANUAL_HOLD = 'evaluated by hand: evaluating never places — approve the plan to place it'
PAUSED_HOLD = 'the trading runtime is paused: AUTO waits, the plan is held for approval'


def _now() -> datetime:
    return datetime.now(UTC)


def decisions(db, state: str | None = None, limit: int = 200) -> list[dict]:
    rows = db.execute("""SELECT d.*, COALESCE(d.broker_symbol, w.broker_symbol) AS broker_symbol, COALESCE(d.timeframe, w.timeframe) AS timeframe,
                                w.mode, w.status AS watch_status, w.version AS watch_version_now,
                                COALESCE(d.trade_account_id, w.trade_account_id) AS trade_account_id, a.code AS trade_account_code
                         FROM cockpit_decisions d JOIN cockpit_watches w ON w.id=d.watch_id
                         LEFT JOIN cfg_accounts a ON a.id=COALESCE(d.trade_account_id, w.trade_account_id)
                         WHERE (%s::text IS NULL OR d.state=%s) ORDER BY d.created_at DESC LIMIT %s""", (state, state, limit)).fetchall()
    return [store.clean(r) for r in rows]


def event(db, d: dict, name: str, actor: str, reason: str = '', *, state: str | None = None, detail: dict | None = None,
          orders: list | None = None) -> None:
    """One line of a plan's history, in the caller's transaction (EX-09). Never updated."""
    db.execute('INSERT INTO cockpit_decision_events(decision_id, event, state, actor, reason, detail, orders, tenant_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
               (d['id'], name, state or d.get('state'), actor, (reason or '')[:2000], Jsonb(detail or {}),
                [UUID(str(o)) for o in orders or []], d.get('tenant_id')))


def order_note(db, order: dict, name: str, reason: str) -> None:
    """Called by the order engine when an order that came from a plan is refused at sending (ORDER_REFUSED) or ends with
    its lifetime (ORDER_ENDED): the plan's history then tells what became of its orders, not only that they were placed."""
    origin = order.get('ticket_origin') or {}
    if isinstance(origin, str):
        import json
        origin = json.loads(origin or '{}')
    if origin.get('kind') != 'COCKPIT' or not origin.get('decision_id'):
        return
    d = db.execute('SELECT id, state, tenant_id FROM cockpit_decisions WHERE id=%s', (origin['decision_id'],)).fetchone()
    if d:
        event(db, dict(d), name, 'order engine', reason, orders=[order['id']], detail={'leg': origin.get('leg'), 'order_state': order.get('state')})


def history(db, decision_id) -> list[dict]:
    rows = db.execute('SELECT id, at, event, state, actor, reason, detail, orders FROM cockpit_decision_events WHERE decision_id=%s ORDER BY id',
                      (str(decision_id),)).fetchall()
    return [store.clean(r) for r in rows]


def _identity(db, w: dict) -> dict:
    ins = db.execute("""SELECT p.instrument_id FROM md_collection_plans p WHERE p.account_id=%s AND p.broker_symbol=%s AND p.instrument_id IS NOT NULL
                        ORDER BY p.created_at LIMIT 1""", (str(w['account_id']), w['broker_symbol'])).fetchone()
    return {'watch_version': w['version'], 'source_account_id': w['account_id'], 'broker_symbol': w['broker_symbol'], 'timeframe': w['timeframe'],
            'instrument_id': ins['instrument_id'] if ins else None, 'trade_account_id': w['trade_account_id'], 'order_mode': w['order_mode'],
            'risk_pct': w['risk_pct'], 'pick': {'pick': w['pick'], 'kinds': list(w['kinds'] or []), 'include_candidates': bool(w['include_candidates'])}}


def changed_since(d: dict, w: dict) -> list[str]:
    """What the watch is now that the plan was not made for, in plain words. Empty: the plan still describes it."""
    if d.get('watch_version') is None:
        return ['it was made before plan identity was recorded']
    out = [label for dk, wk, label in (('source_account_id', 'account_id', 'data source account'), ('broker_symbol', 'broker_symbol', 'symbol'),
                                       ('timeframe', 'timeframe', 'timeframe'), ('trade_account_id', 'trade_account_id', 'account the orders go to'),
                                       ('order_mode', 'order_mode', 'Paper or Broker book'))
           if str(d.get(dk) or '') != str(w.get(wk) or '')]
    if d.get('risk_pct') is not None and Decimal(str(d['risk_pct'])) != Decimal(str(w['risk_pct'])):
        out.append('risk %')
    pk = d.get('pick') or {}
    if (pk.get('pick'), list(pk.get('kinds') or []), bool(pk.get('include_candidates'))) != (w['pick'], list(w['kinds'] or []), bool(w['include_candidates'])):
        out.append('pick of formulas')
    return out


def bar_age(bar_time: datetime, tf: str, now: datetime) -> float:
    """How many bars of this timeframe have passed since the plan's bar closed (0 = it has just closed)."""
    step = timedelta(minutes=TF_MINUTES.get(tf, 60))
    return (now - (bar_time + step)) / step


def admit(db, d: dict, w: dict | None, now: datetime, cfg: dict, actor: str | None = None) -> list[str]:
    """Every reason this plan may not be placed now; empty means place. The ONE check for a person's approval and for
    AUTO (SG-01, SG-02, D11), called with the watch row and the decision row locked. Each reason starts with a code:
    EXPIRED, OLD_BAR (final: the plan is out of date), WATCH_CHANGED, SIZE_BASIS, NO_WATCH (final: superseded),
    WATCH_PAUSED, NO_TRADE_ACCOUNT, NO_INSTRUMENT, PERMISSION (`actor` — the approver, or the person an AUTO watch acts
    for — may not trade this account, market or size now) and the shared pre-trade checks (not final: it may pass later,
    or for another person)."""
    if d['decision'] != 'TAKE':
        return [f"NOT_A_TRADE: the Brain said {d['decision']}: nothing to place"]
    if d['state'] not in OPEN_STATES:
        return [f"NOT_OPEN: this decision is {d['state'].lower()}"]
    if (d['why'] or {}).get('research_only'):
        return ['RESEARCH_ONLY: a research-only decision (candidates or a manual pick) is never executed']
    if not w:
        return ['NO_WATCH: its watch no longer exists']
    why: list[str] = []
    tf = d.get('timeframe') or w['timeframe']
    if d['expires_at'] and d['expires_at'] <= now:
        why.append(f"EXPIRED: the plan was valid until {d['expires_at']:%d %b %H:%M} UTC")
    age, limit = bar_age(d['bar_time'], tf, now), int(cfg.get('max_bar_age', 2))
    if age > limit:
        why.append(f"OLD_BAR: the plan was made on the {tf} bar that closed {d['bar_time'] + timedelta(minutes=TF_MINUTES.get(tf, 60)):%d %b %H:%M} UTC, "
                   f'{age:.1f} bars ago (limit {limit}; Cockpit › Settings › Plan)')
    diff = changed_since(d, w)
    if diff:
        why.append('WATCH_CHANGED: the watch was changed after this plan was made (' + ', '.join(diff) + '); the plan no longer describes it')
    size = (d['plan'] or {}).get('size') or {}
    if not diff and size.get('account_id') and (str(size['account_id']) != str(w['trade_account_id'] or '') or size.get('book') != w['order_mode']):
        why.append('SIZE_BASIS: the size was computed for another account or book than the orders would go to')
    if w['status'] != 'ACTIVE':
        why.append('WATCH_PAUSED: the watch is paused; nothing is placed from a paused watch — resume it and let it decide again')
    if not w['trade_account_id']:
        why.append('NO_TRADE_ACCOUNT: choose the account the orders go to on this watch first')
    if why:
        return why   # an out-of-date plan needs no price check
    from . import checks, common as cm
    ins = cm.instrument(db, d['instrument_id']) if d.get('instrument_id') else None
    if not ins:
        return ['NO_INSTRUMENT: the collection plan of this symbol has no instrument: map it in Market data first']
    if actor:
        # Asked here, with the reason on the plan's record, instead of surfacing as an error from the order engine. The
        # order engine asks again for every leg.
        from ..access import people as _people
        from . import oms
        legs = ((d['plan'] or {}).get('size') or {}).get('legs') or []
        try:
            oms.require_trading_account(db, actor, w['trade_account_id'])
            _people.org_may_place(db, w['trade_account_id'])
            _people.person_may_place(db, actor, w['trade_account_id'], d['instrument_id'], quantity=sum((Decimal(str(x['quantity'])) for x in legs), Decimal(0)),
                                     price=None, at=now)
        except HTTPException as exc:
            return [f'PERMISSION: {actor} may not place this plan now — {exc.detail}']
    q = cm.quote(db, w['trade_account_id'], d['instrument_id'], (w['account_id'], w['broker_symbol']))
    platform = (db.execute('SELECT c.platform FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                           (str(w['trade_account_id']),)).fetchone() or {}).get('platform') or ''
    return checks.common(db, q=q, now=now, cfg=cm.settings(db), market=ins.get('market'), platform=platform, asset_class=ins.get('asset_class') or '',
                         instrument_id=d['instrument_id'], symbol=ins.get('symbol') or w['broker_symbol'], base_currency=ins.get('base_currency'),
                         quote_currency=ins.get('quote_currency'), atr=(d['plan'] or {}).get('atr'))


def _refuse(db, d: dict, actor: str, reasons: list[str]) -> str | None:
    """Record why a plan was not placed. A plan that can never be placed again is closed: EXPIRED (out of date) or
    SUPERSEDED (the watch is no longer what it was made for). Returns the new state, or None when it stays open."""
    text = '; '.join(reasons)[:2000]
    final = 'EXPIRED' if any(r.startswith(('EXPIRED:', 'OLD_BAR:')) for r in reasons) else \
        'SUPERSEDED' if any(r.startswith(('WATCH_CHANGED:', 'SIZE_BASIS:', 'NO_WATCH:')) for r in reasons) else None
    if final:
        db.execute('UPDATE cockpit_decisions SET state=%s, state_reason=%s WHERE id=%s', (final, text, d['id']))
    event(db, d, final or 'REFUSED', actor, text, state=final or d['state'])
    return final


def _place(db, actor: str, d: dict) -> list[dict]:
    """The plan's legs through the order engine, for the account, book and instrument the plan was made for. All legs or
    none: a leg that raises takes the earlier legs back with it (savepoint)."""
    from . import oms, risk as rk
    p = d['plan'] or {}
    size = p.get('size') or {}
    legs = size.get('legs') or []
    if not legs:
        raise HTTPException(409, 'The plan has no size: ' + '; '.join(size.get('notes') or [size.get('note') or 'quantity 0']))
    out = []
    with db.transaction():
        rk.lock_book(db, str(d['trade_account_id']), d['order_mode'])
        for n, leg in enumerate(legs, start=1):
            o = oms.place(db, account_id=d['trade_account_id'], instrument_id=d['instrument_id'], side=p['side'], quantity=Decimal(leg['quantity']),
                          order_type=p.get('order_type') or 'MARKET', limit_price=Decimal(p['entry']) if p.get('order_type') == 'LIMIT' else None,
                          stop_loss=Decimal(p['sl']), take_profit=Decimal(leg['take_profit']), mode=d['order_mode'], seed=f"cockpit:{d['id']}:{n}",
                          actor=actor, source='COCKPIT', ticket_origin={'kind': 'COCKPIT', 'decision_id': str(d['id']), 'leg': n},
                          good_till=d.get('order_expires_at'))   # EX-07: the order ends with its plan unless the setting says otherwise
            store.audit(db, actor, 'PLACE_ORDER', 'order', o['id'], None, o, f"cockpit decision {d['id']} leg {n}")
            out.append(o)
    return out


def _record_placed(db, d: dict, orders: list[dict], actor: str, reason: str) -> dict:
    """The decision after its legs went to the order engine: PLACED (all accepted), PLACED with a PARTIAL event (some
    refused by risk), or FAILED (every leg refused). The orders are linked either way."""
    refused = [o for o in orders if o['state'] == 'REJECTED']
    state = 'FAILED' if len(refused) == len(orders) else 'PLACED'
    said = lambda r: r if isinstance(r, str) else '; '.join(str(x) for x in r or [])   # noqa: E731 - stored as JSON text or a list
    why = '; '.join(f"leg {n}: {said(o.get('reasons')) or 'refused'}" for n, o in enumerate(orders, start=1) if o['state'] == 'REJECTED')[:1800]
    text = reason if not refused else (f'{len(refused)} of {len(orders)} leg(s) refused — ' + why)
    ids = [UUID(str(o['id'])) for o in orders]
    row = db.execute('UPDATE cockpit_decisions SET state=%s, state_reason=%s, orders=%s, decided_by=%s, decided_at=now() WHERE id=%s RETURNING *',
                     (state, text[:2000], ids, actor, d['id'])).fetchone()
    from . import oms
    told = oms.outcomes(orders)   # 1.48.0 (EX-05): per order and in one line; never "placed" when every order was refused
    event(db, d, 'FAILED' if state == 'FAILED' else 'PARTIAL' if refused else 'PLACED', actor, text, state=state, orders=ids,
          detail={'legs': [{'order_id': str(o['id']), 'state': o['state'], 'quantity': str(o['quantity'])} for o in orders], 'outcome': told['text']})
    return {**dict(row), 'result': told}   # 'outcome' is the plan's own column (what the market did later)


def approve(actor: str, decision_id: UUID, reason: str) -> dict:
    refused: list[str] = []
    with store.transaction('write') as db:
        head = db.execute('SELECT watch_id FROM cockpit_decisions WHERE id=%s', (decision_id,)).fetchone()
        if not head:
            raise HTTPException(404, 'Decision not found.')
        # Lock order everywhere: the watch, then the decision. An edit of the watch and an approval cannot interleave.
        w = db.execute('SELECT * FROM cockpit_watches WHERE id=%s FOR UPDATE', (head['watch_id'],)).fetchone()
        d = dict(db.execute('SELECT * FROM cockpit_decisions WHERE id=%s FOR UPDATE', (decision_id,)).fetchone())
        refused = admit(db, d, dict(w) if w else None, _now(), truth.settings(db), actor)
        if refused and refused[0].startswith(('NOT_A_TRADE:', 'NOT_OPEN:', 'RESEARCH_ONLY:')):
            raise HTTPException(409, refused[0].split(': ', 1)[1][:1].upper() + refused[0].split(': ', 1)[1][1:] + '.')
        if refused:
            _refuse(db, d, actor, refused)
        else:
            event(db, d, 'ATTEMPTED', actor, reason)
            orders = _place(db, actor, d)
            row = _record_placed(db, d, orders, actor, reason)
            store.audit(db, actor, 'APPROVE', 'cockpit decision', decision_id, {'state': d['state']}, {'state': row['state']}, reason)
    if refused:   # raised after the refusal is on record (a raise inside would undo it)
        raise HTTPException(403 if refused[0].startswith('PERMISSION:') else 409, 'Not placed: ' + '; '.join(refused))
    if d['order_mode'] == 'BROKER':
        from . import execution
        execution.dispatch_soon()
    return {**store.clean(row), 'placed': [store.clean(o) for o in orders]}


def reject(actor: str, decision_id: UUID, reason: str) -> dict:
    with store.transaction('write') as db:
        d = db.execute('SELECT * FROM cockpit_decisions WHERE id=%s FOR UPDATE', (decision_id,)).fetchone()
        if not d:
            raise HTTPException(404, 'Decision not found.')
        if d['state'] not in OPEN_STATES:
            raise HTTPException(409, f"This decision is {d['state'].lower()}.")
        row = db.execute("UPDATE cockpit_decisions SET state='REJECTED', state_reason=%s, decided_by=%s, decided_at=now() WHERE id=%s RETURNING *",
                         (reason, actor, decision_id)).fetchone()
        event(db, dict(d), 'REJECTED', actor, reason, state='REJECTED')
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


def decide_watch(db, w: dict, cfg: dict, auto: bool = True, *, now: datetime | None = None, hold: str | None = None,
                 manual: bool = False) -> dict | None:
    """The Brain on the watch's last closed bar; recorded once per bar. Returns the decision row or None (no new bar).
    1.47.0: the watch is read again under its lock, so the decision is made for the watch as it is now and an edit
    cannot slip between; the plan stores what it was made for; a decision on a bar older than max_bar_age bars is
    recorded as out of date and never placed (SG-01); AUTO places only through admit(); `auto=False` (the runtime is
    paused, or a person pressed a button: `hold` says which) evaluates and holds the plan — it never places (SG-03).
    `now` is used only for age and expiry; the decision itself is made on the closed bar."""
    now = now or _now()
    row_w = db.execute('SELECT * FROM cockpit_watches WHERE id=%s FOR UPDATE', (w['id'],)).fetchone()
    if not row_w or (row_w['status'] != 'ACTIVE' and not manual):
        return None   # removed or paused since the loop read it
    w = dict(row_w)
    if _no_new_bar(db, w):
        return None
    v = view(db, account_id=w['account_id'], symbol=w['broker_symbol'], tf=w['timeframe'], include_candidates=w['include_candidates'],
             manual=w['kinds'] if w['pick'] == 'MANUAL' else None, trade_account_id=w['trade_account_id'], risk_pct=float(w['risk_pct']),
             order_mode=w['order_mode'])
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
    age, limit = bar_age(bar_time, w['timeframe'], now), int(cfg.get('max_bar_age', 2))
    if b['decision'] == 'TAKE':
        if age > limit:
            # The newest stored bar is old (a quiet feed, a restart, a slow loop): the decision is kept for the record
            # and for live truth, but it is not a plan anyone may place.
            state = 'EXPIRED'
            reason = f"OLD_BAR: decided on a {w['timeframe']} bar that closed {age:.1f} bars ago (limit {limit}): recorded, not offered"
        elif w['status'] != 'ACTIVE':
            state, reason = 'SHOWN', 'WATCH_PAUSED: the watch is paused: shown only'
        elif w['mode'] == 'SHOW' or b.get('research_only'):
            state = 'SHOWN'
        elif w['mode'] == 'ASK':
            state = 'PENDING'
        else:
            blockers = _auto_blockers(db, dict(w), cfg)
            active = [x for x in b.get('views', []) if x.get('active')]
            if any(x['status'] != 'PRODUCTION' for x in active):
                blockers.append('a view on this decision is not in Production')
            if not auto:
                blockers.append(hold or PAUSED_HOLD)
            state = 'PENDING' if blockers else 'AUTO'
            reason = '; '.join(blockers) if blockers else 'AUTO'
    plan_ = v.get('plan') or {}
    expires = datetime.fromisoformat(plan_['valid_until']) if plan_.get('valid_until') else None
    ident = _identity(db, w)
    # EX-07: the orders of a plan end when the plan's validity ends, unless Settings › Plan › order lifetime says GTC.
    order_ends = expires if cfg.get('order_lifetime', 'PLAN') == 'PLAN' else None
    row = db.execute("""INSERT INTO cockpit_decisions(id, watch_id, bar_time, decision, side, p_final, edge_r, plan, why, state, state_reason, expires_at,
                                                      watch_version, source_account_id, broker_symbol, timeframe, instrument_id, trade_account_id, order_mode,
                                                      risk_pct, pick, order_expires_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (watch_id, bar_time) DO NOTHING RETURNING *""",
                     (uuid4(), w['id'], bar_time, b['decision'], b.get('side'), b.get('p'), plan_.get('expected_r'), Jsonb(plan_),
                      Jsonb(why), 'PENDING' if state == 'AUTO' else state, reason[:2000], expires, ident['watch_version'], ident['source_account_id'],
                      ident['broker_symbol'], ident['timeframe'], ident['instrument_id'], ident['trade_account_id'], ident['order_mode'],
                      ident['risk_pct'], Jsonb(ident['pick']), order_ends)).fetchone()
    db.execute('UPDATE cockpit_watches SET last_bar=%s WHERE id=%s', (bar_time, w['id']))
    if not row:
        return None
    row = dict(row)
    actor = f"auto ({w['updated_by']})" if state == 'AUTO' else ('cockpit loop' if not manual else 'manual evaluation')
    event(db, row, 'GENERATED', actor, reason, detail={'decision': b['decision'], 'side': b.get('side'), 'mode': w['mode'],
                                                       'bar_age_bars': round(age, 2), 'manual': manual, 'auto_allowed': auto})
    sym = f"{w['broker_symbol']} {w['timeframe']}"
    if b['decision'] == 'TAKE':
        truth.record_live(db, account_id=w['account_id'], symbol=w['broker_symbol'], tf=w['timeframe'], bar_time=bar_time, side=b['side'],
                          p=float(b['p']), cfg=cfg, watch_id=w['id'], sl_atr=plan_.get('sl_atr'), tp1_atr=plan_.get('tp1_atr'), tp2_atr=plan_.get('tp2_atr'))
        if state == 'AUTO':
            refused = admit(db, row, w, now, cfg, w['updated_by'])   # the same check a person's approval passes; AUTO acts for the watch's last editor
            if refused:
                final = _refuse(db, row, actor, refused)
                if not final:
                    db.execute('UPDATE cockpit_decisions SET state_reason=%s WHERE id=%s', (('AUTO did not place: ' + '; '.join(refused))[:2000], row['id']))
                    _alert(db, 'WARNING', f"Cockpit AUTO did not place {b['side']} {sym}", '; '.join(refused)[:1500], {'symbol': w['broker_symbol']})
            else:
                try:
                    event(db, row, 'ATTEMPTED', actor, 'AUTO')
                    orders = _place(db, w['updated_by'], row)
                    done = _record_placed(db, row, orders, f"auto ({w['updated_by']})", 'AUTO')
                    if done['state'] == 'PLACED':
                        _alert(db, 'INFO', f"Cockpit AUTO placed {b['side']} {sym}", f"p {b['p']} · plan {plan_.get('entry')} SL {plan_.get('sl')} "
                               f"TP1 {plan_.get('tp1')} TP2 {plan_.get('tp2')}", {'symbol': w['broker_symbol']})
                    else:
                        _alert(db, 'WARNING', f"Cockpit AUTO: every leg refused, {b['side']} {sym}", done['state_reason'][:1500], {'symbol': w['broker_symbol']})
                except HTTPException as exc:
                    db.execute("UPDATE cockpit_decisions SET state='FAILED', state_reason=%s WHERE id=%s", (str(exc.detail)[:2000], row['id']))
                    event(db, row, 'FAILED', actor, str(exc.detail), state='FAILED')
        elif state == 'PENDING':
            _alert(db, 'WARNING', f"Cockpit: approve {b['side']} {sym}?", f"p {b['p']} · entry {plan_.get('entry')} SL {plan_.get('sl')} "
                   f"TP1 {plan_.get('tp1')} TP2 {plan_.get('tp2')} · {reason}", {'symbol': w['broker_symbol']})
        elif state == 'SHOWN':
            _alert(db, 'INFO', f"Cockpit signal {b['side']} {sym}", f"p {b['p']} · entry {plan_.get('entry')} SL {plan_.get('sl')} TP1 {plan_.get('tp1')}",
                   {'symbol': w['broker_symbol']})
    # formula-level live truth: every proven view that acted on this bar
    for x in b.get('views', []):
        if x.get('side') and x.get('cell_id') and x.get('status') in truth.EXECUTABLE and x.get('p') is not None:
            truth.record_live(db, account_id=w['account_id'], symbol=w['broker_symbol'], tf=w['timeframe'], bar_time=bar_time, side=x['side'],
                              p=float(x['p']), cfg=cfg, cell_id=x['cell_id'])
    return dict(db.execute('SELECT * FROM cockpit_decisions WHERE id=%s', (row['id'],)).fetchone())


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
                db.execute("UPDATE cockpit_decisions SET outcome=COALESCE(outcome, '{}'::jsonb) || %s WHERE id=%s",
                           (Jsonb({'tp1_at': None, 'sl_at': r['bar_time'].isoformat()}), d['id']))
                event(db, dict(d), 'STOP', 'cockpit loop', f"the price reached the stop {p['sl']} on the bar of {r['bar_time']:%d %b %H:%M} UTC before TP1 "
                                                           '(seen on the bar; an exit is only what a fill confirms)')
                break
            if (p['side'] == 'BUY' and hi >= tp1) or (p['side'] == 'SELL' and lo <= tp1):
                db.execute("UPDATE cockpit_decisions SET outcome=COALESCE(outcome, '{}'::jsonb) || %s WHERE id=%s",
                           (Jsonb({'tp1_at': r['bar_time'].isoformat()}), d['id']))
                # 1.48.0 (EX-02): a bar touching TP1 is a market observation. The stop of the open entry is moved by
                # trading.protection once exit FILLS of the first entry confirm it; the alert below remains only for a
                # plan placed before entries were tracked (no legs), where no fill evidence can be linked.
                event(db, dict(d), 'TP1', 'cockpit loop', f"the price reached TP1 {p['tp1']} on the bar of {r['bar_time']:%d %b %H:%M} UTC "
                                                          '(seen on the bar; not an exit until a fill confirms it)')
                tracked = db.execute('SELECT 1 FROM oms_protection_legs WHERE order_id = ANY(%s) LIMIT 1', ([str(o) for o in d['orders'] or []],)).fetchone()
                if not tracked and p.get('partial') and len((p.get('size') or {}).get('legs') or []) > 1:
                    _alert(db, 'WARNING', f"TP1 reached on {d['broker_symbol']} {d['timeframe']}: move the second leg's stop to entry",
                           f"Entry {p['entry']} · the order engine does not amend a filled order's protective stop yet: do it in Execution › Orders.",
                           {'symbol': d['broker_symbol']})
                n += 1
                break
    return n


def tick(now: datetime, *, force: bool = False, auto: bool = True, hold: str | None = None, manual: bool = False) -> dict:
    """The cockpit's loop step (called by the runtime cycle). Throttled: watches once a minute, live truth every 5 minutes.
    auto=False evaluates and holds; nothing is placed (the runtime is paused, or a person ran the loop by hand)."""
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
                if decide_watch(db, w, cfg, auto=auto, now=now, hold=hold, manual=manual):
                    out['decisions'] += 1
        except Exception as exc:  # noqa: BLE001 - one watch never stops the others
            log.exception('Cockpit watch %s failed', w['id'])
            out['errors'].append(f"{w['broker_symbol']} {w['timeframe']}: {type(exc).__name__}: {exc}"[:300])
    with store.transaction('write') as db:
        # 1.47.0: a Shown plan ends with its validity too (it could be approved at any later bar), and each expiry is
        # a line in the plan's history.
        gone = db.execute("UPDATE cockpit_decisions SET state='EXPIRED', state_reason=CASE state WHEN 'PENDING' THEN 'not approved in time' "
                          "ELSE 'its validity ended' END WHERE state IN ('PENDING', 'SHOWN') AND decision='TAKE' AND expires_at IS NOT NULL "
                          'AND expires_at < %s RETURNING *', (now,)).fetchall()
        for d in gone:
            event(db, dict(d), 'EXPIRED', 'cockpit loop', d['state_reason'], state='EXPIRED')
        out['expired'] = len(gone)
    try:   # 1.48.0 (EX-02): the stop after a TP1 that fills confirm; every minute, not with the 5-minute live truth
        from . import protection
        done = protection.run(now)
        out['protection'] = {k: v for k, v in done.items() if k != 'errors'}
        out['errors'] += done['errors']
    except Exception as exc:  # noqa: BLE001
        log.exception('Protection after TP1 failed')
        out['errors'].append(f'protection: {type(exc).__name__}: {exc}'[:300])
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
