"""Database reads and writes for the collector and the market-data screens.

The collector writes in one transaction per second: ticks (COPY into the day's
partition), latest prices, bars, quality minutes, events, plan health and its status. Events of
WARNING/CRITICAL severity also queue alerts (MARKET_DATA or DATA_INTEGRITY).

Automatic backfill after an outage remembers failures: a plan whose last N automatic jobs for a timeframe failed
(policy md_backfill_max_failures, default 3) waits before the next try, doubling from 15 minutes up to 6 hours, and
a plan whose symbol the source does not list is never backfilled automatically. Manual backfill is unchanged.
Must never: use binary floating point for order values (prices are stored as received; the order path converts to Decimal), or delete rows outside retention.
"""
from __future__ import annotations


import logging
from datetime import date, datetime, timezone
from typing import Any, Iterable
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from .. import config_store as store

log = logging.getLogger('corei.md.store')

ALERT_KINDS = {'DISCONNECTED', 'FEED_SWITCH', 'FEED_RESTORED', 'STALE', 'GAP', 'DEVIATION', 'BACKLOG', 'ERROR', 'CLOCK_SKEW', 'SYMBOL_INVALID',
               'BACKFILL_HELD'}
INTEGRITY_KINDS = {'VERIFY', 'BACKUP', 'DISK', 'ARCHIVE'}


def active_plans() -> list[dict]:
    with store.transaction('read') as db:
        return [dict(r) for r in db.execute('''SELECT p.*, a.code AS account_code, a.external_account_id, a.connection_id, a.status AS account_status,
                c.platform, c.environment, pr.holidays, i.market AS instrument_market, i.asset_class AS instrument_class,
                COALESCE((SELECT (s.spec->>'digits')::int FROM cfg_symbol_specs s WHERE s.account_id=p.account_id AND s.broker_symbol=p.broker_symbol
                          ORDER BY s.read_at DESC LIMIT 1), 5) AS digits,
                EXISTS (SELECT 1 FROM cfg_deployments d WHERE d.instrument_id=p.instrument_id AND d.account_id=p.account_id AND d.status='ACTIVE') AS deployed
            FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id JOIN cfg_connections c ON c.id=a.connection_id
            JOIN cfg_providers pr ON pr.id=c.provider_id LEFT JOIN cfg_instruments i ON i.id=p.instrument_id
            WHERE p.status='ACTIVE' ''').fetchall()]


def holidays() -> dict[str, frozenset]:
    """Exchange holidays by calendar code, from the calendar's HOLIDAY events (Intelligence › Calendar), as local dates
    (India: IST). Used for market hours: an INR HOLIDAY event closes every Indian market; an NSE, BSE or MCX event
    (imported from Upstox) closes that exchange."""
    try:
        with store.transaction('read') as db:
            rows = db.execute("""SELECT currency, (at AT TIME ZONE CASE WHEN currency IN ('INR', 'NSE', 'BSE', 'MCX') THEN 'Asia/Kolkata' ELSE 'UTC' END)::date AS day
                                  FROM intel_events WHERE impact='HOLIDAY' AND at > now() - interval '2 days' AND at < now() + interval '400 days'""").fetchall()
    except Exception:  # noqa: BLE001 - calendar not migrated yet
        return {}
    out: dict[str, set] = {}
    for r in rows:
        out.setdefault(r['currency'], set()).add(r['day'])
    return {k: frozenset(v) for k, v in out.items()}


def unknown_symbols() -> dict[str, dict[str, list[str]]]:
    """Active plans whose symbol is not in their source's symbol list (only sources that have a list), with up to
    five close matches each: {account_id: {broker_symbol: [suggestions]}}."""
    with store.transaction('read') as db:
        rows = db.execute("""SELECT p.account_id, p.broker_symbol,
                COALESCE((SELECT array_agg(k.broker_symbol ORDER BY length(k.broker_symbol), k.broker_symbol) FROM (
                    SELECT c.broker_symbol FROM md_symbol_catalog c WHERE c.account_id=p.account_id
                    AND (lower(c.broker_symbol) LIKE '%%' || lower(split_part(p.broker_symbol, '|', -1)) || '%%'
                         OR lower(c.display_symbol) = lower(split_part(p.broker_symbol, '|', -1)))
                    ORDER BY length(c.broker_symbol) LIMIT 5) k), '{}') AS suggestions
            FROM md_collection_plans p
            WHERE p.status='ACTIVE'
              AND EXISTS (SELECT 1 FROM md_symbol_catalog c WHERE c.account_id=p.account_id)
              AND NOT EXISTS (SELECT 1 FROM md_symbol_catalog c WHERE c.account_id=p.account_id AND c.broker_symbol=p.broker_symbol)""").fetchall()
    out: dict[str, dict[str, list[str]]] = {}
    for r in rows:
        out.setdefault(str(r['account_id']), {})[r['broker_symbol']] = list(r['suggestions'] or [])
    return out


def paused_scopes() -> set[str]:
    with store.transaction('read') as db:
        return {r['scope'] for r in db.execute('SELECT scope FROM md_controls WHERE paused').fetchall()}


def policy(key: str, default: Any) -> Any:
    with store.transaction('read') as db:
        return store.policy(db, key, default)


def ensure_partitions(db, days: Iterable[date]) -> None:
    """One cheap call per day per batch, never cached: a cache went stale when a partition was dropped
    (archive, operator) or the schema changed, and the write then failed until restart."""
    for day in sorted(set(days)):
        db.execute('SELECT md_ensure_partition(%s)', (day,))


def write(batch: dict) -> None:
    """batch: ticks [tuple], latest {key: tuple}, bars [dict], quality [dict], events [dict], status {account_id: dict}."""
    ticks, latest, bars, quality, events, status, health = (batch.get(k) for k in ('ticks', 'latest', 'bars', 'quality', 'events', 'status', 'health'))
    depth = batch.get('depth')
    if not any((ticks, latest, bars, quality, events, status, health, depth)):
        return
    with store.transaction('write') as db:
        if ticks:
            ensure_partitions(db, (t[4].date() for t in ticks))
            with db.cursor() as cur, cur.copy('COPY md_ticks (account_id, broker_symbol, plan_id, source_time, received_at, seq, bid, ask, last, volume, backfilled) '
                                              'FROM STDIN') as copy:
                for row in ticks:
                    copy.write_row(row)
        if latest:
            with db.cursor() as cur:
                cur.executemany('''INSERT INTO md_latest(account_id, broker_symbol, bid, ask, last, source_time, received_at, seq)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (account_id, broker_symbol) DO UPDATE SET bid=EXCLUDED.bid, ask=EXCLUDED.ask,
                    last=EXCLUDED.last, source_time=EXCLUDED.source_time, received_at=EXCLUDED.received_at, seq=EXCLUDED.seq''', list(latest.values()))
            db.execute("SELECT pg_notify('md_latest', %s)", (str(len(latest)),))
        if depth:   # 1.29.0: order-book depth for liquidity risk
            from ..riskintel import depth as _depth
            for account_id, symbol, bids, asks, rx in depth.values():
                _depth.save(db, account_id, symbol, bids, asks, 'COLLECTOR', rx)
        if bars:
            save_bars(db, bars)
        if quality:
            with db.cursor() as cur:
                cur.executemany('''INSERT INTO md_quality(account_id, broker_symbol, minute, ticks, latency_p50_ms, latency_p95_ms, max_gap_ms, spread_avg,
                        spread_max, frozen_ms, spikes, deviation_bp, score)
                    VALUES (%(account_id)s,%(broker_symbol)s,%(minute)s,%(ticks)s,%(latency_p50_ms)s,%(latency_p95_ms)s,%(max_gap_ms)s,%(spread_avg)s,
                        %(spread_max)s,%(frozen_ms)s,%(spikes)s,%(deviation_bp)s,%(score)s)
                    ON CONFLICT (account_id, broker_symbol, minute) DO UPDATE SET ticks=md_quality.ticks + EXCLUDED.ticks,
                        latency_p95_ms=GREATEST(md_quality.latency_p95_ms, EXCLUDED.latency_p95_ms), score=LEAST(md_quality.score, EXCLUDED.score)''', quality)
        for e in events or []:
            save_event(db, e)
        if health:
            save_health(db, list(health.values()))
        for account_id, s in (status or {}).items():
            db.execute('''INSERT INTO md_collector_status(account_id, state, host, port, pid, subscribed, ticks_total, lag_ms, backlog,
                    server_offset_minutes, started_at, heartbeat_at, last_error, route, clock_skew_ms, feed)
                VALUES (%(account_id)s,%(state)s,%(host)s,%(port)s,%(pid)s,%(subscribed)s,%(ticks_total)s,%(lag_ms)s,%(backlog)s,
                    %(server_offset_minutes)s,%(started_at)s,now(),%(last_error)s,%(route)s,%(clock_skew_ms)s,%(feed)s)
                ON CONFLICT (account_id) DO UPDATE SET state=EXCLUDED.state, host=EXCLUDED.host, port=EXCLUDED.port, pid=EXCLUDED.pid,
                    subscribed=EXCLUDED.subscribed, ticks_total=EXCLUDED.ticks_total, lag_ms=EXCLUDED.lag_ms, backlog=EXCLUDED.backlog,
                    server_offset_minutes=EXCLUDED.server_offset_minutes, started_at=EXCLUDED.started_at, heartbeat_at=now(),
                    last_error=EXCLUDED.last_error, route=EXCLUDED.route, clock_skew_ms=EXCLUDED.clock_skew_ms, feed=EXCLUDED.feed''',
                       {'account_id': account_id, 'route': None, 'clock_skew_ms': None, 'feed': None, **s})


def save_health(db, rows: list[dict]) -> None:
    """Upsert plan health; `since` moves only when the state changes; a row without a price time keeps the last one."""
    sql = """INSERT INTO md_plan_health(plan_id, account_id, broker_symbol, state, detail, suggestions, last_price_at,
                consecutive_errors, last_error, since, updated_at)
            SELECT %(plan_id)s, %(account_id)s, %(broker_symbol)s, %(state)s, %(detail)s, %(suggestions)s, %(last_price_at)s,
                %(consecutive_errors)s, %(last_error)s, now(), now()
            WHERE EXISTS (SELECT 1 FROM md_collection_plans WHERE id=%(plan_id)s)
            ON CONFLICT (plan_id) DO UPDATE SET state=EXCLUDED.state, detail=EXCLUDED.detail, suggestions=EXCLUDED.suggestions,
                last_price_at=COALESCE(EXCLUDED.last_price_at, md_plan_health.last_price_at), consecutive_errors=EXCLUDED.consecutive_errors,
                last_error=EXCLUDED.last_error, updated_at=now(),
                since=CASE WHEN md_plan_health.state=EXCLUDED.state THEN md_plan_health.since ELSE now() END"""
    with db.cursor() as cur:
        cur.executemany(sql, [{**r, 'suggestions': Jsonb(r.get('suggestions') or [])} for r in rows])


BAR_LABELS = ('price_basis', 'volume_kind', 'anchor', 'time_basis', 'derivation')


def save_bars(db, bars: list[dict]) -> None:
    """Bars carry how they were made (BAR_LABELS); a bar without labels stores NULLs (made before 0.54.0)."""
    bars = [{**{k: None for k in BAR_LABELS}, **b} for b in bars]
    built = [b for b in bars if b.get('source', 'BUILT') == 'BUILT']
    broker = [b for b in bars if b.get('source') == 'BROKER']
    columns = ('account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, spread_avg, volume, source, complete, '
               + ', '.join(BAR_LABELS))
    values = ('%(account_id)s,%(broker_symbol)s,%(timeframe)s,%(bar_time)s,%(open)s,%(high)s,%(low)s,%(close)s,%(ticks)s,'
              '%(spread_avg)s,%(volume)s,%(source)s,%(complete)s,' + ','.join(f'%({k})s' for k in BAR_LABELS))
    with db.cursor() as cur:
        if built:
            # Our own bars replace our own partial bars, never a broker bar already there.
            cur.executemany(f'''INSERT INTO md_bars({columns}) VALUES ({values}) ON CONFLICT (account_id, broker_symbol, timeframe, bar_time)
                DO UPDATE SET open=EXCLUDED.open, high=EXCLUDED.high, low=EXCLUDED.low, close=EXCLUDED.close, ticks=EXCLUDED.ticks,
                spread_avg=EXCLUDED.spread_avg, volume=EXCLUDED.volume, complete=EXCLUDED.complete, price_basis=EXCLUDED.price_basis,
                volume_kind=EXCLUDED.volume_kind, anchor=EXCLUDED.anchor, time_basis=EXCLUDED.time_basis, derivation=EXCLUDED.derivation
                WHERE md_bars.source='BUILT' ''',
                            [{'source': 'BUILT', **b} for b in built])
        if broker:
            # Broker history fills gaps only; bars we built from live prices are kept.
            cur.executemany(f'INSERT INTO md_bars({columns}) VALUES ({values}) ON CONFLICT DO NOTHING', broker)


def record_event(db, kind: str, severity: str = 'INFO', detail: dict | None = None, account_id: Any = None,
                 broker_symbol: str | None = None, plan_id: Any = None, at: datetime | None = None) -> None:
    if plan_id is not None and (broker_symbol is None or account_id is None):
        # Every event names its symbol and account (backfill failures used to show neither).
        p = db.execute('SELECT account_id, broker_symbol FROM md_collection_plans WHERE id=%s', (plan_id,)).fetchone()
        if p:
            account_id, broker_symbol = account_id or p['account_id'], broker_symbol or p['broker_symbol']
    db.execute('INSERT INTO md_events(at, account_id, broker_symbol, plan_id, kind, severity, detail) VALUES (COALESCE(%s, now()),%s,%s,%s,%s,%s,%s)',
               (at, account_id, broker_symbol, plan_id, kind, severity, Jsonb(detail or {})))
    if severity in ('WARNING', 'CRITICAL') and (kind in ALERT_KINDS or kind in INTEGRITY_KINDS):
        from ..alerts import enqueue
        where = f' {broker_symbol}' if broker_symbol else ''
        enqueue(db, 'DATA_INTEGRITY' if kind in INTEGRITY_KINDS else 'MARKET_DATA', severity,
                f'Market data{where}: {kind.replace("_", " ").lower()}', ', '.join(f'{k}: {v}' for k, v in (detail or {}).items())[:1500],
                {'plan_id': plan_id, 'account_id': account_id, 'symbol': broker_symbol})


def save_event(db, e: dict) -> None:
    """One queued event inside a batch, in its own savepoint (1.47.1). An event the database refuses (a kind it does not
    know, a missing record) must not undo the prices beside it: on 27 Dec 2026 one such event stopped every write for
    3.5 hours. It is recorded as an ERROR that names what was refused and why, so nothing disappears silently."""
    try:
        with db.transaction():
            record_event(db, **e)
        return
    except (psycopg.errors.IntegrityError, psycopg.errors.DataError) as exc:
        reason = (getattr(exc.diag, 'message_primary', None) or str(exc))[:300]
    log.error('Market-data event %s could not be saved (%s); recorded as an ERROR event instead', e.get('kind'), reason)
    told = {'message': 'An event could not be saved and is recorded here instead', 'refused_kind': e.get('kind'),
            'refused_severity': e.get('severity'), 'reason': reason, 'refused_detail': e.get('detail') or {}}
    for ids in ({k: e.get(k) for k in ('account_id', 'broker_symbol', 'plan_id')}, {'broker_symbol': e.get('broker_symbol')}):
        try:
            with db.transaction():
                record_event(db, 'ERROR', 'WARNING', told, **ids)
            return
        except (psycopg.errors.IntegrityError, psycopg.errors.DataError):
            continue   # the refused part was the account or plan it named: say it without them


def event(kind: str, severity: str = 'INFO', **kwargs) -> None:
    with store.transaction('write') as db:
        record_event(db, kind, severity, **kwargs)


# ---------- feed selection ----------

def feed_state() -> dict[str, dict]:
    with store.transaction('read') as db:
        return {str(r['instrument_id']): dict(r) for r in db.execute('SELECT * FROM md_feed_state').fetchall()}


def switch_feed(instrument_id: Any, plan_id: Any, kind: str, reason: str, detail: dict, frozen: bool = False) -> None:
    with store.transaction('write') as db:
        db.execute('INSERT INTO md_feed_state(instrument_id, active_plan_id, switched_at, reason, frozen, frozen_since) VALUES (%s,%s,now(),%s,%s,NULL) '
                   'ON CONFLICT (instrument_id) DO UPDATE SET active_plan_id=EXCLUDED.active_plan_id, switched_at=now(), reason=EXCLUDED.reason, '
                   'frozen=EXCLUDED.frozen, frozen_since=NULL',
                   (instrument_id, plan_id, reason, frozen))
        record_event(db, kind, 'CRITICAL' if kind == 'FEED_SWITCH' else 'WARNING', {**detail, 'reason': reason}, plan_id=plan_id)


def freeze_feed(instrument_id: Any, plan_id: Any, reason: str, detail: dict) -> None:
    """No healthy price source for the instrument (S-2.1): the pre-trade check refuses new risk on it until one recovers."""
    with store.transaction('write') as db:
        db.execute('INSERT INTO md_feed_state(instrument_id, active_plan_id, switched_at, reason, frozen, frozen_since) VALUES (%s,%s,now(),%s,true,now()) '
                   'ON CONFLICT (instrument_id) DO UPDATE SET reason=EXCLUDED.reason, frozen=true, frozen_since=now()',
                   (instrument_id, plan_id, reason))
        record_event(db, 'FEED_FROZEN', 'CRITICAL', {**detail, 'reason': reason,
                                                     'next_step': 'No source has a healthy price: new orders on this instrument are refused until one recovers.'},
                     plan_id=plan_id)


# ---------- disk guard ----------

def pause_for_disk(used_pct: float, limit: float) -> list[str]:
    with store.transaction('write') as db:
        rows = db.execute('''UPDATE md_collection_plans SET status='PAUSED', status_reason=%s, version=version+1, updated_by='collector', updated_at=now()
            WHERE status='ACTIVE' AND purpose IN ('RESEARCH','MONITORING') RETURNING id, code''',
                          (f'Paused automatically: disk {used_pct:.1f}% used (limit {limit}%)',)).fetchall()
        for r in rows:
            store.audit(db, 'collector', 'MD_DISK_PAUSE', 'md_plan', r['id'], None, {'code': r['code'], 'disk_used_pct': used_pct})
        if rows:
            record_event(db, 'DISK', 'CRITICAL', {'used_pct': round(used_pct, 1), 'limit_pct': limit, 'paused_plans': [r['code'] for r in rows]})
        return [r['code'] for r in rows]


# ---------- backfill jobs ----------

def open_jobs(plan_ids: list) -> list[dict]:
    if not plan_ids:
        return []
    with store.transaction('read') as db:
        return [dict(r) for r in db.execute("SELECT * FROM md_jobs WHERE plan_id = ANY(%s) AND status IN ('QUEUED','RUNNING') ORDER BY created_at",
                                            (plan_ids,)).fetchall()]


def job_status(job_id: Any) -> str | None:
    with store.transaction('read') as db:
        row = db.execute('SELECT status FROM md_jobs WHERE id=%s', (job_id,)).fetchone()
        return row['status'] if row else None


def job_progress(job_id: Any, status: str, done_until: datetime | None = None, bars: list[dict] | None = None,
                 error: str | None = None) -> None:
    with store.transaction('write') as db:
        if bars:
            save_bars(db, bars)
        row = db.execute('''UPDATE md_jobs SET status=%s, done_until=COALESCE(%s, done_until), bars_saved=bars_saved+%s, error=%s, updated_at=now()
            WHERE id=%s AND status IN ('QUEUED','RUNNING') RETURNING *''', (status, done_until, len(bars or []), error, job_id)).fetchone()
        if row and status in ('DONE', 'FAILED'):
            record_event(db, 'BACKFILL', 'WARNING' if status == 'FAILED' else 'INFO',
                         {'job': str(job_id), 'timeframe': row['timeframe'], 'bars_saved': row['bars_saved'], 'status': status,
                          **({'error': error} if error else {})}, plan_id=row['plan_id'])


def backfill_hold(db, plan_id: Any, timeframe: str, now: datetime | None = None) -> str | None:
    """Why an automatic backfill should wait, or None. When the last automatic jobs for this plan × timeframe (since
    the last success) all failed, md_backfill_max_failures or more of them: wait 15 min × 2^(extra failures), ≤ 6 h."""
    from datetime import timedelta
    limit = int(store.policy(db, 'md_backfill_max_failures', 3) or 0)
    if limit <= 0:
        return None
    rows = db.execute("""SELECT status, error, updated_at FROM md_jobs WHERE plan_id=%s AND timeframe=%s AND requested_by='collector'
                         AND status IN ('DONE','FAILED') ORDER BY updated_at DESC LIMIT 20""", (plan_id, timeframe)).fetchall()
    failed = 0
    for r in rows:
        if r['status'] != 'FAILED':
            break
        failed += 1
    if failed < limit:
        return None
    wait = min(timedelta(hours=6), timedelta(minutes=15) * 2 ** (failed - limit))
    if (now or utcnow()) - rows[0]['updated_at'] < wait:
        return (f"{failed} automatic backfills failed in a row (last: {(rows[0]['error'] or '')[:120]}); "
                f"next try after {int(wait.total_seconds() // 60)} min")
    return None


def queue_gap_backfill(plan_id: Any, timeframe: str, start: datetime, end: datetime) -> bool:
    """After an outage, fetch the missing bars from the broker (marked BROKER), unless repeated failures say wait.
    True when a job was queued (False: held after failures, or one is already queued or running for the plan)."""
    from uuid import uuid4
    with store.transaction('write') as db:
        hold = backfill_hold(db, plan_id, timeframe)
        if hold:
            if not db.execute("SELECT 1 FROM md_events WHERE plan_id=%s AND kind='BACKFILL_HELD' AND at > now() - interval '6 hours'",
                              (plan_id,)).fetchone():
                record_event(db, 'BACKFILL_HELD', 'WARNING', {'timeframe': timeframe, 'reason': hold,
                             'next_step': 'Fix the cause (often the symbol), then run Market data › Backfill by hand.'}, plan_id=plan_id)
            return False
        if not db.execute("SELECT 1 FROM md_jobs WHERE plan_id=%s AND timeframe=%s AND status IN ('QUEUED','RUNNING')", (plan_id, timeframe)).fetchone():
            db.execute('INSERT INTO md_jobs(id, plan_id, timeframe, range_from, range_to, reason, requested_by) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                       (uuid4(), plan_id, timeframe, start, end, 'Fill the outage from broker history', 'collector'))
            return True
        return False


# ---------- screens ----------

def latest(account_id: UUID | None = None) -> list[dict]:
    """Latest price per account × symbol with what the dashboard filters and sorts on: the source (provider,
    technology, environment, role), the instrument, the day range, and the last minute's quality figures."""
    with store.transaction('read') as db:
        rows = db.execute('''SELECT l.*, a.code AS account_code, a.name AS account_name, a.external_account_id,
                c.code AS connection_code, c.platform, c.environment, c.purpose, p.id AS provider_id, p.name AS provider_name, p.kind AS provider_kind,
                extract(epoch FROM now() - l.received_at)::float8 AS age_seconds,
                (extract(epoch FROM l.received_at - l.source_time) * 1000)::float8 AS latency_ms,
                (SELECT (s.spec->>'digits')::int FROM cfg_symbol_specs s WHERE s.account_id=l.account_id AND s.broker_symbol=l.broker_symbol
                          ORDER BY s.read_at DESC LIMIT 1) AS digits,
                q.score, q.ticks AS ticks_last_minute, q.latency_p50_ms, q.spread_avg AS spread_avg_points,
                d.day_open, d.day_high, d.day_low, d.day_time,
                pl.code AS plan_code, pl.purpose AS plan_purpose, pl.feed_role, pl.stale_seconds, pl.instrument_id,
                i.symbol AS instrument_symbol, i.asset_class, h.state AS health, h.detail AS health_detail, h.since AS health_since
            FROM md_latest l JOIN cfg_accounts a ON a.id=l.account_id JOIN cfg_connections c ON c.id=a.connection_id
            JOIN cfg_providers p ON p.id=c.provider_id
            LEFT JOIN LATERAL (SELECT q.score, q.ticks, q.latency_p50_ms, q.spread_avg FROM md_quality q
                WHERE q.account_id=l.account_id AND q.broker_symbol=l.broker_symbol AND q.minute > now() - interval '5 minutes'
                ORDER BY q.minute DESC LIMIT 1) q ON true   -- an old score is not today's quality (no price for days showed Q 100)
            LEFT JOIN LATERAL (SELECT b.open AS day_open, b.high AS day_high, b.low AS day_low, b.bar_time AS day_time FROM md_bars b
                WHERE b.account_id=l.account_id AND b.broker_symbol=l.broker_symbol AND b.timeframe='D1' ORDER BY b.bar_time DESC LIMIT 1) d ON true
            LEFT JOIN md_collection_plans pl ON pl.account_id=l.account_id AND pl.broker_symbol=l.broker_symbol AND pl.status <> 'ARCHIVED'
            LEFT JOIN cfg_instruments i ON i.id=pl.instrument_id
            LEFT JOIN md_plan_health h ON h.plan_id=pl.id''' + (' WHERE l.account_id=%s' if account_id else '') +
                          ' ORDER BY l.broker_symbol, a.code', (account_id,) if account_id else ()).fetchall()
    return [store.clean(r) for r in rows]


def sources() -> list[dict]:
    """Every account that can give prices, with its provider, technology, environment, role, collector state and
    how many plans and prices it has: the dashboard's source picker (scales to many providers)."""
    with store.transaction('read') as db:
        rows = db.execute('''SELECT a.id AS account_id, a.code AS account_code, a.name AS account_name, a.external_account_id, a.status,
                c.id AS connection_id, c.code AS connection_code, c.platform, c.environment, c.purpose, c.settings->>'server_name' AS server_name,
                p.id AS provider_id, p.name AS provider_name, p.kind AS provider_kind, s.state AS collector_state, s.heartbeat_at,
                (SELECT count(*) FROM md_collection_plans pl WHERE pl.account_id=a.id AND pl.status='ACTIVE') AS active_plans,
                (SELECT count(*) FROM md_latest l WHERE l.account_id=a.id) AS symbols_with_prices,
                (SELECT count(*) FROM md_symbol_catalog k WHERE k.account_id=a.id) AS catalogue_symbols
            FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id JOIN cfg_providers p ON p.id=c.provider_id
            LEFT JOIN md_collector_status s ON s.account_id=a.id
            WHERE a.status <> 'ARCHIVED' ORDER BY p.name, c.environment, a.name''').fetchall()
    return [store.clean(r) for r in rows]


def instruments() -> list[dict]:
    """Instruments to pick from: the instrument register plus every broker symbol that is planned or priced, with
    how many sources give it."""
    with store.transaction('read') as db:
        rows = db.execute('''SELECT COALESCE(i.symbol, x.broker_symbol) AS symbol, i.id AS instrument_id, i.name, i.asset_class,
                array_agg(DISTINCT x.broker_symbol) AS broker_symbols, count(DISTINCT x.account_id) AS sources,
                bool_or(x.priced) AS priced
            FROM (SELECT pl.account_id, pl.broker_symbol, pl.instrument_id, EXISTS (SELECT 1 FROM md_latest l WHERE l.account_id=pl.account_id
                         AND l.broker_symbol=pl.broker_symbol) AS priced FROM md_collection_plans pl WHERE pl.status <> 'ARCHIVED'
                  UNION ALL
                  SELECT l.account_id, l.broker_symbol, NULL, true FROM md_latest l
                  WHERE NOT EXISTS (SELECT 1 FROM md_collection_plans pl WHERE pl.account_id=l.account_id AND pl.broker_symbol=l.broker_symbol
                                    AND pl.status <> 'ARCHIVED')) x
            LEFT JOIN cfg_instruments i ON i.id=x.instrument_id
            GROUP BY COALESCE(i.symbol, x.broker_symbol), i.id, i.name, i.asset_class
            UNION ALL
            SELECT i.symbol, i.id, i.name, i.asset_class, ARRAY[]::text[], 0, false FROM cfg_instruments i
            WHERE i.status = 'ACTIVE' AND NOT EXISTS (SELECT 1 FROM md_collection_plans pl WHERE pl.instrument_id=i.id AND pl.status <> 'ARCHIVED')
            ORDER BY 1''').fetchall()
    return [store.clean(r) for r in rows]


def ticks(account_id: UUID, broker_symbol: str, seconds: int = 300, limit: int = 3000) -> list[dict]:
    """The latest prices of one symbol from one account, oldest first (chart and time & sales)."""
    with store.transaction('read') as db:
        rows = db.execute('SELECT received_at, source_time, bid, ask, last, volume FROM md_ticks WHERE account_id=%s AND broker_symbol=%s '
                          'AND received_at > now() - make_interval(secs => %s) ORDER BY received_at DESC, seq DESC LIMIT %s',
                          (account_id, broker_symbol, seconds, limit)).fetchall()
    return [store.clean(r) for r in reversed(rows)]


def quality(account_id: UUID, broker_symbol: str, minutes: int = 60) -> list[dict]:
    with store.transaction('read') as db:
        rows = db.execute("SELECT * FROM md_quality WHERE account_id=%s AND broker_symbol=%s AND minute > now() - make_interval(mins => %s) "
                          'ORDER BY minute DESC', (account_id, broker_symbol, minutes)).fetchall()
    return [store.clean(r) for r in rows]


def quality_summary(hours: int = 24) -> list[dict]:
    """Per account × symbol over the last hours: average score, update rate, latency, spread,
    gaps, spikes and deviation — the broker comparison."""
    with store.transaction('read') as db:
        rows = db.execute('''SELECT q.account_id, a.code AS account_code, c.code AS connection_code, q.broker_symbol,
                p.instrument_id, i.symbol AS instrument_symbol, round(avg(q.score)::numeric, 1)::float8 AS score,
                sum(q.ticks)::bigint AS ticks, round(avg(q.latency_p50_ms)::numeric, 1)::float8 AS latency_p50_ms, round(max(q.latency_p95_ms)::numeric, 1)::float8 AS latency_p95_ms,
                round(avg(q.spread_avg)::numeric, 2)::float8 AS spread_avg, round(max(q.spread_max)::numeric, 2)::float8 AS spread_max,
                round((max(q.max_gap_ms) / 1000)::numeric, 1)::float8 AS max_gap_seconds, sum(q.spikes)::int AS spikes,
                round(avg(abs(q.deviation_bp))::numeric, 2)::float8 AS deviation_bp, count(*) FILTER (WHERE q.ticks = 0) AS empty_minutes
            FROM md_quality q JOIN cfg_accounts a ON a.id=q.account_id JOIN cfg_connections c ON c.id=a.connection_id
            LEFT JOIN md_collection_plans p ON p.account_id=q.account_id AND p.broker_symbol=q.broker_symbol AND p.status <> 'ARCHIVED'
            LEFT JOIN cfg_instruments i ON i.id=p.instrument_id
            WHERE q.minute > now() - make_interval(hours => %s)
            GROUP BY q.account_id, a.code, c.code, q.broker_symbol, p.instrument_id, i.symbol
            ORDER BY i.symbol NULLS LAST, q.broker_symbol, avg(q.score) DESC''', (hours,)).fetchall()
    return [store.clean(r) for r in rows]


def events(limit: int = 200, kind: str | None = None) -> list[dict]:
    with store.transaction('read') as db:
        rows = db.execute('SELECT e.*, a.code AS account_code FROM md_events e LEFT JOIN cfg_accounts a ON a.id=e.account_id'
                          + (' WHERE e.kind=%s' if kind else '') + ' ORDER BY e.id DESC LIMIT %s',
                          ((kind, limit) if kind else (limit,))).fetchall()
    return [store.clean(r) for r in rows]


def collectors() -> list[dict]:
    with store.transaction('read') as db:
        rows = db.execute('''SELECT s.*, a.code AS account_code, a.name AS account_name, extract(epoch FROM now() - s.heartbeat_at)::float8 AS heartbeat_age_seconds,
                (SELECT count(*) FROM md_collection_plans p WHERE p.account_id=s.account_id AND p.status='ACTIVE') AS active_plans,
                (SELECT count(*) FROM md_plan_health h JOIN md_collection_plans p ON p.id=h.plan_id
                 WHERE h.account_id=s.account_id AND p.status='ACTIVE' AND h.state IN ('ERROR','INVALID_SYMBOL','STALE')) AS plans_with_problems
            FROM md_collector_status s JOIN cfg_accounts a ON a.id=s.account_id
            WHERE a.status <> 'ARCHIVED' AND (s.state <> 'STOPPED' OR s.heartbeat_at > now() - interval '1 day')
            ORDER BY a.code''').fetchall()
    from .explain import explain
    return [{**store.clean(r), 'problem': explain(r['last_error']) if r['state'] not in ('CONNECTED', 'STOPPED', 'PAUSED') else None} for r in rows]


def bars(account_id: UUID, broker_symbol: str, timeframe: str, limit: int = 500) -> list[dict]:
    with store.transaction('read') as db:
        rows = db.execute('SELECT * FROM md_bars WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s ORDER BY bar_time DESC LIMIT %s',
                          (account_id, broker_symbol, timeframe, limit)).fetchall()
    return [store.clean(r) for r in rows]


def files(limit: int = 500) -> list[dict]:
    with store.transaction('read') as db:
        rows = db.execute('SELECT f.*, a.code AS account_code FROM md_files f LEFT JOIN cfg_accounts a ON a.id=f.account_id '
                          'ORDER BY f.day DESC, f.kind, f.broker_symbol LIMIT %s', (limit,)).fetchall()
    return [store.clean(r) for r in rows]


def backups(limit: int = 30) -> list[dict]:
    with store.transaction('read') as db:
        return [store.clean(r) for r in db.execute('SELECT * FROM md_backups ORDER BY id DESC LIMIT %s', (limit,)).fetchall()]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------- pre-send price check ----------

def price_check(account_id: UUID, broker_symbol: str) -> dict:
    """Is the live price for this account × symbol fit to trade on? Problems block an
    order; warnings inform. Used by the order check before every order."""
    with store.transaction('read') as db:
        last = db.execute('SELECT *, extract(epoch FROM now() - received_at) AS age FROM md_latest WHERE account_id=%s AND broker_symbol=%s',
                          (account_id, broker_symbol)).fetchone()
        plan = db.execute("SELECT * FROM md_collection_plans WHERE account_id=%s AND broker_symbol=%s AND status <> 'ARCHIVED'",
                          (account_id, broker_symbol)).fetchone()
        collector = db.execute('SELECT state FROM md_collector_status WHERE account_id=%s', (account_id,)).fetchone()
        digits = db.execute("SELECT (spec->>'digits')::int AS d FROM cfg_symbol_specs WHERE account_id=%s AND broker_symbol=%s ORDER BY read_at DESC LIMIT 1",
                            (account_id, broker_symbol)).fetchone()
        feed = db.execute('SELECT f.active_plan_id, p.code FROM md_feed_state f JOIN md_collection_plans p ON p.id=f.active_plan_id '
                          'WHERE f.instrument_id=%s', (plan['instrument_id'],)).fetchone() if plan and plan['instrument_id'] else None
        from .health import gate
        unfit = gate(db, account_id, broker_symbol, utcnow(), store.policy)
    problems, warnings = [], []
    if not plan or plan['status'] != 'ACTIVE':
        warnings.append('No active collection plan for this symbol on this account, so the live price is not checked.')
    if last is None:
        (problems if plan and plan['status'] == 'ACTIVE' else warnings).append('No live price has been received for this symbol yet.')
        return {'price': None, 'problems': problems, 'warnings': warnings}
    stale = plan['stale_seconds'] if plan else 10
    if float(last['age']) > stale:
        problems.append(f"The live price is {float(last['age']):.1f} s old (limit {stale} s).")
    point = 10 ** -(digits['d'] if digits and digits['d'] is not None else 5)
    spread = (last['ask'] - last['bid']) / point if last['ask'] and last['bid'] else None
    if plan and plan['max_spread_points'] and spread is not None and spread > float(plan['max_spread_points']):
        problems.append(f"The spread is {spread:.1f} points (limit {float(plan['max_spread_points']):g}).")
    if plan and plan['status'] == 'ACTIVE' and (not collector or collector['state'] != 'CONNECTED'):
        problems.append(f"The market-data feed is {collector['state'] if collector else 'not running'}.")
    if unfit:
        problems.append(unfit.split(': ', 1)[1][0].upper() + unfit.split(': ', 1)[1][1:] + '.')
    if feed and plan and feed['active_plan_id'] != plan['id']:
        warnings.append(f"This instrument is currently fed by {feed['code']}, not this plan.")
    return {'price': {'bid': last['bid'], 'ask': last['ask'], 'spread_points': round(spread, 1) if spread is not None else None,
                      'age_seconds': round(float(last['age']), 2), 'received_at': last['received_at'].isoformat()},
            'problems': problems, 'warnings': warnings}
