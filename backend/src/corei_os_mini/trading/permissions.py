"""What the broker itself says about trading on an account (S-1.6, release 1.8.0).

Why it exists: an account's trading permission in COREI's own settings is what the owner intends; whether the broker
lets the account trade today — and on which exchange segments — is a fact only the broker knows. A LIVE order sent
on an account the broker has switched off, or on a segment not enabled, fails at the exchange; worse, the operator
learns it only then. This module keeps the broker's latest statement per account and lets the pre-trade check
refuse LIVE orders when that statement is missing, too old, negative, or does not include the order's segment.
Purpose: record (MT5 book reads carry TradeAllowed; the Upstox login response carries is_active, exchanges and
products), and judge one order against the record.
Must never: invent permission (no record = unknown, refused for LIVE), call a broker itself, or store a token.
Dependencies: PostgreSQL table cfg_account_permissions; tr_settings.permission_max_age_hours.
Consumers: trading.posttrade (MT5 book reads), broker_login (Upstox login), trading.risk (LIVE pre-trade check).
Architectural position: trading domain, between the broker adapters' reads and risk.
"""
from __future__ import annotations

import json

# Upstox instrument-key prefixes → the exchange segment names its login lists under `exchanges`.
SEGMENTS = {'NSE_EQ': 'NSE', 'NSE_FO': 'NFO', 'NSE_INDEX': 'NSE', 'BSE_EQ': 'BSE', 'BSE_FO': 'BFO', 'BSE_INDEX': 'BSE',
            'MCX_FO': 'MCX', 'NCD_FO': 'CDS', 'BCD_FO': 'BCD'}


def segment_of(order: dict) -> str | None:
    """The broker's segment name for an order ('NSE_FO|35003' → 'NFO'); None when the symbol names no segment."""
    sym = str(order.get('broker_symbol') or '')
    return SEGMENTS.get(sym.split('|', 1)[0]) if '|' in sym else None


def record(db, account_id, trading_allowed: bool, segments: list[str] | None, source: str, detail: dict) -> None:
    db.execute('''INSERT INTO cfg_account_permissions(account_id, trading_allowed, segments, source, detail, checked_at)
                  VALUES (%s,%s,%s,%s,%s,now())
                  ON CONFLICT (account_id) DO UPDATE SET trading_allowed=EXCLUDED.trading_allowed, segments=EXCLUDED.segments,
                  source=EXCLUDED.source, detail=EXCLUDED.detail, checked_at=EXCLUDED.checked_at''',
               (str(account_id), trading_allowed, segments, source, json.dumps(detail, default=str)))


def from_mt5_account(db, account_id, account: dict | None) -> None:
    """MT5 account facts from a book read: TradeAllowed (the terminal's account-level switch). Absent → nothing kept."""
    if isinstance(account, dict) and isinstance(account.get('TradeAllowed'), bool):
        record(db, account_id, account['TradeAllowed'], None, 'MT5_BOOK_READ', {'TradeAllowed': account['TradeAllowed']})


def from_upstox_login(db, account_id, token: dict) -> None:
    """Upstox login response: is_active, exchanges (segments enabled for the client), products."""
    if 'is_active' not in token and 'exchanges' not in token:
        return
    segments = [str(x).upper() for x in token.get('exchanges') or []] or None
    record(db, account_id, bool(token.get('is_active', True)), segments, 'UPSTOX_LOGIN',
           {'is_active': token.get('is_active'), 'exchanges': token.get('exchanges'), 'products': token.get('products')})


def problem(db, account_id, order: dict) -> str | None:
    """Why the broker's record does not cover this LIVE order, or None."""
    hours = (db.execute('SELECT permission_max_age_hours FROM tr_settings WHERE id').fetchone() or {}).get('permission_max_age_hours') or 24
    row = db.execute("SELECT *, checked_at < now() - make_interval(hours => %s) AS stale FROM cfg_account_permissions WHERE account_id=%s",
                     (int(hours), str(account_id))).fetchone()
    if not row:
        return ('BROKER_PERMISSION_UNKNOWN: the broker has not yet confirmed this account may trade (read the broker book, '
                'or log in to the broker today)')
    if row['stale']:
        return (f"BROKER_PERMISSION_STALE: the broker's confirmation is older than {int(hours)} hours "
                f"({row['source'].replace('_', ' ').lower()}, {row['checked_at']:%Y-%m-%d %H:%M} UTC): read the broker book or log in again")
    if not row['trading_allowed']:
        return f"BROKER_PERMISSION_NOT_TRADING: the broker reports trading is off for this account ({row['source'].replace('_', ' ').lower()})"
    seg = segment_of(order)
    if seg and row['segments'] is not None and seg not in row['segments']:
        return f"BROKER_PERMISSION_SEGMENT: segment {seg} is not enabled for this account at the broker (enabled: {', '.join(row['segments'])})"
    return None
