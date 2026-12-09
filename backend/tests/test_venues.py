"""Crypto exchanges, Interactive Brokers and FIX order routing (1.34.0, DEC-183).

The conformance kit for every new venue adapter (success shapes and the three failure kinds: NotSent, Refused, Lost),
request signing that never puts a secret on the wire, venue detection and environment checks, and full order
lifecycles through the real order engine against scripted venues: an order whose answer is lost becomes UNKNOWN and
is never sent again; the look-up by client ID finds partial fills and then the full fill, each fill booked once;
refusals reject; an unreachable venue rejects as not sent; FIX cumulative reports become fills of the difference;
an IBKR confirmation question places nothing unless the account lists it."""
from __future__ import annotations

import hashlib
import hmac
import importlib
import importlib.util
import json
import unittest
import urllib.parse
from decimal import Decimal
from unittest.mock import patch

from corei_os_mini.trading import adapters, brokers, venues

KEYS = {'api_key': 'KEY-abc', 'api_secret': 'SECRET-xyz'}
ORDER = {'id': 'o-1', 'account_id': '00000000-0000-0000-0000-0000000000aa', 'broker_tag': 'CTAG0001', 'broker_symbol': 'BTCUSDT',
         'broker_order_id': '777', 'side': 'BUY', 'quantity': Decimal('0.5'), 'order_type': 'LIMIT', 'limit_price': Decimal('100'),
         'stop_price': None, 'filled_qty': Decimal('0'), 'avg_fill_price': None, 'time_in_force': None}


def account(venue: str) -> dict:
    settings = {'BINANCE': {'api_base_url': 'https://fapi.binance.com', 'auth_method': 'API_KEY'},
                'BYBIT': {'api_base_url': 'https://api.bybit.com', 'auth_method': 'API_KEY', 'bybit_category': 'linear'},
                'IBKR': {'api_base_url': 'https://localhost:5000/v1/api', 'auth_method': 'API_KEY', 'venue': 'IBKR', 'tls_verify': False},
                'FIX_ORDERS': {'host': 'fix.example.net', 'port': 9878, 'sender_comp_id': 'COREI', 'target_comp_id': 'PB', 'orders': True,
                               'login_required': False, 'timeout_seconds': 3}}[venue]
    return {'id': ORDER['account_id'], 'connection_id': '00000000-0000-0000-0000-0000000000bb', 'external_account_id': 'DU1234567',
            'connection_settings': settings}


class ScriptedVenue:
    """A venue that keeps orders by client ID and answers like the real API; `fail` makes the next write fail."""

    def __init__(self, venue: str):
        self.venue, self.orders, self.trades, self.calls, self.fail = venue, {}, {}, [], None
        self.question = None

    def __call__(self, method, url, headers, body, timeout, verify=True):
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        data = json.loads(body) if body else {}
        self.calls.append((method, parts.path, q, data, headers))
        writing = method != 'GET' and not parts.path.endswith('/auth/status')
        if writing and self.fail:
            kind, self.fail = self.fail, None
            if kind == 'refused-conn':
                raise ConnectionRefusedError('ConnectionRefusedError')
            if kind == 'timeout':
                self._apply_place(parts.path, q, data)   # it reached the venue; the answer was lost
                raise TimeoutError('timeout')
            if kind == 'refused':
                return self._refusal()
        return getattr(self, self.venue.lower())(method, parts.path, q, data)

    def _refusal(self):
        return {'BINANCE': (400, {'code': -2010, 'msg': 'Account has insufficient balance'}),
                'BYBIT': (200, {'retCode': 110007, 'retMsg': 'insufficient balance'}),
                'IBKR': (400, {'error': 'insufficient funds'})}[self.venue]

    def _apply_place(self, path, q, data):
        if self.venue == 'BINANCE' and path.endswith('/order'):
            self.orders[q['newClientOrderId']] = {'orderId': 9001, 'clientOrderId': q['newClientOrderId'], 'status': 'NEW', 'executedQty': '0',
                                                  'type': q.get('type'), 'price': q.get('price')}
        if self.venue == 'BYBIT' and path.endswith('/create'):
            self.orders[data['orderLinkId']] = {'orderId': 'BY-1', 'orderLinkId': data['orderLinkId'], 'orderStatus': 'New', 'cumExecQty': '0',
                                                'orderType': data['orderType'], 'price': data.get('price')}
        if self.venue == 'IBKR' and path.endswith('/orders'):
            o = data['orders'][0]
            self.orders[o['cOID']] = {'orderId': 5501, 'order_ref': o['cOID'], 'status': 'Submitted', 'filledQuantity': 0, 'price': o.get('price')}

    def fill(self, tag, qty, price, trade_id):
        o = self.orders[tag]
        self.trades.setdefault(tag, []).append((trade_id, qty, price))
        total = sum(Decimal(t[1]) for t in self.trades[tag])
        full = total >= Decimal('0.5')
        if self.venue == 'BINANCE':
            o.update(status='FILLED' if full else 'PARTIALLY_FILLED', executedQty=str(total))
        if self.venue == 'BYBIT':
            o.update(orderStatus='Filled' if full else 'PartiallyFilled', cumExecQty=str(total))
        if self.venue == 'IBKR':
            o.update(status='Filled' if full else 'Submitted', filledQuantity=float(total))

    def binance(self, method, path, q, data):
        if method == 'POST':
            self._apply_place(path, q, data)
            o = self.orders[q['newClientOrderId']]
            return 200, {'orderId': o['orderId'], 'clientOrderId': o['clientOrderId'], 'status': 'NEW'}
        if method == 'DELETE':
            self.orders[q['origClientOrderId']]['status'] = 'CANCELED'
            return 200, {'orderId': 9001, 'status': 'CANCELED'}
        if method == 'PUT':
            self.orders[q['origClientOrderId']]['price'] = q['price']
            return 200, {'orderId': 9001, 'price': q['price']}
        if path.endswith('/order'):
            o = self.orders.get(q['origClientOrderId'])
            return (200, o) if o else (400, {'code': -2013, 'msg': 'Order does not exist.'})
        if path.endswith('Trades'):
            tag = next(t for t, o in self.orders.items() if str(o['orderId']) == q['orderId'])
            return 200, [{'id': tid, 'qty': qty, 'price': px, 'side': 'BUY', 'time': 1} for tid, qty, px in self.trades.get(tag, [])]
        if path.endswith('openOrders'):
            return 200, [o | {'symbol': 'BTCUSDT', 'side': 'BUY', 'origQty': '0.5'} for o in self.orders.values() if o['status'] in ('NEW', 'PARTIALLY_FILLED')]
        if path.endswith('/account'):
            return 200, {'positions': [], 'totalWalletBalance': '1000', 'totalMarginBalance': '1000', 'availableBalance': '900'}
        return 404, {'code': -1, 'msg': 'no route'}

    def bybit(self, method, path, q, data):
        ok = lambda result: (200, {'retCode': 0, 'retMsg': 'OK', 'result': result})   # noqa: E731
        if path.endswith('/create'):
            self._apply_place(path, q, data)
            return ok({'orderId': 'BY-1', 'orderLinkId': data['orderLinkId']})
        if path.endswith('/cancel'):
            self.orders[data['orderLinkId']]['orderStatus'] = 'Cancelled'
            return ok({'orderId': 'BY-1'})
        if path.endswith('/amend'):
            self.orders[data['orderLinkId']]['price'] = data.get('price')
            return ok({'orderId': 'BY-1'})
        if path.endswith('/realtime') or path.endswith('/history'):
            o = self.orders.get(q.get('orderLinkId'))
            return ok({'list': [o] if o else []})
        if path.endswith('/execution/list'):
            tag = next(t for t, o in self.orders.items() if o['orderId'] == q['orderId'])
            return ok({'list': [{'execId': tid, 'side': 'Buy', 'execQty': qty, 'execPrice': px} for tid, qty, px in self.trades.get(tag, [])]})
        return ok({'list': []})

    def ibkr(self, method, path, q, data):
        if path.endswith('/auth/status'):
            return 200, {'authenticated': True, 'connected': True}
        if path.endswith('/orders') and method == 'POST':
            if self.question:
                return 200, [{'id': 'q-1', 'message': [self.question], 'messageIds': ['o163']}]
            self._apply_place(path, q, data)
            return 200, [{'order_id': '5501', 'order_status': 'Submitted'}]
        if path.startswith('/v1/api/iserver/reply'):
            self.question = None
            return 200, [{'order_id': '5501', 'order_status': 'Submitted'}]
        if method == 'DELETE':
            for o in self.orders.values():
                o['status'] = 'Cancelled'
            return 200, {'msg': 'Request was submitted'}
        if method == 'POST' and '/order/' in path:
            return 200, [{'order_id': '5501', 'order_status': 'Submitted'}]
        if path.endswith('/account/orders'):
            return 200, {'orders': list(self.orders.values())}
        if path.endswith('/account/trades'):
            return 200, [{'execution_id': tid, 'order_ref': tag, 'order_id': '5501', 'side': 'B', 'size': qty, 'price': px}
                         for tag, ts in self.trades.items() for tid, qty, px in ts]
        return 404, {'error': 'no route'}


class ScriptedFix:
    """A FIX venue: Logon, then answers D / F / G / H with ExecutionReports; `mode` scripts the next send."""
    reports: dict = {}
    mode: str | None = None
    sent: list = []

    def __init__(self, request):
        self.request, self.queue = request, []

    def connect(self):
        if ScriptedFix.mode == 'refused-conn':
            ScriptedFix.mode = None
            raise ConnectionRefusedError('refused')

    def logon(self):
        return {35: 'A'}

    def send(self, msg_type, fields):
        d = dict(fields)
        ScriptedFix.sent.append((msg_type, d))
        mode, ScriptedFix.mode = ScriptedFix.mode, None
        if msg_type == 'D':
            ScriptedFix.reports[d[11]] = {35: '8', 11: d[11], 37: 'FX-1', 39: '0', 150: '0', 14: '0', 6: '0', 44: d.get(44)}
            if mode == 'reject':
                self.queue.append({35: '8', 11: d[11], 39: '8', 150: '8', 58: 'Unknown symbol'})
                return
            if mode == 'silent':
                return
            self.queue.append(dict(ScriptedFix.reports[d[11]]))
        elif msg_type == 'H':
            r = ScriptedFix.reports.get(d[11])
            self.queue.append({**r, 150: 'I'} if r else {35: '8', 11: d[11], 39: '8', 150: 'I', 58: 'Unknown order'})
        elif msg_type == 'F':
            ScriptedFix.reports[d[41]][39] = '4'
            self.queue.append({35: '8', 11: d[11], 41: d[41], 39: '4', 150: '4'})
        elif msg_type == 'G':
            ScriptedFix.reports[d[41]][44] = d.get(44)
            self.queue.append({35: '8', 11: d[11], 41: d[41], 39: '0', 150: '5'})

    def receive(self, timeout):
        out, self.queue = [list(m.items()) for m in self.queue], []
        if not out:
            import time
            time.sleep(0.01)
        return out

    def logout(self):
        pass

    def close(self):
        pass


def scripted(venue: str, server):
    """Patch the transport layer: accounts, keys and the wire."""
    stack = [patch.object(venues, '_account', lambda _id: account(venue)), patch.object(venues.store, 'use_credential', lambda *a, **k: dict(KEYS))]
    if venue == 'FIX_ORDERS':
        from corei_os_mini.md import fix_reader
        stack.append(patch.object(fix_reader, 'Session', ScriptedFix))
    else:
        stack.append(patch.object(venues, 'http', server))
    return stack


class Kit(unittest.TestCase):
    def run_with(self, venue, server, fn):
        ps = scripted(venue, server)
        for p in ps:
            p.start()
        try:
            return fn()
        finally:
            for p in reversed(ps):
                p.stop()

    def test_every_new_venue_declares_and_conforms(self):
        for venue in ('BINANCE', 'BYBIT', 'IBKR'):
            server = ScriptedVenue(venue)
            ad = adapters.get(venue)
            cap = ad.capabilities()
            self.assertEqual(cap.orders, 'BROKER')
            self.assertTrue(cap.status_by_client_id and cap.order_types and cap.partial_fills, venue)

            def flow():
                if venue == 'IBKR':
                    ORDER['broker_symbol'] = '265598'
                placed = ad.place(dict(ORDER), {}, {}, 'kit')
                self.assertTrue(placed['data']['order_id'], venue)
                server.fill(ORDER['broker_tag'], '0.2', '100', 'T1')
                found = ad.lookup(dict(ORDER), 'kit')
                for k in ('orders', 'history_orders', 'deals', 'positions'):
                    self.assertIsInstance(found[k], list, (venue, k))
                self.assertEqual([d['volume'] for d in found['deals']], ['0.2'], venue)
                self.assertEqual(found['orders'][0]['state'], 'PARTIAL', venue)
                self.assertIsInstance(ad.modify(dict(ORDER), {'limit_price': Decimal('101')}, 'kit'), dict)
                ad.cancel(dict(ORDER), 'kit')
                self.assertEqual(ad.lookup(dict(ORDER), 'kit')['history_orders'][0]['state'], 'CANCELED', venue)
                # the three failure kinds reach the engine unchanged
                for kind, exc in (('refused-conn', brokers.NotSent), ('refused', brokers.Refused), ('timeout', brokers.Lost)):
                    server.fail = kind
                    with self.assertRaises(exc, msg=f'{venue} {kind}'):
                        ad.place(dict(ORDER, broker_tag='CTAG0002'), {}, {}, 'kit')
            try:
                self.run_with(venue, server, flow)
            finally:
                ORDER['broker_symbol'] = 'BTCUSDT'

    def test_fix_order_routing_conforms(self):
        ad = adapters.get('FIX_ORDERS')
        ScriptedFix.reports, ScriptedFix.sent = {}, []

        def flow():
            placed = ad.place(dict(ORDER), {}, {}, 'kit')
            self.assertEqual(placed['data']['order_id'], 'FX-1')
            sent = ScriptedFix.sent[-1][1]
            self.assertEqual((sent[11], sent[54], sent[40], sent[44], sent[1]), ('CTAG0001', '1', '2', '100', 'DU1234567'))
            ScriptedFix.reports['CTAG0001'].update({39: '1', 14: '0.2', 6: '100'})
            first = ad.lookup(dict(ORDER), 'kit')
            self.assertEqual([(d['volume'], d['price']) for d in first['deals']], [('0.2', '100')])
            # COREI booked 0.2 @ 100; the venue now reports 0.5 @ avg 101.2 → the difference: 0.3 @ 102
            ScriptedFix.reports['CTAG0001'].update({39: '2', 14: '0.5', 6: '101.2'})
            second = ad.lookup(dict(ORDER, filled_qty=Decimal('0.2'), avg_fill_price=Decimal('100')), 'kit')
            self.assertEqual([(d['volume'], d['price']) for d in second['deals']], [('0.3', '102')])
            self.assertEqual(second['history_orders'][0]['state'], 'FILLED')
            self.assertEqual(ad.lookup(dict(ORDER, broker_tag='NOPE'), 'kit')['orders'], [])
            ad.modify(dict(ORDER), {'limit_price': Decimal('99')}, 'kit')
            ad.cancel(dict(ORDER), 'kit')
            ScriptedFix.mode = 'reject'
            with self.assertRaises(brokers.Refused):
                ad.place(dict(ORDER, broker_tag='CTAG0003'), {}, {}, 'kit')
            ScriptedFix.mode = 'refused-conn'
            with self.assertRaises(brokers.NotSent):
                ad.place(dict(ORDER, broker_tag='CTAG0004'), {}, {}, 'kit')
            ScriptedFix.mode = 'silent'
            with self.assertRaises(brokers.Lost):
                ad.place(dict(ORDER, broker_tag='CTAG0005'), {}, {}, 'kit')
        self.run_with('FIX_ORDERS', None, flow)

    def test_signing_never_puts_the_secret_on_the_wire(self):
        server = ScriptedVenue('BINANCE')

        def flow():
            adapters.get('BINANCE').place(dict(ORDER), {}, {}, 'kit')
            method, path, q, _d, headers = server.calls[0]
            self.assertEqual(headers['X-MBX-APIKEY'], 'KEY-abc')
            query = '&'.join(f'{k}={urllib.parse.quote_plus(v)}' for k, v in q.items() if k != 'signature')
            self.assertEqual(q['signature'], hmac.new(b'SECRET-xyz', query.encode(), hashlib.sha256).hexdigest())
            self.assertNotIn('SECRET-xyz', json.dumps([path, q, headers]))
            self.assertEqual((q['newClientOrderId'], q['type'], q['timeInForce']), ('CTAG0001', 'LIMIT', 'GTC'))
        self.run_with('BINANCE', server, flow)
        by = ScriptedVenue('BYBIT')

        def flow2():
            adapters.get('BYBIT').place(dict(ORDER), {}, {}, 'kit')
            _m, _p, _q, data, h = by.calls[0]
            payload = json.dumps(data, separators=(',', ':'))
            want = hmac.new(b'SECRET-xyz', (h['X-BAPI-TIMESTAMP'] + 'KEY-abc' + h['X-BAPI-RECV-WINDOW'] + payload).encode(), hashlib.sha256).hexdigest()
            self.assertEqual(h['X-BAPI-SIGN'], want)
            self.assertNotIn('SECRET-xyz', json.dumps([data, h]))
        self.run_with('BYBIT', by, flow2)

    def test_ibkr_confirmations_place_nothing_unless_listed(self):
        server = ScriptedVenue('IBKR')
        server.question = 'This order will be directed to another exchange.'

        def flow():
            with self.assertRaises(brokers.NotSent) as caught:
                adapters.get('IBKR').place(dict(ORDER, broker_symbol='265598'), {}, {}, 'kit')
            self.assertIn('IBKR_CONFIRMATION_REQUIRED', str(caught.exception))
            self.assertEqual(server.orders, {})
        self.run_with('IBKR', server, flow)
        listed = dict(account('IBKR'))
        listed['connection_settings'] = dict(listed['connection_settings'], ibkr_confirm_ids=['o163'])
        server.question = 'This order will be directed to another exchange.'
        with patch.object(venues, '_account', lambda _id: listed), patch.object(venues, 'http', server):
            out = adapters.get('IBKR').place(dict(ORDER, broker_symbol='265598'), {}, {}, 'kit')
        self.assertEqual(out['data']['order_id'], '5501')

    def test_venue_detection_and_environment(self):
        self.assertEqual(venues.venue_of('REST_API', {'api_base_url': 'https://api.binance.com'}), 'BINANCE')
        self.assertEqual(venues.venue_of('REST_API', {'api_base_url': 'https://api-testnet.bybit.com'}), 'BYBIT')
        self.assertEqual(venues.venue_of('REST_API', {'api_base_url': 'https://localhost:5000/v1/api', 'venue': 'IBKR'}), 'IBKR')
        self.assertIsNone(venues.venue_of('REST_API', {'api_base_url': 'https://api.binance.com.evil.example'}))
        self.assertIsNone(venues.venue_of('REST_API', {'api_base_url': 'https://api.upstox.com/v2'}))
        self.assertEqual(venues.venue_of('FIX', {'orders': True}), 'FIX_ORDERS')
        self.assertIsNone(venues.venue_of('FIX', {'orders': False}), 'FIX stays market data unless orders are switched on')
        self.assertEqual(venues.environment_of('BINANCE', {'api_base_url': 'https://testnet.binance.vision'}), 'DEMO')
        from corei_os_mini.config_models import RestApiSettings
        with self.assertRaises(ValueError):
            RestApiSettings.model_validate({'api_base_url': 'https://api.binance.com', 'auth_method': 'API_KEY', 'tls_verify': False})
        self.assertIn('BINANCE', adapters.matrix_markdown())


te = importlib.import_module('test_execution') if importlib.util.find_spec('test_execution') else importlib.import_module('tests.test_execution')


class VenueLifecycle(te.Execution):
    """Through the real order engine (dispatch, look-up, sync) against scripted venues."""

    def lifecycle(self, venue: str):
        from corei_os_mini.trading import execution
        _c, a, _b, ins = self.real_account()
        self.sending()

        def make(seed):
            o = self.place(a, ins, seed, qty='0.5', order_type='LIMIT', limit_price=Decimal('1.07000'))
            if venue == 'IBKR':   # IBKR orders name the contract by its ID (conid): the mapping would say 12087792 for EUR.USD
                with self.connect() as db:
                    db.execute("UPDATE oms_orders SET broker_symbol='12087792' WHERE id=%s", (o['id'],))
            return o
        server = ScriptedVenue(venue) if venue != 'FIX_ORDERS' else None
        ScriptedFix.reports, ScriptedFix.sent, ScriptedFix.mode = {}, [], None
        acct = account(venue)
        from contextlib import ExitStack
        with ExitStack() as stack:
            stack.enter_context(patch.object(execution, 'gate', return_value=(venue, [])))
            stack.enter_context(patch.object(venues, '_account', lambda _id: dict(acct, id=a['id'])))
            stack.enter_context(patch.object(venues.store, 'use_credential', lambda *x, **k: dict(KEYS)))
            stack.enter_context(patch.object(venues, 'http', server) if server else patch('corei_os_mini.md.fix_reader.Session', ScriptedFix))
            # Lost after the send: UNKNOWN, never sent again; found by client ID with a partial fill, then the rest.
            o = make(f'{venue}-lost')
            if server:
                server.fail = 'timeout'
            else:
                ScriptedFix.mode = 'silent'
            execution.dispatch()
            d = self.order(o['id'])
            self.assertEqual((d['state'], d['adapter']), ('UNKNOWN', venue), d.get('reasons'))
            execution.dispatch()
            sends = [c for c in (server.calls if server else ScriptedFix.sent) if (c[0] == 'POST' and 'order' in c[1].lower() and 'auth' not in c[1]
                                                                                 and '/reply' not in c[1]) or c[0] == 'D']
            self.assertEqual(len(sends), 1, f'{venue}: an UNKNOWN order is never sent again')
            tag = d['broker_tag']
            if server:
                server.fill(tag, '0.2', '1.07', 'T1')
            else:
                ScriptedFix.reports[tag].update({39: '1', 14: '0.2', 6: '1.07'})
            self.ok(self.alice.post(f"/api/trading/orders/{o['id']}/check-broker"))
            self.ok(self.alice.post(f"/api/trading/orders/{o['id']}/check-broker"))   # the same fill is booked once
            d = self.order(o['id'])
            self.assertEqual((d['state'], Decimal(d['filled_qty'])), ('PARTIALLY_FILLED', Decimal('0.2')), venue)
            if server:
                server.fill(tag, '0.3', '1.06', 'T2')
            else:
                ScriptedFix.reports[tag].update({39: '2', 14: '0.5', 6: '1.064'})
            self.ok(self.alice.post(f"/api/trading/orders/{o['id']}/check-broker"))
            d = self.order(o['id'])
            self.assertEqual((d['state'], Decimal(d['filled_qty'])), ('FILLED', Decimal('0.5')), venue)
            self.assertEqual(Decimal(d['avg_fill_price']).quantize(Decimal('0.0001')), Decimal('1.0640'), venue)
            # A refusal rejects; an unreachable venue rejects as not sent.
            r = make(f'{venue}-refused')
            if server:
                server.fail = 'refused'
            else:
                ScriptedFix.mode = 'reject'
            execution.dispatch()
            self.assertEqual(self.order(r['id'])['state'], 'REJECTED')
            n = make(f'{venue}-down')
            if server:
                server.fail = 'refused-conn'
            else:
                ScriptedFix.mode = 'refused-conn'
            execution.dispatch()
            got = self.order(n['id'])
            self.assertEqual(got['state'], 'REJECTED')
            self.assertIn('NOT_SENT', json.dumps(got['reasons']))

    def test_binance_lifecycle(self):
        self.lifecycle('BINANCE')

    def test_bybit_lifecycle(self):
        self.lifecycle('BYBIT')

    def test_ibkr_lifecycle(self):
        self.lifecycle('IBKR')

    def test_fix_lifecycle(self):
        self.lifecycle('FIX_ORDERS')


for _name in dir(te.Execution):   # only the venue lifecycles run here, not the inherited execution tests
    if _name.startswith('test_') and not _name.endswith('_lifecycle'):
        setattr(VenueLifecycle, _name, None)


if __name__ == '__main__':
    unittest.main()
