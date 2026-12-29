"""Request organisation context (1.33.0, DEC-182).

Why it exists: row-level security needs to know, inside every database transaction, which organisation the request acts
for. The context is resolved once per request from the session (middleware) and applied to each connection.
Purpose: HOME (the organisation existing data belongs to); set_tenant / reset / current; apply(db) — sets the PostgreSQL
settings corei.tenant_id and corei.tenant_all that the RLS policies read; session_tenant(token) — the session's organisation;
as_tenant(id) — run a block of code for one organisation (jobs that act for a tenant).
Must never: leave a request without its organisation once a session exists (signed-in requests always get one, HOME by
default); widen a request to all organisations unless asked (tenant_all is only for platform cross-organisation reads).
No context = system context (background jobs), which sees every organisation, as before this release.
1.34.0: an organisation moved to its own schema reads and writes it (search path) with corei.tier on; everyone else no
longer sees its original rows in the shared tables (corei.moved). Jobs run once more per moved organisation (tiers.each).
1.48.0 (AC-01): a member whose grants name accounts (not the whole organisation) also gets corei.accounts: the ids
those grants cover. A RESTRICTIVE row policy reads it on every table with an account, so lists, totals, searches,
exports, Command and single records are narrowed in one place. Empty = every account (platform roles, classic roles in
the first organisation, an organisation-wide grant, system jobs). engine(db) lifts it for the order engine, which acts
for the whole organisation (risk limits, followers) after the caller's right to the account is checked.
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
_accounts: ContextVar[str] = ContextVar('corei_accounts', default='')   # '' = every account of the organisation
NO_ACCOUNTS = 'none'
_in_engine: ContextVar[bool] = ContextVar('corei_in_engine', default=False)


def set_tenant(tenant_id, all_tenants: bool = False, accounts: str = ''):
    return _tenant.set(str(tenant_id) if tenant_id else None), _all.set(all_tenants), _accounts.set(accounts or '')


def reset(tokens) -> None:
    _tenant.reset(tokens[0])
    _all.reset(tokens[1])
    if len(tokens) > 2:
        _accounts.reset(tokens[2])


def accounts() -> set[str] | None:
    """The accounts this request is limited to; None = not limited."""
    a = _accounts.get()
    return None if not a else set() if a == NO_ACCOUNTS else set(a.split(','))


def current() -> UUID | None:
    t = _tenant.get()
    return UUID(t) if t else None


_moved: dict = {'at': 0.0, 'rows': {}}


def moved(db, fresh: bool = False) -> dict[str, dict]:
    """1.34.0: organisations living in their own schema or database {tenant_id: {isolation, target}} (cached 5 s)."""
    import time
    if fresh or time.monotonic() - _moved['at'] > 5:
        try:
            rows = db.execute("SELECT id, isolation, isolation_target FROM org_tenants WHERE isolation <> 'POOLED'").fetchall()
            _moved['rows'] = {str(r['id']): {'isolation': r['isolation'], 'target': r['isolation_target']} for r in rows}
        except Exception:  # noqa: BLE001 - before migration 107 (or 105): nothing has moved
            if not db.autocommit:
                db.rollback()
            _moved['rows'] = {}
        _moved['at'] = time.monotonic()
    return _moved['rows']


def forget_moves() -> None:
    _moved['at'] = 0.0


def apply(db) -> None:
    t = _tenant.get()
    moves = moved(db)
    if not t and not moves:
        return
    tier = moves.get(t or '', {})
    in_schema = tier.get('isolation') == 'SCHEMA' and tier.get('target')
    db.execute("SELECT set_config('corei.tenant_id', %s, false), set_config('corei.tenant_all', %s, false), "
               "set_config('corei.moved', %s, false), set_config('corei.tier', %s, false), set_config('corei.accounts', %s, false)",
               (t or '', 'on' if _all.get() else 'off', ','.join(sorted(moves)), 'on' if in_schema else 'off', _accounts.get() if t else ''))
    if in_schema:   # the organisation's own tables first; platform tables (users, catalogue) from the shared schema
        from psycopg import sql
        base = db.execute('SELECT current_schema() AS s').fetchone()['s']
        db.execute(sql.SQL('SET search_path TO {}, {}').format(sql.Identifier(tier['target']), sql.Identifier(base)))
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


def session_scope(token: str) -> tuple[str | None, str]:
    """The organisation a session acts for and the accounts it is limited to ('' = every account, 'none' = no account).
    Limited: a member whose active grants in that organisation all name accounts or account groups. Not limited: a
    platform role, a classic role in the first organisation, or any organisation-wide grant (as access.decide)."""
    if not token or len(token) > 128:
        return None, ''
    from .. import config_store as store
    try:
        with store.transaction('read') as db:
            row = db.execute('SELECT u.id, u.roles, u.platform_roles, COALESCE(s.tenant_id, u.home_tenant_id, %s) AS t FROM cfg_sessions s '
                             'JOIN cfg_users u ON u.id = s.user_id WHERE s.token_hash = %s AND s.expires_at > now()',
                             (str(HOME), hashlib.sha256(token.encode()).digest())).fetchone()
            if not row:
                return None, ''
            tenant = str(row['t'])
            if row['platform_roles'] or (tenant == str(HOME) and row['roles']):
                return tenant, ''
            from .service import ACTIVE_GRANT
            grants = db.execute(f"SELECT g.scope_kind, g.scope_ids FROM org_grants g JOIN org_memberships m ON m.id = g.membership_id "
                                f"WHERE m.tenant_id = %s AND m.user_id = %s AND m.status = 'ACTIVE' AND {ACTIVE_GRANT}", (tenant, str(row['id']))).fetchall()
            if any(g['scope_kind'] == 'TENANT' for g in grants):
                return tenant, ''
            ids = {str(x) for g in grants if g['scope_kind'] == 'ACCOUNT' for x in g['scope_ids']}
            groups = [str(x) for g in grants if g['scope_kind'] == 'GROUP' for x in g['scope_ids']]
            if groups:
                ids |= {str(r['account_id']) for r in db.execute('SELECT account_id FROM cfg_account_group_members WHERE group_id = ANY(%s)', (groups,)).fetchall()}
            return tenant, ','.join(sorted(ids)) or NO_ACCOUNTS
    except Exception:  # noqa: BLE001 - the session check itself answers 401/503 later; never wider than nothing on an error
        return None, NO_ACCOUNTS


@contextmanager
def engine(db):
    """The order engine's view: every account of the organisation, for the block. Used after the caller's right to the
    one account is checked, because risk limits add up the organisation's other books and a fill can place a follower's
    order. The request's own limit is put back afterwards."""
    if not _accounts.get() or _in_engine.get():   # not limited, or already inside the engine (a fill placing a follower's order)
        yield
        return
    token = _in_engine.set(True)
    db.execute("SELECT set_config('corei.accounts', '', false)")
    try:
        yield
    finally:
        _in_engine.reset(token)
        try:
            db.execute("SELECT set_config('corei.accounts', %s, false)", (_accounts.get(),))
        except Exception:  # noqa: BLE001 - the transaction failed: its rollback puts the setting back by itself
            pass

