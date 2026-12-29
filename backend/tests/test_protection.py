"""Part 3 · Protection (1.48.0, DEC-213): entries of one plan as legs, and the stop after a filled TP1.

Why it exists: two entries of one plan shared a paper position that kept the first entry's levels, so the paper worker
closed everything at the first target (EX-04); TP1 was inferred from a bar and the open entry's stop was never moved
(EX-02).
Purpose (owner's acceptance list): two-target paper simulation; both targets in one price; stop and target at one
price; a hand-made partial close; the smallest lot; a restart and a repeated run; TP1 confirmed by fills only; the stop
moved once to the agreed basis; the alert-only setting; a broker that holds the stop (manual step, confirmed or left by
a person with the right to the account); a working broker order amended through the order engine (accepted, refused,
not answered then found, not supported). Live is never switched on: paper books and patched broker calls only.
Must never: rely on another test's data (own schema per test) or on market hours of the wall clock.
Dependencies: COREI_TEST_DATABASE_URL, tests.test_decision_safety fixtures. Consumers: pytest.
"""
from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException


def _load(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


tds = _load('test_decision_safety')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.trading import legs, oms, protection  # noqa: E402

UTC = timezone.utc
OPEN = tds.OPEN
D = Decimal


@tds.only_own_tests
class Protection(tds.Plans):
    def placed(self, legs_=(('0.05', '1.08220'), ('0.05', '1.08430')), **over):
        a, _b, ins, _body, w = self.watch(**over)
        with self.connect() as db:   # the paper worker reads prices from a collection plan that is running
            db.execute("UPDATE md_collection_plans SET status='ACTIVE'")
        plan = {'side': 'BUY', 'entry': '1.08010', 'sl': '1.07800', 'tp1': '1.08220', 'tp2': '1.08430', 'order_type': 'MARKET', 'partial': 0.5,
                'size': {'legs': [{'quantity': q, 'take_profit': tp} for q, tp in legs_]}}
        did = self.held(w, 1, plan=plan)
        self.assertEqual(self.approve(did)['state'], 'PLACED')
        return a, ins, did

    def price(self, a, bid, seconds=0):
        at = datetime.now(UTC) + timedelta(seconds=seconds)
        self.quote(a['id'], bid, bid + 0.0001, at)
        return at

    def protect(self, at=None):
        with store.transaction('write') as db:
            return oms.protect(db, at or datetime.now(UTC))['protective_exits']

    def legs(self, open_only=False):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM oms_protection_legs ' + ('WHERE remaining > 0 ' if open_only else '') + 'ORDER BY take_profit').fetchall()]

    def position(self):
        with self.connect() as db:
            r = db.execute("SELECT quantity, stop_loss, take_profit FROM pf_positions WHERE quantity <> 0").fetchone()
        return (r['quantity'], r['stop_loss'], r['take_profit']) if r else None

    def steps(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM cockpit_protection_steps ORDER BY created_at').fetchall()]

    def events(self, did):
        return [h['event'] for h in self.history(did)]

    # ---------- EX-04: paper split exits ----------

    @OPEN
    def test_two_targets_close_their_own_entry_each(self, _open):
        a, _ins, _did = self.placed()
        first, second = self.legs()
        self.assertEqual([(l['quantity'], l['remaining'], l['take_profit'], l['stop_loss']) for l in (first, second)],
                         [(D('0.05'), D('0.05'), D('1.0822'), D('1.078')), (D('0.05'), D('0.05'), D('1.0843'), D('1.078'))])
        self.assertEqual(self.protect(), 0, 'no level touched yet')
        at = self.price(a, 1.08225, 1)
        self.assertEqual(self.protect(at), 1)
        self.assertEqual(self.position(), (D('0.05'), D('1.078'), D('1.0843')), 'half is left, showing the second entry\'s levels')
        first, second = self.legs()
        self.assertEqual((first['remaining'], second['remaining']), (D('0'), D('0.05')))
        with self.connect() as db:
            x = db.execute("SELECT f.reason, f.linked, f.quantity, o.source, o.reduce_only FROM oms_protection_leg_fills f JOIN oms_orders o ON o.id=f.order_id "
                           "WHERE f.kind='EXIT'").fetchall()
        self.assertEqual([(r['reason'], r['linked'], r['quantity'], r['source'], r['reduce_only']) for r in x], [('TAKE_PROFIT', True, D('0.05'), 'PROTECT', True)])
        self.assertEqual(self.protect(at), 0, 'the same price does not close the second entry')
        at = self.price(a, 1.08435, 2)
        self.assertEqual(self.protect(at), 1)
        self.assertIsNone(self.position())
        self.assertEqual(self.legs(open_only=True), [])

    @OPEN
    def test_one_price_beyond_both_targets_closes_both_entries_once(self, _open):
        a, _ins, _did = self.placed()
        at = self.price(a, 1.08500, 1)
        self.assertEqual(self.protect(at), 2)
        self.assertIsNone(self.position())
        self.assertEqual(self.protect(at), 0, 'a second run in the same minute sells nothing more')
        with self.connect() as db:
            sold = db.execute("SELECT count(*) AS n, sum(quantity) AS q FROM oms_orders WHERE source='PROTECT' AND state='FILLED'").fetchone()
        self.assertEqual((sold['n'], sold['q']), (2, D('0.10')))

    @OPEN
    def test_the_stop_closes_every_open_entry_and_wins_when_one_price_meets_both(self, _open):
        a, _ins, _did = self.placed()
        with self.connect() as db:   # the second entry's target sits at its stop: one price satisfies both
            db.execute("UPDATE oms_protection_legs SET stop_loss=1.0810, take_profit=1.0810 WHERE take_profit=1.0843")
        at = self.price(a, 1.08100, 1)
        self.assertEqual(self.protect(at), 1)
        with self.connect() as db:
            why = db.execute("SELECT reason FROM oms_protection_leg_fills WHERE kind='EXIT'").fetchone()['reason']
        self.assertEqual(why, 'STOP_LOSS', 'the cautious reading')
        at = self.price(a, 1.07790, 2)
        self.assertEqual(self.protect(at), 1)
        self.assertIsNone(self.position())

    @OPEN
    def test_a_hand_made_close_takes_the_oldest_entry_and_the_worker_never_oversells(self, _open):
        a, ins, _did = self.placed(legs_=(('0.01', '1.08220'), ('0.01', '1.08430')))   # the smallest lot, twice
        r = self.alice.post('/api/trading/orders', json={'account_id': a['id'], 'instrument_id': ins['id'], 'side': 'SELL', 'quantity': '0.01',
                                                         'order_type': 'MARKET', 'mode': 'PAPER', 'reason': 'take half off by hand', 'ticket_key': uuid4().hex})
        self.assertIn(r.status_code, (200, 201), r.text)
        first, second = self.legs()
        self.assertEqual((first['remaining'], second['remaining']), (D('0'), D('0.01')), 'the oldest entry is reduced first')
        with self.connect() as db:
            x = db.execute("SELECT reason, linked FROM oms_protection_leg_fills WHERE kind='EXIT'").fetchone()
        self.assertEqual((x['reason'], x['linked']), ('CLOSE', False))
        at = self.price(a, 1.08225, 1)
        self.assertEqual(self.protect(at), 0, 'the first entry is gone; its target sells nothing')
        self.assertEqual(self.position()[0], D('0.01'))
        at = self.price(a, 1.08435, 2)
        self.assertEqual(self.protect(at), 1)
        self.assertIsNone(self.position())

    @OPEN
    def test_a_position_opened_before_entries_were_tracked_closes_whole_as_before(self, _open):
        a, _ins, _did = self.placed()
        with self.connect() as db:   # as it was before 1.48.0: a position with levels and no legs
            db.execute('DELETE FROM oms_protection_leg_fills')
            db.execute('DELETE FROM oms_protection_legs')
        at = self.price(a, 1.08225, 1)
        self.assertEqual(self.protect(at), 1)
        self.assertIsNone(self.position(), 'the old rule: the position\'s own target closes all of it')

    # ---------- EX-02: the stop after TP1 ----------

    @OPEN
    def test_a_bar_at_tp1_moves_nothing_and_fills_move_the_stop_once(self, _open):
        a, _ins, did = self.placed()
        self.assertEqual(protection.run()['confirmed'], 0)
        self.assertEqual(self.steps(), [], 'a price is an observation; nothing is moved without an exit fill')
        with self.connect() as db:   # half of the first entry is taken off at its target: TP1 is not complete yet
            first = db.execute('SELECT id, order_id FROM oms_protection_legs WHERE take_profit=1.0822').fetchone()
            fill = db.execute('SELECT id FROM oms_fills WHERE order_id<>%s LIMIT 1', (first['order_id'],)).fetchone()['id']   # any other real fill
            db.execute('UPDATE oms_protection_legs SET remaining=0.02 WHERE id=%s', (first['id'],))
            db.execute("INSERT INTO oms_protection_leg_fills(leg_id, fill_id, order_id, kind, reason, linked, quantity, price, at, tenant_id) "
                       "SELECT id, %s, order_id, 'EXIT', 'TAKE_PROFIT', true, 0.03, 1.0822, now(), tenant_id FROM oms_protection_legs WHERE id=%s", (fill, first['id']))
        self.assertEqual(protection.run()['confirmed'], 0, 'a partly filled TP1 moves nothing')
        with self.connect() as db:
            db.execute('DELETE FROM oms_protection_leg_fills WHERE quantity=0.03')
            db.execute('UPDATE oms_protection_legs SET remaining=0.05 WHERE id=%s', (first['id'],))
        at = self.price(a, 1.08225, 1)
        self.protect(at)
        done = protection.run()
        self.assertEqual((done['confirmed'], done['applied'], done['errors']), (1, 1, []))
        step, = self.steps()
        entry = self.legs()[1]['entry_price']
        self.assertEqual((step['state'], step['basis'], step['from_stop'], step['to_stop']), ('APPLIED', 'ENTRY', D('1.078'), entry))
        self.assertEqual(len(step['evidence']['fills']), 1)
        self.assertEqual((step['evidence']['position_quantity_after'], [e['remaining'] for e in step['evidence']['open_entries']]), ('0.05', ['0.05']))
        self.assertEqual(self.position(), (D('0.05'), entry, D('1.0843')), 'the open entry is protected at its entry')
        self.assertEqual(self.events(did)[-2:], ['TP1_FILLED', 'STOP_MOVED'])
        again = protection.run()
        self.assertEqual((again['confirmed'], again['applied']), (0, 0), 'once')
        self.assertEqual(len(self.steps()), 1)
        with self.connect() as db:
            audit = db.execute("SELECT count(*) AS n FROM cfg_audit_log WHERE action='AMEND_PROTECTION'").fetchone()['n']
        self.assertEqual(audit, 1)
        at = self.price(a, float(entry) - 0.0001, 2)   # back to the entry: the moved stop closes the rest
        self.assertEqual(self.protect(at), 1)
        self.assertIsNone(self.position())

    @OPEN
    def test_entry_plus_costs_and_the_alert_only_setting(self, _open):
        now = self.ok(self.alice.get('/api/cockpit/settings'))
        self.ok(self.alice.put('/api/cockpit/settings', json={'value': {**now['value'], 'tp1_stop_basis': 'ENTRY_PLUS_COSTS', 'tp1_stop': 'ALERT'},
                                                              'version': now['version'], 'reason': 'alert only for now'}))
        a, _ins, did = self.placed()
        with self.connect() as db:   # the open entry paid 0.50 (quote currency) on 0.05 lots of 100,000
            db.execute("UPDATE oms_fills SET commission=0.5 WHERE order_id=(SELECT order_id FROM oms_protection_legs WHERE take_profit=1.0843)")
        self.protect(self.price(a, 1.08225, 1))
        done = protection.run()
        self.assertEqual((done['confirmed'], done['applied'], done['manual']), (1, 0, 1))
        step, = self.steps()
        entry = self.legs()[1]['entry_price']
        self.assertEqual(step['state'], 'MANUAL_REQUIRED')
        self.assertEqual(step['to_stop'], entry + D('0.0002'), '0.50 twice over 5,000 units = 0.0002')
        self.assertEqual(self.position()[1], D('1.078'), 'nothing was moved')
        self.assertEqual(self.events(did)[-1], 'STOP_MANUAL')
        listed = self.ok(self.alice.get('/api/cockpit/protection'))['items']
        self.assertEqual([(x['state'], x['broker_symbol']) for x in listed], [('MANUAL_REQUIRED', 'EURUSD')])

    @OPEN
    def test_a_broker_held_stop_is_a_manual_step_a_person_with_the_account_closes(self, _open):
        a, _ins, did = self.placed()
        self.protect(self.price(a, 1.08225, 1))
        with patch('corei_os_mini.trading.protection._broker_holds_stop', return_value=True):
            done = protection.run()
        self.assertEqual((done['applied'], done['manual']), (0, 1))
        step, = self.steps()
        self.assertEqual(step['state'], 'MANUAL_REQUIRED')
        self.assertIn('move it at the broker', step['reason'])
        url = f"/api/cockpit/protection/{step['id']}/resolve"
        self.assertEqual(self.alice.post(url, json={'outcome': 'MOVED', 'reason': 'moved in the terminal'}).status_code, 422, 'the stop seen at the broker is required')
        carol = self.person('carol', ['OBSERVER'])
        self.assertIn(carol.post(url, json={'outcome': 'LEFT', 'reason': 'not mine to decide'}).status_code, (401, 403))
        ok = self.ok(self.alice.post(url, json={'outcome': 'MOVED', 'observed_stop': '1.08012', 'reason': 'moved in the terminal'}))
        self.assertEqual((ok['state'], ok['resolved_by']), ('MANUAL_DONE', 'alice'))
        self.assertEqual(self.position()[1], D('1.08012'), 'the record follows what the person saw at the broker')
        self.assertEqual(self.events(did)[-1], 'STOP_CONFIRMED')
        self.assertEqual(self.alice.post(url, json={'outcome': 'LEFT', 'reason': 'changed my mind'}).status_code, 409)
        self.assertEqual(self.ok(self.alice.get('/api/cockpit/protection'))['items'], [])
        self.assertEqual(len(self.ok(self.alice.get('/api/cockpit/protection?open_only=false'))['items']), 1)

    @OPEN
    def test_a_working_broker_order_is_amended_through_the_order_engine_with_every_outcome_visible(self, _open):
        cases = {'accepted': 'APPLIED', 'refused': 'REJECTED', 'unsupported': 'MANUAL_REQUIRED', 'silent': 'UNKNOWN'}
        for n, (case, expect) in enumerate(cases.items()):
            with self.subTest(case=case):
                a, _ins, did = (self.placed() if n == 0 else self.again(a_w))
                a_w = (a, did)
                with self.connect() as db:   # only this plan's rows are looked at
                    second = db.execute('SELECT orders[2] AS o FROM cockpit_decisions WHERE id=%s', (did,)).fetchone()['o']
                    db.execute("UPDATE oms_orders SET state='ACKNOWLEDGED' WHERE id=%s", (second,))
                self.protect(self.price(a, 1.08225, 1 + n))
                calls = []

                def modify(actor, order_id, data, case=case):
                    calls.append((actor, str(order_id), data.stop_loss))
                    if case == 'refused':
                        raise HTTPException(409, 'The broker did not amend the order: invalid stops')
                    if case == 'unsupported':
                        raise HTTPException(409, 'The broker did not amend the order: DEMO: no broker amendments')
                    if case == 'silent':
                        raise HTTPException(504, 'No answer from the broker')
                    with self.connect() as db:
                        db.execute('UPDATE oms_orders SET stop_loss=%s WHERE id=%s', (data.stop_loss, order_id))
                    return {'state': 'ACKNOWLEDGED', 'stop_loss': data.stop_loss}

                with patch('corei_os_mini.trading.protection._broker_holds_stop', return_value=True), patch('corei_os_mini.trading.oms.modify', modify):
                    protection.run()
                    protection.run()
                self.assertEqual(len(calls), 1, 'asked once, whatever the answer')
                self.assertEqual((calls[0][0], calls[0][1]), ('protect', str(second)))
                step = [s for s in self.steps() if str(s['decision_id']) == str(did)][0]
                self.assertEqual(step['state'], expect)
                if case == 'silent':   # the look-up later finds the new stop working: the same step becomes APPLIED
                    with self.connect() as db:
                        db.execute("UPDATE oms_orders SET stop_loss=%s WHERE id=%s", (step['to_stop'], second))
                        db.execute("UPDATE cockpit_protection_steps SET updated_at=now() - interval '1 minute' WHERE id=%s", (step['id'],))
                    protection.run()
                    step = [s for s in self.steps() if str(s['decision_id']) == str(did)][0]
                    self.assertEqual(step['state'], 'APPLIED')
                    self.assertEqual(self.events(did)[-2:], ['STOP_UNKNOWN', 'STOP_MOVED'])
                with self.connect() as db:   # leave nothing open for the next case
                    db.execute("UPDATE oms_orders SET state='FILLED' WHERE id=%s", (second,))
                at = self.price(a, 1.08600, 10 + n)
                self.protect(at)

    def again(self, a_w):
        """A further plan on the same watch and account (one watch per test)."""
        a, _did = a_w
        with self.connect() as db:
            w = dict(db.execute('SELECT * FROM cockpit_watches LIMIT 1').fetchone())
            slot = db.execute('SELECT count(*) AS n FROM cockpit_decisions').fetchone()['n']
        self.price(a, 1.08000)
        plan = {'side': 'BUY', 'entry': '1.08010', 'sl': '1.07800', 'tp1': '1.08220', 'tp2': '1.08430', 'order_type': 'MARKET', 'partial': 0.5,
                'size': {'legs': [{'quantity': '0.05', 'take_profit': '1.08220'}, {'quantity': '0.05', 'take_profit': '1.08430'}]}}
        did = self.held({'id': w['id']}, 1, plan=plan, slot=slot)
        self.assertEqual(self.approve(did)['state'], 'PLACED')
        return a, None, did
