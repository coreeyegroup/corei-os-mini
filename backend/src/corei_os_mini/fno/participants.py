"""NSE participant-wise open interest (release 0.88.0): who is long and who is short index and stock derivatives, end of day.

Why it exists: US tools must assume who is on the other side of options trades (SpotGamma: dealer hedging is estimated,
not observed). India publishes, every evening, the long and short contracts of Client, DII, FII and Pro in index and stock
futures and options. COREI imports that file so the gamma map can use the real net position of FII + Pro instead of an
assumption, and so positioning is shown per participant.
Purpose: parse(text) — the NSE "F&O - Participant wise Open Interest" CSV (a title line, a header line, one row per
participant, a TOTAL row), tolerant of spacing, case and thousands separators; store(); latest(); days().
Must never: guess a missing column (the file is refused with the column it lacks); fetch from NSE (the operator uploads the
file NSE publishes; nseindia.com blocks automated downloads); edit a day once stored except by importing that day again.
Dependencies: config_store (audit). Consumers: oc_api (/api/oc/participants), fno.chain → fno.oc_intel (L4 signs, L6).
Architectural position: reference data for Stage 2 (intelligence), Indian derivatives.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from fastapi import HTTPException

from .. import config_store as store

COLUMNS = {
    'fut_index_long': 'future index long', 'fut_index_short': 'future index short', 'fut_stock_long': 'future stock long', 'fut_stock_short': 'future stock short',
    'opt_index_call_long': 'option index call long', 'opt_index_put_long': 'option index put long', 'opt_index_call_short': 'option index call short',
    'opt_index_put_short': 'option index put short', 'opt_stock_call_long': 'option stock call long', 'opt_stock_put_long': 'option stock put long',
    'opt_stock_call_short': 'option stock call short', 'opt_stock_put_short': 'option stock put short'}
PARTICIPANTS = {'CLIENT', 'DII', 'FII', 'PRO'}


def _norm(h: str) -> str:
    return re.sub(r'\s+', ' ', (h or '').strip().lower().replace('﻿', ''))


def parse(text: str, trade_date: date | None = None) -> tuple[date, list[dict]]:
    lines = [l for l in (text or '').splitlines() if l.strip()]
    if not lines:
        raise HTTPException(422, 'The file is empty.')
    day = trade_date
    m = re.search(r'(\d{1,2})[-/ ]([A-Za-z]{3}|\d{1,2})[-/ ,]*(\d{4})', lines[0])
    if day is None and m:
        for fmt in ('%d %b %Y', '%d %m %Y'):
            try:
                day = datetime.strptime(f'{m.group(1)} {m.group(2)} {m.group(3)}', fmt).date()
                break
            except ValueError:
                pass
    m2 = re.search(r'([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})', lines[0])   # the NSE title: "as on Nov 28, 2026"
    if day is None and m2:
        try:
            day = datetime.strptime(f'{m2.group(2)} {m2.group(1)} {m2.group(3)}', '%d %b %Y').date()
        except ValueError:
            pass
    start = next((i for i, l in enumerate(lines) if _norm(l).startswith('client type')), None)
    if start is None:
        raise HTTPException(422, 'No header line starting with "Client Type" — is this the NSE participant-wise OI file?')
    if day is None:
        raise HTTPException(422, 'The trade date is not in the file title; give it with the upload.')
    reader = csv.reader(io.StringIO('\n'.join(lines[start:])))
    header = [_norm(h) for h in next(reader)]
    idx = {}
    for key, name in COLUMNS.items():
        if name not in header:
            raise HTTPException(422, f'The column "{name.title()}" is missing.')
        idx[key] = header.index(name)
    rows = []
    for r in reader:
        if not r or not r[0].strip():
            continue
        who = r[0].strip().upper()
        if who not in PARTICIPANTS:
            continue
        try:
            rows.append({'participant': who, **{k: int(float(r[i].replace(',', '').strip() or 0)) for k, i in idx.items()}})
        except (ValueError, IndexError):
            raise HTTPException(422, f'The {who} row has a value that is not a number.') from None
    if {r['participant'] for r in rows} != PARTICIPANTS:
        raise HTTPException(422, f'Expected rows for {", ".join(sorted(PARTICIPANTS))}; found {", ".join(r["participant"] for r in rows) or "none"}.')
    return day, rows


def store_day(actor: str, day: date, rows: list[dict], source: str = 'NSE upload') -> dict:
    with store.transaction() as db:
        before = [dict(r) for r in db.execute('SELECT * FROM oc_participant_oi WHERE trade_date=%s', (day,)).fetchall()]
        db.execute('DELETE FROM oc_participant_oi WHERE trade_date=%s', (day,))
        for r in rows:
            db.execute(f"""INSERT INTO oc_participant_oi(trade_date, participant, {', '.join(COLUMNS)}, source, imported_by)
                           VALUES (%s,%s,{', '.join(['%s'] * len(COLUMNS))},%s,%s)""", (day, r['participant'], *[r[k] for k in COLUMNS], source, actor))
        store.audit(db, actor, 'PARTICIPANT_OI_IMPORTED', 'oc_participant_oi', str(day), {'rows': before} if before else None, {'rows': rows}, source)
    return {'trade_date': day, 'participants': len(rows), 'replaced': bool(before)}


def days(db, limit: int = 30) -> list[dict]:
    out = {}
    for r in db.execute('SELECT * FROM oc_participant_oi WHERE trade_date IN (SELECT DISTINCT trade_date FROM oc_participant_oi ORDER BY trade_date DESC LIMIT %s) '
                        'ORDER BY trade_date DESC, participant', (limit,)).fetchall():
        d = out.setdefault(str(r['trade_date']), {'trade_date': str(r['trade_date']), 'rows': []})
        d['rows'].append({**{k: r[k] for k in COLUMNS}, 'participant': r['participant'],
                          'fut_index_net': r['fut_index_long'] - r['fut_index_short'], 'call_net': r['opt_index_call_long'] - r['opt_index_call_short'],
                          'put_net': r['opt_index_put_long'] - r['opt_index_put_short']})
    return list(out.values())
