"""Restore rehearsal (0.75.0): which backup it picks, how old it is, and how restored counts are judged."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location('restore_rehearsal', Path(__file__).resolve().parents[1] / 'restore-rehearsal.py')
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)


class RestoreRehearsal(unittest.TestCase):
    def test_newest_dump_and_its_time(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'db').mkdir()
            for stamp in ('20261129T010000Z', '20261130T020000Z'):
                (Path(d) / 'db' / f'corei-{stamp}.dump').write_bytes(b'x')
            newest = rr.newest_dump(Path(d))
            self.assertEqual(newest.name, 'corei-20261130T020000Z.dump')
            self.assertEqual(rr.dump_time(newest), datetime(2026, 11, 30, 2, tzinfo=timezone.utc))
            self.assertIsNone(rr.newest_dump(Path(d) / 'nowhere'))

    def test_compare_judges_each_table(self):
        live = {t: 10 for t in rr.TABLES}
        restored = {**live, 'oms_orders': 8, 'oms_fills': 11}
        del restored['pf_positions']
        rows = {r['table']: r for r in rr.compare(live, restored)}
        self.assertEqual((rows['oms_orders']['state'], rows['oms_orders']['since_backup']), ('OK', 2), 'newer live records are expected')
        self.assertEqual(rows['oms_fills']['state'], 'MORE_THAN_LIVE')
        self.assertEqual(rows['pf_positions']['state'], 'MISSING_IN_RESTORE')
        self.assertEqual(rows['cfg_accounts']['state'], 'OK')


if __name__ == '__main__':
    unittest.main()
