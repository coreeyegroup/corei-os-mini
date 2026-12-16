"""Option chain (release 0.88.0): one underlying and expiry, strike by strike, with COREI's own IV and greeks beside the
broker's, stored as an append-only snapshot with its intelligence.

Why it exists: a chain is the base of every Indian options decision, and the broker's figures arrive without a time per
strike and sometimes without greeks. COREI reads the chain, derives the forward by put-call parity, recomputes IV and greeks
(Black-76) for every priced option, marks where the broker and COREI disagree, and keeps every read so history, report cards
and backtests can be recomputed from evidence.
Purpose:
  - normalize_upstox(payload): Upstox GET /v2/option/chain → rows {strike, ce: {...}, pe: {...}} and the spot.
  - enrich(rows, spot, expiry, now, r): mid prices, forward, COREI IV/greeks, divergence from the broker per side.
  - read(): the latest snapshot if it is fresh enough, else a new read from the broker (Upstox) — stored with metrics and
    intelligence (fno.oc_intel), throttled to one read per chain every `min_age` seconds; snapshots(): history.
Must never: place or change an order; keep a broker token or log it; present model analytics as prices (prices stay exact
decimal text as the broker sent them; IV and greeks are statistics); edit a stored snapshot.
Dependencies: fno.option_math, fno.oc_intel, fno.rules, trading.brokers (Upstox read-only GET), config_store.
Consumers: oc_api (/api/oc/chain, /api/oc/history), chart levels, desk flow, execution_intel (oc group).
Architectural position: Stage 1 (market data) and Stage 2 (intelligence) for Indian derivatives.
1.42.0 (DEC-203): every read belongs to the organisation of the account that made it (row security, migration 118), so a
customer never sees another organisation's chain; background jobs pass the organisation explicitly. read() can try the
organisation's chain-capable accounts in order (auto, with fallback) and every answer says its account, provider, age and
freshness (LIVE / STALE / CLOSED) so an old read is never shown as current.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store
from . import oc_intel, option_math as om, rules

SIDES = ('ce', 'pe')
DIVERGE_VOL = 2.0     # IV points between the broker and COREI that count as a disagreement


def _f(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def _side(x: dict | None) -> dict | None:
    if not x:
        return None
    m, g = x.get('market_data') or {}, x.get('option_greeks') or {}
    keep = lambda v: None if v is None else str(v)   # noqa: E731 — prices as the broker sent them
    return {'key': x.get('instrument_key'), 'ltp': keep(m.get('ltp')), 'close': keep(m.get('close_price')), 'bid': keep(m.get('bid_price')),
            'ask': keep(m.get('ask_price')), 'bid_qty': m.get('bid_qty'), 'ask_qty': m.get('ask_qty'), 'volume': m.get('volume'),
            'oi': m.get('oi'), 'prev_oi': m.get('prev_oi'),
            'broker': {'iv': _f(g.get('iv')), 'delta': _f(g.get('delta')), 'gamma': _f(g.get('gamma')), 'theta': _f(g.get('theta')),
                       'vega': _f(g.get('vega')), 'pop': _f(g.get('pop'))}}


def _strike_text(v) -> str:
    """25050.0 → 25050, 25062.5 stays: the strike as an exchange writes it (exact Decimal, never a float repr)."""
    try:
        d = Decimal(str(v)).normalize()
        return format(d + 0, 'f')
    except Exception:  # noqa: BLE001
        return str(v)


def normalize_upstox(payload: list[dict]) -> tuple[list[dict], float | None]:
    rows, spot = [], None
    for x in payload or []:
        if x.get('strike_price') is None:
            continue
        spot = spot or _f(x.get('underlying_spot_price'))
        rows.append({'strike': float(x['strike_price']), 'strike_text': _strike_text(x['strike_price']), 'ce': _side(x.get('call_options')),
                     'pe': _side(x.get('put_options')), 'pcr': _f(x.get('pcr'))})
    rows.sort(key=lambda r: r['strike'])
    return rows, spot


def _mid(s: dict | None) -> float | None:
    if not s:
        return None
    b, a, l_ = _f(s.get('bid')), _f(s.get('ask')), _f(s.get('ltp'))
    if b and a and a >= b > 0:
        return (a + b) / 2
    return l_ if l_ and l_ > 0 else None


def enrich(rows: list[dict], spot: float | None, expiry: date, now: datetime, r: float = 0.065) -> dict:
    """COREI IV and greeks per priced side, from mid prices and the parity forward; the broker's kept beside them."""
    t = om.year_fraction(now, expiry)
    for x in rows:
        x['ce_mid'], x['pe_mid'] = _mid(x['ce']), _mid(x['pe'])
    f = om.forward_from_parity(rows, spot or 0.0, t, r) if spot or any(x['ce_mid'] and x['pe_mid'] for x in rows) else None
    diverge = missing = priced = 0
    for x in rows:
        for k in SIDES:
            s = x[k]
            if not s:
                continue
            mid = x[f'{k}_mid']
            iv = om.implied_vol(k.upper(), mid, f, x['strike'], t, r) if mid and f else None
            g = om.greeks(k.upper(), f, x['strike'], t, iv, r) if iv and f else {'delta': None, 'gamma': None, 'theta': None, 'vega': None}
            s['corei'] = {'iv': None if iv is None else round(iv * 100, 2), **{n: (None if v is None else round(v, 6)) for n, v in g.items()}}
            b = s['broker'].get('iv')
            s['diverge'] = bool(iv is not None and b is not None and abs(iv * 100 - b) > DIVERGE_VOL)
            priced += mid is not None
            missing += b is None
            diverge += s['diverge']
        x.pop('ce_mid', None), x.pop('pe_mid', None)
    return {'forward': f, 't_years': t, 'rate': r, 'priced': priced, 'broker_iv_missing': missing, 'iv_diverging': diverge}


def _latest(db, underlying: str, expiry: date, account_id=None, tenant_id=None) -> dict | None:
    r = db.execute("""SELECT * FROM oc_snapshots WHERE underlying=%s AND expiry=%s AND (%s::uuid IS NULL OR account_id=%s::uuid)
                      AND (%s::uuid IS NULL OR tenant_id=%s::uuid) ORDER BY taken_at DESC LIMIT 1""",
                   (underlying, expiry, _u(account_id), _u(account_id), _u(tenant_id), _u(tenant_id))).fetchone()
    return dict(r) if r else None


def _u(v) -> str | None:
    return str(v) if v else None


def tenant_of(db, account_id) -> str | None:
    """1.42.0: the organisation a read belongs to — its account's, else the session's (None: a job with no organisation)."""
    if account_id:
        r = db.execute('SELECT tenant_id FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone()
        if r:
            return str(r['tenant_id'])
    r = db.execute("SELECT NULLIF(current_setting('corei.tenant_id', true), '') AS t").fetchone()
    return r['t'] if r else None


LIVE_S = 120   # a read during the session counts as live for two minutes (the update setting can make it shorter)


def freshness(db, underlying: str, taken_at: datetime | None, now: datetime, live_s: int = LIVE_S) -> dict:
    """1.42.0: how current a read is. LIVE: the market is open and the read is younger than live_s. CLOSED: the market is
    closed and the read is from the last session's final half hour (that is the closing picture). STALE: anything else —
    the screen says so and the strategy builder will not price on it unless the person asks."""
    from . import scheduler
    from ..md import markets
    from . import calendar as fcal
    if not taken_at:
        return {'state': 'NONE', 'age_s': None, 'note': 'No read yet.'}
    age = max(0, int((now - taken_at).total_seconds()))
    if scheduler.is_open(db, underlying, now):
        ok = age <= live_s
        return {'state': 'LIVE' if ok else 'STALE', 'age_s': age, 'market_open': True,
                'note': None if ok else f'The market is open but this read is {_ago(age)} old.'}
    seg = scheduler._segment(underlying)
    m = markets.MARKETS[seg]
    today = now.astimezone(fcal.IST).date()
    hol = fcal.holidays(db, rules.exchange_of(underlying), today - timedelta(days=15), today)
    close = None
    for n in range(0, 15):
        d = today - timedelta(days=n)
        c = datetime.combine(d, m.close, fcal.IST)
        if d.isoweekday() in m.days and d not in hol and c <= now:
            close = c
            break
    if close and taken_at >= close - timedelta(minutes=30):
        return {'state': 'CLOSED', 'age_s': age, 'market_open': False, 'note': 'Market closed: this is the last session\'s closing picture.'}
    return {'state': 'STALE', 'age_s': age, 'market_open': False,
            'note': f'This read is {_ago(age)} old and is not the last session\'s close.'}


def _ago(s: int) -> str:
    return f'{s} s' if s < 120 else f'{s // 60} min' if s < 7200 else f'{s // 3600} h' if s < 172800 else f'{s // 86400} days'


def recent(db, underlying: str, expiry: date, before: datetime, limit: int = 20) -> list[dict]:
    """0.93.0: the stored reads (with per-strike rows) of one expiry up to `before`, oldest first — the selector's premium and OI series.
    Pruned reads (rows emptied) are skipped; only the read's own day counts (IST), so yesterday's close never makes a trend."""
    day0 = datetime.combine(before.astimezone(om.IST).date(), datetime.min.time(), om.IST)
    rs = db.execute("""SELECT taken_at, spot, rows FROM oc_snapshots WHERE underlying=%s AND expiry=%s AND taken_at <= %s AND taken_at >= %s
                       AND jsonb_array_length(rows) > 0 ORDER BY taken_at DESC LIMIT %s""", (underlying, expiry, before, day0, limit)).fetchall()
    return [dict(r) for r in reversed(rs)]


def history(db, underlying: str, expiry: date | None = None, limit: int = 2000, with_intel: bool = True, tenant_id=None) -> list[dict]:
    """Metrics of stored snapshots, oldest first (rows left out; intel too when not needed — 0.91.0, report cards read metrics only).
    1.42.0: with the source and account of each read; tenant_id limits a job (no session organisation) to one organisation."""
    rs = db.execute(f"""SELECT o.taken_at, o.expiry, o.spot, o.forward, o.source, o.account_id, a.code AS account_code, o.metrics{', o.intel' if with_intel else ''}
                       FROM oc_snapshots o LEFT JOIN cfg_accounts a ON a.id=o.account_id
                       WHERE o.underlying=%s AND (%s::date IS NULL OR o.expiry=%s) AND (%s::uuid IS NULL OR o.tenant_id=%s::uuid)
                       ORDER BY o.taken_at DESC LIMIT %s""", (underlying, expiry, expiry, _u(tenant_id), _u(tenant_id), limit)).fetchall()
    return [dict(r) for r in reversed(rs)]


def store_snapshot(db, actor: str, underlying: str, expiry: date, taken_at: datetime, source: str, account_id, spot, rows, meta: dict) -> dict:
    tid = tenant_of(db, account_id)   # 1.42.0: the previous read and the history are this organisation's only
    prev = _latest(db, underlying, expiry, tenant_id=tid)
    spec = rules.contract_spec(db, underlying, expiry, taken_at.date())
    parts = participants_latest(db)
    hist = history(db, underlying, None, 2000, with_intel=False, tenant_id=tid)
    intel = oc_intel.analyse(rows, spot, meta, expiry, taken_at, prev_rows=prev['rows'] if prev else None, spec=spec, participants=parts, history=hist)
    sid = uuid4()
    db.execute("""INSERT INTO oc_snapshots(id, underlying, expiry, taken_at, source, account_id, spot, forward, rows, metrics, intel, actor, tenant_id)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
               (sid, underlying, expiry, taken_at, source, str(account_id) if account_id else None,
                None if spot is None else Decimal(str(spot)), None if meta.get('forward') is None else Decimal(str(round(meta['forward'], 4))),
                Jsonb(rows), Jsonb(json.loads(json.dumps(intel['metrics'], default=str))), Jsonb(json.loads(json.dumps(intel, default=str))), actor, tid))
    return {'id': str(sid), 'underlying': underlying, 'expiry': expiry, 'taken_at': taken_at, 'source': source, 'spot': spot, 'rows': rows,
            'meta': meta, 'intel': intel, 'spec': spec, 'account_id': _u(account_id)}


def participants_latest(db) -> list[dict]:
    r = db.execute('SELECT max(trade_date) AS d FROM oc_participant_oi').fetchone()
    if not r or not r['d']:
        return []
    return [dict(x) for x in db.execute('SELECT * FROM oc_participant_oi WHERE trade_date=%s ORDER BY participant', (r['d'],)).fetchall()]


def read(actor: str, underlying: str, expiry: date, account_id=None, *, min_age: int = 30, fetch=None, now: datetime | None = None,
         auto: bool = False) -> dict:
    """The chain now: the stored snapshot when younger than min_age seconds (or when no account is given), else a new read.
    1.42.0: only this organisation's reads (row security); auto=True tries the organisation's chain sources in order
    (sources()) and falls back to the next when one cannot read (login expired, planned provider); every answer carries
    the read's account and its freshness."""
    now = now or datetime.now(timezone.utc)
    if auto and not account_id and fetch is None:
        tried = []
        with store.transaction('read') as db:
            order = [s for s in sources(db) if s['can_read']]
        for s in order:
            try:
                out = read(actor, underlying, expiry, s['account_id'], min_age=min_age, now=now)
                return {**out, 'auto': {'used': s['account_code'], 'tried': tried}}
            except HTTPException as e:
                tried.append({'account': s['account_code'], 'detail': str(e.detail)[:240]})
        with store.transaction('read') as db:
            last = _latest(db, underlying, expiry)
        if not last:
            raise HTTPException(409, 'No source of yours could read this chain: ' + ('; '.join(f"{t['account']}: {t['detail']}" for t in tried)
                                     or 'no broker account of this organisation can read option chains (Setup › Accounts).'))
        return {**_stored(last, underlying, expiry, now), 'auto': {'used': None, 'tried': tried}}
    with store.transaction('read') as db:
        last = _latest(db, underlying, expiry, account_id)
    fresh = last and (now - last['taken_at']).total_seconds() < min_age
    if fresh or (not account_id and fetch is None):
        if not last:
            raise HTTPException(409, f'No {underlying} {expiry} chain of yours has been read yet. Choose one of your broker accounts '
                                     '(or Auto) in "Source" to read it.')
        return _stored(last, underlying, expiry, now, min_age)
    from . import providers
    prov = providers.Upstox(fetch) if fetch is not None else providers.for_account(account_id, actor, 'option chain')
    rows, spot = prov.chain(underlying, expiry)
    if not rows:
        raise HTTPException(502, f'The broker returned an empty {underlying} chain for {expiry} (a known Upstox behaviour for some expiries). '
                                 'Check the expiry, or read again; the last stored snapshot stays available.')
    meta = enrich(rows, spot, expiry, now)
    with store.transaction('read') as db:
        fut = db.execute("""SELECT instrument_key, expiry FROM fno_contracts WHERE underlying=%s AND instrument_type='FUT' AND expiry >= %s
                            ORDER BY expiry LIMIT 1""", (underlying, now.date())).fetchone()
    want = [k for k in (prov.vix_key if underlying in VIX_FOR else None, fut['instrument_key'] if fut else None) if k]
    px = prov.ltp(want)
    meta['vix'] = px.get(prov.vix_key) if underlying in VIX_FOR else None
    if fut and px.get(fut['instrument_key']) is not None:
        meta['future'] = px[fut['instrument_key']]
        meta['future_expiry'] = fut['expiry'].isoformat()
        meta['basis'] = round(meta['future'] - spot, 2) if spot else None
    meta['provider'] = prov.code
    with store.transaction() as db:
        snap = store_snapshot(db, actor, underlying, expiry, now, prov.code, account_id, spot, rows, meta)
        fr = freshness(db, underlying, now, now)
        code = db.execute('SELECT code FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone() if account_id else None
    return {**snap, 'cached': False, 'account_code': code['code'] if code else None, 'freshness': fr}


def _stored(last: dict, underlying: str, expiry: date, now: datetime, min_age: int = 30) -> dict:
    with store.transaction('read') as db:
        spec = rules.contract_spec(db, underlying, expiry, now.date())
        fr = freshness(db, underlying, last['taken_at'], now, max(LIVE_S, 2 * min_age))
        code = db.execute('SELECT code FROM cfg_accounts WHERE id=%s', (str(last['account_id']),)).fetchone() if last.get('account_id') else None
    return {'id': str(last['id']), 'underlying': underlying, 'expiry': expiry, 'taken_at': last['taken_at'], 'source': last['source'], 'spot': _f(last['spot']),
            'rows': last['rows'], 'meta': {'forward': _f(last['forward'])}, 'intel': last['intel'], 'spec': spec, 'cached': True,
            'account_id': _u(last.get('account_id')), 'account_code': code['code'] if code else None, 'freshness': fr}


def sources(db) -> list[dict]:
    """1.42.0: this organisation's accounts that can read an option chain, in the organisation's chosen order
    (Access › Settings › Trading & screens › option-chain sources), with the provider and whether today's login is valid.
    Accounts with no chain provider are left out; planned providers are listed as not readable, with the reason."""
    from . import providers
    rs = db.execute("""SELECT a.id, a.code, a.tenant_id, c.platform, c.environment, c.settings->>'api_base_url' AS api_base, t.expires_at
                         FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                         LEFT JOIN cfg_session_tokens t ON t.account_id=a.id
                         WHERE a.status IS DISTINCT FROM 'ARCHIVED' ORDER BY a.code""").fetchall()
    t = db.execute("SELECT settings FROM org_tenants WHERE id = NULLIF(current_setting('corei.tenant_id', true), '')::uuid").fetchone()
    order = [str(x) for x in ((t['settings'] or {}).get('oc_sources') or [])] if t else []
    now = datetime.now(timezone.utc)
    out = []
    for r in rs:
        code = providers.code_for(r['api_base'])
        if not code:
            continue
        built = code in providers.BUILT
        login_ok = bool(r['expires_at'] and r['expires_at'] > now)
        why = (None if built and login_ok else
               f"{providers.PLANNED[code]['label']} is planned: its option-chain adapter is not built yet." if code in providers.PLANNED else
               'Broker login needed today (Setup › Accounts › this account › Log in at broker).' if built else 'No option-chain provider.')
        out.append({'account_id': str(r['id']), 'account_code': r['code'], 'provider': code, 'environment': r['environment'],
                    'built': built, 'login_ok': login_ok, 'login_expires_at': r['expires_at'], 'can_read': built, 'ready': built and login_ok, 'why': why})
    rank = {a: i for i, a in enumerate(order)}
    out.sort(key=lambda s: (rank.get(s['account_id'], len(rank)), not s['ready'], s['account_code']))
    return out


VIX_FOR = {'NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50'}


def term(db, underlying: str, today: date) -> list[dict]:
    """The newest read of each live expiry: the volatility term structure and how positioning differs across expiries.
    1.42.0: each row says whether it is from the same IST day as the newest read (same_day); older rows are kept, marked."""
    rs = db.execute("""SELECT DISTINCT ON (expiry) expiry, taken_at, spot, source, metrics FROM oc_snapshots WHERE underlying=%s AND expiry >= %s
                       ORDER BY expiry, taken_at DESC""", (underlying, today)).fetchall()
    keys = ('atm_iv', 'straddle', 'move_1sd', 'pcr_oi', 'max_pain', 'call_wall', 'put_wall', 'gamma_flip', 'vix', 'score')
    newest = max((r['taken_at'] for r in rs), default=None)
    day = newest.astimezone(om.IST).date() if newest else None
    return [{'expiry': r['expiry'], 'days': (r['expiry'] - today).days, 'taken_at': r['taken_at'], 'spot': r['spot'], 'source': r['source'],
             'same_day': r['taken_at'].astimezone(om.IST).date() == day, **{k: (r['metrics'] or {}).get(k) for k in keys}} for r in rs]


def latest(db, underlying: str, expiry: date) -> dict | None:
    return _latest(db, underlying, expiry)


def levels_for(db, symbol: str, instrument: dict | None = None, max_age_min: int = 30) -> dict | None:
    """The newest snapshot's levels for the underlying a symbol stands for, if it is younger than max_age_min minutes."""
    ul = rules.underlying_of(db, symbol, instrument)
    if not ul:
        return None
    r = db.execute("""SELECT underlying, expiry, taken_at, intel FROM oc_snapshots WHERE underlying=%s AND expiry >= %s
                      ORDER BY taken_at DESC, expiry LIMIT 1""", (ul, datetime.now(timezone.utc).date())).fetchone()
    if not r or r['taken_at'] < datetime.now(timezone.utc) - timedelta(minutes=max_age_min):
        return {'underlying': ul, 'stale': True, 'taken_at': r['taken_at'] if r else None}
    return {'underlying': ul, 'expiry': r['expiry'], 'taken_at': r['taken_at'], 'levels': (r['intel'] or {}).get('levels'), 'metrics': (r['intel'] or {}).get('metrics'),
            'regime': (r['intel'] or {}).get('regime'), 'score': (r['intel'] or {}).get('score'), 'stale': False}


def prune(db, keep_days: int = 30, now: datetime | None = None) -> int:
    """Empty the per-strike rows of reads older than keep_days (metrics, intelligence and levels stay). The table trigger allows
    exactly this change, once per read; the count is audited by the caller."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=keep_days)
    r = db.execute("""UPDATE oc_snapshots SET rows='[]'::jsonb, rows_pruned=true
                      WHERE taken_at < %s AND NOT rows_pruned AND id NOT IN (SELECT snapshot_id FROM oc_plans)""", (cutoff,))
    return r.rowcount or 0


def intraday(db, underlying: str, expiry: date, strikes: list[float], since: datetime, limit: int = 800) -> list[dict]:
    """Per stored read of one expiry: spot, future, ATM, ATM straddle, PCR, max pain, walls, and the OI of chosen strikes — the
    straddle chart, PCR / max-pain drift and multi-strike OI over time, all from reads already stored."""
    rs = db.execute("""SELECT taken_at, spot, metrics, rows, rows_pruned FROM oc_snapshots WHERE underlying=%s AND expiry=%s AND taken_at >= %s
                       ORDER BY taken_at LIMIT %s""", (underlying, expiry, since, limit)).fetchall()
    out = []
    for r in rs:
        m = r['metrics'] or {}
        by_k = {x['strike']: x for x in (r['rows'] or [])}
        pick = {}
        for k in strikes:
            x = by_k.get(k)
            if x:
                pick[str(k)] = {'ce_oi': (x.get('ce') or {}).get('oi'), 'pe_oi': (x.get('pe') or {}).get('oi'),
                                'ce_ltp': (x.get('ce') or {}).get('ltp'), 'pe_ltp': (x.get('pe') or {}).get('ltp')}
        out.append({'taken_at': r['taken_at'], 'spot': _f(r['spot']), **{k: m.get(k) for k in
                    ('future', 'basis', 'atm', 'straddle', 'pcr_oi', 'pcr_near', 'max_pain', 'call_wall', 'put_wall', 'gamma_flip', 'atm_iv', 'vix', 'score')},
                    'strikes': pick, 'pruned': r['rows_pruned']})
    return out

