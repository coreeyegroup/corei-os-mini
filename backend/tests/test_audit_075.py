"""Audit follow-up (release 0.75.0): evidence for the expanded 0.73.0 audit beyond A01–A13.

Evidence for:
  applicability: a strategy can be limited to named instruments; unknown symbols are refused; the desk plan leaves the
      other pairs out with a warning; the scanner reports them as blocked (APPLICABILITY), not as errors;
  reproducibility: a scan result carries an input fingerprint that is stable for the same bars and changes with them;
  layout: a saved workspace keeps its arrangement (chart first / scan first).
(Restore rehearsal: scripts/tests/test_restore_rehearsal.py; screens: ui/tests/trading.cjs.)
"""
from __future__ import annotations

import importlib
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone


def _mod(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


UTC = timezone.utc


class Pure(unittest.TestCase):
    def test_fingerprint_is_stable_and_follows_the_bars(self):
        from corei_os_mini.strategy_studio import _fingerprint
        t0 = datetime(2026, 11, 2, tzinfo=UTC)
        bars = [{'bar_time': t0 + timedelta(minutes=5 * i), 'open': '1.1', 'high': '1.2', 'low': '1.0', 'close': '1.15'} for i in range(5)]
        self.assertEqual(_fingerprint(bars), _fingerprint([dict(b) for b in bars]))
        self.assertEqual(len(_fingerprint(bars)), 16)
        self.assertNotEqual(_fingerprint(bars), _fingerprint(bars[:-1] + [{**bars[-1], 'close': '1.16'}]), 'a changed close changes it')

    def test_applicable(self):
        from corei_os_mini.strategy_registry import applicable
        self.assertTrue(applicable(None, 'EURUSD'))
        self.assertTrue(applicable([], 'EURUSD'))
        self.assertTrue(applicable(['EURUSD'], 'EURUSD'))
        self.assertFalse(applicable(['XAUUSD'], 'EURUSD'))


twc = _mod('test_workspace_control')


class Desk(twc.WorkspaceControl):
    """Applicability on the workspace-control fixture; its own tests are not repeated here."""

    def test_applicability_is_validated_and_leaves_pairs_out(self):
        desk, cfg, (_c, _a, _b, ins, s, _v) = self.setup_desk('PAPER')
        body = {'code': s['code'], 'name': s['name'], 'version': s['version']}
        self.ok(self.alice.put(f"/api/config/strategies/{s['id']}", json={**body, 'applies_to': ['NOPE_SYMBOL']}), 422)
        cur = self.ok(self.alice.put(f"/api/config/strategies/{s['id']}", json={**body, 'applies_to': [ins['symbol'].lower()]}))
        self.assertEqual(cur['applies_to'], [ins['symbol']], 'stored upper-case')
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        self.assertFalse(any('not applicable' in c['title'] for c in plan['checks']))
        with self.connect() as db:   # a symbol registered elsewhere; set directly so the test needs no second instrument
            db.execute("UPDATE cfg_strategies SET applies_to=ARRAY['XAUUSD'] WHERE id=%s", (s['id'],))
        plan = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/validate"))
        left = [c for c in plan['checks'] if 'not applicable' in c['title']]
        self.assertEqual([c['status'] for c in left], ['WARN'], plan['checks'])
        self.assertEqual(plan['runs'], [], 'the only pair is left out, not started')
        self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/test"), 422)   # nothing applicable: nothing to test
        quick = self.ok(self.alice.post('/api/trading/studio/signal-scan',
                                        json={'instrument_symbols': [ins['symbol']], 'strategy_codes': [s['code']]}))
        self.assertEqual([(r.get('blocked'), r['reason'].startswith('Not applicable')) for r in quick['items']], [('APPLICABILITY', True)],
                         'the scanner says why the pair is left out')

    def test_workspace_keeps_its_arrangement(self):
        url = '/api/trading/workspaces'
        item = {'number': 1, 'name': '', 'mode': 'PAPER', 'timeframe': 'H1', 'panels': [{'id': n} for n in ('market', 'intelligence', 'signals', 'strategy', 'risk', 'execution', 'portfolio', 'posttrade')],
                 'arrangement': 'SCAN_FIRST'}
        saved = self.ok(self.alice.put(url, json={'revision': 0, 'next_number': 2, 'active': 1, 'items': [item]}))
        self.assertEqual(saved['items'][0]['arrangement'], 'SCAN_FIRST')
        self.ok(self.alice.put(url, json={**saved, 'items': [{**item, 'arrangement': 'SIDEWAYS'}]}), 422)


# The fixture's own tests run in test_workspace_control.py; only the tests defined here run in this class.
for _name in [n for n in dir(Desk) if n.startswith('test_') and n not in vars(Desk)]:
    setattr(Desk, _name, None)

if __name__ == '__main__':
    unittest.main()
