"""Platform gate (1.33.0, DEC-182): platform-wide screens stay with the platform.

Why it exists: infrastructure, the database console, market-data feeds, bridges, firm policies and the shared catalogue
(instruments, providers) serve every organisation. Members of the home organisation and platform roles keep them;
administrators of other organisations do not reach them through their own admin role.
Purpose: platform_gate(all_methods) — a router dependency; reads the request's organisation (middleware) and, for a
signed-in person outside the home organisation, requires a platform role. Calls without a session cookie (terminal
pushes, bridge enrolment, automation keys) are left to their own authentication.
1.40.0 (DEC-192): PLATFORM_ONLY lists the installation-wide actions (platform mode, server update, the order-sending master
switch, the bridge tunnel, shared market-intelligence and trading reference settings, shared policies, backups and jobs).
session_user refuses them for anyone outside the home organisation without a platform role, whatever their roles in
their own organisation (an owner's role implies the classic Administrator role inside it, which those screens used to
accept). is_platform(principal) is the same test for handlers that shape what they show.
Must never: block the home organisation (unchanged behaviour) or a platform role; read anything but the session.
Dependencies: access.context, config_store. Consumers: api (router dependencies), config_api, controls_api.
Architectural position: access layer.
"""
from __future__ import annotations

import hashlib

from fastapi import HTTPException, Request

from .. import config_store as store
from .context import HOME, current


def platform_ok(request: Request) -> bool:
    tid = current()
    if tid is None or tid == HOME:
        return True
    from ..operator_auth import COOKIE
    token = request.cookies.get(COOKIE, '')
    with store.transaction('read') as db:
        row = db.execute('SELECT u.platform_roles FROM cfg_sessions s JOIN cfg_users u ON u.id=s.user_id WHERE s.token_hash=%s',
                         (hashlib.sha256(token.encode()).digest(),)).fetchone()
    return bool(row and row['platform_roles'])


def platform_gate(all_methods: bool):
    def dependency(request: Request) -> None:
        if not all_methods and request.method in ('GET', 'HEAD', 'OPTIONS'):
            return
        if not platform_ok(request):
            raise HTTPException(403, 'This is a platform-wide screen: it belongs to the platform team. Your organisation is administered under Access.')
    return dependency


import re as _re

R, W = frozenset({'GET', 'HEAD'}), frozenset({'POST', 'PUT', 'DELETE', 'PATCH'})
ANY = R | W
# (methods, route template pattern). Keep in step with tests/test_platform_lockdown.py, which signs in as a customer owner
# and calls every route matching these.
PLATFORM_ONLY: list[tuple[frozenset[str], str]] = [
    (W, r'^/api/config/platform-mode'),
    (ANY, r'^/api/config/update'),
    (W, r'^/api/config/execution-controls/'),
    (ANY, r'^/api/config/bridge-nodes/tunnel|^/api/config/bridge-nodes/\{node_id\}/tunnel-keys'),
    (W, r'^/api/intel/(settings|refresh|history|indicators|events)'),
    (W, r'^/api/trading/(settings|fx-rates|reference/|setup/policy|governance/)'),
    (W, r'^/api/trading/risk/(settings|span/params)$'),
    (W, r'^/api/strategy-intel/settings$'),
    (R, r'^/api/md/(backups|jobs)'),
    (W, r'^/api/oc/events'),
    (W, r'^/api/oc/participants'),
    (ANY, r'^/api/notifications/platform/'),   # 1.43.0: providers, sign-in floor, delivery log, emergency   # 1.42.0: NSE participant OI sets the gamma sign for every organisation   # the market-event calendar every organisation reads
    (W, r'^/api/cockpit/(settings|truth/cells/|tick)'),   # 1.39.0's shared Signal Truth settings, cell status and the loop for everyone
]
_COMPILED = [(m, _re.compile(p)) for m, p in PLATFORM_ONLY]


def platform_only(method: str, path: str) -> bool:
    return any(method in m and rx.search(path) for m, rx in _COMPILED)


def is_platform(principal) -> bool:
    return bool(getattr(principal, 'platform_roles', None)) or getattr(principal, 'tenant_id', None) in (None, HOME) \
        or str(getattr(principal, 'tenant_id', '')) == str(HOME)
