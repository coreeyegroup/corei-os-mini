"""Notifications and sign-in security API (1.43.0, DEC-204).

Why it exists: each person connects their own Telegram and e-mail and chooses what reaches them; owners approve a
lost-authenticator recovery; the developer sets the providers, the sign-in floor and watches delivery and sign-ins.
Purpose: /api/notifications — me (contacts, choices, catalogue), Telegram connect link, e-mail add and verify, remove a
contact, test, choices, inbox and read marks; recovery requests for an owner (their organisation) or the platform (all);
platform: providers, test sends, the delivery log across organisations, the sign-in policy and the sign-in monitor.
Must never: return a provider secret, a code or another person's contacts; let a customer change the platform's
providers or floor (platform paths are in the platform gate's list and checked here as well).
Dependencies: notify, authcodes, access_api (Ctx). Consumers: the UI (My account › Notifications, Access › Team,
Platform › Notifications and Sign-in security, the bell).
Architectural position: API layer.
"""
from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import authcodes, config_store as store, notify
from .access_api import Ctx, ctx
from .access import gate

router = APIRouter(prefix='/api/notifications', tags=['notifications'])


def _nc(r: Response) -> None:
    r.headers['Cache-Control'] = 'no-store'


def _platform(c: Ctx) -> None:
    if not gate.is_platform(c.p):
        raise HTTPException(403, 'This belongs to the platform team.')


def _owner_or_platform(c: Ctx) -> str | None:
    """None = the platform (every organisation); else the organisation the owner manages."""
    if gate.is_platform(c.p):
        return None
    c.need('org.members.manage')
    return str(c.tenant_id)


class _In(BaseModel):
    model_config = ConfigDict(extra='forbid')


class EmailIn(_In):
    address: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,}$')]


class CodeIn(_In):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=12)]


class PrefsIn(_In):
    categories: dict[str, dict[str, bool]] = Field(default_factory=dict)
    accounts: list[str] | None = None
    quiet: dict | None = None
    min_severity: Literal['INFO', 'WARNING', 'CRITICAL'] = 'INFO'


class ReadIn(_In):
    ids: list[int] | None = None


class DecideIn(_In):
    approve: bool
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class ProviderIn(_In):
    settings: dict = Field(default_factory=dict)
    secret: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None


class PolicyIn(_In):
    patch: dict


class TestSendIn(_In):
    kind: Literal['TELEGRAM', 'EMAIL']
    to: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)]


# ---------- the person ----------

@router.get('/me')
def me(response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    with store.transaction('read') as db:
        prov = notify.providers_public(db)
        return {'contacts': notify.contacts(db, c.user['id']), 'prefs': notify.prefs(db, c.user['id']), 'catalogue': notify.catalogue(),
                'telegram_ready': prov['TELEGRAM']['ready'], 'email_ready': prov['EMAIL']['ready'], 'bot': prov['TELEGRAM'].get('username')}


@router.post('/me/telegram/link')
def telegram_link(response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    try:
        return notify.telegram_link(c.actor, c.user['id'])
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from None


@router.post('/me/email')
def add_email(payload: EmailIn, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    return notify.add_email(c.actor, c.user['id'], payload.address)


@router.post('/me/email/verify')
def verify_email(payload: CodeIn, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    return notify.verify_email(c.actor, c.user['id'], payload.code)


@router.delete('/me/contacts/{contact_id}')
def remove_contact(contact_id: UUID, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    notify.remove_contact(c.actor, c.user['id'], contact_id)
    return {'removed': True}


@router.put('/me/prefs')
def save_prefs(payload: PrefsIn, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    return notify.save_prefs(c.actor, c.user['id'], payload.model_dump())


@router.post('/me/test')
def test_me(response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    return {'queued': notify.test_person(c.actor, c.user['id'])}


@router.get('/inbox')
def inbox(response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    with store.transaction('read') as db:
        return notify.inbox(db, c.user['id'])


@router.post('/inbox/read')
def inbox_read(payload: ReadIn, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    with store.transaction() as db:
        return {'marked': notify.mark_read(db, c.user['id'], payload.ids)}


# ---------- recovery requests (owner: their organisation; platform: all) ----------

@router.get('/recovery')
def recovery_list(response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    scope = _owner_or_platform(c)
    with store.transaction('read') as db:
        return {'items': authcodes.recovery_list(db, scope)}


@router.post('/recovery/{request_id}')
def recovery_decide(request_id: UUID, payload: DecideIn, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    return authcodes.recovery_decide(c.actor, request_id, payload.approve, payload.reason, _owner_or_platform(c))


# ---------- platform ----------

@router.get('/platform/providers')
def providers(response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    _platform(c)
    with store.transaction('read') as db:
        return notify.providers_public(db)


@router.put('/platform/providers/{kind}')
def save_provider(kind: Literal['TELEGRAM', 'EMAIL'], payload: ProviderIn, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    _platform(c)
    return notify.save_provider(c.actor, kind, payload.settings, payload.secret)


@router.post('/platform/test')
def platform_test(payload: TestSendIn, response: Response, c: Ctx = Depends(ctx)):
    """Send one test message now (not queued) to an address or Telegram chat id, to prove the provider works."""
    if payload.kind == 'EMAIL' and ('@' not in payload.to or ' ' in payload.to):
        raise HTTPException(422, 'Not sent: enter one e-mail address, for example name@example.com.')
    _nc(response)
    _platform(c)
    try:
        if payload.kind == 'EMAIL':
            notify.send_email(payload.to, 'Test from COREI', f'Test sent by {c.actor}. The e-mail service works.')
        else:
            notify.send_telegram(payload.to, f'Test sent by {c.actor}. The COREI bot works.')
    except Exception as e:  # noqa: BLE001
        # 1.43.2: 422, not 502. Cloudflare replaces every 502 from the origin with its own "Bad gateway" page, so the
        # reason (wrong password, refused sender, unknown chat) never reached the screen.
        raise HTTPException(422, f'Not sent: {e}') from None
    with store.transaction() as db:
        store.audit(db, c.actor, 'NOTIFICATION_PROVIDER_TEST', 'notification provider', payload.kind, None, None)
    return {'sent': True}


@router.get('/platform/log')
def delivery_log(response: Response, user: str | None = None, status: Literal['PENDING', 'SENT', 'FAILED', 'SUPPRESSED'] | None = None,
                 c: Ctx = Depends(ctx)):
    _nc(response)
    _platform(c)
    with store.transaction('read') as db:
        return {'items': notify.log_rows(db, user=user, status=status)}


@router.get('/platform/signin')
def signin(response: Response, hours: int = 72, c: Ctx = Depends(ctx)):
    _nc(response)
    _platform(c)
    with store.transaction('read') as db:
        return {'policy': authcodes.policy(db), 'monitor': authcodes.monitor(db, max(1, min(hours, 720)))}


@router.put('/platform/signin')
def save_signin(payload: PolicyIn, response: Response, c: Ctx = Depends(ctx)):
    _nc(response)
    _platform(c)
    out = authcodes.save_policy(c.actor, payload.patch)
    from .access import security
    security._FLOOR['mode'] = None   # the new floor applies at once in this process
    return out


@router.post('/platform/end-sessions')
def end_all_sessions(payload: DecideIn, response: Response, c: Ctx = Depends(ctx)):
    """Emergency: end every session except the caller's (approve=true required; the reason is audited)."""
    _nc(response)
    _platform(c)
    if not payload.approve:
        raise HTTPException(422, 'Confirm with approve=true.')
    with store.transaction() as db:
        n = db.execute('DELETE FROM cfg_sessions WHERE user_id <> %s', (str(c.user['id']),)).rowcount
        store.audit(db, c.actor, 'END_ALL_SESSIONS', 'platform', 'sessions', None, {'ended': n}, payload.reason)
    return {'ended': n}
