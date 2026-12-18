"""Responsiveness: how long the web API takes to answer, and what is holding it up.

Why: on 18 Dec 2026 pages took 7-26 s although each request alone answered in 0.3-0.6 s. Requests queued on one
person's session row and behind CPU-heavy background work in the same process. Nothing on screen showed it.
Purpose: time every API request in memory, log the slow ones, and give Infrastructure > Health a plain summary
(requests, median, 95th percentile, slowest paths, API CPU, database waits, where the background jobs run).
Responsibilities: a bounded in-memory record of recent requests (no database writes per request); the summary.
Must never: write to the database per request, keep request bodies, query strings, cookies or user names, or slow a
request (it only appends a tuple).
Dependencies: PostgreSQL (pg_stat_activity, md_leases) for the summary only. Consumers: api.py middleware, infra.health.
Position: platform operations; read-only observation.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import deque

log = logging.getLogger(__name__)

SLOW_MS = 1000          # a request slower than this is logged and counted as slow
WINDOW_S = 15 * 60      # the summary covers the last 15 minutes
_ID = re.compile(r'/(?:[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}|\d+)(?=/|$)')

_requests: deque = deque(maxlen=5000)   # (finished_at, method, path, ms, status)
_cpu: deque = deque(maxlen=120)         # (wall, process cpu seconds), one sample a request at most every 5 s
_lock = threading.Lock()


def shape(path: str) -> str:
    """The path with record ids replaced, so one screen's requests group together."""
    return _ID.sub('/{id}', path)


def record(method: str, path: str, ms: float, status: int) -> None:
    now = time.time()
    with _lock:
        _requests.append((now, method, shape(path), ms, status))
        if not _cpu or now - _cpu[-1][0] >= 5:
            _cpu.append((now, time.process_time()))
    if ms >= SLOW_MS:
        log.warning('Slow request: %s %s took %.0f ms (status %s)', method, shape(path), ms, status)


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]


def api_cpu_percent(span: float = 60.0) -> float | None:
    """The API process's CPU use over about the last minute, in % of one core (above 100 means more than one core)."""
    now, cpu = time.time(), time.process_time()
    with _lock:
        older = [s for s in _cpu if now - s[0] >= 5]
    if not older:
        return None
    base = min(older, key=lambda s: abs((now - s[0]) - span))
    return round((cpu - base[1]) / (now - base[0]) * 100, 1)


def summary(now: float | None = None) -> dict:
    now = now or time.time()
    with _lock:
        recent = [r for r in _requests if now - r[0] <= WINDOW_S]
    times = [r[3] for r in recent]
    by_path: dict[str, list[float]] = {}
    for r in recent:
        by_path.setdefault(f'{r[1]} {r[2]}', []).append(r[3])
    slowest = sorted(((p, max(v), len(v)) for p, v in by_path.items()), key=lambda x: -x[1])[:5]
    return {'count': len(recent), 'median_ms': round(_percentile(times, 0.5)), 'p95_ms': round(_percentile(times, 0.95)),
            'max_ms': round(max(times)) if times else 0, 'slow': sum(1 for t in times if t >= SLOW_MS),
            'slowest': [{'path': p, 'max_ms': round(m), 'count': n} for p, m, n in slowest], 'cpu_percent': api_cpu_percent()}


def checks(add, db) -> None:
    """Infrastructure > Health, group Responsiveness."""
    s = summary()
    if s['count']:
        status = 'FAIL' if s['p95_ms'] >= 5000 else 'WARN' if s['p95_ms'] >= SLOW_MS or s['slow'] > max(3, s['count'] * 0.05) else 'OK'
        add('Responsiveness', 'Web requests (15 min)', status,
            f"{s['count']} requests · median {s['median_ms']} ms · 95% under {s['p95_ms']} ms · slowest {s['max_ms']} ms · "
            f"{s['slow']} over {SLOW_MS // 1000} s")
        if s['slowest']:
            add('Responsiveness', 'Slowest requests', 'WARN' if s['slowest'][0]['max_ms'] >= SLOW_MS else 'OK',
                ' · '.join(f"{x['path']} {x['max_ms']} ms" + (f" (×{x['count']})" if x['count'] > 1 else '') for x in s['slowest']))
    else:
        add('Responsiveness', 'Web requests (15 min)', 'UNKNOWN', 'no requests measured yet (the API started recently)')
    cpu = s['cpu_percent']
    add('Responsiveness', 'API process CPU', 'UNKNOWN' if cpu is None else 'WARN' if cpu >= 80 else 'OK',
        'measuring…' if cpu is None else f'{cpu}% of one core over the last minute'
        + (' — background work in the API is slowing pages; run intelligence and risk as their own services (below)' if cpu >= 80 else ''))
    row = db.execute("""SELECT count(*) FILTER (WHERE state = 'active' AND pid <> pg_backend_pid()) AS active,
                               count(*) FILTER (WHERE wait_event_type = 'Lock') AS waiting,
                               count(*) FILTER (WHERE state LIKE 'idle in transaction%') AS idle_tx,
                               coalesce(extract(epoch FROM max(now() - state_change) FILTER (WHERE state LIKE 'idle in transaction%')), 0) AS idle_tx_s,
                               count(*) AS connections
                        FROM pg_stat_activity WHERE datname = current_database()""").fetchone()
    held = float(row['idle_tx_s'] or 0)
    add('Responsiveness', 'Database waits now', 'WARN' if row['waiting'] >= 3 or held >= 10 else 'OK',
        f"{row['active']} running · {row['waiting']} waiting on a lock · {row['idle_tx']} open transaction(s) idle"
        + (f' (longest {held:.0f} s)' if row['idle_tx'] else '') + f" · {row['connections']} connections")
    jobs = (('intelligence-engine', 'Intelligence engine', 'COREI_INTEL_SERVICE', 'corei-os-mini-intel'),
            ('risk-monitor', 'Risk monitor', 'COREI_RISK_SERVICE', 'corei-os-mini-risk'),
            ('strategy-monitor', 'Strategy monitor', None, None))
    for lease, label, flag, unit in jobs:
        r = db.execute('SELECT holder, expires_at > now() AS live FROM md_leases WHERE name=%s', (lease,)).fetchone()
        if not r or not r['live']:
            add('Background jobs', label, 'UNKNOWN', 'not running now (no live lease)')
            continue
        inside = r['holder'].rsplit(':', 1)[-1] == str(os.getpid())
        where = 'inside the web API' if inside else f"its own process ({unit or r['holder']})" if unit else f"another process ({r['holder']})"
        tip = f' — set {flag}=on in /etc/corei-os-mini/workstation.env and redeploy to keep it off the web API' if inside and flag else ''
        add('Background jobs', label, 'OK', f'runs in {where}{tip}')
