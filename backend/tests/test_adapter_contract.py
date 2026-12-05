"""Adapter contract and conformance kit (S-1.1, release 1.9.0).

Why it exists: every broker connection must behave the same way at the order engine's boundary, whatever the
provider: the same operations, the same three failure kinds (NotSent — nothing reached the broker; Refused — the
broker said no; Lost — sent, outcome unknown), the same normalised look-up shape, and an honest declaration of what
it supports. A new adapter (another Indian broker, a crypto venue, FIX) joins only by passing this kit.
Each order adapter runs against a scripted transport; nothing reaches a real broker.
"""
from __future__ import annotations

import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from corei_os_mini.trading import adapters, brokers

ORDER = {'id': 'o-1', 'account_id': '00000000-0000-0000-0000-000000000001', 'broker_tag': 'CABC123', 'broker_symbol': 'NSE_EQ|INE002A01018',
         'broker_order_id': 'B-1', 'side': 'BUY', 'quantity': Decimal('1'), 'order_type': 'LIMIT', 'limit_price': Decimal('100'),
         'stop_price': None, 'stop_loss': None, 'take_profit': None}
PAYLOAD = {'tag': 'CABC123', 'symbol': 'X', 'side': 'BUY', 'volume': '1', 'type': 'LIMIT', 'price': '100'}
CFG = {'broker_timeout_seconds': 30, 'upstox_product': 'D'}


class ScriptedUpstox:
    """Stands in for brokers.Upstox: each call answers from a script or raises the failure under test."""
    fail: Exception | None = None

    def __init__(self, *_a, **_k):
        pass

    def _go(self, answer):
        if ScriptedUpstox.fail:
            raise ScriptedUpstox.fail
        return answer

    def place(self, order, key, product):
        return self._go({'order_id': 'U-9'})

    def cancel(self, oid):
        return self._go({'order_id': oid})

    def modify_price(self, order, changes):
        return self._go({'order_id': order['broker_order_id']})

    def history(self, tag=None, order_id=None):
        return self._go([{'order_id': 'U-9', 'status': 'open', 'order_type': 'LIMIT', 'price': '100'}])

    def trades(self, oid):
        return self._go([])


def scripted_mt5(fail: Exception | None = None):
    def call(account_id, actor, kind, payload, purpose, timeout=30):
        if fail:
            raise fail
        if kind == 'book':
            return {'tagged': {'orders': [{'ticket': 7, 'state': 'PLACED'}], 'history_orders': [], 'deals': [], 'positions': []},
                    'positions': [], 'deals': [], 'orders': []}
        return {'results': [{'ok': True, 'retcode': 10009, 'text': 'done', 'order': 7}]}
    return call


class Contract(unittest.TestCase):
    def test_every_adapter_declares_its_capabilities(self):
        names = {a.name for a in adapters.ALL}
        self.assertTrue({'MT5_BRIDGE', 'UPSTOX', 'PAPER', 'FIX_READER'} <= names, names)
        for a in adapters.ALL:
            cap = a.capabilities()
            self.assertIsInstance(cap, adapters.Capabilities)
            self.assertIn(cap.orders, ('BROKER', 'INTERNAL', 'NONE'))
            if cap.orders == 'BROKER':
                self.assertTrue(cap.status_by_client_id, f'{a.name}: an order adapter must find an order by its client tag (UNKNOWN recovery)')
                self.assertTrue(cap.order_types, a.name)
            if not cap.native_modify:
                self.assertEqual(cap.modify_fields, [], a.name)

    def test_adapters_without_broker_orders_refuse_order_operations(self):
        for a in adapters.ALL:
            if a.capabilities().orders == 'BROKER':
                continue
            for op in (lambda: a.place(ORDER, PAYLOAD, CFG, 'kit'), lambda: a.cancel(ORDER, 'kit'), lambda: a.lookup(ORDER, 'kit'),
                       lambda: a.modify(ORDER, {'limit_price': Decimal('1')}, 'kit')):
                with self.assertRaises(adapters.Unsupported, msg=a.name):
                    op()

    def conformance(self, adapter, transport):
        """The kit: success shapes and the three failure kinds, for every order operation the adapter declares."""
        cap = adapter.capabilities()
        with transport(None):
            placed = adapter.place(ORDER, PAYLOAD, CFG, 'kit')
            self.assertIsInstance(placed, dict)
            found = adapter.lookup(ORDER, 'kit')
            for k in ('orders', 'history_orders', 'deals'):
                self.assertIsInstance(found.get(k), list, f'{adapter.name}: look-up key {k}')
            adapter.cancel(ORDER, 'kit')
            if cap.native_modify:
                self.assertIsInstance(adapter.modify(ORDER, {f: Decimal('101') for f in cap.modify_fields[:1]}, 'kit'), dict)
        for failure in (brokers.NotSent('BRIDGE_UNREACHABLE'), brokers.Refused('no'), brokers.Lost('timeout')):
            with transport(failure):
                for op in (lambda: adapter.place(ORDER, PAYLOAD, CFG, 'kit'), lambda: adapter.cancel(ORDER, 'kit')):
                    with self.assertRaises(type(failure), msg=f'{adapter.name}: {type(failure).__name__} must reach the engine unchanged'):
                        op()

    def test_mt5_bridge_conforms(self):
        def transport(fail):
            return patch.object(brokers, 'mt5_call', scripted_mt5(fail))
        with patch('corei_os_mini.trading.posttrade.store_book'):
            self.conformance(adapters.get('MT5_BRIDGE'), transport)

    def test_upstox_conforms(self):
        def transport(fail):
            ScriptedUpstox.fail = fail
            return patch.object(brokers, 'Upstox', ScriptedUpstox)
        self.conformance(adapters.get('UPSTOX'), transport)

    def test_mt5_refusal_in_the_reply_is_a_refusal(self):
        def refusing(*_a, **_k):
            return {'results': [{'ok': False, 'retcode': 10015, 'text': 'invalid price'}]}
        with patch.object(brokers, 'mt5_call', refusing), self.assertRaises(brokers.Refused):
            adapters.get('MT5_BRIDGE').modify(ORDER, {'limit_price': Decimal('101')}, 'kit')

    def test_capability_matrix_document_is_current(self):
        doc = Path(__file__).resolve().parents[2] / 'docs' / 'PROVIDER_CAPABILITIES.md'
        self.assertEqual(doc.read_text(), adapters.matrix_markdown(),
                         'docs/PROVIDER_CAPABILITIES.md is generated: run python -m corei_os_mini.trading.adapters > docs/PROVIDER_CAPABILITIES.md')


if __name__ == '__main__':
    unittest.main()
