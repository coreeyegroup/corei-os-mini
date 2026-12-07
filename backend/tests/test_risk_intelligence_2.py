"""Risk intelligence part 2 (1.29.0): adaptive limits (tighten only), live utilisation of instrument-scope limits,
order-book depth share at the gate, custom risk graphs enforced (ENFORCE refuses, ADVISORY warns), SPAN-style F&O
margin (Black-76 in Decimal, 16 scenarios, short straddle vs long straddle), Monte Carlo VaR (seeded, reproducible),
correlation-aware sizing factor."""
from __future__ import annotations

import importlib
import importlib.util
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
from corei_os_mini.riskintel import monitor  # noqa: E402

UTC = timezone.utc


class RiskIntelligenceTwo(tt.Trading):
    def book(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        self.start(self.plan(a, instrument, 'EU_R2'))
        self.quote(a['id'], 1.08000, 1.08010, datetime.now(UTC))
        return a, instrument

    def ticket(self, a, instrument, key, side='BUY', qty='0.05', **extra):
        return self.ok(self.alice.post('/api/trading/orders', json={'account_id': a['id'], 'instrument_id': instrument['id'], 'side': side,
                                                                   'quantity': qty, 'ticket_key': f'ticket-{key}', **extra}), 201)

    def limit(self, a, kind, value, **extra):
        return self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': a['id'], 'kind': kind, 'value': value,
                                                                        'reason': 'test limit', **extra}), 201)

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_adaptive_limit_tightens_and_never_loosens(self, _open):
        a, ins = self.book()
        soft = self.limit(a, 'MAX_ORDER_NOTIONAL', '1', hard=False)
        o = self.ticket(a, ins, 'ad-0001')
        with self.connect() as db:
            warn = db.execute('SELECT inputs FROM risk_decisions WHERE order_id=%s', (UUID(o['id']),)).fetchone()['inputs']['soft_warnings'][0]
        value = Decimal(re.search(r'order value ([0-9.E+-]+) >', warn).group(1))   # value of a 0.05 order
        self.ok(self.alice.delete(f"/api/trading/risk/limits/{soft['id']}", params={'reason': 'replace with adaptive'}), 204)
        self.limit(a, 'MAX_ORDER_NOTIONAL', str(value * Decimal('1.5')), adaptive={'on': True, 'floor': '0.5'})
        with patch('corei_os_mini.riskintel.adaptive.ratio', return_value=(Decimal(2), 'ok')):   # volatility doubled
            hot = self.ticket(a, ins, 'ad-0002')
        self.assertTrue(hot['reasons'][0].startswith('MAX_ORDER_NOTIONAL'), hot['reasons'])
        with self.connect() as db:
            d = db.execute('SELECT inputs FROM risk_decisions WHERE order_id=%s', (UUID(hot['id']),)).fetchone()['inputs']
        self.assertEqual(d['adaptive']['MAX_ORDER_NOTIONAL']['factor'], '0.5')
        with patch('corei_os_mini.riskintel.adaptive.ratio', return_value=(Decimal('0.5'), 'ok')):   # calm market
            self.assertEqual(self.ticket(a, ins, 'ad-0003')['state'], 'FILLED', 'within the set limit')
            big = self.ticket(a, ins, 'ad-0004', qty='0.1')   # twice the value: above the set limit
        self.assertTrue(big['reasons'][0].startswith('MAX_ORDER_NOTIONAL'), 'a calm market never loosens the limit')

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_instrument_scope_utilisation_is_live(self, _open):
        a, ins = self.book()
        self.assertEqual(self.ticket(a, ins, 'us-0001')['state'], 'FILLED')
        self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'INSTRUMENT', 'target_id': ins['id'], 'kind': 'MAX_POSITION_QTY', 'value': '0.2',
                                                                 'reason': 'instrument cap'}), 201)
        out = monitor.tick('test')
        self.assertEqual(out['errors'], [], out)
        rows = [u for u in self.ok(self.alice.get('/api/trading/risk/utilisation'))['items'] if u['scope'] == 'INSTRUMENT']
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual((rows[0]['kind'], Decimal(rows[0]['pct']), rows[0]['account_id']), ('MAX_POSITION_QTY', Decimal('25'), a['id']))
        # A limit approached at a crawl: the time to breach is "not on this pace", never an overflow (seen live on 1.28.0).
        with self.connect() as db:
            db.execute("UPDATE risk_utilisation SET value = value - 0.000000000001, at = now() - interval '1 minute' WHERE scope='INSTRUMENT'")
        again = monitor.tick('test')
        self.assertEqual(again['errors'], [], again)
        row = next(u for u in self.ok(self.alice.get('/api/trading/risk/utilisation'))['items'] if u['scope'] == 'INSTRUMENT')
        self.assertIsNone(row['projection_minutes'])

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_depth_share_limit(self, _open):
        a, ins = self.book()
        self.limit(a, 'MAX_DEPTH_SHARE_PCT', '50')
        none = self.ticket(a, ins, 'dp-0001')
        self.assertTrue(none['reasons'][0].startswith('DEPTH_UNAVAILABLE'), none['reasons'])
        with self.connect() as db:
            cs = Decimal(db.execute('SELECT contract_size FROM cfg_instruments WHERE id=%s', (ins['id'],)).fetchone()['contract_size'] or 1)
        unit = Decimal('0.01') * cs   # units in 0.01 lot
        self.ok(self.alice.post('/api/trading/risk/depth', json={'account_id': a['id'], 'broker_symbol': 'EURUSD',
                                                                'bids': [['1.08000', str(unit * 4)]], 'asks': [['1.08010', str(unit * 4)], ['1.08020', str(unit * 4)]]}), 201)
        big = self.ticket(a, ins, 'dp-0002', qty='0.05')   # 5 of 8 visible = 62.5%
        self.assertTrue(big['reasons'][0].startswith('MAX_DEPTH_SHARE_PCT'), big['reasons'])
        small = self.ticket(a, ins, 'dp-0003', qty='0.03')  # 37.5%
        self.assertEqual(small['state'], 'FILLED', small.get('reasons'))
        view = self.ok(self.alice.get('/api/trading/risk/depth'))['items']
        self.assertEqual(view[0]['exit_walk']['levels'], 1, 'a long exits into the bids')

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_custom_risk_graph_enforced_and_advisory(self, _open):
        from corei_os_mini.calc.run import definition_hash
        a, ins = self.book()
        g = {'purpose': 'RISK_CHECK', 'nodes': [{'id': 'bars', 'type': 'source.bars'},
                                                {'id': 'f', 'type': 'math.expression', 'params': {'inputs': 'c', 'expression': 'c > 0', 'output': 'true/false'}},
                                                {'id': 'out', 'type': 'output.risk_check', 'params': {'reason': 'desk rule: no new risk'}}],
             'edges': [{'from': 'bars.close', 'to': 'f.c'}, {'from': 'f.out', 'to': 'out.refuse'}]}
        with self.connect() as db:
            gid = db.execute("INSERT INTO calc_graphs(code, name, purpose, created_by) VALUES ('DESK_RULE', 'Desk rule', 'RISK_CHECK', 'alice') RETURNING id").fetchone()['id']
            db.execute("INSERT INTO calc_graph_versions(graph_id, version, status, definition, hash, created_by, approved_by, approved_at) "
                       "VALUES (%s, 1, 'APPROVED', %s, %s, 'alice', 'bob', now())", (gid, __import__('json').dumps(g), definition_hash(g)))
        why = {'reason': 'enforce the desk rule'}
        self.ok(self.alice.post('/api/calc/bindings', json={'kind': 'RISK_CHECK', 'target': 'NOT_A_TARGET', 'code': 'DESK_RULE', **why}), 404)
        b = self.ok(self.alice.post('/api/calc/bindings', json={'kind': 'RISK_CHECK', 'target': a['id'], 'code': 'DESK_RULE', 'timeframe': 'M5', **why}), 201)
        refused = self.ticket(a, ins, 'rg-0001')
        self.assertTrue(refused['reasons'][0].startswith('CUSTOM_RISK_CHECK'), refused['reasons'])
        self.ok(self.alice.delete(f"/api/calc/bindings/{b['id']}", params={'reason': 'switch to advisory'}))
        self.ok(self.alice.post('/api/calc/bindings', json={'kind': 'RISK_CHECK', 'target': 'FIRM', 'code': 'DESK_RULE', 'mode': 'ADVISORY', **why}), 201)
        o = self.ticket(a, ins, 'rg-0002')
        self.assertEqual(o['state'], 'FILLED', 'advisory only warns')
        with self.connect() as db:
            d = db.execute('SELECT inputs FROM risk_decisions WHERE order_id=%s', (UUID(o['id']),)).fetchone()['inputs']
        self.assertTrue(d['soft_warnings'][0].startswith('CUSTOM_RISK_CHECK'), d)
        self.assertEqual(d['risk_graphs'][0]['mode'], 'ADVISORY')
        reduce = self.ticket(a, ins, 'rg-0003', side='SELL', qty='0.01')
        self.assertEqual(reduce['state'], 'FILLED')

    def test_span_and_models_endpoints(self):
        a, _ins = self.book()
        r = self.ok(self.alice.get('/api/trading/risk/span', params={'account_id': a['id']}))
        self.assertIn('NIFTY', {p['underlying'] for p in r['params']})
        self.assertEqual((r['margin']['total'], r['margin']['underlyings']), ('0.00', []))
        self.ok(self.alice.put('/api/trading/risk/span/params', json={'underlying': 'NIFTY', 'price_scan_pct': '5.5', 'vol_scan_pct': '4',
                                                                     'short_option_min_pct': '3', 'exposure_pct': '2', 'source': 'NSE file 2026-12-07',
                                                                     'reason': 'load the exchange values'}))
        nifty = next(p for p in self.ok(self.alice.get('/api/trading/risk/span'))['params'] if p['underlying'] == 'NIFTY')
        self.assertEqual((Decimal(nifty['price_scan_pct']), nifty['source'], nifty['version']), (Decimal('5.5'), 'NSE file 2026-12-07', 2))
        m = self.ok(self.alice.post('/api/trading/risk/models', json={'kind': 'MONTE_CARLO', 'account_id': a['id']}))
        self.assertEqual(m['error'], 'no open positions to model')
        c = self.ok(self.alice.get('/api/trading/risk/correlation', params={'account_id': a['id']}))
        self.assertEqual(c['note'], 'no open positions')


for _name in [n for n in dir(tt.Trading) if n.startswith('test_')]:   # run only this file's tests, not the inherited ones
    if _name not in RiskIntelligenceTwo.__dict__:
        setattr(RiskIntelligenceTwo, _name, None)


def test_black76_decimal_matches_the_float_model():
    from corei_os_mini.fno.option_math import black76 as f_b76
    from corei_os_mini.riskintel.span import black76
    for kind, f, k, t, v in (('CE', 24000, 24200, 0.05, 0.15), ('PE', 24000, 23500, 0.02, 0.22), ('CE', 51000, 50000, 0.1, 0.18)):
        dec = black76(kind, Decimal(f), Decimal(k), Decimal(str(t)), Decimal(str(v)))
        assert abs(float(dec) - f_b76(kind, f, k, t, v)) < 0.01 * max(1.0, f_b76(kind, f, k, t, v)) / 100, (kind, dec)


def test_span_short_straddle_needs_more_than_long_straddle():
    from corei_os_mini.riskintel import span
    ce = {'id': 'ce', 'symbol': 'NIFTY24000CE', 'asset_class': 'OPTION', 'underlying': 'NIFTY', 'quote_currency': 'INR', 'contract_size': Decimal(65),
          'option_type': 'CE', 'strike': Decimal(24000), 'expiry': date.today() + timedelta(days=7)}
    pe = {**ce, 'id': 'pe', 'symbol': 'NIFTY24000PE', 'option_type': 'PE'}
    fut = {**ce, 'id': 'fut', 'symbol': 'NIFTYFUT', 'asset_class': 'FUTURE', 'option_type': '', 'strike': None}
    params = {'underlying': 'NIFTY', 'price_scan_pct': Decimal(6), 'vol_scan_pct': Decimal(4), 'short_option_min_pct': Decimal(3), 'exposure_pct': Decimal(2),
              'extreme_multiple': Decimal(2), 'extreme_cover': Decimal('0.35'), 'default_vol_pct': Decimal(14), 'source': 'ILLUSTRATIVE', 'version': 1}
    book = {'ce': ce, 'pe': pe, 'fut': fut}

    def margin(positions):
        with patch.object(span.portfolio, 'positions', return_value=[{'instrument_id': i, 'quantity': q} for i, q in positions]), \
             patch.object(span, 'instrument', side_effect=lambda db, iid: book[str(iid)]), patch.object(span, '_param', return_value=params), \
             patch.object(span, '_market', return_value=(Decimal(24000), Decimal('0.14'), 'test')):
            return span.compute(None, 'acc', 'PAPER')
    short = margin([('ce', Decimal(-1)), ('pe', Decimal(-1))])
    long_ = margin([('ce', Decimal(1)), ('pe', Decimal(1))])
    hedged = margin([('fut', Decimal(1)), ('ce', Decimal(-1))])   # covered call
    naked = margin([('fut', Decimal(1))])
    assert short['complete'] and len(short['underlyings'][0]['scenarios']) == 16
    assert Decimal(short['total']) > Decimal(long_['total']) * 3, (short['total'], long_['total'])
    assert Decimal(hedged['underlyings'][0]['scan_risk']) < Decimal(naked['underlyings'][0]['scan_risk']), 'a covered call needs less than the future alone'
    assert Decimal(naked['underlyings'][0]['scan_risk']) == (Decimal(24000) * Decimal('0.06') * 65).quantize(Decimal('0.01')), 'a future loses the full scan'


def test_monte_carlo_is_seeded_and_sensible():
    from corei_os_mini.riskintel import models
    base = datetime(2026, 1, 1, tzinfo=UTC)
    times = [base + timedelta(days=i) for i in range(200)]
    ra = {t: Decimal(((i * 37) % 21) - 10) / 1000 for i, t in enumerate(times)}
    rb = {t: Decimal(((i * 53) % 17) - 8) / 1000 for i, t in enumerate(times)}
    book = [{'instrument_id': 'a', 'value': Decimal(100000)}, {'instrument_id': 'b', 'value': Decimal(-50000)}]
    pnl = [Decimal(100000) * ra[t] - Decimal(50000) * rb[t] for t in times]
    s = {'book': book, 'rets': {'a': ra, 'b': rb}, 'times': times, 'pnl': pnl}
    one = models.monte_carlo(s, Decimal(99), 2000, 11)
    two = models.monte_carlo(s, Decimal(99), 2000, 11)
    assert one == two, 'seeded: the same figure every time'
    mc, hist = Decimal(one['mc_var']), Decimal(one['historical_var'])
    assert mc > 0 and hist / 2 < mc < hist * 2, one
    fat = models.monte_carlo(s, Decimal(99), 2000, 11, 'STUDENT_T', 4)
    assert Decimal(fat['mc_es']) > 0 and fat['distribution'] == 'STUDENT_T'


def test_correlation_factor_cuts_doubling_up_and_never_enlarges():
    from corei_os_mini.riskintel import correlation
    base = datetime(2026, 1, 1, tzinfo=UTC)
    times = [base + timedelta(days=i) for i in range(60)]
    x = [Decimal(((i * 37) % 21) - 10) / 1000 for i in range(60)]
    series = {'new': x, 'held': [v * Decimal('0.9') + Decimal('0.0001') for v in x]}
    held = [{'instrument_id': 'held', 'value': Decimal(1000), 'symbol': 'H'}]
    cfg = {'correlation_sizing': {'on': True, 'strength': '0.5', 'floor': '0.25', 'min_corr': '0.3'}}
    with patch.object(correlation.settings, 'get', return_value=cfg), patch('corei_os_mini.trading.var._book', return_value=held), \
         patch.object(correlation, '_aligned', return_value=(series, 60, [])):
        same, info = correlation.factor(None, 'acc', 'new', 'BUY')
        hedge, _ = correlation.factor(None, 'acc', 'new', 'SELL')
    assert Decimal('0.49') < same < Decimal('0.51'), info
    assert hedge == 1, 'a hedge is not enlarged'
    assert times
