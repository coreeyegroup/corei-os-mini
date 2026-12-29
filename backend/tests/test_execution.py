"""Real execution (Stage 7) and post-trade (Stage 8) against a scripted broker, plus the advanced risk, strategy and
portfolio controls. The broker adapter's transport is replaced by a fake MT5 account that executes, refuses, goes
silent after executing (the UNKNOWN case), keeps positions and deals and answers look-ups by tag — so every path of
the dispatcher is exercised: SUBMITTED before sending, fills once per deal, REJECTED with the broker's reason, NOT_SENT,
UNKNOWN resolved by a look-up and never by sending again, a crash between send and answer, cancel, four-eyes on LIVE,
a kill switch engaged after approval. Then reconciliation breaks and the actions on them, TCA, journal, statements and
CSV; margin, leverage, notional, price-deviation and VaR limits, stress scenarios; partitions and allocation, copy
trading, smart routing, attribution; optimisation with walk-forward, and drift."""
from __future__ import annotations

import importlib
import importlib.util
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.trading import brokers, execution, oms, posttrade  # noqa: E402

UTC = timezone.utc
NOW = tt.NOW
MAGIC = 7770001


class FakeBroker:
    """A scripted MT5 account behind the bridge: what mt5_call would return, with the bridge's shapes."""

    def __init__(self):
        self.behaviour = 'ok'
        self.modify = 'ok'      # ok | reject | notsent | lost (applied, answer lost) | lost_unapplied
        self.modifies = 0
        self.sends = 0
        self.deals: list[dict] = []
        self.open: list[dict] = []
        self.history: list[dict] = []
        self.external: list[dict] = []
        self.ticket = 5000
        self.price = '1.08012'
        self.balance = '10000'

    def _deal(self, o: dict, volume: str, price: str) -> dict:
        self.ticket += 1
        d = {'ticket': self.ticket, 'order': self.ticket + 100000, 'symbol': o['symbol'], 'side': o['side'], 'entry': 'IN', 'volume': volume,
             'price': price, 'commission': '-0.7', 'swap': '0', 'fee': '0', 'profit': '0', 'time': '2026-11-18T10:00:01.000', 'comment': o['tag'],
             'magic': MAGIC, 'position_id': 777, 'reason': 'EXPERT'}
        self.deals.append(d)
        return d

    def positions(self) -> list[dict]:
        net: dict = {}
        for d in self.deals:
            if d['magic'] == MAGIC:
                net[d['symbol']] = net.get(d['symbol'], Decimal(0)) + (Decimal(d['volume']) if d['side'] == 'BUY' else -Decimal(d['volume']))
        out = [{'ticket': i, 'symbol': s, 'side': 'BUY' if q > 0 else 'SELL', 'volume': str(abs(q)), 'price_open': '1.08', 'magic': MAGIC}
               for i, (s, q) in enumerate(net.items()) if q]
        return out + self.external

    def call(self, account_id, actor, mode, payload, purpose, timeout=30):
        if mode == 'book':
            tag = payload.get('tag')
            pick = (lambda rows: [r for r in rows if str(r.get('comment') or '').startswith(tag)]) if tag else (lambda rows: [])
            return {'t': 'book', 'money': {'balance': self.balance, 'equity': '10050', 'margin': '100', 'margin_free': '9950'}, 'positions': self.positions(),
                    'orders': self.open, 'deals': self.deals,
                    'tagged': {'orders': pick(self.open), 'positions': [], 'history_orders': pick(self.history), 'deals': pick(self.deals)}}
        action, o = payload['action'], payload.get('order') or {}
        if action == 'check':
            return {'t': 'trade', 'action': 'check', 'results': [{'retcode': 0, 'ok': True, 'margin': '108'}]}
        if action == 'cancel':
            gone = [x for x in self.open if x['comment'].startswith(o['tag'])]
            self.open = [x for x in self.open if x not in gone]
            self.history += [{**x, 'state': 'CANCELED'} for x in gone]
            return {'t': 'trade', 'action': 'cancel', 'results': [{'retcode': 10009, 'ok': True} for _ in gone]}
        if action == 'modify':
            if self.modify == 'notsent':
                raise brokers.NotSent('BRIDGE_UNREACHABLE: cannot reach the bridge')
            self.modifies += 1
            if self.modify == 'reject':
                return {'t': 'trade', 'action': 'modify', 'results': [{'retcode': 10015, 'ok': False, 'text': 'invalid price'}]}
            hit = [x for x in self.open if x['comment'].startswith(o['tag'])]
            if self.modify != 'lost_unapplied':
                for x in hit:
                    x['price_open'] = o['price']
            if self.modify in ('lost', 'lost_unapplied'):
                raise brokers.Lost('BRIDGE_NO_ANSWER: sent, then timeout')
            return {'t': 'trade', 'action': 'modify', 'results': [{'retcode': 10009, 'ok': True, 'text': 'done'}]}
        # send
        if self.behaviour == 'notsent':
            raise brokers.NotSent('BRIDGE_UNREACHABLE: cannot reach the bridge')
        self.sends += 1
        if self.behaviour == 'reject':
            return {'t': 'trade', 'action': 'send', 'results': [{'retcode': 10019, 'ok': False, 'text': 'not enough money'}]}
        if o['order_type'] != 'MARKET':
            self.ticket += 1
            self.open.append({'ticket': self.ticket, 'symbol': o['symbol'], 'type': 'BUY_LIMIT', 'state': 'PLACED', 'comment': o['tag'],
                              'price_open': o.get('price')})
            return {'t': 'trade', 'action': 'send', 'results': [{'retcode': 10008, 'ok': True, 'order': self.ticket, 'deal': 0, 'volume': '0', 'price': '0'}]}
        d = self._deal(o, o['volume'], self.price)
        if self.behaviour == 'lost':
            raise brokers.Lost('BRIDGE_NO_ANSWER: sent, then timeout')
        return {'t': 'trade', 'action': 'send', 'results': [{'retcode': 10009, 'ok': True, 'deal': d['ticket'], 'order': d['order'], 'volume': d['volume'],
                                                             'price': d['price']}], 'via': {'host': 'vps', 'port': 9443, 'route': 'vps-nys'}}


class Execution(tt.Trading):
    test_paper_trade_end_to_end = None
    test_tickets_limits_and_unknown = None
    test_broker_mode_refused_and_loss_limit_stops = None
    test_backtest_no_look_ahead = None

    def setUp(self):
        super().setUp()
        self.broker = FakeBroker()
        # 1.47.0: an approved order is checked again against the clock, the price and the book just before it is sent.
        # This fixture's orders and prices are dated NOW, so that recheck's clock reads NOW too. (Kept before the broker
        # patch: subclasses replace the last patch.)
        self.patches.append(patch('corei_os_mini.trading.execution._recheck_clock', return_value=NOW))
        self.patches[-1].start()
        self.patches.append(patch('corei_os_mini.trading.brokers.mt5_call', self.broker.call))
        self.patches[-1].start()

    def real_account(self, environment='DEMO'):
        connection, (a, b, c), instrument = self.setup_accounts(environment)
        self.ok(self.alice.post('/api/config/mappings', json={'connection_id': connection['id'], 'instrument_id': instrument['id'],
                                                              'broker_symbol': 'EURUSD', 'usage': 'BOTH'}), 201)
        with self.connect() as db:
            db.execute("UPDATE cfg_connections SET adapter='TERMINAL_BRIDGE', settings = settings || %s::jsonb WHERE id=%s",
                       (json.dumps({'bridge': {'host': '203.0.113.5', 'port': 9443, 'fingerprint': 'AA' * 32}}), UUID(connection['id'])))
            db.execute("UPDATE cfg_accounts SET trading_permission='TRADING'")
        self.quote(a['id'], 1.08000, 1.08010, NOW)
        return connection, a, b, instrument

    def live_ready(self, account):
        """Meet the pre-LIVE policy for one LIVE account: firm limits, four-eyes on every LIVE order, an alert channel
        (alice and bob are both risk approvers)."""
        for kind, value in (('MAX_ORDER_NOTIONAL', '10000000'), ('MAX_DAILY_LOSS', '100000'), ('MAX_POSITION_QTY', '100')):
            self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'FIRM', 'kind': kind, 'value': value, 'reason': 'pre-LIVE policy'}), 201)
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET live_four_eyes='ALL'")
            db.execute("INSERT INTO cfg_alert_channels(id, kind, name, target) VALUES (gen_random_uuid(), 'WEBHOOK', 'desk', 'https://example.invalid/hook')")
        self.broker_permits(account)

    def broker_permits(self, account):
        """The broker's own, current word that the account may trade (1.8.0, S-1.6), as an MT5 book read records it."""
        from corei_os_mini.trading import permissions
        with store.transaction('write') as db:
            permissions.from_mt5_account(db, account['id'], {'TradeAllowed': True})

    def sending(self, env='DEMO', on=True):
        with self.connect() as db:
            db.execute('UPDATE cfg_execution_controls SET trading_enabled=%s WHERE environment=%s', (on, env))

    def place(self, a, instrument, seed, side='BUY', qty='0.10', **kw):
        with store.transaction('write') as db:
            return oms.place(db, account_id=a['id'], instrument_id=instrument['id'], side=side, quantity=Decimal(qty), mode=kw.pop('mode', 'BROKER'),
                             seed=seed, actor=kw.pop('actor', 'alice'), at=kw.pop('at', NOW), **kw)

    def order(self, oid):
        return self.ok(self.alice.get(f'/api/trading/orders/{oid}'))

    def test_a_fill_long_after_sending_is_recorded(self):
        """1.40.5: latency_ms is 32-bit (about 24.8 days); a limit order filled 40 days after sending, or a fill stamped
        before sending, used to fail the whole fill write (integer out of range). The fill is recorded, latency empty."""
        _c, a, _b, ins = self.real_account()
        self.sending()
        lim = self.place(a, ins, 'late-fill', order_type='LIMIT', limit_price=Decimal('1.07000'))
        execution.dispatch()
        sent = self.order(lim['id'])['submitted_at']
        sent = datetime.fromisoformat(sent) if isinstance(sent, str) else sent
        with store.transaction('write') as db:
            cur = dict(db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (lim['id'],)).fetchone())
            cur = oms._fill(db, cur, Decimal('0.04'), Decimal('1.07000'), None, 'broker', sent + timedelta(days=40), deal_id='late-1', copy_to_followers=False)
            cur = oms._fill(db, cur, Decimal('0.06'), Decimal('1.07000'), None, 'broker', sent - timedelta(days=40), deal_id='late-2', copy_to_followers=False)
            self.assertEqual(cur['state'], 'FILLED')
            rows = db.execute('SELECT latency_ms FROM oms_fills WHERE order_id=%s', (lim['id'],)).fetchall()
        self.assertEqual([r['latency_ms'] for r in rows], [None, None])

    def test_amendment_is_replace_pending_until_the_broker_answers(self):
        """C-05: REPLACE_PENDING is on record before the broker is asked; old terms stay until the broker accepts;
        refused → old terms; no answer → stays pending, blocks a second amend or cancel, resolved by look-up or operator."""
        _c, a, _b, ins = self.real_account()
        self.sending()
        lim = self.place(a, ins, 'amend-1', order_type='LIMIT', limit_price=Decimal('1.07000'))
        execution.dispatch()
        self.assertEqual(self.order(lim['id'])['state'], 'ACKNOWLEDGED')
        url = f"/api/trading/orders/{lim['id']}"

        # Accepted: pending first, then the new price, back to ACKNOWLEDGED.
        done = self.ok(self.alice.post(url + '/modify', json={'limit_price': '1.07100', 'reason': 'closer to the market'}))
        self.assertEqual((done['state'], Decimal(done['limit_price'])), ('ACKNOWLEDGED', Decimal('1.07100')))
        self.assertIsNone(done['pending_replace'])
        states = [e['state_to'] for e in self.order(lim['id'])['events']]
        self.assertEqual(states[-2:], ['REPLACE_PENDING', 'ACKNOWLEDGED'])

        # Refused: old terms kept, working again.
        self.broker.modify = 'reject'
        r = self.alice.post(url + '/modify', json={'limit_price': '1.07200', 'reason': 'try a better price'})
        self.assertEqual(r.status_code, 409, r.text)
        d = self.order(lim['id'])
        self.assertEqual((d['state'], Decimal(d['limit_price'])), ('ACKNOWLEDGED', Decimal('1.07100')))

        # No answer and not applied: stays REPLACE_PENDING with old terms; no second amend, no cancel.
        self.broker.modify = 'lost_unapplied'
        r = self.alice.post(url + '/modify', json={'limit_price': '1.07300', 'reason': 'try another price'})
        self.assertEqual(r.status_code, 504, r.text)
        d = self.order(lim['id'])
        self.assertEqual((d['state'], Decimal(d['limit_price'])), ('REPLACE_PENDING', Decimal('1.07100')))
        self.assertEqual(d['pending_replace']['changes'], {'limit_price': '1.073'})
        n = self.broker.modifies
        self.assertEqual(self.alice.post(url + '/modify', json={'limit_price': '1.07400', 'reason': 'again please'}).status_code, 409)
        self.assertEqual(self.alice.post(url + '/cancel', json={'reason': 'not needed now'}).status_code, 409)
        self.assertEqual(self.broker.modifies, n, 'never amended again while the first amendment is unanswered')
        # The look-up sees the old price: still pending (an operator decides).
        self.ok(self.alice.post(url + '/check-broker'))
        self.assertEqual(self.order(lim['id'])['state'], 'REPLACE_PENDING')
        res = self.ok(self.alice.post(url + '/resolve-replace', json={'outcome': 'NOT_APPLIED', 'reason': 'terminal shows 1.071', 'evidence': 'BROKER_TERMINAL', 'observed': 'broker terminal checked by the operator'}))
        self.assertEqual((res['state'], Decimal(res['limit_price'])), ('ACKNOWLEDGED', Decimal('1.07100')))

        # No answer but applied at the broker: the look-up finds the new price working and applies it.
        self.broker.modify = 'lost'
        self.assertEqual(self.alice.post(url + '/modify', json={'limit_price': '1.07500', 'reason': 'move it up'}).status_code, 504)
        found = self.ok(self.alice.post(url + '/check-broker'))
        self.assertEqual((found['state'], Decimal(found['limit_price'])), ('ACKNOWLEDGED', Decimal('1.07500')))

        # A fill while an amendment waits: on the original terms, still pending; the order closing ends the amendment.
        self.broker.modify = 'lost_unapplied'
        self.assertEqual(self.alice.post(url + '/modify', json={'limit_price': '1.07600', 'reason': 'one more move'}).status_code, 504)
        with store.transaction('write') as db:
            cur = dict(db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (lim['id'],)).fetchone())
            cur = oms._fill(db, cur, Decimal('0.04'), Decimal('1.07500'), None, 'broker', NOW, deal_id='d-1', copy_to_followers=False)
            self.assertEqual(cur['state'], 'REPLACE_PENDING')
            cur = oms._fill(db, cur, Decimal('0.06'), Decimal('1.07500'), None, 'broker', NOW, deal_id='d-2', copy_to_followers=False)
            self.assertEqual((cur['state'], cur['pending_replace']), ('FILLED', None))

    def test_firm_wide_limits_add_up_every_account(self):
        """G16: firm-wide gross and net limits count every account's positions and working orders in the firm's
        reporting currency, serialised firm-wide; each account alone is under the limit, together they are not.
        Without a reporting currency the limit cannot be set; without an FX rate the order is blocked."""
        _c, a, b, ins = self.real_account()
        self.sending()
        self.quote(b['id'], 1.08000, 1.08010, NOW)
        body = {'scope': 'FIRM', 'kind': 'MAX_FIRM_GROSS_EXPOSURE', 'value': '300000', 'reason': 'firm cap'}
        r = self.alice.post('/api/trading/risk/limits', json=body)
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn('reporting currency', r.text)
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET firm_currency='USD'")
            for acc in (a, b):   # one standard lot long in each account: 108 000 USD each
                db.execute("INSERT INTO pf_positions(id, account_id, instrument_id, mode, quantity, avg_price, currency) VALUES (%s,%s,%s,'BROKER',1,1.08,'USD')",
                           (uuid4(), acc['id'], ins['id']))
        gross = self.ok(self.alice.post('/api/trading/risk/limits', json=body), 201)
        big = self.place(b, ins, 'firm-1', qty='1.00')
        self.assertEqual(big['state'], 'REJECTED')
        self.assertTrue(any('MAX_FIRM_GROSS_EXPOSURE' in x for x in big['reasons']), big['reasons'])
        f2 = self.place(b, ins, 'firm-2', qty='0.50')
        self.assertEqual(f2['state'], 'APPROVED', f2['reasons'])
        # The approved working order is reserved: a second one that would not fit with it is refused.
        self.assertEqual(self.place(a, ins, 'firm-3', qty='0.50')['state'], 'REJECTED', '270k + 54k > 300k: the working order counts')
        # Net per instrument across accounts.
        with self.connect() as db:
            db.execute('UPDATE risk_limits SET enabled=false WHERE id=%s', (gross['id'],))
        self.ok(self.alice.post('/api/trading/risk/limits', json={**body, 'kind': 'MAX_FIRM_NET_EXPOSURE', 'value': '300000'}), 201)
        # Worst net before: max(|2 + 0.5 working buy|, |2 − 0|) = 2.5 lots = 270k. A 3-lot sell: max(2.5, |2 − 3|) = 2.5: fits.
        f4 = self.place(a, ins, 'firm-4', side='SELL', qty='3.00')
        self.assertEqual(f4['state'], 'APPROVED', f4['reasons'])
        f5 = self.place(a, ins, 'firm-5', qty='0.30')
        self.assertEqual(f5['state'], 'REJECTED', 'buys could reach 2.8 lots = 302k net: over the 300k cap')
        self.assertTrue(any('MAX_FIRM_NET_EXPOSURE' in x for x in f5['reasons']), f5['reasons'])
        # No FX rate to the reporting currency: blocked, never assumed.
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET firm_currency='JPY'")
        fx = self.place(b, ins, 'firm-6', qty='0.01')
        self.assertTrue(any('FX_RATE_MISSING' in x and 'JPY' in x for x in fx['reasons']), fx['reasons'])

    def test_factor_exposure_across_accounts_and_factor_limits(self):
        """S-5.2: positions of every account aggregate by risk factor (currency, asset class, underlying) in the firm
        currency; a FIRM limit on one factor's net or gross refuses an order that would pass it; the risk screen shows
        the factors and the EWMA correlation of what is held."""
        _c, a, b, ins = self.real_account()
        self.sending()
        self.quote(b['id'], 1.08000, 1.08010, NOW)
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET firm_currency='USD'")
            for acc in (a, b):
                db.execute("INSERT INTO pf_positions(id, account_id, instrument_id, mode, quantity, avg_price, currency) VALUES (%s,%s,%s,'BROKER',1,1.08,'USD')",
                           (uuid4(), acc['id'], ins['id']))
        out = self.ok(self.alice.get('/api/trading/risk/factors?mode=BROKER'))
        eur = next(f for f in out['factors'] if f['factor'] == 'CURRENCY:EUR')
        usd = next(f for f in out['factors'] if f['factor'] == 'CURRENCY:USD')
        self.assertAlmostEqual(float(eur['net']), 216005.0, delta=20)
        self.assertAlmostEqual(float(usd['net']), -216005.0, delta=20)
        self.assertEqual(out['currency'], 'USD')
        self.assertIn('correlation', out)
        bad = self.alice.post('/api/trading/risk/limits', json={'scope': 'FIRM', 'kind': 'MAX_FACTOR_NET', 'value': '250000', 'reason': 'EUR cap'})
        self.assertEqual(bad.status_code, 422, 'a factor limit names its factor')
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'FIRM', 'kind': 'MAX_FACTOR_NET', 'factor': 'CURRENCY:EUR', 'value': '250000',
                                                                   'reason': 'EUR cap'}), 201)
        more = self.place(b, ins, 'fac-1', qty='0.50')
        self.assertEqual(more['state'], 'REJECTED')
        self.assertTrue(any('CURRENCY:EUR' in x for x in more['reasons']), more['reasons'])
        less = self.place(b, ins, 'fac-2', side='SELL', qty='0.50')
        self.assertEqual(less['state'], 'APPROVED', less['reasons'])

    def test_option_risk_per_underlying_and_greek_limits(self):
        """S-5.3: option positions grouped by underlying with delta (units and lots), gamma, vega and theta and a spot ×
        volatility grid; a FIRM limit on an underlying's delta refuses an order that would pass it."""
        from datetime import date
        connection, a, _b, _ins = self.real_account()
        self.sending()
        # 1.44.0: 30 days after the later of the test clock and today — a fixed date became expiry day on 18 Dec 2026
        # (an option cannot be priced on its expiry day), failing on every branch from then on.
        expiry = (max(NOW, datetime.now(timezone.utc)) + timedelta(days=30)).date()
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET firm_currency='USD'")
            und, opt = uuid4(), uuid4()
            for iid, sym, cls, kw in ((und, 'NIFTYX', 'INDEX', {}), (opt, 'NIFTYX24000CE', 'OPTION', {'underlying': 'NIFTYX', 'strike': 24000, 'expiry': expiry, 'option_type': 'CE'})):
                db.execute("INSERT INTO cfg_instruments(id, symbol, name, asset_class, base_currency, quote_currency, price_precision, quantity_precision, tick_size, "
                           "min_quantity, quantity_step, contract_size, contract_unit, underlying, strike, expiry, option_type) "
                           "VALUES (%s,%s,%s,%s,'USD','USD',2,0,0.05,1,1,%s,'unit',%s,%s,%s,%s)",
                           (iid, sym, sym, cls, 75 if cls == 'OPTION' else 1, kw.get('underlying', ''), kw.get('strike'), kw.get('expiry'), kw.get('option_type', '')))
        for iid, sym in ((und, 'NIFTYX'), (opt, 'NIFTYX24000CE')):
            self.ok(self.alice.post('/api/config/mappings', json={'connection_id': connection['id'], 'instrument_id': str(iid), 'broker_symbol': sym, 'usage': 'BOTH'}), 201)
        received = max(NOW, datetime.now(timezone.utc))
        with self.connect() as db:
            for sym, bid, ask in (('NIFTYX', 23999, 24001), ('NIFTYX24000CE', 409, 411)):
                db.execute("INSERT INTO md_latest(account_id, broker_symbol, bid, ask, source_time, received_at, seq) VALUES (%s,%s,%s,%s,%s,%s,1)",
                           (a['id'], sym, bid, ask, NOW, received))
            db.execute("INSERT INTO pf_positions(id, account_id, instrument_id, mode, quantity, avg_price, currency) VALUES (%s,%s,%s,'BROKER',2,400,'USD')",
                       (uuid4(), a['id'], opt))
        risk = self.ok(self.alice.get('/api/trading/risk/options?mode=BROKER'))
        u = next(x for x in risk['underlyings'] if x['underlying'] == 'NIFTYX')
        self.assertTrue(0.8 < u['delta_lots'] < 1.3, u)                     # two calls near the money ≈ one lot of delta
        self.assertGreater(u['vega'], 0)
        self.assertEqual(len(u['grid']), 35)
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'FIRM', 'kind': 'MAX_OPTION_DELTA', 'factor': 'UNDERLYING:NIFTYX',
                                                                   'value': '120', 'reason': 'delta cap (units of the underlying)'}), 201)
        more = self.place(a, {'id': str(opt)}, 'opt-1', qty='2')
        self.assertEqual(more['state'], 'REJECTED')
        self.assertTrue(any('MAX_OPTION_DELTA' in x and 'NIFTYX' in x for x in more['reasons']), more['reasons'])

    def test_signal_validation_registry_stages_and_live_gate(self):
        """S-4.8: a signal is validated on stored bars (point-in-time labels, purged walk-forward); the result is kept;
        promotion follows the evidence (a person cannot promote past the suggestion); a LIVE SIGNAL_BLEND deployment
        needs its signals at GATING."""
        _c, a, _b, ins = self.real_account()
        start = NOW - timedelta(days=4)
        closes = [1.10 + 0.002 * ((i // 20) % 2 and 20 - i % 20 or i % 20) / 20 for i in range(900)]
        self.bars(a['id'], closes, start)
        out = self.ok(self.alice.post('/api/trading/validations', json={'intelligence': 'SIGNAL', 'subject': 'EMA_TREND', 'account_id': a['id'],
                                                                         'broker_symbol': 'EURUSD', 'timeframe': 'M5', 'range_from': start.isoformat(),
                                                                         'range_to': NOW.isoformat(), 'horizon_bars': 3}), 201)
        self.assertIn(out['metrics']['suggested'], ('SHADOW', 'ADVISORY', 'GATING'))
        self.assertEqual(len(out['metrics']['folds']), 5)
        self.assertTrue(out['data_hash'])
        stages = self.ok(self.alice.get('/api/trading/intelligence-stages'))['items']
        self.assertEqual(next(s for s in stages if s['subject'] == 'EMA_TREND')['stage'], 'SHADOW', 'new subjects start in shadow')
        with self.connect() as db:
            db.execute("UPDATE intel_validations SET metrics = jsonb_set(metrics, '{suggested}', to_jsonb('ADVISORY'::text)) WHERE id=%s", (out['id'],))
        too_far = self.alice.put('/api/trading/intelligence-stages', json={'intelligence': 'SIGNAL', 'subject': 'EMA_TREND', 'stage': 'GATING',
                                                                          'validation_id': out['id'], 'reason': 'promote'})
        self.assertEqual(too_far.status_code, 422)
        self.assertIn('evidence', too_far.text)
        self.ok(self.alice.put('/api/trading/intelligence-stages', json={'intelligence': 'SIGNAL', 'subject': 'EMA_TREND', 'stage': 'ADVISORY',
                                                                         'validation_id': out['id'], 'reason': 'shown with its reliability'}))
        from corei_os_mini.trading import validation
        with self.connect() as db:
            self.assertIn('EMA_TREND', validation.live_gate_problem(db, 'SIGNAL_BLEND', {'components': [{'kind': 'EMA_TREND', 'weight': 1}]}) or '')
            db.execute("UPDATE intel_stages SET stage='GATING' WHERE subject='EMA_TREND'")
            self.assertIsNone(validation.live_gate_problem(db, 'SIGNAL_BLEND', {'components': [{'kind': 'EMA_TREND', 'weight': 1}]}))
            self.assertIsNone(validation.live_gate_problem(db, 'EMA_CROSSOVER', {'fast': 3}), 'only signal blends depend on validated signals')

    def test_bar_import_with_lineage_never_overwrites(self):
        """S-4.7: bars from a vendor file land in the same store with their source and licence; existing broker or
        collected bars are never overwritten; a malformed row refuses the whole file."""
        _c, a, _b, _ins = self.real_account()
        self.bars(a['id'], [1.1000, 1.1010], NOW)          # two collected bars at NOW and NOW+5m
        t = [(NOW + timedelta(minutes=5 * i)).isoformat() for i in range(4)]
        csv = 'time,open,high,low,close,volume\n' + '\n'.join(f'{x},1.2,1.21,1.19,1.2,{10 + i}' for i, x in enumerate(t))
        body = {'account_id': a['id'], 'broker_symbol': 'EURUSD', 'timeframe': 'M5', 'vendor': 'Dukascopy', 'licence': 'personal research use',
                'reason': 'deep history for research', 'csv': csv}
        out = self.ok(self.alice.post('/api/md/imports', json=body), 201)
        self.assertEqual((out['rows_in'], out['rows_added'], out['rows_skipped']), (4, 2, 2))
        with self.connect() as db:
            rows = db.execute("SELECT bar_time, close, source, import_id FROM md_bars WHERE account_id=%s AND timeframe='M5' ORDER BY bar_time", (a['id'],)).fetchall()
        self.assertEqual([r['source'] for r in rows], ['BROKER', 'BROKER', 'IMPORT', 'IMPORT'])
        self.assertEqual(float(rows[0]['close']), 1.1, 'a collected bar is never overwritten')
        self.assertEqual(str(rows[2]['import_id']), out['id'])
        listed = self.ok(self.alice.get('/api/md/imports'))['items']
        self.assertEqual((listed[0]['vendor'], listed[0]['licence']), ('Dukascopy', 'personal research use'))
        bad = self.alice.post('/api/md/imports', json={**body, 'csv': 'time,open,high,low,close\n' + t[0] + ',1.2,1.1,1.19,1.2'})
        self.assertEqual(bad.status_code, 422)
        self.assertIn('high', bad.text)

    def test_firm_wide_limit_holds_under_concurrent_orders(self):
        """G16 concurrency proof: two orders in two accounts arrive at the same moment and only one fits the firm-wide
        cap; the firm-wide lock lets exactly one through, whichever order wins."""
        import threading
        _c, a, b, ins = self.real_account()
        self.sending()
        self.quote(b['id'], 1.08000, 1.08010, NOW)
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET firm_currency='USD'")
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'FIRM', 'kind': 'MAX_FIRM_GROSS_EXPOSURE', 'value': '150000',
                                                                   'reason': 'firm cap'}), 201)
        barrier, out, errors = threading.Barrier(2), {}, []

        def go(acc, seed):
            try:
                barrier.wait()
                out[seed] = self.place(acc, ins, seed, qty='1.00')['state']   # 108k each: one fits under 150k, two do not
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
        threads = [threading.Thread(target=go, args=(acc, seed)) for acc, seed in ((a, 'race-a'), (b, 'race-b'))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(out.values()), ['APPROVED', 'REJECTED'], out)

    def test_mt5_deal_times_are_converted_from_the_server_clock(self):
        """S-1.4: the MT5 terminal stamps deals on the trade server's clock (VT Markets: UTC+2/+3) and the bridge passes
        them unzoned. The offset is measured from each book reply (server_time vs utc_now), recorded for the
        connection, and used to store deals in UTC; without a reply offset the last measured one is used."""
        from corei_os_mini.trading import posttrade
        c, a, _b, _ins = self.real_account()
        deal = lambda t: {'ticket': t, 'order': '', 'symbol': 'EURUSD', 'side': 'BUY', 'entry': 'IN', 'volume': '0.10', 'price': '1.08',   # noqa: E731
                          'time': '2026-12-04T12:00:00.000', 'comment': '', 'magic': 0}
        posttrade.store_book(a['id'], {'money': {}, 'positions': [], 'orders': [], 'deals': [deal('D-1')],
                                       'server_time': '2026-12-04T14:00:07', 'utc_now': '2026-12-04T12:00:05'})
        posttrade.store_book(a['id'], {'money': {}, 'positions': [], 'orders': [], 'deals': [deal('D-2')]})   # no clock in the reply
        with self.connect() as db:
            at = {r['ticket']: r['at'] for r in db.execute("SELECT ticket, at FROM pt_broker_deals WHERE account_id=%s", (a['id'],)).fetchall()}
            offset = db.execute('SELECT server_time_offset_ms FROM cfg_connection_status WHERE connection_id=%s', (c['id'],)).fetchone()
        self.assertEqual(at['D-1'], datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc), 'server 12:00 at UTC+2 is 10:00 UTC')
        self.assertEqual(at['D-2'], datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc), 'the measured offset is kept for the next read')
        self.assertEqual(offset['server_time_offset_ms'], 120 * 60_000)

    def test_static_ip_is_checked_before_indian_api_orders(self):
        """S-1.5: a LIVE Indian broker API connection carries orders only from the IP registered with the broker: no
        registered IP, or this server's egress IP differs from it, and no order adapter is offered."""
        import os
        from unittest.mock import patch
        from corei_os_mini.trading import brokers
        c, a, _b, _ins = self.real_account('LIVE')
        with self.connect() as db:
            db.execute("UPDATE cfg_connections SET platform='REST_API', settings=settings || '{\"api_base_url\": \"https://api.upstox.com/v2\"}'::jsonb "
                       "WHERE id=%s", (c['id'],))
            db.execute("UPDATE cfg_accounts SET trading_permission='TRADING' WHERE id=%s", (a['id'],))

        def cap():
            with store.transaction('read') as db:
                return brokers.capability(db, a['id'])
        with patch.dict(os.environ, {'COREI_EGRESS_IP': '203.0.113.7'}):
            self.assertTrue(any(r.startswith('STATIC_IP_NOT_RECORDED') for r in cap()['reasons']), cap())
            with self.connect() as db:
                db.execute("UPDATE cfg_connections SET registered_egress_ip='198.51.100.9' WHERE id=%s", (c['id'],))
            out = cap()
            self.assertIsNone(out['adapter'])
            self.assertTrue(any(r.startswith('STATIC_IP_MISMATCH') and '203.0.113.7' in r for r in out['reasons']), out)
            with self.connect() as db:
                db.execute("UPDATE cfg_connections SET registered_egress_ip='203.0.113.7' WHERE id=%s", (c['id'],))
            self.assertFalse(any(r.startswith('STATIC_IP') for r in cap()['reasons']), cap())

    def test_reference_data_is_point_in_time(self):
        """S-3.1: every change to an instrument's contract is kept with the time it took effect, so research reads the
        contract as it was; holidays per market close the market for orders; corporate actions give the factor
        that back-adjusts prices and quantities before the ex-date."""
        from corei_os_mini.trading import reference
        _c, a, _b, ins = self.real_account()
        self.sending()
        before = datetime.now(timezone.utc)
        with self.connect() as db:
            db.execute('UPDATE cfg_instruments SET contract_size=50000 WHERE id=%s', (ins['id'],))
        with store.transaction('read') as db:
            self.assertEqual(Decimal(reference.instrument_as_of(db, ins['id'], before)['contract_size']), Decimal('100000'))
            self.assertEqual(Decimal(reference.instrument_as_of(db, ins['id'], datetime.now(timezone.utc))['contract_size']), Decimal('50000'))
            versions = reference.instrument_versions(db, ins['id'])
        self.assertEqual(len(versions), 2)
        self.assertIsNone(versions[-1]['valid_to'])
        with self.connect() as db:
            db.execute('UPDATE cfg_instruments SET contract_size=100000 WHERE id=%s', (ins['id'],))
        # A holiday closes the market for new orders.
        from zoneinfo import ZoneInfo
        fx_day = NOW.astimezone(ZoneInfo('America/New_York')).date()   # FX runs on New York's calendar day
        self.ok(self.alice.post('/api/trading/reference/holidays', json={'market': 'FX', 'day': fx_day.isoformat(), 'name': 'Desk holiday',
                                                                          'source': 'owner test', 'reason': 'test the calendar'}), 201)
        o = self.place(a, ins, 'hol-1')
        self.assertTrue(any(r.startswith('MARKET_CLOSED') for r in o['reasons']), o['reasons'])
        listed = self.ok(self.alice.get('/api/trading/reference/holidays', params={'market': 'FX'}))['items']
        self.assertEqual(listed[0]['name'], 'Desk holiday')
        # Corporate actions: a 2-for-1 split halves prices before the ex-date.
        self.ok(self.alice.post('/api/trading/reference/corporate-actions', json={'instrument_id': ins['id'], 'kind': 'SPLIT', 'ex_date': '2026-06-01',
                                                                                   'ratio_new': '2', 'ratio_old': '1', 'source': 'exchange circular',
                                                                                   'reason': 'record the split'}), 201)
        with store.transaction('read') as db:
            self.assertEqual(reference.price_factor(db, ins['id'], date(2026, 5, 29)), Decimal('0.5'))
            self.assertEqual(reference.price_factor(db, ins['id'], date(2026, 6, 1)), Decimal(1))
        self.assertIn('FX', {m['code'] for m in self.ok(self.alice.get('/api/trading/reference/markets'))['items']})

    def test_cost_engine_uses_the_schedule_in_force(self):
        """S-3.2: versioned fee schedules per connection, asset class or instrument (the most specific in force on the
        day wins) give every cost line of a fill; holding costs accrue per rollover with the triple day; the risk check
        records the estimate."""
        from corei_os_mini.trading import costs
        c, a, _b, ins = self.real_account()
        self.sending()
        old = self.ok(self.alice.post('/api/trading/reference/fee-schedules', json={
            'name': 'VTM standard 2025', 'connection_id': c['id'], 'valid_from': '2025-01-01', 'valid_to': '2026-06-30', 'currency': 'USD',
            'commission_per_lot': '7', 'exchange_fee_bps': '1', 'swap_long_per_lot': '-6.5', 'swap_short_per_lot': '1.2', 'triple_swap_weekday': 3,
            'reason': 'broker schedule'}), 201)
        self.ok(self.alice.post('/api/trading/reference/fee-schedules', json={
            'name': 'VTM standard 2026H2', 'connection_id': c['id'], 'valid_from': '2026-07-01', 'currency': 'USD', 'commission_per_lot': '5',
            'reason': 'new broker schedule'}), 201)
        with store.transaction('read') as db:
            spring = costs.fill_cost(db, a['id'], ins['id'], 'BUY', Decimal('1'), Decimal('1.08'), date(2026, 3, 2))
            autumn = costs.fill_cost(db, a['id'], ins['id'], 'BUY', Decimal('1'), Decimal('1.08'), date(2026, 9, 1))
        self.assertEqual((spring['schedule_id'], spring['lines']['commission'], spring['lines']['exchange_fee'], spring['total']),
                         (old['id'], Decimal('7.00'), Decimal('10.80'), Decimal('17.80')))
        self.assertEqual(autumn['total'], Decimal('5.00'))
        # An instrument-specific schedule beats the connection's.
        self.ok(self.alice.post('/api/trading/reference/fee-schedules', json={
            'name': 'EURUSD promo', 'instrument_id': ins['id'], 'connection_id': c['id'], 'valid_from': '2026-01-01', 'currency': 'USD',
            'commission_per_lot': '3', 'reason': 'promo'}), 201)
        with store.transaction('read') as db:
            self.assertEqual(costs.fill_cost(db, a['id'], ins['id'], 'BUY', Decimal('1'), Decimal('1.08'), date(2026, 3, 2))['total'], Decimal('3.00'))
            sched = costs.schedule_for(db, a['id'], ins['id'], date(2025, 6, 1))
            # Long 1 lot from Tue 22:00 to Thu 22:00 New York time crosses Tue 17:00? no — Wed 17:00 (triple) and Thu 17:00.
            held = costs.holding_cost(sched, 'BUY', Decimal('1'), datetime(2025, 6, 3, 22, 0, tzinfo=timezone.utc), datetime(2025, 6, 5, 22, 0, tzinfo=timezone.utc))
        self.assertEqual(held, Decimal('-26.00'), 'Wednesday rolls three nights: 3 × −6.5 + Thursday −6.5')
        o = self.place(a, ins, 'cost-1')
        with self.connect() as db:
            inputs = db.execute('SELECT inputs FROM risk_decisions WHERE order_id=%s', (o['id'],)).fetchone()['inputs']
        self.assertEqual(inputs['estimated_costs']['total'], '0.30', '0.10 lot at the 3 per lot promo')

    def test_market_data_freeze_lease_and_gap_scan(self):
        """Phase 2c with the database: a frozen instrument (no healthy source) refuses new risk but not a closing order,
        and every check records which source priced it; one collector holds the lease, a second waits until it expires;
        the nightly gap scan finds open minutes without bars and queues their backfill — closed minutes do not count."""
        from corei_os_mini.md import gaps, lease
        _c, a, _b, ins = self.real_account()
        self.sending()
        plan = self.plan(a, ins, 'EU_GAP')
        with self.connect() as db:
            db.execute("INSERT INTO md_feed_state(instrument_id, active_plan_id, reason, frozen, frozen_since) VALUES (%s,%s,'no healthy price source',true,now())",
                       (ins['id'], plan['id'] if plan else None))
        o = self.place(a, ins, 'frz-1')
        self.assertTrue(any(r.startswith('PRICE_FEED_FROZEN') for r in o['reasons']), o['reasons'])
        with self.connect() as db:
            inputs = db.execute('SELECT inputs FROM risk_decisions WHERE order_id=%s', (o['id'],)).fetchone()['inputs']
            db.execute('UPDATE md_feed_state SET frozen=false WHERE instrument_id=%s', (ins['id'],))
        self.assertTrue(inputs['feed']['frozen'])
        # Lease: the first collector holds it; a second waits; after expiry the second takes over.
        self.assertTrue(lease.acquire('collector-test', 'host-a', 30))
        self.assertTrue(lease.acquire('collector-test', 'host-a', 30), 'the holder renews')
        self.assertFalse(lease.acquire('collector-test', 'host-b', 30), 'standby while host-a renews')
        with self.connect() as db:
            db.execute("UPDATE md_leases SET expires_at = now() - interval '1 second' WHERE name='collector-test'")
        self.assertTrue(lease.acquire('collector-test', 'host-b', 30), 'host-a stopped renewing: host-b takes over')
        self.assertFalse(lease.acquire('collector-test', 'host-a', 30))
        # Gap scan: Wednesday 2026-12-02, FX open all day; bars stored except 10:00–10:19 UTC.
        day = datetime(2026, 12, 2, tzinfo=timezone.utc)
        with self.connect() as db:
            rows = [(a['id'], 'EURUSD', day + timedelta(minutes=m)) for m in range(24 * 60) if not 600 <= m < 620]
            db.cursor().executemany("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close) "
                                    "VALUES (%s,%s,'M1',%s,1.08,1.08,1.08,1.08) ON CONFLICT DO NOTHING", rows)
            db.execute("UPDATE md_collection_plans SET status='ACTIVE' WHERE id=%s", (plan['id'],))
        out = gaps.scan(days=1, now=datetime(2026, 12, 3, 0, 10, tzinfo=timezone.utc))
        with self.connect() as db:
            g = db.execute('SELECT * FROM md_gaps WHERE plan_id=%s AND day=%s', (plan['id'], day.date())).fetchone()
            job = db.execute("SELECT range_from, range_to FROM md_jobs WHERE plan_id=%s AND timeframe='M1'", (plan['id'],)).fetchone()
        self.assertEqual(g['missing'], [[(day + timedelta(minutes=600)).isoformat(), (day + timedelta(minutes=619)).isoformat()]], out)
        self.assertEqual((g['expected_minutes'], g['backfill_queued']), (24 * 60, True))
        self.assertLessEqual(job['range_from'], day + timedelta(minutes=600))
        self.assertIn(day.date().isoformat(), [str(i['day'])[:10] for i in self.ok(self.alice.get('/api/md/gaps'))['items']])

    def test_performance_is_net_of_costs_and_returns_are_time_weighted(self):
        """S-7.2: per strategy and account, gross realised less the broker's commission and fees plus swap is the net;
        slippage is shown in money. The account's return is time-weighted: a deposit is not performance."""
        _c, a, _b, ins = self.real_account()
        self.sending()
        self.place(a, ins, 'perf-1')
        execution.dispatch()
        from corei_os_mini.trading import posttrade
        posttrade.reconcile(a['id'], 'test', broker=True)   # the broker's charges are known once its book is read
        rows = [r for r in self.ok(self.alice.get('/api/trading/performance'))['items'] if r['account_id'] == a['id'] and r['mode'] == 'BROKER']
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(Decimal(r['realised']), Decimal('0'))
        self.assertEqual(Decimal(r['broker_costs']), Decimal('0.70'), 'the broker deal\'s commission, as a cost')
        self.assertEqual(Decimal(r['net']), Decimal('-0.70'))
        self.assertIn('slippage_cost', r)
        # Equity 10000 → 11000 with a 500 deposit in between, then → 11500: TWR = (10500/10000)·(11500/11000) − 1.
        t0 = datetime(2026, 11, 2, tzinfo=timezone.utc)
        with self.connect() as db:
            db.execute('DELETE FROM pf_equity WHERE account_id=%s', (a['id'],))
            for i, eq in enumerate(('10000', '11000', '11500')):
                db.execute("INSERT INTO pf_equity(account_id, book, at, equity, realised, unrealised, currency) VALUES (%s,'ALL',%s,%s,0,0,'USD')",
                           (a['id'], t0 + timedelta(days=i), eq))
        self.ok(self.alice.post('/api/trading/posttrade/cash-movements', json={'account_id': a['id'], 'kind': 'DEPOSIT', 'amount': '500', 'currency': 'USD',
                                                                                'at': (t0 + timedelta(hours=12)).isoformat(), 'reason': 'owner deposit'}), 201)
        ret = self.ok(self.alice.get(f"/api/trading/performance/returns/{a['id']}?days=3650"))
        expected = (Decimal('10500') / Decimal('10000')) * (Decimal('11500') / Decimal('11000')) - 1
        self.assertAlmostEqual(Decimal(ret['twr']), expected, places=8)
        self.assertEqual(Decimal(ret['flows']), Decimal('500'))
        self.assertEqual(len(ret['periods']), 2)

    def test_reconciliation_covers_cash_fees_and_unconfirmed_fills(self):
        """S-7.1 three-way reconciliation: the broker's balance against the anchored balance plus every broker deal
        since (trades, deposits, charges) and recorded cash movements; the broker's commission and fees against the
        fee schedule in force; every COREI fill confirmed by a broker deal. Breaks clear only on evidence."""
        from corei_os_mini.trading import posttrade
        c, a, _b, ins = self.real_account()
        self.sending()

        def run():
            out = posttrade.reconcile(a['id'], 'test', broker=True)
            with self.connect() as db:
                open_ = {(r['kind'], r['key']): r for r in db.execute("SELECT * FROM pt_breaks WHERE account_id=%s AND state='OPEN'", (a['id'],)).fetchall()}
            return out, open_
        out, open_ = run()
        self.assertEqual(out['coverage']['cash'], 'COMPARED', out['coverage'])
        self.assertFalse([k for k in open_ if k[0] == 'CASH_MISMATCH'], 'first read anchors the balance')
        # A deposit appears as a BALANCE deal and in the balance: explained.
        later = (datetime.now(timezone.utc) + timedelta(seconds=1)).strftime('%Y-%m-%dT%H:%M:%S.000')
        self.broker.deals.append({'ticket': 9001, 'order': 0, 'symbol': '', 'side': None, 'kind': 'BALANCE', 'entry': '?', 'volume': '0', 'price': '0',
                                  'commission': '0', 'swap': '0', 'fee': '0', 'profit': '500', 'time': later, 'comment': 'Deposit', 'magic': 0,
                                  'position_id': 0, 'reason': 'CLIENT'})
        self.broker.balance = '10500'
        out, open_ = run()
        self.assertFalse([k for k in open_ if k[0] in ('CASH_MISMATCH', 'EXTERNAL_TRADE')], open_.keys())
        # 100 more at the broker with no deal behind it: a cash break.
        self.broker.balance = '10600'
        out, open_ = run()
        cash = [v for k, v in open_.items() if k[0] == 'CASH_MISMATCH']
        self.assertEqual(len(cash), 1)
        self.assertEqual(Decimal(str(cash[0]['difference'])), Decimal('-100.00'))
        # The tolerance is the owner's setting: within it, no break (and the open one stays until evidence clears it).
        from corei_os_mini.trading_api import SettingsIn
        cur = self.ok(self.alice.get('/api/trading/settings'))
        body = {k: v for k, v in cur.items() if k in SettingsIn.model_fields and v is not None}
        self.ok(self.alice.put('/api/trading/settings', json={**body, 'recon_cash_tolerance': '150', 'reason': 'statement rounding'}))
        out, open_ = run()
        self.assertFalse([k for k in open_ if k[0] == 'CASH_MISMATCH'], 'matched within tolerance: cleared on evidence')
        cur = self.ok(self.alice.get('/api/trading/settings'))
        self.ok(self.alice.put('/api/trading/settings', json={**{k: v for k, v in cur.items() if k in SettingsIn.model_fields and v is not None},
                                                              'recon_cash_tolerance': '0.05', 'reason': 'back to default'}))
        out, open_ = run()
        self.assertTrue([k for k in open_ if k[0] == 'CASH_MISMATCH'])
        # The owner records the broker's correction: explained, the break clears.
        self.ok(self.alice.post('/api/trading/posttrade/cash-movements', json={'account_id': a['id'], 'kind': 'CORRECTION', 'amount': '100',
                                                                                    'currency': 'USD', 'at': later, 'reason': 'broker correction per statement'}), 201)
        out, open_ = run()
        self.assertFalse([k for k in open_ if k[0] == 'CASH_MISMATCH'])
        # Fees: the fill's broker commission (0.70 for 0.10 lot) against the schedule in force.
        o = self.place(a, ins, 'recon-fee')
        execution.dispatch()
        self.ok(self.alice.post('/api/trading/reference/fee-schedules', json={'name': 'VTM 7/lot', 'connection_id': c['id'], 'valid_from': '2026-01-01',
                                                                               'currency': 'USD', 'commission_per_lot': '7', 'reason': 'broker terms'}), 201)
        out, open_ = run()
        self.assertEqual(out['coverage']['fees'], 'COMPARED')
        self.assertFalse([k for k in open_ if k[0] == 'FEE_MISMATCH'], 'matches the schedule')
        self.ok(self.alice.post('/api/trading/reference/fee-schedules', json={'name': 'VTM 10/lot', 'connection_id': c['id'], 'valid_from': '2026-11-01',
                                                                               'currency': 'USD', 'commission_per_lot': '10', 'reason': 'new terms'}), 201)
        out, open_ = run()
        fee = [v for k, v in open_.items() if k[0] == 'FEE_MISMATCH']
        self.assertEqual(len(fee), 1, open_.keys())
        self.assertEqual((Decimal(str(fee[0]['corei_value'])), Decimal(str(fee[0]['broker_value']))), (Decimal('1.00'), Decimal('0.70')))
        # A COREI fill with no broker deal behind it after the confirmation window: unconfirmed.
        with self.connect() as db:
            f = db.execute('SELECT * FROM oms_fills WHERE order_id=%s', (o['id'],)).fetchone()
            db.execute("INSERT INTO oms_fills(id, order_id, account_id, instrument_id, side, quantity, price, currency, mode, at, broker_deal_id) "
                       "VALUES (%s,%s,%s,%s,'BUY',0.1,1.08,'USD','BROKER', now() - interval '30 minutes', 'NEVER-SEEN')",
                       (uuid4(), f['order_id'], a['id'], ins['id']))
        out, open_ = run()
        self.assertTrue([k for k in open_ if k[0] == 'FILL_UNCONFIRMED'], open_.keys())
        self.assertEqual(out['coverage']['fill_confirmation'], 'COMPARED')

    def test_exchange_order_rate_counts_every_process(self):
        """S-5.7: places, amends and cancels per exchange in any rolling second are capped (Indian broker APIs: 10 by
        default, a connection setting overrides). Sends recorded by another process count; another exchange does not."""
        from corei_os_mini.trading import brokers
        c, a, _b, _ins = self.real_account()
        self.assertEqual(brokers.exchange_limit({'adapter': 'UPSTOX', 'exchange_orders_per_second': None}), Decimal(10))
        self.assertIsNone(brokers.exchange_limit({'adapter': 'MT5_BRIDGE', 'exchange_orders_per_second': None}))
        self.assertEqual(brokers.exchange_limit({'adapter': 'MT5_BRIDGE', 'exchange_orders_per_second': Decimal('3')}), Decimal(3))
        self.assertEqual(brokers.exchange_of({'broker_symbol': 'NSE_FO|35003'}), 'NSE')
        self.assertEqual(brokers.exchange_of({'broker_symbol': 'BSE_EQ|INE002A01018'}), 'BSE')
        self.assertIsNone(brokers.exchange_of({'broker_symbol': 'EURUSD'}))
        with self.connect() as db:
            db.execute('UPDATE cfg_connections SET exchange_orders_per_second=3, max_orders_per_second=100 WHERE id=%s', (c['id'],))
            # Two sends by another process in this second.
            db.execute("INSERT INTO tr_exchange_sends(connection_id, exchange, action) VALUES (%s,'NSE','PLACE'),(%s,'NSE','CANCEL')", (c['id'], c['id']))
        brokers.throttle(a['id'], exchange='NSE', action='MODIFY')   # third in the second: fits
        with self.assertRaises(brokers.Throttled) as hit:
            brokers.throttle(a['id'], exchange='NSE', action='PLACE')
        self.assertIn('NSE', str(hit.exception))
        brokers.throttle(a['id'], exchange='BSE', action='PLACE')   # another exchange has its own count
        brokers.throttle(a['id'], exchange='NSE', action='CANCEL', wait_up_to=2.0)   # waits for the window to move on
        with self.connect() as db:
            acts = [r['action'] for r in db.execute("SELECT action FROM tr_exchange_sends WHERE exchange='NSE' ORDER BY at").fetchall()]
        self.assertEqual(acts, ['PLACE', 'CANCEL', 'MODIFY', 'CANCEL'])

    def test_upstox_unknown_outcome_drills(self):
        """S-6.2, the Upstox adapter (the MT5 bridge's drills are in test_real_orders_on_demo_every_path):
        1 sent, no answer → UNKNOWN, alert, never sent again; the look-up by tag finds it filled → FILLED.
        2 sent, no answer, Upstox never got it → stays UNKNOWN (alerted) until an operator resolves it NOT_FILLED.
        3 the process stopped after SUBMITTED was recorded → the sync looks it up and finds it working → ACKNOWLEDGED."""
        from unittest.mock import patch
        _c, a, _b, ins = self.real_account()
        self.sending()

        class FakeUpstox:
            sent: list = []
            book: dict = {}       # tag → history rows; trades by order id
            trades_by: dict = {}

            def __init__(self, *_a, **_k):
                pass

            def place(self, order, key, product):
                FakeUpstox.sent.append(order['broker_tag'])
                raise brokers_mod.Lost('UPSTOX_ORDER_ID_UNCERTAIN: gateway timeout after send')

            def history(self, tag=None, order_id=None):
                return FakeUpstox.book.get(tag or order_id, [])

            def trades(self, order_id):
                return FakeUpstox.trades_by.get(order_id, [])

        from corei_os_mini.trading import brokers as brokers_mod
        with patch.object(execution, 'gate', return_value=('UPSTOX', [])), patch.object(brokers_mod, 'Upstox', FakeUpstox):
            # Drill 1: lost after send, filled at Upstox.
            o1 = self.place(a, ins, 'up-drill-1')
            execution.dispatch()
            d1 = self.order(o1['id'])
            self.assertEqual(d1['state'], 'UNKNOWN')
            execution.dispatch()
            self.assertEqual(FakeUpstox.sent.count(d1['broker_tag']), 1, 'never sent again')
            FakeUpstox.book[d1['broker_tag']] = [{'order_id': 'U-1', 'status': 'complete', 'order_type': 'MARKET'}]
            FakeUpstox.trades_by['U-1'] = [{'trade_id': 'T-1', 'transaction_type': 'BUY', 'quantity': '0.10', 'average_price': '1.08005',
                                            'exchange_timestamp': NOW.isoformat()}]
            found = self.ok(self.alice.post(f"/api/trading/orders/{o1['id']}/check-broker"))
            self.assertEqual((found['state'], found['broker_order_id']), ('FILLED', 'U-1'))
            # Drill 2: lost after send, never reached Upstox: stays UNKNOWN, resolved by an operator.
            o2 = self.place(a, ins, 'up-drill-2')
            execution.dispatch()
            for _ in range(3):
                self.ok(self.alice.post(f"/api/trading/orders/{o2['id']}/check-broker"))
            self.assertEqual(self.order(o2['id'])['state'], 'UNKNOWN', 'not found is not proof of not filled')
            res = self.ok(self.alice.post(f"/api/trading/orders/{o2['id']}/resolve", json={'outcome': 'NOT_FILLED', 'reason': 'Upstox order book has no such tag', 'evidence': 'BROKER_TERMINAL', 'observed': 'broker terminal checked by the operator'}))
            self.assertNotIn(res['state'], ('UNKNOWN', 'FILLED'))
            # Drill 3: the process stopped after recording SUBMITTED; on restart the sync finds it working.
            o3 = self.place(a, ins, 'up-drill-3', order_type='LIMIT', limit_price=Decimal('1.07000'))
            with self.connect() as db:
                db.execute("UPDATE oms_orders SET state='SUBMITTED', adapter='UPSTOX', submitted_at=%s WHERE id=%s",
                           (datetime.now(timezone.utc) - timedelta(minutes=5), o3['id']))
                tag = db.execute('SELECT broker_tag FROM oms_orders WHERE id=%s', (o3['id'],)).fetchone()['broker_tag']
            FakeUpstox.book[tag] = [{'order_id': 'U-3', 'status': 'open', 'order_type': 'LIMIT', 'price': '1.07'}]
            execution.sync()
            d3 = self.order(o3['id'])
            self.assertEqual((d3['state'], d3['broker_order_id']), ('ACKNOWLEDGED', 'U-3'))
            self.assertNotIn(tag, FakeUpstox.sent, 'found, not sent')
        with self.connect() as db:
            alerts = [r['title'] for r in db.execute("SELECT title FROM cfg_alert_outbox WHERE title LIKE 'Order outcome%%'").fetchall()]
        self.assertGreaterEqual(len(alerts), 2)

    def test_upstox_portfolio_stream_rings_the_look_up(self):
        """1.21.0 (Phase 5b): an Upstox order update looks the order up at once (the same look-up as the 15 s sync, so
        fills apply once each and nothing else writes order state); a match is by Upstox order ID or COREI's tag and
        only on that account; an update for an order COREI did not send, or a position change, asks for a
        reconciliation (at most once a minute per account); anything unreadable is ignored."""
        from corei_os_mini.trading import upstox_portfolio as up
        _c, a, b, ins = self.real_account()
        up._last_recon.clear()
        self.sending()

        class FakeUpstox:
            book: dict = {}
            trades_by: dict = {}

            def __init__(self, *_a, **_k):
                pass

            def place(self, order, key, product):
                return {'order_id': 'U-9'}

            def history(self, tag=None, order_id=None):
                return FakeUpstox.book.get(order_id or tag, [])

            def trades(self, order_id):
                return FakeUpstox.trades_by.get(order_id, [])

        recon: list = []
        with patch.object(execution, 'gate', return_value=('UPSTOX', [])), patch.object(brokers, 'Upstox', FakeUpstox), \
                patch.object(posttrade, 'reconcile', side_effect=lambda account_id, actor='reconcile', broker=None: recon.append((str(account_id), actor)) or {}):
            o = self.place(a, ins, 'pf-1', order_type='LIMIT', limit_price=Decimal('1.07000'))
            execution.dispatch()
            self.assertEqual((self.order(o['id'])['state'], self.order(o['id'])['broker_order_id']), ('ACKNOWLEDGED', 'U-9'))
            FakeUpstox.book['U-9'] = [{'order_id': 'U-9', 'status': 'complete', 'order_type': 'LIMIT', 'price': '1.07'}]
            FakeUpstox.trades_by['U-9'] = [{'trade_id': 'T-9', 'transaction_type': 'BUY', 'quantity': '0.10', 'average_price': '1.07',
                                            'exchange_timestamp': NOW.isoformat()}]
            update = json.dumps({'update_type': 'order', 'order_id': 'U-9', 'status': 'complete', 'tag': 'whatever', 'filled_quantity': 10})
            self.assertEqual(up.handle(b['id'], update)['orders'], [], 'another account never matches')
            out = up.handle(a['id'], update)
            self.assertEqual((out['type'], out['orders'], out['reconcile']), ('order', [o['id']], False))
            self.assertEqual(self.order(o['id'])['state'], 'FILLED')
            up.handle(a['id'], update)                                   # the same update again
            with self.connect() as db:
                fills = db.execute('SELECT count(*) AS n FROM oms_fills WHERE order_id=%s', (o['id'],)).fetchone()['n']
            self.assertEqual(fills, 1, 'a repeated update applies nothing twice')
            # Matched by COREI's tag while the Upstox order ID is not on record yet (an unanswered send).
            o2 = self.place(a, ins, 'pf-2', order_type='LIMIT', limit_price=Decimal('1.06000'))
            with self.connect() as db:
                db.execute("UPDATE oms_orders SET state='UNKNOWN', adapter='UPSTOX', submitted_at=%s WHERE id=%s", (NOW, o2['id']))
                tag = db.execute('SELECT broker_tag FROM oms_orders WHERE id=%s', (o2['id'],)).fetchone()['broker_tag']
            FakeUpstox.book[tag] = [{'order_id': 'U-10', 'status': 'open', 'order_type': 'LIMIT', 'price': '1.06'}]
            self.assertEqual(up.handle(a['id'], json.dumps({'update_type': 'order', 'order_id': 'U-10', 'tag': tag, 'status': 'open'}))['orders'], [o2['id']])
            self.assertEqual((self.order(o2['id'])['state'], self.order(o2['id'])['broker_order_id']), ('ACKNOWLEDGED', 'U-10'))
            # Not COREI's order, then a position change: one reconciliation within the minute.
            self.assertTrue(up.handle(a['id'], json.dumps({'update_type': 'order', 'order_id': 'MANUAL-1', 'status': 'complete'}))['reconcile'])
            self.assertTrue(up.handle(a['id'], json.dumps({'update_type': 'position', 'instrument_token': 'NSE_EQ|X'}))['reconcile'])
            self.assertEqual(recon, [(str(b['id']), 'portfolio-stream'), (str(a['id']), 'portfolio-stream')],
                             'B: not its order; A: once for the manual order and the position change (at most once a minute)')
            self.assertIsNone(up.handle(a['id'], b'\x00not json'))
            self.assertIsNone(up.handle(a['id'], json.dumps(['a', 'list'])))

    def test_upstox_portfolio_stream_accounts_and_connection(self):
        """Which accounts stream (an Upstox server, today's login, not switched off) and one stream end to end against
        a local WebSocket: text updates reach the handler; status shows the stream."""
        import base64
        import hashlib
        import socket
        import struct
        import threading
        from corei_os_mini.trading import upstox_portfolio as up
        c, a, _b, _ins = self.real_account()
        with self.connect() as db:
            self.assertEqual(up.eligible(db), [])
            db.execute("UPDATE cfg_connections SET settings = settings || '{\"api_base_url\": \"https://api.upstox.com\"}'::jsonb WHERE id=%s", (c['id'],))
            self.assertEqual(up.eligible(db), [], 'no login today')
            db.execute("INSERT INTO cfg_session_tokens(account_id, ciphertext, expires_at, obtained_by) VALUES (%s, '\\x00', now() + interval '1 hour', 'alice')", (a['id'],))
            self.assertEqual([str(x) for x in up.eligible(db)], [str(a['id'])])
            db.execute("UPDATE cfg_connections SET settings = settings || '{\"order_updates_stream\": \"OFF\"}'::jsonb WHERE id=%s", (c['id'],))
            self.assertEqual(up.eligible(db), [], 'switched off on the server')

        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        seen_path = []

        def serve():
            conn, _ = srv.accept()
            head = b''
            while b'\r\n\r\n' not in head:
                head += conn.recv(4096)
            lines = head.decode().split('\r\n')
            seen_path.append(lines[0].split()[1])
            key = next(x.split(': ', 1)[1] for x in lines if x.lower().startswith('sec-websocket-key'))
            acc = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
            conn.sendall(f'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n'.encode())
            for msg in (b'{"update_type":"order","order_id":"U-77","status":"open"}', b'{"update_type":"position"}'):
                conn.sendall(bytes([0x81, len(msg)]) + msg)
            conn.sendall(bytes([0x88, 2]) + struct.pack('!H', 1000))
            conn.close()
        threading.Thread(target=serve, daemon=True).start()
        got: list = []
        with patch.object(up, '_authorize', return_value=(f'ws://127.0.0.1:{port}/portfolio?code=x', {})), \
                patch.object(up, 'handle', side_effect=lambda account_id, raw, actor='portfolio-stream': got.append(json.loads(raw)['update_type']) or {}):
            stream = up.Stream(a['id'], 'TEST')
            stream.run_once()
        self.assertEqual(got, ['order', 'position'])
        self.assertEqual(seen_path, ['/portfolio?code=x'])
        snap = up.status()
        self.assertEqual(snap['TEST']['updates'], 2)
        self.assertIsNotNone(snap['TEST']['last_message_at'])
        with self.connect() as db:
            self.assertEqual(execution.status(db)['order_update_streams']['TEST']['updates'], 2, 'shown on Execution › Connections')

    def test_operate_path_from_set_up_to_a_reconciled_trade(self):
        """UX-04 (1.23.0): one ordered path per track — choose the mode, the eight set-up gates, then deploy, running,
        first order, first fill, reconciled — each computed from real data (never ticked by hand), each with where to
        fix it; "next" is the first step not done, for the top bar."""
        url = '/api/trading/operate'
        first = self.ok(self.alice.get(url, params={'track': 'PAPER'}))
        keys = [st['key'] for st in first['steps']]
        self.assertEqual(keys[0], 'MODE')
        self.assertEqual(keys[-7:], ['DEPLOYED', 'RUNNING', 'FIRST_ORDER', 'FIRST_FILL', 'STRATEGY_ORDER', 'RECONCILED', 'E2E_CHECK'])
        self.assertTrue(all(st['state'] in ('DONE', 'OPEN', 'OVERRIDDEN') for st in first['steps']))
        self.assertEqual(first['overridden'], 0)
        self.assertIn('MARKET_DATA', keys, 'the set-up gates are part of the path, not repeated logic')
        self.assertEqual((first['track'], first['next']['key']), ('PAPER', 'MODE'))
        self.assertTrue(all(st['goto']['view'] and st['goto']['section'] for st in first['steps']), 'every step says where to act')
        self.ok(self.alice.put('/api/config/platform-mode', json={'mode': 'DEVELOPMENT', 'allow_live_in_development': False, 'confirm': '',
                                                                 'reason': 'operate path test', 'version': 0}))
        _c, a, _b, ins = self.real_account()
        with self.connect() as db:
            mapping = db.execute('SELECT id FROM cfg_symbol_mappings LIMIT 1').fetchone()
        strat = self.ok(self.alice.post('/api/config/strategies', json={'code': 'EMA_OP', 'name': 'EMA operate path'}), 201)
        ver = self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions",
                                      json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 5}}), 201)
        self.ok(self.bob.post(f"/api/config/strategy-versions/{ver['id']}/approve", json={'version': ver['version']}))
        dep = self.ok(self.alice.post('/api/config/deployments', json={'strategy_id': strat['id'], 'strategy_version_id': ver['id'], 'instrument_id': ins['id'],
                                                                       'account_id': a['id'], 'data_mapping_id': str(mapping['id'])}), 201)
        self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/activate", json={'version': dep['version'], 'reason': 'paper test run'}))
        self.place(a, ins, 'op-1', mode='PAPER')
        st = {x['key']: x for x in self.ok(self.alice.get(url, params={'track': 'PAPER'}))['steps']}
        self.assertTrue(st['MODE']['done'])
        self.assertTrue(st['DEPLOYED']['done'], st['DEPLOYED'])
        self.assertTrue(st['FIRST_ORDER']['done'])
        self.assertTrue(st['FIRST_FILL']['done'])
        self.assertTrue(st['RECONCILED']['done'], st['RECONCILED'])   # 1.25.0: the paper position equals the sum of its fills
        self.assertIn('match the sum of their fills', st['RECONCILED']['detail'])
        self.assertFalse(st['STRATEGY_ORDER']['done'], 'a hand-made ticket proves the route, not the strategy (G-05)')
        self.assertIn('do not count', st['STRATEGY_ORDER']['detail'])
        self.assertFalse(st['RUNNING']['done'], 'the runtime has not evaluated it yet')
        with self.connect() as db:   # a lost fill: the paper book no longer matches → RECONCILED reopens
            db.execute("UPDATE pf_positions SET quantity = quantity + 1 WHERE mode='PAPER'")
        broken = {x['key']: x for x in self.ok(self.alice.get(url, params={'track': 'PAPER'}))['steps']}['RECONCILED']
        self.assertFalse(broken['done'])
        self.assertTrue(broken['breaks'])
        with self.connect() as db:
            db.execute("UPDATE pf_positions SET quantity = quantity - 1 WHERE mode='PAPER'")
            db.execute("UPDATE oms_orders SET source='RUNTIME' WHERE mode='PAPER'")   # as if the runtime had created it
        self.assertTrue({x['key']: x for x in self.ok(self.alice.get(url, params={'track': 'PAPER'}))['steps']}['STRATEGY_ORDER']['done'])
        # P-A (1.26.0): one readiness engine lists every source in one vocabulary and agrees with each of them.
        r = self.ok(self.alice.get('/api/trading/readiness', params={'track': 'PAPER'}))
        sources = {i['source'] for i in r['items']}
        self.assertTrue({'SETUP_GATES', 'OPERATE_PATH', 'DEPLOYMENTS'} <= sources, sources)
        path = {x['key']: x for x in self.ok(self.alice.get(url, params={'track': 'PAPER'}))['steps']}
        for i in r['items']:
            if i['source'] == 'OPERATE_PATH':
                self.assertEqual(i['state'], path[i['code']]['state'], i['code'])
        self.assertEqual(r['ready'], not any(i['state'] in ('OPEN', 'BLOCKED') for i in r['items']))
        self.assertFalse(r['ready'], 'RUNNING is still open')
        self.assertTrue(all(i['goto'] for i in r['items']), 'every item says where to act')
        live = self.ok(self.alice.get('/api/trading/readiness', params={'track': 'LIVE'}))
        self.assertEqual(live['track'], 'LIVE')
        with self.connect() as db:
            dep = db.execute("SELECT id FROM cfg_deployments WHERE status='ACTIVE' LIMIT 1").fetchone()['id']
            db.execute("INSERT INTO tr_runtime_state(deployment_id, timeframe, last_run_at) VALUES (%s,'M5',now()) "
                       "ON CONFLICT (deployment_id) DO UPDATE SET last_run_at=now()", (dep,))
        self.assertTrue({x['key']: x for x in self.ok(self.alice.get(url, params={'track': 'PAPER'}))['steps']}['RUNNING']['done'])
        demo = {x['key']: x for x in self.ok(self.alice.get(url, params={'track': 'DEMO'}))['steps']}
        self.assertFalse(demo['FIRST_ORDER']['done'], 'paper orders are not DEMO evidence')
        self.assertIn('ORDER_SENDING', demo)
        self.assertEqual(self.ok(self.alice.get(url))['track'], self.ok(self.alice.get('/api/trading/setup/landing'))['target_track'],
                         'without a track: the firm\'s target track')
        self.ok(self.alice.get(url, params={'track': 'NOPE'}), 422)

    def test_end_to_end_check_through_the_strategy_path(self):
        """1.24.0: one checked run of the whole flow on a deployment — fresh price, a BUY signal through the same
        decision, risk and execution as the runtime, the fill, the position, a FLAT signal, flat again, reconciled —
        each step timed and recorded; a pass is recorded as evidence; a deployment already holding a position, a stale
        price, or a broker run without the typed environment is refused before anything is sent."""
        from corei_os_mini.trading import e2e
        _c, a, _b, ins = self.real_account()
        with self.connect() as db:
            mapping = db.execute('SELECT id FROM cfg_symbol_mappings LIMIT 1').fetchone()
        strat = self.ok(self.alice.post('/api/config/strategies', json={'code': 'EMA_E2E', 'name': 'EMA end to end'}), 201)
        ver = self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions",
                                      json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 5}}), 201)
        self.ok(self.bob.post(f"/api/config/strategy-versions/{ver['id']}/approve", json={'version': ver['version']}))
        dep = self.ok(self.alice.post('/api/config/deployments', json={'strategy_id': strat['id'], 'strategy_version_id': ver['id'], 'instrument_id': ins['id'],
                                                                       'account_id': a['id'], 'data_mapping_id': str(mapping['id'])}), 201)
        dep = self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/activate", json={'version': dep['version'], 'reason': 'paper test run'}))
        url = '/api/trading/e2e-checks'
        from corei_os_mini.md import markets
        from corei_os_mini.trading import reference
        with patch.object(e2e, 'BACKGROUND', False), patch.object(reference, 'is_open', return_value=False):
            closed = self.ok(self.alice.post(url, json={'deployment_id': dep['id']}), 201)
        self.assertEqual((closed['outcome'], closed['steps'][0]['key']), ('FAILED', 'PRICE'))
        self.assertIn('is closed now', closed['steps'][0]['detail'])
        open_market = [patch.object(reference, 'is_open', return_value=True), patch.object(markets, 'is_open', return_value=True)]
        for p_ in open_market:
            p_.start()
        self.addCleanup(lambda: [p_.stop() for p_ in open_market])
        with self.connect() as db:
            db.execute("UPDATE md_latest SET received_at = now() - interval '1 hour', source_time = now() - interval '1 hour'")
        with patch.object(e2e, 'BACKGROUND', False):
            stale = self.ok(self.alice.post(url, json={'deployment_id': dep['id']}), 201)
            self.assertEqual(stale['outcome'], 'FAILED')
            self.assertEqual([s['key'] for s in stale['steps']], ['PRICE'])
            self.assertIn('old', stale['steps'][0]['detail'])
            with self.connect() as db:
                db.execute('UPDATE md_latest SET received_at = now(), source_time = now()')
            run = self.ok(self.alice.post(url, json={'deployment_id': dep['id']}), 201)
        self.assertEqual(run['outcome'], 'PASSED', run['steps'])
        self.assertEqual([s['key'] for s in run['steps']], ['PRICE', 'OPEN_SIGNAL', 'OPEN_FILL', 'POSITION', 'CLOSE_SIGNAL', 'CLOSE_FILL', 'FLAT', 'LINEAGE', 'RECONCILED'])
        self.assertIn('all linked', run['steps'][7]['detail'])   # 1.26.0 (CR-19): the trail is read back from the database
        self.assertIn('paper book', run['steps'][8]['detail'])
        # 1.26.0 (CR-19): risk refusal — a kill switch the check engages and releases; the signal is refused, 0 orders.
        with patch.object(e2e, 'BACKGROUND', False):
            refusal = self.ok(self.alice.post(url, json={'deployment_id': dep['id'], 'scenario': 'RISK_REFUSAL'}), 201)
        self.assertEqual(refusal['outcome'], 'PASSED', refusal['steps'])
        self.assertEqual([s['key'] for s in refusal['steps']], ['PRICE', 'KILL_SWITCH', 'REFUSED', 'RELEASED'])
        self.assertIn('0 orders sent', refusal['steps'][2]['detail'])
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM risk_kill_switches WHERE engaged AND scope='DEPLOYMENT'").fetchone()['n'], 0)
            self.assertEqual(db.execute('SELECT gap_ids FROM gov_evidence WHERE artifact LIKE %s', (f"%{refusal['id']}%",)).fetchone()['gap_ids'],
                             ['E2E-RISK-REFUSAL'])
        self.assertTrue(all(s['ok'] and s['ms'] is not None for s in run['steps']))
        self.assertEqual(run['track'], 'PAPER')
        with self.connect() as db:
            orders = db.execute('SELECT side, state, source FROM oms_orders WHERE deployment_id=%s ORDER BY created_at', (dep['id'],)).fetchall()
            ev = db.execute("SELECT kind, environment, gap_ids, artifact FROM gov_evidence WHERE artifact LIKE %s", (f"%{run['id']}%",)).fetchone()
            signals = db.execute("SELECT count(*) AS n FROM tr_signals WHERE deployment_id=%s AND source='MANUAL'", (dep['id'],)).fetchone()['n']
        self.assertEqual([(o['side'], o['state']) for o in orders], [('BUY', 'FILLED'), ('SELL', 'FILLED'), ('BUY', 'REJECTED')],
                         'the refusal scenario leaves one REJECTED order record (never sent)')
        self.assertEqual(signals, 3, 'through the signal path, not a bare order')
        self.assertEqual((ev['kind'], ev['environment'], ev['gap_ids']), ('TEST', 'PAPER', ['E2E-FLOW']))
        listed = self.ok(self.alice.get(url))['items']
        self.assertEqual([r['outcome'] for r in listed[:4]], ['PASSED', 'PASSED', 'FAILED', 'FAILED'])
        # 1.27.0 (CR-19): drills on Paper — partial fill, a lost outcome (never re-sent) and a restart (state read back).
        expected = {'PARTIAL_FILL': ['PRICE', 'ORDER', 'PARTIAL', 'REST_CANCELLED', 'CLOSE_SIGNAL', 'CLOSE_FILL', 'RECONCILED'],
                    'UNKNOWN_OUTCOME': ['PRICE', 'ORDER', 'LOST_ANSWER', 'NOT_RESENT', 'BLIND_CANCEL_REFUSED', 'RESOLVED'],
                    'RESTART': ['PRICE', 'ORDER', 'READ_BACK', 'REPLAY_REFUSED', 'TIDIED']}
        for scenario, keys in expected.items():
            with patch.object(e2e, 'BACKGROUND', False):
                drill = self.ok(self.alice.post(url, json={'deployment_id': dep['id'], 'scenario': scenario}), 201)
            self.assertEqual((drill['outcome'], [s['key'] for s in drill['steps']]), ('PASSED', keys), drill['steps'])
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT gap_ids FROM gov_evidence WHERE artifact LIKE %s', (f"%{drill['id']}%",)).fetchone()['gap_ids'],
                                 [e2e.GAPS[scenario]])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT COALESCE(sum(quantity),0) AS q FROM pf_positions WHERE deployment_id=%s',
                                                        (dep['id'],)).fetchone()['q'], 0, 'every drill leaves the deployment flat')
            self.assertEqual(db.execute("SELECT count(*) AS n FROM oms_orders WHERE deployment_id=%s AND state IN ('ACKNOWLEDGED','UNKNOWN','PARTIALLY_FILLED')",
                                        (dep['id'],)).fetchone()['n'], 0, 'and no order left working')
        st = {x['key']: x for x in self.ok(self.alice.get('/api/trading/operate', params={'track': 'PAPER'}))['steps']}
        self.assertTrue(st['E2E_CHECK']['done'], 'the operate path ends with a passed end-to-end check')
        # A deployment that already holds a position is refused (the check never trades over someone's position).
        self.place(a, ins, 'e2e-held', mode='PAPER')
        with self.connect() as db:
            db.execute("UPDATE pf_positions SET quantity=1 WHERE deployment_id=%s", (dep['id'],))
        with patch.object(e2e, 'BACKGROUND', False):
            held = self.ok(self.alice.post(url, json={'deployment_id': dep['id']}), 201)
        self.assertEqual((held['outcome'], held['steps'][-1]['key']), ('FAILED', 'START'))
        self.assertIn('already holds', held['steps'][-1]['detail'])
        # Broker deployments: the environment must be typed; LIVE is never run by this check.
        with self.connect() as db:
            db.execute("UPDATE cfg_deployments SET mode='BROKER' WHERE id=%s", (dep['id'],))
        refused = self.ok(self.alice.post(url, json={'deployment_id': dep['id']}), 422)
        self.assertIn('Type DEMO', refused['detail'])
        self.ok(self.alice.post(url, json={'deployment_id': dep['id'], 'confirm': 'PAPER'}), 422)

    def test_drawdown_counts_from_the_last_capital_change(self):
        """1.24.1 (found on the live site, 7 Dec): METAQUOTES_DEMO's paper book had 100,000 starting capital (equity
        ~100,006 recorded); the capital was set to 1,000; the old equity history stayed the peak, so drawdown read
        98.99% and the loss limit killed 7 deployments. The peak now counts only from the last capital change."""
        from corei_os_mini.trading import portfolio
        _c, a, _b, _ins = self.real_account()
        portfolio.set_capital('alice', a['id'], Decimal('100000'), 'first capital')
        with self.connect() as db:
            db.execute("INSERT INTO pf_equity(account_id, book, at, equity, realised, unrealised, currency) VALUES "
                       "(%s,'PAPER',now() - interval '3 days',100006.36,6.98,-0.62,'USD'), (%s,'ALL',now() - interval '3 days',100006.36,6.98,-0.62,'USD')",
                       (a['id'], a['id']))
        portfolio.set_capital('alice', a['id'], Decimal('1000'), 'smaller paper book')
        with self.connect() as db:
            paper = portfolio.equity(db, a['id'], 'PAPER')
            whole = portfolio.equity(db, a['id'])
        self.assertEqual(paper['peak'], Decimal('1000'))
        self.assertEqual((paper['drawdown_pct'], whole['drawdown_pct']), (Decimal('0.00'), Decimal('0.00')))
        with self.connect() as db:                         # a real fall after the change still counts
            db.execute("INSERT INTO pf_equity(account_id, book, at, equity, realised, unrealised, currency) VALUES "
                       "(%s,'PAPER',now() + interval '1 minute',1200,200,0,'USD')", (a['id'],))
            self.assertEqual(portfolio.equity(db, a['id'], 'PAPER')['drawdown_pct'], Decimal('16.67'))

    def test_scan_by_version(self):
        """CR-17 (1.26.0): a scan reads the latest approved version (default), the newest draft (LATEST) or a pinned version."""
        from types import SimpleNamespace
        from fastapi import HTTPException
        from corei_os_mini.strategy_studio import resolve_scan_scope
        strat = self.ok(self.alice.post('/api/config/strategies', json={'code': 'EMA_VER', 'name': 'EMA versions'}), 201)
        mk = lambda fast: self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions",   # noqa: E731
                                                  json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': fast, 'slow': 9}}), 201)
        v1 = mk(3)
        self.ok(self.bob.post(f"/api/config/strategy-versions/{v1['id']}/approve", json={'version': v1['version']}))
        v2 = mk(4)
        p = lambda **kw: SimpleNamespace(pairs=None, instrument_symbol=None, instrument_symbols=None, strategy_code='EMA_VER',   # noqa: E731
                                         strategy_codes=None, version_mode=kw.get('mode', 'APPROVED'), strategy_version_ids=kw.get('pin'))
        with self.connect() as db:
            pick = lambda **kw: [str(x['strategy_version_id']) for x in resolve_scan_scope(db, p(**kw))[1]]   # noqa: E731
            self.assertEqual(pick(), [v1['id']], 'default: the latest approved')
            self.assertEqual(pick(mode='LATEST'), [v2['id']], 'LATEST: the newest, a draft too')
            self.assertEqual(pick(mode='LATEST', pin=[v1['id']]), [v1['id']], 'a pinned version wins')
            with self.assertRaises(HTTPException):
                pick(pin=['00000000-0000-0000-0000-000000000001'])

    def test_exact_prices_from_stored_doubles(self):
        """CR-12 (1.26.0): the exact views give the decimal the source meant (15 significant digits: binary noise removed), the
        same as the order path for every real price."""
        from decimal import Decimal
        from corei_os_mini.trading.common import D
        with self.connect() as db:
            for raw in (1.08345, 0.1, 0.3, 24567.85, 157.123, 0.000123):
                got = db.execute('SELECT md_exact(%s::float8) AS v', (raw,)).fetchone()['v']
                self.assertEqual(got, D(raw), raw)
            self.assertEqual(db.execute('SELECT md_exact(0.1::float8 + 0.2::float8) AS v').fetchone()['v'], Decimal('0.3'),
                             'binary noise (0.30000000000000004) is removed: 15 significant digits')
            db.execute("INSERT INTO md_latest(account_id, broker_symbol, bid, ask, last, received_at, seq) VALUES (gen_random_uuid(), 'XEX', 1.08345, 1.08352, NULL, now(), 1)")
            r = db.execute("SELECT bid, ask, spread FROM md_latest_exact WHERE broker_symbol='XEX'").fetchone()
        self.assertEqual((r['bid'], r['ask'], r['spread']), (Decimal('1.08345'), Decimal('1.08352'), Decimal('0.00007')))

    def test_capital_changes_are_dated_events(self):
        """1.26.0 (CR-10): a reset restarts the book; a deposit or withdrawal moves capital and the drawdown peak together
        (never read as profit, loss or drawdown); every change is an insert-only event with its reason."""
        from corei_os_mini.trading import portfolio
        _c, a, _b, _ins = self.real_account()
        portfolio.set_capital('alice', a['id'], Decimal('10000'), 'start the paper book')
        with self.connect() as db:
            db.execute("INSERT INTO pf_equity(account_id, book, at, equity, realised, unrealised, currency) VALUES "
                       "(%s,'PAPER',now(),11000,1000,0,'USD')", (a['id'],))   # after the initial event, before the deposit
        with self.connect() as db:
            before = portfolio.equity(db, a['id'], 'PAPER')
        portfolio.set_capital('alice', a['id'], Decimal('5000'), 'more money into the book', 'DEPOSIT')
        with self.connect() as db:
            after = portfolio.equity(db, a['id'], 'PAPER')
            events = portfolio.capital_events(db, a['id'])
        self.assertEqual(after['starting_capital'], Decimal('15000'))
        self.assertEqual(after['peak'] - after['equity'], before['peak'] - before['equity'],
                         'a deposit is neither a gain nor a drawdown: the fall from the peak, in money, is unchanged')
        self.assertEqual(after['peak'], Decimal('16000'))
        self.assertEqual([e['kind'] for e in events][:2], ['DEPOSIT', 'INITIAL'])
        self.assertEqual(Decimal(events[0]['capital_after']), Decimal('15000'))
        with self.assertRaises(Exception) as too_much:
            portfolio.set_capital('alice', a['id'], Decimal('15000'), 'take everything out', 'WITHDRAWAL')
        self.assertIn('above zero', str(getattr(too_much.exception, 'detail', too_much.exception)))
        portfolio.set_capital('alice', a['id'], Decimal('2000'), 'money taken out', 'WITHDRAWAL')
        with self.connect() as db:
            self.assertEqual(portfolio.equity(db, a['id'], 'PAPER')['starting_capital'], Decimal('13000'))
            with self.assertRaises(Exception):   # insert-only
                db.execute("UPDATE pf_capital_events SET amount=1 WHERE account_id=%s", (a['id'],))
        listed = self.ok(self.alice.get(f"/api/trading/portfolio/accounts/{a['id']}/capital-events"))
        self.assertEqual([e['kind'] for e in listed], ['WITHDRAWAL', 'DEPOSIT', 'INITIAL'])

    def test_collector_feed_reaches_the_screens(self):
        """1.24.1 (found on the live site, 7 Dec): the collector knew its feed (UPSTOX_V3_STREAM / UPSTOX_REST_POLL)
        but the saved status had no column for it, so Market data › Details never showed it."""
        from corei_os_mini.md import store as md_store
        _c, a, _b, _ins = self.real_account()
        md_store.write({'status': {str(a['id']): {'state': 'CONNECTED', 'host': 'api.upstox.com', 'port': 443, 'pid': 1, 'subscribed': 7,
                                                   'ticks_total': 7, 'lag_ms': 12.0, 'backlog': 0, 'server_offset_minutes': 0,
                                                   'started_at': NOW, 'last_error': None, 'feed': 'UPSTOX_V3_STREAM'}}})
        row = next(r for r in self.ok(self.alice.get('/api/md/collectors'))['items'] if r['account_id'] == a['id'])
        self.assertEqual(row['feed'], 'UPSTOX_V3_STREAM')
        md_store.write({'status': {str(a['id']): {'state': 'CONNECTED', 'host': 'x', 'port': 1, 'pid': 1, 'subscribed': 1, 'ticks_total': 1,
                                                   'lag_ms': 1.0, 'backlog': 0, 'server_offset_minutes': 0, 'started_at': NOW, 'last_error': None}}})
        row = next(r for r in self.ok(self.alice.get('/api/md/collectors'))['items'] if r['account_id'] == a['id'])
        self.assertIsNone(row['feed'], 'a source without a feed (MT5) shows none')

    def test_live_orders_need_current_broker_permission(self):
        """S-1.6: what the broker itself says about trading on the account is kept (MT5 book reads: TradeAllowed;
        Upstox login: active, exchanges); a LIVE order is refused when that record is missing, older than the
        configured age, says trading is off, or does not include the order's exchange segment."""
        from corei_os_mini.trading import permissions, posttrade
        _c, a, _b, ins = self.real_account('LIVE')
        reasons = lambda seed: self.place(a, ins, seed)['reasons']   # noqa: E731
        self.assertTrue(any(r.startswith('BROKER_PERMISSION_UNKNOWN') for r in reasons('perm-1')))
        posttrade.store_book(a['id'], {'money': {}, 'positions': [], 'orders': [], 'deals': [], 'account': {'TradeAllowed': False}})
        self.assertTrue(any(r.startswith('BROKER_PERMISSION_NOT_TRADING') for r in reasons('perm-2')))
        posttrade.store_book(a['id'], {'money': {}, 'positions': [], 'orders': [], 'deals': [], 'account': {'TradeAllowed': True}})
        self.assertFalse(any(r.startswith('BROKER_PERMISSION') for r in reasons('perm-3')))
        with self.connect() as db:
            db.execute("UPDATE cfg_account_permissions SET checked_at = now() - interval '30 hours' WHERE account_id=%s", (a['id'],))
        self.assertTrue(any(r.startswith('BROKER_PERMISSION_STALE') for r in reasons('perm-4')))
        # Upstox login facts: segments named by the broker.
        with store.transaction('write') as db:
            permissions.from_upstox_login(db, a['id'], {'is_active': True, 'exchanges': ['NSE', 'NFO'], 'products': ['D', 'I']})
            self.assertIsNone(permissions.problem(db, a['id'], {'broker_symbol': 'NSE_FO|35003'}))
            self.assertIn('SEGMENT', permissions.problem(db, a['id'], {'broker_symbol': 'BSE_FO|1'}))
            self.assertEqual(permissions.segment_of({'broker_symbol': 'NSE_EQ|INE002A01018'}), 'NSE')
            self.assertIsNone(permissions.segment_of({'broker_symbol': 'EURUSD'}))
            permissions.from_upstox_login(db, a['id'], {'is_active': False, 'exchanges': ['NSE']})
            self.assertIn('NOT_TRADING', permissions.problem(db, a['id'], {'broker_symbol': 'NSE_EQ|X'}))

    def test_trading_accounts_limit_who_may_trade_where(self):
        """C-24: a user with assigned trading accounts places, amends, cancels and resolves only on those accounts —
        through every path (order engine, ticket API); an unassigned user keeps platform-wide trading."""
        from fastapi import HTTPException
        from corei_os_mini.operator_auth import hash_password
        _c, a, b, ins = self.real_account()
        self.sending()
        with self.connect() as db:
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password, trade_account_scope) "
                       "VALUES (%s,'carol','Carol',%s,ARRAY['TRADING_OPS'],false,%s)", (uuid4(), hash_password(tt.tmd.PASSWORD), [UUID(a['id'])]))
        carol = self.sign_in('carol')
        mine = self.place(a, ins, 'ent-1', order_type='LIMIT', limit_price=Decimal('1.07000'), actor='carol')
        self.assertEqual(mine['state'], 'APPROVED')
        with self.assertRaises(HTTPException) as denied:
            self.place(b, ins, 'ent-2', actor='carol')
        self.assertEqual(denied.exception.status_code, 403)
        self.assertIn('VTM_B', str(denied.exception.detail))
        ticket = carol.post('/api/trading/orders', json={'account_id': b['id'], 'instrument_id': ins['id'], 'side': 'BUY', 'quantity': '0.1',
                                                         'mode': 'BROKER', 'ticket_key': 'ent-0003'})
        self.assertEqual(ticket.status_code, 403, ticket.text)
        self.quote(b['id'], 1.08000, 1.08010, NOW)
        other = self.place(b, ins, 'ent-4', order_type='LIMIT', limit_price=Decimal('1.07000'))   # alice: platform-wide
        execution.dispatch()
        self.assertEqual(carol.post(f"/api/trading/orders/{other['id']}/cancel", json={'reason': 'not my account'}).status_code, 403)
        self.assertEqual(carol.post(f"/api/trading/orders/{other['id']}/modify", json={'limit_price': '1.071', 'reason': 'not my account'}).status_code, 403)
        self.assertEqual(self.order(other['id'])['state'], 'ACKNOWLEDGED', 'untouched')
        self.assertEqual(self.ok(carol.post(f"/api/trading/orders/{mine['id']}/cancel", json={'reason': 'my own order'}))['state'], 'CANCELLED')
        # Administration: trading accounts need a trading role; the record shows them.
        self.ok(self.alice.post('/api/operator/reauth', json={'password': tt.tmd.PASSWORD}))
        bad = self.alice.post('/api/admin/users', json={'username': 'olga', 'display_name': 'Olga', 'roles': ['OBSERVER'],
                                                        'temporary_password': 'Synthetic-temp-pass', 'trade_account_scope': [a['id']]})
        self.assertEqual(bad.status_code, 422, bad.text)
        dave = self.ok(self.alice.post('/api/admin/users', json={'username': 'dave', 'display_name': 'Dave', 'roles': ['TRADING_OPS'],
                                                                 'temporary_password': 'Synthetic-temp-pass', 'trade_account_scope': [b['id']]}), 201)
        self.assertEqual(dave['trade_account_scope'], [b['id']])
        widened = self.ok(self.alice.put(f"/api/admin/users/{dave['id']}", json={'display_name': 'Dave', 'roles': ['TRADING_OPS'], 'status': 'ACTIVE',
                                                                               'version': dave['version'], 'trade_account_scope': None}))
        self.assertIsNone(widened['trade_account_scope'])

    def test_loosening_a_live_limit_needs_a_second_approver(self):
        """R6: while four-eyes on LIVE changes is on, raising, disabling or removing a limit that governs a LIVE account
        waits for a second Risk approver; adding or tightening applies at once; DEMO-only limits never wait."""
        _c, a, _b, _ins = self.real_account('LIVE')
        lim = self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_ORDER_QTY',
                                                                         'value': '5', 'reason': 'initial cap'}), 201)
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='true'::jsonb WHERE key='four_eyes_live_changes'")
        body = {'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': 'MAX_ORDER_QTY', 'enabled': True, 'reason': 'desk review'}
        tight = self.ok(self.alice.put(f"/api/trading/risk/limits/{lim['id']}", json={**body, 'value': '3', 'version': lim['version']}))
        self.assertEqual(Decimal(tight['value']), Decimal('3'), 'tightening applies at once')
        held = self.ok(self.alice.put(f"/api/trading/risk/limits/{lim['id']}", json={**body, 'value': '10', 'version': tight['version']}))['change_request']
        self.assertEqual(held['action'], 'LOOSEN_RISK_LIMIT')
        current = lambda: next(x for x in self.ok(self.alice.get('/api/trading/risk/limits'))['items'] if x['id'] == lim['id'])  # noqa: E731
        self.assertEqual(Decimal(current()['value']), Decimal('3'), 'not loosened before approval')
        self.ok(self.alice.post(f"/api/config/approvals/{held['id']}/decision", json={'approve': True}), 403)
        self.assertEqual(self.ok(self.bob.post(f"/api/config/approvals/{held['id']}/decision", json={'approve': True, 'note': 'Checked'}))['status'], 'APPLIED')
        self.assertEqual(Decimal(current()['value']), Decimal('10'))
        gone = self.alice.delete(f"/api/trading/risk/limits/{lim['id']}?reason=no%20longer%20needed")
        self.assertEqual(gone.status_code, 202, gone.text)
        self.assertEqual(gone.json()['change_request']['action'], 'DELETE_RISK_LIMIT')
        self.ok(self.bob.post(f"/api/config/approvals/{gone.json()['change_request']['id']}/decision", json={'approve': True}))
        self.assertFalse([x for x in self.ok(self.alice.get('/api/trading/risk/limits'))['items'] if x['id'] == lim['id']])

    def test_daily_loss_follows_the_trading_day(self):
        """C-25: the day starts at the owner's local time; open positions count only their change since that start."""
        from corei_os_mini.trading import portfolio
        _c, a, _b, _ins = self.real_account()
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET trading_day_timezone='Asia/Kolkata', trading_day_start='09:15'")
        with store.transaction('read') as db:
            # 08:30 IST is before 09:15: the trading day began yesterday at 09:15 IST (03:45 UTC).
            self.assertEqual(portfolio.trading_day_start(db, datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)),
                             datetime(2026, 12, 3, 3, 45, tzinfo=timezone.utc))
            self.assertEqual(portfolio.trading_day_start(db, datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc)),
                             datetime(2026, 12, 4, 3, 45, tzinfo=timezone.utc))
        start = datetime(2026, 12, 4, 3, 45, tzinfo=timezone.utc)
        with store.transaction('write') as db:
            explain: dict = {}
            self.assertEqual(portfolio.day_pnl(db, a['id'], day_start=start, mode='BROKER', explain=explain), Decimal(0))
            self.assertEqual(explain['basis'], 'ALL_OPEN_UNREALISED', 'no day-start record: as before')
            db.execute("INSERT INTO pf_equity(account_id, book, at, equity, realised, unrealised, currency) VALUES (%s,'BROKER',%s,10000,0,-40,'USD')",
                       (a['id'], start - timedelta(minutes=1)))
            explain = {}
            # Unrealised now 0 (nothing open), −40 at the day start: the day's change is +40, not the old figure.
            self.assertEqual(portfolio.day_pnl(db, a['id'], day_start=start, mode='BROKER', explain=explain), Decimal(40))
            self.assertEqual((explain['basis'], explain['day_start_unrealised']), ('CHANGE_SINCE_DAY_START', '-40.00'))
            # A record older than four days is not a day-start mark.
            self.assertIsNone(portfolio.day_start_unrealised(db, a['id'], start + timedelta(days=5), 'BROKER'))
        from corei_os_mini.trading_api import SettingsIn
        cur = self.ok(self.alice.get('/api/trading/settings'))
        body = {k: v for k, v in cur.items() if k in SettingsIn.model_fields and v is not None}
        bad = self.alice.put('/api/trading/settings', json={**body, 'trading_day_timezone': 'Mars/Olympus', 'reason': 'wrong zone test'})
        self.assertEqual(bad.status_code, 422, bad.text)
        self.assertIn('Unknown time zone', bad.text)
        good = self.ok(self.alice.put('/api/trading/settings', json={**body, 'trading_day_timezone': 'America/New_York', 'trading_day_start': '17:00',
                                                                    'reason': 'FX rollover day'}))
        self.assertEqual((good['trading_day_timezone'], good['trading_day_start']), ('America/New_York', '17:00'))

    def test_sending_disabled_during_precheck(self):
        _connection, account, _other, instrument = self.real_account()
        self.sending()
        with self.connect() as db:
            db.execute("UPDATE tr_settings SET pre_check_orders=true WHERE id")
        order = self.place(account, instrument, 'late-disabled')
        self.assertEqual(order['state'], 'APPROVED')

        def stop_during_check(*args, **kwargs):
            self.assertEqual(args[3]['action'], 'check')
            self.sending(on=False)
            return {'results': [{'ok': True}]}

        with patch.object(brokers, 'mt5_call', side_effect=stop_during_check) as call:
            execution.send_one(order['id'])
        call.assert_called_once()
        result = self.order(order['id'])
        self.assertEqual(result['state'], 'REJECTED')
        self.assertIn('ORDER_SENDING_OFF_DEMO', result['reasons'][0])
        self.assertNotIn('SUBMITTED', [event['state_to'] for event in result['events']])

    def test_real_orders_on_demo_every_path(self):
        connection, a, _b, ins = self.real_account()
        # Order sending off: refused by risk, nothing sent.
        off = self.place(a, ins, 'off-1')
        self.assertEqual(off['state'], 'REJECTED')
        self.assertTrue(any(r.startswith('ORDER_SENDING_OFF_DEMO') for r in off['reasons']), off['reasons'])
        self.sending()
        # Market order: APPROVED in the order's transaction, then SUBMITTED (committed) → the broker's deal → FILLED.
        o = self.place(a, ins, 'buy-1')
        self.assertEqual((o['state'], o['broker_tag']), ('APPROVED', o['client_order_id'][:20]))
        execution.dispatch()
        d = self.order(o['id'])
        self.assertEqual([e['state_to'] for e in d['events']], ['NEW', 'APPROVED', 'SUBMITTED', 'FILLED'])
        self.assertEqual((d['state'], d['adapter'], d['fills'][0]['broker_deal_id']), ('FILLED', 'MT5_BRIDGE', '5001'))
        self.assertEqual(Decimal(d['fills'][0]['slippage']), Decimal('0.00002'), 'filled 2 ticks worse than the arrival ask')
        self.assertIsNotNone(d['fills'][0]['latency_ms'])
        pos = self.ok(self.alice.get('/api/trading/portfolio/positions'))['items']
        self.assertEqual((pos[0]['mode'], pos[0]['quantity']), ('BROKER', '0.1'))
        # The same intent is the same order: nothing new.
        self.assertTrue(self.place(a, ins, 'buy-1').get('duplicate'))
        execution.dispatch()
        self.assertEqual(self.broker.sends, 1)

        # Not sent (bridge unreachable) → REJECTED, clearly not at the broker.
        self.broker.behaviour = 'notsent'
        ns = self.place(a, ins, 'buy-2')
        execution.dispatch()
        d = self.order(ns['id'])
        self.assertEqual(d['state'], 'REJECTED')
        self.assertTrue(d['events'][-1]['detail']['not_sent'])
        # The broker refuses → REJECTED with its code and text.
        self.broker.behaviour = 'reject'
        rj = self.place(a, ins, 'buy-3')
        execution.dispatch()
        self.assertIn('BROKER_10019: not enough money', self.order(rj['id'])['reasons'][0])

        # Sent, executed at the broker, answer lost → UNKNOWN; the look-up by tag finds the deal → FILLED; never sent twice.
        self.broker.behaviour = 'lost'
        lost = self.place(a, ins, 'buy-4')
        execution.dispatch()
        self.assertEqual(self.order(lost['id'])['state'], 'UNKNOWN')
        sends = self.broker.sends
        execution.dispatch()
        self.assertEqual(self.broker.sends, sends, 'an UNKNOWN order is never sent again')
        self.broker.behaviour = 'ok'
        found = self.ok(self.alice.post(f"/api/trading/orders/{lost['id']}/check-broker"))
        self.assertEqual(found['state'], 'FILLED')
        self.assertEqual(self.order(lost['id'])['events'][-1]['detail']['found_by_tag'], True)

        # A crash between send and answer: SUBMITTED left behind → the sync makes it UNKNOWN and looks it up.
        crash = self.place(a, ins, 'buy-5')
        with self.connect() as db:
            db.execute("UPDATE oms_orders SET state='SUBMITTED', submitted_at=now() - interval '10 minutes', adapter='MT5_BRIDGE' WHERE id=%s", (UUID(crash['id']),))
        self.broker._deal({'symbol': 'EURUSD', 'side': 'BUY', 'tag': crash['broker_tag']}, '0.1', '1.08011')
        execution.sync()
        d = self.order(crash['id'])
        self.assertEqual(d['state'], 'FILLED')
        self.assertIn('UNKNOWN', [e['state_to'] for e in d['events']])

        # Limit order rests at the broker; cancel → CANCEL_PENDING committed, broker cancels, look-up → CANCELLED.
        lim = self.place(a, ins, 'lim-1', order_type='LIMIT', limit_price=Decimal('1.07000'))
        execution.dispatch()
        self.assertEqual(self.order(lim['id'])['state'], 'ACKNOWLEDGED')
        self.assertEqual(self.ok(self.alice.post(f"/api/trading/orders/{lim['id']}/cancel", json={'reason': 'not needed now'}))['state'], 'CANCELLED')

        # A kill switch engaged after approval stops the order at the dispatcher.
        late = self.place(a, ins, 'buy-6')
        kill = self.ok(self.alice.post('/api/trading/risk/kill-switches', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'reason': 'stop now please'}), 201)
        execution.dispatch()
        d = self.order(late['id'])
        self.assertEqual(d['state'], 'REJECTED')
        self.assertIn('KILL_SWITCH_ACCOUNT', d['reasons'][0])
        status = self.ok(self.alice.get('/api/trading/execution/status'))
        acct = next(x for x in status['accounts'] if x['account_id'] == a['id'])
        self.assertEqual(acct['adapter'], 'MT5_BRIDGE')

        self.ok(self.alice.post(f"/api/trading/risk/kill-switches/{kill['id']}/release", json={'reason': 'checked, go on'}))

        # ---------- post-trade ----------
        run = self.ok(self.alice.post(f"/api/trading/posttrade/reconcile/{a['id']}"))
        self.assertEqual(run['status'], 'MATCHED', run)
        # A position opened by hand at the broker and a deal of a COREI order not yet applied.
        self.broker.external.append({'ticket': 99, 'symbol': 'GBPUSD', 'side': 'SELL', 'volume': '0.3', 'price_open': '1.27', 'magic': 0})
        work = self.place(a, ins, 'lim-2', order_type='LIMIT', limit_price=Decimal('1.07500'))
        execution.dispatch()
        missed = self.broker._deal({'symbol': 'EURUSD', 'side': 'BUY', 'tag': work['broker_tag']}, '0.1', '1.07500')
        missed['time'] = (datetime.now(UTC) - timedelta(days=8)).isoformat()
        run = self.ok(self.alice.post(f"/api/trading/posttrade/reconcile/{a['id']}"))
        self.assertEqual(run['status'], 'BREAKS')
        kinds = {b['kind']: b for b in self.ok(self.alice.get('/api/trading/posttrade/breaks'))['items']}
        self.assertEqual(set(kinds), {'EXTERNAL_TRADE', 'FILL_MISSING', 'POSITION_MISMATCH'})
        self.assertEqual((kinds['POSITION_MISMATCH']['corei_value'], kinds['POSITION_MISMATCH']['broker_value']), ('0.3', '0.4'))
        self.assertEqual(run['detail']['broker_read'], 'COMPARED')
        # The deal rolled out of the broker's reply, but the cached ticket remains actionable.
        latest_book = self.broker.call(a['id'], 'test', 'book', {}, 'test')
        latest_book['deals'] = [d for d in latest_book['deals'] if d['ticket'] != missed['ticket']]
        with patch.object(brokers, 'mt5_call', return_value=latest_book):
            self.ok(self.alice.post(f"/api/trading/posttrade/reconcile/{a['id']}"))
        missing = next(b for b in self.ok(self.alice.get('/api/trading/posttrade/breaks'))['items'] if b['kind'] == 'FILL_MISSING')
        self.assertEqual(missing['id'], kinds['FILL_MISSING']['id'])
        with patch('corei_os_mini.trading.copytrade.on_fill') as follower:
            applied = self.ok(self.alice.post(f"/api/trading/posttrade/breaks/{kinds['FILL_MISSING']['id']}", json={'action': 'APPLY_FILL', 'note': 'deal seen at broker'}))
        follower.assert_not_called()
        self.assertEqual(applied['result']['state'], 'FILLED')
        self.ok(self.alice.post(f"/api/trading/posttrade/breaks/{kinds['EXTERNAL_TRADE']['id']}", json={'action': 'ACCEPT', 'note': 'desk hedge by hand'}))
        self.ok(self.alice.post(f"/api/trading/posttrade/breaks/{kinds['EXTERNAL_TRADE']['id']}", json={'action': 'ACCEPT', 'note': 'again'}), 409)
        run = self.ok(self.alice.post(f"/api/trading/posttrade/reconcile/{a['id']}"))
        open_kinds = {b['kind'] for b in self.ok(self.alice.get('/api/trading/posttrade/breaks'))['items']}
        self.assertEqual(open_kinds, set(), 'the fill applied: position and deal match at the next run; the accepted break stays accepted')
        # Broker book, TCA, journal, statement, audit trail, CSV.
        book = self.ok(self.alice.get(f"/api/trading/posttrade/broker/{a['id']}"))
        self.assertEqual(book['snapshot']['money']['equity'], '10050')
        self.assertTrue(any(x['client_order_id'] for x in book['deals']))
        tca = self.ok(self.alice.get('/api/trading/posttrade/tca?by=account&mode=BROKER'))
        row = tca['rows'][0]
        self.assertGreater(row['fills'], 0)
        self.assertIsNotNone(row['avg_slippage_bps'])
        self.assertLess(Decimal(row['commission']), 0, 'commission from the broker deals')
        self.assertIsNotNone(row['fill_rate_pct'])
        trips = self.ok(self.alice.get(f"/api/trading/posttrade/journal?account_id={a['id']}"))
        self.assertTrue(trips['trips'] and trips['trips'][0]['open'])
        day = datetime.now(UTC).date().isoformat()
        st = self.ok(self.alice.get(f"/api/trading/posttrade/statement/{a['id']}?day_from={day}&day_to={day}"))
        self.assertGreater(Decimal(st['totals']['fills']), 0)
        ev = self.ok(self.alice.get(f"/api/trading/posttrade/events?search={o['broker_tag']}"))['items']
        self.assertEqual({e['state_to'] for e in ev}, {'NEW', 'APPROVED', 'SUBMITTED', 'FILLED'})
        csv = self.alice.get('/api/trading/posttrade/export/fills.csv')
        self.assertEqual(csv.status_code, 200)
        self.assertTrue(csv.text.startswith('at,account,symbol,side,quantity,price'))
        self.assertEqual(self.alice.get('/api/trading/posttrade/export/nope.csv').status_code, 404)
        ov = self.ok(self.alice.get('/api/trading/overview'))
        self.assertIn('posttrade', ov)

    def test_four_eyes_on_live(self):
        _connection, a, _b, ins = self.real_account('LIVE')
        self.live_ready(a)
        self.sending('LIVE')
        o = self.place(a, ins, 'live-1', source='MANUAL', actor='alice')
        self.assertTrue(o['hold_for_approval'])
        execution.dispatch()
        self.assertEqual(self.broker.sends, 0, 'held: not sent')
        self.ok(self.alice.post(f"/api/trading/orders/{o['id']}/release", json={'reason': 'my own order'}), 403)
        with patch.dict('os.environ', {'COREI_DISPATCH': 'sync'}):
            self.ok(self.bob.post(f"/api/trading/orders/{o['id']}/release", json={'reason': 'checked size and price'}))
        self.assertEqual(self.order(o['id'])['state'], 'FILLED')
        # A flatten never waits.
        f = self.place(a, ins, 'live-flat', side='SELL', source='FLATTEN', flatten=True)
        self.assertFalse(f['hold_for_approval'])

    def test_risk_extras(self):
        _connection, a, _b, ins = self.real_account()
        lim = lambda kind, v: self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': kind, 'value': v,  # noqa: E731
                                                                                       'reason': 'test the limit'}), 201)
        lim('MAX_ORDER_NOTIONAL', '5000')
        r = self.place(a, ins, 'n-1', mode='PAPER')
        self.assertTrue(r['reasons'][0].startswith('MAX_ORDER_NOTIONAL'), r['reasons'])
        lim('MAX_PRICE_DEVIATION_PCT', '1')
        r = self.place(a, ins, 'n-2', mode='PAPER', qty='0.01', order_type='LIMIT', limit_price=Decimal('1.00000'))
        self.assertTrue(any(x.startswith('MAX_PRICE_DEVIATION_PCT') for x in r['reasons']), r['reasons'])
        with self.connect() as db:
            db.execute('DELETE FROM risk_limits')
            db.execute('UPDATE cfg_accounts SET leverage=100 WHERE id=%s', (UUID(a['id']),))
        lim('MAX_MARGIN_PCT', '0.5')
        r = self.place(a, ins, 'm-1', mode='PAPER', qty='1')  # 1 lot = 108,005 USD; /100 = 1,080 margin = 1.08% of 100,000
        self.assertTrue(r['reasons'][0].startswith('MAX_MARGIN_PCT'), r['reasons'])
        lim('MAX_LEVERAGE', '0.5')
        # VaR: 40 daily bars give a history; a 1-lot position's VaR is reported, and a tight VaR limit refuses.
        with self.connect() as db:
            db.execute('DELETE FROM risk_limits')
            start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=60)
            closes = [1.08 + 0.004 * ((-1) ** i) * (i % 5) / 5 for i in range(60)]
            with db.cursor() as cur:
                cur.executemany("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, source) "
                                "VALUES (%s,'EURUSD','D1',%s,%s,%s,%s,%s,10,'BROKER')", [(UUID(a['id']), start + timedelta(days=i), c, c, c, c) for i, c in enumerate(closes)])
        self.assertEqual(self.place(a, ins, 'v-1', mode='PAPER', qty='1')['state'], 'FILLED')
        v = self.ok(self.alice.get(f"/api/trading/risk/var?account_id={a['id']}"))['items'][0]
        self.assertGreater(Decimal(v['var']), 0, v)
        self.assertEqual(v['timeframe'], 'D1')
        self.assertGreaterEqual(Decimal(v['es']), Decimal(v['var']))
        lim('MAX_VAR_PCT', '0.01')
        r = self.place(a, ins, 'v-2', mode='PAPER', qty='1')
        self.assertTrue(any(x.startswith('MAX_VAR_PCT') for x in r['reasons']), r['reasons'])
        st = self.ok(self.alice.get('/api/trading/risk/stress'))
        down = next(s for s in st['scenarios'] if s['name'] == 'Everything −5%')
        self.assertLess(Decimal(down['total']), 0)
        # 0.69.2: totals per currency; accounts in different currencies are never added together.
        self.assertEqual(list(down['totals']), [down['by_account'][0]['currency']])
        self.assertEqual(Decimal(down['totals'][down['by_account'][0]['currency']]), Decimal(down['total']))
        sc = self.ok(self.alice.post('/api/trading/risk/scenarios', json={'name': 'EUR −2%', 'shocks': [{'match': 'SYMBOL', 'value': 'eurusd', 'pct': '-2'}],
                                                                         'reason': 'desk scenario'}), 201)
        self.assertEqual(sc['shocks'][0]['value'], 'EURUSD')
        self.assertEqual(self.alice.delete(f"/api/trading/risk/scenarios/5e000000-0000-0000-0000-000000000001?reason=not%20needed").status_code, 409)
        self.assertEqual(self.alice.delete(f"/api/trading/risk/scenarios/{sc['id']}?reason=not%20needed").status_code, 204)

    def test_workspace_chart(self):
        """0.70.0: the workspace chart gets the closed bars, the strategies' own study values and every trading event."""
        from corei_os_mini.trading import signal_library
        _connection, a, _b, ins = self.real_account()
        start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=60)
        closes = [1.08 + 0.004 * ((-1) ** i) * (i % 5) / 5 + 0.0005 * i for i in range(60)]
        with self.connect() as db, db.cursor() as cur:
            cur.executemany("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, source) "
                            "VALUES (%s,'EURUSD','D1',%s,%s,%s,%s,%s,10,'BROKER')", [(UUID(a['id']), start + timedelta(days=i), c, c + 0.001, c - 0.001, c) for i, c in enumerate(closes)])
        self.assertEqual(self.place(a, ins, 'c-1', mode='PAPER', qty='0.10')['state'], 'FILLED')
        studies = json.dumps([{'id': 'e', 'kind': 'EMA_TREND', 'params': {'fast': 3, 'slow': 5}}, {'id': 'r', 'kind': 'RSI_REVERSION', 'params': {'period': 7}}])
        q = f"/api/trading/chart/data?account_id={a['id']}&symbol=EURUSD&timeframe=D1&count=50&studies={studies}"
        got = self.ok(self.alice.get(q))
        self.assertEqual(len(got['bars']), 50)
        self.assertIsInstance(got['bars'][0]['c'], str, 'prices stay exact decimal strings')
        ema, rsi = got['studies']
        with self.connect() as db:
            from corei_os_mini.trading import backtest
            bars, _src = backtest.load_bars(db, UUID(a['id']), 'EURUSD', 'D1', start, start + timedelta(days=61))
        same = signal_library.compute('EMA_TREND', signal_library.params_of('EMA_TREND', {'fast': 3, 'slow': 5}), bars[-50:])
        self.assertEqual(ema['score'][-1], round(same[-1][0], 2), 'the same formula as the strategies')
        self.assertEqual({x['name']: x['pane'] for x in ema['lines']}, {'ema_fast': 'price', 'ema_slow': 'price', 'gap': 'own', 'atr14': 'own'})
        self.assertEqual([x['name'] for x in rsi['lines']], ['rsi'])
        ev = got['events']
        self.assertEqual((len(ev['orders']), len(ev['fills']), len(ev['positions'])), (1, 1, 1), ev)
        self.assertEqual(Decimal(ev['positions'][0]['quantity']), Decimal('0.10'))
        self.assertEqual(self.ok(self.alice.get(q + f'&deployments={uuid4()}'))['events']['fills'], [], 'filter by deployment')
        # 0.83.0: any strategy simulated on the chart's bars (not only the deployed runs), each change on the bar that holds it.
        with self.connect() as db:
            sid, vid = uuid4(), uuid4()
            db.execute("INSERT INTO cfg_strategies(id, code, name, status) VALUES (%s,'SIM_EMA','Sim EMA','ACTIVE')", (sid,))
            db.execute("INSERT INTO cfg_strategy_versions(id, strategy_id, number, algorithm, parameters, created_by) VALUES (%s,%s,1,'EMA_CROSSOVER',%s,'alice')",
                       (vid, sid, json.dumps({'timeframe': 'D1', 'fast': 3, 'slow': 5})))
            db.commit()
        sim = self.ok(self.alice.get(q + f'&simulate={sid}'))['simulated']
        self.assertEqual((len(sim), sim[0]['code'], sim[0].get('timeframe')), (1, 'SIM_EMA', 'D1'), sim)
        bar_times = {b['t'] for b in got['bars']}
        self.assertTrue(sim[0]['marks'] and all(m['at'] in bar_times and m['side'] in ('BUY', 'SELL', 'FLAT') for m in sim[0]['marks']), sim)
        self.assertEqual(self.alice.get(q + '&simulate=' + ','.join(str(uuid4()) for _ in range(21))).status_code, 422)
        self.assertEqual(self.alice.get(f"/api/trading/chart/data?account_id={a['id']}&symbol=EURUSD&timeframe=D1&studies=" + json.dumps([{'id': 'x', 'kind': 'NOPE'}])).status_code, 422)
        self.assertEqual(self.alice.get(f"/api/trading/chart/data?account_id={a['id']}&symbol=NOPE&timeframe=D1").status_code, 409)
        # 0.71.0 strategy library: 100 formulas; any one on the chart, a pair formula against a second symbol of the account.
        cat = self.ok(self.alice.get('/api/trading/signal-library/catalogue'))['items']
        self.assertEqual([c['no'] for c in cat][:3] + [len(cat)], [1, 2, 3, 100])
        self.assertEqual({c['kind']: c['status'] for c in cat}['PUT_CALL_RATIO'], 'NEEDS_DATA')
        with self.connect() as db, db.cursor() as cur:
            cur.executemany("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, source) "
                            "VALUES (%s,'GBPUSD','D1',%s,%s,%s,%s,%s,10,'BROKER')", [(UUID(a['id']), start + timedelta(days=i), c + 0.2, c + 0.201, c + 0.199, c + 0.2) for i, c in enumerate(closes)])
        lib = json.dumps([{'id': 's', 'kind': 'SUPERTREND', 'params': {'period': 5}}, {'id': 'p', 'kind': 'PAIRS_DISTANCE', 'params': {'period': 20}, 'second': 'GBPUSD'},
                          {'id': 'n', 'kind': 'PAIRS_DISTANCE', 'params': {'period': 20}}])
        st = self.ok(self.alice.get(f"/api/trading/chart/data?account_id={a['id']}&symbol=EURUSD&timeframe=D1&count=50&studies={lib}"))['studies']
        self.assertEqual([x['lines'][0]['pane'] for x in st[:1]], ['price'], 'the supertrend line is a price')
        self.assertIsNotNone(st[1]['score'][-1], 'the pair formula scores against GBPUSD')
        self.assertEqual((st[2]['score'][-1], st[2]['needs']), (None, ['second']), 'without its second symbol it says so instead of guessing')
        # Any library SIGNAL drives a strategy; a FILTER gates it; formulas needing uncollected data are refused with the reason.
        strat = self.ok(self.alice.post('/api/config/strategies', json={'code': 'LIB_BLEND', 'name': 'Library blend'}), 201)
        ver = {'algorithm': 'SIGNAL_BLEND', 'parameters': {'timeframe': 'D1', 'components': [{'kind': 'SUPERTREND', 'weight': 1}, {'kind': 'CCI', 'weight': 1}],
                                                            'gates': [{'kind': 'CHOPPINESS', 'min_score': 0}], 'entry': 30, 'exit': 5}}
        self.assertEqual(self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions", json=ver), 201)['parameters']['gates'][0]['kind'], 'CHOPPINESS')
        bad = self.alice.post(f"/api/config/strategies/{strat['id']}/versions", json={**ver, 'parameters': {**ver['parameters'], 'components': [{'kind': 'PUT_CALL_RATIO', 'weight': 1}]}})
        self.assertEqual(bad.status_code, 422); self.assertIn('options', bad.text)

    @patch('corei_os_mini.md.markets.is_open', return_value=True)   # copy and close orders use the wall clock; not about market hours
    def test_portfolio_extras(self, _open):
        connection, a, b, ins = self.real_account()
        self.quote(b['id'], 1.07990, 1.08005, NOW)
        # Smart routing: best price to buy is account B (lower ask).
        legs = self.ok(self.alice.get(f"/api/trading/routing/preview?instrument_id={ins['id']}&side=BUY&quantity=0.1&accounts={a['id']},{b['id']}"))['items']
        self.assertEqual(len(legs), 2)
        with store.transaction('write') as db:
            from corei_os_mini.trading import routing
            (acc, qty, why), = routing.choose(db, 'BEST_PRICE', [a['id'], b['id']], ins['id'], 'BUY', Decimal('0.1'), 'PAPER')
            self.assertEqual((acc, why['chosen']), (b['id'], 'VTM_B'))
            split = routing.choose(db, 'SPLIT_EQUAL', [a['id'], b['id']], ins['id'], 'BUY', Decimal('0.15'), 'PAPER')
            self.assertEqual(sorted(str(q.normalize()) for _, q, _ in split), ['0.07', '0.08'])
            uneven = routing.choose(db, 'SPLIT_EQUAL', [a['id'], b['id']], ins['id'], 'BUY', Decimal('0.155'), 'PAPER')
            self.assertEqual(sum(q for _, q, _ in uneven), Decimal('0.15'))
            self.assertTrue(all(Decimal(why['unrouted_quantity']) == Decimal('0.005') for _, _, why in uneven))
        # Copy trading: B follows A at half size; A's fill gives B an order (paper).
        self.ok(self.alice.post('/api/trading/portfolio/copy-links', json={'master_account_id': a['id'], 'follower_account_id': b['id'], 'ratio': '0.5',
                                                                          'reason': 'client account follows'}), 201)
        self.ok(self.alice.post('/api/trading/portfolio/copy-links', json={'master_account_id': b['id'], 'follower_account_id': a['id'],
                                                                          'reason': 'loop is refused'}), 409)
        m = self.place(a, ins, 'master-1', mode='PAPER', qty='0.20')
        self.assertEqual(m['state'], 'FILLED')
        with self.connect() as db:
            f = db.execute("SELECT * FROM oms_orders WHERE source='COPY'").fetchone()
        self.assertEqual((str(f['account_id']), f['quantity'], f['state']), (b['id'], Decimal('0.1'), 'FILLED'))
        # Partitions: a deployment sizes from its partition; allocation by weight.
        p1 = self.ok(self.alice.post('/api/trading/portfolio/partitions', json={'account_id': a['id'], 'name': 'Trend', 'capital': '60000', 'weight': '3',
                                                                               'reason': 'trend book'}), 201)
        p2 = self.ok(self.alice.post('/api/trading/portfolio/partitions', json={'account_id': a['id'], 'name': 'Reversion', 'capital': '40000', 'weight': '1',
                                                                               'reason': 'mean reversion book'}), 201)
        plan = self.ok(self.alice.post('/api/trading/portfolio/allocate', json={'account_id': a['id'], 'method': 'WEIGHT', 'total': '100000'}))
        self.assertEqual({r['name']: r['after'] for r in plan['plan']}, {'Trend': '75000', 'Reversion': '25000'})
        self.ok(self.alice.post('/api/trading/portfolio/allocate', json={'account_id': a['id'], 'method': 'EQUAL', 'total': '100000', 'apply': True}), 422)
        self.ok(self.alice.post('/api/trading/portfolio/allocate', json={'account_id': a['id'], 'method': 'EQUAL', 'total': '100000', 'apply': True,
                                                                        'reason': 'rebalance monthly'}))
        parts = {p['name']: p for p in self.ok(self.alice.get('/api/trading/portfolio/partitions'))['items']}
        self.assertEqual(parts['Trend']['capital'], '50000')
        self.assertEqual(self.alice.delete(f"/api/trading/portfolio/partitions/{p2['id']}?reason=not%20used").status_code, 204)
        self.assertIsNotNone(p1)
        with self.connect() as db:
            db.execute("UPDATE oms_fills SET at=now() - interval '1 minute'")  # the test trades at a fixed future Wednesday
        attr = self.ok(self.alice.get('/api/trading/portfolio/attribution?by=account'))
        self.assertEqual({r['label'] for r in attr['rows']}, {'VTM_A', 'VTM_B'})
        src = self.ok(self.alice.get('/api/trading/portfolio/attribution?by=source'))
        self.assertEqual({r['label'] for r in src['rows']}, {'MANUAL', 'COPY'})

    def test_backtest_realism_registry_and_overfitting(self):
        """S-4.1/S-4.2: recorded spread, latency and own-fill (TCA) slippage; every run records the exact data it used and
        how many tries preceded it; the deflated Sharpe falls as tries add up; runs compare side by side; an optimisation
        reports its probability of overfitting."""
        _c, a, _b, ins = self.real_account()
        self.start(self.plan(a, ins, 'EU_REAL'))
        start = NOW - timedelta(days=3)
        closes = [1.10 + 0.002 * ((i // 20) % 2 and 20 - i % 20 or i % 20) / 20 for i in range(600)]
        self.bars(a['id'], closes, start)
        with self.connect() as db:
            db.execute("UPDATE md_bars SET spread_avg=0.00012 WHERE account_id=%s", (a['id'],))
        body = {'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 8}, 'account_id': a['id'],
                'broker_symbol': 'EURUSD', 'range_from': start.isoformat(), 'range_to': NOW.isoformat(), 'quantity': '1'}
        first = self.ok(self.alice.post('/api/trading/backtests', json=body), 201)
        real = self.ok(self.alice.post('/api/trading/backtests', json={**body, 'fill_model': 'RECORDED_SPREAD', 'latency_bars': 1}), 201)
        self.assertEqual((real['metrics']['fill_model'], real['metrics']['latency_bars']), ('RECORDED_SPREAD', 1))
        self.assertLess(Decimal(real['metrics']['net_pnl']), Decimal(first['metrics']['net_pnl']), '1.2 pips per entry and a bar late cost money')
        # Registry: same data, same fingerprint; the second run knows it is the second try.
        self.assertEqual(real['registry']['data_hash'], first['registry']['data_hash'])
        self.assertEqual((first['registry']['trials'], real['registry']['trials']), (1, 2))
        self.assertIsNotNone(real['metrics']['overfit']['psr'])
        # TCA slippage needs our own fills on this instrument.
        refused = self.alice.post('/api/trading/backtests', json={**body, 'slippage_model': 'TCA'})
        self.assertEqual(refused.status_code, 422)
        self.assertIn('own fills', refused.text)
        self.quote(a['id'], 1.10000, 1.10010)
        order = self.place(a, ins, 'tca-src', mode='PAPER', qty='0.01')
        with self.connect() as db:
            for i in range(5):
                db.execute("INSERT INTO oms_fills(id, order_id, account_id, instrument_id, side, quantity, price, slippage, currency, mode, at) "
                           "VALUES (%s,%s,%s,%s,'BUY',1,1.10000,0.00002,'USD','BROKER',now())", (uuid4(), order['id'], a['id'], ins['id']))
        tca = self.ok(self.alice.post('/api/trading/backtests', json={**body, 'slippage_model': 'TCA'}), 201)
        self.assertAlmostEqual(float(tca['metrics']['slippage_bps']), 0.18, places=2)
        # Side by side, with a confidence interval of the mean trade.
        cmp = self.ok(self.alice.get(f"/api/trading/backtests/compare?ids={first['id']},{real['id']}"))
        self.assertEqual([r['id'] for r in cmp['items']], [first['id'], real['id']])
        self.assertIn('low', cmp['items'][0]['trade_ci'])
        # An optimisation reports PBO from the combinations' per-bar returns.
        opt = self.ok(self.alice.post('/api/trading/optimisations', json={
            'algorithm': 'EMA_CROSSOVER', 'base_parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 8}, 'grid': {'fast': [2, 3, 5], 'slow': [8, 13]},
            'objective': 'SHARPE', 'account_id': a['id'], 'broker_symbol': 'EURUSD', 'range_from': start.isoformat(), 'range_to': NOW.isoformat(),
            'min_trades': 1, 'fill_model': 'RECORDED_SPREAD'}), 201)
        self.assertEqual(opt['overfit']['splits'], 70)
        self.assertTrue(0 <= opt['overfit']['pbo'] <= 1)
        after = self.ok(self.alice.post('/api/trading/backtests', json=body), 201)
        self.assertEqual(after['registry']['trials'], 4 + 6, 'the optimisation\'s 6 combinations count as tries')

    def _losing_trades(self, a, ins, dep, n):
        for i in range(n):
            self.place(a, ins, f'lt-buy-{dep["id"][:6]}-{i}', mode='PAPER', qty='0.01', deployment={'id': dep['id'], 'strategy_id': dep['strategy_id']})
            self.quote(a['id'], 1.07900, 1.07910, NOW)
            self.place(a, ins, f'lt-sell-{dep["id"][:6]}-{i}', side='SELL', mode='PAPER', qty='0.01', deployment={'id': dep['id'], 'strategy_id': dep['strategy_id']})
            self.quote(a['id'], 1.08000, 1.08010, NOW)

    def test_drift_sequential_test_and_auto_pause(self):
        """S-4.4: per-trade results are tested against the backtest's trades with a CUSUM; with drift_action PAUSE a
        drifting deployment is paused by the risk engine (audited, alerted) and only a person resumes it."""
        from corei_os_mini.trading import strategy_health
        connection, a, _b, ins = self.real_account()
        self.start(self.plan(a, ins, 'EU_DRIFT2'))
        start = NOW - timedelta(days=3)
        self.bars(a['id'], [1.10 + 0.002 * ((i // 20) % 2 and 20 - i % 20 or i % 20) / 20 for i in range(600)], start)
        _s, ver, dep = self.deploy_existing(connection, a, ins)
        self.ok(self.alice.post('/api/trading/backtests', json={'strategy_version_id': ver['id'], 'account_id': a['id'], 'broker_symbol': 'EURUSD',
                                                                 'range_from': start.isoformat(), 'range_to': NOW.isoformat()}), 201)
        with self.connect() as db:
            db.execute("""UPDATE tr_backtests SET metrics = metrics || '{"win_rate_pct": 60, "profit_factor": 2.0, "avg_trade": "10"}'::jsonb,
                          trades = '[{"pnl": "12"}, {"pnl": "8"}, {"pnl": "15"}, {"pnl": "5"}, {"pnl": "10"}]'::jsonb""")
            db.execute('UPDATE tr_settings SET drift_min_trades=5')
            db.execute("INSERT INTO tr_runtime_state(deployment_id, timeframe) VALUES (%s, 'M5') ON CONFLICT DO NOTHING", (dep['id'],))  # as after a cycle
        self._losing_trades(a, ins, dep, 6)
        with self.connect() as db:
            strategy_health.drift_all(db)
            state = db.execute('SELECT drift FROM tr_runtime_state WHERE deployment_id=%s', (dep['id'],)).fetchone()['drift']
            status = db.execute('SELECT status FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['status']
        self.assertEqual(state['status'], 'DRIFT')
        self.assertTrue(state['cusum']['alarm'], state['cusum'])
        self.assertEqual(status, 'ACTIVE', 'drift_action ALERT (default): a person decides')
        cur = self.ok(self.alice.get('/api/trading/settings'))
        from corei_os_mini.trading_api import SettingsIn
        self.ok(self.alice.put('/api/trading/settings', json={**{k: v for k, v in cur.items() if k in SettingsIn.model_fields and v is not None},
                                                              'drift_action': 'PAUSE', 'reason': 'pause drifting strategies'}))
        with self.connect() as db:
            strategy_health.drift_all(db)
            status = db.execute('SELECT status FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['status']
            audit = db.execute("SELECT actor, reason FROM cfg_audit_log WHERE entity='deployment' AND entity_id=%s AND action='PAUSE'", (dep['id'],)).fetchone()
        self.assertEqual(status, 'PAUSED')
        self.assertEqual(audit['actor'], 'risk-engine')
        self.assertIn('drift', audit['reason'])

    def test_live_pilot_caps_size_and_demotes_on_loss(self):
        """S-4.3: a pilot caps each order's quantity and pauses the deployment when its loss since the pilot began
        exceeds the cap. Set and cleared by a risk approver with a reason; audited."""
        from corei_os_mini.trading import risk, strategy_health
        connection, a, _b, ins = self.real_account()
        _s, _ver, dep = self.deploy_existing(connection, a, ins)
        bad = self.alice.put(f"/api/trading/deployments/{dep['id']}/pilot", json={'max_quantity': '0.02', 'max_loss': '0.5'})
        self.assertEqual(bad.status_code, 422, 'a reason is required')
        self.ok(self.alice.put(f"/api/trading/deployments/{dep['id']}/pilot", json={'max_quantity': '0.02', 'max_loss': '0.15', 'reason': 'pilot week 1'}))
        with self.connect() as db:
            d = dict(db.execute('SELECT * FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone())
            d['sizing'] = {'method': 'FIXED_QTY', 'quantity': '1'}
            qty, why = risk.size(db, d, Decimal('1.08'), None)
        self.assertEqual(qty, Decimal('0.02'))
        self.assertIn('pilot', why)
        self._losing_trades(a, ins, dep, 2)
        with self.connect() as db:
            strategy_health.drift_all(db)
            status = db.execute('SELECT status FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['status']
            reason = db.execute("SELECT reason FROM cfg_audit_log WHERE entity='deployment' AND entity_id=%s AND action='PAUSE'", (dep['id'],)).fetchone()
        self.assertEqual(status, 'PAUSED')
        self.assertIn('pilot loss', reason['reason'])
        self.ok(self.alice.put(f"/api/trading/deployments/{dep['id']}/pilot", json={'max_quantity': None, 'max_loss': None, 'reason': 'pilot ended'}))
        with self.connect() as db:
            self.assertIsNone(db.execute('SELECT pilot FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['pilot'])

    def test_sizing_graph_bound_to_a_deployment_is_executed(self):
        """S-4.5 (C-06): an approved SIZING graph bound to a deployment decides the order quantity, with its graph and
        version in the reason; a failing graph refuses the order instead of guessing."""
        from corei_os_mini.trading import risk
        connection, a, _b, ins = self.real_account()
        _s, _ver, dep = self.deploy_existing(connection, a, ins)
        why = {'reason': 'size from the instrument minimum'}
        g = {'purpose': 'SIZING', 'nodes': [{'id': 'i', 'type': 'source.instrument'}, {'id': 'out', 'type': 'output.sizing', 'params': {'note': 'one minimum lot'}}],
             'edges': [{'from': 'i.min_quantity', 'to': 'out.quantity'}]}
        self.ok(self.alice.post('/api/calc/graphs', json={'code': 'MIN_LOT', 'name': 'Minimum lot', 'purpose': 'SIZING', 'definition': g, **why}), 201)
        self.ok(self.alice.post('/api/calc/graphs/MIN_LOT/versions/1/propose', json=why))
        self.ok(self.bob.post('/api/calc/graphs/MIN_LOT/versions/1/approve', json=why))
        self.assertEqual(self.alice.post('/api/calc/bindings', json={'kind': 'SIZING', 'target': 'NO_SUCH_THING', 'code': 'MIN_LOT', **why}).status_code, 404)
        self.ok(self.alice.post('/api/calc/bindings', json={'kind': 'SIZING', 'target': dep['id'], 'code': 'MIN_LOT', **why}), 201)
        with self.connect() as db:
            d = dict(db.execute('SELECT * FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone())
            minimum = db.execute('SELECT min_quantity FROM cfg_instruments WHERE id=%s', (ins['id'],)).fetchone()['min_quantity']
            qty, reason = risk.size(db, d, Decimal('1.08'), None)
        self.assertEqual(qty, Decimal(minimum))
        self.assertIn('MIN_LOT v1', reason)
        # A graph that needs a value the run does not have refuses, with the reason.
        g2 = {'purpose': 'SIZING', 'nodes': [{'id': 's', 'type': 'source.position'}, {'id': 'out', 'type': 'output.sizing'}],
              'edges': [{'from': 's.quantity', 'to': 'out.quantity'}]}   # the position is not supplied to sizing
        self.ok(self.alice.post('/api/calc/graphs', json={'code': 'BROKEN_SIZE', 'name': 'Broken', 'purpose': 'SIZING', 'definition': g2, **why}), 201)
        self.ok(self.alice.post('/api/calc/graphs/BROKEN_SIZE/versions/1/propose', json=why))
        self.ok(self.bob.post('/api/calc/graphs/BROKEN_SIZE/versions/1/approve', json=why))
        self.ok(self.alice.post('/api/calc/bindings', json={'kind': 'SIZING', 'target': dep['id'], 'code': 'BROKEN_SIZE', **why}), 201)
        with self.connect() as db:
            qty, reason = risk.size(db, d, Decimal('1.08'), None)
        self.assertIsNone(qty)
        self.assertIn('SIZING_GRAPH_FAILED', reason)

    def test_optimise_walk_forward_and_drift(self):
        connection, a, _b, ins = self.real_account()
        self.start(self.plan(a, ins, 'EU_OPT'))
        start = NOW - timedelta(days=3)
        closes = [1.10 + 0.002 * ((i // 20) % 2 and 20 - i % 20 or i % 20) / 20 for i in range(600)]
        self.bars(a['id'], closes, start)
        out = self.ok(self.alice.post('/api/trading/optimisations', json={
            'algorithm': 'EMA_CROSSOVER', 'base_parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 8}, 'grid': {'fast': [2, 3, 5], 'slow': [8, 13, 3]},
            'objective': 'NET_PNL', 'account_id': a['id'], 'broker_symbol': 'EURUSD', 'range_from': start.isoformat(), 'range_to': NOW.isoformat(),
            'walk_forward_folds': 3, 'min_trades': 1}), 201)
        self.assertEqual(out['combinations'], 7, 'fast ≥ slow combinations are skipped')
        self.assertEqual(len(out['folds']), 3)
        self.assertIn(out['robustness']['verdict'], ('ROBUST', 'WEAK', 'FRAGILE'))
        self.assertEqual(self.ok(self.alice.get('/api/trading/optimisations'))['items'][0]['id'], out['id'])
        bad = self.alice.post('/api/trading/optimisations', json={'algorithm': 'EMA_CROSSOVER', 'base_parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 8},
                                                                  'grid': {'fast': list(range(1, 30)), 'slow': list(range(30, 50))}, 'account_id': a['id'],
                                                                  'broker_symbol': 'EURUSD', 'range_from': start.isoformat(), 'range_to': NOW.isoformat()})
        self.assertEqual(bad.status_code, 422)
        # Drift: a deployment with a profitable backtest and losing live trades.
        _s, ver, dep = self.deploy_existing(connection, a, ins)
        self.ok(self.alice.post('/api/trading/backtests', json={'strategy_version_id': ver['id'], 'account_id': a['id'], 'broker_symbol': 'EURUSD',
                                                                 'range_from': start.isoformat(), 'range_to': NOW.isoformat()}), 201)
        with self.connect() as db:
            db.execute("UPDATE tr_backtests SET metrics = metrics || '{\"win_rate_pct\": 60, \"profit_factor\": 2.0, \"avg_trade\": \"10\"}'::jsonb")
            db.execute('UPDATE tr_settings SET drift_min_trades=5')
        for i in range(6):
            self.place(a, ins, f'd-buy-{i}', mode='PAPER', qty='0.01', deployment={'id': dep['id'], 'strategy_id': dep['strategy_id']})
            self.quote(a['id'], 1.07900, 1.07910, NOW)
            self.place(a, ins, f'd-sell-{i}', side='SELL', mode='PAPER', qty='0.01', deployment={'id': dep['id'], 'strategy_id': dep['strategy_id']})
            self.quote(a['id'], 1.08000, 1.08010, NOW)
        from corei_os_mini.trading import strategy_health
        with self.connect() as db:
            db.execute('INSERT INTO tr_runtime_state(deployment_id, timeframe) VALUES (%s, %s) ON CONFLICT DO NOTHING', (UUID(dep['id']), 'M5'))
        with store.transaction('write') as db:
            self.assertEqual(strategy_health.drift_all(db), 1)
        drift = self.ok(self.alice.get('/api/trading/drift'))['items'][0]['drift']
        self.assertEqual(drift['status'], 'DRIFT')
        self.assertTrue(any('win rate' in r for r in drift['reasons']), drift)

    def deploy_existing(self, connection, a, ins):
        with self.connect() as db:
            mapping = db.execute('SELECT id FROM cfg_symbol_mappings LIMIT 1').fetchone()
        strat = self.ok(self.alice.post('/api/config/strategies', json={'code': 'EMA_DRIFT', 'name': 'EMA drift test'}), 201)
        ver = self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions",
                                      json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 5}}), 201)
        self.ok(self.bob.post(f"/api/config/strategy-versions/{ver['id']}/approve", json={'version': ver['version']}))
        dep = self.ok(self.alice.post('/api/config/deployments', json={'strategy_id': strat['id'], 'strategy_version_id': ver['id'], 'instrument_id': ins['id'],
                                                                       'account_id': a['id'], 'data_mapping_id': str(mapping['id'])}), 201)
        dep = self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/activate", json={'version': dep['version'], 'reason': 'paper test run'}))
        return strat, ver, dep


class Transport(unittest.TestCase):
    """brokers.mt5_call's classification: a route that is not reached → the next route; refused before acting → the
    next route; written and then silent → Lost (never another route); nothing reached → NotSent."""

    def run_call(self, transports):
        account = {'id': UUID(int=1), 'external_account_id': '1001', 'connection_settings': {'server_name': 'S'}}
        targets = [{**account, 'connection_settings': {'server_name': 'S', 'bridge': {'host': f'h{i}', 'port': 1, 'fingerprint': 'F'}},
                    'route': {'id': i, 'label': f'r{i}'}} for i in range(len(transports))]
        made = iter(transports)

        def transport(host, port, fp, timeout=10):
            t = next(made)
            if isinstance(t, Exception):
                raise t
            return t
        with patch.object(brokers, '_account', return_value=account), patch.object(brokers, 'mt5_targets', return_value=targets), \
                patch.object(brokers.store, 'use_credential', side_effect=lambda *a: {'password': 'p'}), \
                patch('corei_os_mini.account_routes.bridge_token', side_effect=lambda *a: {'token': 't'}), \
                patch('corei_os_mini.account_routes.record'), patch.object(brokers, 'BridgeTransport', transport), \
                patch.object(brokers, '_too_old', side_effect=lambda b, t: self.too_old):
            return brokers.mt5_call(UUID(int=1), 'test', 'trade', {'action': 'send'}, 'test')

    too_old = None

    def test_old_bridge_never_gets_an_order(self):
        brokers._versions.clear()
        pong = FakeTransport(b'{"t":"pong","version":"0.42.0"}\n')
        with patch.object(brokers, 'BridgeTransport', lambda *a, **k: pong):
            why = brokers._too_old({'host': 'h', 'port': 1, 'fingerprint': 'F'}, 't')
        self.assertTrue(why.startswith('BRIDGE_TOO_OLD'), why)
        self.assertEqual(pong.sent['mode'], 'ping', 'only a ping went to the old bridge')
        self.too_old = why
        with self.assertRaises(brokers.NotSent) as ctx:
            self.run_call([FakeTransport(b'{"t":"trade"}\n')])
        self.assertIn('BRIDGE_TOO_OLD', str(ctx.exception))

    def test_classification(self):
        from corei_os_mini.md.bridge_client import BridgeError
        self.assertEqual(self.run_call([BridgeError('BRIDGE_UNREACHABLE'), FakeTransport(b'{"t":"trade","results":[]}\n')])['via']['route'], 'r1')
        self.assertEqual(self.run_call([FakeTransport(b'{"t":"failed","error":"TERMINAL_BUSY"}\n'), FakeTransport(b'{"t":"trade"}\n')])['via']['route'], 'r1')
        with self.assertRaises(brokers.Lost):
            self.run_call([FakeTransport(None), FakeTransport(b'{"t":"trade"}\n')])
        with self.assertRaises(brokers.Lost):
            self.run_call([FakeTransport(b'')])
        with self.assertRaises(brokers.NotSent):
            self.run_call([BridgeError('BRIDGE_UNREACHABLE'), FakeTransport(b'{"t":"failed","error":"BRIDGE_TOKEN_REJECTED"}\n')])


class FakeTransport:
    def __init__(self, line):
        self.line, self.sent = line, None
        self.sock = type('S', (), {'settimeout': lambda self, t: None})()

    def send(self, message):
        self.sent = dict(message)

    def lines(self):
        if self.line is None:
            raise TimeoutError('timed out')
        if self.line:
            yield self.line

    def close(self):
        pass


class QuickStart(tt.Trading):
    test_paper_trade_end_to_end = None
    test_tickets_limits_and_unknown = None
    test_broker_mode_refused_and_loss_limit_stops = None
    test_backtest_no_look_ahead = None

    def test_one_step_paper_strategy(self):
        _connection, (a, _b, _c), ins = self.setup_accounts()
        self.start(self.plan(a, ins, 'EU_QS'))
        opts = self.ok(self.alice.get('/api/trading/quickstart'))
        src = opts['sources'][0]
        self.assertTrue(src['ready'])
        self.assertEqual((opts['strategies'], opts['deployments']), (0, 0))
        out = self.ok(self.alice.post('/api/trading/quickstart', json={'account_id': a['id'], 'broker_symbol': 'EURUSD', 'preset': 'EMA_FAST',
                                                                        'timeframe': 'M5'}), 201)
        self.assertTrue(out['activated'], out['steps'])
        self.assertEqual((out['deployment']['mode'], out['deployment']['status']), ('PAPER', 'ACTIVE'))
        self.assertEqual(out['version']['state'], 'APPROVED')
        self.assertIn('symbol mapping EURUSD → EURUSD', out['steps'])
        second = self.ok(self.alice.post('/api/trading/quickstart', json={'account_id': a['id'], 'broker_symbol': 'EURUSD', 'preset': 'RSI_REVERSION'}), 201)
        self.assertEqual(second['strategy']['code'], 'RSI_EURUSD_M5')
        self.assertNotIn('symbol mapping EURUSD → EURUSD', second['steps'], 'the mapping is reused')
        # The runtime now evaluates it: the deployment shows on Strategies › Runtime.
        start = NOW - timedelta(minutes=5 * 41)
        self.bars(a['id'], tt.series(40, False), start)
        self.quote(a['id'], 1.08000, 1.08010)
        self.assertEqual(tt.runtime.cycle(NOW)['deployments'], 2)
        self.assertEqual(len(self.ok(self.alice.get('/api/trading/runtime'))['items']), 2)


class EndToEnd(Execution):
    """The gaps closed in 0.45.2: working orders block a new decision, protective stops are placed and executed, broker
    exits are booked, stale prices refuse, an unexecuted decision is retried on the next bar."""
    test_real_orders_on_demo_every_path = None
    test_four_eyes_on_live = None
    test_risk_extras = None
    test_portfolio_extras = None
    test_optimise_walk_forward_and_drift = None

    def deploy_on(self, a, ins, **extra):
        with self.connect() as db:
            mapping = db.execute('SELECT id FROM cfg_symbol_mappings LIMIT 1').fetchone()
        strat = self.ok(self.alice.post('/api/config/strategies', json={'code': 'EMA_RA', 'name': 'EMA realign test'}), 201)
        ver = self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions",
                                      json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 5}}), 201)
        self.ok(self.bob.post(f"/api/config/strategy-versions/{ver['id']}/approve", json={'version': ver['version']}))
        dep = self.ok(self.alice.post('/api/config/deployments', json={'strategy_id': strat['id'], 'strategy_version_id': ver['id'], 'instrument_id': ins['id'],
                                                                       'account_id': a['id'], 'data_mapping_id': str(mapping['id']), **extra}), 201)
        dep = self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/activate", json={'version': dep['version'], 'reason': 'paper test run'}))
        return strat, ver, dep

    def test_stale_price_and_paper_stop(self):
        _c, a, _b, ins = self.real_account()
        stale = self.place(a, ins, 'stale-1', mode='PAPER', at=max(NOW, datetime.now(timezone.utc)) + timedelta(minutes=10))  # 10 min after the price was received
        self.assertTrue(any(r.startswith('STALE_PRICE') for r in stale['reasons']), stale['reasons'])
        o = self.place(a, ins, 'sl-1', mode='PAPER', stop_loss=Decimal('1.07900'), take_profit=Decimal('1.08300'))
        self.assertEqual(o['state'], 'FILLED')
        pos = self.ok(self.alice.get('/api/trading/portfolio/positions'))['items'][0]
        self.assertEqual((Decimal(pos['stop_loss']), Decimal(pos['take_profit'])), (Decimal('1.079'), Decimal('1.083')))
        with store.transaction('write') as db:
            self.assertEqual(oms.protect(db, NOW)['protective_exits'], 0, 'not touched yet')
        stop_at = NOW + timedelta(seconds=1)
        self.quote(a['id'], 1.07890, 1.07900, stop_at)
        with store.transaction('write') as db:
            self.assertEqual(oms.protect(db, stop_at)['protective_exits'], 1)
        self.assertEqual(self.ok(self.alice.get('/api/trading/portfolio/positions'))['items'], [])
        with self.connect() as db:
            src = db.execute("SELECT source, state FROM oms_orders ORDER BY created_at DESC LIMIT 1").fetchone()
        self.assertEqual((src['source'], src['state']), ('PROTECT', 'FILLED'))

    def test_saved_workspaces_are_per_user_and_reject_stale_saves(self):
        url = '/api/trading/workspaces'
        panels = [{'id': name} for name in ('market', 'intelligence', 'signals', 'strategy', 'risk', 'execution', 'portfolio', 'posttrade')]
        layouts = {'revision': 0, 'next_number': 4, 'active': 3,
                   'items': [{'number': number, 'name': '', 'mode': mode, 'timeframe': 'H1', 'panels': panels}
                             for number, mode in [(1, 'PAPER'), (2, 'DEMO'), (3, 'LIVE')]]}
        self.assertIsNone(self.ok(self.alice.get(url)))
        saved = self.ok(self.alice.put(url, json=layouts))
        self.assertEqual(saved['revision'], 1)
        self.assertEqual(self.ok(self.alice.get(url)), saved)
        self.assertIsNone(self.ok(self.bob.get(url)))
        self.ok(self.alice.put(url, json=layouts), 409)
        self.ok(self.alice.put(url, json={**saved, 'active': 7}), 422)
        saved = self.ok(self.alice.put(url, json={**saved, 'active': 2}))
        self.assertEqual((saved['revision'], saved['active']), (2, 2))
        # 0.70.0: a workspace keeps its chart: layout, links, studies, markers and drawings (prices as exact text).
        chart = {'layout': '2', 'link': {'symbol': True}, 'charts': [
            {'symbol': 'EURUSD', 'timeframe': 'M15', 'studies': [{'id': 's1', 'kind': 'EMA_TREND', 'params': {'fast': 9, 'slow': 21}}],
             'drawings': [{'id': 'd1', 'type': 'hline', 'points': [{'t': 1764000000, 'p': '1.08125'}]}]}, {'symbol': 'XAUUSD'}]}
        item = {**saved['items'][1], 'chart': chart}
        saved = self.ok(self.alice.put(url, json={**saved, 'items': [saved['items'][0], item, saved['items'][2]]}))
        kept = saved['items'][1]['chart']
        self.assertEqual((kept['layout'], kept['link']['symbol'], kept['link']['crosshair'], kept['charts'][1]['timeframe']), ('2', True, True, 'H1'))
        self.assertEqual(kept['charts'][0]['drawings'][0]['points'][0]['p'], '1.08125')
        bad = {**chart, 'charts': [{'drawings': [{'id': 'd', 'type': 'hline', 'points': [{'t': 1, 'p': 1.5}]}]}]}
        self.ok(self.alice.put(url, json={**saved, 'items': [saved['items'][0], {**item, 'chart': bad}, saved['items'][2]]}), 422)
        self.ok(self.alice.put(url, json={**saved, 'items': [saved['items'][0], {**item, 'chart': {'charts': [{}] * 5}}, saved['items'][2]]}), 422)
        # A desk's chart is the operator's own preference, checked against the same schema.
        pref = '/api/operator/prefs/corei-os-mini.desk-chart.00000000-0000-0000-0000-000000000001'
        self.ok(self.alice.put(pref, json={'value': chart}))
        self.assertEqual(self.ok(self.alice.get('/api/operator/prefs'))['corei-os-mini.desk-chart.00000000-0000-0000-0000-000000000001']['charts'][0]['studies'][0]['kind'], 'EMA_TREND')
        self.ok(self.alice.put(pref, json={'value': bad}), 422)

    def test_workspace_snapshot_keeps_paper_and_broker_demo_books_separate(self):
        _, a, _, ins = self.real_account()
        self.sending()
        paper = self.place(a, ins, 'workspaces-paper', mode='PAPER')
        demo = self.place(a, ins, 'workspaces-demo')
        execution.dispatch()
        root = f"/api/trading/workspaces/snapshot?account={a['id']}&instrument={ins['id']}&timeframe=H1&mode="
        paper_scope = self.ok(self.alice.get(root + 'PAPER'))
        demo_scope = self.ok(self.alice.get(root + 'DEMO'))
        self.assertEqual([order['id'] for order in paper_scope['orders']], [paper['id']])
        self.assertEqual([order['id'] for order in demo_scope['orders']], [demo['id']])
        self.assertIn('scope_error', self.ok(self.alice.get(root + 'LIVE')))
        self.assertEqual(paper_scope['decisions'], [])
        self.assertEqual(demo_scope['decisions'], [])

    def test_internal_reconciliation_finds_fill_without_position(self):
        _, a, _, ins = self.real_account()
        self.sending()
        order = self.place(a, ins, 'orphan-fill')
        execution.dispatch()
        self.assertEqual(self.order(order['id'])['state'], 'FILLED')
        with self.connect() as db:
            db.execute('DELETE FROM pf_positions WHERE account_id=%s', (a['id'],))
        run = posttrade.reconcile(a['id'], broker=False)
        self.assertEqual(run['status'], 'BREAKS')
        self.assertEqual(run['detail']['broker_read'], 'NOT_REQUESTED')
        items = self.ok(self.alice.get(f"/api/trading/posttrade/breaks?account_id={a['id']}"))['items']
        self.assertEqual([(b['kind'], b['corei_value'], b['broker_value']) for b in items],
                         [('INTERNAL_POSITION', '0', '0.1')])

    def test_working_order_blocks_and_broker_stop_is_booked(self):
        connection, a, _b, ins = self.real_account()
        self.sending()
        o = self.place(a, ins, 'buy-sl', stop_loss=Decimal('1.07500'))
        execution.dispatch()
        self.assertEqual(self.order(o['id'])['state'], 'FILLED')
        self.assertEqual(self.broker.sends, 1)
        # The broker closes the position on its stop-loss: a deal with COREI's magic, no COREI tag.
        self.broker.ticket += 1
        self.broker.deals.append({'ticket': self.broker.ticket, 'order': 1, 'symbol': 'EURUSD', 'side': 'SELL', 'entry': 'OUT', 'volume': '0.1', 'price': '1.07500',
                                  'commission': '-0.7', 'swap': '0', 'fee': '0', 'profit': '-50.2', 'time': datetime.now(UTC).isoformat(), 'comment': '[sl 1.07500]',
                                  'magic': MAGIC, 'position_id': 777, 'reason': 'SL'})
        run = self.ok(self.alice.post(f"/api/trading/posttrade/reconcile/{a['id']}"))
        self.assertEqual(run['status'], 'MATCHED', run)
        self.assertEqual(self.ok(self.alice.get('/api/trading/portfolio/positions'))['items'], [], 'COREI closed the position with the broker')
        with self.connect() as db:
            ex = db.execute("SELECT o.source, o.state, f.broker_deal_id FROM oms_orders o JOIN oms_fills f ON f.order_id=o.id WHERE o.source='PROTECT'").fetchone()
        self.assertEqual((ex['source'], ex['state'], ex['broker_deal_id']), ('PROTECT', 'FILLED', str(self.broker.ticket)))
        # Booked once: the next read changes nothing.
        self.ok(self.alice.post(f"/api/trading/posttrade/reconcile/{a['id']}"))
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM oms_orders WHERE source='PROTECT'").fetchone()['n'], 1)

    @patch('corei_os_mini.md.markets.is_open', return_value=True)   # not about market hours; must not depend on the wall clock
    def test_realign_and_working_order_rule(self, _open):
        connection, a, _b, ins = self.real_account()
        self.start(self.plan(a, ins, 'EU_RA'))
        strat, ver, dep = self.deploy_on(a, ins, sizing={'method': 'FIXED_QTY', 'quantity': '0.10'}, protect={'stop_atr': '2', 'take_atr': '3'})
        start = NOW - timedelta(minutes=5 * 41)
        self.bars(a['id'], tt.series(40, False), start)
        tt.runtime.cycle(NOW)
        kill = self.ok(self.alice.post('/api/trading/risk/kill-switches', json={'scope': 'STRATEGY', 'target_id': strat['id'], 'reason': 'hold for a moment'}), 201)
        self.bars(a['id'], tt.series(41, True)[40:], start + timedelta(minutes=5 * 40))
        tt.runtime.cycle(NOW)
        first = self.ok(self.alice.get('/api/trading/signals'))['items'][0]
        self.assertEqual((first['side'], first['state']), ('BUY', 'REJECTED'))
        self.ok(self.alice.post(f"/api/trading/risk/kill-switches/{kill['id']}/release", json={'reason': 'go on now'}))
        last = tt.series(41, True)[-1]
        self.bars(a['id'], [last + 0.0010], start + timedelta(minutes=5 * 41))  # the next bar: still long, no new cross
        self.assertEqual(tt.runtime.cycle(NOW)['signals'], 0, 'an open bar cannot retry a refused signal')
        realign_at = NOW + timedelta(minutes=5)
        self.quote(a['id'], 1.08000, 1.08010, realign_at)
        out = tt.runtime.cycle(realign_at)
        self.assertEqual((out['signals'], out['orders']), (1, 1), out)
        sig = self.ok(self.alice.get('/api/trading/signals'))['items'][0]
        self.assertTrue(sig['explanation'][0].startswith('REALIGN'), sig['explanation'])
        self.assertEqual(sig['state'], 'ACTED')
        orders = self.ok(self.alice.get('/api/trading/orders'))['items']
        self.assertEqual((orders[0]['source'], orders[0]['state']), ('REALIGN', 'FILLED'))
        self.assertIsNotNone(orders[0]['stop_loss'], 'the protective stop from the deployment rides on the order')
        self.assertLess(Decimal(orders[0]['stop_loss']), Decimal(orders[0]['avg_fill_price']))
        # Executed: no further realign on the next bar.
        self.bars(a['id'], [last + 0.0015], start + timedelta(minutes=5 * 42))
        self.assertEqual(tt.runtime.cycle(realign_at + timedelta(minutes=5))['signals'], 0)
        # A working order of the deployment blocks the next decision.
        with self.connect() as db:
            db.execute("UPDATE oms_orders SET state='UNKNOWN' WHERE id=%s", (UUID(orders[0]['id']),))
        self.quote(a['id'], 1.08000, 1.08010)
        manual = self.ok(self.alice.post('/api/trading/signals', json={'deployment_id': dep['id'], 'side': 'SELL', 'reason': 'test the working rule'}), 201)
        self.assertIn('WORKING_ORDER', ' '.join(manual['signal']['reasons']))
