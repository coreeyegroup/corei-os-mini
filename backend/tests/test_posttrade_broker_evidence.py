from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from corei_os_mini import adapters
from corei_os_mini.trading import brokers, posttrade


class BrokerEvidence(TestCase):
    now = datetime(2026, 12, 2, 6, tzinfo=timezone.utc)

    def setUp(self):
        self.db = Mock()
        self.order = {'id': uuid4(), 'instrument_id': uuid4(), 'broker_order_id': '81', 'broker_tag': 'C0123456789ABCDEFGHI',
                      'broker_symbol': 'EURUSD', 'side': 'BUY', 'quantity': Decimal('0.3'), 'filled_qty': Decimal('0.1'),
                      'state': 'PARTIALLY_FILLED', 'adapter': 'MT5_BRIDGE', 'updated_at': self.now - timedelta(minutes=5),
                      'created_at': self.now - timedelta(minutes=7), 'submitted_at': self.now - timedelta(minutes=6)}
        self.db.execute.return_value.fetchall.return_value = [self.order]
        self.row = {'ticket': 81, 'symbol': 'EURUSD', 'type': 'BUY_LIMIT', 'state': 'PARTIAL', 'volume_current': '0.2',
                    'comment': self.order['broker_tag']}
        self.examined = set()
        self.seen = set()
        self.account = uuid4()

    def compare(self, rows, adapter='MT5_BRIDGE'):
        return posttrade._working_orders(self.db, self.account, {'orders': rows}, adapter, self.now, self.now, self.seen, self.examined)

    def test_exact_working_match_and_quantity_difference(self):
        with patch.object(posttrade, '_raise') as record:
            status, stats, new = self.compare([self.row])
            self.assertEqual(status, 'COMPARED_CURRENT_SET')
            self.assertEqual(stats['checked'], 1)
            self.assertFalse(new)
            record.assert_not_called()
            self.assertIn(('ORDER_STATE', f"working:{self.order['id']}"), self.examined)

            record.return_value = True
            _, stats, new = self.compare([{**self.row, 'volume_current': '0.21'}])
            self.assertEqual(stats['checked'], 1)
            self.assertEqual(len(new), 1)
            delta = record.call_args.kwargs['difference']
            self.assertEqual(delta, Decimal('-0.01'))

    def test_empty_book_compares_absence_but_unavailable_or_malformed_does_not(self):
        with patch.object(posttrade, '_raise') as record:
            self.assertEqual(self.compare(None)[0], 'UNAVAILABLE')
            self.assertEqual(self.compare([{}])[0], 'PARTIAL')
            self.assertEqual(self.compare([{**self.row, 'volume_current': 'NaN'}])[0], 'PARTIAL')
            self.assertFalse(self.examined)
            record.assert_not_called()
            self.compare([])
            self.assertEqual(record.call_args.kwargs['broker_value'], 'Not working')

    def test_unknown_racing_or_ambiguous_order_is_not_examined(self):
        with patch.object(posttrade, '_raise') as record:
            self.assertEqual(self.compare([self.row, {**self.row, 'ticket': 82}])[0], 'PARTIAL')
            self.order['state'] = 'UNKNOWN'
            self.assertEqual(self.compare([self.row])[0], 'PARTIAL')
            self.order['state'] = 'ACKNOWLEDGED'
            self.order['updated_at'] = self.now + timedelta(seconds=1)
            self.assertEqual(self.compare([self.row])[0], 'PARTIAL')
            self.assertFalse(self.examined)
            record.assert_not_called()

    def test_upstox_partial_day_and_terminal_record(self):
        self.order['adapter'] = 'UPSTOX'
        with patch.object(posttrade, '_raise') as record:
            status, stats, _ = self.compare([{**self.row, 'state': 'cancelled', 'volume_current': '0.3'}], 'UPSTOX')
            self.assertEqual(status, 'PARTIAL_TODAY_ONLY')
            self.assertEqual(stats['checked'], 1)
            self.assertEqual(record.call_args.kwargs['broker_value'], 'Not working')
            record.reset_mock()
            self.examined.clear()
            self.order['submitted_at'] = self.now - timedelta(days=1)
            self.assertEqual(self.compare([], 'UPSTOX')[0], 'PARTIAL')
            self.assertFalse(self.examined)
            record.assert_not_called()

    def test_order_read_crossing_ist_midnight_cannot_compare_a_day(self):
        start = datetime(2026, 12, 2, 18, 29, tzinfo=timezone.utc)
        end = start + timedelta(minutes=2)
        status, stats, _ = posttrade._working_orders(self.db, self.account, {'orders': []}, 'UPSTOX', start, end,
                                                    self.seen, self.examined)
        self.assertEqual(status, 'PARTIAL')
        self.assertEqual(stats['reason'], 'READ_CROSSED_IST_MIDNIGHT')
        self.assertFalse(self.examined)
        self.db.execute.assert_not_called()

    def test_upstox_funds_zero_is_margin_and_optional_read_failure_is_visible(self):
        up = Mock()
        up.positions.return_value = up.day_trades.return_value = []
        up.day_orders.side_effect = brokers.Refused('UPSTOX_503')
        up.funds.return_value = {'equity': {'available_margin': 0, 'used_margin': '5'}}
        book = posttrade._upstox_book(up)
        self.assertIsNone(book['orders'])
        self.assertEqual(book['evidence']['order_scope'], 'UNAVAILABLE')
        self.assertEqual(book['evidence']['money_basis'], 'UPSTOX_EQUITY_SEGMENT_MARGIN')
        self.assertEqual(book['evidence']['read_errors']['orders'], 'UPSTOX_503')
        self.assertEqual(book['money'], {'margin_free': '0', 'margin': '5'})

    def test_upstox_book_read_requires_explicit_list(self):
        up = object.__new__(brokers.Upstox)
        up.call = Mock(side_effect=[None, [], None, None])
        with self.assertRaises(brokers.Refused):
            up.day_orders()
        self.assertEqual(up.day_orders(), [])
        with self.assertRaises(brokers.Refused):
            up.day_trades()
        with self.assertRaises(brokers.Refused):
            up.positions()

    def test_connectivity_catalogue_reflects_dispatcher(self):
        catalogue = adapters.catalogue()
        entries = {row['id']: row for row in catalogue['adapters']}
        self.assertEqual(entries['FIX44']['orders'], 'PLANNED')
        self.assertEqual(entries['FIX44']['data'], 'BUILT')
        self.assertEqual(entries['MT5_TERMINAL']['order_environments'], list(brokers.ORDER_ENVIRONMENTS['MT5_BRIDGE']))
        self.assertEqual(entries['UPSTOX']['order_environments'], ['LIVE'])
        self.assertEqual(entries['UPSTOX']['order_qualification'], 'ACCOUNT_SPECIFIC')
        api = next(row for row in catalogue['technologies'] if row['id'] == 'API')
        self.assertIn(entries['UPSTOX'], api['adapter_details'])
