"""F&O data providers (release 0.91.0): one interface for every Indian broker's option data.

Why it exists: COREI reads option chains, contract masters and quotes from a broker. Upstox is built; Zerodha (Kite
Connect), Angel One (SmartAPI), Dhan (DhanHQ), Fyers, ICICI (Breeze), Kotak Neo and others follow. Each has its own
endpoints, keys and limits; the desk, the intelligence and the risk checks must not care which one answered.
Purpose: Provider (chain, contracts, ltp, index key, VIX key), the registry of built and planned providers with their
declared capabilities, and for_account() — the provider of an account, chosen from the account's connection.
Responsibilities: translate one broker's payloads into COREI's chain rows and contract rows; say plainly when a broker is
planned but not built, or lacks a capability (no silent fall-back to another broker).
Must never: place orders (orders stay in trading.brokers / the OMS), keep or log a token, or hide which source answered.
Dependencies: fno.chain (row normaliser), fno.rules (contract parser), trading.brokers (Upstox session), adapters (broker
presets). Consumers: fno.chain.read, fno.rules.sync_contracts, fno.scheduler, oc_api (/providers).
Architectural position: adapter boundary between external broker APIs and the F&O domain (Stage 1 for derivatives).
"""
from __future__ import annotations

from urllib.parse import urlparse

from fastapi import HTTPException

CAPS = ('chain', 'contracts', 'ltp', 'vix', 'futures', 'stream', 'greeks', 'orders')


class Provider:
    code = 'BASE'
    label = 'Provider'
    status = 'PLANNED'
    capabilities: dict[str, bool] = {}
    note = ''

    def chain(self, underlying: str, expiry) -> tuple[list[dict], float | None]:
        raise HTTPException(409, f'{self.label} option chains are not built yet.')

    def contracts(self, underlying: str, today) -> list[dict]:
        raise HTTPException(409, f'{self.label} contract masters are not built yet.')

    def ltp(self, keys: list[str]) -> dict[str, float]:
        return {}

    def index_key(self, underlying: str) -> str | None:
        return None

    vix_key: str | None = None


class Upstox(Provider):
    code, label, status = 'UPSTOX', 'Upstox API', 'BUILT'
    capabilities = {'chain': True, 'contracts': True, 'ltp': True, 'vix': True, 'futures': True, 'stream': False, 'greeks': True, 'orders': True}
    note = ('REST chain, contract master and LTP. The V3 WebSocket feeds the market-data collector (1.20.0); the option chain '
            'is not streamed per strike yet.')
    INDEX_KEYS = {'NIFTY': 'NSE_INDEX|Nifty 50', 'BANKNIFTY': 'NSE_INDEX|Nifty Bank', 'FINNIFTY': 'NSE_INDEX|Nifty Fin Service',
                  'MIDCPNIFTY': 'NSE_INDEX|NIFTY MID SELECT', 'NIFTYNXT50': 'NSE_INDEX|Nifty Next 50', 'SENSEX': 'BSE_INDEX|SENSEX',
                  'BANKEX': 'BSE_INDEX|BANKEX', 'SENSEX50': 'BSE_INDEX|SNSX50'}
    vix_key = 'NSE_INDEX|India VIX'

    def __init__(self, fetch):
        self.fetch = fetch   # fetch(path, params) -> the response's data

    def index_key(self, underlying: str) -> str | None:
        return self.INDEX_KEYS.get(underlying)

    def chain(self, underlying, expiry):
        from .chain import normalize_upstox
        key = self.index_key(underlying) or _contract_key(underlying)
        if not key:
            raise HTTPException(422, f'No instrument key is known for {underlying}; sync its contracts first.')
        try:
            payload = self.fetch('/v2/option/chain', {'instrument_key': key, 'expiry_date': expiry.isoformat()})
        except Exception as e:  # noqa: BLE001 - the broker said no: say why
            raise HTTPException(502, f'The broker did not return the chain: {e}') from None
        return normalize_upstox(payload if isinstance(payload, list) else [])

    def contracts(self, underlying, today):
        from .rules import parse_contracts
        key = self.index_key(underlying) or _contract_key(underlying)
        if not key:
            raise HTTPException(422, f'No instrument key is known for {underlying}; it is synced once an index key or a listed contract exists.')
        try:
            items = self.fetch('/v2/option/contract', {'instrument_key': key})
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f'The broker did not list contracts: {e}') from None
        return parse_contracts(items if isinstance(items, list) else [], 'UPSTOX', today)

    def ltp(self, keys):
        keys = [k for k in keys if k]
        if not keys:
            return {}
        try:
            d = self.fetch('/v2/market-quote/ltp', {'instrument_key': ','.join(keys)})
        except Exception:  # noqa: BLE001 - a missing quote never stops a chain read
            return {}
        out = {}
        for k, v in (d.items() if isinstance(d, dict) else []):
            if isinstance(v, dict) and v.get('last_price') is not None:
                token = v.get('instrument_token') or k.replace(':', '|', 1)
                try:
                    out[token] = float(v['last_price'])
                except (TypeError, ValueError):
                    pass
        return out


def _contract_key(underlying: str) -> str | None:
    from .. import config_store as store
    with store.transaction('read') as db:
        r = db.execute('SELECT underlying_key FROM fno_contracts WHERE underlying=%s AND underlying_key IS NOT NULL LIMIT 1', (underlying,)).fetchone()
    return r['underlying_key'] if r else None


BUILT: dict[str, type[Provider]] = {'UPSTOX': Upstox}
# Declared for the next brokers (from their public API documentation); each is verified when its adapter is built.
PLANNED: dict[str, dict] = {
    'ZERODHA': {'label': 'Zerodha Kite Connect', 'capabilities': {'chain': False, 'contracts': True, 'ltp': True, 'vix': True, 'futures': True, 'stream': True, 'greeks': False, 'orders': True},
                'note': 'Kite has no chain endpoint: the chain is built from the instrument dump and quotes; greeks by COREI.'},
    'ANGELONE': {'label': 'Angel One SmartAPI', 'capabilities': {'chain': False, 'contracts': True, 'ltp': True, 'vix': True, 'futures': True, 'stream': True, 'greeks': True, 'orders': True},
                 'note': 'Scrip master + quotes; option greeks endpoint.'},
    'DHAN': {'label': 'DhanHQ', 'capabilities': {'chain': True, 'contracts': True, 'ltp': True, 'vix': True, 'futures': True, 'stream': True, 'greeks': True, 'orders': True},
             'note': 'Option chain with greeks endpoint.'},
    'FYERS': {'label': 'Fyers API v3', 'capabilities': {'chain': True, 'contracts': True, 'ltp': True, 'vix': True, 'futures': True, 'stream': True, 'greeks': False, 'orders': True},
              'note': 'Option chain endpoint; greeks by COREI.'},
    'ICICI': {'label': 'ICICI Direct Breeze', 'capabilities': {'chain': True, 'contracts': True, 'ltp': True, 'vix': True, 'futures': True, 'stream': True, 'greeks': False, 'orders': True}, 'note': ''},
    'KOTAK': {'label': 'Kotak Neo', 'capabilities': {'chain': False, 'contracts': True, 'ltp': True, 'vix': True, 'futures': True, 'stream': True, 'greeks': False, 'orders': True}, 'note': ''},
}
HOSTS = {'upstox.com': 'UPSTOX', 'kite.trade': 'ZERODHA', 'zerodha.com': 'ZERODHA', 'angelone.in': 'ANGELONE', 'angelbroking.com': 'ANGELONE',
         'dhan.co': 'DHAN', 'fyers.in': 'FYERS', 'icicidirect.com': 'ICICI', 'kotaksecurities.com': 'KOTAK'}


def code_for(api_base: str | None) -> str | None:
    host = (urlparse(api_base or '').hostname or '').lower()
    return next((c for h, c in HOSTS.items() if host == h or host.endswith('.' + h)), None)


def catalogue() -> list[dict]:
    out = [{'code': c, 'label': p.label, 'status': p.status, 'capabilities': p.capabilities, 'note': p.note} for c, p in BUILT.items()]
    import importlib.util   # 1.1.0: optional pieces are reported, never assumed — the V3 stream decodes protobuf frames
    try:   # find_spec of a sub-module raises when the parent package ('google') is absent
        pb = importlib.util.find_spec('google.protobuf') is not None
    except ModuleNotFoundError:
        pb = False
    for x in out:
        if x['code'] == 'UPSTOX':
            x['optional'] = {'stream_v3': {'ready': False, 'protobuf_installed': pb,
                                           'note': ('The V3 stream is decoded in COREI itself (1.20.0, no protobuf package needed) and '
                                                    'feeds the market-data collector; the option chain is still read by REST, not streamed '
                                                    'per strike')}}
    out += [{'code': c, 'status': 'PLANNED', **v} for c, v in PLANNED.items()]
    return out


def for_account(account_id, actor: str, purpose: str) -> Provider:
    """The provider of an account's connection. A planned broker says so; nothing falls back to another broker."""
    from .. import config_store as store
    from ..trading import brokers
    with store.transaction('read') as db:
        r = db.execute("""SELECT c.settings->>'api_base_url' AS api_base, c.platform FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                          WHERE a.id=%s""", (str(account_id),)).fetchone()
    if not r:
        raise HTTPException(404, 'Account not found.')
    code = code_for(r['api_base'])
    if code == 'UPSTOX':
        try:
            client = brokers.Upstox(account_id, actor, purpose)
        except brokers.NotSent as e:
            raise HTTPException(409, str(e)) from None
        return Upstox(lambda path, params: client.call('GET', path, params))
    if code in PLANNED:
        raise HTTPException(409, f"{PLANNED[code]['label']} is planned: its option-chain adapter is not built yet. Choose an Upstox account for now.")
    raise HTTPException(409, f"This account's connection ({r['platform']}) has no option-chain provider. Choose an Indian broker API account.")
