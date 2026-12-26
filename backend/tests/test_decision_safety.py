"""Part 2 · Decision safety and dispatch (1.47.0, DEC-211): the fixtures of the owner's acceptance list.

Why it exists: a plan could be placed after its validity, on an old bar, from a paused or edited watch, on the wrong
account or book, by a manual button during a pause; a held broker order was sent without its limits being read again;
an order could outlive its plan; automatic changes of a plan left no history.
Purpose (audit IDs): SG-01 expired Shown and Pending, old bar, closed market, stale price · SG-02 paused, edited and
switched watch, plan without identity · SG-03 manual buttons evaluate only, two clicks one decision · RK-01 size from
the exact book, missing valuation · EX-01 limit lowered during a hold, permission changed, kill switch, lifetime ended,
reduce-only still passes, lost reply never resent · EX-07 order lifetime follows the plan · EX-09 the plan's history ·
conflicting approvals, partial failure. Live is never switched on: paper books and a scripted DEMO broker only.
Must never: rely on another test's data (own schema per test) or on market hours of the wall clock.
Dependencies: COREI_TEST_DATABASE_URL, tests.test_cockpit and tests.test_execution fixtures. Consumers: pytest.
"""
from __future__ import annotations

import importlib
import importlib.util
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4


def _load(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


tc, te, tv = _load('test_cockpit'), _load('test_execution'), _load('test_venues')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.trading import cockpit, execution, oms, truth  # noqa: E402

UTC = timezone.utc
NOW = te.NOW
OPEN = patch('corei_os_mini.md.markets.is_open', return_value=True)   # market hours are set by each test, never by the wall clock


def only_own_tests(cls):
    """The fixtures inherit many tests of their own files; run only this file's."""
    for name in dir(cls):
        if name.startswith('test_') and name not in cls.__dict__:
            setattr(cls, name, None)
    return cls


@only_own_tests
class Plans(tc.Cockpit):
    def watch(self, mode='ASK', tf='H1', **over):
        connection, (a, b, _c), ins = self.setup_accounts()
        self.plan(a, ins, 'EU_CK')
        body = {'account_id': a['id'], 'broker_symbol': 'EURUSD', 'timeframe': tf, 'trade_account_id': a['id'], 'mode': mode,
                'reason': 'follow EURUSD', **over}
        w = self.ok(self.alice.post('/api/cockpit/watches', json=body), 201)
        self.quote(a['id'], 1.08000, 1.08010, datetime.now(UTC))
        return a, b, ins, body, w

    def approve(self, did, status=200, who=None):
        r = (who or self.alice).post(f'/api/cockpit/decisions/{did}/approve', json={'reason': 'plan looks right'})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def state(self, did):
        with self.connect() as db:
            return db.execute('SELECT state, state_reason, orders FROM cockpit_decisions WHERE id=%s', (did,)).fetchone()

    def history(self, did):
        return self.ok(self.alice.get(f'/api/cockpit/decisions/{did}/history'))['items']

    def orders(self):
        with self.connect() as db:
            return db.execute('SELECT * FROM oms_orders ORDER BY created_at, id').fetchall()

    # ---------- SG-01 ----------

    @OPEN
    def test_expired_shown_expired_pending_and_an_old_bar_are_refused_with_the_reason(self, _open):
        _a, _b, _ins, _body, w = self.watch()
        pending = self.held(w, 1, valid_hours=-1)
        shown = self.held(w, 2, state='SHOWN', valid_hours=-1)
        old = self.held(w, 9)                               # still inside its validity, but its bar closed 8 hours ago
        left = self.held(w, 3, state='SHOWN', valid_hours=-1)
        for did, word in ((pending, 'EXPIRED: the plan was valid until'), (shown, 'EXPIRED: the plan was valid until'), (old, 'OLD_BAR: the plan was made on the H1 bar')):
            out = self.approve(did, 409)
            self.assertIn(word, out['detail'])
            self.assertEqual(self.state(did)['state'], 'EXPIRED')
            last = self.history(did)[-1]
            self.assertEqual((last['event'], last['actor'], last['state']), ('EXPIRED', 'alice', 'EXPIRED'))
            self.assertIn(word.split(':')[0], last['reason'])
            self.assertEqual(self.approve(did, 409)['detail'], 'This decision is expired.')
        self.assertEqual(self.orders(), [], 'no order was created for a refused plan')
        # The loop closes a Shown plan at the end of its validity too (it could be approved at any later bar before).
        out = cockpit.tick(datetime.now(UTC), force=True, auto=False)
        self.assertEqual(out['expired'], 1)
        self.assertEqual(self.state(left)['state'], 'EXPIRED')
        self.assertEqual([(e['event'], e['actor']) for e in self.history(left)], [('EXPIRED', 'cockpit loop')])

    def test_a_closed_market_or_a_stale_price_refuses_and_the_plan_stays_open(self):
        a, _b, _ins, _body, w = self.watch()
        did = self.held(w, 1)
        with patch('corei_os_mini.md.markets.is_open', return_value=False):
            self.assertIn('MARKET_CLOSED', self.approve(did, 409)['detail'])
        self.quote(a['id'], 1.08000, 1.08010, datetime.now(UTC) - timedelta(minutes=10))
        with OPEN:
            self.assertIn('STALE_PRICE', self.approve(did, 409)['detail'])
            self.assertEqual(self.state(did)['state'], 'PENDING', 'it may pass when the market opens or the price returns')
            self.assertEqual([e['event'] for e in self.history(did)], ['REFUSED', 'REFUSED'])
            self.assertEqual(self.orders(), [])
            self.quote(a['id'], 1.08000, 1.08010, datetime.now(UTC))
            done = self.approve(did)
        self.assertEqual(done['state'], 'PLACED')
        self.assertEqual([e['event'] for e in self.history(did)], ['REFUSED', 'REFUSED', 'ATTEMPTED', 'PLACED'])
        self.assertEqual(len(self.history(did)[-1]['orders']), 2, 'the history links the orders')

    # ---------- SG-02 ----------

    @OPEN
    def test_a_paused_edited_or_switched_watch_cannot_place_the_plan_made_before(self, _open):
        a, b, _ins, body, w = self.watch()
        edit = lambda w, **change: self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, **change, 'version': w['version']}))  # noqa: E731
        # paused: refused while paused, placeable again after a resume (nothing it was made for changed)
        did = self.held(w, 1)
        w = edit(w, status='PAUSED', reason='pause for the news')
        self.assertIn('WATCH_PAUSED', self.approve(did, 409)['detail'])
        self.assertEqual(self.state(did)['state'], 'PENDING')
        w = edit(w, status='ACTIVE', reason='resume after the news')
        self.assertEqual(self.approve(did)['state'], 'PLACED')
        # the book switched: every open plan of the watch is superseded in the same change, with who and why
        d2, d3 = self.held(w, 2), self.held(w, 3, state='SHOWN')
        w = edit(w, order_mode='BROKER', reason='move to the broker book')
        for did in (d2, d3):
            st = self.state(did)
            self.assertEqual(st['state'], 'SUPERSEDED')
            self.assertIn('order mode', st['state_reason'])
            last = self.history(did)[-1]
            self.assertEqual((last['event'], last['actor']), ('SUPERSEDED', 'alice'))
            self.assertEqual(last['detail']['changed'], ['order_mode'])
            self.assertEqual(self.approve(did, 409)['detail'], 'This decision is superseded.')
        # the account switched
        d4 = self.held(w, 4)
        w = edit(w, order_mode='BROKER', trade_account_id=b['id'], reason='orders to the other account')
        self.assertIn('trade account id', self.state(d4)['state_reason'])
        # a plan that says another book or account than its watch (a delayed plan): superseded at approval, never placed
        d5 = self.held(w, 1, slot=5, order_mode='PAPER', trade_account_id=UUID(a['id']))
        out = self.approve(d5, 409)['detail']
        self.assertIn('WATCH_CHANGED', out)
        self.assertIn('account the orders go to', out)
        self.assertIn('Paper or Broker book', out)
        self.assertEqual(self.state(d5)['state'], 'SUPERSEDED')
        # a plan from before identity was recorded cannot be placed
        d6 = self.held(w, 1, slot=6, watch_version=None)
        self.assertIn('before plan identity was recorded', self.approve(d6, 409)['detail'])
        self.assertEqual(len(self.orders()), 2, 'only the plan approved after the resume became orders')
        self.assertTrue(all(o['mode'] == 'PAPER' and str(o['account_id']) == a['id'] for o in self.orders()))

    # ---------- SG-03 and AUTO ----------

    def canned(self, a, bars_back=1, tf='H1', legs=(('0.05', '1.08220'), ('0.05', '1.08430')), order_type='MARKET', entry='1.08010'):
        """What cockpit.view answers when the Brain says TAKE on the bar that closed `bars_back` - 1 bars ago."""
        step = timedelta(minutes=cockpit.TF_MINUTES[tf])
        epoch = datetime(2026, 1, 1, tzinfo=UTC)
        bar = epoch + ((datetime.now(UTC) - epoch) // step) * step - bars_back * step
        valid = bar + step * 4
        return {'last_bar': bar.isoformat(),
                'brain': {'decision': 'TAKE', 'side': 'BUY', 'p': 0.61, 'why': ['two proven views agree'],
                          'views': [{'kind': 'EMA_TREND', 'side': 'BUY', 'p': 0.6, 'weight': 1.0, 'active': True, 'status': 'PRODUCTION'}]},
                'plan': {'side': 'BUY', 'entry': entry, 'sl': '1.07800', 'tp1': '1.08220', 'tp2': '1.08430', 'order_type': order_type, 'partial': 0.5,
                         'atr': 0.002, 'valid_until': valid.isoformat(),
                         'size': {'account_id': a['id'], 'book': 'PAPER', 'legs': [{'quantity': q, 'take_profit': tp} for q, tp in legs]}}}

    def production(self, a, tf):
        with self.connect() as db:
            db.execute("INSERT INTO truth_cells(id, kind, account_id, broker_symbol, timeframe, params_hash, status) "
                       "VALUES (gen_random_uuid(), 'EMA_TREND', %s, 'EURUSD', %s, 'default', 'PRODUCTION')", (a['id'], tf))

    @OPEN
    def test_manual_buttons_evaluate_only_and_auto_places_through_the_same_check(self, _open):
        a, _b, _ins, body, w = self.watch('SHOW')
        for tf in ('H1', 'H4', 'M30'):
            self.production(a, tf)
        w = self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'AUTO', 'reason': 'paper auto', 'version': w['version']}))
        w4 = self.ok(self.alice.post('/api/cockpit/watches', json={**body, 'timeframe': 'H4', 'mode': 'AUTO', 'reason': 'paper auto H4'}), 201)
        w30 = self.ok(self.alice.post('/api/cockpit/watches', json={**body, 'timeframe': 'M30', 'mode': 'AUTO', 'reason': 'paper auto M30'}), 201)
        with self.connect() as db:
            db.execute('UPDATE tr_settings SET runtime_enabled=false WHERE id')
            db.execute("UPDATE cockpit_watches SET status='PAUSED' WHERE id IN (%s, %s)", (w4['id'], w30['id']))
        with patch.object(cockpit, 'view', lambda db, **kw: self.canned(a, tf=kw['tf'])):
            # "Decide now", twice at once, on an AUTO watch while the runtime is paused: one decision, held, nothing placed
            got = []
            clicks = [threading.Thread(target=lambda: got.append(self.alice.post(f"/api/cockpit/watches/{w['id']}/evaluate").json())) for _ in range(2)]
            [t.start() for t in clicks]
            [t.join() for t in clicks]
            made = [g['decision'] for g in got if g['decision']]
            self.assertEqual(len(made), 1, 'two fast clicks give one decision')
            d = made[0]
            self.assertEqual((d['state'], d['watch_version'], d['order_mode'], d['trade_account_id']), ('PENDING', w['version'], 'PAPER', a['id']))
            self.assertIn('evaluating never places', d['state_reason'])
            self.assertTrue(all(g['placed'] is False for g in got))
            why = ' | '.join(next(g for g in got if g['decision'])['why_not_placed'])
            self.assertIn('evaluates only', why)
            self.assertIn('runtime is paused', why)
            self.assertEqual(self.orders(), [])
            self.assertEqual([e['event'] for e in self.history(d['id'])], ['GENERATED'])
            # "Run the loop now" with the runtime ON still places nothing: a person's click evaluates
            with self.connect() as db:
                db.execute('UPDATE tr_settings SET runtime_enabled=true WHERE id')
                db.execute("UPDATE cockpit_watches SET status='ACTIVE' WHERE id=%s", (w4['id'],))
            ran = self.ok(self.alice.post('/api/cockpit/tick'))
            self.assertEqual((ran['decisions'], ran['placed']), (1, False))
            self.assertEqual(self.orders(), [])
            # a paused watch: "Decide now" shows the plan; it cannot be approved while the watch is paused
            ev = self.ok(self.alice.post(f"/api/cockpit/watches/{w30['id']}/evaluate"))
            self.assertEqual(ev['decision']['state'], 'SHOWN')
            self.assertIn('the watch is paused', ' '.join(ev['why_not_placed']))
            self.assertIn('WATCH_PAUSED', self.approve(ev['decision']['id'], 409)['detail'])
            self.assertEqual(self.orders(), [])
        # the held plan of the first click is placed by an explicit approval
        self.assertEqual(self.approve(d['id'])['state'], 'PLACED')
        self.assertEqual(len(self.orders()), 2)
        self.assertEqual([e['event'] for e in self.history(d['id'])], ['GENERATED', 'ATTEMPTED', 'PLACED'])

    @OPEN
    def test_the_loop_on_auto_places_fresh_plans_and_never_an_old_bar(self, _open):
        a, _b, _ins, body, w = self.watch('SHOW')
        self.production(a, 'H1')
        self.production(a, 'H4')
        w = self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'AUTO', 'reason': 'paper auto', 'version': w['version']}))
        w4 = self.ok(self.alice.post('/api/cockpit/watches', json={**body, 'timeframe': 'H4', 'mode': 'AUTO', 'reason': 'paper auto H4'}), 201)
        # H1: fresh bar. H4: the newest stored bar closed long ago (a quiet feed): decided for the record, never placed.
        views = {'H1': self.canned(a), 'H4': self.canned(a, bars_back=10, tf='H4')}
        with patch.object(cockpit, 'view', lambda db, **kw: views[kw['tf']]):
            out = cockpit.tick(datetime.now(UTC), force=True, auto=True)
        self.assertEqual((out['decisions'], out['errors']), (2, []))
        with self.connect() as db:
            rows = {r['watch_id']: r for r in db.execute('SELECT * FROM cockpit_decisions').fetchall()}
        fresh, stale = rows[UUID(w['id'])], rows[UUID(w4['id'])]
        self.assertEqual((fresh['state'], len(fresh['orders'])), ('PLACED', 2))
        self.assertEqual(fresh['order_expires_at'], fresh['expires_at'], 'the orders end with the plan by default')
        self.assertEqual([(e['event'], e['actor']) for e in self.history(fresh['id'])],
                         [('GENERATED', 'auto (alice)'), ('ATTEMPTED', 'auto (alice)'), ('PLACED', 'auto (alice)')])
        self.assertEqual(stale['state'], 'EXPIRED')
        self.assertIn('OLD_BAR', stale['state_reason'])
        self.assertEqual(stale['orders'], [])
        self.assertEqual(len(self.orders()), 2)
        self.assertTrue(all(o['expires_at'] == fresh['expires_at'] and o['source'] == 'COCKPIT' for o in self.orders()))

    # ---------- EX-07, EX-09, partial failure, conflicting approvals ----------

    @OPEN
    def test_a_limit_order_ends_with_its_plan_unless_the_setting_says_otherwise(self, _open):
        _a, _b, _ins, _body, w = self.watch()
        ends = datetime.now(UTC) + timedelta(hours=1)
        far = {'side': 'BUY', 'entry': '1.00000', 'sl': '0.99000', 'tp1': '1.01000', 'tp2': '1.02000', 'order_type': 'LIMIT', 'partial': 0.5,
               'size': {'legs': [{'quantity': '0.05', 'take_profit': '1.01000'}]}}
        did = self.held(w, 1, plan=far, order_expires_at=ends, expires_at=ends)
        keep = self.held(w, 2, plan=far, order_expires_at=None, expires_at=ends)      # order lifetime GTC: its own time in force decides
        self.approve(did)
        self.approve(keep)
        by = {UUID(str(o['ticket_origin']['decision_id'])): o for o in self.orders()}
        self.assertEqual((by[did]['state'], by[did]['expires_at']), ('ACKNOWLEDGED', ends))
        self.assertIsNone(by[keep]['expires_at'])
        with store.transaction('write') as db:
            oms.match(db, ends + timedelta(minutes=1))
        by = {UUID(str(o['ticket_origin']['decision_id'])): o for o in self.orders()}
        self.assertEqual(by[did]['state'], 'EXPIRED', 'the working order did not outlive its plan')
        self.assertEqual([(e['event'], e['actor']) for e in self.history(did)][-1], ('ORDER_ENDED', 'order engine'))
        self.assertEqual(by[keep]['state'], 'ACKNOWLEDGED', 'a deliberately longer order stays, and is visible as such')
        s = self.ok(self.alice.get('/api/cockpit/settings'))
        self.assertEqual((s['value']['order_lifetime'], s['value']['max_bar_age']), ('PLAN', 2))
        self.ok(self.alice.put('/api/cockpit/settings', json={'value': {**s['value'], 'order_lifetime': 'FOREVER'}, 'version': s['version'], 'reason': 'not a lifetime'}), 422)

    @OPEN
    def test_a_refused_leg_is_recorded_as_partial_with_both_orders_linked(self, _open):
        a, _b, _ins, _body, w = self.watch()
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_ORDER_QTY', 'value': '0.06',
                                                                  'reason': 'small orders only'}), 201)
        plan = {'side': 'BUY', 'entry': '1.08010', 'sl': '1.07800', 'tp1': '1.08220', 'tp2': '1.08430', 'order_type': 'MARKET', 'partial': 0.5,
                'size': {'legs': [{'quantity': '0.05', 'take_profit': '1.08220'}, {'quantity': '0.50', 'take_profit': '1.08430'}]}}
        did = self.held(w, 1, plan=plan)
        done = self.approve(did)
        self.assertEqual(done['state'], 'PLACED')
        self.assertIn('1 of 2 leg(s) refused', done['state_reason'])
        self.assertIn('MAX_ORDER_QTY', done['state_reason'])
        last = self.history(did)[-1]
        self.assertEqual(last['event'], 'PARTIAL')
        self.assertEqual(sorted(x['state'] for x in last['detail']['legs']), ['FILLED', 'REJECTED'])
        self.assertEqual(len(last['orders']), 2)

    @OPEN
    def test_two_approvals_of_one_plan_place_it_once(self, _open):
        _a, _b, _ins, _body, w = self.watch()
        tom = self.person('tom', ['TRADING_OPS'])
        did = self.held(w, 1)
        codes = []
        both = [threading.Thread(target=lambda who=who: codes.append(who.post(f'/api/cockpit/decisions/{did}/approve', json={'reason': 'approve it'}).status_code))
                for who in (self.alice, tom)]
        [t.start() for t in both]
        [t.join() for t in both]
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(len(self.orders()), 2, 'one plan, two legs, once')
        self.assertEqual([e['event'] for e in self.history(did)].count('PLACED'), 1)

    # ---------- permission, restart, an old screen ----------

    @OPEN
    def test_a_person_without_the_account_cannot_place_and_auto_stops_when_its_person_loses_it(self, _open):
        a, b, _ins, body, w = self.watch()
        tom = self.person('tom', ['TRADING_OPS'])
        with self.connect() as db:
            db.execute("UPDATE cfg_users SET trade_account_scope=%s WHERE username='tom'", ([UUID(b['id'])],))
        did = self.held(w, 1)
        out = self.approve(did, 403, who=tom)
        self.assertIn('PERMISSION: tom may not place this plan now', out['detail'])
        self.assertEqual(self.state(did)['state'], 'PENDING', 'another person who may trade the account can still approve it')
        self.assertEqual([(e['event'], e['actor']) for e in self.history(did)], [('REFUSED', 'tom')])
        self.assertEqual(self.orders(), [])
        self.assertEqual(self.approve(did)['state'], 'PLACED')
        # AUTO acts for the person who last saved the watch. When that person loses the account, AUTO places nothing.
        self.production(a, 'H4')
        w4 = self.ok(self.alice.post('/api/cockpit/watches', json={**body, 'timeframe': 'H4', 'mode': 'AUTO', 'reason': 'paper auto H4'}), 201)
        with self.connect() as db:
            db.execute("UPDATE cfg_users SET trade_account_scope=%s WHERE username='alice'", ([UUID(b['id'])],))
        before = len(self.orders())
        with patch.object(cockpit, 'view', lambda db, **kw: self.canned(a, tf=kw['tf'])):
            cockpit.tick(datetime.now(UTC), force=True, auto=True)
        with self.connect() as db:
            d = db.execute('SELECT * FROM cockpit_decisions WHERE watch_id=%s', (w4['id'],)).fetchone()
        self.assertEqual(d['state'], 'PENDING')
        self.assertIn('AUTO did not place: PERMISSION: alice may not place', d['state_reason'])
        self.assertEqual(len(self.orders()), before)

    @OPEN
    def test_a_restart_decides_and_places_a_bar_once(self, _open):
        a, _b, _ins, body, w = self.watch('SHOW')
        self.production(a, 'H1')
        w = self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'AUTO', 'reason': 'paper auto', 'version': w['version']}))
        with patch.object(cockpit, 'view', lambda db, **kw: self.canned(a)):
            cockpit.tick(datetime.now(UTC), force=True, auto=True)
            first = len(self.orders())
            cockpit._LAST.clear()                       # the process restarted: nothing in memory
            with self.connect() as db:                  # and even the watch's "last decided bar" was lost
                db.execute('UPDATE cockpit_watches SET last_bar=NULL WHERE id=%s', (w['id'],))
            again = cockpit.tick(datetime.now(UTC), force=True, auto=True)
        self.assertEqual(first, 2)
        self.assertEqual(again['errors'], [])
        self.assertEqual(len(self.orders()), 2, 'the same bar is decided once and its orders exist once')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM cockpit_decisions').fetchone()['n'], 1)

    @OPEN
    def test_an_old_screen_cannot_act_on_what_has_changed(self, _open):
        a, _b, _ins, body, w = self.watch()
        did = self.held(w, 1)
        newer = self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'risk_pct': '1.0', 'reason': 'more risk', 'version': w['version']}))
        # the old screen still shows the plan with an Approve button, and the watch at its old revision
        self.assertEqual(self.approve(did, 409)['detail'], 'This decision is superseded.')
        stale = self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'AUTO', 'reason': 'from the old screen', 'version': w['version']})
        self.assertEqual(stale.status_code, 409, stale.text)
        fresh = self.held(newer, 1, slot=3)
        self.assertEqual(self.approve(fresh)['state'], 'PLACED')
        self.assertEqual(self.approve(fresh, 409)['detail'], 'This decision is placed.')   # a second click on the old screen
        self.assertEqual(len(self.orders()), 2)
        listed = {x['id']: x for x in self.ok(self.alice.get('/api/cockpit/decisions'))['items']}
        self.assertEqual((listed[str(did)]['state'], listed[str(did)]['watch_version'], listed[str(did)]['watch_version_now']), ('SUPERSEDED', w['version'], newer['version']))
        self.assertTrue(self.ok(self.alice.get('/api/cockpit/decisions?state=SUPERSEDED'))['items'])

    # ---------- RK-01 ----------

    def test_size_comes_from_the_exact_book_with_its_valuation_time(self):
        connection, (a, _b, _c), ins = self.setup_accounts()
        self.plan(a, ins, 'EU_CK')
        with self.connect() as db:
            db.execute("""INSERT INTO pf_positions(id, account_id, instrument_id, mode, quantity, avg_price, realised_pnl, currency)
                          VALUES (gen_random_uuid(), %s, %s, 'PAPER', 0, 0, -4000, 'USD')""", (a['id'], ins['id']))
        t0 = datetime(2026, 7, 1, tzinfo=UTC)
        bars = [{'bar_time': t0 + timedelta(hours=i), 'open': 1.08, 'high': 1.0815, 'low': 1.0785, 'close': 1.08} for i in range(40)]
        instrument = {'id': ins['id'], 'symbol': 'EURUSD', 'tick_size': '0.00001', 'quantity_step': '0.01', 'min_quantity': '0.01', 'contract_size': '100000',
                      'quote_currency': 'USD'}

        def size(book):
            with store.transaction('read') as db:
                return cockpit.plan(db, bars=bars, atrs=[0.002] * 40, side='BUY', views=[], bar_index={}, cfg=truth.settings(db), instrument=instrument,
                                    tf='H1', account={'id': a['id'], 'code': a['code'], 'base_currency': 'USD', 'book': book}, risk_pct=1.0,
                                    multiplier=1.0, lines_now={})['size']
        paper, broker = size('PAPER'), size('BROKER')
        self.assertEqual((paper['book'], broker['book']), ('PAPER', 'BROKER'))
        self.assertEqual(Decimal(broker['equity']) - Decimal(paper['equity']), Decimal(4000), 'the Paper loss is not the Broker book\'s')
        self.assertGreater(Decimal(broker['quantity']), Decimal(paper['quantity']))
        self.assertEqual(paper['account_id'], a['id'])
        self.assertLess(abs((datetime.fromisoformat(paper['valued_at']) - datetime.now(UTC)).total_seconds()), 60)
        from corei_os_mini.trading import portfolio
        real = portfolio.equity
        with patch.object(portfolio, 'equity', lambda db, account_id, mode=None: {**real(db, account_id, mode), 'complete': False, 'missing_fx': ['JPY'],
                                                                                 'unvalued': [{'symbol': 'USDJPY'}]}):
            none = size('PAPER')
        self.assertEqual(none['quantity'], '0')
        self.assertIn('cannot be valued (missing JPY)', none['notes'][0])
        self.assertEqual(none['legs'], [])
        # a position limit: the room left in THIS book, exact to the lot step
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_POSITION_QTY', 'value': '0.30',
                                                                  'reason': 'small book'}), 201)
        with self.connect() as db:
            db.execute("UPDATE pf_positions SET quantity=0.25, avg_price=1.08 WHERE account_id=%s AND mode='PAPER'", (a['id'],))
        self.quote(a['id'], 1.08000, 1.08010, datetime.now(UTC) - timedelta(hours=3))
        cut, free = size('PAPER'), size('BROKER')
        self.assertEqual((cut['quantity'], Decimal(cut['held'])), ('0.05', Decimal('0.25')), cut['notes'])
        self.assertIn('the paper book already holds 0.25 of the 0.3 max position qty', ' '.join(cut['notes']))
        self.assertEqual(free['quantity'], '0.3', 'the broker book holds nothing: the whole limit is its room')
        # the price behind the book's valuation is 3 hours old: said by default, refused when the setting says so
        self.assertTrue(cut['valuation']['stale'])
        self.assertIn('180 min old (limit 60', ' '.join(cut['notes']))
        self.assertFalse(free['valuation']['stale'], 'a book with no holdings has no price to be stale')
        s0 = self.ok(self.alice.get('/api/cockpit/settings'))
        self.ok(self.alice.put('/api/cockpit/settings', json={'value': {**s0['value'], 'valuation_stale': 'REFUSE'}, 'version': s0['version'],
                                                              'reason': 'no size on old prices'}))
        refused = size('PAPER')
        self.assertEqual((refused['quantity'], refused['legs']), ('0', []))
        self.assertIn('size not computed', ' '.join(refused['notes']))


@only_own_tests
class Dispatch(te.Execution):
    """EX-01: an approved broker order is checked again, under its lock, just before it is sent."""

    def ready(self):
        _connection, a, b, ins = self.real_account()
        self.sending()
        return a, b, ins

    def limit(self, a, kind, value):
        return self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': kind, 'value': value,
                                                                         'reason': 'tightened while an order waited'}), 201)

    def test_a_limit_lowered_while_the_order_waited_refuses_it_and_nothing_is_sent(self):
        a, _b, ins = self.ready()
        waiting = self.place(a, ins, 'hold-1', qty='0.10')
        self.assertEqual(waiting['state'], 'APPROVED')
        self.limit(a, 'MAX_ORDER_QTY', '0.05')
        out = execution.send_one(waiting['id'])
        self.assertEqual(out['state'], 'REJECTED')
        self.assertEqual(self.broker.sends, 0)
        o = self.order(waiting['id'])
        self.assertIn('MAX_ORDER_QTY', o['reasons'][0])
        self.assertNotIn('SUBMITTED', [e['state_to'] for e in o['events']])
        with self.connect() as db:
            stages = [r['inputs'].get('stage') for r in db.execute('SELECT inputs FROM risk_decisions WHERE order_id=%s AND NOT approved', (waiting['id'],)).fetchall()]
        self.assertIn('dispatch', stages, 'the refusal at sending is on the risk record')
        # its own reservation is not counted against it: two orders that fit the position limit together are both sent
        self.limit(a, 'MAX_POSITION_QTY', '0.05')
        first, second = self.place(a, ins, 'fit-1', qty='0.02'), self.place(a, ins, 'fit-2', qty='0.03')
        self.assertEqual((first['state'], second['state']), ('APPROVED', 'APPROVED'))
        self.assertNotEqual(execution.send_one(first['id'])['state'], 'REJECTED')
        self.assertNotEqual(execution.send_one(second['id'])['state'], 'REJECTED')
        self.assertEqual(self.broker.sends, 2)

    def test_permission_taken_away_kill_switch_and_ended_lifetime_stop_the_send(self):
        from corei_os_mini.operator_auth import hash_password
        a, b, ins = self.ready()
        with self.connect() as db:
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password, trade_account_scope) "
                       "VALUES (%s,'carol','Carol',%s,ARRAY['TRADING_OPS'],false,%s)", (uuid4(), hash_password(te.tt.tmd.PASSWORD), [UUID(a['id'])]))
        mine = self.place(a, ins, 'perm-1', actor='carol')
        self.assertEqual(mine['state'], 'APPROVED')
        with self.connect() as db:
            db.execute("UPDATE cfg_users SET trade_account_scope=%s WHERE username='carol'", ([UUID(b['id'])],))
        out = execution.send_one(mine['id'])
        self.assertEqual(out['state'], 'REJECTED')
        self.assertIn('PERMISSION_CHANGED', self.order(mine['id'])['reasons'][0])
        late = self.place(a, ins, 'late-1', order_type='LIMIT', limit_price=Decimal('1.07000'), good_till=NOW - timedelta(minutes=1))
        self.assertEqual(late['state'], 'APPROVED')
        self.assertIn('ORDER_EXPIRED', execution.send_one(late['id'])['reasons'][0])
        killed = self.place(a, ins, 'kill-1')
        self.ok(self.alice.post('/api/trading/risk/kill-switches', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'stop this account'}), 201)
        self.assertIn('KILL_SWITCH_ACCOUNT', execution.send_one(killed['id'])['reasons'][0])
        self.assertEqual(self.broker.sends, 0, 'none of the three left COREI')

    def test_a_working_order_past_its_lifetime_is_cancelled_at_the_broker_and_a_held_one_is_never_sent(self):
        a, _b, ins = self.ready()
        working = self.place(a, ins, 'life-1', order_type='LIMIT', limit_price=Decimal('1.07000'), good_till=NOW + timedelta(hours=1))
        execution.send_one(working['id'])
        self.assertEqual(self.order(working['id'])['state'], 'ACKNOWLEDGED')
        held = self.place(a, ins, 'life-2', order_type='LIMIT', limit_price=Decimal('1.07000'), good_till=NOW + timedelta(hours=1))
        with self.connect() as db:
            db.execute('UPDATE oms_orders SET hold_for_approval=true WHERE id=%s', (held['id'],))
        self.assertEqual(execution.end_of_life(NOW + timedelta(minutes=30)), 0, 'inside their lifetime nothing happens')
        self.assertEqual(execution.end_of_life(NOW + timedelta(hours=2)), 2)
        done = self.order(working['id'])
        self.assertEqual(done['state'], 'CANCELLED')
        self.assertEqual(self.broker.open, [], 'the broker no longer holds it')
        self.assertEqual([e['actor'] for e in done['events'] if e['state_to'] == 'CANCEL_PENDING'], ['lifetime'])
        never = self.order(held['id'])
        self.assertEqual(never['state'], 'REJECTED')
        self.assertIn('ORDER_EXPIRED', never['reasons'][0])
        self.assertEqual(self.broker.sends, 1)

    def test_an_order_that_only_reduces_is_still_sent_when_new_risk_is_stopped(self):
        a, _b, ins = self.ready()
        opened = self.place(a, ins, 'open-1', qty='0.10')
        execution.send_one(opened['id'])
        self.assertEqual(self.order(opened['id'])['state'], 'FILLED')
        closing = self.place(a, ins, 'close-1', side='SELL', qty='0.10', flatten=True, source='FLATTEN')
        self.assertEqual(closing['state'], 'APPROVED')
        self.limit(a, 'MAX_POSITION_QTY', '0.01')          # tightened while it waited
        self.ok(self.alice.post('/api/trading/risk/kill-switches', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'stop new risk'}), 201)
        blocked = self.place(a, ins, 'more-1', qty='0.10')
        self.assertEqual(blocked['state'], 'REJECTED', 'new risk is refused')
        out = execution.send_one(closing['id'])
        self.assertNotEqual(out['state'], 'REJECTED', out.get('reasons'))
        self.assertEqual(self.broker.sends, 2, 'the closing order left; nothing else did')

    def test_a_plans_order_refused_at_sending_is_written_into_the_plans_history(self):
        a, _b, ins = self.ready()
        with self.connect() as db:
            wid, did = uuid4(), uuid4()
            db.execute("""INSERT INTO cockpit_watches(id, account_id, broker_symbol, timeframe, trade_account_id, order_mode, mode, created_by, updated_by)
                          VALUES (%s,%s,'EURUSD','H1',%s,'BROKER','ASK','alice','alice')""", (wid, a['id'], a['id']))
            db.execute("""INSERT INTO cockpit_decisions(id, watch_id, bar_time, decision, side, state, plan, why)
                          VALUES (%s,%s,%s,'TAKE','BUY','PLACED','{}','{}')""", (did, wid, NOW))
        o = self.place(a, ins, 'plan-leg-1', qty='0.10', source='COCKPIT', ticket_origin={'kind': 'COCKPIT', 'decision_id': str(did), 'leg': 1})
        self.limit(a, 'MAX_ORDER_QTY', '0.05')
        self.assertEqual(execution.send_one(o['id'])['state'], 'REJECTED')
        with self.connect() as db:
            ev = db.execute('SELECT event, actor, reason, orders FROM cockpit_decision_events WHERE decision_id=%s', (did,)).fetchall()
        self.assertEqual([(e['event'], e['actor']) for e in ev], [('ORDER_REFUSED', 'order engine')])
        self.assertIn('MAX_ORDER_QTY', ev[0]['reason'])
        self.assertEqual(ev[0]['orders'], [UUID(o['id'])])

    def test_the_upstox_route_is_refused_before_upstox_is_called(self):
        from corei_os_mini.trading import brokers as brokers_mod
        a, _b, ins = self.ready()
        made = []

        class Upstox:
            def __init__(self, *_a, **_k):
                made.append('client')

            def place(self, *_a, **_k):
                made.append('place')
                return {'order_id': 'U-1'}
        with patch.object(execution, 'gate', return_value=('UPSTOX', [])), patch.object(brokers_mod, 'Upstox', Upstox):
            o = self.place(a, ins, 'up-held-1', qty='0.10')
            self.limit(a, 'MAX_ORDER_QTY', '0.05')
            execution.dispatch()
        d = self.order(o['id'])
        self.assertEqual(d['state'], 'REJECTED', d.get('reasons'))
        self.assertIn('MAX_ORDER_QTY', d['reasons'][0])
        self.assertNotIn('place', made, 'nothing was sent to Upstox')

    def test_a_lost_reply_is_looked_up_and_never_sent_again(self):
        a, _b, ins = self.ready()
        self.broker.behaviour = 'lost'
        o = self.place(a, ins, 'lost-1')
        self.assertEqual(execution.send_one(o['id'])['state'], 'UNKNOWN')
        self.assertEqual(self.broker.sends, 1)
        self.assertIsNone(execution.send_one(o['id']), 'an order whose outcome is unknown is not ours to send')
        execution.dispatch()
        self.assertEqual(self.broker.sends, 1, 'one accepted action, one order life, one send')


@only_own_tests
class Routes(tv.VenueLifecycle):
    """EX-01 on every other broker route: the recheck sits before any adapter, so a lowered limit stops the send on each."""

    def refused_before_the_venue(self, venue):
        from contextlib import ExitStack
        _c, a, _b, ins = self.real_account()
        self.sending()
        server = tv.ScriptedVenue(venue) if venue != 'FIX_ORDERS' else None
        tv.ScriptedFix.reports, tv.ScriptedFix.sent, tv.ScriptedFix.mode = {}, [], None
        acct = tv.account(venue)
        with ExitStack() as stack:
            stack.enter_context(patch.object(execution, 'gate', return_value=(venue, [])))
            stack.enter_context(patch.object(tv.venues, '_account', lambda _id: dict(acct, id=a['id'])))
            stack.enter_context(patch.object(tv.venues.store, 'use_credential', lambda *x, **k: dict(tv.KEYS)))
            stack.enter_context(patch.object(tv.venues, 'http', server) if server else patch('corei_os_mini.md.fix_reader.Session', tv.ScriptedFix))
            o = self.place(a, ins, f'{venue}-held', qty='0.5', order_type='LIMIT', limit_price=Decimal('1.07000'))
            self.assertEqual(o['state'], 'APPROVED')
            self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_ORDER_QTY', 'value': '0.1',
                                                                      'reason': 'tightened while an order waited'}), 201)
            execution.dispatch()
            d = self.order(o['id'])
            self.assertEqual(d['state'], 'REJECTED', d.get('reasons'))
            self.assertIn('MAX_ORDER_QTY', d['reasons'][0])
            written = [c for c in server.calls if c[0] != 'GET' and not c[1].endswith('/auth/status')] if server else tv.ScriptedFix.sent
            self.assertEqual(written, [], f'nothing was written to {venue}')

    def test_binance_route(self):
        self.refused_before_the_venue('BINANCE')

    def test_bybit_route(self):
        self.refused_before_the_venue('BYBIT')

    def test_ibkr_route(self):
        self.refused_before_the_venue('IBKR')

    def test_fix_route(self):
        self.refused_before_the_venue('FIX_ORDERS')


if __name__ == '__main__':
    import unittest
    unittest.main()
