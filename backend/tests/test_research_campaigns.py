from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from corei_os_mini import research_campaigns as research
from corei_os_mini.trading import backtest, governance
import test_market_data as fixtures


def bars(count):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [{'bar_time': start + timedelta(hours=i), 'open': Decimal('100') + i % 12,
             'high': Decimal('101') + i % 12, 'low': Decimal('99') + i % 12,
             'close': Decimal('100') + i % 12, 'ticks': 50, 'volume': 50} for i in range(count)]


def targets(history):
    return [{'target': 'LONG' if i % 12 < 5 else 'FLAT', 'change': i % 12 in (0, 5),
             'reason': 'fixture'} for i in range(len(history))]


def test_commission_is_charged_on_both_sides_and_equity_follows_fill_time():
    history = bars(4)
    walk = [{'target': state, 'reason': ''} for state in ('LONG', 'FLAT', 'FLAT', 'FLAT')]
    result = backtest.simulate(history, walk, {'tick_size': '1', 'contract_size': '10'},
                               Decimal(1), 0, Decimal(2), Decimal(100), 'H1')
    assert result['metrics']['net_pnl'] == '6.00'
    assert result['trades'][0]['pnl'] == '6.00'
    assert result['equity'][0]['t'] == history[1]['bar_time'].isoformat()
    assert result['equity'][-1]['equity'] == '106.00'


def test_daily_portfolio_carries_previous_mark_and_shares_capital():
    result = research.combine_equity([{'2026-01-01': '90', '2026-01-03': '125'},
                                      {'2026-01-02': '110'}], Decimal(100))
    assert [row['equity'] for row in result['equity']] == ['95.00', '100.00', '117.50']
    assert result['daily_drawdown_pct'] == '5.00'


def test_cost_matrix_holds_back_a_fresh_entry_until_the_first_transition():
    assert [r['target'] for r in research.fresh_targets([
        {'target': 'LONG', 'change': False}, {'target': 'LONG', 'change': False}, {'target': 'FLAT', 'change': True},
    ])] == ['FLAT', 'FLAT', 'FLAT']


class ResearchCampaigns(fixtures.MarketData):
    test_plans_estimate_controls_and_jobs = None
    test_collector_end_to_end = None
    test_refused_login_reported_once_and_on_overview = None

    root_api = '/api/trading/research-campaigns'

    def create_campaign(self, scope):
        return self.ok(self.alice.post(self.root_api, json={
            'name': 'Research qualification', 'scope': scope, 'timeframes': ['H1'],
            'start': '2026-01-01', 'holdout': '2026-01-05', 'end': '2026-01-10', 'min_trades': 2,
        }), 201)

    def test_queue_pause_resume_freeze_review_and_stage_a_scoped_draft(self):
        _, (account, _, _), instrument = self.setup_accounts()
        self.plan(account, instrument, 'RESEARCH')
        second = self.ok(self.alice.post('/api/config/instruments', json={
            'symbol': 'GBPUSD', 'name': 'Pound / US dollar', 'asset_class': 'FX', 'base_currency': 'GBP', 'quote_currency': 'USD',
            'price_precision': 5, 'quantity_precision': 2, 'tick_size': '0.00001', 'min_quantity': '0.01', 'quantity_step': '0.01',
            'contract_size': '100000', 'contract_unit': 'GBP',
        }), 201)
        self.plan(account, second, 'RESEARCH_GBP', broker_symbol='GBPUSD')
        strat = self.ok(self.alice.post('/api/config/strategies', json={'code': 'BASELINE', 'name': 'Baseline'}), 201)
        version = self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions", json={
            'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'H1', 'fast': 3, 'slow': 5},
        }), 201)
        history = [{**r, 'open': r['open'] / 100, 'high': r['high'] / 100,
                    'low': r['low'] / 100, 'close': r['close'] / 100} for r in bars(216)]
        with self.connect() as db, db.cursor() as cur:
            cur.executemany("""
                INSERT INTO md_bars(account_id,broker_symbol,timeframe,bar_time,open,high,low,close,ticks,volume,source)
                VALUES (%s,%s,'H1',%s,%s,%s,%s,%s,50,50,'BROKER')
            """, [(account['id'], symbol, r['bar_time'], r['open'], r['high'], r['low'], r['close'])
                  for symbol in ('EURUSD', 'GBPUSD') for r in history])
        request = {'name': 'Scope preview', 'scope': 'BOTH', 'recipe_keys': ['BASELINE v1'], 'min_trades': 2,
                   'timeframes': ['H1'], 'start': '2026-01-01', 'holdout': '2026-01-05', 'end': '2026-01-10'}
        preview = self.ok(self.alice.post(self.root_api + '/preflight', json=request))
        self.assertEqual(preview, {'cases': 2, 'eligible': 2, 'reasons': {}})
        full = self.ok(self.alice.post(self.root_api + '/preflight?check_history=true', json=request))
        self.assertEqual(full, {**preview, 'history_ready': 2, 'history_pending': 0})
        blocked = self.ok(self.alice.post(self.root_api + '/preflight?check_history=true', json={**request, 'capital': '1'}))
        self.assertEqual(blocked['eligible'], 0)
        self.assertEqual(blocked['reasons'], {'Minimum order notional exceeds the research capital.': 2})
        short = self.ok(self.alice.post(self.root_api + '/preflight?check_history=true',
                                       json={**request, 'holdout': '2026-01-15', 'end': '2026-01-17'}))
        self.assertEqual(short['reasons'], {'Insufficient closed bars in the screening or holdout window, or the bar limit was reached.': 2})
        self.ok(self.alice.post(self.root_api + '/preflight', json={**request, 'recipe_keys': ['unknown']}), 422)
        self.assertEqual(self.ok(self.alice.get(self.root_api))['items'], [])
        run = self.ok(self.alice.post(self.root_api, json=request), 201)
        url = f"{self.root_api}/{run['id']}"
        self.assertEqual(run['cases'], 2)
        scoped = self.ok(self.alice.get(self.root_api, params={'strategy_version_id': version['id']}))
        self.assertEqual([i['id'] for i in scoped['items']], [run['id']])
        self.assertEqual(self.ok(self.alice.get(self.root_api, params={'strategy_version_id': str(uuid4())}))['items'], [])
        self.ok(self.alice.post(url + '/control/pause'))
        self.assertFalse(research.step())
        self.ok(self.alice.post(url + '/control/resume'))
        with patch.object(research.algorithms, 'run', side_effect=lambda a, p, b, f: targets(b)):
            self.assertTrue(research.step())
            self.assertTrue(research.step())
            self.assertFalse(research.step())
            results = self.ok(self.alice.get(url + '/results?status=CANDIDATE'))['items']
            self.assertEqual(len(results), 2)
            self.assertGreater(Decimal(results[0]['detail']['holdout']['Extreme']['net_pnl']), 0)
            key = {'instrument': 'EURUSD', 'timeframe': 'H1', 'recipe': 'BASELINE v1'}
            self.ok(self.alice.post(url + '/paper-draft', json=key), 422)
            legs = [key, {**key, 'instrument': 'GBPUSD'}]
            proposed = self.ok(self.alice.post(url + '/shortlist', json={'timeframe': 'H1'}))
            self.assertEqual(proposed['items'], legs)
            combined = self.ok(self.alice.post(url + '/portfolio', json={'candidates': legs}), 201)
            self.assertEqual(combined['capital_per_instrument'], '5000.00')
            self.assertGreater(Decimal(combined['return_pct']), Decimal(combined['high_cost']['return_pct']))
            self.assertTrue(all(x['allocation']['Typical']['trades'] > 0 for x in combined['members']))
            review = self.ok(self.bob.post(url + '/review', json={
                'candidate': key, 'decision': 'PAPER_CANDIDATE', 'reason': 'Inspected both cost periods',
            }), 201)
            self.assertEqual(len(review['input_digest']), 64)
            draft = self.ok(self.alice.post(url + '/paper-draft', json=key), 201)
            self.assertEqual(self.ok(self.alice.post(url + '/paper-draft', json=key), 201)['version_id'], draft['version_id'])
        paper_runs = self.ok(self.alice.get('/api/trading/backtests', params={'strategy_version_id': draft['version_id']}))
        self.assertEqual([item['id'] for item in paper_runs['items']], [draft['backtest_id']])
        scoped_drafts = self.ok(self.alice.get(self.root_api, params={'strategy_version_id': draft['version_id']}))
        self.assertEqual([item['id'] for item in scoped_drafts['items']], [run['id']])
        with self.connect() as db:
            bt = db.execute('SELECT settings FROM tr_backtests WHERE id=%s', (draft['backtest_id'],)).fetchone()
            self.assertEqual(bt['settings']['research_campaign'], run['id'])
            ev = governance.evidence(db, draft['version_id'], instrument['id'])
            self.assertEqual(ev['backtest']['id'], draft['backtest_id'])
            self.assertIsNone(governance.evidence(db, draft['version_id'], uuid4())['backtest'])
            self.assertEqual(db.execute('SELECT count(*) AS n FROM cfg_deployments').fetchone()['n'], 0)

    def test_catalogue_matrix_records_all_pairs_even_without_history(self):
        self.setup_accounts()
        with self.connect() as db:
            db.execute("""
                INSERT INTO cfg_instruments(id,symbol,name,asset_class,base_currency,quote_currency,price_precision,
                   quantity_precision,tick_size,min_quantity,quantity_step,contract_size,contract_unit,status)
                SELECT gen_random_uuid(),'FXTEST' || n, 'FX fixture', asset_class, base_currency, quote_currency,
                   price_precision, quantity_precision, tick_size,min_quantity,quantity_step,contract_size,contract_unit,status
                FROM cfg_instruments CROSS JOIN generate_series(1,99) n WHERE symbol='EURUSD'
            """)
        run = self.create_campaign('CATALOGUE')
        self.assertGreaterEqual(run['cases'], 10000)
        for _ in range(100):
            self.assertTrue(research.step())
        self.assertFalse(research.step())
        saved = self.ok(self.alice.get(f"{self.root_api}/{run['id']}"))
        self.assertEqual(saved['status'], 'COMPLETED')
        self.assertEqual(saved['jobs'], {'total': 100, 'done': 100})
        self.assertEqual(sum(r['count'] for r in saved['counts']), run['cases'])
        self.assertFalse(any(r['status'] == 'CANDIDATE' for r in saved['counts']))
