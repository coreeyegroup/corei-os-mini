"""The manual: the platform's documentation, shown to each person for their own role (1.44.0, DEC-208).

Why it exists: the owner asked for a detailed manual for every item of the left bar — architecture, structure, features,
options, controls, settings, configuration, flows, workflows — that is the source of truth from basic to advanced, that
each operator sees only for what belongs to them, and that never falls behind the platform.
Purpose:
  - read docs/manual/**/*.md (a header between --- lines: id, title, group, view, audience, permissions, order, code);
  - show a person only the pages and the parts of pages that belong to them, decided here on the server:
      audience   everyone | platform | firm | individual (a list; any of them)
      permissions  any of these permissions (the same codes as the screens and the API)
      blocks     ":::platform", ":::firm", ":::individual", ":::perm a.b|c.d" … ":::" are kept or removed per person
    A developer (platform role) sees everything.
  - the documentation's own health (STATUS.json from scripts/docs_status.py: current / review pending), and reports
    from readers ("Report wrong or missing", table doc_feedback) for the developer.
Responsibilities: the /api/manual routes; the "Documentation" checks of Infrastructure › Health.
Must never: serve a page or a block to someone outside its audience or permissions; serve files outside docs/manual;
write to the documentation files; hold or show secrets.
Dependencies: config_store, operator_auth. Consumers: the Manual screen, the 📖 button, infra.health.
Position: platform help; read-only over the repository's docs/manual folder.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import config_store as store
from .operator_auth import Principal, session_user

router = APIRouter(prefix='/api/manual', tags=['manual'])

AUDIENCES = ('everyone', 'platform', 'firm', 'individual')
_BLOCK = re.compile(r'^:::\s*(platform|firm|individual|perm\s+[\w.|]+)\s*$')
_lock = threading.Lock()
_cache: dict = {'key': None, 'pages': {}}


def root() -> Path:
    env = os.getenv('COREI_MANUAL_DIR')
    return Path(env) if env else Path(__file__).resolve().parents[3] / 'docs' / 'manual'


def _parse(path: Path) -> dict | None:
    text = path.read_text(encoding='utf-8')
    if not text.startswith('---\n') or '\n---' not in text[4:]:
        return None
    end = text.find('\n---', 4)
    head: dict = {}
    for line in text[4:end].splitlines():
        if ':' not in line:
            continue
        k, v = (x.strip() for x in line.split(':', 1))
        head[k] = [x.strip() for x in v[1:-1].split(',') if x.strip()] if v.startswith('[') and v.endswith(']') else v
    if not head.get('id'):
        return None
    aud = head.get('audience') or 'everyone'
    head['audience'] = [a for a in (aud if isinstance(aud, list) else [aud]) if a in AUDIENCES] or ['everyone']
    perms = head.get('permissions') or []
    head['permissions'] = perms if isinstance(perms, list) else [perms]
    head['order'] = int(head['order']) if str(head.get('order', '')).isdigit() else 100
    body = text[end + 4:].lstrip('\n')
    head['body'] = body
    head['anchors'] = re.findall(r'^#{2,4} .*?\{#([\w-]+)\}\s*$', body, re.M)
    head['file'] = str(path.relative_to(root()))
    return head


def pages() -> dict[str, dict]:
    """Every page, re-read when a file changes (cheap: one stat per file)."""
    base = root()
    files = sorted(base.rglob('*.md')) if base.exists() else []
    key = tuple((str(p), p.stat().st_mtime_ns) for p in files)
    with _lock:
        if key != _cache['key']:
            out = {}
            for p in files:
                page = _parse(p)
                if page:
                    out[page['id']] = page
            _cache.update(key=key, pages=out)
        return _cache['pages']


def status_file() -> dict:
    try:
        return json.loads((root() / 'STATUS.json').read_text())
    except (OSError, ValueError):
        return {'version': '', 'pages': {}}


# ---------- who sees what ----------
def _kind(user: Principal) -> str:
    if not user.tenant_id:
        return 'FIRM'
    with store.transaction('read') as db:
        row = db.execute('SELECT kind FROM org_tenants WHERE id=%s', (user.tenant_id,)).fetchone()
    return (row or {}).get('kind') or 'FIRM'


class Reader:
    """What one person may read: platform (everything), their organisation kind, their permissions."""

    def __init__(self, user: Principal, kind: str | None = None):
        self.user = user
        self.platform = bool(user.platform_roles)
        self.kind = 'INDIVIDUAL' if (kind or _kind(user)) == 'INDIVIDUAL' else 'FIRM'
        self.perms = set(user.permissions) | set(user.fine_permissions)

    def audience(self, aud: str) -> bool:
        return self.platform or aud == 'everyone' or (aud == 'firm' and self.kind == 'FIRM') or (aud == 'individual' and self.kind == 'INDIVIDUAL')

    def may(self, perms: list[str]) -> bool:
        return self.platform or not perms or any(p in self.perms for alt in perms for p in alt.split('|'))

    def sees(self, page: dict) -> bool:
        return any(self.audience(a) for a in page['audience']) and self.may(page['permissions'])

    def body(self, text: str) -> str:
        """Keep or remove the :::platform / :::firm / :::individual / :::perm blocks. Other ::: blocks (note, warn,
        tip, sections) are left for the screen to draw."""
        out, stack = [], []   # stack of (kept?, is_filter_block)
        for line in text.splitlines():
            m = _BLOCK.match(line.strip())
            if m:
                tag = m.group(1)
                keep = self.may([tag.split(None, 1)[1]]) if tag.startswith('perm') else self.audience(tag)
                stack.append((keep, True))
                continue
            if line.strip().startswith(':::') and line.strip() != ':::':
                stack.append((True, False))
                if all(k for k, _ in stack):
                    out.append(line)
                continue
            if line.strip() == ':::' and stack:
                keep, is_filter = stack.pop()
                if not is_filter and all(k for k, _ in stack) and keep:
                    out.append(line)
                continue
            if all(k for k, _ in stack):
                out.append(line)
        return '\n'.join(out)


def reader(user: Principal = Depends(session_user)) -> Reader:
    return Reader(user)


def _summary(p: dict, st: dict) -> dict:
    s = st.get(p['id']) or {}
    return {'id': p['id'], 'title': p.get('title') or p['id'], 'group': p.get('group') or 'Pages', 'view': p.get('view') or None,
            'order': p['order'], 'audience': p['audience'], 'updated': p.get('updated') or None,
            'status': s.get('status') or 'unknown', 'changes': s.get('changes') or [], 'generated': p.get('generated') == 'true',
            'anchors': p['anchors'], 'summary': p.get('summary') or ''}


# ---------- routes ----------
@router.get('')
def index(r: Reader = Depends(reader)) -> dict:
    st = status_file()
    items = [_summary(p, st['pages']) for p in pages().values() if r.sees(p)]
    items.sort(key=lambda x: (x['group'] != 'Start', x['group'], x['order'], x['title']))
    return {'items': items, 'version': st.get('version') or '', 'platform': r.platform}


@router.get('/page/{page_id}')
def page(page_id: str, r: Reader = Depends(reader)) -> dict:
    p = pages().get(page_id)
    if not p or not r.sees(p):   # the same answer for "missing" and "not yours": a page's existence is not leaked
        raise HTTPException(404, 'There is no such page of the manual for you.')
    return {**_summary(p, status_file()['pages']), 'body': r.body(p['body'])}


@router.get('/search')
def search(q: str, r: Reader = Depends(reader)) -> dict:
    words = [w for w in re.findall(r'\w+', q.lower()) if len(w) > 1][:8]
    if not words:
        return {'items': []}
    hits = []
    for p in pages().values():
        if not r.sees(p):
            continue
        text = r.body(p['body'])
        low = (p.get('title', '') + '\n' + text).lower()
        if all(w in low for w in words):
            score = sum(low.count(w) for w in words) + 20 * sum(w in p.get('title', '').lower() for w in words)
            i = low.find(words[0])
            snippet = re.sub(r'\s+', ' ', (p.get('title', '') + '\n' + text)[max(0, i - 80):i + 160]).strip()
            heading = None
            for m in re.finditer(r'^#{2,4} (.*?)(?:\s*\{#([\w-]+)\})?\s*$', text, re.M):
                if m.start() <= max(0, i - len(p.get('title', '')) - 1):
                    heading = m.group(2)
            hits.append({'id': p['id'], 'title': p.get('title'), 'snippet': snippet, 'anchor': heading, 'score': score})
    hits.sort(key=lambda h: -h['score'])
    return {'items': hits[:30]}


class FeedbackIn(BaseModel):
    page_id: str = Field(min_length=1, max_length=120)
    section: str | None = Field(default=None, max_length=120)
    kind: str = Field(pattern='^(WRONG|MISSING|UNCLEAR|IDEA)$')
    body: str = Field(min_length=3, max_length=4000)


@router.post('/feedback', status_code=201)
def feedback(body: FeedbackIn, r: Reader = Depends(reader)) -> dict:
    p = pages().get(body.page_id)
    if not p or not r.sees(p):
        raise HTTPException(404, 'There is no such page of the manual for you.')
    with store.transaction('update') as db:
        row = db.execute('INSERT INTO doc_feedback(page_id, section, kind, body, username, tenant_id) VALUES (%s,%s,%s,%s,%s,%s) '
                         'RETURNING id, created_at', (body.page_id, body.section, body.kind, body.body.strip(), r.user.username,
                                                     r.user.tenant_id)).fetchone()
        store.audit(db, r.user.username, 'MANUAL_FEEDBACK', 'doc_feedback', row['id'], None,
                    {'page_id': body.page_id, 'section': body.section, 'kind': body.kind})
    return {'id': str(row['id']), 'message': 'Thank you. The developer sees your report in the documentation backlog.'}


def _platform(r: Reader = Depends(reader)) -> Reader:
    if not r.platform:
        raise HTTPException(403, 'Documentation health is for the developer (platform).')
    return r


@router.get('/health')
def health(r: Reader = Depends(_platform)) -> dict:
    return health_summary()


class ResolveIn(BaseModel):
    status: str = Field(pattern='^(DONE|DECLINED)$')


@router.post('/feedback/{feedback_id}')
def resolve(feedback_id: str, body: ResolveIn, r: Reader = Depends(_platform)) -> dict:
    with store.transaction('update') as db:
        row = db.execute("UPDATE doc_feedback SET status=%s, resolved_by=%s, resolved_at=now() WHERE id=%s AND status='OPEN' "
                         'RETURNING id', (body.status, r.user.username, feedback_id)).fetchone()
        if not row:
            raise HTTPException(404, 'No open report with that id.')
        store.audit(db, r.user.username, 'MANUAL_FEEDBACK_' + body.status, 'doc_feedback', feedback_id, None, None)
    return {'id': feedback_id, 'status': body.status}


RAIL = ('Overview', 'Command', 'My Workspaces', 'Market data', 'Intelligence', 'Option chain', 'Signals', 'Cockpit', 'Strategies',
        'Strategy Studio', 'Risk', 'Portfolio', 'Execution', 'Post-trade', 'Flow', 'Operations', 'Configuration', 'Access',
        'Infrastructure', 'Settings')


def health_summary() -> dict:
    ps, st = pages(), status_file()['pages']
    counts: dict[str, int] = {}
    for pid in ps:
        s = (st.get(pid) or {}).get('status') or 'unknown'
        counts[s] = counts.get(s, 0) + 1
    covered = {p.get('view') for p in ps.values() if p.get('view')}
    with store.transaction('read') as db:
        fb = db.execute("SELECT id, page_id, section, kind, body, username, created_at FROM doc_feedback WHERE status='OPEN' "
                        'ORDER BY created_at DESC LIMIT 50').fetchall()
    return {'pages': len(ps), 'counts': counts, 'review': sorted(pid for pid in ps if (st.get(pid) or {}).get('status') == 'review'),
            'thin': [{'id': pid, 'thin': st[pid].get('thin') or 0, 'sections': st[pid].get('sections') or 0}
                     for pid in sorted(ps) if (st.get(pid) or {}).get('status') == 'thin'],
            'missing_views': [v for v in RAIL if v not in covered], 'feedback': [dict(f) for f in fb], 'version': status_file().get('version')}


def checks(add) -> None:
    """Infrastructure › Health, group Documentation (never fails the platform: OK or WARN)."""
    try:
        h = health_summary()
    except HTTPException as exc:
        add('Documentation', 'Manual', 'UNKNOWN', str(exc.detail))
        return
    c = h['counts']
    add('Documentation', 'Pages', 'OK' if h['pages'] else 'WARN',
        f"{h['pages']} pages · {c.get('current', 0)} up to date · {c.get('review', 0)} review pending · {c.get('thin', 0)} need detail · {c.get('generated', 0)} generated from the code"
        + (f" (status from {h['version']})" if h['version'] else ''))
    add('Documentation', 'Review pending', 'WARN' if h['review'] else 'OK',
        ('code changed after these pages: ' + ', '.join(h['review'][:10]) + (' …' if len(h['review']) > 10 else '')) if h['review'] else 'none')
    add('Documentation', 'Left-bar items without a page', 'WARN' if h['missing_views'] else 'OK', ', '.join(h['missing_views']) or 'none')
    add('Documentation', 'Reports from readers', 'WARN' if h['feedback'] else 'OK', f"{len(h['feedback'])} open" if h['feedback'] else 'none open')
