"""Part 3 · Order evidence (1.48.0, DEC-213): truthful outcomes and the closing of an uncertain order by hand.

Why it exists: an all-refused batch read "Placed" and a refused decision closed its dialog like a success (EX-05); an
Unknown order could be closed with a reason alone, and a fill the broker reported afterwards had no order to land on
(EX-06).
Purpose: one word per order (refused, held, accepted, sent, partly filled, filled, unknown, ended) and one line per
batch; a manual resolution needs what was seen at the broker, or why nothing could be seen, and is kept beside COREI's own
last look-up; a late fill is booked on the same order, once, with the earlier conclusion kept and corrected, and nothing
is sent again. Live is never switched on: a scripted DEMO broker only.
Must never: rely on another test's data (own schema per test).
Dependencies: COREI_TEST_DATABASE_URL, tests.test_execution fixtures. Consumers: pytest.
"""
from __future__ import annotations

import importlib
import importlib.util
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4


def _load(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


tds = _load('test_decision_safety')
te = tds.te
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.trading import oms, posttrade  # noqa: E402

D = Decimal


class Words(unittest.TestCase):
    def test_every_state_has_one_word(self):
        said = {s: oms.outcome({'id': uuid4(), 'state': s})['word'] for s in ('NEW', 'APPROVED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'FILLED',
                                                                              'UNKNOWN', 'REJECTED', 'CANCELLED', 'EXPIRED', 'CANCEL_PENDING', 'REPLACE_PENDING')}
        self.assertEqual(said, {'NEW': 'ACCEPTED', 'APPROVED': 'ACCEPTED', 'SUBMITTED': 'SENT', 'ACKNOWLEDGED': 'SENT', 'PARTIALLY_FILLED': 'PARTIAL',
                                'FILLED': 'FILLED', 'UNKNOWN': 'UNKNOWN', 'REJECTED': 'REFUSED', 'CANCELLED': 'ENDED', 'EXPIRED': 'ENDED',
                                'CANCEL_PENDING': 'SENT', 'REPLACE_PENDING': 'SENT'})
        self.assertEqual(oms.outcome({'id': uuid4(), 'state': 'APPROVED', 'hold_for_approval': True})['word'], 'HELD')
        refused = oms.outcome({'id': uuid4(), 'state': 'REJECTED', 'reasons': '["MAX_ORDER_QTY: 0.5 above 0.06"]'})
        self.assertEqual(refused['reasons'], ['MAX_ORDER_QTY: 0.5 above 0.06'])

    def test_a_batch_is_never_placed_when_every_order_was_refused(self):
        all_no = oms.outcomes([{'id': uuid4(), 'state': 'REJECTED'}, {'id': uuid4(), 'state': 'REJECTED'}])
        self.assertTrue(all_no['all_refused'])
        self.assertEqual(all_no['text'], '2 refused by the risk check')
        mixed = oms.outcomes([{'id': uuid4(), 'state': 'FILLED'}, {'id': uuid4(), 'state': 'REJECTED'}, {'id': uuid4(), 'state': 'APPROVED', 'hold_for_approval': True}])
        self.assertFalse(mixed['all_refused'])
        self.assertEqual(mixed['text'], '1 filled · 1 held for a second person · 1 refused by the risk check')
        self.assertEqual(oms.outcomes([])['all_refused'], False)


@tds.only_own_tests
class Evidence(te.Execution):
    def unknown(self, seed='ev-1'):
        _connection, a, _b, ins = self.real_account()
        o = self.place(a, ins, seed)
        with self.connect() as db:
            db.execute("UPDATE oms_orders SET state='UNKNOWN', broker_tag=%s WHERE id=%s", ('TAG' + seed, UUID(str(o['id']))))
        return a, ins, o, f"/api/trading/orders/{o['id']}/resolve"

    def rows(self, query, *args):
        with self.connect() as db:
            return [dict(r) for r in db.execute(query, args).fetchall()]

    def test_a_reason_alone_no_longer_closes_an_unknown_order(self):
        _a, _ins, o, url = self.unknown()
        post = lambda **body: self.alice.post(url, json=body)   # noqa: E731
        self.assertEqual(post(outcome='NOT_FILLED', reason='nothing at the broker').status_code, 422, 'evidence is required')
        r = post(outcome='NOT_FILLED', reason='nothing at the broker', evidence='BROKER_TERMINAL')
        self.assertEqual(r.status_code, 422)
        self.assertIn('what you saw at the broker', r.json()['detail'])
        r = post(outcome='NOT_FILLED', reason='nothing at the broker', evidence='NONE', no_evidence_reason='no')
        self.assertEqual(r.status_code, 422)
        self.assertIn('why none could be obtained', r.json()['detail'])
        r = post(outcome='FILLED', price='1.08', reason='filled per statement', evidence='BROKER_STATEMENT', observed='statement of 29 Dec, 10:42')
        self.assertEqual(r.status_code, 422)
        self.assertIn('deal or trade number', r.json()['detail'])
        self.assertEqual(self.order(o['id'])['state'], 'UNKNOWN', 'nothing changed')
        self.assertEqual(self.rows('SELECT 1 FROM oms_order_resolutions'), [])
        done = self.ok(post(outcome='NOT_FILLED', reason='nothing at the broker', evidence='BROKER_TERMINAL',
                            observed='MT5 terminal, History tab, 29 Dec 10:42: no order or deal with this comment'))
        self.assertEqual(done['state'], 'CANCELLED')
        kept, = self.rows('SELECT * FROM oms_order_resolutions')
        self.assertEqual((kept['actor'], kept['kind'], kept['outcome'], kept['evidence']), ('alice', 'ORDER', 'NOT_FILLED', 'BROKER_TERMINAL'))
        self.assertIn('History tab', kept['observed']['text'])
        self.assertIn('last_event', kept['lookup'])
        self.assertEqual(kept['lookup']['broker_tag'], 'TAGev-1')
        last = self.rows('SELECT detail FROM oms_order_events WHERE order_id=%s ORDER BY id DESC LIMIT 1', UUID(str(o['id'])))[0]['detail']
        self.assertEqual((last['evidence'], last['resolution_id']), ('BROKER_TERMINAL', kept['id']))
        with self.connect() as db, self.assertRaises(Exception):
            db.execute("UPDATE oms_order_resolutions SET reason='rewritten'")   # the record cannot be changed afterwards

    def test_no_evidence_is_allowed_when_the_reason_is_named(self):
        _a, _ins, _o, url = self.unknown('ev-2')
        done = self.ok(self.alice.post(url, json={'outcome': 'NOT_FILLED', 'reason': 'treated as not filled', 'evidence': 'NONE',
                                                  'no_evidence_reason': 'the broker terminal is unreachable since 10:30; support had no reference'}))
        self.assertEqual(done['state'], 'CANCELLED')
        kept, = self.rows('SELECT evidence, no_evidence_reason FROM oms_order_resolutions')
        self.assertEqual(kept['evidence'], 'NONE')
        self.assertIn('unreachable', kept['no_evidence_reason'])

    def test_a_late_fill_lands_on_the_same_order_once_and_nothing_is_sent_again(self):
        a, _ins, o, url = self.unknown('ev-3')
        self.ok(self.alice.post(url, json={'outcome': 'NOT_FILLED', 'reason': 'nothing at the broker', 'evidence': 'BROKER_TERMINAL',
                                           'observed': 'terminal history shows no deal for this comment'}))
        orders_before = len(self.rows('SELECT 1 FROM oms_orders'))
        with self.connect() as db:   # the broker's book now reports a deal under this order
            db.execute("""INSERT INTO pt_broker_deals(account_id, ticket, order_ticket, position_id, symbol, side, entry, volume, price, at, comment, magic, order_id, kind)
                          VALUES (%s,'D-900','O-900','P-900','EURUSD','BUY','IN',0.10,1.08021,now(),'late',0,%s,'TRADE')""", (a['id'], UUID(str(o['id']))))
        with store.transaction('write') as db:
            self.assertEqual(posttrade.book_late_fills(db, a['id']), 1)
        with store.transaction('write') as db:
            self.assertEqual(posttrade.book_late_fills(db, a['id']), 0, 'each deal counts once')
        after = self.order(o['id'])
        self.assertEqual((after['state'], D(after['filled_qty'])), ('FILLED', D('0.10')))
        self.assertEqual(len(self.rows('SELECT 1 FROM oms_orders')), orders_before, 'no new order: the fill is booked on the original one')
        fills = self.rows('SELECT order_id, broker_deal_id, quantity FROM oms_fills')
        self.assertEqual([(str(f['order_id']), f['broker_deal_id'], f['quantity']) for f in fills], [(str(o['id']), 'D-900', D('0.10'))])
        kept = self.rows('SELECT outcome, actor, evidence, lookup FROM oms_order_resolutions ORDER BY id')
        self.assertEqual([(k['outcome'], k['actor']) for k in kept], [('NOT_FILLED', 'alice'), ('LATE_FILL', 'broker')], 'the first conclusion stays; the correction is beside it')
        self.assertIsNotNone(kept[1]['lookup']['corrects_resolution'])
        states = [e['state_to'] for e in self.rows('SELECT state_to FROM oms_order_events WHERE order_id=%s ORDER BY id', UUID(str(o['id'])))]
        self.assertEqual(states[-3:], ['CANCELLED', 'UNKNOWN', 'FILLED'])
        alerts = self.rows("SELECT severity FROM ops_alerts WHERE title LIKE 'Late fill%%'") if self.rows("SELECT to_regclass('ops_alerts') AS t")[0]['t'] else [1]
        self.assertTrue(alerts)
        pos = self.rows('SELECT quantity FROM pf_positions WHERE quantity <> 0')
        self.assertEqual([p['quantity'] for p in pos], [D('0.10')])

    def test_an_unanswered_amendment_needs_evidence_too(self):
        _a, _ins, o, _url = self.unknown('ev-4')
        with self.connect() as db:
            db.execute("UPDATE oms_orders SET state='REPLACE_PENDING', pending_replace=%s WHERE id=%s",
                       ('{"changes": {"stop_loss": "1.07"}, "reason": "x", "requested_by": "alice"}', UUID(str(o['id']))))
        url = f"/api/trading/orders/{o['id']}/resolve-replace"
        self.assertEqual(self.alice.post(url, json={'outcome': 'NOT_APPLIED', 'reason': 'terminal shows the old stop'}).status_code, 422)
        self.ok(self.alice.post(url, json={'outcome': 'NOT_APPLIED', 'reason': 'terminal shows the old stop', 'evidence': 'BROKER_TERMINAL',
                                           'observed': 'terminal, Trade tab: the order still shows the old stop'}))
        kept, = self.rows('SELECT kind, outcome FROM oms_order_resolutions')
        self.assertEqual((kept['kind'], kept['outcome']), ('REPLACE', 'NOT_APPLIED'))


class RouteChecks(unittest.TestCase):
    """D11: every route that can create an order is traced to the one admission check and the one send path. These read
    the source, so a new route cannot appear without being added here and traced."""
    SRC = importlib.import_module('pathlib').Path(__file__).parents[1] / 'src' / 'corei_os_mini'

    def files_with(self, needle):
        return sorted(str(p.relative_to(self.SRC)) for p in self.SRC.rglob('*.py') if needle in p.read_text())

    def test_only_the_order_engine_writes_an_order(self):
        self.assertEqual(self.files_with('INSERT INTO oms_orders'), ['trading/oms.py', 'trading/posttrade.py'],
                         'oms.place creates orders; posttrade records what the broker did by itself (never sent)')

    def test_every_route_into_the_engine_is_known(self):
        callers = sorted(f for f in self.files_with('oms.place(') if f != 'trading/oms.py')
        self.assertEqual(callers, ['fno/exits.py', 'fno/orders.py', 'riskintel/whatif.py', 'trading/algos.py', 'trading/cockpit.py', 'trading/copytrade.py',
                                   'trading/e2e.py', 'trading/handoff.py', 'trading/signals.py', 'trading/workspace_control.py'],
                         'manual tickets, flatten and the protective worker call place() inside trading/oms.py itself')

    def test_place_runs_the_risk_check_and_the_send_reads_it_again(self):
        oms_src = (self.SRC / 'trading' / 'oms.py').read_text()
        place = oms_src[oms_src.index('def place(db, *'):oms_src.index('def _triggered(')]
        self.assertIn('require_trading_account(db, actor, account_id)', place)
        self.assertIn('risk.check(db, order, deployment, at, q, flatten=flatten', place)
        self.assertLess(place.index('risk.check('), place.index("'APPROVED'"), 'no order is approved before its check')
        ex = (self.SRC / 'trading' / 'execution.py').read_text()
        send = ex[ex.index('def send_one('):ex.index('def _reject(')]
        self.assertLess(send.index('recheck('), send.index('ad.place('), 'limits, permission and lifetime are read again before anything is sent')
        self.assertEqual(self.files_with('ad.place(o, payload'), ['trading/execution.py'], 'one send path')

    def test_closing_an_uncertain_order_by_hand_goes_through_the_evidence_rule_everywhere(self):
        self.assertEqual(self.files_with('check_evidence('), ['studio_api.py', 'trading/oms.py'])
        oms_src = (self.SRC / 'trading' / 'oms.py').read_text()
        for fn in ('def resolve(', 'def resolve_replace('):
            body = oms_src[oms_src.index(fn):oms_src.index(fn) + 1400]
            self.assertIn('_evidence(db, o, data', body)
