"""The decision function (1.33.0, DEC-182): may this person do this action on this object now?

Why it exists: every screen, API call and job should get the same, explainable answer. Five layers in a fixed order,
first deny wins: platform ceiling → membership (+ two-factor for sensitive actions) → grant → scope → policy.
Purpose: decide(db, user, tenant_id, permission, account_id=None) → {allowed, needs, reason, layers[]}.
Must never: answer allow for an unknown permission; let a platform ceiling be loosened by an organisation; skip the
order risk checks (they still run after this, in the order engine).
Dependencies: access.service, access.catalogue. Consumers: access_api (/decide), access-aware endpoints.
Architectural position: access layer.
"""
from __future__ import annotations

from . import catalogue as cat
from . import service as svc

SENSITIVE = frozenset({'trading.live', 'risk.limit.loosen', 'risk.live.approve', 'org.grants.approve', 'org.roles.manage', 'account.credentials.rotate',
                       'org.consents.decide'})
SECOND_PERSON = frozenset({'risk.limit.loosen', 'strategy.run.activate', 'org.grants.approve'})
WRITES_WHEN_SUSPENDED = frozenset({'org.view', 'account.view', 'portfolio.view', 'audit.view', 'audit.export', 'org.export'})


def decide(db, user: dict, tenant_id, permission: str, account_id=None) -> dict:
    layers: list[dict] = []

    def stop(layer: str, reason: str) -> dict:
        layers.append({'layer': layer, 'ok': False, 'reason': reason})
        return {'allowed': False, 'needs': None, 'reason': reason, 'layers': layers}

    if permission not in cat.PERMISSIONS:
        return stop('catalogue', f'Unknown permission {permission}.')
    r = svc.resolve(db, user, tenant_id)
    t = r['tenant']
    if not t:
        return stop('ceiling', 'Organisation not found.')
    ceil = svc._setting(db, 'ceilings', {}) or {}
    if permission == 'trading.live' and not (ceil.get('live_trading') or {}).get(t['kind'], True):
        return stop('ceiling', f"The platform does not allow live trading for {t['kind'].lower()} organisations.")
    if (t.get('features') or {}).get(permission) is False:
        return stop('ceiling', f'{permission} is switched off for this organisation (Platform › Organisations › features).')
    layers.append({'layer': 'ceiling', 'ok': True})
    if not (r['member'] or r['via_platform'] or permission in cat.PLATFORM_PERMS):
        return stop('membership', 'Not a member of this organisation.')
    if permission in SENSITIVE and not user.get('mfa_enabled_at') and svc.tenant_settings(t).get('mfa_required'):
        return stop('membership', 'This action needs two-factor sign-in (account menu › Two-factor sign-in).')
    layers.append({'layer': 'membership', 'ok': True, 'via_platform': r['via_platform']})
    if permission not in r['permissions']:
        return stop('grant', f'No role you hold here includes {permission}.')
    layers.append({'layer': 'grant', 'ok': True})
    if account_id is not None and not r['platform_roles'] and not (str(tenant_id) == str(svc.HOME) and user.get('roles')):
        cover = svc.scope_accounts(db, tenant_id, r['grants'], permission)
        if cover is not None and str(account_id) not in cover:
            return stop('scope', 'Your grant does not cover this account.')
    layers.append({'layer': 'scope', 'ok': True})
    if t['status'] != 'ACTIVE' and permission not in WRITES_WHEN_SUSPENDED and not r['platform_roles']:
        return stop('policy', f"The organisation is {t['status'].lower()}.")
    needs = 'a second person' if permission in SECOND_PERSON else None
    layers.append({'layer': 'policy', 'ok': True, 'needs': needs})
    return {'allowed': True, 'needs': needs, 'reason': 'allowed' + (f' (then {needs} confirms)' if needs else ''), 'layers': layers}
