"""Venue transports for crypto exchanges, Interactive Brokers and FIX order routing (1.34.0, DEC-183).

Why it exists: COREI is global and multi-venue — forex and CFDs through MT5, Indian markets through Upstox, and now
crypto exchanges (Binance spot and USDⓈ-M futures, Bybit v5 unified), Interactive Brokers (Client Portal Web API through
the person's own gateway: stocks, options, futures, forex worldwide) and any FIX 4.2 / 4.4 order venue (forex prime
brokers, ECNs, exchanges). Each transport carries a request to the venue and brings back exactly what the venue said,
classified into the three failure kinds the order engine understands.
Purpose: one class per venue with place / cancel / modify / found (what the venue holds under the order's client ID,
in the engine's look-up shape: orders, history_orders, deals, positions) / book (positions, money, working orders,
recent fills, for reconciliation); venue_of(connection) — which venue a connection is (explicit settings.venue, else
the official host); the HTTP and FIX plumbing they share.
Failure classes (as trading.brokers):
  NotSent — certainly nothing reached the venue (no credential, connection refused, logon refused, unsupported).
  Refused — the venue answered no (a definite error code: filters, balance, permissions, unknown symbol).
  Lost    — the request may have reached the venue and no definite answer came back (timeout, 5xx, 429, an
            unrecognised body, a dropped FIX session after the order went out): the order becomes UNKNOWN, is
            found later by its client ID, and is NEVER sent again.
Must never: decide risk or order state (the engine does), resend after Lost, follow redirects, log or return a key,
secret, signature or password, or turn off TLS verification for anything but a gateway on this machine.
Dependencies: config_store.use_credential (keys, logged per use), trading.brokers (failure kinds, accounts),
md.fix_reader (FIX framing and logon). Consumers: trading.adapters (the adapter contract), trading.posttrade.
Architectural position: Stage 7, the last step before the venue.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from .. import config_store as store
from .brokers import Lost, NotSent, Refused, _account

VENUES = ('BINANCE', 'BYBIT', 'IBKR', 'FIX_ORDERS')
BINANCE_HOSTS = {'api.binance.com': 'LIVE', 'api1.binance.com': 'LIVE', 'api2.binance.com': 'LIVE', 'api3.binance.com': 'LIVE',
                 'fapi.binance.com': 'LIVE', 'testnet.binance.vision': 'DEMO', 'testnet.binancefuture.com': 'DEMO',
                 'demo-api.binance.com': 'DEMO', 'demo-fapi.binance.com': 'DEMO'}
BYBIT_HOSTS = {'api.bybit.com': 'LIVE', 'api.bytick.com': 'LIVE', 'api-testnet.bybit.com': 'DEMO', 'api-demo.bybit.com': 'DEMO'}
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')
D = Decimal


def _dec(value) -> Decimal | None:
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _qty(value) -> str:
    d = _dec(value)
    if d is None or d <= 0:
        raise NotSent('INVALID_QUANTITY: a positive quantity is required')
    return format(d.normalize(), 'f')


def _price(value) -> str:
    d = _dec(value)
    if d is None or d <= 0:
        raise NotSent('INVALID_PRICE: a positive price is required for this order type')
    return format(d.normalize(), 'f')


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or '').lower()
    except ValueError:
        return ''


def venue_of(platform: str | None, settings: dict | None, adapter: str | None = None) -> str | None:
    """Which venue a connection is: the explicit settings.venue, else the official API host; FIX with orders on."""
    settings = settings or {}
    explicit = str(settings.get('venue') or '').upper()
    if platform == 'FIX':
        return 'FIX_ORDERS' if (explicit == 'FIX_ORDERS' or settings.get('orders')) else None
    if platform != 'REST_API':
        return None
    if explicit in ('BINANCE', 'BYBIT', 'IBKR'):
        return explicit
    host = _host(str(settings.get('api_base_url') or ''))
    if host in BINANCE_HOSTS:
        return 'BINANCE'
    if host in BYBIT_HOSTS:
        return 'BYBIT'
    return None


def environment_of(venue: str, settings: dict) -> str | None:
    """What the venue host says the environment is (None when the host does not say: IBKR, FIX)."""
    host = _host(str(settings.get('api_base_url') or ''))
    return {'BINANCE': BINANCE_HOSTS, 'BYBIT': BYBIT_HOSTS}.get(venue, {}).get(host)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http(method: str, url: str, headers: dict, body: bytes | None, timeout: float, verify: bool = True) -> tuple[int, Any]:
    """One HTTPS exchange → (status, parsed JSON or raw text). Raises ConnectionRefusedError when nothing was written,
    TimeoutError / OSError otherwise. Tests replace this function (the scripted transport)."""
    handlers: list = [urllib.request.ProxyHandler({}), _NoRedirect()]
    if not verify:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as resp:  # noqa: S310 - official HTTPS origins only
            raw = resp.read(5_000_000)
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw, status = exc.read(200_000), exc.code
        exc.close()
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (ConnectionRefusedError, socket.gaierror, ssl.SSLError)):
            raise ConnectionRefusedError(type(exc.reason).__name__) from None
        raise TimeoutError(type(exc.reason).__name__) from None
    try:
        return status, json.loads(raw or b'null')
    except ValueError:
        return status, raw.decode('utf-8', 'replace')[:500]


class _Http:
    """Shared request plumbing: a fixed official origin, no redirects, failure classification on writes."""
    name = ''

    def __init__(self, account_id, actor: str, purpose: str, *, account: dict | None = None, secret: dict | None = None):
        self.account = account or _account(account_id)
        self.settings = self.account.get('connection_settings') or {}
        self.base = str(self.settings.get('api_base_url') or '').rstrip('/')
        if not self.base.startswith('https://'):
            raise NotSent(f'{self.name}_INVALID_HOST: an https:// API address is required')
        self.timeout = float(self.settings.get('timeout_seconds') or 15)
        self.secret = secret if secret is not None else self._credential(account_id, actor, purpose)

    def _credential(self, account_id, actor, purpose) -> dict:
        try:
            return store.use_credential('accounts', UUID(str(account_id)), actor, purpose)
        except Exception:  # noqa: BLE001 - the account may use the connection's key
            try:
                return store.use_credential('connections', UUID(str(self.account['connection_id'])), actor, purpose)
            except Exception:  # noqa: BLE001
                raise NotSent(f'{self.name}_KEY_MISSING: store an API key and secret on the account or its connection (Setup › credentials)') from None

    def exchange(self, method: str, path: str, headers: dict, body: bytes | None, sending: bool, verify: bool = True) -> tuple[int, Any]:
        try:
            return http(method, self.base + path, headers, body, self.timeout, verify)
        except ConnectionRefusedError as exc:
            raise NotSent(f'{self.name}_UNREACHABLE: {exc}') from None
        except (TimeoutError, OSError) as exc:
            if sending:
                raise Lost(f'{self.name}_NO_ANSWER: {type(exc).__name__}; the order is looked up by its client ID, never sent again') from None
            raise NotSent(f'{self.name}_UNREACHABLE: {type(exc).__name__}') from None


# ---------- Binance (spot and USDⓈ-M futures) ----------

class Binance(_Http):
    """Binance REST: HMAC-SHA256 signed requests (key restricted to this server's IP is recommended)."""
    name = 'BINANCE'
    DEFINITE = re.compile(r'-(1013|1100|1101|1102|1104|1106|1111|1112|1114|1115|1116|1117|1121|2010|2011|2013|2014|2015|2018|2019|2021|2022|4\d{3})$')

    @property
    def futures(self) -> bool:
        return str(self.settings.get('binance_market') or '').upper() == 'USDM' or _host(self.base) in ('fapi.binance.com', 'testnet.binancefuture.com',
                                                                                                         'demo-fapi.binance.com')

    def _p(self, spot: str, fut: str) -> str:
        return fut if self.futures else spot

    def call(self, method: str, path: str, params: dict, sending: bool = False) -> Any:
        q = dict(params) | {'timestamp': str(int(time.time() * 1000)), 'recvWindow': str(int(self.settings.get('recv_window_ms') or 5000))}
        query = urllib.parse.urlencode(q)
        sig = hmac.new(self.secret['api_secret'].encode(), query.encode(), hashlib.sha256).hexdigest()
        status, out = self.exchange(method, f'{path}?{query}&signature={sig}', {'X-MBX-APIKEY': self.secret['api_key'], 'Accept': 'application/json'},
                                    None, sending)
        if status == 200 and isinstance(out, (dict, list)):
            return out
        code = str(out.get('code')) if isinstance(out, dict) else ''
        msg = str(out.get('msg'))[:200] if isinstance(out, dict) else ''
        if sending and (status >= 500 or status in (408, 418, 429) or code == '-1007' or not self.DEFINITE.search(code or 'x')):
            raise Lost(f'BINANCE_UNCERTAIN_{status}{" " + code if code else ""}: look the order up by its client ID')
        if status in (401, 403) or code in ('-2014', '-2015', '-1022'):
            raise Refused(f'BINANCE_AUTH {code}: {msg}')
        raise Refused(f'BINANCE_{status} {code}: {msg}'.strip())

    def place(self, o: dict) -> dict:
        kind = o['order_type']
        p: dict = {'symbol': o['broker_symbol'], 'side': o['side'], 'quantity': _qty(o['quantity']), 'newClientOrderId': o['broker_tag'],
                   'newOrderRespType': 'RESULT' if self.futures else 'FULL'}
        if kind == 'MARKET':
            p['type'] = 'MARKET'
        elif kind == 'LIMIT':
            p |= {'type': 'LIMIT', 'price': _price(o['limit_price']), 'timeInForce': 'IOC' if o.get('time_in_force') == 'IOC' else 'GTC'}
        elif kind == 'STOP':
            p |= {'type': 'STOP_MARKET' if self.futures else 'STOP_LOSS', 'stopPrice': _price(o['stop_price'])}
        else:
            raise NotSent(f'BINANCE_ORDER_TYPE_UNSUPPORTED: {kind}')
        out = self.call('POST', self._p('/api/v3/order', '/fapi/v1/order'), p, sending=True)
        if not isinstance(out, dict) or out.get('clientOrderId') != o['broker_tag'] or not out.get('orderId'):
            raise Lost('BINANCE_ORDER_ID_UNCERTAIN: look the order up by its client ID')
        return {'order_id': str(out['orderId']), 'status': out.get('status')}

    def cancel(self, o: dict) -> dict:
        return self.call('DELETE', self._p('/api/v3/order', '/fapi/v1/order'), {'symbol': o['broker_symbol'], 'origClientOrderId': o['broker_tag']},
                         sending=True)

    def modify(self, o: dict, changes: dict) -> dict:
        if not self.futures or set(changes) - {'limit_price'} or o['order_type'] != 'LIMIT':
            raise NotSent('BINANCE_AMEND_UNSUPPORTED: Binance amends the limit price of USDⓈ-M futures orders only; cancel and place a new order')
        out = self.call('PUT', '/fapi/v1/order', {'symbol': o['broker_symbol'], 'origClientOrderId': o['broker_tag'], 'side': o['side'],
                                                  'quantity': _qty(o['quantity']), 'price': _price(changes['limit_price'])}, sending=True)
        return {'order_id': str(out.get('orderId')), 'price': out.get('price')}

    STATE = {'NEW': 'PLACED', 'PARTIALLY_FILLED': 'PARTIAL', 'PENDING_NEW': 'PLACED', 'FILLED': 'FILLED', 'CANCELED': 'CANCELED',
             'PENDING_CANCEL': 'PLACED', 'REJECTED': 'REJECTED', 'EXPIRED': 'EXPIRED', 'EXPIRED_IN_MATCH': 'EXPIRED'}

    def found(self, o: dict) -> dict:
        out: dict = {'orders': [], 'history_orders': [], 'deals': [], 'positions': []}
        try:
            st = self.call('GET', self._p('/api/v3/order', '/fapi/v1/order'), {'symbol': o['broker_symbol'], 'origClientOrderId': o['broker_tag']})
        except Refused as exc:
            if '-2013' in str(exc):   # Order does not exist: nothing under this client ID
                return out
            raise
        oid = str(st.get('orderId'))
        out['broker_order_id'] = oid
        state = self.STATE.get(str(st.get('status')), 'PLACED')
        row = {'ticket': oid, 'state': state, 'price_open': st.get('price') if st.get('type') == 'LIMIT' else st.get('stopPrice')}
        (out['orders'] if state in ('PLACED', 'PARTIAL') else out['history_orders']).append(row)
        if _dec(st.get('executedQty')) and _dec(st.get('executedQty')) > 0:
            trades = self.call('GET', self._p('/api/v3/myTrades', '/fapi/v1/userTrades'), {'symbol': o['broker_symbol'], 'orderId': oid})
            for t in trades if isinstance(trades, list) else []:
                side = 'BUY' if (t.get('isBuyer') if 'isBuyer' in t else str(t.get('side')).upper() == 'BUY') else 'SELL'
                out['deals'].append({'ticket': str(t.get('id')), 'side': side, 'volume': str(t.get('qty')), 'price': str(t.get('price')),
                                     'time': t.get('time'), 'commission': str(t.get('commission')), 'commission_asset': t.get('commissionAsset')})
        return out

    def book(self) -> dict:
        orders = self.call('GET', self._p('/api/v3/openOrders', '/fapi/v1/openOrders'), {})
        if self.futures:
            acct = self.call('GET', '/fapi/v2/account', {})
            positions = [{'symbol': p['symbol'], 'side': 'BUY' if D(str(p['positionAmt'])) > 0 else 'SELL', 'volume': str(abs(D(str(p['positionAmt'])))),
                          'price_open': str(p.get('entryPrice') or 0), 'profit': str(p.get('unrealizedProfit') or 0), 'magic': None}
                         for p in acct.get('positions') or [] if _dec(p.get('positionAmt'))]
            money = {'balance': str(acct.get('totalWalletBalance')), 'equity': str(acct.get('totalMarginBalance')),
                     'margin_free': str(acct.get('availableBalance'))}
        else:
            acct = self.call('GET', '/api/v3/account', {'omitZeroBalances': 'true'})
            positions = [{'symbol': b['asset'], 'side': 'BUY', 'volume': str(D(str(b['free'])) + D(str(b['locked']))), 'price_open': '0', 'profit': '0',
                          'magic': None} for b in acct.get('balances') or [] if (_dec(b.get('free')) or 0) + (_dec(b.get('locked')) or 0) > 0]
            money = {}
        return {'money': money, 'positions': positions, 'deals': [],
                'orders': [{'ticket': str(x['orderId']), 'symbol': x['symbol'], 'state': self.STATE.get(x.get('status'), 'PLACED'),
                            'comment': x.get('clientOrderId'), 'side': x.get('side'), 'volume_current': str(x.get('origQty')),
                            'price_open': x.get('price')} for x in orders if isinstance(x, dict)]}


# ---------- Bybit v5 (spot, linear, inverse, options) ----------

class Bybit(_Http):
    """Bybit v5 unified API: HMAC-SHA256 over timestamp + key + recv window + payload."""
    name = 'BYBIT'
    UNCERTAIN = {'10000', '10006', '10016', '10019', '170213'}

    @property
    def category(self) -> str:
        return str(self.settings.get('bybit_category') or 'linear').lower()

    def call(self, method: str, path: str, params: dict, sending: bool = False) -> Any:
        ts, window = str(int(time.time() * 1000)), str(int(self.settings.get('recv_window_ms') or 5000))
        if method == 'GET':
            payload, body, path = urllib.parse.urlencode(params), None, path + ('?' + urllib.parse.urlencode(params) if params else '')
        else:
            payload = json.dumps(params, separators=(',', ':'))
            body = payload.encode()
        sig = hmac.new(self.secret['api_secret'].encode(), (ts + self.secret['api_key'] + window + payload).encode(), hashlib.sha256).hexdigest()
        headers = {'X-BAPI-API-KEY': self.secret['api_key'], 'X-BAPI-TIMESTAMP': ts, 'X-BAPI-RECV-WINDOW': window, 'X-BAPI-SIGN': sig,
                   'Content-Type': 'application/json', 'Accept': 'application/json'}
        status, out = self.exchange(method, path, headers, body, sending)
        code = str(out.get('retCode')) if isinstance(out, dict) else ''
        if status == 200 and code == '0':
            return out.get('result') or {}
        msg = str(out.get('retMsg'))[:200] if isinstance(out, dict) else ''
        if sending and (status >= 500 or status in (408, 429) or code in self.UNCERTAIN or not code):
            raise Lost(f'BYBIT_UNCERTAIN_{status}{" " + code if code else ""}: look the order up by its client ID')
        raise Refused(f'BYBIT_{code or status}: {msg}')

    def place(self, o: dict) -> dict:
        kind = o['order_type']
        p: dict = {'category': self.category, 'symbol': o['broker_symbol'], 'side': 'Buy' if o['side'] == 'BUY' else 'Sell',
                   'qty': _qty(o['quantity']), 'orderLinkId': o['broker_tag']}
        if kind == 'MARKET':
            p['orderType'] = 'Market'
        elif kind == 'LIMIT':
            p |= {'orderType': 'Limit', 'price': _price(o['limit_price']), 'timeInForce': 'IOC' if o.get('time_in_force') == 'IOC' else 'GTC'}
        elif kind == 'STOP':
            stop = D(_price(o['stop_price']))
            p |= {'orderType': 'Market', 'triggerPrice': format(stop.normalize(), 'f'), 'triggerDirection': 1 if o['side'] == 'BUY' else 2}
        else:
            raise NotSent(f'BYBIT_ORDER_TYPE_UNSUPPORTED: {kind}')
        out = self.call('POST', '/v5/order/create', p, sending=True)
        if out.get('orderLinkId') != o['broker_tag'] or not out.get('orderId'):
            raise Lost('BYBIT_ORDER_ID_UNCERTAIN: look the order up by its client ID')
        return {'order_id': str(out['orderId'])}

    def cancel(self, o: dict) -> dict:
        return self.call('POST', '/v5/order/cancel', {'category': self.category, 'symbol': o['broker_symbol'], 'orderLinkId': o['broker_tag']}, sending=True)

    def modify(self, o: dict, changes: dict) -> dict:
        if set(changes) - {'limit_price', 'stop_price', 'quantity'}:
            raise NotSent('BYBIT_AMEND_FIELDS: Bybit amends price, trigger price and quantity')
        p = {'category': self.category, 'symbol': o['broker_symbol'], 'orderLinkId': o['broker_tag']}
        if 'limit_price' in changes:
            p['price'] = _price(changes['limit_price'])
        if 'stop_price' in changes:
            p['triggerPrice'] = _price(changes['stop_price'])
        if 'quantity' in changes:
            p['qty'] = _qty(changes['quantity'])
        out = self.call('POST', '/v5/order/amend', p, sending=True)
        return {'order_id': str(out.get('orderId'))}

    STATE = {'New': 'PLACED', 'PartiallyFilled': 'PARTIAL', 'Untriggered': 'PLACED', 'Created': 'PLACED', 'Active': 'PLACED',
             'Triggered': 'PLACED', 'Filled': 'FILLED', 'Cancelled': 'CANCELED', 'PartiallyFilledCanceled': 'CANCELED', 'Rejected': 'REJECTED',
             'Deactivated': 'CANCELED'}

    def found(self, o: dict) -> dict:
        out: dict = {'orders': [], 'history_orders': [], 'deals': [], 'positions': []}
        q = {'category': self.category, 'symbol': o['broker_symbol'], 'orderLinkId': o['broker_tag']}
        rows = (self.call('GET', '/v5/order/realtime', q).get('list') or []) or (self.call('GET', '/v5/order/history', q).get('list') or [])
        if not rows:
            return out
        st = rows[0]
        oid = str(st.get('orderId'))
        out['broker_order_id'] = oid
        state = self.STATE.get(str(st.get('orderStatus')), 'PLACED')
        row = {'ticket': oid, 'state': state, 'price_open': st.get('price') if st.get('orderType') == 'Limit' else st.get('triggerPrice')}
        (out['orders'] if state in ('PLACED', 'PARTIAL') else out['history_orders']).append(row)
        if (_dec(st.get('cumExecQty')) or 0) > 0:
            for t in self.call('GET', '/v5/execution/list', {'category': self.category, 'symbol': o['broker_symbol'], 'orderId': oid}).get('list') or []:
                out['deals'].append({'ticket': str(t.get('execId')), 'side': str(t.get('side')).upper(), 'volume': str(t.get('execQty')),
                                     'price': str(t.get('execPrice')), 'time': t.get('execTime'), 'commission': str(t.get('execFee'))})
        return out

    def book(self) -> dict:
        orders = self.call('GET', '/v5/order/realtime', {'category': self.category, 'settleCoin': 'USDT'} if self.category in ('linear',) else
                           {'category': self.category}).get('list') or []
        positions = []
        if self.category in ('linear', 'inverse'):
            for p in self.call('GET', '/v5/position/list', {'category': self.category, 'settleCoin': 'USDT'}).get('list') or []:
                if _dec(p.get('size')):
                    positions.append({'symbol': p['symbol'], 'side': 'BUY' if p.get('side') == 'Buy' else 'SELL', 'volume': str(p.get('size')),
                                      'price_open': str(p.get('avgPrice') or 0), 'profit': str(p.get('unrealisedPnl') or 0), 'magic': None})
        wallet = (self.call('GET', '/v5/account/wallet-balance', {'accountType': 'UNIFIED'}).get('list') or [{}])[0]
        return {'money': {'equity': str(wallet.get('totalEquity')), 'margin_free': str(wallet.get('totalAvailableBalance'))}, 'positions': positions,
                'deals': [], 'orders': [{'ticket': str(x['orderId']), 'symbol': x['symbol'], 'state': self.STATE.get(x.get('orderStatus'), 'PLACED'),
                                         'comment': x.get('orderLinkId'), 'side': str(x.get('side')).upper(), 'volume_current': str(x.get('leavesQty')),
                                         'price_open': x.get('price')} for x in orders]}


# ---------- Interactive Brokers (Client Portal Web API through the person's gateway) ----------

class Ibkr(_Http):
    """IBKR Client Portal Web API. The person signs in to their own Client Portal Gateway (or IBKR's OAuth web API);
    COREI never holds the IBKR password. The account is the IBKR account ID; the broker symbol is the contract ID (conid)."""
    name = 'IBKR'

    def __init__(self, account_id, actor: str, purpose: str, *, account: dict | None = None, secret: dict | None = None):
        super().__init__(account_id, actor, purpose, account=account, secret=secret if secret is not None else {})
        self.verify = bool(self.settings.get('tls_verify', True)) or _host(self.base) not in LOCAL_HOSTS
        self.acct = str(self.account.get('external_account_id') or '')
        if not re.fullmatch(r'[A-Z0-9]{3,20}', self.acct):
            raise NotSent('IBKR_ACCOUNT_ID_REQUIRED: set the IBKR account ID (for example U1234567 or DU1234567) on the account')

    def _credential(self, account_id, actor, purpose) -> dict:
        return {}

    def call(self, method: str, path: str, body: dict | None = None, sending: bool = False) -> Any:
        status, out = self.exchange(method, path, {'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'COREI-OS-MINI/1.0'},
                                    json.dumps(body).encode() if body is not None else None, sending, verify=self.verify)
        if status == 401:
            raise (Lost if sending else NotSent)('IBKR_SESSION_NOT_AUTHENTICATED: sign in to the Client Portal Gateway')
        if status == 200 and not (isinstance(out, dict) and out.get('error')):
            return out
        msg = str(out.get('error'))[:200] if isinstance(out, dict) else str(out)[:200]
        if sending and (status >= 500 or status in (408, 429) or status == 200):
            raise Lost(f'IBKR_UNCERTAIN_{status}: {msg}; look the order up by its client ID')
        raise Refused(f'IBKR_{status}: {msg}')

    def ready(self) -> None:
        st = self.call('POST', '/iserver/auth/status')
        if not (isinstance(st, dict) and st.get('authenticated') and st.get('connected', True)):
            raise NotSent('IBKR_SESSION_NOT_AUTHENTICATED: sign in to the Client Portal Gateway (brokerage session)')

    def place(self, o: dict) -> dict:
        if not re.fullmatch(r'[0-9]{1,12}', str(o['broker_symbol'])):
            raise NotSent('IBKR_CONID_REQUIRED: map the instrument to its IBKR contract ID (conid)')
        self.ready()
        kind = {'MARKET': 'MKT', 'LIMIT': 'LMT', 'STOP': 'STP'}.get(o['order_type'])
        if not kind:
            raise NotSent(f"IBKR_ORDER_TYPE_UNSUPPORTED: {o['order_type']}")
        order: dict = {'conid': int(o['broker_symbol']), 'orderType': kind, 'side': o['side'], 'quantity': float(D(_qty(o['quantity']))),
                       'tif': 'IOC' if o.get('time_in_force') == 'IOC' else str(self.settings.get('ibkr_tif') or 'DAY'), 'cOID': o['broker_tag']}
        if kind == 'LMT':
            order['price'] = float(D(_price(o['limit_price'])))
        if kind == 'STP':
            order['auxPrice'] = float(D(_price(o['stop_price'])))
        out = self.call('POST', f'/iserver/account/{self.acct}/orders', {'orders': [order]}, sending=True)
        allowed = set(self.settings.get('ibkr_confirm_ids') or [])
        for _ in range(3):   # IBKR may ask to confirm a warning: only the message IDs the account lists are confirmed
            first = out[0] if isinstance(out, list) and out else out
            if isinstance(first, dict) and first.get('order_id'):
                return {'order_id': str(first['order_id']), 'status': first.get('order_status')}
            if isinstance(first, dict) and first.get('id') and first.get('message'):
                ids = set(first.get('messageIds') or [])
                if not ids or not ids <= allowed:
                    raise NotSent(f"IBKR_CONFIRMATION_REQUIRED: {'; '.join(map(str, first['message']))[:300]} (not confirmed; nothing was placed)")
                out = self.call('POST', f"/iserver/reply/{first['id']}", {'confirmed': True}, sending=True)
                continue
            break
        raise Lost('IBKR_ORDER_ID_UNCERTAIN: look the order up by its client ID')

    def cancel(self, o: dict) -> dict:
        if not o.get('broker_order_id'):
            raise NotSent('IBKR_ORDER_ID_REQUIRED')
        return self.call('DELETE', f"/iserver/account/{self.acct}/order/{o['broker_order_id']}", sending=True)

    def modify(self, o: dict, changes: dict) -> dict:
        if not o.get('broker_order_id') or set(changes) - {'limit_price', 'stop_price', 'quantity'}:
            raise NotSent('IBKR_AMEND_FIELDS: IBKR amends price, stop price and quantity of a working order')
        kind = {'MARKET': 'MKT', 'LIMIT': 'LMT', 'STOP': 'STP'}[o['order_type']]
        body: dict = {'conid': int(o['broker_symbol']), 'orderType': kind, 'side': o['side'],
                      'quantity': float(D(_qty(changes.get('quantity', o['quantity'])))), 'tif': str(self.settings.get('ibkr_tif') or 'DAY')}
        if kind == 'LMT':
            body['price'] = float(D(_price(changes.get('limit_price', o.get('limit_price')))))
        if kind == 'STP':
            body['auxPrice'] = float(D(_price(changes.get('stop_price', o.get('stop_price')))))
        out = self.call('POST', f"/iserver/account/{self.acct}/order/{o['broker_order_id']}", body, sending=True)
        return {'reply': out if isinstance(out, (dict, list)) else str(out)}

    STATE = {'PendingSubmit': 'PLACED', 'PreSubmitted': 'PLACED', 'Submitted': 'PLACED', 'Filled': 'FILLED', 'Cancelled': 'CANCELED',
             'PendingCancel': 'PLACED', 'Inactive': 'REJECTED', 'ApiCancelled': 'CANCELED'}

    def found(self, o: dict) -> dict:
        out: dict = {'orders': [], 'history_orders': [], 'deals': [], 'positions': []}
        live = self.call('GET', '/iserver/account/orders?force=true')
        rows = [r for r in (live.get('orders') or [] if isinstance(live, dict) else []) if str(r.get('order_ref')) == o['broker_tag']]
        if rows:
            st = rows[0]
            oid = str(st.get('orderId'))
            out['broker_order_id'] = oid
            state = self.STATE.get(str(st.get('status')), 'PLACED')
            if state == 'PLACED' and (_dec(st.get('filledQuantity')) or 0) > 0:
                state = 'PARTIAL'
            row = {'ticket': oid, 'state': state, 'price_open': st.get('price')}
            (out['orders'] if state in ('PLACED', 'PARTIAL') else out['history_orders']).append(row)
        trades = self.call('GET', '/iserver/account/trades?days=7')
        for t in trades if isinstance(trades, list) else []:
            if str(t.get('order_ref')) != o['broker_tag']:
                continue
            out.setdefault('broker_order_id', str(t.get('order_id')))
            out['deals'].append({'ticket': str(t.get('execution_id')), 'side': 'BUY' if str(t.get('side')).upper() in ('B', 'BUY', 'BOT') else 'SELL',
                                 'volume': str(t.get('size')), 'price': str(t.get('price')), 'time': t.get('trade_time_r') or t.get('trade_time'),
                                 'commission': str(t.get('commission'))})
        return out

    def book(self) -> dict:
        self.ready()
        positions = self.call('GET', f'/portfolio/{self.acct}/positions/0')
        summary = self.call('GET', f'/portfolio/{self.acct}/summary')
        live = self.call('GET', '/iserver/account/orders?force=true')

        def amount(key):
            v = (summary or {}).get(key) or {}
            return str(v.get('amount')) if isinstance(v, dict) and v.get('amount') is not None else None
        return {'money': {k: v for k, v in (('equity', amount('netliquidation')), ('margin', amount('initmarginreq')),
                                               ('margin_free', amount('availablefunds')), ('balance', amount('totalcashvalue'))) if v is not None},
                'positions': [{'symbol': str(p.get('conid')), 'side': 'BUY' if (_dec(p.get('position')) or 0) > 0 else 'SELL',
                               'volume': str(abs(_dec(p.get('position')) or 0)), 'price_open': str(p.get('avgCost') or 0),
                               'profit': str(p.get('unrealizedPnl') or 0), 'magic': None} for p in positions or [] if _dec(p.get('position'))],
                'deals': [],
                'orders': [{'ticket': str(r.get('orderId')), 'symbol': str(r.get('conid')), 'state': self.STATE.get(str(r.get('status')), 'PLACED'),
                            'comment': r.get('order_ref'), 'side': r.get('side'), 'volume_current': str(r.get('remainingQuantity')),
                            'price_open': r.get('price')} for r in (live.get('orders') or [] if isinstance(live, dict) else [])]}


# ---------- FIX 4.2 / 4.4 order routing ----------

class FixOrders:
    """A FIX order session per action: Logon (ResetSeqNumFlag) → the request → the venue's ExecutionReport → Logout.
    Messages: NewOrderSingle D, OrderCancelRequest F, OrderCancelReplaceRequest G, OrderStatusRequest H,
    ExecutionReport 8, OrderCancelReject 9, Reject 3, BusinessMessageReject j. The client order ID (ClOrdID 11) is the
    order's tag; cumulative quantity (14) and average price (6) become fills of the difference, each once."""
    name = 'FIX_ORDERS'

    def __init__(self, account_id, actor: str, purpose: str, *, account: dict | None = None, secret: dict | None = None, session_factory=None):
        self.account = account or _account(account_id)
        fix = self.account.get('connection_settings') or {}
        self.request = {'host': fix.get('host'), 'port': fix.get('port'), 'tls': fix.get('tls', True),
                        'tls_verify': fix.get('tls_verify', True), 'begin_string': fix.get('begin_string') or 'FIX.4.4',
                        'sender_comp_id': fix.get('sender_comp_id'), 'target_comp_id': fix.get('target_comp_id'),
                        'sender_sub_id': fix.get('sender_sub_id'), 'target_sub_id': fix.get('target_sub_id'),
                        'heartbeat_seconds': fix.get('heartbeat_seconds') or 30, 'reset_seq_on_logon': True,
                        'timeout_seconds': fix.get('timeout_seconds') or 15}
        if not (self.request['host'] and self.request['port'] and self.request['sender_comp_id'] and self.request['target_comp_id']):
            raise NotSent('FIX_SESSION_INCOMPLETE: host, port, SenderCompID and TargetCompID are required (Setup › connection)')
        if secret is None and fix.get('login_required', True):
            try:
                secret = store.use_credential('connections', UUID(str(self.account['connection_id'])), actor, purpose)
            except Exception:  # noqa: BLE001 - venues that authenticate by IP and CompIDs need none
                secret = {}
        self.request |= {k: v for k, v in (secret or {}).items() if k in ('username', 'password')}
        self.fix = fix
        self.fix_account = str(self.account.get('external_account_id') or '')
        self.factory = session_factory

    def _session(self):
        from ..md import fix_reader
        return (self.factory or fix_reader.Session)(self.request)

    def _exchange(self, msg_type: str, fields: list[tuple[int, str]], clordid: str, sending: bool) -> list[dict]:
        """Log on, send one request, collect the venue's answers about this ClOrdID until a definite one arrives."""
        from ..md import fix_reader
        s = self._session()
        try:
            try:
                s.connect()
                s.logon()
            except (OSError, fix_reader.Refused, TimeoutError, ConnectionError) as exc:
                raise NotSent(f'FIX_LOGON_FAILED: {str(exc)[:200]}') from None
            try:
                s.send(msg_type, fields)
            except OSError as exc:   # the socket may have taken part of the message: uncertain
                raise (Lost if sending else NotSent)(f'FIX_SEND_FAILED: {type(exc).__name__}') from None
            answers: list[dict] = []
            deadline = time.monotonic() + float(self.request['timeout_seconds'])
            while time.monotonic() < deadline:
                try:
                    batch = s.receive(1.0)
                except (OSError, ConnectionError) as exc:
                    if answers:
                        return answers
                    raise (Lost if sending else NotSent)(f'FIX_DISCONNECTED: {type(exc).__name__}; the order is looked up by its ClOrdID') from None
                for m in batch:
                    d = dict(m)
                    kind = d.get(35)
                    if kind in ('8', '9') and d.get(11) in (clordid, None) or (kind == '9' and d.get(41) == clordid):
                        answers.append(d)
                    elif kind in ('3', 'j'):
                        raise Refused(f"FIX_REJECT: {d.get(58) or d.get(380) or d.get(373) or 'rejected'}")
                    elif kind == '1':
                        s.send('0', [(112, d.get(112, ''))])
                if answers and self._definite(answers[-1], msg_type):
                    return answers
            if answers:
                return answers
            raise (Lost if sending else NotSent)('FIX_NO_EXECUTION_REPORT: no answer before the timeout; looked up by its ClOrdID, never sent again')
        finally:
            try:
                s.logout()
            finally:
                s.close()

    @staticmethod
    def _definite(d: dict, msg_type: str) -> bool:
        if d.get(35) == '9':
            return True
        if msg_type == 'H':
            return d.get(150) == 'I' or d.get(39) is not None
        return d.get(39) not in ('A', 'E', '6', None)   # pending new / replace / cancel are not yet definite

    def _common(self, o: dict) -> list[tuple[int, str]]:
        f = [(55, str(o['broker_symbol'])), (54, '1' if o['side'] == 'BUY' else '2')]
        if self.fix_account:
            f.insert(0, (1, self.fix_account))
        if self.fix.get('security_exchange'):
            f.append((207, str(self.fix['security_exchange'])))
        return f

    def place(self, o: dict) -> dict:
        kind = {'MARKET': '1', 'LIMIT': '2', 'STOP': '3'}.get(o['order_type'])
        if not kind:
            raise NotSent(f"FIX_ORDER_TYPE_UNSUPPORTED: {o['order_type']}")
        from ..md.fix_reader import utc_stamp
        fields = [(11, o['broker_tag']), *self._common(o), (60, utc_stamp()), (38, _qty(o['quantity'])), (40, kind),
                  (59, '3' if o.get('time_in_force') == 'IOC' else str(self.fix.get('time_in_force') or '0'))]
        if self.request['begin_string'] == 'FIX.4.2':
            fields.append((21, '1'))
        if kind == '2':
            fields.append((44, _price(o['limit_price'])))
        if kind == '3':
            fields.append((99, _price(o['stop_price'])))
        answers = self._exchange('D', fields, o['broker_tag'], sending=True)
        last = answers[-1]
        if last.get(39) == '8' or last.get(150) == '8':
            raise Refused(f"FIX_ORDER_REJECTED: {last.get(58) or last.get(103) or 'rejected'}")
        return {'order_id': last.get(37), 'reports': answers}

    def cancel(self, o: dict) -> dict:
        from ..md.fix_reader import utc_stamp
        cid = f"{o['broker_tag'][:12]}X{int(time.time()) % 10**7}"
        fields = [(11, cid), (41, o['broker_tag']), *self._common(o), (60, utc_stamp()), (38, _qty(o['quantity']))]
        if o.get('broker_order_id'):
            fields.append((37, o['broker_order_id']))
        answers = self._exchange('F', fields, cid, sending=True)
        if answers[-1].get(35) == '9':
            raise Refused(f"FIX_CANCEL_REJECTED: {answers[-1].get(58) or answers[-1].get(102) or 'rejected'}")
        return {'reports': answers}

    def modify(self, o: dict, changes: dict) -> dict:
        if set(changes) - {'limit_price', 'stop_price', 'quantity'}:
            raise NotSent('FIX_AMEND_FIELDS: price, stop price and quantity')
        from ..md.fix_reader import utc_stamp
        cid = f"{o['broker_tag'][:12]}R{int(time.time()) % 10**7}"
        kind = {'MARKET': '1', 'LIMIT': '2', 'STOP': '3'}[o['order_type']]
        fields = [(11, cid), (41, o['broker_tag']), *self._common(o), (60, utc_stamp()), (38, _qty(changes.get('quantity', o['quantity']))), (40, kind)]
        if kind == '2':
            fields.append((44, _price(changes.get('limit_price', o.get('limit_price')))))
        if kind == '3':
            fields.append((99, _price(changes.get('stop_price', o.get('stop_price')))))
        answers = self._exchange('G', fields, cid, sending=True)
        if answers[-1].get(35) == '9':
            raise Refused(f"FIX_REPLACE_REJECTED: {answers[-1].get(58) or 'rejected'}")
        return {'reports': answers}

    STATE = {'0': 'PLACED', 'A': 'PLACED', '1': 'PARTIAL', '2': 'FILLED', '4': 'CANCELED', '6': 'PLACED', '8': 'REJECTED', 'C': 'EXPIRED',
             '5': 'PLACED', 'E': 'PLACED'}

    def found(self, o: dict) -> dict:
        out: dict = {'orders': [], 'history_orders': [], 'deals': [], 'positions': []}
        fields = [(11, o['broker_tag']), *self._common(o)]
        if o.get('broker_order_id'):
            fields.insert(0, (37, o['broker_order_id']))
        try:
            answers = self._exchange('H', fields, o['broker_tag'], sending=False)
        except Refused as exc:
            if 'unknown' in str(exc).lower():
                return out
            raise
        st = answers[-1]
        if st.get(39) == '8' and 'unknown' in str(st.get(58, '')).lower():
            return out
        oid = st.get(37)
        if oid and oid != 'NONE':
            out['broker_order_id'] = oid
        state = self.STATE.get(str(st.get(39)), 'PLACED')
        row = {'ticket': oid, 'state': state, 'price_open': st.get(44) or st.get(99)}
        (out['orders'] if state in ('PLACED', 'PARTIAL') else out['history_orders']).append(row)
        cum, avg = _dec(st.get(14)) or D(0), _dec(st.get(6)) or D(0)
        done, done_avg = _dec(o.get('filled_qty')) or D(0), _dec(o.get('avg_fill_price')) or D(0)
        if cum > done and avg > 0:   # the difference since COREI's last booked fill, at the price that makes the average right
            delta = cum - done
            px = (avg * cum - done_avg * done) / delta
            out['deals'].append({'ticket': f'{oid or o["broker_tag"]}:{format(cum.normalize(), "f")}', 'side': o['side'],
                                 'volume': format(delta.normalize(), 'f'), 'price': format(px.normalize(), 'f'), 'time': st.get(60)})
        return out

    def book(self) -> dict:
        raise NotSent('FIX_BOOK_UNSUPPORTED: FIX order sessions do not serve a position book here; reconcile with the venue statement (drop copy)')
