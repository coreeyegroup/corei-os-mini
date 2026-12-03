"""Options baskets through risk and the order engine — release 0.95.0.

Evidence for: legs are sent buy-first; quantity is lots × lot size, sliced in whole lots below the freeze quantity; limits
are marketable LIMIT IOC from the read's bid/ask ± buffer ticks on the tick; the contract becomes an OPTION instrument on
its market (NSE_FO) with the account's Upstox key; the read's prices reach md_latest so the order engine quotes them; a
paper basket fills through oms.place; a risk refusal of any slice places nothing; a stale read or a bad stop is refused
with its reason; BROKER needs the broker's margin within the available margin (and refuses when it cannot be read); the
same ticket key never places twice; an incomplete basket is unwound through flatten and a complete one is not.
"""
from __future__ import annotations

import importlib
import importlib.util
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from corei_os_mini import config_store as store
from corei_os_mini.fno import chain, orders

tf = importlib.import_module('test_fno') if importlib.util.find_spec('test_fno') else importlib.import_module('tests.test_fno')
tmd = tf.tmd
UTC = timezone.utc
NOW = datetime(2026, 12, 2, 5, 0, tzinfo=UTC)      # Wednesday 10:30 IST: NSE F&O open
EX = date(2026, 12, 8)


class Baskets(tmd.MarketData):
    def setup_book(self, lot=65, freeze=1800):
        p = self.ok(self.alice.post('/api/trading/paper-accounts', json={'code': 'PAPER_FNO', 'name': 'F&O paper', 'currency': 'INR',
                                                                          'amount': '1000000', 'scope': 'INDIA', 'reason': 'options basket test'}), 201)
        acct = p['account_id'] if 'account_id' in p else p['id']
        with self.connect() as db:
            for k in range(25500, 26550, 50):
                for kind in ('CE', 'PE'):
                    db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike,
                                                            lot_size, freeze_qty, tick_size, trading_symbol, seen_on)
                                  VALUES (%s,'UPSTOX','NIFTY','NSE_INDEX|Nifty 50','NSE','NSE_FO',%s,%s,%s,%s,%s,0.05,%s,%s)""",
                               (f'NSE_FO|{k}{kind}', kind, EX, k, lot, freeze, f'NIFTY {k} {kind} 08 DEC 26', NOW.date()))
        chain.read('test', 'NIFTY', EX, acct, min_age=0, fetch=lambda path, q: tf.payload(now=NOW, expiry=EX) if path != '/v2/market-quote/ltp' else {}, now=NOW)
        return acct

    def basket(self, acct, legs, **kw):
        return orders.BasketIn(account_id=acct, underlying='NIFTY', expiry=EX, legs=legs, ticket_key=kw.pop('key', uuid4().hex[:16]), **kw)

    def test_paper_basket_buy_first_sliced_filled_and_idempotent(self):
        acct = self.setup_book(lot=65, freeze=1800)
        legs = [{'strike': 26200, 'kind': 'CE', 'side': 'SELL', 'lots': 30}, {'strike': 26400, 'kind': 'CE', 'side': 'BUY', 'lots': 30}]
        pv = orders.preview('alice', self.basket(acct, legs), NOW)
        self.assertEqual([(x['side'], x['strike']) for x in pv['legs']], [('BUY', '26400'), ('SELL', '26200')], 'buy legs first')
        self.assertEqual(pv['legs'][0]['quantity'], '1950')
        self.assertEqual(pv['legs'][0]['slices'], ['1755', '195'], '27 lots (1755) is the largest whole-lot slice below 1800')
        b, a = Decimal(pv['legs'][0]['bid']), Decimal(pv['legs'][0]['ask'])
        up = lambda v: (v / Decimal('0.05')).to_integral_value('ROUND_CEILING') * Decimal('0.05')   # noqa: E731
        down = lambda v: (v / Decimal('0.05')).to_integral_value('ROUND_FLOOR') * Decimal('0.05')   # noqa: E731
        self.assertEqual(Decimal(pv['legs'][0]['limit_price']), up(a + Decimal('0.20')), 'buy limit = ask + 4 ticks, up to the tick')
        self.assertEqual(Decimal(pv['legs'][1]['limit_price']), down(Decimal(pv['legs'][1]['bid']) - Decimal('0.20')), 'sell limit = bid − 4 ticks, down to the tick')
        self.assertTrue(pv['can_place'], pv['problems'])
        self.assertEqual(pv['orders'], 4)
        data = self.basket(acct, legs, key='basket-one-01')
        out = orders.place('alice', data, NOW)
        self.assertEqual((out['state'], len(out['orders'])), ('COMPLETE', 4), out)
        self.assertTrue(all(o['state'] == 'FILLED' for o in out['orders']))
        with self.connect() as db:
            ins = db.execute("SELECT * FROM cfg_instruments WHERE symbol='NIFTY261208C26400'").fetchone()
            self.assertEqual((ins['asset_class'], ins['market'], ins['option_type'], ins['lot_size']), ('OPTION', 'NSE_FO', 'CE', Decimal(65)))
            o = db.execute('SELECT * FROM oms_orders WHERE id=%s', (out['orders'][0]['id'],)).fetchone()
            self.assertEqual((o['order_type'], o['time_in_force'], o['broker_symbol'], o['side']), ('LIMIT', 'IOC', 'NSE_FO|26400CE', 'BUY'))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM md_latest WHERE broker_symbol LIKE 'NSE_FO|%%'").fetchone()['n'], 2,
                             "the read's prices for the registered contracts")
        again = orders.place('alice', data, NOW)
        self.assertTrue(again['duplicate'])
        self.assertEqual(again['id'], out['id'], 'the same ticket key never places twice')
        self.ok(self.alice.post(f"/api/oc/baskets/{out['id']}/unwind", json={'reason': 'test'}), 409)   # complete: nothing to unwind
        listed = self.ok(self.alice.get('/api/oc/baskets'))['items']
        self.assertEqual(listed[0]['id'], out['id'])

    def test_refusals_place_nothing(self):
        acct = self.setup_book()
        one = [{'strike': 26000, 'kind': 'CE', 'side': 'BUY', 'lots': 1}]
        stale = orders.preview('alice', self.basket(acct, one), NOW + timedelta(minutes=10))
        self.assertFalse(stale['can_place'])
        self.assertTrue(any(p.startswith('STALE_READ') for p in stale['problems']))
        badstop = orders.preview('alice', self.basket(acct, one, stop_loss=Decimal('100000')), NOW)
        self.assertIn('The stop must be below the entry.', badstop['problems'])
        multi = orders.preview('alice', self.basket(acct, one + [{'strike': 26100, 'kind': 'CE', 'side': 'SELL', 'lots': 1}], stop_loss=Decimal('1')), NOW)
        self.assertTrue(any('single call or put' in p for p in multi['problems']))
        sell = [{'strike': 25900, 'kind': 'PE', 'side': 'SELL', 'lots': 1}]   # 0.97.0: a sold leg's stop is above the entry, its target below
        wrong = orders.preview('alice', self.basket(acct, sell, stop_loss=Decimal('1'), take_profit=Decimal('100000')), NOW)
        self.assertIn('The stop must be above the entry.', wrong['problems'])
        self.assertIn('The target must be below the entry.', wrong['problems'])
        right = orders.preview('alice', self.basket(acct, sell, stop_loss=Decimal('100000'), take_profit=Decimal('1')), NOW)
        self.assertFalse([p for p in right['problems'] if 'stop' in p or 'target' in p], right['problems'])
        with self.assertRaises(Exception) as e:
            orders.place('alice', self.basket(acct, one), NOW + timedelta(minutes=10))
        self.assertIn('not placed', str(e.exception.detail))
        # risk refuses a slice (an instrument kill switch on the second leg): the whole basket rolls back
        with self.connect() as db:
            n0 = db.execute('SELECT count(*) AS n FROM oms_orders').fetchone()['n']
        with store.transaction() as db:
            c = dict(db.execute("SELECT * FROM fno_contracts WHERE instrument_key='NSE_FO|26100CE'").fetchone())
            iid = orders.register(db, c, acct, 'alice')
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'INSTRUMENT', 'target_id': iid, 'kind': 'MAX_POSITION_QTY', 'value': '1',
                                                                   'reason': 'test leg limit'}), 201)
        two = [{'strike': 26000, 'kind': 'CE', 'side': 'BUY', 'lots': 1}, {'strike': 26100, 'kind': 'CE', 'side': 'BUY', 'lots': 1}]
        with self.assertRaises(Exception) as e:
            orders.place('alice', self.basket(acct, two), NOW)
        self.assertIn('nothing was placed', str(e.exception.detail))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM oms_orders').fetchone()['n'], n0, 'the first leg was rolled back too')
            self.assertEqual(db.execute('SELECT count(*) AS n FROM fno_baskets').fetchone()['n'], 0)

    def test_broker_margin_is_checked_and_fails_closed(self):
        acct = self.setup_book()
        one = [{'strike': 26000, 'kind': 'CE', 'side': 'BUY', 'lots': 2}]
        calls = []

        def fetch(method, path, body=None):
            calls.append((method, path, body))
            return {'final_margin': 15000.5, 'required_margin': 15000.5} if 'charges' in path else {'equity': {'available_margin': 12000}}
        short = orders.preview('alice', self.basket(acct, one, mode='BROKER'), NOW, margin_fetch=fetch)
        self.assertEqual(short['margin'], {'ok': False, 'required': '15000.5', 'available': '12000', 'reason': 'MARGIN_SHORT: needs ₹15000.5, ₹12000 available'})
        self.assertFalse(short['can_place'])
        self.assertEqual(calls[0][2]['instruments'][0] | {'price': 0}, {'instrument_key': 'NSE_FO|26000CE', 'quantity': 130, 'transaction_type': 'BUY', 'product': 'D', 'price': 0})
        ok = orders.preview('alice', self.basket(acct, one, mode='BROKER'), NOW, margin_fetch=lambda m, p, b=None: {'final_margin': 100} if 'charges' in p else {'equity': {'available_margin': 12000}})
        self.assertTrue(ok['margin']['ok'])
        none = orders.preview('alice', self.basket(acct, one, mode='BROKER'), NOW, margin_fetch=lambda m, p, b=None: (_ for _ in ()).throw(RuntimeError('timeout')))
        self.assertTrue(none['margin']['reason'].startswith('MARGIN_UNKNOWN'))
        self.assertFalse(none['can_place'], 'no answer is not a yes')

    def test_incomplete_basket_unwinds_filled_legs(self):
        acct = self.setup_book()
        out = orders.place('alice', self.basket(acct, [{'strike': 26000, 'kind': 'CE', 'side': 'BUY', 'lots': 1},
                                                       {'strike': 26100, 'kind': 'CE', 'side': 'SELL', 'lots': 1}], key='basket-unwind-1'), NOW)
        with self.connect() as db:   # the sell leg did not fill (as a broker IOC that found no bid would)
            db.execute("UPDATE oms_orders SET state='CANCELLED', filled_qty=0 WHERE id=%s", (out['orders'][1]['id'],))
        st = self.ok(self.alice.get('/api/oc/baskets'))['items'][0]
        self.assertEqual((st['state'], st['can_unwind']), ('INCOMPLETE', True))
        with self.connect() as db:   # flatten fills on the read's price, as the published quote is current
            db.execute("UPDATE md_latest SET received_at=now(), source_time=now() WHERE broker_symbol LIKE 'NSE_FO|%%'")
        r = self.ok(self.alice.post(f"/api/oc/baskets/{out['id']}/unwind", json={'reason': 'sell leg missed'}))
        self.assertEqual(len(r['closes']), 1, 'only the filled leg is closed')
        self.ok(self.alice.post(f"/api/oc/baskets/{out['id']}/unwind", json={'reason': 'x'}), 422)
