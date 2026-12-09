"""Indian F&O and option chain intelligence (release 0.88.0).

Evidence for: Black-76 put-call parity, IV round trip and greek signs; the parity forward; Upstox contract entries (date and
epoch expiries, tick in paise) and chain payloads normalised; COREI IV recovered from model prices and a wrong broker IV
flagged; max pain against brute force, PCR, walls, build-up labels, unusual volume, the gamma map's sign convention (naive
vs FII + Pro from participant OI), the gamma flip between two regimes, the OC score's components and the report card from
stored history; dated rules (NIFTY lot 75 → 65 across the January 2026 expiries, NSE weekly expiry Thursday → Tuesday from
1 Sep 2025), adding a rule (audited, duplicates refused); the participant-wise OI file parsed and stored; pre-trade guards
(whole lots, freeze quantity, expiry-day cut-off and margin note, reducing never blocked) inside risk.check; the chain read
throttled and stored append-only; the API; and the engine's oc_score taken only from reads made before each bar.
0.89.0: the strategy builder (exact expiry payoff, breakevens, max profit/loss or unlimited, net premium, model curve, PoP,
cone), per-indicator report cards, India VIX on a read and the term structure across expiries.
"""
from __future__ import annotations

import importlib
import importlib.util
import math
import unittest
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException

from corei_os_mini.fno import chain, guards, oc_intel, option_math as om, participants, payoff as po, rules

tmd = importlib.import_module('test_market_data') if importlib.util.find_spec('test_market_data') else importlib.import_module('tests.test_market_data')
UTC = timezone.utc
NOW = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)          # Tuesday 11:30 IST
EXPIRY = date(2026, 12, 8)


def payload(spot=26000.0, vol=0.14, strikes=range(25500, 26550, 50), oi_ce=None, oi_pe=None, broker_iv=None, now=NOW, expiry=EXPIRY):
    """An Upstox-shaped chain priced with Black-76 at one volatility (forward = spot)."""
    t = om.year_fraction(now, expiry)
    out = []
    for k in strikes:
        side = {}
        for kind, key in (('CE', 'call_options'), ('PE', 'put_options')):
            p = round(om.black76(kind, spot, k, t, vol), 2)
            oi = (oi_ce or {}).get(k, 1000) if kind == 'CE' else (oi_pe or {}).get(k, 1000)
            side[key] = {'instrument_key': f'NSE_FO|{k}{kind}', 'market_data': {'ltp': p, 'bid_price': round(p - 0.05, 2), 'ask_price': round(p + 0.05, 2),
                                                                            'volume': 500, 'oi': oi, 'prev_oi': oi, 'close_price': p},
                         'option_greeks': {'iv': (broker_iv or {}).get((k, kind), vol * 100), 'delta': None, 'gamma': None, 'theta': None, 'vega': None}}
        out.append({'expiry': expiry.isoformat(), 'strike_price': k, 'underlying_spot_price': spot, 'pcr': 1.0, **side})
    return out


class Pure(unittest.TestCase):
    def test_black76_parity_iv_and_greeks(self):
        f, k, t, v = 26000.0, 26200.0, 7 / 365, 0.15
        c, p = om.black76('CE', f, k, t, v), om.black76('PE', f, k, t, v)
        self.assertAlmostEqual(c - p, f - k, places=6, msg='put-call parity on the forward')
        self.assertAlmostEqual(om.implied_vol('CE', c, f, k, t), v, places=5)
        self.assertAlmostEqual(om.implied_vol('PE', p, f, k, t), v, places=5)
        self.assertIsNone(om.implied_vol('CE', 0.01, f, 20000.0, t), 'below intrinsic: no IV')
        g = om.greeks('CE', f, k, t, v)
        self.assertTrue(0 < g['delta'] < 0.5 and g['gamma'] > 0 and g['theta'] < 0 and g['vega'] > 0, g)
        self.assertAlmostEqual(om.greeks('PE', f, k, t, v)['delta'], g['delta'] - 1, places=9)
        self.assertAlmostEqual(om.forward_from_parity([{'strike': 26000.0, 'ce_mid': 150.0, 'pe_mid': 110.0}], 25990.0, t), 26040.0, places=6)
        self.assertGreater(om.year_fraction(datetime(2026, 12, 8, 9, 59, tzinfo=UTC), EXPIRY), 0, 'expiry day: still a small positive time')

    def test_contract_master_entries(self):
        items = [{'name': 'NIFTY', 'segment': 'NSE_FO', 'exchange': 'NSE', 'expiry': '2026-12-08', 'instrument_key': 'NSE_FO|1', 'trading_symbol': 'NIFTY 26000 CE 08 DEC 26',
                  'tick_size': 5, 'lot_size': 65, 'instrument_type': 'CE', 'freeze_quantity': 1800, 'underlying_key': 'NSE_INDEX|Nifty 50', 'underlying_type': 'INDEX',
                  'underlying_symbol': 'NIFTY', 'strike_price': 26000, 'minimum_lot': 65, 'weekly': True},
                 {'segment': 'NSE_FO', 'exchange': 'NSE', 'expiry': 1798741799000, 'instrument_type': 'FUT', 'underlying_symbol': 'NIFTY', 'instrument_key': 'NSE_FO|2',
                  'lot_size': 65, 'freeze_quantity': 1800.0, 'underlying_key': 'NSE_INDEX|Nifty 50', 'tick_size': 10.0, 'strike_price': 0.0},
                 {'segment': 'NSE_EQ', 'instrument_type': 'EQ', 'instrument_key': 'NSE_EQ|X', 'lot_size': 1}]
        rows = rules.parse_contracts(items, 'UPSTOX', date(2026, 12, 1))
        self.assertEqual([(r['instrument_type'], r['underlying'], r['strike'], r['tick_size']) for r in rows],
                         [('CE', 'NIFTY', Decimal('26000'), Decimal('0.05')), ('FUT', 'NIFTY', None, Decimal('0.1'))], 'ticks are paise in Upstox files')
        self.assertEqual(rows[1]['expiry'], date(2026, 12, 31))

    def test_chain_normalised_and_corei_greeks(self):
        rows, spot = chain.normalize_upstox(payload(broker_iv={(26000, 'CE'): 25.0}))
        self.assertEqual((len(rows), spot), (21, 26000.0))
        meta = chain.enrich(rows, spot, EXPIRY, NOW, r=0.0)
        self.assertAlmostEqual(meta['forward'], 26000.0, delta=1.0, msg='forward from put-call parity')
        atm = next(x for x in rows if x['strike'] == 26000.0)
        self.assertAlmostEqual(atm['ce']['corei']['iv'], 14.0, delta=0.3, msg='COREI recovers the volatility the prices were made with')
        self.assertTrue(atm['ce']['diverge'] and not atm['pe']['diverge'], 'a broker IV 11 points off is flagged')
        self.assertEqual(meta['iv_diverging'], 1)
        self.assertEqual(atm['ce']['ltp'], str(payload()[10]['call_options']['market_data']['ltp']), 'prices kept as sent')

    def chain_rows(self, **kw):
        rows, spot = chain.normalize_upstox(payload(**kw))
        meta = chain.enrich(rows, spot, EXPIRY, NOW, r=0.0)
        return rows, spot, meta

    def test_positioning_volatility_gamma_and_score(self):
        oi_ce = {26300: 90000, 26400: 40000}
        oi_pe = {25700: 80000, 25800: 60000, 26000: 30000}
        rows, spot, meta = self.chain_rows(oi_ce=oi_ce, oi_pe=oi_pe)
        spec = {'lot_size': Decimal('65'), 'freeze_qty': Decimal('1800')}
        out = oc_intel.analyse(rows, spot, meta, EXPIRY, NOW, spec=spec)
        m = out['metrics']
        brute = min((sum(oc_intel._oi(x['ce']) * max(0, k['strike'] - x['strike']) + oc_intel._oi(x['pe']) * max(0, x['strike'] - k['strike']) for x in rows), k['strike']) for k in rows)[1]
        self.assertEqual(m['max_pain'], brute)
        self.assertEqual((m['call_wall'], m['put_wall']), (26300.0, 25700.0))
        self.assertAlmostEqual(m['pcr_oi'], sum(oc_intel._oi(x['pe']) for x in rows) / sum(oc_intel._oi(x['ce']) for x in rows), places=3)
        self.assertAlmostEqual(m['atm_iv'], 14.0, delta=0.3)
        self.assertAlmostEqual(m['move_1sd'], 26000 * 0.14 * math.sqrt(om.year_fraction(NOW, EXPIRY)), delta=10)
        self.assertEqual(out['gamma']['convention'], 'NAIVE')
        self.assertIn(m['gamma_regime'], ('DAMPENING', 'AMPLIFYING'))
        keys = {c['key'] for c in out['components']}
        self.assertTrue({'positioning', 'room'} <= keys, keys)
        self.assertGreater(next(c['value'] for c in out['components'] if c['key'] == 'positioning'), 0, 'more put writing near the money: supportive')
        self.assertEqual(out['score'], round(sum(c['value'] for c in out['components']) / len(out['components']), 1))
        self.assertGreaterEqual(out['quality']['score'], 90)
        # participants flip the sign convention: FII + Pro net short calls and long puts
        part = [{'participant': p, 'trade_date': date(2026, 11, 30), 'fut_index_long': 10, 'fut_index_short': 50, 'opt_index_call_long': 10, 'opt_index_call_short': 900,
                 'opt_index_put_long': 900, 'opt_index_put_short': 10} for p in ('FII', 'PRO')]
        p2 = oc_intel.analyse(rows, spot, meta, EXPIRY, NOW, spec=spec, participants=part)
        self.assertEqual((p2['gamma']['convention'], p2['gamma']['sign_calls'], p2['gamma']['sign_puts']), ('PARTICIPANTS', -1, 1))
        self.assertEqual(p2['metrics']['gex_total'], -out['metrics']['gex_total'], 'both signs flip: the total flips')
        self.assertIn('participants', {c['key'] for c in p2['components']})

    def test_gamma_flip_between_regimes(self):
        # calls OI below the spot, puts OI above: total gamma changes sign between them
        rows, spot, meta = self.chain_rows(oi_ce={25700: 200000}, oi_pe={26300: 200000})
        out = oc_intel.analyse(rows, spot, meta, EXPIRY, NOW, spec={'lot_size': 65})
        self.assertIsNotNone(out['metrics']['gamma_flip'])
        self.assertTrue(25700 < out['metrics']['gamma_flip'] < 26300, out['metrics']['gamma_flip'])

    def test_buildup_labels_and_unusual(self):
        self.assertEqual([oc_intel.buildup(*x) for x in ((3, 5), (-3, 5), (3, -5), (-3, -5), (0.5, 5), (3, 1))],
                         ['LONG_BUILDUP', 'SHORT_BUILDUP', 'SHORT_COVERING', 'LONG_UNWINDING', None, None])
        rows, spot, meta = self.chain_rows()
        prev = [dict(x, ce=dict(x['ce']), pe=dict(x['pe'])) for x in rows]
        x = next(r for r in rows if r['strike'] == 26100.0)
        x['ce']['oi'] = 1500                                   # +50% OI
        x['ce']['ltp'] = x['ce']['bid'] = x['ce']['ask'] = str(round(float(x['ce']['ltp']) * 0.8, 2))   # premium down 20%: writers adding
        x['pe']['volume'] = 99000
        out = oc_intel.analyse(rows, spot, meta, EXPIRY, NOW, prev_rows=prev, spec={'lot_size': 65})
        self.assertEqual([(b['strike'], b['side'], b['tag']) for b in out['buildups']], [(26100.0, 'CE', 'SHORT_BUILDUP')])
        self.assertEqual(next(c['value'] for c in out['components'] if c['key'] == 'buildup'), -100.0, 'call writing near the money is bearish')
        self.assertEqual([(u['strike'], u['side']) for u in out['unusual']], [(26100.0, 'PE')])

    def test_report_card(self):
        t0 = NOW - timedelta(days=12)
        hist = []
        for d in range(11):
            spot = 26000 + d * 10
            hist.append({'taken_at': t0 + timedelta(days=d), 'spot': Decimal(spot), 'metrics': {'call_wall': 26500, 'put_wall': 25500, 'score': 40, 'max_pain': None}})
        rc = oc_intel.report_card(hist, NOW)
        self.assertEqual(rc['walls_held'], {'rate': 100.0, 'n': 10})
        self.assertEqual(rc['score_direction'], {'rate': 100.0, 'n': 10})


class Builder(unittest.TestCase):
    def setUp(self):
        self.rows, self.spot = chain.normalize_upstox(payload())
        self.meta = chain.enrich(self.rows, self.spot, EXPIRY, NOW, r=0.0)

    def run_(self, legs, **kw):
        return po.payoff(self.rows, self.spot, self.meta['forward'], EXPIRY, NOW, legs, Decimal('65'), atm_iv=14.0, **kw)

    def test_short_straddle_exact(self):
        legs = [{'kind': t, 'side': 'SELL', 'strike': '26000', 'lots': 1} for t in ('CE', 'PE')]
        o = self.run_(legs)
        prem = sum(po._mid(next(r for r in self.rows if r['strike'] == 26000.0)[k]) for k in ('ce', 'pe'))
        self.assertEqual(o['net_premium'], str((prem * 65).quantize(Decimal('0.01'))))
        self.assertEqual(o['breakevens'], [str((Decimal('26000') - prem).quantize(Decimal('0.01'))), str((Decimal('26000') + prem).quantize(Decimal('0.01')))])
        self.assertEqual((o['max_profit'], o['max_loss'], o['premium_side']), (o['net_premium'], 'UNLIMITED', 'CREDIT'))
        self.assertTrue(40 < o['pop'] < 75, o['pop'])
        self.assertEqual(o['model']['pop'], 'model')
        self.assertEqual(next(c for c in o['curve'] if c['s'] == '26000')['expiry'], o['net_premium'], 'at the strike both legs expire worthless')

    def test_debit_spread_bounded_and_dated_curve(self):
        legs = [{'kind': 'CE', 'side': 'BUY', 'strike': '26000', 'lots': 2}, {'kind': 'CE', 'side': 'SELL', 'strike': '26200', 'lots': 2}]
        o = self.run_(legs, days_forward=3, iv_shift=2)
        debit = -Decimal(o['net_premium'])
        self.assertEqual(Decimal(o['max_loss']), -debit)
        self.assertEqual(Decimal(o['max_profit']), Decimal('200') * 130 - debit)
        self.assertEqual(len(o['breakevens']), 1)
        mid = min(o['curve'], key=lambda c: abs(float(c['s']) - 26100))
        self.assertTrue(float(o['max_loss']) < mid['model'] < float(o['max_profit']), 'the dated model curve sits between the expiry bounds')
        self.assertEqual(o['cone'][0]['up1'], o['cone'][0]['dn1'])
        self.assertGreater(o['cone'][-1]['up2'], o['cone'][-1]['up1'])

    def test_refusals(self):
        with self.assertRaises(HTTPException) as e:
            self.run_([{'kind': 'CE', 'side': 'BUY', 'strike': '99999', 'lots': 1}])
        self.assertIn('not in this chain', e.exception.detail)
        with self.assertRaises(HTTPException) as e:
            po.payoff(self.rows, self.spot, None, EXPIRY, NOW, [{'kind': 'FUT', 'side': 'BUY', 'lots': 1}], None, atm_iv=14.0)
        self.assertEqual(e.exception.status_code, 409)

    def test_report_card_per_indicator(self):
        t0 = NOW - timedelta(days=12)
        hist = [{'taken_at': t0 + timedelta(days=d), 'spot': Decimal(26000 + d * 10),
                 'metrics': {'pcr_near': 1.4, 'max_pain': 26500, 'straddle': 100, 'move_1sd': 50, 'gamma_regime': 'DAMPENING'}} for d in range(11)]
        rc = oc_intel.report_card(hist, NOW)
        self.assertEqual([rc[k] for k in ('pcr_direction', 'max_pain_pull', 'move_within_straddle', 'gamma_regime')], [{'rate': 100.0, 'n': 10}] * 4)


class Fno(tmd.MarketData):
    def test_dated_rules_and_adding_one(self):
        with self.connect() as db:
            lot = lambda d: rules.rule(db, 'NSE', 'NIFTY', 'LOT_SIZE', d)['value']   # noqa: E731
            self.assertEqual((lot(date(2025, 12, 30)), lot(date(2026, 1, 6))), ('75', '65'), 'the lot of each expiry')
            dow = lambda d: rules.rule(db, 'NSE', 'NIFTY', 'WEEKLY_EXPIRY_DOW', d)['value']   # noqa: E731
            self.assertEqual((dow(date(2025, 8, 28)), dow(date(2025, 9, 2))), ('4', '2'), 'Thursday, then Tuesday from 1 Sep 2025')
            self.assertEqual(rules.rule(db, 'BSE', 'SENSEX', 'WEEKLY_EXPIRY_DOW', date(2026, 1, 1))['value'], '4')
            spec = rules.contract_spec(db, 'NIFTY', date(2026, 12, 8), date(2026, 12, 1))
            self.assertEqual((spec['lot_size'], spec['freeze_qty']), (Decimal('65'), None), 'no freeze rule seeded: unknown, not invented')
        body = {'exchange': 'NSE', 'underlying': 'NIFTY', 'field': 'FREEZE_QTY', 'value': '1800', 'effective_from': '2026-11-02', 'source': 'NSE circular Oct 2026'}
        made = self.ok(self.alice.post('/api/oc/rules', json=body))
        self.assertEqual(made['value'], '1800')
        self.ok(self.alice.post('/api/oc/rules', json=body), 409)
        self.ok(self.alice.post('/api/oc/rules', json={**body, 'field': 'WEEKLY_EXPIRY_DOW', 'value': '9', 'effective_from': '2026-11-03'}), 422)
        with self.connect() as db:
            self.assertEqual(rules.contract_spec(db, 'NIFTY', date(2026, 12, 8), date(2026, 12, 1))['freeze_qty'], Decimal('1800'))
            self.assertTrue(db.execute("SELECT 1 FROM cfg_audit_log WHERE action='FNO_RULE_ADDED'").fetchone())
        self.assertTrue(any(r['field'] == 'FREEZE_QTY' for r in self.ok(self.alice.get('/api/oc/rules?underlying=NIFTY'))['items']))

    def test_contracts_chain_snapshots_levels_and_guards(self):
        items = [{'segment': 'NSE_FO', 'exchange': 'NSE', 'expiry': EXPIRY.isoformat(), 'instrument_key': f'NSE_FO|{k}{t}', 'lot_size': 65, 'instrument_type': t,
                  'freeze_quantity': 1800, 'underlying_key': 'NSE_INDEX|Nifty 50', 'underlying_symbol': 'NIFTY', 'strike_price': k, 'tick_size': 5, 'weekly': True}
                 for k in (25950, 26000, 26050) for t in ('CE', 'PE')]
        out = rules.sync_contracts('alice', None, 'NIFTY', fetch=lambda path, params: items if path == '/v2/option/contract' and params['instrument_key'] == 'NSE_INDEX|Nifty 50' else [])
        self.assertEqual((out['contracts'], out['expiries']), (6, 1))
        today = (datetime.now(UTC) + timedelta(hours=5, minutes=30)).date()   # the Indian market date (IST), as the chain screens use
        self.assertTrue(any(u['underlying'] == 'NIFTY' and u['contracts'] == 6 for u in self.ok(self.alice.get('/api/oc/underlyings'))['items']))
        exp = self.ok(self.alice.get('/api/oc/expiries?underlying=NIFTY'))['items']
        if EXPIRY >= today:
            self.assertEqual([e['expiry'] for e in exp], [EXPIRY.isoformat()])
        else:   # once the synced expiry has passed, it is no longer offered (the exchange calendar's dates may be)
            self.assertNotIn(EXPIRY.isoformat(), [e['expiry'] for e in exp])
        # a chain read: stored append-only; a second ask within max age reuses it; levels reach the chart symbol
        calls = []
        fetch = lambda path, params: calls.append(params) or payload()   # noqa: E731
        now = datetime.now(UTC)
        ex = max(EXPIRY, now.date() + timedelta(days=7))
        vix = {'NSE_INDEX:India VIX': {'last_price': 12.85, 'instrument_token': 'NSE_INDEX|India VIX'}}
        a = chain.read('alice', 'NIFTY', ex, None, fetch=lambda p, q: calls.append(q) or (vix if p == '/v2/market-quote/ltp' else payload(now=now, expiry=ex)), now=now)
        self.assertEqual(a['intel']['metrics']['vix'], 12.85)
        self.assertFalse(a['cached'])
        self.assertEqual(calls[0], {'instrument_key': 'NSE_INDEX|Nifty 50', 'expiry_date': ex.isoformat()})
        self.assertEqual(a['spec']['lot_size'], Decimal('65'))
        b = self.ok(self.alice.get(f'/api/oc/chain?underlying=NIFTY&expiry={ex.isoformat()}'))
        self.assertTrue(b['cached'])
        self.assertEqual(b['id'], a['id'])
        self.assertIn('metrics', b['intel'])
        self.assertEqual(len(self.ok(self.alice.get('/api/oc/history?underlying=NIFTY'))['items']), 1)
        tm = self.ok(self.alice.get('/api/oc/term?underlying=NIFTY'))['items']
        self.assertEqual([(t['expiry'], t['days']) for t in tm], [(ex.isoformat(), (ex - now.date()).days)])
        pf = self.ok(self.alice.post('/api/oc/payoff', json={'underlying': 'NIFTY', 'expiry': ex.isoformat(),
                                                             'legs': [{'kind': 'PE', 'side': 'BUY', 'strike': '26000', 'lots': 1}]}))
        self.assertEqual((pf['lot_size'], pf['max_profit'], pf['premium_side']), ('65', str((Decimal('26000') - Decimal(pf['legs'][0]['price'])) * 65), 'DEBIT'))
        self.ok(self.alice.post('/api/oc/payoff', json={'underlying': 'NIFTY', 'expiry': '2026-12-30', 'legs': [{'kind': 'FUT', 'side': 'BUY', 'lots': 1}]}), 409)
        lv = self.ok(self.alice.get('/api/oc/levels?symbol=NIFTY 50'))
        self.assertEqual((lv['underlying'], lv['stale']), ('NIFTY', False))
        self.assertIn('call_wall', lv['levels'])
        with self.connect() as db:
            with self.assertRaises(Exception):
                db.execute("UPDATE oc_snapshots SET actor='x'")
        self.ok(self.alice.get('/api/oc/chain?underlying=BANKNIFTY&expiry=2026-12-30'), 409)
        # empty chain from the broker: said, nothing stored
        with self.assertRaises(HTTPException) as e:
            chain.read('alice', 'NIFTY', ex, None, fetch=lambda p, q: [], now=now + timedelta(minutes=5))
        self.assertEqual(e.exception.status_code, 502)
        # guards: whole lots, freeze quantity, expiry-day cut-off and the margin note; reducing never blocked
        ist = timezone(timedelta(hours=5, minutes=30))
        opt = {'market': 'NSE_FO', 'underlying': 'NIFTY', 'symbol': 'NIFTY08DEC26000CE', 'expiry': EXPIRY, 'option_type': 'CE', 'strike': Decimal('26000'), 'lot_size': None}
        with self.connect() as db:
            r, n, i = guards.check(db, opt, 'BUY', Decimal('100'), False, NOW)
            self.assertTrue(r[0].startswith('FNO_LOT_MULTIPLE') and i['fno_lot_size'] == '65', r)
            r, n, i = guards.check(db, opt, 'BUY', Decimal('65') * 30, False, NOW)
            self.assertTrue(any(x.startswith('FNO_FREEZE_QTY') and '2 orders' in x for x in r), r)
            late = datetime.combine(EXPIRY, time(15, 10), ist)
            r, n, _ = guards.check(db, opt, 'SELL', Decimal('65'), False, late)
            self.assertTrue(any(x.startswith('FNO_EXPIRY_CUTOFF') for x in r), r)
            r, n, _ = guards.check(db, opt, 'SELL', Decimal('65'), False, datetime.combine(EXPIRY, time(11, 0), ist))
            self.assertEqual(r, [])
            self.assertTrue(n[0].startswith('FNO_EXPIRY_ELM'), n)
            self.assertEqual(guards.check(db, opt, 'SELL', Decimal('100'), True, late)[0], [], 'a reducing order is never blocked')
            self.assertEqual(guards.check(db, {**opt, 'market': 'FX'}, 'BUY', Decimal('1'), False, NOW), ([], [], {}))
        pv = self.ok(self.alice.post('/api/oc/order-check', json={'underlying': 'NIFTY', 'expiry': EXPIRY.isoformat(), 'option_type': 'PE', 'strike': '26000', 'side': 'BUY', 'lots': 40}))
        self.assertEqual((pv['quantity'], pv['orders_needed']), ('2600', 2))

    def test_participants_import(self):
        text = ('"Participant wise Open Interest (no. of contracts) in Equity Derivatives as on Nov 28, 2026"\n'
                'Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short\t,Option Index Call Long,Option Index Put Long,'
                'Option Index Call Short,Option Index Put Short,Option Stock Call Long,Option Stock Put Long,Option Stock Call Short,Option Stock Put Short,Total Long Contracts\t,Total Short Contracts\t\n'
                'Client,"1,000",2000,3,4,5,6,7,8,9,10,11,12,13,14\nDII,1,2,3,4,5,6,7,8,9,10,11,12,13,14\nFII,100,500,3,4,10,900,900,10,9,10,11,12,13,14\n'
                'Pro,1,2,3,4,5,6,7,8,9,10,11,12,13,14\nTOTAL,1,2,3,4,5,6,7,8,9,10,11,12,13,14\n')
        day, rows = participants.parse(text)
        self.assertEqual((day, len(rows), rows[0]['fut_index_long']), (date(2026, 11, 28), 4, 1000))
        with self.assertRaises(HTTPException):
            participants.parse(text.replace('Option Index Put Short,', ''))
        out = self.ok(self.alice.post('/api/oc/participants', json={'text': text}))
        self.assertEqual((out['trade_date'], out['participants'], out['replaced']), ('2026-11-28', 4, False))
        self.assertTrue(self.ok(self.alice.post('/api/oc/participants', json={'text': text}))['replaced'])
        d = self.ok(self.alice.get('/api/oc/participants'))['items'][0]
        fii = next(r for r in d['rows'] if r['participant'] == 'FII')
        self.assertEqual((fii['fut_index_net'], fii['call_net'], fii['put_net']), (-400, -890, 890))
        with self.connect() as db:
            self.assertEqual([p['participant'] for p in chain.participants_latest(db)], ['CLIENT', 'DII', 'FII', 'PRO'])

    def test_engine_oc_score_point_in_time(self):
        from corei_os_mini.trading import execution_intel as ei
        with self.connect() as db:
            base = datetime(2026, 11, 30, 4, 0, tzinfo=UTC)
            for h, sc in ((0, 30.0), (2, -40.0)):
                db.execute("""INSERT INTO oc_snapshots(id, underlying, expiry, taken_at, source, spot, rows, metrics, intel, actor)
                              VALUES (gen_random_uuid(),'NIFTY',%s,%s,'TEST',26000,'[]','{}',%s,'t')""", (EXPIRY, base + timedelta(hours=h), f'{{"score": {sc}}}'))
            bars = [{'bar_time': base - timedelta(hours=1)}, {'bar_time': base}, {'bar_time': base + timedelta(hours=1)}, {'bar_time': base + timedelta(hours=2)}]
            notes = []
            vals = ei._oc_series(db, 'NIFTY 50', None, bars, 'H1', notes)
            self.assertEqual(vals, [30.0, 30.0, -40.0, -40.0], 'each bar takes the newest read made by its end, never a later one')
            self.assertEqual(ei._oc_series(db, 'EURUSD', None, bars, 'H1', notes), [None] * 4)
            self.assertTrue(any('not an option-chain underlying' in n for n in notes))
        self.assertIn('oc_score', ei.names(ei.Profile(use_oc=True)))
        self.assertNotIn('oc_score', ei.names(ei.Profile()))
