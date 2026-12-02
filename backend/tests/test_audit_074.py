"""Audit fixes (release 0.74.0): evidence for each finding of the 30 Nov 2026 project audit (A01–A13).

Evidence for:
  A01 a desk Test run evaluates the desk's own pairs — the pinned (or Observe shadow draft) version and the desk's data
      source — not the scanner's latest approved version; run totals and the outcome summary reconcile;
  A02 the scanner treats a shortened NSE session bar as closed at the session close and a closed FX market as closed,
      like the runtime;
  A03 a pullback that never fills adds no trade (it is counted as unfilled), and costs are charged in R;
  A05 the n8n scan example branches on every end state and follows next_offset;
  A08 expected R ranks 0 above a loss, missing last;
  A09 the snapshot's own metadata counts in its size budget;
  A11 one release identity across VERSION, the backend package, the UI package and the API;
  A12 the LIVE start rule follows the platform's operating mode;
  A13 TCA converts commission to the report currency and keeps what it cannot convert per currency.
(A04 one webhook event per retried order: test_integration_gateway; A06/A07/A10 UI: ui/tests/trading.cjs.)
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import tomllib
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc


def _mod(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


class Pure(unittest.TestCase):
    def test_a02_scanner_closes_bars_on_the_exchange_calendar(self):
        from corei_os_mini.strategy_studio import _fresh
        bar = datetime(2026, 11, 30, 9, 45, tzinfo=UTC)            # NSE H1 bar starting 15:15 IST; the session closes 15:30
        self.assertEqual(_fresh(bar, 'H1', 'NSE', datetime(2026, 11, 30, 9, 59, tzinfo=UTC)), 'Latest bar has not closed yet')
        self.assertIsNone(_fresh(bar, 'H1', 'NSE', datetime(2026, 11, 30, 10, 1, tzinfo=UTC)), 'closed at 15:30 IST: usable at 15:31')
        self.assertIsNone(_fresh(bar, 'H1', 'NSE', datetime(2026, 11, 30, 15, 0, tzinfo=UTC)), 'market closed since: still the latest bar')
        self.assertIn('freshness', _fresh(bar, 'H1', None, datetime(2026, 11, 30, 15, 0, tzinfo=UTC)), '24-hour market: stale')
        friday = datetime(2026, 11, 27, 21, 0, tzinfo=UTC)          # FX: the last H1 bar before the 17:00 New York close
        self.assertIsNone(_fresh(friday, 'H1', 'FX', datetime(2026, 11, 28, 12, 0, tzinfo=UTC)), 'a closed FX weekend is not stale')

    def test_a08_zero_expected_r_ranks_above_a_loss(self):
        from corei_os_mini.trading.workspace_control import _by_expected_r
        rows = [{'code': 'Z', 'idea': {'expected_r': 0}}, {'code': 'L', 'idea': {'expected_r': -0.5}}, {'code': 'M'},
                {'code': 'W', 'idea': {'expected_r': 0.5}}, {'code': 'A', 'idea': {'expected_r': 0}}]
        self.assertEqual([r['code'] for r in sorted(rows, key=_by_expected_r)], ['W', 'A', 'Z', 'L', 'M'])

    def test_a03_unfilled_pullback_is_no_trade_and_costs_are_charged(self):
        from corei_os_mini.trading import ideas
        t0 = datetime(2026, 11, 2, 1, tzinfo=UTC)
        bars = [{'bar_time': t0 + timedelta(minutes=5 * i), 'open': 1.1 + i / 1000, 'high': 1.1005 + i / 1000, 'low': 1.0998 + i / 1000,
                 'close': 1.1003 + i / 1000} for i in range(30)]          # rises 10 pips a bar, never dips back
        rows = [{'atr14': 0.001} for _ in bars]
        walk = [{'change': i == 5, 'target': 'LONG' if i >= 5 else 'FLAT', 'strength': 70, 'reason': ''} for i in range(30)]
        with patch.object(ideas, 'history', lambda *a, **kw: (bars, rows)), patch.object(ideas.algorithms, 'run', lambda *a: walk), \
             patch.object(ideas.regime, 'classify', lambda *a: {'regime': 'TREND_UP'}):
            ideas._MEMO.clear()
            pull = ideas.scorecard(None, 'X', {'timeframe': 'M5'}, 'acc', 'EURUSD', ideas.Selection(entry='PULLBACK', pullback_atr='0.5'),
                                   None, Decimal('0.00001'))
            ideas._MEMO.clear()
            mkt = ideas.scorecard(None, 'X', {'timeframe': 'M5'}, 'acc', 'EURUSD', ideas.Selection(cost_ticks=15), None, Decimal('0.00001'))
        self.assertEqual((pull['all']['n'], pull['unfilled']), (0, 1), 'a limit price never reached is not a win')
        self.assertIn('pullback limit 0.5 ATR', pull['model'])
        self.assertEqual(mkt['all']['n'], 1)
        self.assertAlmostEqual(mkt['all']['avg_r'], 1.9, places=2)   # 2 R target − 15 ticks over a 1.5 ATR (150 tick) stop
        self.assertIn('net of 15 tick(s)', mkt['model'])

    def test_a05_n8n_scan_example_reads_every_page_and_every_end_state(self):
        flow = json.loads((ROOT / 'integrations/n8n/C-strategy-scan.json').read_text())
        nodes = {n['name']: n for n in flow['nodes']}
        rules = [r['outputKey'] for r in nodes['Job state']['parameters']['rules']['values']]
        self.assertEqual(rules, ['SUCCEEDED', 'INCOMPLETE'])
        self.assertEqual(nodes['Job state']['parameters']['options']['fallbackOutput'], 'extra')
        outs = [[x['node'] for x in branch] for branch in flow['connections']['Job state']['main']]
        self.assertEqual(outs, [['All result pages'], ['Incomplete run'], ['Poll limit']])
        pag = nodes['All result pages']['parameters']['options']['pagination']['pagination']
        self.assertIn('next_offset', pag['parameters']['parameters'][0]['value'])
        self.assertIn('next_offset === null', pag['completeExpression'])
        self.assertIn('240', nodes['Poll limit']['parameters']['jsCode'])

    def test_a09_snapshot_size_includes_its_own_metadata(self):
        from corei_os_mini.integration import snapshot
        from corei_os_mini.integration.gateway import GatewayError
        body = {'items': [{'symbol': 'EURUSD', 'note': 'é' * 40, 'timeframes': {}}]}
        probe = json.loads(json.dumps(body))
        size = snapshot._finish(probe, {'reduced': False})
        self.assertEqual(size, len(json.dumps(probe, separators=(',', ':'), default=str)), 'reported size = the body as sent')
        self.assertEqual(probe['output_bytes'], len(json.dumps(probe, separators=(',', ':'), default=str).encode()))
        size = snapshot._fit(json.loads(json.dumps(body)), snapshot.SnapshotIn.model_construct(candles_per_timeframe=10, max_output_chars=10**6))['output_chars']
        out = snapshot._fit(json.loads(json.dumps(body)), snapshot.SnapshotIn.model_construct(candles_per_timeframe=10, max_output_chars=size))
        self.assertEqual(out['output_chars'], len(json.dumps(out, separators=(',', ':'), default=str)), 'exactly at the budget, with its metadata')
        with self.assertRaises(GatewayError):
            snapshot._fit(json.loads(json.dumps(body)), snapshot.SnapshotIn.model_construct(candles_per_timeframe=10, max_output_chars=size - 1))

    def test_a11_one_release_identity(self):
        version = (ROOT / 'VERSION').read_text().strip()
        package = tomllib.loads((ROOT / 'backend/pyproject.toml').read_text())['project']['version']
        ui = json.loads((ROOT / 'ui/package.json').read_text())['version']
        from corei_os_mini.api import app
        self.assertEqual({package, ui, app.version}, {version})
        self.assertRegex(version, r'^\d+\.\d+\.\d+$')
        readme = (ROOT / 'README.md').read_text()
        self.assertIn('pytest', readme)
        self.assertNotIn('the order lifecycle, risk limits and reconciliation are not built yet', readme)

    def test_a13_tca_converts_commission_and_keeps_the_unconvertible(self):
        from corei_os_mini.trading import posttrade
        rows = [{'label': 'A', 'side': 'BUY', 'quantity': '1', 'price': '1', 'slippage': None, 'arrival_price': None, 'latency_ms': None,
                 'currency': 'INR', 'contract_size': '1', 'base_currency': 'INR', 'cost': '100'},
                {'label': 'B', 'side': 'BUY', 'quantity': '1', 'price': '1', 'slippage': None, 'arrival_price': None, 'latency_ms': None,
                 'currency': 'USD', 'contract_size': '1', 'base_currency': 'USD', 'cost': '2'}]

        class Db:
            calls = 0

            def execute(self, *_a):
                Db.calls += 1
                return type('R', (), {'fetchall': staticmethod(lambda: rows if Db.calls % 2 == 1 else [])})()

        rate = {('USD', 'INR'): Decimal(80)}
        with patch.object(posttrade, 'fx_rate', lambda db, a, b: Decimal(1) if a == b else rate.get((a, b))):
            out = posttrade.tca(Db())
        self.assertEqual((out['currency'], out['commission_total'], out['missing_fx']), ('INR', Decimal('260.00'), []),
                         'a tie in account currencies picks by code; US$2 at ₹80 + ₹100 = ₹260')
        rate.clear()
        with patch.object(posttrade, 'fx_rate', lambda db, a, b: Decimal(1) if a == b else None):
            out = posttrade.tca(Db())
        self.assertEqual((out['commission_total'], out['commission_unconverted'], out['missing_fx']), (Decimal('100.00'), {'USD': Decimal('2')}, ['USD']))


twc = _mod('test_workspace_control')


class Desk(twc.WorkspaceControl if hasattr(twc, 'WorkspaceControl') else next(v for v in vars(twc).values()
                                                                                if isinstance(v, type) and hasattr(v, 'setup_desk'))):
    """Desk-level evidence (A01, A07 totals, A12) on the workspace-control fixture; its own tests are not repeated here."""

    def setUp(self):
        super().setUp()

    def run_test_scan(self, desk_id):
        from corei_os_mini import strategy_scan_runs
        run = self.ok(self.alice.post(f'/api/trading/desks/{desk_id}/test'), 202)
        while strategy_scan_runs.step():
            pass
        with self.connect() as db:
            req = db.execute('SELECT request FROM studio_scan_runs WHERE id=%s', (run['id'],)).fetchone()['request']
            res = [r['detail'] for r in db.execute('SELECT detail FROM studio_scan_results WHERE run_id=%s', (run['id'],)).fetchall()]
        return run, req, res

    def test_a01_desk_test_run_uses_the_desk_version_and_source(self):
        tt = _mod('test_trading')
        desk, cfg, (_c, a, _b, ins, s, v1) = self.setup_desk('PAPER')
        self.start(self.plan(a, ins, 'EU_PIN'))
        self.bars(a['id'], tt.series(79, True), tt.NOW - timedelta(minutes=5 * 79))
        v2 = self.ok(self.alice.post(f"/api/config/strategies/{s['id']}/versions",
                                     json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 4, 'slow': 9}}), 201)
        self.ok(self.bob.post(f"/api/config/strategy-versions/{v2['id']}/approve", json={'version': v2['version']}))
        cfg['processing']['strategies'] = [{'strategy_id': s['id'], 'version_id': v1['id']}]   # pinned to v1 though v2 is approved
        self.ok(self.alice.put(f"/api/trading/desks/{desk['id']}", json={'name': desk['name'], 'config': cfg, 'version': desk['version']}))
        run, req, res = self.run_test_scan(desk['id'])
        self.assertTrue(run['pinned'])
        self.assertEqual([(p['strategy_version_id'], p['account_id']) for p in req['pairs']], [(v1['id'], a['id'])])
        self.assertEqual([(r['version'], r['strategy_version_id'], r['selection'], str(r['account_id'])) for r in res],
                         [(1, v1['id'], 'PINNED', a['id'])], 'the result names the exact version and source the desk chose')
        summary = self.ok(self.alice.get(f"/api/trading/studio/scan-runs/{run['id']}"))
        t = summary['totals']
        self.assertEqual(t['checked'], run['total'])
        self.assertEqual(t['checked'], t['signals'] + t['no_trigger'] + t['blocked'] + t['errors'], 'every pair has one fate')

    def test_a01_queued_scan_keeps_the_selected_bars_after_a_correction(self):
        from corei_os_mini import strategy_scan_runs
        tt = _mod('test_trading')
        desk, _cfg, (_c, a, _b, ins, _s, v1) = self.setup_desk('PAPER')
        self.start(self.plan(a, ins, 'EU_FROZEN'))
        start = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=5 * 80)
        prices = tt.series(79, True)
        self.bars(a['id'], prices, start)
        before = self.ok(self.alice.post(f"/api/trading/desks/{desk['id']}/test"), 202)

        with self.connect() as db:
            db.execute("""UPDATE md_bars SET close = close + 0.0001
                          WHERE account_id=%s AND broker_symbol='EURUSD' AND timeframe='M5' AND bar_time=%s""",
                       (a['id'], start + timedelta(minutes=5 * (len(prices) - 1))))
        while strategy_scan_runs.step():
            pass
        after, _request, _results = self.run_test_scan(desk['id'])
        self.assertNotEqual(before['manifest']['digest'], after['manifest']['digest'])

        path = '/api/trading/studio/scan-runs/'
        original = self.ok(self.alice.get(path + before['id'] + '/results'))['items'][0]
        corrected = self.ok(self.alice.get(path + after['id'] + '/results'))['items'][0]
        self.assertEqual(original['strategy_version_id'], v1['id'])
        self.assertEqual(Decimal(original['reference_close']), Decimal(str(prices[-1])))
        self.assertNotEqual(original['source_revision'], corrected['source_revision'])
        self.assertEqual(original['bar_time'], corrected['bar_time'])

    def test_a01_observe_test_run_includes_the_shadow_draft(self):
        connection, a, _b, ins = self.real_account('DEMO')
        self.start(self.plan(a, ins, 'EU_DRAFT'))
        s = self.ok(self.alice.post('/api/config/strategies', json={'code': 'WS_SHADOW_T', 'name': 'draft'}), 201)
        v = self.ok(self.alice.post(f"/api/config/strategies/{s['id']}/versions",
                                    json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 5}}), 201)
        cfg = {'input': {'sources': [connection['id']], 'instruments': [ins['id']], 'timeframes': ['M5']},
               'processing': {'strategies': [{'strategy_id': s['id']}]}, 'output': {'environment': 'OBSERVE', 'accounts': [a['id']]}}
        desk = self.ok(self.alice.post('/api/trading/desks', json={'name': 'Shadow test', 'config': cfg}), 201)
        _run, req, res = self.run_test_scan(desk['id'])
        self.assertEqual(req['pairs'][0]['strategy_version_id'], v['id'])
        self.assertEqual((res[0]['version_state'], res[0]['version']), ('DRAFT', 1), 'the draft is evaluated, labelled, never "no approved version"')

    def test_a12_live_start_rule_follows_the_operating_mode(self):
        from corei_os_mini import platform_mode
        _desk, cfg, _ = self.setup_desk('LIVE', 'LIVE')
        real = platform_mode.get
        for mode, live_start, title in (('TEAM', 'SECOND_PERSON', 'LIVE needs a second person'), ('SOLO', 'SELF', 'LIVE start · SOLO operating mode')):
            with patch.object(platform_mode, 'get', lambda db, m=mode: {**real(db), 'operating': m}):
                plan = self.ok(self.alice.post('/api/trading/desks/plan', json=cfg))
            self.assertEqual((plan['approval']['operating'], plan['approval']['live_start']), (mode, live_start))
            self.assertIn(title, {c['title'] for c in plan['checks']})


# The fixture's own tests run in test_workspace_control.py; only the tests defined here run in this class.
for _name in [n for n in dir(Desk) if n.startswith('test_') and n not in vars(Desk)]:
    setattr(Desk, _name, None)

if __name__ == '__main__':
    unittest.main()
