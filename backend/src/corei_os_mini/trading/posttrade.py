"""Post-trade (Stage 8): does our record match the broker's, what did trading cost, and what exactly happened.

Why it exists: an order engine's own record is not proof. The broker's record (deals, positions, money) is kept beside
COREI's, every difference is raised as a break and stays visible until a person accepts or clears it (an accepted break is not raised again while its values are the same), and the cost and
speed of execution are measured from the fills themselves.
Purpose:
  book snapshots  the broker's money, positions and working orders, and its deals (once per ticket, matched to COREI
                  orders by tag) — from the MT5 bridge's book, or Upstox's positions, funds and trades;
  reconciliation  per account: broker net positions (COREI's magic number on MT5) against COREI's real (BROKER)
                  positions → POSITION_MISMATCH, MISSING_AT_BROKER, NOT_IN_COREI; broker deals of COREI orders with no
                  COREI fill → FILL_MISSING (every stored deal, whatever its age); deals placed outside COREI →
                  EXTERNAL_TRADE; and, for every account, COREI's positions against the sum of its own fills, both
                  ways (a fill with no position row, a position with no fills) → INTERNAL_POSITION. Money (1.12.0):
                  the broker's balance against the anchor + every broker deal since (trades and money rows: deposits,
                  charges, corrections) + cash movements a person recorded → CASH_MISMATCH; each COREI fill's broker
                  commission and fees against the fee schedule in force → FEE_MISMATCH; a COREI fill with no broker
                  deal after the confirmation window → FILL_UNCONFIRMED. Money rows are never trades. The broker's
                  deals are read from the account's last verified point (pt_verified_intervals), which only moves
                  forward when the broker's history covering it was read. A break stays OPEN until a later run
                  examines the same item and finds it matched (cleared, recorded) or a person accepts or resolves
                  it — an item that merely fell outside what a run read is never cleared. Each run records which
                  datasets it compared (coverage). Optionally the account's kill switch is engaged on a position break.
  TCA             slippage against the arrival price (the side's price when the order was decided), in price, basis
                  points and money; latency submit → fill; fill rate and reject rate; commission — by account,
                  broker, instrument, strategy, hour, side, mode or adapter.
  journal         round trips (flat → flat) per book with entry, exit, P&L, costs, duration and the price's best and
                  worst excursion while open.
  statements      per account and day: fills, quantity, turnover, realised P&L, costs, COREI equity and the broker's.
  audit trail     every order event, searchable, and CSV for each report.
Must never: change a position or an order to make a break disappear (a person adopts or applies with a reason, which
goes through the order engine's own records), hide a break, or treat "not read this time" as "matched".
Dependencies: trading.brokers, trading.oms, trading.portfolio, trading.risk, trading.common, config_store.
Consumers: trading.execution (book snapshots during look-ups, the periodic run), trading_api.
Architectural position: Stage 8, after the portfolio.
"""
from __future__ import annotations

import csv
import io
import json
import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from . import brokers, oms, portfolio, risk
from .common import D, ZERO, fx_rate, instrument, settings, trading_symbol

log = logging.getLogger('corei.posttrade')
POSITION_KINDS = ('POSITION_MISMATCH', 'MISSING_AT_BROKER', 'NOT_IN_COREI')
IST = ZoneInfo('Asia/Kolkata')


def _dec(v) -> Decimal:
    try:
        return Decimal(str(v)) if v not in (None, '') else ZERO
    except (InvalidOperation, ValueError):
        return ZERO


def _known_decimal(value) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- the broker's book ----------

def _deal_time(value, source: str, offset_minutes: int | None = None) -> datetime:
    """A broker deal time in UTC. Upstox sends IST; the MT5 terminal stamps deals on the trade server's clock, so an
    unzoned MT5 time is shifted by the server's offset from UTC (measured per book reply, S-1.4)."""
    if not value:
        return _now()
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return _now()
    if at.tzinfo is None:
        at = at.replace(tzinfo=ZoneInfo('Asia/Kolkata') if source == 'UPSTOX' else timezone(timedelta(minutes=offset_minutes or 0)))
    return at.astimezone(timezone.utc)


def _server_offset(db, account_id, reply: dict) -> int | None:
    """Minutes the MT5 trade server's clock is ahead of UTC: measured from this reply (server_time vs utc_now, to the
    quarter hour) and recorded for the connection; otherwise the connection's last measured offset."""
    from ..broker_session import _offset_minutes
    conn = (db.execute('SELECT connection_id FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone() or {}).get('connection_id')
    measured = _offset_minutes(reply.get('server_time'), reply.get('utc_now')) if reply.get('server_time') and reply.get('utc_now') else None
    if conn and measured is not None:
        db.execute("""INSERT INTO cfg_connection_status(connection_id, state, server_time_offset_ms, updated_at) VALUES (%s,'CONNECTED',%s,now())
                      ON CONFLICT (connection_id) DO UPDATE SET server_time_offset_ms=EXCLUDED.server_time_offset_ms, updated_at=now()""",
                   (str(conn), measured * 60_000))
        return measured
    row = db.execute('SELECT server_time_offset_ms FROM cfg_connection_status WHERE connection_id=%s', (str(conn),)).fetchone() if conn else None
    return int(row['server_time_offset_ms']) // 60_000 if row and row['server_time_offset_ms'] is not None else None


def store_book(account_id, reply: dict, source: str = 'MT5_BRIDGE') -> int:
    """Keep a book reply: one snapshot row, and each deal once (matched to the COREI order by its tag)."""
    with store.transaction('write') as db:
        from . import permissions
        permissions.from_mt5_account(db, account_id, reply.get('account'))
        offset = _server_offset(db, account_id, reply) if source == 'MT5_BRIDGE' else None
        db.execute('INSERT INTO pt_broker_snapshots(account_id, ok, money, positions, orders, source, evidence) VALUES (%s,true,%s,%s,%s,%s,%s)',
                   (str(account_id), Jsonb(reply.get('money') or {}), Jsonb(reply.get('positions') or []), Jsonb(reply.get('orders') or []), source,
                    Jsonb(reply.get('evidence') or _book_evidence(reply, source))))
        orders = db.execute("""SELECT id, broker_tag, broker_order_id FROM oms_orders
                              WHERE account_id=%s AND mode='BROKER' AND created_at > now() - interval '120 days'""",
                            (str(account_id),)).fetchall()
        tags = {r['broker_tag']: r['id'] for r in orders if r['broker_tag']}
        broker_ids = {r['broker_order_id']: r['id'] for r in orders if r['broker_order_id']}
        n = 0
        deals = list(reply.get('deals') or []) + list((reply.get('tagged') or {}).get('deals') or [])
        for d in deals:
            if d.get('ticket') in (None, '', 0, '0'):
                continue
            comment = str(d.get('comment') or '')
            broker_order = str(d.get('order') or '')
            oid = broker_ids.get(broker_order) or next((tags[t] for t in tags if comment.startswith(t)), None)
            at = _deal_time(d.get('time'), source, offset)
            cur = db.execute("""INSERT INTO pt_broker_deals(account_id, ticket, order_ticket, position_id, symbol, side, entry, volume, price, commission, swap, fee,
                                profit, at, comment, magic, order_id, reason, kind) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                ON CONFLICT (account_id, ticket) DO UPDATE SET order_id=COALESCE(pt_broker_deals.order_id, EXCLUDED.order_id), kind=EXCLUDED.kind""",
                             (str(account_id), str(d.get('ticket')), broker_order, str(d.get('position_id') or ''), str(d.get('symbol') or ''),
                              d.get('side') or '?', d.get('entry'), _dec(d.get('volume')), _dec(d.get('price')), _dec(d.get('commission')),
                              _dec(d.get('swap')), _dec(d.get('fee')), _dec(d.get('profit')), at, comment[:64], d.get('magic'), oid, d.get('reason'),
                              # what the deal is: a trade, or a money movement (bridge 1.12.0 sends kind; older bridges: by side)
                              str(d.get('kind') or ('TRADE' if d.get('side') in ('BUY', 'SELL') else 'OTHER'))))
            n += cur.rowcount
        book_late_fills(db, account_id)
        book_broker_exits(db, account_id)
        db.execute("DELETE FROM pt_broker_snapshots WHERE at < now() - interval '90 days'")
        return n


def book_late_fills(db, account_id) -> int:
    """1.48.0 (EX-06): a deal the broker reports under one of COREI's own orders after that order was closed here (resolved
    by a person as not filled, cancelled or expired while the answer was lost) is booked on that order. Deals of orders
    still working are applied by the look-up, as before; each deal counts once (its ticket)."""
    rows = db.execute("""SELECT d.ticket, d.side, d.volume, d.price, d.at, o.id AS oid FROM pt_broker_deals d JOIN oms_orders o ON o.id=d.order_id
                         WHERE d.account_id=%s AND d.kind='TRADE' AND d.at > now() - interval '30 days' AND o.mode='BROKER'
                           AND o.state = ANY(%s) AND d.side=o.side AND o.filled_qty < o.quantity AND d.volume > 0 AND d.price > 0
                           AND NOT EXISTS (SELECT 1 FROM oms_fills f WHERE f.account_id=d.account_id AND f.broker_deal_id=d.ticket)
                         ORDER BY d.at""", (str(account_id), list(oms.LATE))).fetchall()
    n = 0
    for d in rows:
        o = dict(db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (str(d['oid']),)).fetchone())
        if oms.late_fill(db, o, D(d['volume']), D(d['price']), str(d['ticket']), d['at']):
            n += 1
    return n


def book_broker_exits(db, account_id) -> int:
    """Exits the broker made itself on COREI's positions — stop-loss, take-profit, stop-out — are booked as fills of
    the position's own strategy (found through the deal that opened that broker position), so COREI's position closes
    when the broker's does. Deals that cannot be traced to a COREI position stay for reconciliation."""
    magic = int(settings(db).get('broker_magic') or 0)
    rows = db.execute("""SELECT d.* FROM pt_broker_deals d WHERE d.account_id=%s AND d.kind='TRADE' AND d.order_id IS NULL AND d.magic=%s
                           AND d.entry IN ('OUT', 'OUT_BY', 'INOUT') AND d.at > now() - interval '7 days'
                           AND NOT EXISTS (SELECT 1 FROM oms_fills f WHERE f.account_id=d.account_id AND f.broker_deal_id=d.ticket)
                         ORDER BY d.at""", (str(account_id), magic)).fetchall()
    n = 0
    for d in rows:
        opener = db.execute("""SELECT o.id, o.deployment_id, o.instrument_id FROM pt_broker_deals x JOIN oms_orders o ON o.id=x.order_id
                               WHERE x.account_id=%s AND x.position_id=%s AND x.entry='IN' AND x.order_id IS NOT NULL LIMIT 1""",
                            (str(account_id), d['position_id'])).fetchone()
        if not opener:
            continue
        held = D(db.execute('SELECT COALESCE(sum(quantity), 0) AS q FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s '
                            'AND deployment_id IS NOT DISTINCT FROM %s', (str(account_id), str(opener['instrument_id']), 'BROKER',
                                                                          opener['deployment_id'])).fetchone()['q'])
        qty = min(D(d['volume']), abs(held))
        if qty <= 0 or (d['side'] == 'SELL') != (held > 0):
            continue
        _book_fill(db, 'broker', account_id, opener['instrument_id'], opener['deployment_id'], d['side'], qty, D(d['price']), d['ticket'],
                   {'broker_exit': d['reason'] or 'broker', 'ticket': d['ticket'], 'sent': False}, 'PROTECT',
                   # 1.48.0 (EX-02/EX-04): the exit names the entry it closed (the broker position's opening order) and why
                   origin={'kind': 'PROTECT', 'opening_order_id': str(opener['id']), 'reason': _exit_reason(d['reason'])})
        n += 1
    return n


def _exit_reason(broker_reason) -> str:
    """The broker's word for why it closed a position, as one of the reasons a leg exit records."""
    word = str(broker_reason or '').upper()
    return 'TAKE_PROFIT' if 'TP' in word or 'TAKE' in word else 'STOP_LOSS' if 'SL' in word or 'STOP' in word else 'BROKER'


def _book_fill(db, actor: str, account_id, instrument_id, deployment_id, side: str, qty: Decimal, price: Decimal, deal_id, detail: dict, source: str,
               origin: dict | None = None) -> dict:
    """A fill the broker made without a COREI order (a broker-side exit, an adopted position): an order record that was
    never sent, then its fill — so the order history and the position stay complete."""
    cid = oms.client_order_id(f"{source.lower()}:{account_id}:{deal_id or uuid4()}")
    o = dict(db.execute("""INSERT INTO oms_orders(id, client_order_id, account_id, instrument_id, deployment_id, broker_symbol, side, order_type, quantity, mode,
                           state, source, created_by, adapter, reduce_only, ticket_origin)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,'MARKET',%s,'BROKER','NEW',%s,%s,'BROKER_SIDE',%s,%s) RETURNING *""",
                        (uuid4(), cid, str(account_id), str(instrument_id), str(deployment_id) if deployment_id else None,
                         trading_symbol(db, account_id, instrument_id), side, qty, source, actor, source == 'PROTECT',
                         json.dumps(origin) if origin else None)).fetchone())
    db.execute("INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,NULL,'NEW',%s,%s)", (str(o['id']), json.dumps(detail), actor))
    for to in ('APPROVED', 'SUBMITTED', 'ACKNOWLEDGED'):
        o = oms._move(db, o, to, actor, detail)
    return store.clean(oms._fill(db, o, qty, price, None, actor, _now(), deal_id=str(deal_id) if deal_id else None, detail=detail, copy_to_followers=source != 'RECONCILE'))


BOOK_DAYS_MIN, BOOK_DAYS_FIRST, BOOK_DAYS_MAX = 3, 7, 90   # the MT5 bridge serves up to 90 days of deals


def _book_evidence(reply: dict, adapter: str) -> dict:
    money = reply.get('money')
    account = reply.get('account')
    return {'order_scope': ('CURRENT_IST_DAY' if adapter == 'UPSTOX' else 'CURRENT_WORKING_SET')
            if isinstance(reply.get('orders'), list) else 'UNAVAILABLE',
            'money_basis': ('UPSTOX_EQUITY_SEGMENT_MARGIN' if adapter == 'UPSTOX' else f'{adapter}_ACCOUNT' if adapter in VENUE_BOOKS
                            else 'MT5_ACCOUNT_BALANCE_AND_MARGIN')
            if isinstance(money, dict) and any(_known_decimal(value) is not None for value in money.values()) else 'UNAVAILABLE',
            'currency': 'INR' if adapter == 'UPSTOX' else account.get('AccountCurrency') if isinstance(account, dict) else None}


def _upstox_book(up: brokers.Upstox) -> dict:
    read_errors = {}
    try:
        orders = [{'ticket': o.get('order_id'), 'symbol': o.get('instrument_token'), 'type': o.get('order_type'),
                   'state': o.get('status'), 'volume_current': o.get('pending_quantity'),
                   'price_open': o.get('trigger_price') if o.get('order_type') == 'SL-M' else o.get('price'),
                   'comment': o.get('tag'), 'side': o.get('transaction_type'), 'parent_ticket': o.get('parent_order_id')}
                  for o in up.day_orders()]
    except (brokers.NotSent, brokers.Lost, brokers.Refused) as exc:
        orders = None
        read_errors['orders'] = str(exc)[:200]
    try:
        funds = up.funds()
    except (brokers.NotSent, brokers.Lost, brokers.Refused) as exc:
        funds = None
        read_errors['money'] = str(exc)[:200]
    equity_segment = funds.get('equity') if isinstance(funds, dict) else None
    money = {}
    if isinstance(equity_segment, dict):
        for name, field in [('margin', 'used_margin'), ('margin_free', 'available_margin')]:
            value = _known_decimal(equity_segment.get(field))
            if value is not None:
                money[name] = str(value)
    reply = {'money': money,
             'positions': [{'symbol': p.get('instrument_token'), 'side': 'BUY' if int(p.get('quantity') or 0) >= 0 else 'SELL',
                            'volume': str(abs(int(p.get('quantity') or 0))), 'price_open': str(p.get('average_price') or 0),
                            'profit': str(p.get('pnl') or 0), 'magic': None} for p in up.positions() if int(p.get('quantity') or 0)],
             'orders': orders,
             'deals': [{'ticket': t.get('trade_id'), 'order': t.get('order_id'), 'symbol': t.get('instrument_token'),
                        'side': str(t.get('transaction_type') or '').upper(), 'volume': str(t.get('quantity')),
                        'price': str(t.get('average_price')), 'time': t.get('exchange_timestamp'), 'comment': t.get('tag') or ''}
                       for t in up.day_trades()]}
    reply['evidence'] = {**_book_evidence(reply, 'UPSTOX'), 'read_errors': read_errors}
    return reply


VENUE_BOOKS = {'BINANCE': 'Binance', 'BYBIT': 'Bybit', 'IBKR': 'Ibkr', 'FIX_ORDERS': 'FixOrders'}


def fetch_book(account_id, actor: str, days: int = BOOK_DAYS_MIN) -> dict:
    """The broker's book now, normalised to the bridge's shape; stored. `days`: how much deal history to ask for (MT5;
    Upstox serves the current day's trades only)."""
    with store.transaction('read') as db:
        cap = brokers.capability(db, account_id)
    adapter = cap.get('wanted')
    try:
        if adapter == 'MT5_BRIDGE':
            reply = brokers.mt5_call(account_id, actor, 'book', {'days': max(1, min(int(days), BOOK_DAYS_MAX))}, 'Read positions and deals for reconciliation', 60)
        elif adapter == 'UPSTOX':
            reply = _upstox_book(brokers.Upstox(account_id, actor, 'Read broker book for reconciliation'))
        elif adapter in VENUE_BOOKS:   # 1.34.0: Binance, Bybit, IBKR (FIX: the venue statement)
            from . import venues
            reply = getattr(venues, VENUE_BOOKS[adapter])(account_id, actor, 'Read the venue book for reconciliation').book()
            reply['evidence'] = {**_book_evidence(reply, adapter), 'deals_basis': 'per order (looked up by client ID)'}
        else:
            raise HTTPException(409, 'This account has no broker connection for orders: ' + '; '.join(cap['reasons']))
        if not isinstance(reply, dict) or not all(isinstance(reply.get(k), list) for k in ('positions', 'deals')):
            raise brokers.Refused('Incomplete broker book: positions or deals were unavailable.')
        reply.setdefault('evidence', _book_evidence(reply, adapter))
    except (brokers.NotSent, brokers.Lost, brokers.Refused) as exc:
        with store.transaction('write') as db:
            db.execute('INSERT INTO pt_broker_snapshots(account_id, ok, error, source) VALUES (%s,false,%s,%s)', (str(account_id), str(exc)[:500], adapter))
        raise HTTPException(502, f'The broker could not be read: {exc}') from None
    store_book(account_id, reply, adapter)
    return reply


# ---------- reconciliation ----------

def _raise(db, account_id, kind: str, key: str, seen: set, **fields) -> bool:
    """Open (or refresh) one break; True when it is new."""
    seen.add((kind, key))
    row = db.execute("SELECT id FROM pt_breaks WHERE account_id=%s AND kind=%s AND key=%s AND state='OPEN'", (str(account_id), kind, key)).fetchone()
    vals = {k: (format(v.normalize(), 'f') if isinstance(v, Decimal) else v) for k, v in fields.items()}
    if not row:  # accepted by a person with these same values: known, not raised again (a changed value is a new break)
        known = db.execute("SELECT id FROM pt_breaks WHERE account_id=%s AND kind=%s AND key=%s AND state='ACCEPTED' "
                           'AND corei_value IS NOT DISTINCT FROM %s AND broker_value IS NOT DISTINCT FROM %s ORDER BY resolved_at DESC LIMIT 1',
                           (str(account_id), kind, key, vals.get('corei_value'), vals.get('broker_value'))).fetchone()
        if known:
            db.execute('UPDATE pt_breaks SET last_seen=now() WHERE id=%s', (known['id'],))
            return False
    if row:
        db.execute('UPDATE pt_breaks SET last_seen=now(), corei_value=%s, broker_value=%s, difference=%s, detail=%s WHERE id=%s',
                   (vals.get('corei_value'), vals.get('broker_value'), vals.get('difference'), Jsonb(vals.get('detail') or {}), row['id']))
        return False
    db.execute('INSERT INTO pt_breaks(id, account_id, kind, key, instrument_id, broker_symbol, corei_value, broker_value, difference, detail) '
               'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), str(account_id), kind, key, vals.get('instrument_id'), vals.get('broker_symbol'), vals.get('corei_value'), vals.get('broker_value'),
                vals.get('difference'), Jsonb(vals.get('detail') or {})))
    return True


def _internal(db, account_id, seen: set, examined: set) -> tuple[int, list[str]]:
    """COREI's positions against the sum of COREI's own fills (every mode), both ways: a position row with no fills
    behind it and fills with no position row are both breaks. Every key compared is recorded in `examined`."""
    new, checked = [], 0
    rows = db.execute("""WITH f AS (SELECT instrument_id, deployment_id, mode,
                                           sum(CASE side WHEN 'BUY' THEN quantity ELSE -quantity END) AS q
                                      FROM oms_fills WHERE account_id=%s GROUP BY 1, 2, 3),
                              p AS (SELECT instrument_id, deployment_id, mode, sum(quantity) AS q
                                      FROM pf_positions WHERE account_id=%s GROUP BY 1, 2, 3)
                         SELECT COALESCE(p.instrument_id, f.instrument_id) AS instrument_id,
                                COALESCE(p.deployment_id, f.deployment_id) AS deployment_id,
                                COALESCE(p.mode, f.mode) AS mode, p.q AS quantity, COALESCE(f.q, 0) AS from_fills,
                                (p.instrument_id IS NULL) AS no_position_row, i.symbol
                           FROM p FULL OUTER JOIN f ON f.instrument_id=p.instrument_id AND f.mode=p.mode
                                                   AND f.deployment_id IS NOT DISTINCT FROM p.deployment_id
                           JOIN cfg_instruments i ON i.id=COALESCE(p.instrument_id, f.instrument_id)""",
                      (str(account_id), str(account_id))).fetchall()
    for r in rows:
        checked += 1
        key = f"{r['symbol']}:{r['mode']}:{r['deployment_id'] or 'manual'}"
        examined.add(('INTERNAL_POSITION', key))
        held = D(r['quantity']) if r['quantity'] is not None else ZERO
        if held != D(r['from_fills']):
            note = 'fills with no position row' if r['no_position_row'] else 'position row vs its fills'
            if _raise(db, account_id, 'INTERNAL_POSITION', key, seen, instrument_id=str(r['instrument_id']), corei_value=held,
                      broker_value=D(r['from_fills']), difference=held - D(r['from_fills']), detail={'note': note}):
                new.append(f'INTERNAL_POSITION {key}')
    return checked, new


def _cash_fees_confirmations(db, account_id, book: dict, evidence: dict, deals, since: datetime, cfg: dict, coverage: dict, seen: set,
                             examined: set, detail: dict) -> list[str]:
    """S-7.1: the three money checks of one broker read.
      cash  — the broker's balance against the anchor + every broker deal since (profit, commission, swap, fee: trades
              and money movements alike) + cash movements the owner recorded since; the first read sets the anchor;
      fees  — each COREI fill's broker commission and fees against the fee schedule in force on its day;
      fills — each COREI fill older than the confirmation window, inside what this read covered, has a broker deal."""
    new: list[str] = []
    money = book.get('money') or {}
    balance = _known_decimal(money.get('balance'))
    if evidence.get('money_basis') == 'MT5_ACCOUNT_BALANCE_AND_MARGIN' and balance is not None:
        anchor = db.execute('SELECT * FROM pt_cash_anchors WHERE account_id=%s', (str(account_id),)).fetchone()
        if anchor is None:
            db.execute("INSERT INTO pt_cash_anchors(account_id, balance, currency, set_by, reason) VALUES (%s,%s,%s,'reconcile','first broker read')",
                       (str(account_id), balance, money.get('currency')))
            detail['cash'] = {'anchored': str(balance)}
        else:
            moved = db.execute('SELECT COALESCE(sum(profit + commission + swap + fee), 0) AS s FROM pt_broker_deals WHERE account_id=%s AND at > %s',
                               (str(account_id), anchor['at'])).fetchone()['s']
            recorded = db.execute('SELECT COALESCE(sum(amount), 0) AS s FROM pt_cash_movements WHERE account_id=%s AND at > %s',
                                  (str(account_id), anchor['at'])).fetchone()['s']
            expected = D(anchor['balance']) + D(moved) + D(recorded)
            examined.add(('CASH_MISMATCH', 'cash'))
            detail['cash'] = {'anchor': str(anchor['balance']), 'anchor_at': anchor['at'].isoformat(), 'deals': str(moved), 'recorded': str(recorded),
                              'expected': str(expected), 'broker': str(balance)}
            if abs(expected - balance) > (D(cfg.get('recon_cash_tolerance')) or ZERO) and _raise(
                    db, account_id, 'CASH_MISMATCH', 'cash', seen, corei_value=expected.quantize(Decimal('0.01')), broker_value=balance,
                    difference=(expected - balance).quantize(Decimal('0.01')),
                    detail={'next_step': 'Find the money the broker moved without a deal (statement), record it as a cash movement, or re-anchor with a reason.'}):
                new.append('CASH_MISMATCH')
        coverage['cash'] = 'COMPARED'
    elif evidence.get('money_basis') != 'UNAVAILABLE':
        coverage['cash'] = 'NOT_COMPARABLE_MARGIN_ONLY'   # Upstox reports segment margin, not a ledger balance
    from . import costs
    compared = 0
    pct, floor_ = D(cfg.get('recon_fee_tolerance_pct') or 5), Decimal('0.05')
    for d in deals:
        if d['kind'] != 'TRADE' or not d['fill_id'] or not d['fill_instrument_id']:
            continue
        est = costs.fill_cost(db, account_id, d['fill_instrument_id'], d['side'], D(d['volume']), D(d['price']), d['at'].date())
        if est['basis'] != 'SCHEDULE' or (money.get('currency') and est['currency'] and est['currency'] != money.get('currency')):
            continue   # no schedule, or one in another currency than the account's: not comparable without an FX choice
        compared += 1
        key = f"fee:{d['ticket']}"
        examined.add(('FEE_MISMATCH', key))
        charged = (abs(D(d['commission'])) + abs(D(d['fee']))).quantize(Decimal('0.01'))
        if abs(charged - est['total']) > max(floor_, est['total'] * pct / 100) and _raise(
                db, account_id, 'FEE_MISMATCH', key, seen, broker_symbol=d['symbol'], corei_value=est['total'], broker_value=charged,
                difference=est['total'] - charged, detail={'schedule': est.get('schedule'), 'lines': {k: str(v) for k, v in est['lines'].items()},
                                                           'next_step': 'Check the broker\'s terms: update the fee schedule, or raise it with the broker.'}):
            new.append(f'FEE_MISMATCH {key}')
    coverage['fees'] = 'COMPARED' if compared else 'NO_FEE_SCHEDULE'
    minutes = int(cfg.get('recon_confirm_minutes') or 10)
    fills = db.execute("""SELECT f.id, f.at, f.side, f.quantity, f.price, f.broker_deal_id FROM oms_fills f WHERE f.account_id=%s AND f.mode='BROKER'
                          AND f.at > %s AND f.at < now() - make_interval(mins => %s)
                          AND NOT EXISTS (SELECT 1 FROM pt_broker_deals d WHERE d.account_id=f.account_id AND d.ticket=f.broker_deal_id)""",
                       (str(account_id), since, minutes)).fetchall()
    for f in db.execute("SELECT id FROM oms_fills WHERE account_id=%s AND mode='BROKER' AND at > %s AND at < now() - make_interval(mins => %s)",
                        (str(account_id), since, minutes)).fetchall():
        examined.add(('FILL_UNCONFIRMED', f"fill:{f['id']}"))
    for f in fills:
        if _raise(db, account_id, 'FILL_UNCONFIRMED', f"fill:{f['id']}", seen, corei_value=f"{f['side']} {f['quantity']} @ {f['price']}",
                  detail={'fill_id': str(f['id']), 'broker_deal_id': f['broker_deal_id'], 'at': f['at'].isoformat(),
                          'next_step': 'The broker shows no deal for this fill: check the terminal or statement before trusting the position.'}):
            new.append(f"FILL_UNCONFIRMED {f['id']}")
    coverage['fill_confirmation'] = 'COMPARED'
    return new


class CashMovementIn(BaseModel):
    """Money the broker moved that its deal history does not show (S-7.1), recorded by a person with a reason."""
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    kind: Literal['DEPOSIT', 'WITHDRAWAL', 'CORRECTION', 'CHARGE', 'CREDIT', 'INTEREST', 'TAX', 'OTHER']
    amount: Decimal = Field(..., description='Signed: positive adds to the balance, negative takes from it')
    currency: str = Field(..., pattern=r'^[A-Z0-9]{2,10}$')
    at: datetime
    reason: str = Field(..., min_length=5, max_length=500)


class CashAnchorIn(BaseModel):
    """Re-anchor the cash check on a balance the owner has verified (e.g. from a broker statement)."""
    model_config = ConfigDict(extra='forbid')
    balance: Decimal
    at: datetime | None = None
    reason: str = Field(..., min_length=5, max_length=500)


def record_cash_movement(actor: str, data: CashMovementIn) -> dict:
    if data.amount == 0:
        raise HTTPException(422, 'A cash movement cannot be zero.')
    at = data.at if data.at.tzinfo else data.at.replace(tzinfo=timezone.utc)
    with store.transaction('write') as db:
        if not db.execute('SELECT 1 FROM cfg_accounts WHERE id=%s', (str(data.account_id),)).fetchone():
            raise HTTPException(404, 'Account not found.')
        row = db.execute("""INSERT INTO pt_cash_movements(id, account_id, kind, amount, currency, at, recorded_by, reason)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                         (uuid4(), str(data.account_id), data.kind, data.amount, data.currency, at, actor, data.reason)).fetchone()
        store.audit(db, actor, 'RECORD_CASH_MOVEMENT', 'account', data.account_id, None, store.clean(dict(row)), data.reason)
    return dict(row)


def set_cash_anchor(actor: str, account_id, data: CashAnchorIn) -> dict:
    at = data.at or _now()
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    with store.transaction('write') as db:
        if not db.execute('SELECT 1 FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone():
            raise HTTPException(404, 'Account not found.')
        before = db.execute('SELECT * FROM pt_cash_anchors WHERE account_id=%s', (str(account_id),)).fetchone()
        row = db.execute("""INSERT INTO pt_cash_anchors(account_id, balance, at, set_by, reason) VALUES (%s,%s,%s,%s,%s)
                            ON CONFLICT (account_id) DO UPDATE SET balance=EXCLUDED.balance, at=EXCLUDED.at, set_by=EXCLUDED.set_by,
                            reason=EXCLUDED.reason RETURNING *""", (str(account_id), data.balance, at, actor, data.reason)).fetchone()
        store.audit(db, actor, 'SET_CASH_ANCHOR', 'account', account_id, store.clean(dict(before)) if before else None, store.clean(dict(row)), data.reason)
    return dict(row)


def cash_view(db, account_id) -> dict:
    """The cash check's inputs: the anchor and every movement recorded since it."""
    anchor = db.execute('SELECT * FROM pt_cash_anchors WHERE account_id=%s', (str(account_id),)).fetchone()
    moves = db.execute('SELECT * FROM pt_cash_movements WHERE account_id=%s ORDER BY at DESC LIMIT 500', (str(account_id),)).fetchall()
    deals = db.execute("""SELECT kind, count(*) AS n, COALESCE(sum(profit + commission + swap + fee), 0) AS amount FROM pt_broker_deals
                          WHERE account_id=%s AND at > %s GROUP BY kind ORDER BY kind""",
                       (str(account_id), anchor['at'] if anchor else datetime(1970, 1, 1, tzinfo=timezone.utc))).fetchall()
    return {'anchor': dict(anchor) if anchor else None, 'movements': [dict(m) for m in moves], 'deals_since_anchor': [dict(d) for d in deals]}


def verified_to(db, account_id) -> datetime | None:
    row = db.execute('SELECT deals_verified_to FROM pt_verified_intervals WHERE account_id=%s', (str(account_id),)).fetchone()
    return row['deals_verified_to'] if row else None


def book_days(last: datetime | None, now: datetime) -> int:
    """How many days of broker deal history a run asks for: from the last verified point with a day of overlap."""
    if last is None:
        return BOOK_DAYS_FIRST
    return max(BOOK_DAYS_MIN, min(BOOK_DAYS_MAX, (now - last).days + 2))


def _working_state(row: dict, adapter: str) -> bool | None:
    """Map stable active/terminal states. Pending, ambiguous and unrecognized states stay unknown."""
    state = row.get('state')
    if adapter == 'MT5_BRIDGE' or adapter in VENUE_BOOKS:   # venue books use the bridge's state names
        if state in ('PLACED', 'PARTIAL'):
            return True
        if state in ('CANCELED', 'FILLED', 'REJECTED', 'EXPIRED'):
            return False
    elif isinstance(state, str):
        state = state.lower()
        if state in ('open', 'trigger pending', 'modified'):
            return True
        if brokers.UPSTOX_STATE.get(state) in ('FILLED', 'CANCELLED', 'REJECTED'):
            return False
    return None


def _working_orders(db, account_id, book: dict, adapter: str, started: datetime, finished: datetime,
                    seen: set, examined: set) -> tuple[str, dict, list[str]]:
    rows = book.get('orders')
    if not isinstance(rows, list):
        return 'UNAVAILABLE', {}, []
    upstox = adapter == 'UPSTOX'
    first = started.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0) if upstox else None
    if upstox and started.astimezone(IST).date() != finished.astimezone(IST).date():
        return 'PARTIAL', {'reason': 'READ_CROSSED_IST_MIDNIGHT', 'checked': 0}, []
    tickets: dict[str, list[dict]] = {}
    tags: dict[str, list[dict]] = {}
    malformed = 0
    for row in rows:
        if not isinstance(row, dict) or row.get('ticket') in (None, '', 0, '0'):
            malformed += 1
            continue
        tickets.setdefault(str(row['ticket']), []).append(row)
        if row.get('comment'):
            tag = str(row['comment']) if upstox else str(row['comment'])[:20]
            tags.setdefault(tag, []).append(row)
    orders = db.execute("""SELECT id, instrument_id, broker_symbol, broker_tag, broker_order_id, side, quantity, filled_qty, adapter,
                                  state, created_at, submitted_at, updated_at
                             FROM oms_orders o WHERE account_id=%s AND mode='BROKER' AND (adapter=%s OR adapter IS NULL)
                              AND (state IN ('SUBMITTED','UNKNOWN','ACKNOWLEDGED','PARTIALLY_FILLED','CANCEL_PENDING','REPLACE_PENDING')
                               OR broker_order_id = ANY(%s) OR broker_tag = ANY(%s)
                               OR EXISTS (SELECT 1 FROM pt_breaks b WHERE b.account_id=o.account_id AND b.kind='ORDER_STATE'
                                AND b.state='OPEN' AND b.key='working:' || o.id::text))""",
                        (str(account_id), adapter, list(tickets), list(tags))).fetchall()
    local_tickets = Counter(o['broker_order_id'] for o in orders if o['broker_order_id'])
    local_tags = {o['broker_tag'] for o in orders if o['broker_tag']}
    stats = {'checked': 0, 'skipped': 0, 'broker_rows': len(rows), 'invalid_rows': malformed}
    new = []
    for order in orders:
        order_id = str(order['id'])
        ticket = order['broker_order_id']
        tag = order['broker_tag']
        candidates = tickets.get(ticket, [])
        by_tag = tags.get(tag, [])
        # A different ticket sharing an existing tag could be a child, duplicate or collision.
        # One supported order must have an unambiguous identity before its working quantity can be compared.
        if by_tag and not candidates:
            candidates = by_tag if not ticket else []
        broker_tag = str(candidates[0].get('comment') or '') if candidates else ''
        if not upstox:
            broker_tag = broker_tag[:20]
        if (order['adapter'] != adapter or local_tickets[ticket] > 1 or len(candidates) > 1 or len(by_tag) > 1
                or (by_tag and candidates != by_tag) or (broker_tag in local_tags and broker_tag != tag)
                or (candidates and candidates[0].get('parent_ticket'))
                or (not candidates and (malformed or not (ticket or tag)))
                or order['updated_at'] > started or (first and (order['submitted_at'] or order['created_at']) < first)):
            stats['skipped'] += 1
            continue
        if order['state'] in ('ACKNOWLEDGED', 'PARTIALLY_FILLED'):
            expected = D(order['quantity']) - D(order['filled_qty'])
        elif order['state'] in ('FILLED', 'CANCELLED', 'REJECTED', 'EXPIRED'):
            expected = ZERO
        else:
            stats['skipped'] += 1
            continue
        evidence = candidates[0] if candidates else None
        active = _working_state(evidence, adapter) if evidence else False
        pending = _known_decimal(evidence.get('volume_current')) if active else ZERO
        symbol = evidence.get('symbol') if active else None
        side = (evidence.get('side') if upstox else str(evidence.get('type') or '').split('_')[0]) if active else None
        if (active is None or (active and (pending is None or pending <= ZERO or not symbol or side not in ('BUY', 'SELL')))
                or (order['state'] in ('ACKNOWLEDGED', 'PARTIALLY_FILLED') and (expected <= ZERO or not order['broker_symbol']))):
            stats['skipped'] += 1
            continue
        key = f'working:{order_id}'
        stats['checked'] += 1
        examined.add(('ORDER_STATE', key))
        ours = f"{order['side']} {expected.normalize():f} {order['broker_symbol']}" if expected > ZERO else 'Not working'
        theirs = f'{side} {pending.normalize():f} {symbol}' if active else 'Not working'
        if ours != theirs and _raise(db, account_id, 'ORDER_STATE', key, seen, instrument_id=str(order['instrument_id']),
                                     broker_symbol=order['broker_symbol'], corei_value=ours, broker_value=theirs,
                                     difference=expected - pending, detail={'order_id': order_id, 'ticket': str(evidence['ticket']) if evidence else ticket,
                                                                           'note': 'Working presence, side, symbol and remaining quantity'}):
            new.append(f'ORDER_STATE {key}')
    status = 'PARTIAL' if stats['skipped'] or malformed else 'COMPARED_CURRENT_SET'
    return ('PARTIAL_TODAY_ONLY' if upstox and status != 'PARTIAL' else status), stats, new


def reconcile(account_id, actor: str = 'reconcile', broker: bool | None = None) -> dict:
    """One reconciliation run for an account. broker=None: against the broker when it takes real orders."""
    with store.transaction('read') as db:
        cap = brokers.capability(db, account_id)
        cfg = settings(db)
    if broker is None:  # against the broker only when the account trades for real; a paper-only account checks its own records
        with store.transaction('read') as db:
            real = db.execute("""SELECT EXISTS (SELECT 1 FROM oms_orders WHERE account_id=%s AND mode='BROKER' AND created_at > now() - interval '30 days')
                                     OR EXISTS (SELECT 1 FROM pf_positions WHERE account_id=%s AND mode='BROKER' AND quantity <> 0)
                                     OR EXISTS (SELECT 1 FROM cfg_deployments WHERE account_id=%s AND mode='BROKER' AND status='ACTIVE')
                                     OR EXISTS (SELECT 1 FROM pt_breaks WHERE account_id=%s AND state='OPEN' AND kind <> 'INTERNAL_POSITION') AS r""",
                              (str(account_id),) * 4).fetchone()['r']
        broker = real
    use_broker = bool(cap.get('wanted')) and broker
    book, error = None, None
    started = _now()
    with store.transaction('read') as db:
        last_verified = verified_to(db, account_id)
    days = book_days(last_verified, started)
    if broker and not use_broker:
        error = 'Broker comparison requested, but no order broker is configured for this account.'
    if use_broker:
        try:
            book = fetch_book(account_id, actor, days)
        except HTTPException as exc:
            error = str(exc.detail)
    finished = _now()
    seen: set = set()
    examined: set = set()   # (kind, key) this run actually compared; only these may be cleared
    new: list[str] = []
    checked = 0
    tol = D(cfg.get('recon_qty_tolerance')) or ZERO
    adapter = cap.get('wanted')
    coverage: dict = {'internal': 'COMPARED'}
    if broker:
        coverage.update({'positions': 'COMPARED' if book is not None else 'UNAVAILABLE',
                         'deals': ('PARTIAL_TODAY_ONLY' if adapter == 'UPSTOX' else 'COMPARED') if book is not None else 'UNAVAILABLE',
                         'working_orders': 'UNAVAILABLE', 'cash': 'UNAVAILABLE'})
    with store.transaction('write') as db:
        c, n = _internal(db, account_id, seen, examined)
        checked += c
        new += n
        detail: dict = {'adapter': cap.get('wanted'), 'internal_books': c,
                        'broker_read': 'COMPARED' if book is not None else 'UNAVAILABLE' if error else 'NOT_REQUESTED'}
        if book is not None:
            book_evidence = book.get('evidence') or _book_evidence(book, adapter)
            working, order_stats, order_breaks = _working_orders(db, account_id, book, adapter, started, finished, seen, examined)
            coverage['working_orders'] = working
            coverage['cash'] = 'NO_COMPARABLE_LEDGER' if book_evidence['money_basis'] != 'UNAVAILABLE' else 'UNAVAILABLE'
            coverage['fill_fields'] = 'ORDER_LINKAGE_ONLY'
            coverage['fees'] = 'NOT_COMPARED'
            detail.update(working_orders=order_stats, broker_evidence=book_evidence)
            checked += order_stats.get('checked', 0)
            new += order_breaks
            magic = int(cfg.get('broker_magic') or 0)
            ours: dict = {}
            external: dict = {}
            for p in book.get('positions') or []:
                v = _dec(p.get('volume')) * (1 if p.get('side') == 'BUY' else -1)
                target = ours if (p.get('magic') is None or int(p.get('magic') or 0) == magic) else external
                target[p['symbol']] = target.get(p['symbol'], ZERO) + v
            corei: dict = {}
            for r in db.execute("SELECT instrument_id, sum(quantity) AS q FROM pf_positions WHERE account_id=%s AND mode='BROKER' GROUP BY 1",
                                (str(account_id),)).fetchall():
                sym = trading_symbol(db, account_id, r['instrument_id']) or f"instrument {r['instrument_id']}"
                iid, qty = corei.get(sym, (r['instrument_id'], ZERO))
                corei[sym] = (iid, qty + D(r['q']))
            for sym in sorted(set(ours) | set(corei)):
                checked += 1
                examined.update((k, sym) for k in POSITION_KINDS)
                iid, cq = corei.get(sym, (None, ZERO))
                bq = ours.get(sym, ZERO)
                if abs(cq - bq) <= tol:
                    continue
                kind = 'MISSING_AT_BROKER' if bq == 0 else 'NOT_IN_COREI' if cq == 0 else 'POSITION_MISMATCH'
                if _raise(db, account_id, kind, sym, seen, instrument_id=str(iid) if iid else None, broker_symbol=sym, corei_value=cq, broker_value=bq,
                          difference=cq - bq, detail={'magic': magic}):
                    new.append(f'{kind} {sym}')
            for sym, q in external.items():
                checked += 1
                examined.add(('EXTERNAL_TRADE', f'position:{sym}'))
                if q != 0 and _raise(db, account_id, 'EXTERNAL_TRADE', f'position:{sym}', seen, broker_symbol=sym, broker_value=q,
                                     detail={'note': 'position opened outside COREI (another magic number or by hand)'}):
                    new.append(f'EXTERNAL_TRADE position {sym}')
            # Every stored deal of a COREI order is checked for its fill (on that same order), whatever its age (tags
            # map 120 days of orders); deals placed outside COREI are raised for the days this run read.
            ext_since = (started.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
                         if adapter == 'UPSTOX' else started - timedelta(days=days))
            deals = db.execute("""SELECT bd.*, f.id AS fill_id, f.order_id AS fill_order_id, f.instrument_id AS fill_instrument_id
                                   FROM pt_broker_deals bd LEFT JOIN oms_fills f
                                     ON f.account_id=bd.account_id AND f.broker_deal_id=bd.ticket
                                   WHERE bd.account_id=%s AND (bd.order_id IS NOT NULL OR bd.at > %s)""",
                               (str(account_id), ext_since)).fetchall()
            for d in deals:
                checked += 1
                key = f"deal:{d['ticket']}"
                if d['order_id']:
                    examined.add(('FILL_MISSING', key))
                    if d['fill_order_id'] != d['order_id'] and _raise(
                            db, account_id, 'FILL_MISSING', key, seen, broker_symbol=d['symbol'], broker_value=f"{d['side']} {d['volume']} @ {d['price']}",
                            detail={'order_id': str(d['order_id']), 'ticket': d['ticket'], 'at': d['at'].isoformat()}):
                        new.append(f"FILL_MISSING deal {d['ticket']}")
                elif d['kind'] == 'TRADE' and not d['fill_id'] and (d['magic'] is None or int(d['magic'] or 0) != magic):
                    examined.add(('EXTERNAL_TRADE', key))
                    if _raise(db, account_id, 'EXTERNAL_TRADE', key, seen, broker_symbol=d['symbol'],
                              broker_value=f"{d['side']} {d['volume']} @ {d['price']}", detail={'ticket': d['ticket'], 'magic': d['magic'], 'at': d['at'].isoformat()}):
                        new.append(f"EXTERNAL_TRADE deal {d['ticket']}")
            new += _cash_fees_confirmations(db, account_id, book, book_evidence, deals, ext_since, cfg, coverage, seen, examined, detail)
            detail.update(broker_positions=len(book.get('positions') or []), cached_deals_checked=len(deals), money=book.get('money'))
        # A break is cleared only on evidence: a deal break when its fill is now found on the right order; any other
        # break when this run examined the same item and found it matched. An item outside what the run read stays
        # open (aging out of a window is not evidence).
        for b in db.execute("""SELECT b.id, b.kind, b.key, EXISTS (
                                   SELECT 1 FROM pt_broker_deals d JOIN oms_fills f ON f.account_id=d.account_id AND f.broker_deal_id=d.ticket
                                   WHERE d.account_id=b.account_id AND d.ticket=substring(b.key from 6)
                                     AND (d.order_id=f.order_id OR (b.kind='EXTERNAL_TRADE' AND d.order_id IS NULL))
                               ) AS fill_found
                               FROM pt_breaks b WHERE b.account_id=%s AND b.state='OPEN' FOR UPDATE""", (str(account_id),)).fetchall():
            if (b['kind'], b['key']) in seen:
                continue
            if b['key'].startswith('deal:'):
                if not b['fill_found']:
                    continue
                resolution = 'cleared: matching fill found'
            elif (b['kind'], b['key']) in examined:
                resolution = 'cleared: matched at the next run'
            else:
                continue
            db.execute("UPDATE pt_breaks SET state='RESOLVED', resolved_by=%s, resolved_at=now(), resolution=%s WHERE id=%s",
                       (actor, resolution, b['id']))
        interval_from = interval_to = None
        if book is not None:
            interval_from, interval_to = ext_since, started
            # The verified point moves only when the history just read reaches back to it (with overlap). The first
            # run starts the point. Upstox serves today's trades only (Indian session day), so its point moves only
            # while it is already inside today; an older gap stays visible until a statement covers it.
            reach = interval_from
            if adapter == 'UPSTOX' and started.astimezone(IST).date() != finished.astimezone(IST).date():
                coverage['deals'] = 'PARTIAL_DAY_ROLLOVER'
                interval_from = interval_to = None
            elif last_verified is None or last_verified >= reach:
                db.execute("""INSERT INTO pt_verified_intervals(account_id, deals_verified_to, source) VALUES (%s,%s,%s)
                              ON CONFLICT (account_id) DO UPDATE SET deals_verified_to=GREATEST(pt_verified_intervals.deals_verified_to, EXCLUDED.deals_verified_to),
                                                                     source=EXCLUDED.source, updated_at=now()""",
                           (str(account_id), interval_to, adapter))
            else:
                coverage['deals_gap'] = {'from': last_verified.isoformat(), 'to': reach.isoformat()}
        open_n = db.execute("SELECT count(*) AS n FROM pt_breaks WHERE account_id=%s AND state='OPEN'", (str(account_id),)).fetchone()['n']
        status = 'FAILED' if error else ('BREAKS' if open_n else 'MATCHED')
        run_id = uuid4()
        db.execute('INSERT INTO pt_recon_runs(id, account_id, kind, status, checked, breaks, detail, actor, coverage, interval_from, interval_to) '
                   'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                   (run_id, str(account_id), 'BROKER' if broker else 'INTERNAL', status, checked, open_n,
                    Jsonb({**detail, 'error': error, 'new': new}), actor, Jsonb(coverage), interval_from, interval_to))
        if new:
            code = db.execute('SELECT code FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone()['code']
            oms._alert(db, 'CRITICAL' if any(k.split()[0] in POSITION_KINDS for k in new) else 'WARNING', f'Reconciliation breaks on {code}',
                       '; '.join(new)[:1500])
            if cfg.get('recon_kill_on_break') and any(k.split()[0] in POSITION_KINDS for k in new):
                risk.engage('reconcile', risk.KillIn(scope='ACCOUNT', target_id=UUID(str(account_id)),
                                                     reason=f'Reconciliation break: {new[0]}'[:500]), automatic=True, db=db)
    return {'id': str(run_id), 'status': status, 'checked': checked, 'open_breaks': open_n, 'new': new, 'error': error, 'detail': detail, 'coverage': coverage}


def _active_accounts(db) -> list[str]:
    rows = db.execute("""SELECT DISTINCT account_id FROM (
                            SELECT account_id FROM oms_orders WHERE mode='BROKER' AND created_at > now() - interval '30 days'
                            UNION SELECT account_id FROM cfg_deployments WHERE mode='BROKER' AND status='ACTIVE'
                            UNION SELECT account_id FROM pf_positions WHERE quantity <> 0
                            UNION SELECT account_id FROM pt_breaks WHERE state='OPEN') x""").fetchall()
    return [str(r['account_id']) for r in rows]


def reconcile_due() -> int:
    with store.transaction('read') as db:
        every = int(settings(db).get('recon_interval_minutes') or 5)
        last = {str(r['account_id']): r['at'] for r in db.execute('SELECT account_id, max(at) AS at FROM pt_recon_runs GROUP BY 1').fetchall()}
        ids = _active_accounts(db)
    n = 0
    for aid in ids:
        if last.get(aid) and last[aid] > _now() - timedelta(minutes=every):
            continue
        try:
            reconcile(aid)
            n += 1
        except Exception:  # noqa: BLE001
            log.exception('reconciliation failed for %s', aid)
    return n


class BreakAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['ACCEPT', 'RESOLVE', 'APPLY_FILL', 'ADOPT_POSITION']
    note: str = Field(min_length=5, max_length=500)


def act_on_break(actor: str, break_id: UUID, data: BreakAction) -> dict:
    """A person's decision on a break: accept it as known, mark it resolved, apply a missing broker fill to its COREI
    order, or adopt a broker position into COREI's book (a RECONCILE order, never sent). Audited."""
    with store.transaction('write') as db:
        b = db.execute('SELECT * FROM pt_breaks WHERE id=%s FOR UPDATE', (str(break_id),)).fetchone()
        if not b:
            raise HTTPException(404, 'Break not found.')
        b = dict(b)
        if b['state'] != 'OPEN':
            raise HTTPException(409, 'This break is already closed.')
        result = None
        if data.action == 'APPLY_FILL':
            if b['kind'] != 'FILL_MISSING':
                raise HTTPException(409, 'Only a missing fill can be applied.')
            d = db.execute('SELECT * FROM pt_broker_deals WHERE account_id=%s AND ticket=%s', (str(b['account_id']), b['detail']['ticket'])).fetchone()
            o = db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (b['detail']['order_id'],)).fetchone()
            if not d or not o:
                raise HTTPException(409, 'The deal or the order is no longer there.')
            o = dict(o)
            qty, price = D(d['volume']), D(d['price'])
            if d['order_id'] != o['id'] or d['account_id'] != o['account_id'] or o['mode'] != 'BROKER' or d['side'] != o['side']:
                raise HTTPException(409, 'This broker deal does not match the order account, mode or side.')
            existing = db.execute('SELECT order_id FROM oms_fills WHERE account_id=%s AND broker_deal_id=%s',
                                  (str(o['account_id']), d['ticket'])).fetchone()
            if existing:
                raise HTTPException(409, 'This broker deal is already recorded. Rerun reconciliation to check the linkage.')
            if not 0 < qty <= D(o['quantity']) - D(o['filled_qty']) or price <= 0:
                raise HTTPException(409, 'The deal price or quantity is invalid for the remaining order. Review the broker evidence.')
            if o['state'] == 'SUBMITTED':
                o = oms._move(db, o, 'UNKNOWN', actor, {'reason': 'a broker deal exists for this order'})
            if o['state'] not in ('UNKNOWN', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING'):
                raise HTTPException(409, f"The order is {o['state'].lower()}: the deal cannot be applied to it; resolve the break by hand.")
            result = store.clean(oms._fill(db, o, qty, price, None, actor, _now(),
                                           deal_id=d['ticket'], detail={'applied_from_reconciliation': True, 'broker_at': d['at'].isoformat()}, copy_to_followers=False))
        elif data.action == 'ADOPT_POSITION':
            if b['kind'] not in ('NOT_IN_COREI', 'POSITION_MISMATCH') or not b['instrument_id'] and not b['broker_symbol']:
                raise HTTPException(409, 'Only a broker position COREI does not hold can be adopted.')
            result = _adopt(db, actor, b, data.note)
        state = 'ACCEPTED' if data.action == 'ACCEPT' else 'RESOLVED'
        after = db.execute('UPDATE pt_breaks SET state=%s, resolved_by=%s, resolved_at=now(), resolution=%s WHERE id=%s RETURNING *',
                           (state, actor, f'{data.action.lower()}: {data.note}', str(break_id))).fetchone()
        store.audit(db, actor, f'BREAK_{data.action}', 'break', break_id, store.clean(b), store.clean(after), data.note)
        return {'break': store.clean(after), 'result': result}


def _adopt(db, actor: str, b: dict, note: str) -> dict:
    iid = b['instrument_id']
    if not iid:
        m = db.execute("""SELECT m.instrument_id FROM cfg_symbol_mappings m JOIN cfg_accounts a ON a.connection_id=m.connection_id
                          WHERE a.id=%s AND m.broker_symbol=%s AND m.status='ACTIVE' AND (m.account_id IS NULL OR m.account_id=a.id)
                            AND (m.account_group_id IS NULL OR EXISTS (SELECT 1 FROM cfg_account_group_members g
                                                                       WHERE g.group_id=m.account_group_id AND g.account_id=a.id))
                          ORDER BY (m.account_id IS NOT NULL) DESC, (m.account_group_id IS NOT NULL) DESC LIMIT 1""", (str(b['account_id']), b['broker_symbol'])).fetchone()
        if not m:
            raise HTTPException(409, f"{b['broker_symbol']} is not mapped to a COREI instrument (Setup › Instruments).")
        iid = m['instrument_id']
    diff = D(b['broker_value']) - D(b['corei_value'] or 0)
    if diff == 0:
        raise HTTPException(409, 'Nothing to adopt.')
    snap = db.execute('SELECT positions FROM pt_broker_snapshots WHERE account_id=%s AND ok ORDER BY at DESC LIMIT 1', (str(b['account_id']),)).fetchone()
    price = next((_dec(p.get('price_open')) for p in (snap['positions'] if snap else []) if p.get('symbol') == b['broker_symbol']), ZERO)
    if price <= 0:
        raise HTTPException(409, 'No broker price for the position: read the broker book first.')
    return _book_fill(db, actor, b['account_id'], iid, None, 'BUY' if diff > 0 else 'SELL', abs(diff), price, None,
                      {'adopted_from_broker': True, 'note': note, 'sent': False}, 'RECONCILE')


def breaks(db, state: str | None = 'OPEN', account_id=None, limit: int = 500) -> list[dict]:
    where, args = ['TRUE'], []
    if state:
        where.append('b.state=%s'); args.append(state)
    if account_id:
        where.append('b.account_id=%s'); args.append(str(account_id))
    rows = db.execute(f"""SELECT b.*, a.code AS account_code, i.symbol FROM pt_breaks b JOIN cfg_accounts a ON a.id=b.account_id
                          LEFT JOIN cfg_instruments i ON i.id=b.instrument_id WHERE {' AND '.join(where)} ORDER BY b.state='OPEN' DESC, b.last_seen DESC LIMIT %s""",
                      [*args, limit]).fetchall()
    return [store.clean(r) for r in rows]


def runs(db, limit: int = 200) -> list[dict]:
    rows = db.execute('SELECT r.*, a.code AS account_code FROM pt_recon_runs r JOIN cfg_accounts a ON a.id=r.account_id ORDER BY r.at DESC LIMIT %s', (limit,)).fetchall()
    return [store.clean(r) for r in rows]


def broker_view(db, account_id) -> dict:
    snap = db.execute('SELECT * FROM pt_broker_snapshots WHERE account_id=%s ORDER BY at DESC LIMIT 1', (str(account_id),)).fetchone()
    deals = db.execute('SELECT d.*, o.client_order_id FROM pt_broker_deals d LEFT JOIN oms_orders o ON o.id=d.order_id WHERE d.account_id=%s '
                       'ORDER BY d.at DESC LIMIT 300', (str(account_id),)).fetchall()
    return {'snapshot': store.clean(snap) if snap else None, 'deals': [store.clean(d) for d in deals]}


# ---------- transaction cost analysis ----------

TCA_GROUPS = {'account': 'a.code', 'broker': "COALESCE(p.name, c.code)", 'instrument': 'i.symbol', 'strategy': "COALESCE(s.code, 'Manual')",
              'hour': "to_char(f.at AT TIME ZONE 'UTC', 'HH24') || ':00 UTC'", 'side': 'f.side', 'mode': 'f.mode', 'adapter': "COALESCE(o.adapter, 'PAPER')",
              'source': 'o.source', 'day': "to_char(f.at AT TIME ZONE 'UTC', 'YYYY-MM-DD')"}


def tca(db, by: str = 'account', since: datetime | None = None, until: datetime | None = None, mode: str | None = None) -> dict:
    if by not in TCA_GROUPS:
        by = 'account'
    since = since or _now() - timedelta(days=30)
    until = until or _now() + timedelta(minutes=1)
    g = TCA_GROUPS[by]
    mode_sql = ' AND f.mode=%s' if mode else ''
    margs = [mode] if mode else []
    rows = db.execute(f"""SELECT {g} AS label, f.side, f.quantity, f.price, f.slippage, f.arrival_price, f.latency_ms, f.currency, i.contract_size,
                                 a.base_currency, COALESCE(bd.commission, 0) + COALESCE(bd.fee, 0) AS cost
                          FROM oms_fills f JOIN oms_orders o ON o.id=f.order_id JOIN cfg_accounts a ON a.id=f.account_id
                          JOIN cfg_connections c ON c.id=a.connection_id LEFT JOIN cfg_providers p ON p.id=c.provider_id
                          JOIN cfg_instruments i ON i.id=f.instrument_id LEFT JOIN cfg_deployments d ON d.id=f.deployment_id
                          LEFT JOIN cfg_strategies s ON s.id=d.strategy_id
                          LEFT JOIN pt_broker_deals bd ON bd.account_id=f.account_id AND bd.ticket=f.broker_deal_id
                          WHERE f.at >= %s AND f.at < %s{mode_sql}""", [since, until, *margs]).fetchall()
    ccys = [r['base_currency'] for r in rows if r['base_currency']]
    report = min(set(ccys), key=lambda c: (-ccys.count(c), c)) if ccys else 'USD'   # most common; ties by code (deterministic)
    out: dict = {}
    missing = set()
    for r in rows:
        x = out.setdefault(r['label'], {'label': r['label'], 'fills': 0, 'quantity': ZERO, 'slip_n': 0, 'slip_bps_sum': ZERO, 'slip_cost': ZERO,
                                        'lat': [], 'commission': ZERO, 'positive': 0, 'negative': 0, 'unconverted': {}})
        x['fills'] += 1
        x['quantity'] += D(r['quantity'])
        rate = fx_rate(db, r['currency'], report)
        if rate is None:
            missing.add(r['currency'])
            rate = None
        if r['slippage'] is not None and r['arrival_price']:
            x['slip_n'] += 1
            x['slip_bps_sum'] += D(r['slippage']) / D(r['arrival_price']) * 10000
            if rate is not None:
                x['slip_cost'] += D(r['slippage']) * D(r['quantity']) * (D(r['contract_size']) or Decimal(1)) * rate
            x['positive' if D(r['slippage']) <= 0 else 'negative'] += 1
        if r['latency_ms'] is not None:
            x['lat'].append(int(r['latency_ms']))
        # 0.74.0: broker commission and fees are in the account's currency — converted like slippage, never summed raw;
        # without a rate they stay in their own currency (unconverted) and the currency is reported missing.
        cost = D(r['cost'])
        if cost:
            ccy = r['base_currency'] or r['currency']
            crate = fx_rate(db, ccy, report)
            if crate is None:
                missing.add(ccy)
                x['unconverted'][ccy] = x['unconverted'].get(ccy, ZERO) + cost
            else:
                x['commission'] += cost * crate
    ords = db.execute(f"""SELECT {g.replace('f.', 'o.') if by in ('side', 'mode') else g} AS label, count(*) AS orders,
                                 count(*) FILTER (WHERE o.state='REJECTED') AS rejected, sum(o.quantity) AS ordered, sum(o.filled_qty) AS filled
                          FROM oms_orders o JOIN cfg_accounts a ON a.id=o.account_id JOIN cfg_connections c ON c.id=a.connection_id
                          LEFT JOIN cfg_providers p ON p.id=c.provider_id JOIN cfg_instruments i ON i.id=o.instrument_id
                          LEFT JOIN cfg_deployments d ON d.id=o.deployment_id LEFT JOIN cfg_strategies s ON s.id=d.strategy_id,
                          LATERAL (SELECT o.created_at AS at) f
                          WHERE o.created_at >= %s AND o.created_at < %s{' AND o.mode=%s' if mode else ''} GROUP BY 1""", [since, until, *margs]).fetchall()
    for o in ords:
        x = out.setdefault(o['label'], {'label': o['label'], 'fills': 0, 'quantity': ZERO, 'slip_n': 0, 'slip_bps_sum': ZERO, 'slip_cost': ZERO,
                                        'lat': [], 'commission': ZERO, 'positive': 0, 'negative': 0, 'unconverted': {}})
        x.update({'orders': o['orders'], 'rejected': o['rejected'], 'fill_rate_pct': (D(o['filled']) / D(o['ordered']) * 100).quantize(Decimal('0.1'))
                  if D(o['ordered']) else None, 'reject_rate_pct': round(100 * o['rejected'] / o['orders'], 1) if o['orders'] else None})
    result = []
    for x in out.values():
        lat = sorted(x.pop('lat'))
        n = x.pop('slip_n')
        result.append({**x, 'avg_slippage_bps': (x.pop('slip_bps_sum') / n).quantize(Decimal('0.01')) if n else None,
                       'slippage_cost': x.pop('slip_cost').quantize(Decimal('0.01')), 'commission': x['commission'].quantize(Decimal('0.01')),
                       'latency_avg_ms': round(sum(lat) / len(lat)) if lat else None, 'latency_p95_ms': lat[min(len(lat) - 1, int(len(lat) * 0.95))] if lat else None,
                       'latency_max_ms': lat[-1] if lat else None, 'price_improved': x.pop('positive'), 'worse_than_arrival': x.pop('negative')})
    result.sort(key=lambda r: str(r['label']))
    tot_cost = sum((r['slippage_cost'] for r in result), ZERO)
    unconverted: dict = {}
    for r in result:
        for ccy, v in r['unconverted'].items():
            unconverted[ccy] = unconverted.get(ccy, ZERO) + v
    return {'by': by, 'currency': report, 'rows': result, 'slippage_cost_total': tot_cost, 'commission_total': sum((r['commission'] for r in result), ZERO),
            'commission_unconverted': unconverted,   # 0.74.0: per currency, where no rate to the report currency was found
            'missing_fx': sorted(missing), 'from': since.isoformat(), 'to': until.isoformat(),
            'note': 'Slippage = fill price against the arrival price (the ask to buy, the bid to sell, when the order was decided); positive = worse.'}


# ---------- trade journal ----------

def journal(db, since: datetime | None = None, until: datetime | None = None, account_id=None, excursions: bool = True, limit: int = 500) -> dict:
    """Round trips per book (account, instrument, deployment, mode): opened when flat → not flat, closed when flat again;
    a flip closes the trip and opens the next with the remainder."""
    since = since or _now() - timedelta(days=90)
    until = until or _now() + timedelta(minutes=1)
    args: list = [until]
    acc = ''
    if account_id:
        acc = ' AND f.account_id=%s'; args.append(str(account_id))
    fills = db.execute(f"""SELECT f.*, i.symbol, i.contract_size, a.code AS account_code, s.code AS strategy_code,
                                  COALESCE(bd.commission, 0) + COALESCE(bd.fee, 0) + COALESCE(bd.swap, 0) AS cost
                           FROM oms_fills f JOIN cfg_instruments i ON i.id=f.instrument_id JOIN cfg_accounts a ON a.id=f.account_id
                           LEFT JOIN cfg_deployments d ON d.id=f.deployment_id LEFT JOIN cfg_strategies s ON s.id=d.strategy_id
                           LEFT JOIN pt_broker_deals bd ON bd.account_id=f.account_id AND bd.ticket=f.broker_deal_id
                           WHERE f.at < %s{acc} ORDER BY f.at, f.id""", args).fetchall()
    books: dict = {}
    trips: list = []
    for f in fills:
        k = (str(f['account_id']), str(f['instrument_id']), str(f['deployment_id']), f['mode'])
        b = books.setdefault(k, {'qty': ZERO, 'trip': None})
        signed = D(f['quantity']) if f['side'] == 'BUY' else -D(f['quantity'])
        before = b['qty']
        after = before + signed
        if before == 0:
            b['trip'] = {'account': f['account_code'], 'symbol': f['symbol'], 'strategy': f['strategy_code'] or 'Manual', 'mode': f['mode'],
                         'account_id': str(f['account_id']), 'instrument_id': str(f['instrument_id']), 'side': 'LONG' if signed > 0 else 'SHORT',
                         'opened_at': f['at'], 'entry_qty': ZERO, 'entry_value': ZERO, 'exit_qty': ZERO, 'exit_value': ZERO, 'max_qty': ZERO,
                         'realised': ZERO, 'costs': ZERO, 'fills': 0, 'currency': f['currency']}
        t = b['trip']
        t['fills'] += 1
        t['realised'] += D(f['realised_pnl'])
        t['costs'] += D(f['cost'])
        opening = before == 0 or (before > 0) == (signed > 0)
        if opening:
            t['entry_qty'] += abs(signed); t['entry_value'] += abs(signed) * D(f['price'])
        else:
            closing = min(abs(before), abs(signed))
            t['exit_qty'] += closing; t['exit_value'] += closing * D(f['price'])
            if after != 0 and (after > 0) != (before > 0):  # flipped: the remainder opens a new trip
                t['closed_at'] = f['at']
                trips.append(t)
                b['trip'] = {**t, 'side': 'LONG' if after > 0 else 'SHORT', 'opened_at': f['at'], 'entry_qty': abs(after), 'entry_value': abs(after) * D(f['price']),
                             'exit_qty': ZERO, 'exit_value': ZERO, 'max_qty': abs(after), 'realised': ZERO, 'costs': ZERO, 'fills': 1}
                b['trip'].pop('closed_at', None)
                b['qty'] = after
                continue
        t['max_qty'] = max(t['max_qty'], abs(after))
        b['qty'] = after
        if after == 0:
            t['closed_at'] = f['at']
            trips.append(t)
            b['trip'] = None
    open_trips = [b['trip'] for b in books.values() if b['trip']]
    out = []
    for t in [x for x in trips if x['closed_at'] >= since][-limit:] + open_trips:
        entry = (t['entry_value'] / t['entry_qty']) if t['entry_qty'] else None
        exit_ = (t['exit_value'] / t['exit_qty']) if t['exit_qty'] else None
        row = {**{k: v for k, v in t.items() if k not in ('entry_value', 'exit_value')}, 'avg_entry': entry, 'avg_exit': exit_,
               'net': t['realised'] + t['costs'], 'open': 'closed_at' not in t,
               'duration_minutes': round(((t.get('closed_at') or _now()) - t['opened_at']).total_seconds() / 60, 1)}
        if excursions and entry is not None and len(out) < 300:
            row.update(_excursion(db, t, entry))
        out.append(row)
    closed = [r for r in out if not r['open']]
    wins = [r for r in closed if r['realised'] > 0]
    return {'trips': list(reversed(out)), 'summary': {'closed': len(closed), 'open': len(out) - len(closed), 'wins': len(wins),
                                                      'win_rate_pct': round(100 * len(wins) / len(closed), 1) if closed else None,
                                                      'net': sum((r['net'] for r in closed), ZERO),
                                                      'avg_minutes': round(sum(r['duration_minutes'] for r in closed) / len(closed), 1) if closed else None}}


def _excursion(db, t: dict, entry: Decimal) -> dict:
    """Best and worst price move while the trip was open (M1 bars of the account's price source), in price units."""
    from .common import quote
    q = quote(db, t['account_id'], t['instrument_id'])
    if not q:
        return {}
    r = db.execute("SELECT max(high) AS hi, min(low) AS lo FROM md_bars WHERE account_id=%s AND broker_symbol=%s AND timeframe='M1' AND bar_time BETWEEN %s AND %s",
                   (q['account_id'], q['broker_symbol'], t['opened_at'], t.get('closed_at') or _now())).fetchone()
    if not r or r['hi'] is None:
        return {}
    hi, lo = D(r['hi']), D(r['lo'])
    long_ = t['side'] == 'LONG'
    return {'mfe': (hi - entry) if long_ else (entry - lo), 'mae': (entry - lo) if long_ else (hi - entry)}


# ---------- statements ----------

def statement(db, account_id, day_from: date, day_to: date) -> dict:
    if day_from > day_to:
        raise HTTPException(422, 'The start date must be on or before the end date.')
    if (day_to - day_from).days > 400:
        raise HTTPException(422, 'At most 400 days per statement.')
    acc = db.execute('SELECT code, base_currency FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone()
    if not acc:
        raise HTTPException(404, 'Account not found.')
    start = datetime.combine(day_from, datetime.min.time(), timezone.utc)
    end = datetime.combine(day_to + timedelta(days=1), datetime.min.time(), timezone.utc)
    rows = db.execute("""SELECT (f.at AT TIME ZONE 'UTC')::date AS day, f.mode, f.currency, count(*) AS fills, sum(f.quantity) AS quantity,
                                sum(f.quantity * f.price * COALESCE(i.contract_size, 1)) AS turnover, sum(f.realised_pnl) AS realised,
                                sum(COALESCE(bd.commission, 0) + COALESCE(bd.fee, 0)) AS commission, sum(COALESCE(bd.swap, 0)) AS swap
                         FROM oms_fills f JOIN cfg_instruments i ON i.id=f.instrument_id
                         LEFT JOIN pt_broker_deals bd ON bd.account_id=f.account_id AND bd.ticket=f.broker_deal_id
                         WHERE f.account_id=%s AND f.at >= %s AND f.at < %s GROUP BY 1, 2, 3 ORDER BY 1""", (str(account_id), start, end)).fetchall()
    eq = {r['day']: r for r in db.execute("""SELECT DISTINCT ON ((at AT TIME ZONE 'UTC')::date) (at AT TIME ZONE 'UTC')::date AS day, equity, realised, unrealised
                                              FROM pf_equity WHERE account_id=%s AND book='ALL' AND at >= %s AND at < %s ORDER BY (at AT TIME ZONE 'UTC')::date, at DESC""",
                                           (str(account_id), start, end)).fetchall()}
    bk = {r['day']: r for r in db.execute("""SELECT DISTINCT ON ((at AT TIME ZONE 'UTC')::date) (at AT TIME ZONE 'UTC')::date AS day, money
                                              FROM pt_broker_snapshots WHERE account_id=%s AND ok AND at >= %s AND at < %s
                                              ORDER BY (at AT TIME ZONE 'UTC')::date, at DESC""", (str(account_id), start, end)).fetchall()}
    days: dict = {}
    missing = set()
    for r in rows:
        d = days.setdefault(r['day'], {'day': r['day'].isoformat(), 'fills': 0, 'quantity': ZERO, 'turnover': ZERO, 'realised': ZERO, 'commission': ZERO,
                                       'swap': ZERO, 'modes': set(), 'missing_fx': set()})
        rate = fx_rate(db, r['currency'], acc['base_currency'])
        if rate is None:
            missing.add(r['currency'])
            d['missing_fx'].add(r['currency'])
        else:
            d['turnover'] += D(r['turnover']) * rate
            d['realised'] += D(r['realised']) * rate
        d['fills'] += r['fills']; d['quantity'] += D(r['quantity'])
        d['commission'] += D(r['commission']); d['swap'] += D(r['swap'])
        d['modes'].add(r['mode'])
    for day in sorted(set(days) | set(eq) | set(bk)):
        d = days.setdefault(day, {'day': day.isoformat(), 'fills': 0, 'quantity': ZERO, 'turnover': ZERO, 'realised': ZERO, 'commission': ZERO,
                                  'swap': ZERO, 'modes': set(), 'missing_fx': set()})
        if day in eq:
            d.update({'corei_equity': D(eq[day]['equity']), 'unrealised': D(eq[day]['unrealised'])})
        if day in bk:
            m = bk[day]['money'] or {}
            d.update({'broker_balance': m.get('balance'), 'broker_equity': m.get('equity')})
    out = [{**d, 'modes': sorted(d['modes']), 'missing_fx': sorted(d['missing_fx']), 'net': d['realised'] + d['commission'] + d['swap']} for _, d in sorted(days.items())]
    return {'account': acc['code'], 'currency': acc['base_currency'], 'from': day_from.isoformat(), 'to': day_to.isoformat(), 'days': out,
            'totals': {k: sum((x[k] for x in out), ZERO) for k in ('fills', 'quantity', 'turnover', 'realised', 'commission', 'swap', 'net')},
            'missing_fx': sorted(missing), 'note': 'Commission and swap come from the broker\'s deals (MT5); paper fills have none.'}


# ---------- audit trail ----------

def order_events(db, since: datetime | None = None, until: datetime | None = None, account_id=None, state: str | None = None, actor: str | None = None,
                 search: str | None = None, limit: int = 1000) -> list[dict]:
    where, args = ['e.at >= %s', 'e.at < %s'], [since or _now() - timedelta(days=7), until or _now() + timedelta(minutes=1)]
    if account_id:
        where.append('o.account_id=%s'); args.append(str(account_id))
    if state:
        where.append('e.state_to=%s'); args.append(state)
    if actor:
        where.append('e.actor ILIKE %s'); args.append(f'%{actor}%')
    if search:
        where.append('(o.client_order_id ILIKE %s OR o.broker_tag ILIKE %s OR o.broker_order_id ILIKE %s OR o.id::text ILIKE %s)')
        args += [f'%{search}%'] * 4
    rows = db.execute(f"""SELECT e.*, o.client_order_id, o.broker_tag, o.broker_order_id, o.side, o.quantity, o.mode, o.source, a.code AS account_code, i.symbol
                          FROM oms_order_events e JOIN oms_orders o ON o.id=e.order_id JOIN cfg_accounts a ON a.id=o.account_id
                          JOIN cfg_instruments i ON i.id=o.instrument_id WHERE {' AND '.join(where)} ORDER BY e.id DESC LIMIT %s""", [*args, limit]).fetchall()
    return [store.clean(r) for r in rows]


def to_csv(rows: list[dict], columns: list[str] | None = None) -> str:
    buf = io.StringIO()
    if not rows:
        return ''
    cols = columns or [c for c in rows[0].keys() if not isinstance(rows[0][c], (dict, list, set))]
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([(format(v.normalize(), 'f') if isinstance(v, Decimal) else v.isoformat() if isinstance(v, (datetime, date)) else
                     json.dumps(v, default=str) if isinstance(v, (dict, list)) else v) if v is not None else '' for v in (r.get(c) for c in cols)])
    return buf.getvalue()


def overview(db) -> dict:
    open_breaks = db.execute("SELECT kind, count(*) AS n FROM pt_breaks WHERE state='OPEN' GROUP BY 1").fetchall()
    last = db.execute("""SELECT a.id AS account_id, a.code, c.environment, r.at, r.status, r.kind, r.detail, r.coverage,
                                COALESCE(b.n, 0) AS breaks
                         FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                         LEFT JOIN LATERAL (SELECT at, status, kind, detail, coverage FROM pt_recon_runs
                                            WHERE account_id=a.id ORDER BY at DESC, id DESC LIMIT 1) r ON true
                         LEFT JOIN (SELECT account_id, count(*) AS n FROM pt_breaks WHERE state='OPEN' GROUP BY account_id) b
                           ON b.account_id=a.id
                         WHERE a.status <> 'ARCHIVED' OR b.n > 0
                         ORDER BY breaks DESC, a.code""").fetchall()
    today = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    fills = db.execute('SELECT count(*) AS n, avg(latency_ms) AS lat FROM oms_fills WHERE at >= %s', (today,)).fetchone()
    return {'open_breaks': {r['kind']: r['n'] for r in open_breaks}, 'open_total': sum(r['n'] for r in open_breaks),
            'accounts': [store.clean(r) for r in last], 'fills_today': fills['n'], 'avg_latency_today_ms': round(float(fills['lat'])) if fills['lat'] else None,
            'unknown_orders': db.execute("SELECT count(*) AS n FROM oms_orders WHERE state='UNKNOWN'").fetchone()['n']}
