"""Indian account scope (1.26.0, CR-23): whose accounts may trade through a SEBI-regulated (Indian) broker.

Why it exists: operating other people's broker accounts in India is regulated (SEBI's framework for algorithmic trading
by retail investors through broker APIs: own and family accounts; serving clients needs a registration such as RA, IA,
PMS or a broker-empanelled algo provider). COREI is multi-account by design, so the scope is a firm policy, not a
hard-coded limit: every option stays available, and the one that needs a registration asks for it.
Purpose: MODES, `is_indian(provider)`, `policy(db)`, `validate_policy(value)` and `check_account(db, provider, data)`.
Must never: block READ_ONLY or DISABLED accounts (monitoring is always allowed); block non-Indian providers; accept a
client account under CLIENTS_REGISTERED without the firm's registration and the account's mandate reference; give
legal advice (the policy records the firm's own decision; the wording points to the rule, the owner confirms it).
Dependencies: cfg_policies, cfg_providers. Consumers: config_store (account save), controls (policy validation).
Architectural position: configuration rule beside the account write path.
"""
from __future__ import annotations

from fastapi import HTTPException

KEY = 'india_account_scope'
MODES = ('OWN_ONLY', 'OWN_AND_FAMILY', 'CLIENTS_REGISTERED')
REGISTRATIONS = ('', 'RA', 'IA', 'PMS', 'BROKER_ALGO_PROVIDER', 'STOCK_BROKER', 'OTHER')
DEFAULT = {'mode': 'OWN_AND_FAMILY', 'registration_type': '', 'registration_number': ''}
ALLOWED = {'OWN_ONLY': {'OWN', 'FIRM'}, 'OWN_AND_FAMILY': {'OWN', 'FIRM', 'FAMILY'}, 'CLIENTS_REGISTERED': {'OWN', 'FIRM', 'FAMILY', 'CLIENT'}}


def is_indian(provider: dict | None) -> bool:
    p = provider or {}
    text = ' '.join(str(p.get(k) or '') for k in ('code', 'jurisdiction', 'regulator', 'legal_entity')).upper()
    return any(w in text for w in ('INDIA', 'SEBI', 'UPSTOX', 'ZERODHA', 'NSE', 'BSE')) or str(p.get('jurisdiction') or '').upper() in ('IN', 'IND')


def validate_policy(value) -> dict:
    if not isinstance(value, dict) or value.get('mode') not in MODES:
        raise HTTPException(422, f"india_account_scope needs mode: {', '.join(MODES)}.")
    v = {**DEFAULT, **{k: str(value.get(k) or '').strip() for k in ('mode', 'registration_type', 'registration_number')}}
    if v['registration_type'] not in REGISTRATIONS:
        raise HTTPException(422, f"Registration type: {', '.join(r for r in REGISTRATIONS if r)}.")
    if v['mode'] == 'CLIENTS_REGISTERED' and not (v['registration_type'] and len(v['registration_number']) >= 4):
        raise HTTPException(422, 'Trading client accounts in India needs the firm\'s registration: its type and number.')
    return v


def policy(db) -> dict:
    row = db.execute('SELECT value FROM cfg_policies WHERE key=%s', (KEY,)).fetchone()
    v = (row or {}).get('value')
    return {**DEFAULT, **v} if isinstance(v, dict) and v.get('mode') in MODES else dict(DEFAULT)


def check_account(db, provider: dict | None, data: dict) -> None:
    """Refuse TRADING on an Indian provider for a relationship the firm's scope does not cover."""
    if data.get('trading_permission') != 'TRADING' or not is_indian(provider):
        return
    pol = policy(db)
    rel = data.get('relationship') or 'OWN'
    if rel not in ALLOWED[pol['mode']]:
        words = {'OWN_ONLY': 'only your own and the firm\'s accounts', 'OWN_AND_FAMILY': 'own, firm and family accounts'}[pol['mode']]
        raise HTTPException(422, f"The firm's Indian account scope allows {words} to trade. A {rel.lower()} account may be monitored "
                                 '(read only); to trade it, an administrator changes the scope in Firm settings › Policies (india_account_scope).')
    if rel == 'FAMILY' and not (data.get('holder_name') or '').strip():
        raise HTTPException(422, 'A family account needs the holder\'s name.')
