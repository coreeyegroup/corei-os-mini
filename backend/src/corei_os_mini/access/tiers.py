"""Organisation isolation tiers: move an organisation to its own schema or a dedicated database (1.34.0, DEC-183).

Why it exists: most organisations share tables (row-level security keeps them apart). A firm that needs stronger
separation — a regulator's expectation, a client contract, size — moves to its own schema in the same database, or to a
dedicated database served by its own COREI instance. The move is automated and evidenced so nobody does it by hand.
Purpose:
  plan → run: preflight (no order in flight: APPROVED, SUBMITTED, UNKNOWN, CANCEL_PENDING, REPLACE_PENDING), pause (a
  firm-wide HALTED trading state for the organisation, so no new order is admitted), copy (every organisation table:
  structure, rows, foreign keys, triggers, row-level security), verify (row count and checksum of every table, source
  against copy), switch (the organisation's requests and jobs use the copy; its original shared rows are hidden from
  everyone else), resume. Copy, verify and switch commit in one transaction: a failure changes nothing.
  rollback: copies the organisation's rows back to the shared tables (new rows added, changed rows updated where the
  table allows it), switches back and keeps the schema renamed as evidence.
  DATABASE tier: the same steps into another COREI database (a dedicated instance), whose address is read from an
  environment variable named on the move (never stored); the members, their roles and the catalogue rows the
  organisation uses are copied with it, and the home installation then answers its requests with the instance address.
  each(fn): run a background job once for the shared tables and once inside each moved schema.
Every step is written to org_tier_moves.steps; the move itself is audited.
Must never: move while an order's outcome is unknown or an order is about to be sent; delete an insert-only row; switch
without a matching verification; store a database password; leave the organisation paused after a failure.
Dependencies: config_store, access.context, psycopg. Consumers: access_api (platform › organisations), the execution
and risk loops (each). Architectural position: access layer, below every query.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from uuid import UUID, uuid4

import psycopg
from fastapi import HTTPException
from psycopg import sql
from psycopg.rows import dict_row

from .. import config_store as store
from . import context

IN_FLIGHT = ('APPROVED', 'SUBMITTED', 'UNKNOWN', 'CANCEL_PENDING', 'REPLACE_PENDING')
PLATFORM_COPY = ('cfg_providers', 'cfg_instruments', 'cfg_fx_rates')   # catalogue rows a dedicated instance needs
UTC = timezone.utc


def _now() -> datetime:
    return datetime.now(UTC)


def tenant_tables(db, schema: str | None = None) -> list[str]:
    """Tables holding organisation rows (they carry the row-level security policy), parents before children."""
    schema = schema or db.execute('SELECT current_schema() AS s').fetchone()['s']
    names = [r['t'] for r in db.execute("""SELECT c.relname AS t FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid
                                             JOIN pg_namespace n ON n.oid=c.relnamespace
                                            WHERE p.polname='corei_tenant' AND n.nspname=%s ORDER BY 1""", (schema,)).fetchall()]
    deps = {t: set() for t in names}
    for r in db.execute("""SELECT c.relname AS child, f.relname AS parent FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
                             JOIN pg_class f ON f.oid=k.confrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                            WHERE k.contype='f' AND n.nspname=%s""", (schema,)).fetchall():
        if r['child'] in deps and r['parent'] in deps and r['child'] != r['parent']:
            deps[r['child']].add(r['parent'])
    out, seen = [], set()

    def visit(t, path=()):
        if t in seen or t in path:
            return
        for p in sorted(deps[t]):
            visit(p, path + (t,))
        seen.add(t)
        out.append(t)
    for t in names:
        visit(t)
    return out


def _cols(db, schema: str, table: str, types: bool = False):
    rows = db.execute("""SELECT attname AS c, format_type(atttypid, atttypmod) AS ty FROM pg_attribute
                          WHERE attrelid=(quote_ident(%s)||'.'||quote_ident(%s))::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum""",
                      (schema, table)).fetchall()
    return {r['c']: r['ty'] for r in rows} if types else [r['c'] for r in rows]


def _values(row: dict, types: dict) -> list:
    from psycopg.types.json import Jsonb
    return [Jsonb(v) if types.get(c, '').startswith('json') and v is not None else v for c, v in row.items()]


def _placeholders(cols: list[str], types: dict):
    return sql.SQL(', ').join(sql.SQL('%s::' + types[c]) for c in cols)


def _pk(db, schema: str, table: str) -> list[str]:
    return [r['c'] for r in db.execute("""SELECT a.attname AS c FROM pg_index i JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum = ANY(i.indkey)
                                           WHERE i.indrelid=(quote_ident(%s)||'.'||quote_ident(%s))::regclass AND i.indisprimary""",
                                        (schema, table)).fetchall()]


def checksum(db, schema: str, table: str, tenant_id, cols: list[str]) -> dict:
    """Rows and an order-independent digest of the organisation's rows (the same columns on both sides)."""
    expr = sql.SQL('md5(string_agg(md5(({})::text), \'\' ORDER BY md5(({})::text)))').format(
        sql.SQL('ROW({})').format(sql.SQL(', ').join(map(sql.Identifier, cols))), sql.SQL('ROW({})').format(sql.SQL(', ').join(map(sql.Identifier, cols))))
    row = db.execute(sql.SQL('SELECT count(*) AS n, {} AS digest FROM {}.{} WHERE tenant_id=%s').format(expr, sql.Identifier(schema), sql.Identifier(table)),
                     (str(tenant_id),)).fetchone()
    return {'rows': row['n'], 'digest': row['digest'] or ''}


def _log(db, move_id, step: str, **detail) -> None:
    db.execute("UPDATE org_tier_moves SET steps = steps || %s::jsonb WHERE id=%s",
               (json.dumps([{'at': _now().isoformat(), 'step': step, **detail}], default=str), str(move_id)))


def _in_flight(db, tenant_id) -> int:
    return db.execute("""SELECT count(*) AS n FROM oms_orders o JOIN cfg_accounts a ON a.id=o.account_id
                          WHERE a.tenant_id=%s AND o.state = ANY(%s)""", (str(tenant_id), list(IN_FLIGHT))).fetchone()['n']


def _pause(db, tenant_id, actor: str, on: bool) -> None:
    """A firm-wide HALTED trading state for this organisation only (risk refuses new orders), or its release."""
    if on:
        other = db.execute("SELECT state FROM risk_states WHERE scope='FIRM' AND tenant_id=%s AND trigger <> 'TIER_MOVE'", (str(tenant_id),)).fetchone()
        if other:
            raise HTTPException(409, f"The organisation has a firm-wide {other['state']} trading state: release it before moving.")
        db.execute("""INSERT INTO risk_states(id, scope, target_id, state, cancel_working, trigger, reason, set_by, tenant_id)
                      VALUES (%s, 'FIRM', NULL, 'HALTED', 'NONE', 'TIER_MOVE', 'Organisation moving to its own tier', %s, %s)
                      ON CONFLICT DO NOTHING""", (str(uuid4()), actor, str(tenant_id)))
    else:
        db.execute("DELETE FROM risk_states WHERE trigger='TIER_MOVE' AND tenant_id=%s", (str(tenant_id),))


def schema_name(code: str) -> str:
    return 'org_' + re.sub(r'[^a-z0-9_]', '_', code.lower())[:40]


# ---------- the move ----------

def move(actor: str, tenant_id, to_tier: str, reason: str, target: str | None = None, url: str | None = None) -> dict:
    """Run the whole move. SCHEMA: target = schema name (default org_<code>). DATABASE: target = the name of an
    environment variable holding the dedicated database's address; url = the dedicated instance's web address."""
    if to_tier not in ('SCHEMA', 'DATABASE'):
        raise HTTPException(422, 'Move to SCHEMA or DATABASE; use rollback to return to the shared tables.')
    with store.transaction('write') as db:
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        if not t:
            raise HTTPException(404, 'Organisation not found.')
        if str(t['id']) == str(context.HOME):
            raise HTTPException(422, 'The home organisation stays in the shared tables (it holds the platform).')
        if t['isolation'] != 'POOLED':
            raise HTTPException(409, f"This organisation already runs on its own {t['isolation'].lower()}.")
        if to_tier == 'SCHEMA':
            target = target or schema_name(t['code'])
            if not re.fullmatch(r'org_[a-z0-9_]{1,40}', target):
                raise HTTPException(422, 'A schema name is org_ followed by lower-case letters, digits or _.')
        else:
            if not target or not re.fullmatch(r'COREI_TIER_DB_[A-Z0-9_]{1,40}', target) or not os.getenv(target):
                raise HTTPException(422, 'Name the environment variable (COREI_TIER_DB_…) that holds the dedicated database address on this server.')
        move_id = uuid4()
        db.execute('INSERT INTO org_tier_moves(id, tenant_id, from_tier, to_tier, target, state, reason, requested_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                   (str(move_id), str(tenant_id), 'POOLED', to_tier, target, 'RUNNING', reason, actor))
        n = _in_flight(db, tenant_id)
        if n:
            _log(db, move_id, 'preflight', ok=False, in_flight=n)
            db.execute("UPDATE org_tier_moves SET state='FAILED', finished_at=now() WHERE id=%s", (str(move_id),))
            store.audit(db, actor, 'TIER_MOVE_REFUSED', 'organisation', tenant_id, None, {'in_flight': n}, reason)
            return {'id': str(move_id), 'state': 'FAILED', 'reason': f'{n} order(s) are being sent or have an unknown outcome: resolve them first.'}
        _log(db, move_id, 'preflight', ok=True)
        _pause(db, tenant_id, actor, True)
        _log(db, move_id, 'pause', state='HALTED')
    try:
        if to_tier == 'SCHEMA':
            verification = _to_schema(actor, tenant_id, move_id, target)
        else:
            verification = _to_database(actor, tenant_id, move_id, target, url)
    except Exception as exc:  # noqa: BLE001 - the move failed: nothing switched; resume and report
        with store.transaction('write') as db:
            _log(db, move_id, 'failed', error=f'{type(exc).__name__}: {str(exc)[:400]}')
            db.execute("UPDATE org_tier_moves SET state='FAILED', finished_at=now() WHERE id=%s", (str(move_id),))
            _pause(db, tenant_id, actor, False)
            store.audit(db, actor, 'TIER_MOVE_FAILED', 'organisation', tenant_id, None, {'error': str(exc)[:400]}, reason)
        context.forget_moves()
        if isinstance(exc, HTTPException):
            raise
        return {'id': str(move_id), 'state': 'FAILED', 'reason': str(exc)[:400]}
    context.forget_moves()
    with store.transaction('write') as db:
        _resume_in_tier(db, tenant_id, to_tier, target)
        _pause(db, tenant_id, actor, False)   # the shared copy (hidden) as well
        _log(db, move_id, 'resume')
        db.execute("UPDATE org_tier_moves SET state='SWITCHED', finished_at=now(), verification=%s WHERE id=%s",
                   (json.dumps(verification), str(move_id)))
        store.audit(db, actor, 'TIER_MOVE', 'organisation', tenant_id, {'isolation': 'POOLED'}, {'isolation': to_tier, 'target': target}, reason)
    return status(move_id)


def _lock_tables(db, schema: str, tables: list[str]) -> None:
    db.execute("SET LOCAL lock_timeout = '15s'")
    db.execute(sql.SQL('LOCK TABLE {} IN SHARE MODE').format(sql.SQL(', ').join(sql.SQL('{}.{}').format(sql.Identifier(schema), sql.Identifier(t))
                                                                                   for t in tables)))


def _to_schema(actor: str, tenant_id, move_id, target: str) -> dict:
    with store.transaction('write') as db:
        base = db.execute('SELECT current_schema() AS s').fetchone()['s']
        tables = tenant_tables(db, base)
        _lock_tables(db, base, tables)   # writers wait (seconds); the copy is one consistent snapshot
        if db.execute('SELECT 1 FROM pg_namespace WHERE nspname=%s', (target,)).fetchone():
            raise HTTPException(409, f'Schema {target} already exists.')
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(target)))
        S, B = sql.Identifier(target), sql.Identifier(base)
        verification = {}
        for t in tables:
            T = sql.Identifier(t)
            db.execute(sql.SQL('CREATE TABLE {}.{} (LIKE {}.{} INCLUDING ALL)').format(S, T, B, T))
            cols = _cols(db, base, t)
            cl = sql.SQL(', ').join(map(sql.Identifier, cols))
            db.execute(sql.SQL('INSERT INTO {}.{} ({}) SELECT {} FROM {}.{} WHERE tenant_id=%s').format(S, T, cl, cl, B, T), (str(tenant_id),))
        _log(db, move_id, 'copy', tables=len(tables))
        for t in tables:   # foreign keys: to the organisation's own copy, or to the shared platform table
            for fk in db.execute("""SELECT conname, pg_get_constraintdef(k.oid) AS def, f.relname AS parent FROM pg_constraint k
                                      JOIN pg_class f ON f.oid=k.confrelid WHERE k.contype='f' AND k.conrelid=(quote_ident(%s)||'.'||quote_ident(%s))::regclass""",
                                 (base, t)).fetchall():
                ref = target if fk['parent'] in tables else base
                definition = re.sub(r'REFERENCES\s+("?[\w.]+"?)\(', f'REFERENCES "{ref}"."{fk["parent"]}"(', fk['def'], count=1)
                db.execute(sql.SQL('ALTER TABLE {}.{} ADD CONSTRAINT {} ').format(S, sql.Identifier(t), sql.Identifier(fk['conname'])) + sql.SQL(definition))
            for tr in db.execute("""SELECT tgname, pg_get_triggerdef(t.oid) AS def FROM pg_trigger t WHERE tgrelid=(quote_ident(%s)||'.'||quote_ident(%s))::regclass
                                      AND NOT tgisinternal""", (base, t)).fetchall():
                definition = re.sub(r' ON \S+ ', f' ON "{target}"."{t}" ', tr['def'], count=1)
                db.execute(sql.SQL(definition))
            db.execute(sql.SQL('ALTER TABLE {}.{} ENABLE ROW LEVEL SECURITY').format(S, sql.Identifier(t)))
            db.execute(sql.SQL('ALTER TABLE {}.{} FORCE ROW LEVEL SECURITY').format(S, sql.Identifier(t)))
            db.execute(sql.SQL('CREATE POLICY corei_tenant ON {}.{} USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id))')
                       .format(S, sql.Identifier(t)))
            # 1.48.0 (AC-01): the account rule beside the organisation rule, with the same expression as the shared table
            scope = db.execute("SELECT pg_get_expr(p.polqual, p.polrelid) AS q FROM pg_policy p WHERE p.polname='corei_account' "
                               "AND p.polrelid=(quote_ident(%s)||'.'||quote_ident(%s))::regclass", (base, t)).fetchone()
            if scope:
                db.execute(sql.SQL('CREATE POLICY corei_account ON {}.{} AS RESTRICTIVE USING ({}) WITH CHECK ({})')
                           .format(S, sql.Identifier(t), sql.SQL(scope['q']), sql.SQL(scope['q'])))
        _log(db, move_id, 'structure', foreign_keys=True, triggers=True, row_security=True)
        verification = _verify(db, db, base, target, tables, tenant_id)
        _log(db, move_id, 'verify', ok=True, tables=len(verification))
        db.execute("UPDATE org_tenants SET isolation='SCHEMA', isolation_target=%s, isolation_since=now(), updated_at=now(), version=version+1 WHERE id=%s",
                   (target, str(tenant_id)))
        _log(db, move_id, 'switch', schema=target)
        return verification


def _verify(src, dst, src_schema: str, dst_schema: str, tables: list[str], tenant_id) -> dict:
    out = {}
    for t in tables:
        cols = _cols(src, src_schema, t)
        a, b = checksum(src, src_schema, t, tenant_id, cols), checksum(dst, dst_schema, t, tenant_id, cols)
        if a != b:
            raise RuntimeError(f'VERIFY_MISMATCH: {t}: source {a} copy {b}')
        out[t] = a
    return out


def _target_conn(env_name: str):
    url = os.getenv(env_name)
    if not url:
        raise HTTPException(422, f'{env_name} is not set on this server.')
    from ..persistence import utc_options
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=5, options=utc_options(url))


def _to_database(actor: str, tenant_id, move_id, env_name: str, url: str | None) -> dict:
    with store.transaction('write') as db, _target_conn(env_name) as dst:
        base = db.execute('SELECT current_schema() AS s').fetchone()['s']
        dst_schema = dst.execute('SELECT current_schema() AS s').fetchone()['s']
        mine = db.execute("SELECT max(id) AS v FROM corei_schema_migrations").fetchone() if _has(db, 'corei_schema_migrations') else None
        theirs = dst.execute("SELECT max(id) AS v FROM corei_schema_migrations").fetchone() if _has(dst, 'corei_schema_migrations') else None
        if (mine or {}).get('v') != (theirs or {}).get('v'):
            raise RuntimeError('TARGET_VERSION_MISMATCH: deploy the same COREI release on the dedicated database first')
        tables = tenant_tables(db, base)
        _lock_tables(db, base, tables)
        if dst.execute('SELECT 1 FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone():
            raise RuntimeError('TARGET_NOT_EMPTY: the dedicated database already has this organisation')
        # the organisation, its people and their roles; the catalogue rows it uses
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone()
        _insert(dst, 'org_tenants', [dict(t)])
        users = [dict(r) for r in db.execute('SELECT u.* FROM cfg_users u JOIN org_memberships m ON m.user_id=u.id WHERE m.tenant_id=%s', (str(tenant_id),))]
        _insert(dst, 'cfg_users', [u | {'home_tenant_id': str(tenant_id)} for u in users], conflict='DO NOTHING')
        for tbl in ('org_roles', 'org_memberships'):
            _insert(dst, tbl, [dict(r) for r in db.execute(sql.SQL('SELECT * FROM {} WHERE tenant_id=%s').format(sql.Identifier(tbl)), (str(tenant_id),))],
                    conflict='DO NOTHING')
        _insert(dst, 'org_grants', [dict(r) for r in db.execute('SELECT g.* FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id '
                                                                'WHERE m.tenant_id=%s', (str(tenant_id),))], conflict='DO NOTHING')
        for tbl in PLATFORM_COPY:
            _insert(dst, tbl, [dict(r) for r in db.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(tbl)))], conflict='DO NOTHING')
        _log(db, move_id, 'copy_people_and_catalogue', people=len(users))
        for tbl in tables:
            cols = _cols(db, base, tbl)
            cl = sql.SQL(', ').join(map(sql.Identifier, cols))
            with db.cursor().copy(sql.SQL('COPY (SELECT {} FROM {}.{} WHERE tenant_id=%s) TO STDOUT').format(cl, sql.Identifier(base), sql.Identifier(tbl)),
                                  (str(tenant_id),)) as out, \
                    dst.cursor().copy(sql.SQL('COPY {} ({}) FROM STDIN').format(sql.Identifier(tbl), cl)) as into:
                for chunk in out:
                    into.write(chunk)
        _log(db, move_id, 'copy', tables=len(tables))
        verification = _verify(db, dst, base, dst_schema, tables, tenant_id)
        _log(db, move_id, 'verify', ok=True, tables=len(verification))
        dst.commit()
        db.execute("UPDATE org_tenants SET isolation='DATABASE', isolation_target=%s, isolation_url=%s, isolation_since=now(), updated_at=now(), "
                   "version=version+1 WHERE id=%s", (env_name, url, str(tenant_id)))
        _log(db, move_id, 'switch', database=env_name, url=url)
        return verification


def _has(db, table: str) -> bool:
    return bool(db.execute('SELECT to_regclass(%s) AS r', (table,)).fetchone()['r'])


def _insert(db, table: str, rows: list[dict], conflict: str = '') -> None:
    if not rows:
        return
    types = _cols(db, db.execute('SELECT current_schema() AS s').fetchone()['s'], table, types=True)
    for r in rows:
        r = {c: v for c, v in r.items() if c in types}
        cols = list(r)
        db.execute(sql.SQL('INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ' + (conflict or 'DO NOTHING')).format(
            sql.Identifier(table), sql.SQL(', ').join(map(sql.Identifier, cols)), _placeholders(cols, types)), _values(r, types))


def _resume_in_tier(db, tenant_id, tier: str, target: str) -> None:
    if tier == 'SCHEMA':
        db.execute(sql.SQL("DELETE FROM {}.risk_states WHERE trigger='TIER_MOVE'").format(sql.Identifier(target)))
    else:
        with _target_conn(target) as dst:
            dst.execute("DELETE FROM risk_states WHERE trigger='TIER_MOVE' AND tenant_id=%s", (str(tenant_id),))
            dst.commit()


# ---------- rollback ----------

def rollback(actor: str, tenant_id, reason: str) -> dict:
    """Back to the shared tables: the organisation's rows come back (new rows added; changed rows updated where the
    table allows it; insert-only rows are never changed), then requests and jobs use the shared tables again."""
    with store.transaction('write') as db:
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        if not t or t['isolation'] == 'POOLED':
            raise HTTPException(409, 'This organisation is in the shared tables already.')
        move_id = uuid4()
        db.execute('INSERT INTO org_tier_moves(id, tenant_id, from_tier, to_tier, target, state, reason, requested_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                   (str(move_id), str(tenant_id), t['isolation'], 'POOLED', t['isolation_target'], 'RUNNING', reason, actor))
    tier, target = t['isolation'], t['isolation_target']
    try:
        with store.transaction('write') as db:
            base = db.execute('SELECT current_schema() AS s').fetchone()['s']
            tables = tenant_tables(db, base)
            if tier == 'SCHEMA':
                n = db.execute(sql.SQL('SELECT count(*) AS n FROM {}.oms_orders o WHERE o.tenant_id=%s AND o.state = ANY(%s)').format(sql.Identifier(target)),
                               (str(tenant_id), list(IN_FLIGHT))).fetchone()['n']
                if n:
                    raise HTTPException(409, f'{n} order(s) are being sent or have an unknown outcome in the organisation: resolve them first.')
                _lock_tables(db, base, tables)
                changed = _copy_back(db, db, target, base, tables, tenant_id)
                db.execute(sql.SQL('ALTER SCHEMA {} RENAME TO {}').format(sql.Identifier(target),
                                                                          sql.Identifier(f'{target}_rb_{_now():%Y%m%d%H%M%S}'[:63])))
            else:
                with _target_conn(target) as src:
                    src_schema = src.execute('SELECT current_schema() AS s').fetchone()['s']
                    changed = _copy_back(src, db, src_schema, base, tables, tenant_id)
            db.execute("UPDATE org_tenants SET isolation='POOLED', isolation_target=NULL, isolation_url=NULL, isolation_since=now(), updated_at=now(), "
                       "version=version+1 WHERE id=%s", (str(tenant_id),))
            _log(db, move_id, 'copy_back', **changed)
            _log(db, move_id, 'switch', to='POOLED')
            db.execute("UPDATE org_tier_moves SET state='ROLLED_BACK', finished_at=now() WHERE id=%s", (str(move_id),))
            store.audit(db, actor, 'TIER_ROLLBACK', 'organisation', tenant_id, {'isolation': tier, 'target': target}, {'isolation': 'POOLED'}, reason)
    except Exception as exc:  # noqa: BLE001
        with store.transaction('write') as db:
            _log(db, move_id, 'failed', error=str(exc)[:400])
            db.execute("UPDATE org_tier_moves SET state='FAILED', finished_at=now() WHERE id=%s", (str(move_id),))
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(409, f'Rollback failed; nothing changed: {str(exc)[:300]}') from None
    context.forget_moves()
    return status(move_id)


def _copy_back(src, dst, src_schema: str, dst_schema: str, tables: list[str], tenant_id) -> dict:
    added = updated = kept = 0
    for t in tables:
        types, pk = _cols(dst, dst_schema, t, types=True), _pk(dst, dst_schema, t)
        cols = list(types)
        rows = [dict(r) for r in src.execute(sql.SQL('SELECT {} FROM {}.{} WHERE tenant_id=%s').format(
            sql.SQL(', ').join(map(sql.Identifier, cols)), sql.Identifier(src_schema), sql.Identifier(t)), (str(tenant_id),)).fetchall()]
        target = sql.SQL('{}.{}').format(sql.Identifier(dst_schema), sql.Identifier(t))
        cl = sql.SQL(', ').join(map(sql.Identifier, cols))
        ph = _placeholders(cols, types)
        rest = [c for c in cols if c not in pk]
        for r in rows:
            vals = _values(r, types)
            if pk and rest:
                q = sql.SQL('INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) DO UPDATE SET {} WHERE ({}) IS DISTINCT FROM ({}) '
                            'RETURNING (xmax = 0) AS inserted').format(
                    target, cl, ph, sql.SQL(', ').join(map(sql.Identifier, pk)),
                    sql.SQL(', ').join(sql.SQL('{} = EXCLUDED.{}').format(sql.Identifier(c), sql.Identifier(c)) for c in rest),
                    sql.SQL('ROW({})').format(sql.SQL(', ').join(sql.SQL('{}.{}').format(target, sql.Identifier(c)) for c in rest)),
                    sql.SQL('ROW({})').format(sql.SQL(', ').join(sql.SQL('EXCLUDED.{}').format(sql.Identifier(c)) for c in rest)))
            else:
                q = sql.SQL('INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING RETURNING true AS inserted').format(target, cl, ph)
            try:
                with dst.transaction():   # a savepoint: an insert-only table refuses the update and keeps its row
                    got = dst.execute(q, vals).fetchone()
            except psycopg.Error:
                kept += 1
                continue
            if got:
                added += 1 if got['inserted'] else 0
                updated += 0 if got['inserted'] else 1
    return {'added': added, 'updated': updated, 'kept_insert_only': kept}


# ---------- status and jobs ----------

def status(move_id) -> dict:
    with store.transaction('read') as db:
        r = db.execute('SELECT * FROM org_tier_moves WHERE id=%s', (str(move_id),)).fetchone()
    return store.clean(dict(r)) if r else {}


def moves(tenant_id=None, limit: int = 100) -> list[dict]:
    with store.transaction('read') as db:
        q = 'SELECT * FROM org_tier_moves' + (' WHERE tenant_id=%s' if tenant_id else '') + ' ORDER BY created_at DESC LIMIT %s'
        return [store.clean(dict(r)) for r in db.execute(q, ((str(tenant_id), limit) if tenant_id else (limit,))).fetchall()]


def each(fn, *args, **kwargs) -> list:
    """Run a background job for the shared tables, then once inside each organisation that has its own schema."""
    out = [fn(*args, **kwargs)]
    with store.transaction('read') as db:
        schema_orgs = [t for t, m in context.moved(db).items() if m['isolation'] == 'SCHEMA']
    for t in schema_orgs:
        with context.as_tenant(UUID(t)):
            out.append(fn(*args, **kwargs))
    return out
