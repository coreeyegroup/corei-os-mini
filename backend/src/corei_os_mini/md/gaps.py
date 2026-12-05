"""The nightly gap scan (S-2.5, release 1.11.0): minutes the market was open with no stored bar, and their backfill.

Why it exists: outages the collector notices are backfilled at once, but a gap it did not notice (a quiet stream that
stopped, a restart between minutes, a broker that sent nothing) stays in the history and silently changes every
indicator, backtest and report built on it. Each night every active plan's last days are compared with the market's
calendar — sessions and closed days from the reference data — and the missing stretches are recorded and queued for
backfill from broker history.
Purpose: `scan(days, min_gap_minutes, now)` → per plan and day: expected open minutes, stored M1 bars, the missing
stretches of at least `min_gap_minutes`; queued for backfill (store.queue_gap_backfill, which respects the hold after
repeated failures); kept in md_gaps for the Market data screens.
Must never: count a closed minute (weekend, holiday, outside the session) as missing, queue the minutes still forming
now, or queue more than a few backfills per plan per day.
Dependencies: PostgreSQL (md_collection_plans, md_bars, md_gaps), md.markets, trading.reference (closed days),
md.store (backfill queue). Consumers: md.jobs nightly, the Market data API.
Architectural position: market-data domain, scheduled job.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .. import config_store as cstore
from . import markets
from . import store as md_store

MAX_QUEUED_PER_DAY = 5


def _ranges(minutes: list[datetime], min_gap: int) -> list[tuple[datetime, datetime]]:
    out, start, prev = [], None, None
    for m in minutes:
        if start is None:
            start = prev = m
        elif m - prev == timedelta(minutes=1):
            prev = m
        else:
            out.append((start, prev))
            start = prev = m
    if start is not None:
        out.append((start, prev))
    return [(a, b) for a, b in out if (b - a) // timedelta(minutes=1) + 1 >= min_gap]


def scan(days: int = 3, min_gap_minutes: int = 5, now: datetime | None = None) -> dict:
    from ..trading import reference
    now = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    cutoff = now - timedelta(minutes=5)          # the last minutes may still be forming
    found = {'plans': 0, 'days_with_gaps': 0, 'missing_minutes': 0, 'queued': 0}
    with cstore.transaction('read') as db:
        plans = db.execute("""SELECT p.id, p.code, p.account_id, p.broker_symbol, i.market, i.asset_class, c.platform
                              FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id JOIN cfg_connections c ON c.id=a.connection_id
                              LEFT JOIN cfg_instruments i ON i.id=p.instrument_id WHERE p.status='ACTIVE'""").fetchall()
    for p in plans:
        market = markets.market_for(p['market'], p['broker_symbol'], p['platform'], p['asset_class'] or '')
        if not market:
            continue
        found['plans'] += 1
        for back in range(days, -1, -1):
            day = (now - timedelta(days=back)).date()
            start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
            end = min(start + timedelta(days=1), cutoff)
            if end <= start:
                continue
            with cstore.transaction('read') as db:
                closed = reference.holidays(db, market, day - timedelta(days=1), day + timedelta(days=1))
                have = {r['bar_time'] for r in db.execute("SELECT bar_time FROM md_bars WHERE account_id=%s AND broker_symbol=%s AND timeframe='M1' "
                                                          'AND bar_time >= %s AND bar_time < %s', (str(p['account_id']), p['broker_symbol'], start, end)).fetchall()}
            expected, missing = 0, []
            t = start
            while t < end:
                if markets.is_open(market, t, closed):
                    expected += 1
                    if t not in have:
                        missing.append(t)
                t += timedelta(minutes=1)
            stretches = _ranges(missing, min_gap_minutes)
            queued = False
            for a, b in stretches[:MAX_QUEUED_PER_DAY]:
                # One job per plan is queued at a time (store.queue_gap_backfill); the rest wait for the next night.
                if md_store.queue_gap_backfill(p['id'], 'M1', a - timedelta(minutes=1), b + timedelta(minutes=2)):
                    queued = True
                    found['queued'] += 1
            n = sum((b - a) // timedelta(minutes=1) + 1 for a, b in stretches)
            if stretches:
                found['days_with_gaps'] += 1
                found['missing_minutes'] += n
            with cstore.transaction('write') as db:
                db.execute('''INSERT INTO md_gaps(plan_id, day, expected_minutes, stored_minutes, missing, backfill_queued, checked_at)
                              VALUES (%s,%s,%s,%s,%s,%s,now()) ON CONFLICT (plan_id, day) DO UPDATE SET expected_minutes=EXCLUDED.expected_minutes,
                              stored_minutes=EXCLUDED.stored_minutes, missing=EXCLUDED.missing, backfill_queued=EXCLUDED.backfill_queued, checked_at=now()''',
                           (p['id'], day, expected, len(have), json.dumps([[a.isoformat(), b.isoformat()] for a, b in stretches]), queued))
    if found['days_with_gaps']:
        md_store.event('GAP_SCAN', 'WARNING', detail={**found, 'next_step': 'Missing stretches were queued for backfill from broker history (Market data › Jobs).'})
    return found


def recent(limit: int = 500) -> list[dict]:
    with cstore.transaction('read') as db:
        rows = db.execute('''SELECT g.*, p.code, p.broker_symbol FROM md_gaps g JOIN md_collection_plans p ON p.id=g.plan_id
                             WHERE jsonb_array_length(g.missing) > 0 ORDER BY g.day DESC, p.code LIMIT %s''', (limit,)).fetchall()
    return [dict(r) for r in rows]

