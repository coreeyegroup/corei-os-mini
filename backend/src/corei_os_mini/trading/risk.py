"""Risk (Stage 5 · Risk intelligence): kill switches, limits, sizing and the pre-trade check.

Why it exists: every order — from a strategy, an operator or a flatten — must pass one gate that can say no, and
whose "no" nothing downstream can bypass. It also decides how big an order may be.
Purpose: scoped kill switches (firm, account, strategy, instrument, deployment) with engage/release audited;
versioned limits per scope (the tightest applies); position sizing (fixed quantity, % of equity at risk with an ATR
stop, fixed notional) rounded down to the lot step; the pre-trade check that returns the approved quantity or every
reason it refused; automatic kill switch when a loss or drawdown limit is breached; the decision log. Daily loss
counts from the owner's trading day (portfolio.trading_day_start). Loosening a limit that governs a LIVE account goes
to a second Risk approver while four-eyes on LIVE changes is on (controls applies the approved request).
Responsibilities: risk_kill_switches, risk_limits, risk_decisions (written in the order's transaction).
Must never: send, change or cancel an order (execution owns orders), let an order through when a check could not be
made (missing price, missing FX rate: refuse), or use floating point for an amount.
Dependencies: trading.common, trading.portfolio, config_store, md.markets. Consumers: trading.oms, trading.runtime,
trading_api.
Architectural position: Stage 5, between the decision (Stage 3) and execution (Stage 7).
Conventions: reduce-only orders (they shrink an open position) skip the position, exposure and loss limits but not
the kill switches, except an operator's flatten, which a kill switch allows (it removes risk).
Books: every figure is taken from the order's own book (PAPER or BROKER); paper results never move a broker decision.
Working orders: position and exposure limits count what is already working at the broker (the unfilled remainder of
every live order in the same book) as if it filled, so two orders that each fit cannot together exceed a limit; the
check for an account and book is serialised with a transaction-scoped advisory lock.
Valuation: a risk-increasing order is refused under a money limit when any holding of its book has no price or no FX
conversion (VALUATION_INCOMPLETE) — an unknown value is never read as zero. Sizing never substitutes paper equity
for a broker account whose equity is missing, zero, old or margin-only (CAPITAL_BASIS_UNAVAILABLE).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..md import markets
from . import portfolio
from .common import D, ZERO, floor_step, fx_rate, instrument
from .common import quote as live_quote

SCOPES = ('FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER')   # DESK, BROKER, USER: 1.28.0
KINDS = {
    'MAX_ORDER_QTY': 'Largest single order (contracts / lots)',
    'MAX_POSITION_QTY': 'Largest net position per instrument (contracts / lots)',
    'MAX_OPEN_ORDERS': 'Most working orders at once',
    'MAX_ORDERS_PER_MINUTE': 'Most new orders in any minute',
    'MAX_DAILY_LOSS': "Largest loss today (account currency); breach stops new orders",
    'MAX_DRAWDOWN_PCT': 'Largest fall from the equity peak (%); breach stops new orders',
    'MAX_GROSS_EXPOSURE': 'Largest total position value (account currency)',
    'MAX_INSTRUMENT_EXPOSURE': 'Largest position value in one instrument (account currency)',
    'MAX_ORDER_NOTIONAL': 'Largest single order value (account currency)',
    'MAX_MARGIN_PCT': 'Most margin in use after the order, as % of equity',
    'MAX_LEVERAGE': 'Largest gross exposure ÷ equity after the order (times)',
    'MAX_VAR_PCT': 'Largest 1-day Value at Risk after the order, as % of equity',
    'MAX_PRICE_DEVIATION_PCT': 'Limit or stop price at most this % from the live price (fat-finger check)',
    # G16 (1.8.0): firm-wide, every account together, in the firm's reporting currency (Risk › Trading day & firm).
    'MAX_FIRM_GROSS_EXPOSURE': 'Largest total position value of all accounts together, with working orders (firm currency)',
    'MAX_FIRM_NET_EXPOSURE': 'Largest net position value in one instrument across all accounts, with working orders (firm currency)',
    'MAX_FACTOR_GROSS': 'Largest total value on one risk factor (a currency, asset class, underlying or sector) across all accounts (firm currency)',
    'MAX_FACTOR_NET': 'Largest net value on one risk factor across all accounts, with working orders (firm currency)',
    'MAX_OPTION_DELTA': 'Largest delta on one underlying, options and linear positions together (units of the underlying)',
    'MAX_OPTION_GAMMA': 'Largest gamma on one underlying (units of the underlying per point)',
    'MAX_OPTION_VEGA': 'Largest vega on one underlying (currency per volatility point)',
    # 1.28.0 (DEC-177, risk intelligence): behaviour, concentration, broker, liquidity, tail and time limits.
    'MAX_OPEN_POSITIONS': 'Most instruments held at once',
    'MAX_TRADES_PER_DAY': 'Most new orders in one trading day',
    'MAX_LOSING_STREAK': 'Most losing closes in a row today; more stops new risk',
    'MIN_SECONDS_BETWEEN_TRADES': 'Fewest seconds between two new orders (cool-down)',
    'MAX_CONCENTRATION_PCT': 'Largest share of gross exposure in one instrument after the order (%)',
    'MAX_BROKER_EXPOSURE': 'Largest gross exposure at one broker, all its accounts together (account currency)',
    'MAX_SPREAD_PCT': 'Widest spread allowed to add risk, as % of the price',
    'MAX_ES_PCT': 'Largest expected shortfall after the order, as % of equity',
    'MAX_RISK_PER_TRADE_PCT': 'Largest loss to the stop of one order, as % of equity',
    'MAX_HOLDING_MINUTES': 'Longest a position may stay open (minutes); the monitor closes it',
    'MAX_STRESS_LOSS_PCT': 'Largest loss in any stress scenario, as % of equity (monitored)',
    'MAX_DEPTH_SHARE_PCT': 'Order size as % of the visible order book on the other side (needs depth data)',
    'MAX_EXIT_MINUTES': 'Minutes to exit the position at the set share of traded volume',
    'MAX_SPAN_MARGIN_PCT': 'SPAN-style margin of the Indian F&O book, as % of equity',
}
FIRM_KINDS = ('MAX_FIRM_GROSS_EXPOSURE', 'MAX_FIRM_NET_EXPOSURE')

# The unit each limit's value is in (0.69.4); shown beside the value. "account currency" = the account's own currency.
UNITS = {
    'MAX_ORDER_QTY': 'lots / contracts', 'MAX_POSITION_QTY': 'lots / contracts', 'MAX_OPEN_ORDERS': 'orders',
    'MAX_ORDERS_PER_MINUTE': 'orders / minute', 'MAX_DAILY_LOSS': 'account currency', 'MAX_DRAWDOWN_PCT': '% from equity peak',
    'MAX_GROSS_EXPOSURE': 'account currency', 'MAX_INSTRUMENT_EXPOSURE': 'account currency', 'MAX_ORDER_NOTIONAL': 'account currency',
    'MAX_MARGIN_PCT': '% of equity', 'MAX_LEVERAGE': '× equity', 'MAX_VAR_PCT': '% of equity', 'MAX_PRICE_DEVIATION_PCT': '% from live price',
    'MAX_FIRM_GROSS_EXPOSURE': 'firm currency', 'MAX_FIRM_NET_EXPOSURE': 'firm currency',
    'MAX_FACTOR_GROSS': 'firm currency', 'MAX_FACTOR_NET': 'firm currency', 'MAX_OPTION_DELTA': 'units of the underlying',
    'MAX_OPTION_GAMMA': 'units per point', 'MAX_OPTION_VEGA': 'currency per vol point',
    'MAX_OPEN_POSITIONS': 'positions', 'MAX_TRADES_PER_DAY': 'orders / day', 'MAX_LOSING_STREAK': 'losing closes',
    'MIN_SECONDS_BETWEEN_TRADES': 'seconds', 'MAX_CONCENTRATION_PCT': '% of gross', 'MAX_BROKER_EXPOSURE': 'account currency',
    'MAX_SPREAD_PCT': '% of price', 'MAX_ES_PCT': '% of equity', 'MAX_RISK_PER_TRADE_PCT': '% of equity',
    'MAX_HOLDING_MINUTES': 'minutes', 'MAX_STRESS_LOSS_PCT': '% of equity',
    'MAX_DEPTH_SHARE_PCT': '% of visible depth', 'MAX_EXIT_MINUTES': 'minutes', 'MAX_SPAN_MARGIN_PCT': '% of equity',
}
assert UNITS.keys() == KINDS.keys()
# 0.77.0: the words a trader sees for each limit (codes stay in the audit log and the API).
PLAIN = {
    'MAX_ORDER_QTY': 'largest order size', 'MAX_POSITION_QTY': 'largest position', 'MAX_OPEN_ORDERS': 'most working orders',
    'MAX_ORDERS_PER_MINUTE': 'most orders per minute', 'MAX_DAILY_LOSS': 'daily loss stop', 'MAX_DRAWDOWN_PCT': 'drawdown stop',
    'MAX_GROSS_EXPOSURE': 'total exposure cap', 'MAX_INSTRUMENT_EXPOSURE': 'exposure cap per instrument', 'MAX_ORDER_NOTIONAL': 'largest order value',
    'MAX_MARGIN_PCT': 'margin cap', 'MAX_LEVERAGE': 'leverage cap', 'MAX_VAR_PCT': 'value-at-risk cap', 'MAX_PRICE_DEVIATION_PCT': 'price-distance check',
    'MAX_FIRM_GROSS_EXPOSURE': 'firm-wide exposure cap', 'MAX_FIRM_NET_EXPOSURE': 'firm-wide net cap per instrument',
    'MAX_FACTOR_GROSS': 'exposure cap per risk factor', 'MAX_FACTOR_NET': 'net cap per risk factor', 'MAX_OPTION_DELTA': 'delta cap per underlying',
    'MAX_OPTION_GAMMA': 'gamma cap per underlying', 'MAX_OPTION_VEGA': 'vega cap per underlying',
    'MAX_OPEN_POSITIONS': 'most open positions', 'MAX_TRADES_PER_DAY': 'most trades per day', 'MAX_LOSING_STREAK': 'losing-streak stop',
    'MIN_SECONDS_BETWEEN_TRADES': 'cool-down between trades', 'MAX_CONCENTRATION_PCT': 'concentration cap', 'MAX_BROKER_EXPOSURE': 'exposure cap per broker',
    'MAX_SPREAD_PCT': 'spread check', 'MAX_ES_PCT': 'expected-shortfall cap', 'MAX_RISK_PER_TRADE_PCT': 'risk per trade',
    'MAX_HOLDING_MINUTES': 'holding-time limit', 'MAX_STRESS_LOSS_PCT': 'stress-loss cap',
    'MAX_DEPTH_SHARE_PCT': 'order-book share cap', 'MAX_EXIT_MINUTES': 'time-to-exit cap', 'MAX_SPAN_MARGIN_PCT': 'F&O margin cap',
}
assert PLAIN.keys() == KINDS.keys()


def missing_words(groups: list[tuple[str, ...]]) -> str:
    """('MAX_DAILY_LOSS',), ('MAX_POSITION_QTY','MAX_GROSS_EXPOSURE') → 'a daily loss stop and a largest position or total exposure cap'."""
    parts = ['a ' + ' or '.join(PLAIN.get(k, k) for k in g) for g in groups]
    return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]


# ---------- kill switches ----------

class KillIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: Literal['FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT']
    target_id: UUID | None = None
    reason: str = Field(min_length=5, max_length=500)


def engaged(db, scopes: dict[str, str | None]) -> list[dict]:
    """Engaged kill switches that apply to an order with these targets ({scope: id})."""
    rows = db.execute('SELECT * FROM risk_kill_switches WHERE engaged').fetchall()
    out = []
    for r in rows:
        if r['scope'] == 'FIRM':
            from ..riskintel.states import firm_covers
            if firm_covers(dict(r), scopes):
                out.append(dict(r))
        elif scopes.get(r['scope']) and str(r['target_id']) == str(scopes[r['scope']]):
            out.append(dict(r))
    return out


def engage(actor: str, data: KillIn, automatic: bool = False, db=None) -> dict:
    if (data.scope == 'FIRM') != (data.target_id is None):
        raise HTTPException(422, 'A firm-wide kill switch has no target; every other scope needs one.')

    def run(c):
        found = c.execute("SELECT * FROM risk_kill_switches WHERE engaged AND scope=%s AND COALESCE(target_id, %s::uuid)=%s::uuid "
                          "AND (scope <> 'FIRM' OR tenant_id = corei_ctx_tenant())",
                          (data.scope, portfolio.NIL, str(data.target_id or portfolio.NIL))).fetchone()
        if found:
            return dict(found)
        row = c.execute('INSERT INTO risk_kill_switches(id, scope, target_id, automatic, reason, engaged_by) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *',
                        (uuid4(), data.scope, str(data.target_id) if data.target_id else None, automatic, data.reason, actor)).fetchone()
        store.audit(c, actor, 'ENGAGE_KILL_SWITCH', 'kill_switch', row['id'], None, dict(row), data.reason)
        try:
            from .. import alerts
            alerts.enqueue(c, 'KILL_SWITCH', 'CRITICAL', f'Kill switch engaged: {data.scope.lower()}', f'{data.reason} (by {actor})',
                           {'kill_switch_id': row['id'], 'scope': data.scope, 'target_id': data.target_id})
        except Exception:  # noqa: BLE001 - an alert must never stop the switch
            pass
        return dict(row)
    if db is not None:
        return store.clean(run(db))
    with store.transaction('write') as c:
        return store.clean(run(c))


def release(actor: str, switch_id: UUID, reason: str) -> dict:
    if len(reason.strip()) < 5:
        raise HTTPException(422, 'Give a reason (at least 5 characters).')
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM risk_kill_switches WHERE id=%s FOR UPDATE', (switch_id,)).fetchone()
        if not before:
            raise HTTPException(404, 'Kill switch not found.')
        if not before['engaged']:
            raise HTTPException(409, 'This kill switch is already released.')
        after = db.execute('UPDATE risk_kill_switches SET engaged=false, released_by=%s, released_at=now(), release_reason=%s, version=version+1 '
                           'WHERE id=%s RETURNING *', (actor, reason, switch_id)).fetchone()
        store.audit(db, actor, 'RELEASE_KILL_SWITCH', 'kill_switch', switch_id, dict(before), dict(after), reason)
        return store.clean(after)


def kill_switches(db, history: bool = False) -> list[dict]:
    rows = db.execute('SELECT * FROM risk_kill_switches' + ('' if history else ' WHERE engaged') + ' ORDER BY engaged DESC, engaged_at DESC LIMIT 500').fetchall()
    return [store.clean(r) for r in rows]


# ---------- limits ----------

class Adaptive(BaseModel):
    model_config = ConfigDict(extra='forbid')
    on: bool = True
    floor: Decimal = Field(default=Decimal('0.5'), gt=0, le=1)   # never tighter than value × floor; never looser than value


class LimitIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: Literal['FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER']
    target_id: UUID | None = None
    kind: Literal['MAX_ORDER_QTY', 'MAX_POSITION_QTY', 'MAX_OPEN_ORDERS', 'MAX_ORDERS_PER_MINUTE', 'MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT',
                  'MAX_GROSS_EXPOSURE', 'MAX_INSTRUMENT_EXPOSURE', 'MAX_ORDER_NOTIONAL', 'MAX_MARGIN_PCT', 'MAX_LEVERAGE', 'MAX_VAR_PCT',
                  'MAX_PRICE_DEVIATION_PCT', 'MAX_FIRM_GROSS_EXPOSURE', 'MAX_FIRM_NET_EXPOSURE',
                  'MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA',
                  'MAX_OPEN_POSITIONS', 'MAX_TRADES_PER_DAY', 'MAX_LOSING_STREAK', 'MIN_SECONDS_BETWEEN_TRADES', 'MAX_CONCENTRATION_PCT',
                  'MAX_BROKER_EXPOSURE', 'MAX_SPREAD_PCT', 'MAX_ES_PCT', 'MAX_RISK_PER_TRADE_PCT', 'MAX_HOLDING_MINUTES', 'MAX_STRESS_LOSS_PCT',
                  'MAX_DEPTH_SHARE_PCT', 'MAX_EXIT_MINUTES', 'MAX_SPAN_MARGIN_PCT']
    # 1.28.0 (risk intelligence): warning ladder, soft (warn only), adaptive tightening, temporary and scheduled limits.
    warn_levels: list[Decimal] = Field(default_factory=lambda: [Decimal(50), Decimal(80), Decimal(95)], max_length=5)
    hard: bool = True
    adaptive: Adaptive | None = None
    expires_at: datetime | None = None
    effective_from: datetime | None = None
    applies_to: Literal['BOTH', 'MANUAL', 'STRATEGY'] = 'BOTH'
    # 1.17.0: the risk factor of a factor or greek limit: CURRENCY:EUR, ASSET_CLASS:FX, UNDERLYING:NIFTY, SECTOR:BANKS
    factor: str | None = Field(None, pattern=r'^(CURRENCY|ASSET_CLASS|UNDERLYING|SECTOR):[A-Z0-9._/-]{1,40}$')
    value: Decimal = Field(ge=0, max_digits=38, decimal_places=12)
    enabled: bool = True
    note: str = Field(default='', max_length=500)
    reason: str = Field(min_length=5, max_length=500)


def _touches_live(db, scope: str, target_id) -> bool:
    """Does a limit at this scope govern a LIVE account? Firm, strategy and instrument limits apply to every account."""
    if scope in ('FIRM', 'STRATEGY', 'INSTRUMENT', 'DESK', 'BROKER', 'USER'):
        return bool(db.execute("SELECT 1 FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE c.environment='LIVE' LIMIT 1").fetchone())
    account = target_id if scope == 'ACCOUNT' else (db.execute('SELECT account_id FROM cfg_deployments WHERE id=%s', (str(target_id),)).fetchone() or {}).get('account_id')
    if not account:
        return False
    return bool(db.execute("SELECT 1 FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s AND c.environment='LIVE'",
                           (str(account),)).fetchone())


def _needs_second_person(db, before: dict, data: 'LimitIn | None') -> bool:
    """Loosening a limit that governs a LIVE account (a higher value, disabling it, removing it) needs a second Risk
    approver while four-eyes on LIVE changes is on. Adding a limit or tightening one never waits."""
    higher_loosens = not str(before['kind']).startswith('MIN_')   # a MIN_ limit (cool-down) loosens when lowered
    loosens = data is None or (before['enabled'] and not data.enabled) \
        or (D(data.value) > D(before['value']) if higher_loosens else D(data.value) < D(before['value'])) \
        or (before.get('hard', True) and not data.hard) or (data.expires_at is not None and before.get('expires_at') is None)
    return loosens and store.four_eyes_on(db) and _touches_live(db, before['scope'], before['target_id'])


def save_limit(actor: str, data: LimitIn, limit_id: UUID | None = None, version: int | None = None, approved: bool = False) -> dict:
    if (data.scope == 'FIRM') != (data.target_id is None):
        raise HTTPException(422, 'A firm-wide limit has no target; every other scope needs one.')
    if any(not (0 < w <= 100) for w in data.warn_levels):
        raise HTTPException(422, 'Warning levels are percentages of the limit (above 0, at most 100).')
    if data.kind in ('MAX_DRAWDOWN_PCT', 'MAX_VAR_PCT', 'MAX_CONCENTRATION_PCT', 'MAX_ES_PCT', 'MAX_RISK_PER_TRADE_PCT', 'MAX_STRESS_LOSS_PCT',
                     'MAX_DEPTH_SHARE_PCT') and data.value > 100:
        raise HTTPException(422, 'This limit is a percentage (0–100).')
    if data.kind in FIRM_KINDS and data.scope != 'FIRM':
        raise HTTPException(422, 'Firm-wide limits apply to the whole firm: choose the Firm scope.')
    factor_kind = data.kind in ('MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA')
    if factor_kind and (data.scope != 'FIRM' or not data.factor):
        raise HTTPException(422, 'A factor or option limit is firm-wide and names its factor (e.g. CURRENCY:EUR, UNDERLYING:NIFTY).')
    if not factor_kind and data.factor:
        raise HTTPException(422, 'Only factor and option limits take a factor.')
    if data.kind.startswith('MAX_OPTION_') and not data.factor.startswith('UNDERLYING:'):
        raise HTTPException(422, 'Option greek limits are per underlying: UNDERLYING:<symbol>.')
    with store.transaction('write') as db:
        if (data.kind in FIRM_KINDS or data.kind in ('MAX_FACTOR_GROSS', 'MAX_FACTOR_NET')) and not (db.execute('SELECT firm_currency FROM tr_settings WHERE id').fetchone() or {}).get('firm_currency'):
            raise HTTPException(422, 'Set the firm reporting currency first (Risk › Trading day & firm): firm-wide limits are counted in it.')
        if limit_id is None:
            row = db.execute('INSERT INTO risk_limits(id, scope, target_id, kind, value, enabled, note, created_by, updated_by, factor, '
                             'warn_levels, hard, adaptive, expires_at, effective_from, applies_to) '
                             'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                             (uuid4(), data.scope, str(data.target_id) if data.target_id else None, data.kind, data.value, data.enabled, data.note,
                              actor, actor, data.factor, json.dumps([str(w) for w in data.warn_levels]), data.hard,
                              data.adaptive.model_dump_json() if data.adaptive else None, data.expires_at, data.effective_from,
                              data.applies_to)).fetchone()
            store.audit(db, actor, 'CREATE_RISK_LIMIT', 'risk_limit', row['id'], None, dict(row), data.reason)
        else:
            before = db.execute('SELECT * FROM risk_limits WHERE id=%s FOR UPDATE', (limit_id,)).fetchone()
            if not before:
                raise HTTPException(404, 'Limit not found.')
            if version is not None and before['version'] != version:
                raise HTTPException(409, 'This limit was changed by someone else: reload and try again.')
            if (before['scope'], str(before['target_id']), before['kind']) != (data.scope, str(data.target_id) if data.target_id else 'None', data.kind):
                raise HTTPException(422, 'Scope, target and kind are fixed: add a new limit instead.')
            # 1.28.0: fields the caller did not send keep their stored values (an older screen editing only the value
            # must not reset a warning ladder, a warn-only flag, adaptive tightening or a schedule).
            kept = {f: before.get(f) for f in ('warn_levels', 'hard', 'adaptive', 'expires_at', 'effective_from', 'applies_to')
                    if f not in data.model_fields_set and before.get(f) is not None}
            if kept:
                if 'warn_levels' in kept:
                    kept['warn_levels'] = [Decimal(str(w)) for w in kept['warn_levels']]
                if 'adaptive' in kept:
                    kept['adaptive'] = Adaptive.model_validate(kept['adaptive'])
                data = data.model_copy(update=kept)
            if not approved and _needs_second_person(db, dict(before), data):
                change = 'disable' if before['enabled'] and not data.enabled else f"raise {before['value'].normalize()} → {data.value.normalize()}"
                return store.request_change(db, actor, 'risk_limits', limit_id, 'LOOSEN_RISK_LIMIT',
                                            f"Loosen a LIVE risk limit: {before['kind']} ({before['scope'].lower()}) {change}",
                                            {'record': data.model_dump(mode='json')}, base_version=before['version'], reason=data.reason)
            row = db.execute('UPDATE risk_limits SET value=%s, enabled=%s, note=%s, warn_levels=%s, hard=%s, adaptive=%s, expires_at=%s, '
                             'effective_from=%s, applies_to=%s, version=version+1, updated_by=%s, updated_at=now() WHERE id=%s RETURNING *',
                             (data.value, data.enabled, data.note, json.dumps([str(w) for w in data.warn_levels]), data.hard,
                              data.adaptive.model_dump_json() if data.adaptive else None, data.expires_at, data.effective_from, data.applies_to,
                              actor, limit_id)).fetchone()
            store.audit(db, actor, 'UPDATE_RISK_LIMIT', 'risk_limit', limit_id, dict(before), dict(row), data.reason)
        return store.clean(row)


def delete_limit(actor: str, limit_id: UUID, reason: str, approved: bool = False) -> dict | None:
    """Remove a limit. Removing one that governs a LIVE account goes to a second Risk approver (returns the request)."""
    with store.transaction('delete') as db:
        current = db.execute('SELECT * FROM risk_limits WHERE id=%s FOR UPDATE', (limit_id,)).fetchone()
        if not current:
            raise HTTPException(404, 'Limit not found.')
        if not approved and _needs_second_person(db, dict(current), None):
            return store.request_change(db, actor, 'risk_limits', limit_id, 'DELETE_RISK_LIMIT',
                                        f"Remove a LIVE risk limit: {current['kind']} ({current['scope'].lower()}) {current['value'].normalize()}",
                                        {'record': json.loads(json.dumps(store.clean(current), default=str))}, base_version=current['version'], reason=reason)
        before = db.execute('DELETE FROM risk_limits WHERE id=%s RETURNING *', (limit_id,)).fetchone()
        store.audit(db, actor, 'DELETE_RISK_LIMIT', 'risk_limit', limit_id, dict(before), None, reason)
    return None


def limits(db) -> list[dict]:
    rows = db.execute("""SELECT l.*, CASE l.scope WHEN 'ACCOUNT' THEN a.code WHEN 'STRATEGY' THEN s.code WHEN 'INSTRUMENT' THEN i.symbol
                                WHEN 'DEPLOYMENT' THEN ds.code || ' · ' || di.symbol || ' · ' || da.code
                                WHEN 'DESK' THEN w.name WHEN 'BROKER' THEN p.name WHEN 'USER' THEN u.username ELSE 'Firm' END AS target_name
                         FROM risk_limits l LEFT JOIN ws_workspaces w ON w.id=l.target_id LEFT JOIN cfg_providers p ON p.id=l.target_id
                         LEFT JOIN cfg_users u ON u.id=l.target_id LEFT JOIN cfg_accounts a ON a.id=l.target_id LEFT JOIN cfg_strategies s ON s.id=l.target_id
                         LEFT JOIN cfg_instruments i ON i.id=l.target_id LEFT JOIN cfg_deployments d ON d.id=l.target_id
                         LEFT JOIN cfg_strategies ds ON ds.id=d.strategy_id LEFT JOIN cfg_instruments di ON di.id=d.instrument_id
                         LEFT JOIN cfg_accounts da ON da.id=d.account_id
                         ORDER BY array_position(ARRAY['FIRM','ACCOUNT','STRATEGY','INSTRUMENT','DEPLOYMENT','DESK','BROKER','USER'], l.scope), target_name, l.kind""").fetchall()
    return [store.clean(r) for r in rows]


def applicable(db, scopes: dict, source: str | None = None, soft: bool = False) -> dict[str, dict]:
    """The tightest enabled limit of each kind among the scopes that apply. A scope's value may be one id or a list
    (an order's deployment can sit on several desks). 1.28.0: only limits in force now (effective_from, expires_at),
    for this source (MANUAL or STRATEGY orders), hard ones unless soft=True asks for the warn-only ones instead."""
    out: dict[str, dict] = {}
    rows = db.execute('SELECT * FROM risk_limits WHERE enabled AND (expires_at IS NULL OR expires_at > now()) '
                      'AND (effective_from IS NULL OR effective_from <= now()) AND hard = %s', (not soft,)).fetchall()
    from ..riskintel.states import firm_covers
    for r in rows:
        if r['scope'] == 'FIRM' and not firm_covers(dict(r), scopes):
            continue
        if r['scope'] != 'FIRM':
            want = scopes.get(r['scope'])
            ids = {str(x) for x in want} if isinstance(want, (list, tuple, set)) else ({str(want)} if want else set())
            if str(r['target_id']) not in ids:
                continue
        if source and r.get('applies_to', 'BOTH') not in ('BOTH', source):
            continue
        tighter = D(r['value']) > D(out[r['kind']]['value']) if r['kind'] in out and r['kind'].startswith('MIN_') else (
            r['kind'] not in out or D(r['value']) < D(out[r['kind']]['value']))
        if tighter:
            out[r['kind']] = dict(r)
    return out


# ---------- sizing ----------

def size(db, dep: dict, price: Decimal, atr: float | None, stop_distance: Decimal | None = None, side: str | None = None) -> tuple[Decimal | None, str]:
    """Order quantity for a new position of a deployment, before rounding to the lot step; (None, reason) if not possible.
    stop_distance (0.73.0): a trade idea's own entry-to-stop distance, used by RISK_PCT instead of ATR × multiple.
    1.16.0: an approved SIZING graph bound to the deployment (or its strategy code) decides instead (C-06); a LIVE pilot
    caps the result at its max_quantity (S-4.3)."""
    qty, why = _size(db, dep, price, atr, stop_distance)
    if qty is not None and dep.get('id'):   # 1.28.0: a playbook's size cut on any covering scope (never enlarges)
        from ..riskintel import states as _states
        st = _states.effective(db, _states.order_scopes(db, dep['account_id'], dep['instrument_id'], dep, None))
        if st['size_factor'] is not None and st['size_factor'] < 1:
            qty = qty * Decimal(str(st['size_factor']))
            why = f"{why} · cut to {st['size_factor']:.0%} by the risk state"
    if qty is not None and side and dep.get('account_id'):   # 1.29.0 (RI-06): correlation with what is already held
        from ..riskintel import correlation as _corr
        book_mode = 'PAPER' if str(dep.get('mode') or '').upper() == 'PAPER' else 'BROKER'
        f, info = _corr.factor(db, dep['account_id'], dep['instrument_id'], side, book_mode)
        if f < 1:
            qty = qty * f
            why = f"{why} · × {f.normalize()} for correlation {info['weighted_correlation']} with the book"
    cap = D((dep.get('pilot') or {}).get('max_quantity'))
    if qty is not None and cap is not None and qty > cap:
        return cap, f'{why} · capped by the pilot at {cap.normalize()}'
    return qty, why


def _sizing_graph(db, dep: dict, price: Decimal) -> tuple[Decimal | None, str] | None:
    """S-4.5: the active SIZING binding for this deployment (its id) or its strategy (code), run with the values a
    sizing decision has: the instrument, the latest quote and the account (broker book: its balance, equity and free
    margin from a fresh book; paper book: its equity for all three). A graph that needs anything else refuses."""
    code = db.execute('SELECT code FROM cfg_strategies WHERE id=%s', (str(dep['strategy_id']),)).fetchone() if dep.get('strategy_id') else None
    targets = ([str(dep['id'])] if dep.get('id') else []) + ([code['code']] if code else [])
    if not targets:
        return None   # a sizing preview without a deployment or strategy: nothing can be bound to it
    b = db.execute("""SELECT b.parameters, v.definition, v.hash, v.version, g.code FROM calc_bindings b JOIN calc_graph_versions v ON v.id=b.graph_version_id
                      JOIN calc_graphs g ON g.id=v.graph_id WHERE b.kind='SIZING' AND b.active AND b.target = ANY(%s)
                      ORDER BY (b.target = %s) DESC LIMIT 1""", (targets, str(dep.get('id') or ''))).fetchone()
    if not b:
        return None
    from ..calc.engine import plan_for
    from ..calc.nodes import Ctx
    from ..calc.run import execute
    ins = instrument(db, dep['instrument_id'])
    scalars = {'instrument': {k: D(ins.get(k)) for k in ('tick_size', 'contract_size', 'min_quantity', 'quantity_step') if ins.get(k) is not None}}
    q = db.execute('SELECT bid, ask FROM md_latest WHERE account_id=%s AND broker_symbol=(SELECT broker_symbol FROM cfg_symbol_mappings WHERE id=%s)',
                   (str(dep['account_id']), str(dep.get('data_mapping_id')))).fetchone() if dep.get('data_mapping_id') else None
    if q and q['bid'] is not None and q['ask'] is not None:
        bid, ask = D(q['bid']), D(q['ask'])
        scalars['quote'] = {'bid': bid, 'ask': ask, 'mid': (bid + ask) / 2, 'spread': ask - bid}
    eq = portfolio.sizing_equity(db, dep)
    if eq.get('equity') is not None:
        if eq.get('kind') == 'BROKER_EQUITY':
            row = db.execute('SELECT money FROM pt_broker_snapshots WHERE account_id=%s AND ok ORDER BY at DESC LIMIT 1', (str(dep['account_id']),)).fetchone()
            m = (row['money'] or {}) if row else {}
            if all(m.get(k) not in (None, '') for k in ('balance', 'margin_free')):
                scalars['account'] = {'equity': eq['equity'], 'balance': D(m['balance']), 'free_margin': D(m['margin_free']), 'currency': eq['currency']}
        else:
            scalars['account'] = {'equity': eq['equity'], 'balance': eq['equity'], 'free_margin': eq['equity'], 'currency': eq['currency']}
    label = f"{b['code']} v{b['version']}"
    try:
        res = execute(plan_for(b['definition'], b['hash'], b['parameters'] or {}), Ctx([], 'H1', scalars))
    except Exception as exc:  # noqa: BLE001 - a graph that cannot run refuses the order, it never guesses
        return None, f'SIZING_GRAPH_FAILED: {label}: {exc}'
    if not res.ok or not isinstance(res.outputs.get('quantity'), Decimal):
        first = next(iter(res.errors.items()), ('graph', 'no quantity')) if not res.ok else ('graph', 'no quantity')
        return None, f'SIZING_GRAPH_FAILED: {label}: node {first[0]}: {first[1]}'
    weight = D(dep.get('weight')) if dep.get('weight') is not None else Decimal(1)
    note = res.outputs.get('note') or ''
    return res.outputs['quantity'] * weight, f"graph {label}{' (' + note + ')' if note else ''}" + (f' × weight {weight.normalize()}' if weight != 1 else '')


def _size(db, dep: dict, price: Decimal, atr: float | None, stop_distance: Decimal | None = None) -> tuple[Decimal | None, str]:
    s = dep.get('sizing') or {'method': 'FIXED_QTY', 'quantity': '1'}
    ins = instrument(db, dep['instrument_id'])
    contract = D(ins.get('contract_size')) or Decimal(1)
    method = s.get('method', 'FIXED_QTY')
    weight = D(dep.get('weight')) if dep.get('weight') is not None else Decimal(1)
    if weight == 0:
        return None, 'WEIGHT_ZERO: the deployment weight is 0 (Portfolio › Allocation)'
    graph = _sizing_graph(db, dep, price)
    if graph is not None:
        return graph
    if method == 'FIXED_QTY':
        qty = (D(s.get('quantity')) or Decimal(1)) * weight
        return qty, f"fixed {s.get('quantity')}" + (f' × weight {weight.normalize()}' if weight != 1 else '')
    eq = portfolio.sizing_equity(db, dep)
    if method != 'FIXED_NOTIONAL' and eq.get('equity') is None:
        return None, (f"CAPITAL_BASIS_UNAVAILABLE: {eq.get('basis')} is {str(eq.get('state', 'missing')).lower().replace('_', ' ')}"
                      ' — no figure to size from (the broker book is never sized from the paper record)')
    rate = fx_rate(db, ins.get('quote_currency'), eq['currency'])
    if rate is None:
        return None, f"FX_RATE_MISSING: no collected pair converts {ins.get('quote_currency')} to {eq['currency']}"
    if method == 'FIXED_NOTIONAL':
        per_unit = price * contract * rate
        return (D(s['notional']) * weight / per_unit if per_unit else None), f"notional {s['notional']} {eq['currency']} × weight {weight.normalize()}"
    risk_amount = eq['equity'] * D(s['risk_pct']) / 100 * weight
    if stop_distance:
        per_unit = stop_distance * contract * rate
        return (risk_amount / per_unit if per_unit else None), (f"{s['risk_pct']}% of {eq.get('basis', 'equity')} {eq['equity']:.2f} over the idea's stop {stop_distance}"
                                                                + (f' × weight {weight.normalize()}' if weight != 1 else ''))
    if not atr:
        return None, 'ATR_UNKNOWN: the ATR of the strategy timeframe is not available yet'
    per_unit = D(atr) * D(s['atr_multiple']) * contract * rate
    return (risk_amount / per_unit if per_unit else None), (f"{s['risk_pct']}% of {eq.get('basis', 'equity')} {eq['equity']:.2f} over {s['atr_multiple']}×ATR"
                                                            + (f' × weight {weight.normalize()}' if weight != 1 else ''))


def lot(db, instrument_id, qty: Decimal) -> tuple[Decimal, str | None]:
    """Round down to the instrument's quantity step and check the minimum."""
    ins = instrument(db, instrument_id)
    step, minimum = D(ins.get('quantity_step')) or Decimal(1), D(ins.get('min_quantity')) or Decimal(1)
    q = floor_step(qty, step)
    if q < minimum:
        return q, f'SIZE_BELOW_MINIMUM: {qty.normalize()} rounds to {q.normalize()}, under the smallest tradable {minimum.normalize()}'
    return q, None


# ---------- the pre-trade check ----------

WORKING_STATES = ('APPROVED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'UNKNOWN')


def lock_book(db, account_id, mode: str) -> None:
    """Serialise risk checks for one account book until the transaction ends (two orders cannot both pass a limit
    that only one fits). Taken before any figure is read; never held across a broker call (checks run before sending)."""
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f'risk:{account_id}:{mode}',))


def working(db, account_id, mode: str, exclude=None) -> dict[str, dict]:
    """Unfilled remainders of the book's live orders per instrument: {instrument_id: {'BUY': qty, 'SELL': qty, 'price': {...}}}.
    UNKNOWN and cancel-pending orders count: their outcome is not known, so their quantity stays reserved."""
    out: dict[str, dict] = {}
    rows = db.execute("""SELECT instrument_id, side, sum(quantity - filled_qty) AS rem, max(COALESCE(limit_price, stop_price)) AS level
                           FROM oms_orders WHERE account_id=%s AND mode=%s AND state = ANY(%s) AND id IS DISTINCT FROM %s
                          GROUP BY 1, 2""", (str(account_id), mode, list(WORKING_STATES), str(exclude) if exclude else None)).fetchall()
    for r in rows:
        e = out.setdefault(str(r['instrument_id']), {'BUY': ZERO, 'SELL': ZERO, 'level': None})
        e[r['side']] = D(r['rem'])
        e['level'] = r['level'] if r['level'] is not None else e['level']
    return out


def paper_quote_problem(db, quote: dict, now: datetime, max_age: int) -> str | None:
    """A paper execution must use a live price even when its order reduces exposure."""
    seen = quote.get('received_at') or quote.get('source_time')
    source_time = quote.get('source_time')
    if (seen is None or not 0 <= (now - seen).total_seconds() <= max_age or
            (source_time is not None and not 0 <= (now - source_time).total_seconds() <= max_age)):
        return 'STALE_PRICE: the paper quote has missing, expired or future timestamps'
    if not (quote['bid'].is_finite() and quote['ask'].is_finite() and 0 < quote['bid'] <= quote['ask']):
        return 'INVALID_PRICE: the paper quote has invalid bid/ask prices'
    from ..md.health import gate as feed_gate
    return feed_gate(db, quote.get('account_id'), quote.get('broker_symbol'), now, store.policy)


def check(db, order: dict, deployment: dict | None, now: datetime, quote: dict | None, flatten: bool = False,
          *, phase: str = 'ADMIT') -> dict:
    """Every check, in order; returns {approved, quantity, reasons, inputs}. A check that cannot be made refuses.
    phase: ADMIT (a new order), DISPATCH (1.47.0: an approved broker order just before it is sent — everything an
    admission checks, against the book as it is now and without this order's own reservation; only the two pacing
    counts that the order already used at admission are left out), MATCH and PROTECT (paper matching and protection)."""
    reasons: list[str] = []
    admit = phase in ('ADMIT', 'DISPATCH')
    ins = instrument(db, order['instrument_id'])
    scopes = {'ACCOUNT': str(order['account_id']), 'INSTRUMENT': str(order['instrument_id']),
              'STRATEGY': str(deployment['strategy_id']) if deployment else None, 'DEPLOYMENT': str(deployment['id']) if deployment else None}
    # 1.28.0 (risk intelligence): desks, broker and user scopes; manual or strategy source for limits that apply to one.
    from ..riskintel import states as _states
    scopes = {**_states.order_scopes(db, order['account_id'], order['instrument_id'], deployment, order.get('created_by')), **scopes}
    source = 'STRATEGY' if deployment else 'MANUAL'
    qty = order['quantity']
    mode = order['mode']
    lock_book(db, order['account_id'], mode)
    current = portfolio.position_qty(db, order['account_id'], order['instrument_id'], mode=mode)
    if mode == 'PAPER' and flatten:
        position = db.execute('SELECT quantity FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s '
                              'AND deployment_id IS NOT DISTINCT FROM %s',
                              (order['account_id'], order['instrument_id'], mode, order.get('deployment_id'))).fetchone()
        current = D(position['quantity']) if position else ZERO
    signed = qty if order['side'] == 'BUY' else -qty
    after = current + signed
    reducing = current != 0 and abs(after) < abs(current) and (after == 0 or (after > 0) == (current > 0))
    # A paper account trades only its chosen markets (any, forex, India or a custom list); closing is always allowed.
    from . import paper
    outside = None if reducing or flatten else paper.scope_reason(db, order['account_id'], {**ins, 'id': order['instrument_id']})
    if outside:
        reasons.append(f'OUTSIDE_PAPER_SCOPE: {outside}')
    if mode == 'BROKER' and paper.is_paper(db, order['account_id']):
        reasons.append('PAPER_ACCOUNT_IS_SIMULATED: a paper account never sends orders to a broker')
    work = working(db, order['account_id'], mode, exclude=order.get('id'))
    mine = work.get(str(order['instrument_id']), {'BUY': ZERO, 'SELL': ZERO})
    # The largest long and short the book could reach if every working order and this one filled.
    reach_long = current + mine['BUY'] + (qty if order['side'] == 'BUY' else ZERO)
    reach_short = current - mine['SELL'] - (qty if order['side'] == 'SELL' else ZERO)
    projected = max(abs(reach_long), abs(reach_short))
    inputs = {'mode': order['mode'], 'book': mode, 'position_before': str(current), 'position_after': str(after), 'reduce_only': reducing,
              'working_buy': str(mine['BUY']), 'working_sell': str(mine['SELL']), 'position_projected': str(projected)}
    if mode == 'PAPER' and flatten and not reducing:
        reasons.append('REDUCE_ONLY: this order would not reduce the position in its paper book')

    # 1. Kill switches (an operator's flatten may still remove risk).
    for k in engaged(db, scopes):
        if not (flatten and reducing):
            reasons.append(f"KILL_SWITCH_{k['scope']}: {k['reason']}")
    # 1b'. Trading state (1.28.0): REDUCING lets only reducing orders through; HALTED and FLATTEN only an operator's
    # flatten (and resting reducing orders matching or protecting). The tightest covering state applies.
    st = _states.effective(db, scopes)
    inputs['risk_state'] = st['state']
    if st['state'] == 'CAUTION' and not reducing:   # new risk allowed, at the cut size (strategy sizing applies it)
        inputs['caution'] = {'size_factor': st['size_factor']}
    if st['state'] not in ('ACTIVE', 'CAUTION'):
        allowed = (reducing and (st['state'] == 'REDUCING' or flatten or phase in ('MATCH', 'PROTECT')))
        if not allowed:
            why = '; '.join(f"{r['scope'].lower()}: {r['reason']}" for r in st['rows'] if r['state'] == st['state'])[:300]
            reasons.append(f"STATE_{st['state']}: {why}")
    # 1b''. A stale risk monitor (1.28.0, owner default): new risk is refused while the monitor is behind.
    if not flatten and admit:
        from ..riskintel import monitor as _monitor
        deg = _monitor.degraded(db)
        if deg and (not reducing or deg[0] == 'HALTED'):
            reasons.append(f'RISK_SYSTEM_DEGRADED: {deg[1]}')
    # 1c. Time controls (1.28.0): no-trade windows, event windows, after the square-off time — new risk only.
    if not reducing and not flatten and admit:
        from ..riskintel import timecontrols
        reasons += timecontrols.problems(db, scopes, ins, now)
    # 1a. 0.88.0 Indian F&O: whole lots, the freeze quantity, the expiry-day cut-off for new short options (with the 2% ELM
    # note before it); a reducing order is never blocked by these.
    if ins.get('market') in ('NSE_FO', 'BSE_FO'):
        from ..fno import guards
        refused, notes, fno_in = guards.check(db, ins, order['side'], qty, reducing or flatten, now)
        reasons.extend(refused)
        inputs.update({k: v for k, v in fno_in.items() if v is not None})
        if notes:
            inputs['fno_notes'] = notes
    # 1b. Capital partition of the deployment: paused, or past its own drawdown limit (new risk only).
    if deployment and deployment.get('partition_id') and not reducing:
        pe = portfolio.partition_equity(db, deployment['partition_id'])
        if pe and pe['status'] == 'PAUSED':
            reasons.append(f"PARTITION_PAUSED: capital partition {pe['name']} is paused")
        elif pe and pe.get('max_drawdown_pct') is not None and pe['drawdown_pct'] > D(pe['max_drawdown_pct']):
            reasons.append(f"PARTITION_DRAWDOWN: {pe['name']} is {pe['drawdown_pct']}% below its capital (limit {pe['max_drawdown_pct']}%)")
    # 2. Real orders: the order adapter and the environment's order-sending switch.
    if order['mode'] == 'BROKER':
        env = db.execute('SELECT c.environment FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                         (str(order['account_id']),)).fetchone()['environment']
        ctl = store.execution_controls(db).get(env) or {}
        if not ctl.get('trading_enabled'):
            reasons.append(f'ORDER_SENDING_OFF_{env}: order sending is off for {env} accounts (Setup › Order sending)')
        elif env == 'LIVE':
            from .. import platform_mode
            if platform_mode.live_blocked(db):
                reasons.append(platform_mode.LIVE_BLOCKED_REASON)
        if env == 'LIVE':   # S-1.6: the broker's own, current word that this account may trade this segment
            from . import permissions
            refused = permissions.problem(db, order['account_id'], order)
            if refused:
                reasons.append(refused)
        from . import brokers
        cap = brokers.capability(db, order['account_id'])
        reasons += cap['reasons']
        inputs['adapter'] = cap.get('adapter')
        inputs['environment'] = env
        if not order.get('broker_symbol'):
            reasons.append("NO_BROKER_SYMBOL: this account has no broker symbol for the instrument (Setup › Instruments › mapping)")
        if order.get('order_type') == 'STOP' and not order.get('stop_price'):
            reasons.append('STOP_PRICE_MISSING')
    # 3. Market state and price.
    platform = (db.execute('SELECT c.platform FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                           (str(order['account_id']),)).fetchone() or {}).get('platform') or ''
    # The account's platform decides an MT5 CFD's market (FX hours); before 1.10.0 it was left empty, so CFDs without an
    # explicit market were treated as always open.
    market = markets.market_for(ins.get('market'), quote['broker_symbol'] if quote else '', platform, ins.get('asset_class') or '')
    from . import reference
    if not reference.is_open(db, market, now, order.get('instrument_id')):   # sessions, closed days (S-3.1), instrument hours (CR-21)
        reasons.append(f'MARKET_CLOSED: {market} is closed now')
    if quote is None:
        reasons.append('NO_PRICE: no live price for this instrument')
    else:
        # A price older than the limit (Trading settings) is not a price to decide or fill on. A real order that closes
        # a position is still allowed: the broker prices it, and holding risk because a feed stopped is worse.
        seen = quote.get('received_at') or quote.get('source_time')
        limit_s = int((db.execute('SELECT max_quote_age_seconds FROM tr_settings WHERE id').fetchone() or {}).get('max_quote_age_seconds') or 60)
        age = (now - seen).total_seconds() if seen is not None else None
        inputs['quote'] = {'broker_symbol': quote.get('broker_symbol'), 'account_id': quote.get('account_id'),
                           'source': quote.get('source'), 'source_time': quote.get('source_time'),
                           'received_at': quote.get('received_at'), 'mid': quote.get('mid'),
                           'age_seconds': int(age) if age is not None else None, 'max_age_seconds': limit_s}
        if phase in ('MATCH', 'PROTECT'):
            problem = paper_quote_problem(db, quote, now, limit_s)
            if problem:
                reasons.append(problem)
        elif age is not None and age > limit_s and not (order['mode'] == 'BROKER' and reducing):
            reasons.append(f'STALE_PRICE: the last price is {int(age)} s old (limit {limit_s} s; Trading settings)')
        # Stage 1 feed health: a price from a feed that is offline, rejected, unlisted or scoring badly is not one to add
        # risk on (signals reach the market only through this check). Reducing orders still pass.
        if not reducing and admit:
            from ..md.health import gate as feed_gate
            unfit = feed_gate(db, quote.get('account_id'), quote.get('broker_symbol'), now, store.policy)
            if unfit:
                reasons.append(unfit)
    if order.get('order_type') == 'LIMIT' and not order.get('limit_price'):
        reasons.append('LIMIT_PRICE_MISSING')
    if order['mode'] == 'PAPER' and order.get('order_type') == 'STOP' and not order.get('stop_price'):
        reasons.append('STOP_PRICE_MISSING')
    # 4. Lot rules.
    q, problem = lot(db, order['instrument_id'], qty)
    protective = phase == 'PROTECT' and reducing
    if problem and not protective:
        reasons.append(problem)
    elif q != qty and not protective:
        reasons.append(f'QUANTITY_STEP: {qty.normalize()} is not a multiple of the quantity step (would be {q.normalize()})')
    # 5. Limits (the tightest of each kind). Loss limits set on a strategy or a run are compared with that run's own
    # loss (below), not with the whole account's.
    lim = applicable(db, scopes, source)
    soft_lim = applicable(db, scopes, source, soft=True)   # 1.28.0: warn-only limits
    soft_warn: list[str] = []
    run_loss_limits = {k: lim.pop(k) for k in ('MAX_DAILY_LOSS',) if k in lim and lim[k]['scope'] in ('STRATEGY', 'DEPLOYMENT', 'DESK')}
    if run_loss_limits:
        account_only = applicable(db, {'ACCOUNT': scopes['ACCOUNT']}, source)
        if 'MAX_DAILY_LOSS' in account_only:
            lim['MAX_DAILY_LOSS'] = account_only['MAX_DAILY_LOSS']
    inputs['limits'] = {kind: str(row['value']) for kind, row in lim.items()}
    evaluated = {}
    inputs['evaluated_limits'] = evaluated

    need = set(lim) | set(soft_lim)

    def over(kind: str, value: Decimal, text: str, lower: bool = False, inclusive: bool = False):
        for table, hard in ((lim, True), (soft_lim, False)):
            if kind not in table:
                continue
            row = table[kind]
            threshold = D(row['value'])
            ad = row.get('adaptive') or {}
            if ad.get('on'):   # 1.28.0: adaptive limits tighten with volatility, never loosen
                from ..riskintel import adaptive
                f, info = adaptive.multiplier(db, order['account_id'], order['instrument_id'], ad.get('floor', '0.5'))
                if f < 1:
                    threshold = (threshold * f).quantize(Decimal('0.000001'))
                    inputs.setdefault('adaptive', {})[kind] = info
            breached = value < threshold if lower else (value >= threshold if inclusive else value > threshold)
            if hard:
                evaluated[kind] = {'value': str(value), 'threshold': str(threshold), 'breached': breached,
                                   'scope': row['scope'], 'limit_id': row['id']}
            if breached:
                sign = '<' if lower else ('>=' if inclusive else '>')
                (reasons if hard else soft_warn).append(
                    f"{kind}: {text} {value.normalize()} {sign} limit {threshold.normalize()} ({row['scope'].lower()})")

    if not protective:
        over('MAX_ORDER_QTY', qty, 'order')
    level = order.get('limit_price') or order.get('stop_price')
    if 'MAX_PRICE_DEVIATION_PCT' in need and level and quote is not None and quote['mid']:
        over('MAX_PRICE_DEVIATION_PCT', abs(D(level) - quote['mid']) / quote['mid'] * 100, 'price away from the market %')
    open_orders = db.execute('SELECT count(*) AS n FROM oms_orders WHERE account_id=%s AND mode=%s AND state = ANY(%s) AND id IS DISTINCT FROM %s',
                             (str(order['account_id']), mode, list(WORKING_STATES), str(order['id']) if order.get('id') else None)).fetchone()['n']
    if admit:
        over('MAX_OPEN_ORDERS', Decimal(open_orders + 1), 'working orders')
    per_min = db.execute('SELECT count(*) AS n FROM oms_orders WHERE account_id=%s AND created_at > %s AND created_at <= %s',
                         (str(order['account_id']), now - timedelta(minutes=1), now)).fetchone()['n']
    if phase == 'ADMIT':
        over('MAX_ORDERS_PER_MINUTE', Decimal(per_min + 1), 'orders this minute')
    if admit and not reducing and not flatten:   # 1.29.0: the owner's approved risk-check graphs (G-13), enforced
        from ..riskintel import graphs as _graphs
        g_refuse, g_warn, g_trace = _graphs.evaluate(db, order, deployment, ins, quote, current)
        reasons += g_refuse
        soft_warn += g_warn
        if g_trace:
            inputs['risk_graphs'] = g_trace
    if admit and not reducing and not flatten:   # 1.28.0 behaviour, breadth and spread limits
        if 'MAX_TRADES_PER_DAY' in need:
            n = db.execute("SELECT count(*) AS n FROM oms_orders WHERE account_id=%s AND mode=%s AND created_at >= %s AND source <> 'FLATTEN' "
                           'AND id IS DISTINCT FROM %s', (str(order['account_id']), mode, portfolio.trading_day_start(db, now),
                                                          str(order['id']) if order.get('id') else None)).fetchone()['n']
            over('MAX_TRADES_PER_DAY', Decimal(n + 1), 'orders today')
        if 'MIN_SECONDS_BETWEEN_TRADES' in need and phase == 'ADMIT':   # pacing between new orders, not between sends
            last = db.execute("SELECT max(created_at) AS t FROM oms_orders WHERE account_id=%s AND mode=%s AND source <> 'FLATTEN' "
                              'AND id IS DISTINCT FROM %s AND created_at <= %s',
                              (str(order['account_id']), mode, str(order['id']) if order.get('id') else None, now)).fetchone()['t']
            if last is not None:
                over('MIN_SECONDS_BETWEEN_TRADES', Decimal(int((now - last).total_seconds())), 'seconds since the last order', lower=True)
        if 'MAX_LOSING_STREAK' in need:
            streak = 0
            for f in db.execute('SELECT realised_pnl FROM oms_fills WHERE account_id=%s AND mode=%s AND at >= %s AND realised_pnl <> 0 '
                                'ORDER BY at DESC LIMIT 50', (str(order['account_id']), mode, portfolio.trading_day_start(db, now))).fetchall():
                if D(f['realised_pnl']) >= 0:
                    break
                streak += 1
            over('MAX_LOSING_STREAK', Decimal(streak), 'losing closes in a row today', inclusive=True)
        if 'MAX_OPEN_POSITIONS' in need and current == 0:
            n = db.execute('SELECT count(DISTINCT instrument_id) AS n FROM pf_positions WHERE account_id=%s AND mode=%s AND quantity <> 0',
                           (str(order['account_id']), mode)).fetchone()['n']
            over('MAX_OPEN_POSITIONS', Decimal(n + 1), 'open positions')
        if ('MAX_DEPTH_SHARE_PCT' in need or 'MAX_EXIT_MINUTES' in need) and quote is not None:   # 1.29.0: order-book liquidity
            from ..riskintel import depth as _depth
            if 'MAX_DEPTH_SHARE_PCT' in need:
                dp = _depth.latest(db, order['account_id'], order['instrument_id'])
                if dp is None:
                    (reasons if 'MAX_DEPTH_SHARE_PCT' in lim else soft_warn).append(
                        'DEPTH_UNAVAILABLE: no fresh order-book depth for this instrument (Risk › Brokers & liquidity)')
                else:
                    wk = _depth.walk(dp, order['side'], qty * (D(ins.get('contract_size')) or Decimal(1)))
                    inputs['depth'] = {k: wk[k] for k in ('visible', 'share_pct', 'avg_price', 'slippage_bps', 'levels_used')}
                    over('MAX_DEPTH_SHARE_PCT', D(wk['share_pct']), 'share of the visible book on the other side %')
            if 'MAX_EXIT_MINUTES' in need:
                ex = _depth.exit_minutes(db, order['account_id'], order['instrument_id'], (abs(current + signed)) * (D(ins.get('contract_size')) or Decimal(1)))
                if ex.get('minutes') is None:
                    (reasons if 'MAX_EXIT_MINUTES' in lim else soft_warn).append(f"EXIT_TIME_UNAVAILABLE: {ex.get('problem')}")
                else:
                    inputs['exit_minutes'] = ex['minutes']
                    over('MAX_EXIT_MINUTES', D(ex['minutes']), 'minutes to exit the position at the participation rate')
        if 'MAX_SPREAD_PCT' in need and quote is not None and quote.get('mid'):
            over('MAX_SPREAD_PCT', (D(quote['ask']) - D(quote['bid'])) / D(quote['mid']) * 100, 'spread %')
    valuation = None
    if not reducing:
        day_start = portfolio.trading_day_start(db, now)
        over('MAX_POSITION_QTY', projected, 'position')
        loss_kinds = ('MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT')
        money_kinds = ('MAX_GROSS_EXPOSURE', 'MAX_INSTRUMENT_EXPOSURE', 'MAX_ORDER_NOTIONAL', 'MAX_MARGIN_PCT', 'MAX_LEVERAGE', 'MAX_VAR_PCT',
                       'MAX_CONCENTRATION_PCT', 'MAX_BROKER_EXPOSURE', 'MAX_ES_PCT', 'MAX_RISK_PER_TRADE_PCT', 'MAX_SPAN_MARGIN_PCT')
        eq = portfolio.equity(db, order['account_id'], mode) if any(k in need for k in loss_kinds + money_kinds) else None
        if eq is not None:
            valuation = {'book': mode, 'complete': eq['complete'], 'unvalued': eq['unvalued'], 'currency': eq['currency']}
            if eq['unvalued'] and any(k in need for k in loss_kinds + money_kinds if k != 'MAX_ORDER_NOTIONAL'):
                names = ', '.join(f"{u['symbol']} ({'no price' if u['reason'] == 'NO_MARK' else 'no FX rate'})" for u in eq['unvalued'][:5])
                reasons.append(f'VALUATION_INCOMPLETE: holdings of the {mode.lower()} book cannot be valued: {names}')
        if any(k in need for k in loss_kinds):
            if eq['missing_fx']:
                reasons.append(f"FX_RATE_MISSING: cannot value positions in {', '.join(eq['missing_fx'])} in {eq['currency']}")
            basis: dict = {}
            loss = -portfolio.day_pnl(db, order['account_id'], day_start=day_start, mode=mode, explain=basis)
            inputs.update({'equity': str(eq['equity']), 'drawdown_pct': str(eq['drawdown_pct']), 'day_loss': str(loss), 'day_loss_basis': basis})
            over('MAX_DAILY_LOSS', loss, 'loss today')
            over('MAX_DRAWDOWN_PCT', eq['drawdown_pct'], 'drawdown %')
        if run_loss_limits and deployment:
            from . import governance
            row = run_loss_limits['MAX_DAILY_LOSS']
            if row['scope'] == 'DEPLOYMENT':
                ids = [deployment['id']]
            elif row['scope'] == 'DESK':   # 1.28.0: every run of the desk on this account
                ids = [r['deployment_id'] for r in db.execute('SELECT r.deployment_id FROM ws_runs r JOIN cfg_deployments d ON d.id=r.deployment_id '
                                                              'WHERE r.workspace_id=%s AND d.account_id=%s', (str(row['target_id']), str(order['account_id']))).fetchall()]
            else:
                ids = [r['id'] for r in db.execute('SELECT id FROM cfg_deployments WHERE strategy_id=%s AND account_id=%s',
                                                   (str(deployment['strategy_id']), str(order['account_id']))).fetchall()]
            run_loss = governance.run_day_loss(db, ids, order['account_id'], day_start=day_start)
            inputs['run_day_loss'] = str(run_loss)
            threshold = D(row['value'])
            evaluated['MAX_DAILY_LOSS_RUN'] = {'value': str(run_loss), 'threshold': str(threshold), 'breached': run_loss > threshold,
                                               'scope': row['scope'], 'limit_id': row['id']}
            if run_loss > threshold:
                reasons.append(f"MAX_DAILY_LOSS: {row['scope'].lower()} loss today {run_loss.normalize()} > limit {threshold.normalize()} ({row['scope'].lower()})")
        if any(k in need for k in money_kinds):
            if quote is not None:
                rate = fx_rate(db, ins.get('quote_currency'), eq['currency'])
                if rate is None:
                    reasons.append(f"FX_RATE_MISSING: no collected pair converts {ins.get('quote_currency')} to {eq['currency']}")
                else:
                    contract = D(ins.get('contract_size')) or Decimal(1)
                    exp = portfolio.exposure(db, order['account_id'], mode)
                    gross = sum((a['gross'] for a in exp['accounts']), ZERO)
                    held: dict[str, Decimal] = {}
                    for position in portfolio.positions(db, order['account_id'], mode=mode):
                        iid = str(position['instrument_id'])
                        held[iid] = held.get(iid, ZERO) + D(position['quantity'])
                    # Working orders in other instruments that would grow the book's gross exposure if they filled.
                    pending = ZERO
                    for iid, w in work.items():
                        if iid == str(order['instrument_id']):
                            continue
                        cur = held.get(iid, ZERO)
                        grow = max(abs(cur + w['BUY']), abs(cur - w['SELL'])) - abs(cur)
                        if grow <= 0:
                            continue
                        wins = instrument(db, iid)
                        wq = live_quote(db, order['account_id'], iid)
                        wrate = fx_rate(db, wins.get('quote_currency'), eq['currency'])
                        wpx = wq['mid'] if wq else (D(w['level']) if w['level'] is not None else None)
                        if wpx is None or wrate is None:
                            reasons.append(f"VALUATION_INCOMPLETE: a working order in {wins.get('symbol')} cannot be valued")
                            continue
                        pending += grow * wpx * (D(wins.get('contract_size')) or Decimal(1)) * wrate
                    unit = quote['mid'] * contract * rate
                    add = qty * unit
                    grow_here = (projected - abs(current)) * unit if projected > abs(current) else ZERO
                    inputs['gross_pending_working'] = str(pending.quantize(Decimal('0.01')))
                    over('MAX_GROSS_EXPOSURE', gross + pending + grow_here, 'gross exposure')
                    over('MAX_INSTRUMENT_EXPOSURE', projected * unit, 'exposure in this instrument')
                    over('MAX_ORDER_NOTIONAL', add, 'order value')
                    total = gross + pending + grow_here
                    if total > 0:
                        over('MAX_CONCENTRATION_PCT', projected * unit / total * 100, 'share of gross exposure in this instrument %')
                    if 'MAX_BROKER_EXPOSURE' in need:
                        bg = _broker_gross(db, order['account_id'], mode, eq['currency'])
                        if bg is None:
                            reasons.append('VALUATION_INCOMPLETE: an account at this broker cannot be valued in the account currency')
                        else:
                            over('MAX_BROKER_EXPOSURE', bg + pending + grow_here, 'gross exposure at this broker')
                    equity_now = eq['equity']
                    if any(k in lim for k in ('MAX_MARGIN_PCT', 'MAX_LEVERAGE', 'MAX_VAR_PCT', 'MAX_ES_PCT', 'MAX_RISK_PER_TRADE_PCT', 'MAX_SPAN_MARGIN_PCT')) and equity_now <= 0:
                        reasons.append('EQUITY_NOT_POSITIVE: margin, leverage and VaR limits cannot be checked')
                    elif equity_now > 0:
                        m = margin(db, order['account_id'], extra=(order['instrument_id'], signed, quote['mid']), mode=mode)
                        lev_after = (gross + pending + grow_here) / equity_now
                        inputs.update({'margin_after': str(m['used_after']), 'leverage_after': str(lev_after)})
                        if m['used_after_exact'] is None:
                            if 'MAX_MARGIN_PCT' in need:
                                reasons.append('MARGIN_UNAVAILABLE: the F&O margin cannot be computed (no forward or no INR rate); see Risk › SPAN margin')
                        else:
                            over('MAX_MARGIN_PCT', m['used_after_exact'] / equity_now * 100, 'margin in use %')
                        if 'MAX_SPAN_MARGIN_PCT' in need:   # 1.29.0: SPAN-style margin of the Indian F&O book after the order
                            from ..riskintel import span as _span
                            if _span.is_fno(ins):
                                sp = _span.compute(db, order['account_id'], mode, [(order['instrument_id'], signed)])
                                r_inr = fx_rate(db, 'INR', eq['currency'])
                                if not sp['complete'] or r_inr is None:
                                    reasons.append('SPAN_UNAVAILABLE: ' + ('; '.join(sp['problems']) or 'no INR rate'))
                                else:
                                    inputs['span_after'] = sp['total']
                                    over('MAX_SPAN_MARGIN_PCT', sp['total_exact'] * r_inr / equity_now * 100, 'SPAN margin % of equity')
                        over('MAX_LEVERAGE', lev_after, 'leverage')
                        if 'MAX_VAR_PCT' in need or 'MAX_ES_PCT' in need:
                            from . import var
                            v = var.account_var(db, order['account_id'], extra=(str(order['instrument_id']), signed), mode=mode)
                            if v.get('error'):
                                reasons.append(f"VAR_UNAVAILABLE: {v['error']}")
                            else:
                                inputs['var_after'] = str(v['var'])
                                inputs['es_after'] = str(v['es'])
                                over('MAX_VAR_PCT', v['var'] / equity_now * 100, f"VaR {v['confidence']}% %")
                                over('MAX_ES_PCT', v['es'] / equity_now * 100, f"expected shortfall {v['confidence']}% %")
                        if 'MAX_RISK_PER_TRADE_PCT' in need:   # 1.28.0: loss to the stop, as % of equity
                            stop = order.get('stop_loss') or order.get('stop_price')
                            if stop:
                                risk_amt = qty * abs(quote['mid'] - D(stop)) * contract * rate
                                inputs['risk_to_stop'] = str(risk_amt.quantize(Decimal('0.01')))
                                over('MAX_RISK_PER_TRADE_PCT', risk_amt / equity_now * 100, 'loss to the stop % of equity')
                            else:
                                (reasons if 'MAX_RISK_PER_TRADE_PCT' in lim else soft_warn).append(
                                    'RISK_PER_TRADE_NO_STOP: a risk-per-trade limit applies and the order has no stop-loss to measure it')
    feed = db.execute('SELECT active_plan_id, switched_at, frozen, reason FROM md_feed_state WHERE instrument_id=%s', (str(order['instrument_id']),)).fetchone()
    if feed:   # S-2.1: which source prices this instrument now (lineage), and whether every source has failed
        inputs['feed'] = {'active_plan_id': str(feed['active_plan_id']) if feed['active_plan_id'] else None, 'switched_at': feed['switched_at'],
                          'frozen': feed['frozen']}
        if feed['frozen'] and not reducing:
            reasons.append(f"PRICE_FEED_FROZEN: no price source for this instrument is healthy ({feed['reason']}); new risk waits until one recovers")
    price_for_cost = D(order.get('limit_price') or order.get('stop_price') or (quote['mid'] if quote else 0) or 0)
    if price_for_cost > 0:   # S-3.2: what this fill is expected to cost, from the schedule in force (recorded, not a limit)
        from . import costs
        est = costs.fill_cost(db, order['account_id'], order['instrument_id'], order['side'], qty, price_for_cost, now.date())
        inputs['estimated_costs'] = {'basis': est['basis'], 'schedule_id': est['schedule_id'], 'currency': est['currency'],
                                     'lines': {k: str(v) for k, v in est['lines'].items()}, 'total': str(est['total'])}
    if not reducing and any(k in need for k in FIRM_KINDS):
        firm = firm_exposure(db, order, mode, qty)
        reasons += firm['problems']
        inputs['firm'] = {k: str(v) if isinstance(v, Decimal) else v for k, v in firm.items() if k != 'problems'}
        if not firm['problems']:
            over('MAX_FIRM_GROSS_EXPOSURE', firm['gross_after'], f"firm-wide gross exposure ({firm['currency']})")
            over('MAX_FIRM_NET_EXPOSURE', firm['net_after'], f"firm-wide net exposure in this instrument ({firm['currency']})")
    if not reducing:   # S-5.2 / S-5.3: FIRM factor limits and option greek limits
        from . import factors
        reasons += factors.check(db, order, mode, qty, now)
    approved = not reasons
    if soft_warn:
        inputs['soft_warnings'] = soft_warn
    from ..riskintel import explain as _explain
    text = _explain.explain(approved, reasons, soft=soft_warn)
    if phase != 'MATCH' or approved:
        db.execute('INSERT INTO risk_decisions(id, order_id, intent_id, deployment_id, account_id, instrument_id, side, requested_qty, approved_qty, approved, reasons, inputs, at, '
               'book_mode, valuation, explain) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), order.get('id'), order.get('intent_id'), scopes['DEPLOYMENT'], str(order['account_id']), str(order['instrument_id']), order['side'],
                qty, qty if approved else None, approved, json.dumps(reasons), json.dumps(inputs, default=str), now, mode,
                json.dumps(valuation, default=str) if valuation is not None else None, text))
    return {'approved': approved, 'quantity': qty, 'reasons': reasons, 'inputs': inputs, 'explain': text}


def _broker_gross(db, account_id, mode: str, ccy: str) -> Decimal | None:
    """1.28.0: gross exposure of every account at this account's broker (same provider), in this account's currency."""
    rows = db.execute('SELECT a.id, a.base_currency FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id '
                      'WHERE c.provider_id=(SELECT c2.provider_id FROM cfg_accounts a2 JOIN cfg_connections c2 ON c2.id=a2.connection_id WHERE a2.id=%s)',
                      (str(account_id),)).fetchall()
    total = ZERO
    for r in rows:
        exp = portfolio.exposure(db, r['id'], mode)
        gross = sum((a['gross'] for a in exp['accounts']), ZERO)
        if gross == 0:
            continue
        rate = fx_rate(db, r['base_currency'], ccy)
        if rate is None:
            return None
        total += gross * rate
    return total


def firm_exposure(db, order: dict, mode: str, qty: Decimal) -> dict:
    """G16: every account of one book (BROKER or PAPER) together, in the firm's reporting currency, with this order.
    Serialised firm-wide by an advisory lock held to the end of the transaction, after the account's own lock (one
    lock order, no deadlock), so two orders in different accounts cannot both use the last of a firm-wide limit;
    working orders count as reserved until they fill, are cancelled or expire.
      gross_after: Σ|position value| + the growth every working order (and this one) could add if it filled;
      net_after:   the worst net value in this instrument across accounts: max(|N + buys|, |N − sells|).
    Anything that cannot be valued (no price, no FX rate to the firm currency) is a problem: the order is refused."""
    tenant = (db.execute('SELECT tenant_id FROM cfg_accounts WHERE id=%s', (str(order['account_id']),)).fetchone() or {}).get('tenant_id')
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f'risk:firm:{tenant}:{mode}',))
    ccy = (db.execute('SELECT firm_currency FROM tr_settings WHERE id').fetchone() or {}).get('firm_currency')
    problems: list[str] = []
    if not ccy:
        return {'currency': None, 'gross_after': ZERO, 'net_after': ZERO,
                'problems': ['FIRM_CURRENCY_MISSING: set the firm reporting currency (Risk › Trading day & firm)']}
    # 1.34.0: the firm is the account's organisation; other organisations' books never count towards its limit
    accounts = [r['account_id'] for r in db.execute(
        'SELECT x.account_id FROM (SELECT account_id FROM pf_positions WHERE mode=%s AND quantity <> 0 UNION SELECT account_id FROM oms_orders '
        'WHERE mode=%s AND state = ANY(%s)) x JOIN cfg_accounts a ON a.id=x.account_id '
        'WHERE a.tenant_id = (SELECT tenant_id FROM cfg_accounts WHERE id=%s) UNION SELECT %s::uuid',
        (mode, mode, list(WORKING_STATES), str(order['account_id']), str(order['account_id']))).fetchall()]
    iid_order = str(order['instrument_id'])
    gross = ZERO
    held: dict[tuple, Decimal] = {}
    net_qty = ZERO
    for aid in accounts:
        for p in portfolio.positions(db, aid, mode=mode):
            q = D(p['quantity'])
            held[(str(aid), str(p['instrument_id']))] = held.get((str(aid), str(p['instrument_id'])), ZERO) + q
            if str(p['instrument_id']) == iid_order:
                net_qty += q
            if q == 0:
                continue
            rate = fx_rate(db, p['account_currency'], ccy)
            if p['notional_account'] is None or rate is None:
                problems.append(f"FX_RATE_MISSING: {p['symbol']} in {p['account_code']} cannot be valued in {ccy}")
                continue
            gross += abs(D(p['notional_account'])) * rate
    rows = [dict(r) for r in db.execute(
        'SELECT account_id, instrument_id, side, sum(quantity - filled_qty) AS rem, max(COALESCE(limit_price, stop_price)) AS level FROM oms_orders '
        'WHERE mode=%s AND state = ANY(%s) AND id IS DISTINCT FROM %s GROUP BY account_id, instrument_id, side',
        (mode, list(WORKING_STATES), order.get('id'))).fetchall()]
    rows.append({'account_id': order['account_id'], 'instrument_id': order['instrument_id'], 'side': order['side'], 'rem': qty,
                 'level': order.get('limit_price') or order.get('stop_price')})
    work: dict[tuple, dict] = {}
    for r in rows:
        w = work.setdefault((str(r['account_id']), str(r['instrument_id'])), {'BUY': ZERO, 'SELL': ZERO, 'level': None})
        w[r['side']] += D(r['rem'])
        w['level'] = w['level'] or r['level']
    buys = sells = ZERO
    unit_order = None
    for (aid, iid), w in work.items():
        ins = instrument(db, iid)
        q = live_quote(db, aid, iid)
        px = q['mid'] if q else (D(w['level']) if w['level'] is not None else None)
        rate = fx_rate(db, ins.get('quote_currency'), ccy)
        if px is None or rate is None:
            problems.append(f"FX_RATE_MISSING: a working order in {ins.get('symbol')} cannot be valued in {ccy}" if rate is None
                            else f"VALUATION_INCOMPLETE: a working order in {ins.get('symbol')} has no price")
            continue
        unit = px * (D(ins.get('contract_size')) or Decimal(1)) * rate
        cur = held.get((aid, iid), ZERO)
        grow = max(abs(cur + w['BUY']), abs(cur - w['SELL'])) - abs(cur)
        if grow > 0:
            gross += grow * unit
        if iid == iid_order:
            buys += w['BUY']; sells += w['SELL']; unit_order = unit
    net_after = max(abs(net_qty + buys), abs(net_qty - sells)) * unit_order if unit_order is not None else ZERO
    return {'currency': ccy, 'accounts': len(accounts), 'gross_after': gross.quantize(Decimal('0.01')),
            'net_after': net_after.quantize(Decimal('0.01')), 'problems': problems}


def margin(db, account_id, extra: tuple | None = None, mode: str | None = None) -> dict:
    """Margin in use (account currency) from position values and the account's leverage (1 when not known, i.e. fully
    paid); with extra=(instrument_id, signed qty, price) also after an order. The broker's own figure, when a recent
    snapshot exists, is reported beside it."""
    acc = db.execute('SELECT leverage, base_currency FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone()
    lev = Decimal(acc['leverage']) if acc and acc['leverage'] else Decimal(1)
    # 1.29.0 (RI-09): with Risk settings › india_span.gate on, Indian F&O positions are margined SPAN-style (portfolio
    # scenarios + exposure margin) instead of notional / leverage. Everything else keeps notional / leverage.
    from ..riskintel import settings as _ris, span as _span
    use_span = bool((_ris.get(db).get('india_span') or {}).get('gate'))
    used = ZERO
    net: dict = {}
    for p in portfolio.positions(db, account_id, mode=mode):
        net[str(p['instrument_id'])] = net.get(str(p['instrument_id']), ZERO) + D(p['quantity'])
        if p['notional_account'] is None or (use_span and _span.is_fno(instrument(db, p['instrument_id']))):
            continue
        used += p['notional_account'] / lev
    after = used
    extra_fno = False
    if extra:
        iid, signed, price = extra
        ins = instrument(db, iid)
        extra_fno = use_span and _span.is_fno(ins)
        if not extra_fno:
            rate = fx_rate(db, ins.get('quote_currency'), acc['base_currency'] if acc else 'USD') or Decimal(1)
            contract = D(ins.get('contract_size')) or Decimal(1)
            cur = net.get(str(iid), ZERO)
            grow = abs(cur + signed) - abs(cur)  # only the growing part of the position needs more margin
            after = used + grow * D(price) * contract * rate / lev
    span_now = span_after = None
    if use_span:
        rate = fx_rate(db, 'INR', acc['base_currency'] if acc else 'INR')
        s0 = _span.compute(db, account_id, mode)
        s1 = _span.compute(db, account_id, mode, [(extra[0], extra[1])]) if extra_fno else s0
        if s0['underlyings'] or s1['underlyings']:
            if rate is None or not s1['complete']:
                span_after = None
                after = None
            else:
                span_now, span_after = s0['total_exact'] * rate, s1['total_exact'] * rate
                used += span_now
                after = after + span_after
    broker = portfolio.broker_money(db, account_id)
    return {'leverage': lev, 'used': used.quantize(Decimal('0.01')),
            'used_after': max(after, ZERO).quantize(Decimal('0.01')) if after is not None else None,
            'used_after_exact': max(after, ZERO) if after is not None else None,
            'span': {'now': str(span_now.quantize(Decimal('0.01'))) if span_now is not None else None,
                     'after': str(span_after.quantize(Decimal('0.01'))) if span_after is not None else None} if use_span else None,
            'broker_margin': broker.get('margin') if broker else None, 'broker_free': broker.get('margin_free') if broker else None}


def auto_stop(db, now: datetime) -> list[dict]:
    """Stop new orders when a daily loss or drawdown limit is breached, book by book (once; released by a person):
    a BROKER book breach engages the account's kill switch; a PAPER book breach engages a kill switch on each of the
    account's paper deployments, so a paper loss never stops real trading."""
    engaged_now = []
    for r in db.execute("SELECT * FROM risk_limits WHERE enabled AND kind IN ('MAX_DAILY_LOSS','MAX_DRAWDOWN_PCT') AND scope IN ('ACCOUNT','FIRM')").fetchall():
        accounts = [r['target_id']] if r['scope'] == 'ACCOUNT' else [x['account_id'] for x in db.execute('SELECT DISTINCT account_id FROM pf_positions').fetchall()]
        for aid in accounts:
            for mode in [x['mode'] for x in db.execute('SELECT DISTINCT mode FROM pf_positions WHERE account_id=%s', (str(aid),)).fetchall()]:
                if any(k['scope'] == 'ACCOUNT' for k in engaged(db, {'ACCOUNT': str(aid)})):
                    break
                if r['kind'] == 'MAX_DAILY_LOSS':
                    value = -portfolio.day_pnl(db, aid, day_start=portfolio.trading_day_start(db, now), mode=mode)
                else:
                    value = portfolio.equity(db, aid, mode)['drawdown_pct']
                if value <= D(r['value']):
                    continue
                code = db.execute('SELECT code FROM cfg_accounts WHERE id=%s', (str(aid),)).fetchone()['code']
                text = (f"{code} ({mode.lower()} book): loss today {value:.2f} above the limit {D(r['value']).normalize()}" if r['kind'] == 'MAX_DAILY_LOSS'
                        else f"{code} ({mode.lower()} book): drawdown {value}% above the limit {D(r['value']).normalize()}%")
                if mode == 'BROKER':
                    engaged_now.append(engage('risk-engine', KillIn(scope='ACCOUNT', target_id=aid, reason=text), automatic=True, db=db))
                    continue
                for d in db.execute("SELECT id FROM cfg_deployments WHERE account_id=%s AND mode='PAPER'", (str(aid),)).fetchall():
                    if not engaged(db, {'DEPLOYMENT': str(d['id'])}):
                        engaged_now.append(engage('risk-engine', KillIn(scope='DEPLOYMENT', target_id=d['id'], reason=text), automatic=True, db=db))
    engaged_now += _auto_stop_runs(db)
    return engaged_now


def _auto_stop_runs(db) -> list[dict]:
    """Daily-loss limits set on a strategy or a run stop only the runs that made the loss: a kill switch on each of
    them (per account), released by a person. Other strategies and accounts keep trading."""
    from . import governance
    out = []
    for r in db.execute("SELECT * FROM risk_limits WHERE enabled AND kind='MAX_DAILY_LOSS' AND scope IN ('STRATEGY','DEPLOYMENT')").fetchall():
        col = 'strategy_id' if r['scope'] == 'STRATEGY' else 'id'
        groups: dict[str, list] = {}
        for d in db.execute(f'SELECT id, account_id FROM cfg_deployments WHERE {col}=%s', (str(r['target_id']),)).fetchall():
            groups.setdefault(str(d['account_id']), []).append(str(d['id']))
        for aid, ids in groups.items():
            if all(engaged(db, {'DEPLOYMENT': i}) for i in ids):
                continue
            loss = governance.run_day_loss(db, ids, aid)
            if loss <= D(r['value']):
                continue
            code = db.execute('SELECT code FROM cfg_accounts WHERE id=%s', (aid,)).fetchone()['code']
            text = f"{r['scope'].lower()} loss today {loss:.2f} on {code} above the limit {D(r['value']).normalize()}"
            for i in ids:
                if not engaged(db, {'DEPLOYMENT': i}):
                    out.append(engage('risk-engine', KillIn(scope='DEPLOYMENT', target_id=UUID(i), reason=text[:500]), automatic=True, db=db))
    return out


def decisions(db, limit: int = 200, approved: bool | None = None, *,
              account_id: UUID | None = None, order_id: UUID | None = None) -> list[dict]:
    filters, args = [], []
    for column, value in (('approved', approved), ('account_id', account_id), ('order_id', order_id)):
        if value is not None:
            filters.append(f'r.{column}=%s')
            args.append(value)
    where = ' WHERE ' + ' AND '.join(filters) if filters else ''
    rows = db.execute("""SELECT r.*, a.code AS account_code, i.symbol, s.code AS strategy_code, o.mode AS order_mode
                         FROM risk_decisions r
                         JOIN cfg_accounts a ON a.id=r.account_id JOIN cfg_instruments i ON i.id=r.instrument_id
                         LEFT JOIN cfg_deployments d ON d.id=r.deployment_id LEFT JOIN cfg_strategies s ON s.id=d.strategy_id
                         LEFT JOIN oms_orders o ON o.id=r.order_id"""
                      + where + ' ORDER BY r.at DESC, r.id DESC LIMIT %s', [*args, limit]).fetchall()
    return [store.clean(r) for r in rows]


def utc(ts: datetime | None = None) -> datetime:
    return ts or datetime.now(timezone.utc)
