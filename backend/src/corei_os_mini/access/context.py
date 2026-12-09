"""Request organisation context (1.33.0, DEC-182).

Why it exists: row-level security needs to know, inside every database transaction, which organisation the request acts
for. The context is resolved once per request from the session (middleware) and applied to each connection.
Purpose: HOME (the organisation existing data belongs to); set_tenant / reset / current; apply(db) — sets the PostgreSQL
settings corei.tenant_id and corei.tenant_all that the RLS policies read; session_tenant(token) — the session's organisation;
as_tenant(id) — run a block of code for one organisation (jobs that act for a tenant).
Must never: leave a request without its organisation once a session exists (signed-in requests always get one, HOME by
default); widen a request to all organisations unless asked (tenant_all is only for platform cross-organisation reads).
No context = system context (background jobs), which sees every organisation, as before this release.
Dependencies: config_store (connections), operator_auth token hashing. Consumers: api middleware, config_store.transaction.
Architectural position: access layer, below every query.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

HOME = UUID('00000000-0000-0000-0000-000000000001')
_tenant: ContextVar[str | None] = ContextVar('corei_tenant', default=None)
_all: ContextVar[bool] = ContextVar('corei_tenant_all', default=False)


def set_tenant(tenant_id, all_tenants: bool = False):
    return _tenant.set(str(tenant_id) if tenant_id else None), _all.set(all_tenants)


def reset(tokens) -> None:
    _tenant.reset(tokens[0])
    _all.reset(tokens[1])


def current() -> UUID | None:
    t = _tenant.get()
    return UUID(t) if t else None


def apply(db) -> None:
    t = _tenant.get()
    if t:
        db.execute("SELECT set_config('corei.tenant_id', %s, false), set_config('corei.tenant_all', %s, false)",
                   (t, 'on' if _all.get() else 'off'))
        if not db.autocommit:
            db.commit()   # session-level settings stay; the caller's transaction starts clean (SET TRANSACTION ISOLATION must come first)


@contextmanager
def as_tenant(tenant_id, all_tenants: bool = False):
    tokens = set_tenant(tenant_id, all_tenants)
    try:
        yield
    finally:
        reset(tokens)


def session_tenant(token: str) -> str | None:
    """The organisation a session acts for (its chosen one, else the person's home); None when there is no session."""
    if not token or len(token) > 128:
        return None
    from .. import config_store as store
    try:
        with store.transaction('read') as db:
            row = db.execute('SELECT COALESCE(s.tenant_id, u.home_tenant_id, %s) AS t FROM cfg_sessions s JOIN cfg_users u ON u.id = s.user_id '
                             'WHERE s.token_hash = %s AND s.expires_at > now()', (str(HOME), hashlib.sha256(token.encode()).digest())).fetchone()
    except Exception:  # noqa: BLE001 - the session check itself answers 401/503 later
        return None
    return str(row['t']) if row else None
