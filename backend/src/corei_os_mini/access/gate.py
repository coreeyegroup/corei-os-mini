"""Platform gate (1.33.0, DEC-182): platform-wide screens stay with the platform.

Why it exists: infrastructure, the database console, market-data feeds, bridges, firm policies and the shared catalogue
(instruments, providers) serve every organisation. Members of the home organisation and platform roles keep them;
administrators of other organisations do not reach them through their own admin role.
Purpose: platform_gate(all_methods) — a router dependency; reads the request's organisation (middleware) and, for a
signed-in person outside the home organisation, requires a platform role. Calls without a session cookie (terminal
pushes, bridge enrolment, automation keys) are left to their own authentication.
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
