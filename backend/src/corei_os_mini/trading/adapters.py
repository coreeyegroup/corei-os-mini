"""The broker adapter contract (S-1.1, release 1.9.0): one boundary between the order engine and every provider.

Why it exists: COREI is multi-provider by design (MT5 brokers through the terminal bridge, Indian brokers through
their APIs, FIX, crypto venues later). Before this module each provider was called its own way from the dispatcher,
the look-up, the cancel and the amendment paths, so adding a provider meant editing all of them and nothing proved
the providers behaved alike. Now every provider is one adapter with the same operations, the same failure kinds and
an honest declaration of what it supports; the order engine asks for an adapter by name and calls the contract.
Purpose:
  * Capabilities — what a provider supports (asset classes, order types, modify, partial fills, position model,
    depth, rate limits, status by client tag, statements, environments); generated into
    docs/PROVIDER_CAPABILITIES.md.
  * The order operations: place, settle (book the broker's answer to a send), lookup (what the broker holds under the
    order's tag, normalised to {'orders', 'history_orders', 'deals', 'positions'}), cancel, modify.
  * Failures reach the engine as exactly one of brokers.NotSent (nothing reached the broker), brokers.Refused (the
    broker said no) or brokers.Lost (sent, outcome unknown — never re-sent); Unsupported for an operation the
    adapter does not offer.
1.34.0: Binance, Bybit, IBKR and FIX order routing join through trading.venues (the same kit).
Must never: decide risk, change order state outside settle (which hands back to the engine), resend after Lost, or
claim a capability it does not implement (tests/test_adapter_contract.py, the conformance kit, checks).
Dependencies: trading.brokers (transports: MT5 bridge, Upstox client), trading.execution / posttrade (booking).
Consumers: trading.execution (dispatch, look-up, cancel), trading.oms (amendments), the capability matrix.
Architectural position: trading domain, the outermost layer before the provider transports.
"""
from __future__ import annotations

import sys
from typing import Literal

from pydantic import BaseModel, Field

from . import brokers


class Unsupported(Exception):
    """The adapter does not offer this operation (see its capabilities)."""


class Capabilities(BaseModel):
    name: str
    description: str
    orders: Literal['BROKER', 'INTERNAL', 'NONE']
    market_data: bool
    environments: list[str]
    asset_classes: list[str]
    order_types: list[str] = Field(default_factory=list)
    time_in_force: list[str] = Field(default_factory=list)
    native_modify: bool = False
    modify_fields: list[str] = Field(default_factory=list)
    partial_fills: bool = False
    attached_stops: bool = False
    position_model: str = 'NONE'
    depth_levels: int = 0
    status_by_client_id: bool = False
    client_id: str = 'none'
    statements: str = 'none'
    order_rate: str = 'none'
    exchange_rate: str = 'none'
    regulatory: list[str] = Field(default_factory=list)


class Adapter:
    name = ''

    def capabilities(self) -> Capabilities:
        raise NotImplementedError

    def place(self, o: dict, payload: dict, cfg: dict, actor: str) -> dict:
        raise Unsupported(f'{self.name}: no broker orders')

    def settle(self, order_id, result: dict) -> dict:
        raise Unsupported(f'{self.name}: no broker orders')

    def lookup(self, o: dict, actor: str) -> dict:
        raise Unsupported(f'{self.name}: no broker orders')

    def cancel(self, o: dict, actor: str) -> None:
        raise Unsupported(f'{self.name}: no broker orders')

    def modify(self, o: dict, changes: dict, actor: str) -> dict:
        raise Unsupported(f'{self.name}: no broker amendments')


class Mt5Bridge(Adapter):
    """MT5 brokers through the COREI terminal bridge (the MT5 Python API on the broker's own terminal)."""
    name = 'MT5_BRIDGE'

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, description='MT5 brokers (forex, metals, indices, commodities, crypto and share CFDs) through the COREI terminal bridge',
            orders='BROKER', market_data=True, environments=['DEMO', 'LIVE'],
            asset_classes=['FX', 'METAL', 'INDEX', 'COMMODITY', 'CRYPTO', 'EQUITY'], order_types=['MARKET', 'LIMIT', 'STOP'],
            time_in_force=['GTC'], native_modify=True, modify_fields=['limit_price', 'stop_price', 'stop_loss', 'take_profit'],
            partial_fills=True, attached_stops=True, position_model='HEDGING or NETTING (per account, read from the broker)',
            depth_levels=0, status_by_client_id=True, client_id='order comment (20 characters)',
            statements='deals history up to 90 days', order_rate='per connection (setting)', exchange_rate='none')

    def place(self, o, payload, cfg, actor):
        return {'reply': brokers.mt5_call(o['account_id'], actor, 'trade', {'action': 'send', 'order': payload}, 'Send an order to the broker',
                                          int(cfg['broker_timeout_seconds']))}

    def settle(self, order_id, result):
        from . import execution
        return execution.apply_mt5(order_id, result['reply'])

    def lookup(self, o, actor):
        reply = brokers.mt5_call(o['account_id'], actor, 'book', {'tag': o['broker_tag'], 'days': 7}, 'Look an order up at the broker', 30)
        try:
            from . import posttrade
            posttrade.store_book(o['account_id'], reply)
        except Exception:  # noqa: BLE001 - the look-up result stands on its own
            import logging
            logging.getLogger(__name__).warning('book snapshot not stored', exc_info=True)
        found = reply.get('tagged') or {}
        return {'orders': list(found.get('orders') or []), 'history_orders': list(found.get('history_orders') or []),
                'deals': list(found.get('deals') or []), 'positions': list(found.get('positions') or []),
                **({'broker_order_id': found['broker_order_id']} if found.get('broker_order_id') else {})}

    def cancel(self, o, actor):
        brokers.mt5_call(o['account_id'], actor, 'trade', {'action': 'cancel', 'order': {'tag': o['broker_tag'], 'ticket': o.get('broker_order_id') or None}},
                         'Cancel an order at the broker', 30)

    def modify(self, o, changes, actor):
        level = changes.get('limit_price', changes.get('stop_price', o.get('limit_price') or o.get('stop_price') or 0))
        payload = {'action': 'modify', 'order': {
            'ticket': o['broker_order_id'], 'tag': o['broker_tag'], 'symbol': o['broker_symbol'], 'price': str(level),
            'sl': str(changes.get('stop_loss', o.get('stop_loss')) or 0), 'tp': str(changes.get('take_profit', o.get('take_profit')) or 0)}}
        reply = brokers.mt5_call(o['account_id'], actor, 'trade', payload, 'Amend an order at the broker', 30)
        res = (reply.get('results') or [{}])[0]
        if not res.get('ok'):
            raise brokers.Refused(str(res.get('text') or res.get('retcode') or 'refused'))
        return {'retcode': res.get('retcode'), 'text': res.get('text')}


class Upstox(Adapter):
    """Indian equities and F&O through the Upstox API (V3 order writes, V2 reads)."""
    name = 'UPSTOX'

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, description='Indian equities, futures and options (NSE, BSE, MCX) through the Upstox API',
            orders='BROKER', market_data=True, environments=['LIVE'], asset_classes=['EQUITY', 'FUTURE', 'OPTION', 'INDEX'],
            order_types=['MARKET', 'LIMIT', 'STOP'], time_in_force=['DAY', 'IOC'], native_modify=True, modify_fields=['limit_price', 'stop_price'],
            partial_fills=True, attached_stops=False, position_model='NETTING (exchange)', depth_levels=0, status_by_client_id=True,
            client_id='order tag (20 characters)', statements='current IST day orders and trades', order_rate='per connection (setting, 10 by default)',
            exchange_rate='10 per exchange per second by default (SEBI retail algo framework)',
            regulatory=['static IP registered with the broker', 'X-Algo-Name header (exchange-registered algo)', 'daily login'])

    def place(self, o, payload, cfg, actor):
        up = brokers.Upstox(o['account_id'], actor, 'Send an order to Upstox')
        return {'data': up.place(o, o['broker_symbol'], cfg.get('upstox_product') or 'D')}

    def settle(self, order_id, result):
        from . import execution
        return execution.acknowledged(order_id, (result.get('data') or {}).get('order_id'))

    def lookup(self, o, actor):
        from . import execution
        return execution.upstox_found(o, actor)

    def cancel(self, o, actor):
        brokers.Upstox(o['account_id'], actor, 'Cancel an order at Upstox').cancel(o['broker_order_id'])

    def modify(self, o, changes, actor):
        if set(changes) - {'limit_price', 'stop_price'}:
            raise Unsupported('Upstox amendments change the working limit or trigger price only')
        brokers.Upstox(o['account_id'], actor, 'Amend Upstox order price').modify_price(o, changes)
        return {'adapter': 'UPSTOX'}


class Paper(Adapter):
    """COREI's own simulated book: orders are filled by the paper engine, never sent anywhere."""
    name = 'PAPER'

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, description='Paper book: simulated fills on live prices, every asset class', orders='INTERNAL', market_data=False,
            environments=['PAPER'], asset_classes=['FX', 'METAL', 'INDEX', 'COMMODITY', 'CRYPTO', 'EQUITY', 'FUTURE', 'OPTION'],
            order_types=['MARKET', 'LIMIT', 'STOP'], time_in_force=['GTC'], native_modify=True,
            modify_fields=['quantity', 'limit_price', 'stop_price', 'stop_loss', 'take_profit'], partial_fills=False, attached_stops=True,
            position_model='NETTING per book', statements='every fill (internal)', order_rate='none')


class _Venue(Adapter):
    """1.34.0: an adapter over a trading.venues transport (crypto exchanges, IBKR, FIX order routing)."""
    transport = ''

    def _t(self, o: dict, actor: str, purpose: str):
        from . import venues
        return getattr(venues, self.transport)(o['account_id'], actor, purpose)

    def place(self, o, payload, cfg, actor):
        return {'data': self._t(o, actor, f'Send an order to {self.name}').place(o)}

    def settle(self, order_id, result):
        from . import execution
        return execution.acknowledged(order_id, (result.get('data') or {}).get('order_id'))

    def lookup(self, o, actor):
        return self._t(o, actor, f'Look an order up at {self.name}').found(o)

    def cancel(self, o, actor):
        self._t(o, actor, f'Cancel an order at {self.name}').cancel(o)

    def modify(self, o, changes, actor):
        unsupported = set(changes) - set(self.capabilities().modify_fields)
        if unsupported:
            raise Unsupported(f"{self.name} amends {', '.join(self.capabilities().modify_fields)} only")
        return {'adapter': self.name, **self._t(o, actor, f'Amend an order at {self.name}').modify(o, changes)}


class Binance(_Venue):
    """Binance spot and USDⓈ-M futures (REST, HMAC-signed, client order ID = the order's tag)."""
    name, transport = 'BINANCE', 'Binance'

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, description='Binance spot and USDⓈ-M futures (crypto) through the REST API with an IP-restricted key',
            orders='BROKER', market_data=False, environments=['DEMO', 'LIVE'], asset_classes=['CRYPTO'],
            order_types=['MARKET', 'LIMIT', 'STOP'], time_in_force=['GTC', 'IOC'], native_modify=True, modify_fields=['limit_price'],
            partial_fills=True, attached_stops=False, position_model='spot balances; futures one-way NETTING', status_by_client_id=True,
            client_id='newClientOrderId (36 characters)', statements='trades per order (myTrades / userTrades)',
            order_rate='per connection (setting); venue weight limits answered as uncertain', exchange_rate='none',
            regulatory=['API key restricted to this server IP', 'futures amend = limit price only; spot amend = cancel and place'])


class Bybit(_Venue):
    """Bybit v5 unified (spot, linear and inverse perpetuals and futures, options)."""
    name, transport = 'BYBIT', 'Bybit'

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, description='Bybit v5 unified API (crypto spot, perpetuals, futures, options)', orders='BROKER', market_data=False,
            environments=['DEMO', 'LIVE'], asset_classes=['CRYPTO'], order_types=['MARKET', 'LIMIT', 'STOP'], time_in_force=['GTC', 'IOC'],
            native_modify=True, modify_fields=['limit_price', 'stop_price', 'quantity'], partial_fills=True, attached_stops=False,
            position_model='NETTING (one-way) per category', status_by_client_id=True, client_id='orderLinkId (36 characters)',
            statements='executions per order', order_rate='per connection (setting); venue limits answered as uncertain', exchange_rate='none',
            regulatory=['API key restricted to this server IP'])


class Ibkr(_Venue):
    """Interactive Brokers through the Client Portal Web API (the person's own gateway session)."""
    name, transport = 'IBKR', 'Ibkr'

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, description='Interactive Brokers (stocks, options, futures, forex, bonds worldwide) through the Client Portal Web API',
            orders='BROKER', market_data=False, environments=['DEMO', 'LIVE'], asset_classes=['EQUITY', 'OPTION', 'FUTURE', 'FX', 'INDEX', 'COMMODITY', 'BOND'],
            order_types=['MARKET', 'LIMIT', 'STOP'], time_in_force=['DAY', 'GTC', 'IOC'], native_modify=True,
            modify_fields=['limit_price', 'stop_price', 'quantity'], partial_fills=True, attached_stops=False, position_model='NETTING (per contract)',
            status_by_client_id=True, client_id='cOID / order_ref', statements='executions of the last 7 days',
            order_rate='per connection (setting)', exchange_rate='none',
            regulatory=['the person signs in to their own gateway (no IBKR password in COREI)', 'warnings confirmed only for listed message IDs'])


class FixOrders(_Venue):
    """Any FIX 4.2 / 4.4 order venue (prime brokers, ECNs, exchanges)."""
    name, transport = 'FIX_ORDERS', 'FixOrders'

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, description='FIX 4.2 / 4.4 order routing (forex prime brokers, ECNs, exchanges)', orders='BROKER', market_data=False,
            environments=['DEMO', 'LIVE'], asset_classes=['FX', 'METAL', 'INDEX', 'COMMODITY', 'CRYPTO', 'EQUITY', 'FUTURE', 'OPTION'],
            order_types=['MARKET', 'LIMIT', 'STOP'], time_in_force=['DAY', 'GTC', 'IOC'], native_modify=True,
            modify_fields=['limit_price', 'stop_price', 'quantity'], partial_fills=True, attached_stops=False, position_model='venue (drop copy)',
            status_by_client_id=True, client_id='ClOrdID 11 (OrderStatusRequest H)', statements='execution reports; positions from the venue statement',
            order_rate='per connection (setting)', exchange_rate='none',
            regulatory=['session per action with ResetSeqNumFlag; venues that need one persistent session: see the gap register'])


class FixReader(Adapter):
    """FIX market-data sessions (read only): prices in, no orders out."""
    name = 'FIX_READER'

    def capabilities(self) -> Capabilities:
        return Capabilities(name=self.name, description='FIX market-data session (read only)', orders='NONE', market_data=True,
                            environments=['DEMO', 'LIVE'], asset_classes=['FX', 'METAL', 'INDEX', 'COMMODITY', 'CRYPTO', 'EQUITY'])


ALL: list[Adapter] = [Mt5Bridge(), Upstox(), Binance(), Bybit(), Ibkr(), FixOrders(), Paper(), FixReader()]
_BY_NAME = {a.name: a for a in ALL}


def get(name: str | None) -> Adapter:
    if name not in _BY_NAME:
        raise brokers.NotSent(f'ORDER_ADAPTER_NOT_AVAILABLE: no adapter named {name}')
    return _BY_NAME[name]


def matrix_markdown() -> str:
    """docs/PROVIDER_CAPABILITIES.md: what each adapter declares (generated; the conformance kit checks it is current)."""
    caps = [a.capabilities() for a in ALL]
    rows = [('Orders', lambda c: c.orders.lower()), ('Market data', lambda c: 'yes' if c.market_data else 'no'),
            ('Environments', lambda c: ', '.join(c.environments)), ('Asset classes', lambda c: ', '.join(c.asset_classes)),
            ('Order types', lambda c: ', '.join(c.order_types) or '–'), ('Time in force', lambda c: ', '.join(c.time_in_force) or '–'),
            ('Amend at the broker', lambda c: ', '.join(f.replace('_', ' ') for f in c.modify_fields) if c.native_modify else 'no'),
            ('Partial fills', lambda c: 'yes' if c.partial_fills else 'no'), ('Stops attached to the order', lambda c: 'yes' if c.attached_stops else 'no'),
            ('Position model', lambda c: c.position_model), ('Order book depth', lambda c: f'{c.depth_levels} levels' if c.depth_levels else 'not streamed'),
            ('Found by client ID after a lost answer', lambda c: c.client_id if c.status_by_client_id else 'no'),
            ('Statements', lambda c: c.statements), ('Order rate', lambda c: c.order_rate), ('Exchange rate', lambda c: c.exchange_rate),
            ('Regulatory', lambda c: '; '.join(c.regulatory) or '–')]
    out = ['# Provider capabilities', '',
           'Generated from `backend/src/corei_os_mini/trading/adapters.py` (`python -m corei_os_mini.trading.adapters`). Each adapter',
           'declares what it supports; the conformance kit (`backend/tests/test_adapter_contract.py`) runs every order adapter against',
           'a scripted transport and fails if this file is out of date. A new provider joins by adding an adapter and passing the kit.', '',
           '| | ' + ' | '.join(f'`{c.name}`' for c in caps) + ' |', '|---|' + '---|' * len(caps)]
    out += [f'| {label} | ' + ' | '.join(fn(c).replace('|', '/') for c in caps) + ' |' for label, fn in rows]
    out += ['', *[f'- `{c.name}`: {c.description}.' for c in caps], '']
    return '\n'.join(out)


if __name__ == '__main__':
    sys.stdout.write(matrix_markdown())
