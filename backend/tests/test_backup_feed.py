"""1.26.0 (CR-22): a running deployment follows a backup price feed while the primary is stale (no database needed)."""
from __future__ import annotations

import unittest


class BackupFeed(unittest.TestCase):
    """1.26.0 (CR-22): the backup feed is read only while the primary is stale and the backup is fresher."""
    def test_switch_and_return(self):
        from unittest.mock import patch
        from corei_os_mini.trading import common
        dep = {'data_connection_id': 'c1', 'data_symbol': 'EURUSD', 'data_mapping_account': None, 'account_id': 'a',
               'backup_connection_id': 'c2', 'backup_symbol': 'EURUSD.b', 'backup_mapping_account': None, 'failover_after_seconds': 60}
        sources = {'c1': ('p', 'EURUSD'), 'c2': ('b', 'EURUSD.b')}
        ages = {}
        with patch.object(common, '_collected', lambda db, c, s, pref, acc: sources[c]), \
             patch.object(common, '_price_age', lambda db, src: ages.get(src)):
            ages.update({('p', 'EURUSD'): 5, ('b', 'EURUSD.b'): 1})
            self.assertEqual(common.data_source(None, dep), ('p', 'EURUSD'), 'primary fresh: primary')
            ages.update({('p', 'EURUSD'): 600})
            self.assertEqual(common.data_source(None, dep), ('b', 'EURUSD.b'), 'primary stale, backup fresh: backup')
            self.assertEqual(common.feed_in_use(None, dep), 'BACKUP')
            ages.update({('b', 'EURUSD.b'): 900})
            self.assertEqual(common.data_source(None, dep), ('p', 'EURUSD'), 'both stale: stay on the primary')
            ages.update({('p', 'EURUSD'): 3})
            self.assertEqual(common.feed_in_use(None, dep), 'PRIMARY', 'primary fresh again: back to it')
            self.assertEqual(common.data_source(None, {**dep, 'backup_connection_id': None}), ('p', 'EURUSD'))


def test_instrument_trading_hours_windows():
    """CR-21 (1.26.0): an instrument's own hours — a daily break, an overnight window, weekdays only; none set: open."""
    from datetime import datetime, timezone
    from corei_os_mini.trading.reference import hours_open
    from corei_os_mini.config_models import TradingHours
    h = TradingHours.model_validate({'zone': 'UTC', 'windows': [{'days': [1, 2, 3, 4, 5], 'open': '01:05', 'close': '23:55'}]}).model_dump()
    mon = lambda hh, mm: datetime(2026, 12, 7, hh, mm, tzinfo=timezone.utc)   # noqa: E731 - 7 Dec 2026 is a Monday
    assert hours_open(h, mon(12, 0)) and not hours_open(h, mon(0, 30)) and not hours_open(h, mon(23, 56))
    assert not hours_open(h, datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)), 'Sunday is closed'
    night = {'zone': 'Asia/Kolkata', 'windows': [{'days': [1], 'open': '22:00', 'close': '02:00'}]}
    assert hours_open(night, datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)), 'Monday 22:30 IST'
    assert hours_open(night, datetime(2026, 12, 7, 19, 0, tzinfo=timezone.utc)), 'Tuesday 00:30 IST: the Monday window runs past midnight'
    assert not hours_open(night, datetime(2026, 12, 8, 19, 0, tzinfo=timezone.utc)), 'Wednesday 00:30 IST: no Tuesday window'
    assert hours_open(None, mon(3, 0))
    import pytest
    with pytest.raises(Exception):
        TradingHours.model_validate({'zone': 'Mars/Base', 'windows': [{'open': '01:00', 'close': '02:00'}]})


def test_broker_hours_from_the_mt5_terminal():
    """G-MD-04 (1.27.0): MT5 SymbolInfoSessionTrade (server time + offset) becomes instrument trading hours."""
    from datetime import datetime, timezone
    from corei_os_mini.md.catalog import broker_hours
    from corei_os_mini.trading.reference import hours_open
    from corei_os_mini.config_models import TradingHours
    raw = {'Sessions': [[1, '01:05', '24:00'], [2, '00:00', '24:00'], [5, '00:00', '23:55']], 'ServerOffsetMin': 120}
    h = TradingHours.model_validate(broker_hours(raw)).model_dump()
    assert h['offset_minutes'] == 120 and len(h['windows']) == 3
    assert not hours_open(h, datetime(2026, 12, 6, 23, 0, tzinfo=timezone.utc)), 'Monday 01:00 server time: before 01:05'
    assert hours_open(h, datetime(2026, 12, 6, 23, 10, tzinfo=timezone.utc)), 'Monday 01:10 server time'
    assert not hours_open(h, datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)), 'Wednesday: no session sent'
    assert broker_hours({'Sessions': [], 'ServerOffsetMin': 0}) is None and broker_hours({}) is None
