"""Historical option-chain import: any vendor's per-strike history becomes stored reads (release 1.1.0).

Why it exists: the intelligence learns from labelled reads. Recording from now takes weeks before the first calibration;
a purchased or exported history (any vendor, any broker export) shortens that to an import. Both paths stay open: the
scheduler keeps recording, and this module turns a CSV of past chains into the same stored reads, so features, regime,
shadow signals, labels, the backtest and the report treat imported and recorded data alike.
Purpose: `import_csv(actor, text, source, shadow=True)` — one stored read per (underlying, expiry, time) with COREI's IV and
greeks computed exactly as for a live read, and (optionally) a shadow signal per read then labelling, so the report and
the models can use the history at once.
Format (header names, any order; case-insensitive): taken_at, underlying, expiry, strike, kind (CE/PE), ltp, and optionally
bid, ask, oi, volume, iv, spot. taken_at in IST unless an offset is given. Rows of one time form one read; a read needs
the spot (a `spot` column, or the same value on every row of that time).
Must never: overwrite a stored read (an existing read of the same chain and time is skipped and counted), invent a missing
price, or claim the import is broker data (source is "IMPORT:<name>").
Dependencies: fno.chain (normalize_upstox, enrich, store_snapshot), fno.intelligence, fno.signals.
Consumers: oc_api (/api/oc/history/import). Architectural position: data ingestion for the F&O domain.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime

from fastapi import HTTPException

from .. import config_store as store
from . import option_math as om

MAX_ROWS = 500_000


def _at(v: str) -> datetime:
    d = datetime.fromisoformat(v.strip().replace(' ', 'T'))
    return d if d.tzinfo else d.replace(tzinfo=om.IST)


def _num(v):
    v = (v or '').strip()
    return None if v == '' else float(v)


def import_csv(actor: str, text: str, source: str, shadow: bool = True) -> dict:
    from . import chain, intelligence, signals
    rd = csv.DictReader(io.StringIO(text.strip()))
    cols = {c.strip().lower() for c in rd.fieldnames or []}
    need = {'taken_at', 'underlying', 'expiry', 'strike', 'kind', 'ltp'}
    if not need <= cols:
        raise HTTPException(422, f'The CSV needs the columns {", ".join(sorted(need))} (bid, ask, oi, volume, iv, spot optional).')
    groups: dict[tuple, dict] = defaultdict(lambda: {'by_strike': {}, 'spot': None})
    errors, n = [], 0
    for line, raw in enumerate(rd, start=2):
        n += 1
        if n > MAX_ROWS:
            raise HTTPException(413, f'More than {MAX_ROWS:,} rows: split the file.')
        r = {(k or '').strip().lower(): (v or '') for k, v in raw.items()}
        try:
            key = (r['underlying'].strip().upper(), date.fromisoformat(r['expiry'].strip()), _at(r['taken_at']))
            kind = r['kind'].strip().upper()
            if kind not in ('CE', 'PE'):
                raise ValueError('kind must be CE or PE')
            g = groups[key]
            if r.get('spot', '').strip():
                g['spot'] = _num(r['spot'])
            k = float(r['strike'])
            side = {'instrument_key': None, 'market_data': {'ltp': _num(r['ltp']), 'bid_price': _num(r.get('bid')), 'ask_price': _num(r.get('ask')),
                                                            'oi': _num(r.get('oi')), 'volume': _num(r.get('volume'))},
                    'option_greeks': {'iv': _num(r.get('iv'))}}
            g['by_strike'].setdefault(k, {})['call_options' if kind == 'CE' else 'put_options'] = side
        except (ValueError, KeyError) as e:
            errors.append({'line': line, 'error': str(e)})
    added = skipped = 0
    for (u, exp, at), g in sorted(groups.items(), key=lambda t: t[0][2]):
        if g['spot'] is None:
            errors.append({'read': f'{u} {exp} {at.isoformat()}', 'error': 'no spot for this time'})
            continue
        payload = [{'strike_price': k, 'underlying_spot_price': g['spot'], **sides} for k, sides in sorted(g['by_strike'].items())]
        rows, spot = chain.normalize_upstox(payload)
        meta = chain.enrich(rows, spot, exp, at)
        with store.transaction() as db:
            if db.execute('SELECT 1 FROM oc_snapshots WHERE underlying=%s AND expiry=%s AND taken_at=%s', (u, exp, at)).fetchone():
                skipped += 1
                continue
            meta['provider'] = f'IMPORT:{source}'
            snap = chain.store_snapshot(db, actor, u, exp, at, f'IMPORT:{source}'[:60], None, spot, rows, meta)
            added += 1
            if shadow:
                full = chain.latest(db, u, exp) if snap is None else db.execute('SELECT * FROM oc_snapshots WHERE id=%s', (snap['id'],)).fetchone()
                if full and full.get('rows'):
                    try:
                        with db.transaction():
                            intelligence.shadow(db, dict(full), at)
                    except HTTPException:
                        pass
        if shadow:
            with store.transaction() as db:
                signals.label_due(db)
    if errors and not added and not skipped:
        raise HTTPException(422, {'message': 'Nothing could be imported.', 'errors': errors[:20]})
    with store.transaction() as db:
        store.audit(db, actor, 'OC_HISTORY_IMPORTED', 'oc_snapshots', None, None, {'reads': added, 'already': skipped, 'rows': n, 'source': source}, 'historical import')
    return {'reads_added': added, 'already_stored': skipped, 'rows': n, 'errors': errors[:50]}
