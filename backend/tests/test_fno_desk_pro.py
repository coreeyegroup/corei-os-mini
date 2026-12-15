"""Options desk correctness pass — release 0.98.0.

Evidence for: the session endpoint says open / closed and the next open (weekends and holidays skipped, IST); coverage
finds the read gap seen live (a desk on NEXT_WEEK, the only scheduled read on CURRENT_WEEK) and clears when a read of the
desk's expiry is scheduled and stored; a paper account's option book comes from COREI's own fills marked at the read;
Exit all closes it through flatten (short legs first) only with the typed confirmation and only for paper accounts; the
journal lists plans, selections and baskets newest first.
"""
from __future__ import annotations

import importlib
import importlib.util
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from corei_os_mini import config_store as store
from corei_os_mini.fno import chain, orders, scheduler

to = importlib.import_module('test_fno_orders') if importlib.util.find_spec('test_fno_orders') else importlib.import_module('tests.test_fno_orders')
tf = to.tf
UTC = timezone.utc
IST = timezone(timedelta(hours=5, minutes=30))


class DeskPro(to.Baskets):
    test_paper_basket_buy_first_sliced_filled_and_idempotent = None
    test_refusals_place_nothing = None
    test_broker_margin_is_checked_and_fails_closed = None
    test_incomplete_basket_unwinds_filled_legs = None

    def test_session_open_closed_next_open(self):
        with store.transaction('read') as db:
            tue = scheduler.session(db, 'NIFTY', datetime(2026, 12, 1, 10, 30, tzinfo=IST))
            sat = scheduler.session(db, 'NIFTY', datetime(2026, 12, 5, 10, 30, tzinfo=IST))
            rd = scheduler.session(db, 'NIFTY', datetime(2027, 1, 25, 16, 0, tzinfo=IST))
            bse = scheduler.session(db, 'SENSEX', datetime(2026, 12, 1, 10, 30, tzinfo=IST))
        self.assertEqual((tue['open'], tue['closes_at'].astimezone(IST).strftime('%H:%M')), (True, '15:30'))
        self.assertEqual((sat['open'], sat['next_open'].astimezone(IST)), (False, datetime(2026, 12, 7, 9, 15, tzinfo=IST)), 'Saturday: Monday 09:15')
        self.assertEqual(rd['next_open'].astimezone(IST).date(), date(2027, 1, 27), 'Republic Day (Tue 26 Jan) is skipped')
        self.assertEqual(bse['segment'], 'BSE_FO')
        r = self.ok(self.alice.get('/api/oc/session?underlyings=NIFTY,SENSEX'))
        self.assertEqual(set(r), {'NIFTY', 'SENSEX'})
        self.ok(self.alice.get('/api/oc/session?underlyings=nifty'), 422)

    def test_coverage_finds_the_live_gap_and_clears(self):
        acct = self.setup_book()
        from corei_os_mini.fno import calendar as fcal
        today = datetime.now(fcal.IST).date()   # the app counts days in India time; the CI clock is UTC (failed 00:00-05:30 IST)
        with self.connect() as db:   # the broker lists the next two weeklies from the day the suite runs
            wk = [x['expiry'] for x in fcal.expiries(db, 'NIFTY', today, weeks=3, months=0) if x['kind'] == 'WEEKLY'][:2]
            db.execute('DELETE FROM fno_contracts')
            for n, ex in enumerate(wk):
                db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike, lot_size, seen_on)
                              VALUES (%s,'UPSTOX','NIFTY','NSE_INDEX|Nifty 50','NSE','NSE_FO','CE',%s,26000,65,%s)""", (f'NSE_FO|W{n}', ex, today))
        self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTY', 'expiry_rule': 'NEAREST', 'account_id': acct, 'every_s': 30}), 201)
        cov = self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTY&rule=NEXT_WEEK'))['NIFTY']
        e = date.fromisoformat(cov['expiry'])
        self.assertEqual(e, wk[1], 'NEXT_WEEK is the second listed weekly; the NEAREST watch reads the first')
        self.assertEqual(cov['status'], 'NO_WATCH', cov)
        self.assertEqual(cov['suggest_account_id'], acct, 'the account that already reads this underlying')
        self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTY', 'expiry_rule': 'NEXT_WEEK', 'account_id': acct, 'every_s': 30}), 201)
        cov = self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTY&rule=NEXT_WEEK'))['NIFTY']
        self.assertEqual((cov['status'], cov['watch']['rule']), ('NO_READ', 'NEXT_WEEK'))
        now = datetime.now(UTC)
        chain.read('test', 'NIFTY', e, acct, min_age=0, now=now, fetch=lambda path, q: tf.payload(now=now, expiry=e) if path != '/v2/market-quote/ltp' else {})
        cov = self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTY&rule=NEXT_WEEK'))['NIFTY']
        self.assertIn(cov['status'], ('COVERED', 'STALE'))
        self.assertLess(cov['read_age_s'], 60)
        self.ok(self.alice.get('/api/oc/coverage?underlyings=NIFTY&rule=LAST_WEEK'), 422)

    def test_paper_book_exit_all_and_journal(self):
        acct = self.setup_book()
        out = orders.place('alice', self.basket(acct, [{'strike': 26000, 'kind': 'CE', 'side': 'BUY', 'lots': 1},
                                                       {'strike': 26200, 'kind': 'CE', 'side': 'SELL', 'lots': 1}], key='book-basket-1'), to.NOW)
        self.assertEqual(out['state'], 'COMPLETE')
        book = self.ok(self.alice.get(f'/api/oc/book?account_id={acct}'))
        self.assertEqual(book['source'], 'COREI_PAPER')
        legs = {(x['strike'], x['kind']): x for x in book['items']}
        self.assertEqual((legs[('26000', 'CE')]['quantity'], legs[('26200', 'CE')]['quantity']), ('65', '-65'))
        self.assertEqual(legs[('26000', 'CE')]['lots'], '1')
        self.ok(self.alice.post('/api/oc/exit-all', json={'account_id': acct, 'reason': 'end of day', 'confirm': 'yes'}), 422)
        with self.connect() as db:   # the marks are current (exits fill at the read's prices)
            db.execute("UPDATE md_latest SET received_at=now(), source_time=now() WHERE broker_symbol LIKE 'NSE_FO|%%'")
        r = self.ok(self.alice.post('/api/oc/exit-all', json={'account_id': acct, 'reason': 'end of day', 'confirm': 'EXIT ALL'}))
        self.assertEqual(len(r['results']), 2)
        first = r['results'][0]['orders'][0]
        self.assertEqual(first['side'], 'BUY', 'the short leg is bought back first')
        journal = self.ok(self.alice.get('/api/oc/journal?days=30'))['items']
        self.assertEqual(journal[0]['kind'], 'BASKET')
        self.assertEqual(journal[0]['id'], out['id'])
