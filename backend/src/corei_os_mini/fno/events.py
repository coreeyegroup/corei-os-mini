"""Market events calendar for the options intelligence (release 1.1.0).

Why it exists: option prices carry an event premium before RBI policy, the budget, CPI, a Fed decision or a heavyweight's
results, and the index moves differently around them. Without the dates the forecast treats an event day like any other
(1.0.0 reported the input as missing). The calendar stays open: rows are typed by hand or imported as CSV from any source
(RBI, exchange circulars, a data vendor), scoped to all or some underlyings, and every change is audited.
Purpose: `add`, `import_csv`, `remove`, `between` (rows in a window), `near(db, underlying, at, horizon_min)` (the
intelligence's input: the next event, minutes to it, and whether it falls inside the holding horizon or today).
Must never: invent an event, read a remote site by itself, or drop a malformed CSV row silently (each is reported).
Dependencies: config_store (audit). Consumers: oc_api (/api/oc/events), fno.features (via fno.intelligence).
Architectural position: reference data for the F&O domain.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, time, timedelta
from uuid import uuid4

from fastapi import HTTPException

from .. import config_store as store
from . import option_math as om

KINDS = ('CENTRAL_BANK', 'BUDGET', 'INFLATION', 'GDP', 'FED', 'RESULTS', 'ELECTION', 'EXPIRY', 'GLOBAL', 'OTHER')
IMPACTS = ('HIGH', 'MEDIUM', 'LOW')


def _row(r: dict) -> dict:
    return {**dict(r), 'id': str(r['id'])}


def _parse_at(v: str) -> datetime:
    """'2026-12-05 10:00' or '2026-12-05T10:00' (IST unless an offset is given) or '2026-12-05' (09:15 IST)."""
    v = (v or '').strip()
    if len(v) == 10:
        return datetime.combine(datetime.fromisoformat(v).date(), time(9, 15), om.IST)
    d = datetime.fromisoformat(v.replace(' ', 'T'))
    return d if d.tzinfo else d.replace(tzinfo=om.IST)


def _insert(db, actor: str, at: datetime, name: str, kind: str, impact: str, underlyings: list[str], source: str) -> dict | None:
    if kind not in KINDS or impact not in IMPACTS:
        raise ValueError(f'kind must be one of {", ".join(KINDS)}; impact one of {", ".join(IMPACTS)}')
    r = db.execute("""INSERT INTO fno_events(id, at, name, kind, impact, underlyings, source, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                      ON CONFLICT (at, name) DO NOTHING RETURNING *""", (uuid4(), at, name.strip(), kind, impact, underlyings, source, actor)).fetchone()
    if r:
        store.audit(db, actor, 'FNO_EVENT_ADDED', 'fno_events', r['id'], None, dict(r), source)
    return _row(r) if r else None


def add(actor: str, data: dict) -> dict:
    with store.transaction() as db:
        r = _insert(db, actor, data['at'] if isinstance(data['at'], datetime) else _parse_at(str(data['at'])), data['name'], data['kind'], data['impact'],
                    [u.upper() for u in data.get('underlyings') or []], data.get('source') or 'manual')
    if not r:
        raise HTTPException(409, 'This event is already in the calendar (same time and name).')
    return r


def import_csv(actor: str, text: str, source: str) -> dict:
    """Columns: at,name,kind,impact[,underlyings] — underlyings separated by ';' or '|'. Each bad row is reported."""
    added, skipped, errors = 0, 0, []
    rd = csv.DictReader(io.StringIO(text.strip()))
    need = {'at', 'name', 'kind', 'impact'}
    if not rd.fieldnames or not need <= {f.strip().lower() for f in rd.fieldnames}:
        raise HTTPException(422, 'The CSV needs the columns at, name, kind, impact (and optionally underlyings).')
    with store.transaction() as db:
        for n, raw in enumerate(rd, start=2):
            row = {(k or '').strip().lower(): (v or '').strip() for k, v in raw.items()}
            try:
                uls = [u.strip().upper() for u in row.get('underlyings', '').replace('|', ';').split(';') if u.strip()]
                r = _insert(db, actor, _parse_at(row['at']), row['name'], row['kind'].upper(), row['impact'].upper(), uls, source)
                added, skipped = added + (1 if r else 0), skipped + (0 if r else 1)
            except (ValueError, KeyError) as e:
                errors.append({'line': n, 'error': str(e)})
        if len(errors) > 0 and added == 0 and skipped == 0:
            raise HTTPException(422, {'message': 'No row could be read.', 'errors': errors[:20]})
    return {'added': added, 'already': skipped, 'errors': errors[:50]}


def remove(actor: str, event_id, reason: str) -> None:
    with store.transaction() as db:
        r = db.execute('DELETE FROM fno_events WHERE id=%s RETURNING *', (str(event_id),)).fetchone()
        if not r:
            raise HTTPException(404, 'Event not found.')
        store.audit(db, actor, 'FNO_EVENT_REMOVED', 'fno_events', event_id, dict(r), None, reason)


def between(db, start: datetime, end: datetime, underlying: str | None = None) -> list[dict]:
    return [_row(r) for r in db.execute("""SELECT * FROM fno_events WHERE at >= %s AND at < %s AND (%s::text IS NULL OR underlyings = '{}' OR %s = ANY(underlyings))
                                           ORDER BY at""", (start, end, underlying, underlying)).fetchall()]


def near(db, underlying: str, at: datetime, horizon_min: int) -> dict:
    """The intelligence's event input at the read time `at`: today's events, the next one (any day within 7 days),
    minutes to it, and whether it lands inside the holding horizon."""
    day0 = datetime.combine(at.astimezone(om.IST).date(), time(0, 0), om.IST)
    rows = between(db, day0, at + timedelta(days=7), underlying)
    today = [r for r in rows if r['at'].astimezone(om.IST).date() == at.astimezone(om.IST).date()]
    nxt = next((r for r in rows if r['at'] >= at), None)
    mins = None if not nxt else round((nxt['at'] - at).total_seconds() / 60, 1)
    return {'today': [{'name': r['name'], 'kind': r['kind'], 'impact': r['impact'], 'at': r['at']} for r in today],
            'next': None if not nxt else {'name': nxt['name'], 'kind': nxt['kind'], 'impact': nxt['impact'], 'at': nxt['at'], 'minutes': mins},
            'in_horizon': bool(nxt and mins is not None and mins <= horizon_min),
            'high_today': any(r['impact'] == 'HIGH' for r in today)}
