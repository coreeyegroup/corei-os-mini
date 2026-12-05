"""Who collects (S-2.2, release 1.11.0): one collector holds a lease in PostgreSQL; a second waits on standby.

Why it exists: one collector machine is a single point of failure for every price the platform trades on. A second
collector on another host must take over when the first stops — but two collectors writing at once double the work
and race on the same plans. A lease row decides: the holder collects and renews; the standby checks, and takes over
only when the holder has not renewed before expiry. No Redis, no extra service.
Purpose: `acquire(name, holder, ttl)` — take or renew atomically (True when this holder holds it now);
`release(name, holder)`; `holder(name)` for status screens.
Must never: let two holders hold one lease at once (one UPDATE … WHERE expired-or-mine decides), or renew a lease held
by someone else.
Dependencies: PostgreSQL (md_leases). Consumers: md.collector (supervisor cycle), status screens.
Architectural position: market-data domain, operations.
"""
from __future__ import annotations

from .. import config_store as store


def acquire(name: str, holder: str, ttl_seconds: int = 30) -> bool:
    with store.transaction('write') as db:
        row = db.execute('''INSERT INTO md_leases(name, holder, expires_at) VALUES (%s,%s, now() + make_interval(secs => %s))
                            ON CONFLICT (name) DO UPDATE SET
                              holder=EXCLUDED.holder, renewed_at=now(), expires_at=EXCLUDED.expires_at,
                              acquired_at=CASE WHEN md_leases.holder = EXCLUDED.holder THEN md_leases.acquired_at ELSE now() END
                            WHERE md_leases.holder = EXCLUDED.holder OR md_leases.expires_at < now()
                            RETURNING holder, (xmax = 0) AS fresh''', (name, holder, ttl_seconds)).fetchone()
        return bool(row and row['holder'] == holder)


def release(name: str, holder: str) -> None:
    with store.transaction('write') as db:
        db.execute('DELETE FROM md_leases WHERE name=%s AND holder=%s', (name, holder))


def holder(name: str) -> dict | None:
    with store.transaction('read') as db:
        row = db.execute('SELECT *, expires_at > now() AS live FROM md_leases WHERE name=%s', (name,)).fetchone()
    return dict(row) if row else None
