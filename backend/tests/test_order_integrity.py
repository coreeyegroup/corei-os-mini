from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

import csv
import io
import json
from uuid import uuid4

from corei_os_mini import config_store as store
from corei_os_mini.strategy_scan_runs import result_fingerprint
from corei_os_mini.trading import oms, risk
from test_market_data import MarketData


class OrderIntegrity(MarketData):
    test_plans_estimate_controls_and_jobs = None
    test_collector_end_to_end = None

    def setUp(self):
        super().setUp()
        market = patch('corei_os_mini.md.markets.is_open', return_value=True)
        self.market = market.start()
        self.addCleanup(market.stop)
        self.connection, (self.a, self.b, _), self.instrument = self.setup_accounts()
        self.start(self.plan(self.a, self.instrument, 'A_MAIN'))
        self.start(self.plan(self.b, self.instrument, 'B_BACKUP', role='BACKUP'))
        self.clock = datetime.now(timezone.utc) - timedelta(seconds=2)
        self.quote(self.a, '1.10000', '1.10010')
        self.quote(self.b, '1.10020', '1.10030', received=self.clock - timedelta(seconds=1))

    def quote(self, account, bid, ask, *, source=None, received=None):
        with self.connect() as db:
            db.execute("INSERT INTO md_latest(account_id, broker_symbol, bid, ask, source_time, received_at, seq) "
                       "VALUES (%s, 'EURUSD', %s, %s, %s, %s, 1) ON CONFLICT (account_id, broker_symbol) DO UPDATE "
                       "SET bid=EXCLUDED.bid, ask=EXCLUDED.ask, source_time=EXCLUDED.source_time, received_at=EXCLUDED.received_at",
                       (account['id'], bid, ask, source or self.clock, received or self.clock))

    def payload(self, **fields):
        return {'account_id': self.a['id'], 'instrument_id': self.instrument['id'], 'side': 'BUY',
                'quantity': '0.10', 'ticket_key': 'sample-ticket', **fields}

    def match(self, *, seconds=0):
        with store.transaction() as db:
            return oms.match(db, self.clock + timedelta(seconds=seconds))

    def test_only_fresh_pinned_quotes_in_open_market_reach_match(self):
        data = self.payload(order_type='LIMIT', limit_price='1.09950', stop_loss='1.09500', take_profit='1.10500')
        order = self.ok(self.alice.post('/api/trading/orders', json=data), 201)
        self.assertEqual(order['state'], 'ACKNOWLEDGED')
        self.assertEqual(order['decision_quote']['account_id'], self.a['id'])

        self.quote(self.b, '1.09910', '1.09920')
        self.assertEqual(self.match()['filled'], 0, 'a fresh backup crossing the level cannot switch the working order')
        self.quote(self.a, '1.09910', '1.09920', source=self.clock - timedelta(minutes=5))
        self.assertEqual(self.match()['filled'], 0, 'a delayed tick may arrive just now')
        self.quote(self.a, '1.09910', '1.09920')
        self.market.return_value = False
        self.assertEqual(self.match()['filled'], 0)
        self.market.return_value = True
        kill = risk.engage('alice', risk.KillIn(scope='ACCOUNT', target_id=self.a['id'], reason='Synthetic order check'))
        self.assertEqual(self.match()['filled'], 0)
        detail = self.ok(self.alice.get(f"/api/trading/orders/{order['id']}"))
        blocks = [event['detail']['match_blocked'][0] for event in detail['events'] if event['detail'].get('match_blocked')]
        self.assertEqual([r.partition(':')[0] for r in blocks], ['STALE_PRICE', 'MARKET_CLOSED', 'KILL_SWITCH_ACCOUNT'])
        risk.release('bob', kill['id'], 'Synthetic resume')
        self.assertEqual(self.match()['filled'], 1)
        self.assertEqual(self.match()['filled'], 0)
        detail = self.ok(self.alice.get(f"/api/trading/orders/{order['id']}"))
        self.assertEqual(detail['events'][-1]['detail']['fill_quote']['account_id'], self.a['id'])
        self.assertEqual(Decimal(detail['fills'][0]['price']), Decimal('1.09920'))
        position = self.ok(self.alice.get('/api/trading/portfolio/positions'))['items'][0]
        self.assertEqual((Decimal(position['stop_loss']), Decimal(position['take_profit'])), (Decimal('1.095'), Decimal('1.105')))

    def test_protection_uses_fresh_opening_source_and_closes_exact_paper_book_under_kill(self):
        order = self.ok(self.alice.post('/api/trading/orders', json=self.payload(stop_loss='1.09900')), 201)
        self.assertEqual(order['state'], 'FILLED')
        self.quote(self.b, '1.09890', '1.09900')
        self.quote(self.a, '1.09890', '1.09900', source=self.clock - timedelta(minutes=5))
        risk.engage('alice', risk.KillIn(scope='FIRM', reason='Synthetic firm pause'))
        with store.transaction() as db:
            self.assertEqual(oms.protect(db, self.clock)['protective_exits'], 0)
        self.quote(self.a, '1.09890', '1.09900')
        with store.transaction() as db:
            self.assertEqual(oms.protect(db, self.clock)['protective_exits'], 1)
            self.assertEqual(oms.protect(db, self.clock)['protective_exits'], 0)
            no_position = oms.place(db, account_id=self.a['id'], instrument_id=self.instrument['id'], side='SELL',
                                    quantity=Decimal('0.1'), seed='would-reverse', actor='protect', source='PROTECT', flatten=True)
            self.assertEqual(no_position['state'], 'REJECTED')
            self.assertTrue(any(reason.startswith('REDUCE_ONLY:') for reason in no_position['reasons']))
        self.assertEqual(self.ok(self.alice.get('/api/trading/portfolio/positions'))['items'], [])

    def test_concurrent_manual_retries_replay_original_split_after_prices_change(self):
        payload = self.payload(route='SPLIT_EQUAL', route_accounts=[self.a['id'], self.b['id']], quantity='0.20',
                               order_type='LIMIT', limit_price='1.099')
        request = oms.TicketIn.model_validate(payload)
        barrier = Barrier(2)

        def submit():
            barrier.wait()
            return oms.ticket('alice', request)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            replies = [future.result(timeout=20) for future in futures]
        original, retry = sorted(replies, key=lambda result: result.get('duplicate', False))
        self.assertTrue(retry['duplicate'])
        order_ids = [o['id'] for o in original['legs']]
        self.assertEqual([o['id'] for o in retry['legs']], order_ids)
        self.quote(self.b, '1.10000', '1.10001')
        retry = self.ok(self.alice.post('/api/trading/orders', json={**payload, 'quantity': '0.2000'}), 201)
        self.assertEqual([o['id'] for o in retry['legs']], order_ids)
        for change in ({'side': 'SELL'}, {'mode': 'BROKER'}, {'time_in_force': 'DAY'}, {'stop_loss': '1.09'},
                       {'quantity': '0.21'}, {'limit_price': '1.098'}, {'route_accounts': [self.a['id']]}):
            self.ok(self.alice.post('/api/trading/orders', json={**payload, **change}), 409)
        self.ok(self.bob.post('/api/trading/orders', json=payload), 409)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM oms_orders').fetchone()['n'], 2)

    def test_evaluation_and_exact_scan_result_are_preserved_with_final_order_terms(self):
        plan = {'side': 'BUY', 'entry': '1.1001', 'stop': '1.095', 'target1': '1.105'}
        evaluation = {'symbol': 'EURUSD', 'instrument_id': self.instrument['id'], 'account_id': self.a['id'],
                      'timeframe': 'M5', 'bar_time': self.clock, 'input_fingerprint': 'demo', 'decision': 'BUY', 'plan': plan}
        with patch('corei_os_mini.trading.execution_intel.evaluate', return_value=evaluation):
            recorded = self.ok(self.alice.post('/api/trading/ei/evaluate', json={
                'account_id': self.a['id'], 'instrument_id': self.instrument['id'], 'symbol': 'EURUSD', 'profile': {},
            }))
        evidence = {'kind': 'EI_EVALUATION', 'evaluation_id': recorded['evaluation_id']}
        data = self.payload(origin=evidence, stop_loss='1.096', take_profit='1.106')
        self.ok(self.bob.post('/api/trading/orders', json=data), 404)
        ordered = self.ok(self.alice.post('/api/trading/orders', json=data), 201)
        self.assertEqual(ordered['state'], 'FILLED')
        detail = self.ok(self.alice.get(f"/api/trading/orders/{ordered['id']}"))
        self.assertEqual(detail['ticket_origin']['plan'], plan)
        self.assertEqual(detail['ticket_origin']['evaluation_id'], recorded['evaluation_id'])
        self.assertEqual(Decimal(detail['submitted_terms']['stop_loss']), Decimal('1.096'))
        self.assertEqual(detail['created_by'], 'alice')
        self.assertTrue(detail['risk']['approved'])
        self.assertEqual(len(detail['fills']), 1)

        run = uuid4()
        scan = {'instrument_symbol': 'EURUSD', 'strategy_code': 'EMA_FAST', 'entry': '1.1001', 'stop_loss': '1.096'}
        with self.connect() as db:
            db.execute("INSERT INTO studio_scan_runs (id, operator, mode, request, instruments, strategies) "
                       "VALUES (%s, 'alice', 'instrument', '{}', '[]', '[]')", (run,))
            db.execute("INSERT INTO studio_scan_results (run_id, instrument, strategy, status, detail) "
                       "VALUES (%s, 'EURUSD', 'EMA_FAST', 'SIGNAL', %s)", (run, json.dumps(scan)))
        data = self.payload(ticket_key='scan-ticket', origin={
            'kind': 'RESEARCH_SCAN', 'run_id': str(run), 'instrument': 'EURUSD', 'strategy': 'EMA_FAST', 'result_fingerprint': '0' * 64,
        })
        self.ok(self.alice.post('/api/trading/orders', json=data), 409)
        data['origin']['result_fingerprint'] = result_fingerprint(scan)
        order = self.ok(self.alice.post('/api/trading/orders', json=data), 201)
        self.assertEqual(order['ticket_origin']['result'], scan)
        csv_response = self.alice.get('/api/trading/posttrade/export/orders.csv')
        self.assertEqual(csv_response.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(csv_response.text)))
        self.assertEqual(json.loads(rows[0]['ticket_origin'])['run_id'], str(run))
        event_response = self.alice.get(f"/api/trading/posttrade/export/events.csv?search={ordered['id']}")
        detail = [json.loads(row['detail']) for row in csv.DictReader(io.StringIO(event_response.text))]
        self.assertTrue(any(info.get('fill_quote') and info['fill_quote']['account_id'] == self.a['id'] for info in detail))
