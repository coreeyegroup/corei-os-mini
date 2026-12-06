"""Bar imports with lineage (S-4.7, release 1.18.0): history from a vendor file in the same store as collected bars.

Why it exists: research needs more history than COREI has collected (years of FX, index or crypto bars). A vendor file
should land where backtests, validation and the screens already look — and stay recognisable as imported, with its
vendor, licence terms and file fingerprint, so nobody mistakes it for the broker's own record.
Purpose: `import_bars(actor, ...)` parses a CSV (header: time, open, high, low, close, and optionally volume, spread;
time in ISO 8601, UTC when no offset is given), checks every row (numbers, high ≥ open/close ≥ low, increasing unique
times), then inserts the bars with source IMPORT and the import's id. `listing()` lists imports.
Must never: overwrite a collected (BUILT) or broker (BROKER) bar — an existing bar at the same time is kept and the row is
counted as skipped; accept a file with a malformed row (the whole file is refused, nothing is written); use binary
floating point to decide what to keep (prices are parsed as exact decimals; md_bars stores them as the collector does).
Dependencies: config_store. Consumers: md_api (/api/md/imports). Architectural position: market-data ingestion.
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store

MAX_ROWS = 500_000


class ImportIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    broker_symbol: str = Field(min_length=1, max_length=64)
    timeframe: str = Field(pattern=r'^(M1|M5|M15|M30|H1|H4|D1)$')
    vendor: str = Field(min_length=1, max_length=80)
    licence: str = Field(min_length=1, max_length=300, description='The terms the data may be used under (e.g. "personal research use")')
    reason: str = Field(min_length=5, max_length=500)
    csv: str = Field(min_length=10, max_length=60_000_000)


def _parse(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.strip()))
    fields = {f.strip().lower(): f for f in reader.fieldnames or []}
    for need in ('time', 'open', 'high', 'low', 'close'):
        if need not in fields:
            raise HTTPException(422, f'The file needs a {need} column (header: time, open, high, low, close[, volume, spread]).')
    rows, last = [], None
    for n, raw in enumerate(reader, start=2):
        if n > MAX_ROWS + 1:
            raise HTTPException(422, f'More than {MAX_ROWS} rows: split the file.')
        r = {k: (raw.get(v) or '').strip() for k, v in fields.items()}
        try:
            t = datetime.fromisoformat(r['time'].replace('Z', '+00:00'))
            t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
            o, h, low, c = (Decimal(r[k]) for k in ('open', 'high', 'low', 'close'))
            vol = Decimal(r['volume']) if r.get('volume') else None
            spread = Decimal(r['spread']) if r.get('spread') else None
        except (ValueError, InvalidOperation):
            raise HTTPException(422, f'Line {n}: not a valid time or number.') from None
        if min(o, h, low, c) <= 0 or h < max(o, c, low) or low > min(o, c):
            raise HTTPException(422, f'Line {n}: the high must be the highest and the low the lowest price of the bar, all above zero.')
        if last is not None and t <= last:
            raise HTTPException(422, f'Line {n}: times must increase (each bar once).')
        last = t
        rows.append({'t': t, 'o': o, 'h': h, 'l': low, 'c': c, 'v': vol, 's': spread})
    if not rows:
        raise HTTPException(422, 'The file has no bars.')
    return rows


def import_bars(actor: str, data: ImportIn) -> dict:
    rows = _parse(data.csv)
    digest = hashlib.sha256(data.csv.encode()).hexdigest()
    iid = uuid4()
    with store.transaction('write') as db:
        if not db.execute('SELECT 1 FROM cfg_accounts WHERE id=%s', (str(data.account_id),)).fetchone():
            raise HTTPException(404, 'Account not found.')
        db.execute("""INSERT INTO md_imports(id, account_id, broker_symbol, timeframe, vendor, licence, file_sha256, rows_in, rows_added, rows_skipped,
                      first_bar, last_bar, created_by, reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0,0,%s,%s,%s,%s)""",
                   (iid, str(data.account_id), data.broker_symbol, data.timeframe, data.vendor, data.licence, digest, len(rows), rows[0]['t'], rows[-1]['t'],
                    actor, data.reason))
        added = 0
        with db.cursor() as cur:
            for r in rows:
                cur.execute("""INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, spread_avg, volume, source,
                               complete, import_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0,%s,%s,'IMPORT',true,%s) ON CONFLICT DO NOTHING""",
                            (str(data.account_id), data.broker_symbol, data.timeframe, r['t'], r['o'], r['h'], r['l'], r['c'], r['s'], r['v'], iid))
                added += cur.rowcount
        db.execute('UPDATE md_imports SET rows_added=%s, rows_skipped=%s WHERE id=%s', (added, len(rows) - added, iid))
        out = dict(db.execute('SELECT * FROM md_imports WHERE id=%s', (iid,)).fetchone())
        store.audit(db, actor, 'IMPORT_BARS', 'md_import', iid, None, store.clean(out), data.reason)
    return store.clean(out)


def listing(db, limit: int = 100) -> list[dict]:
    rows = db.execute('SELECT m.*, a.code AS account_code FROM md_imports m JOIN cfg_accounts a ON a.id=m.account_id ORDER BY m.created_at DESC LIMIT %s',
                      (limit,)).fetchall()
    return [store.clean(dict(r)) for r in rows]
