"""Contract selector — release 0.93.0.

Evidence for: the side follows the desk's direction (bull → calls, bear → puts, neutral → nothing to buy); candidates are
only the strikes ATM ± N with every filter's reason shown when one is left out; the premium's trend over the reads and the
OI flow move a contract up; weights reorder the ranking; entry, stop and target are tick-rounded decimals with the stop below
the entry and never risking more than the cap; lots never risk more than the budget; rich IV, budget and reward/risk hold
or wait with the reason; the same inputs give the same answer.
"""
from __future__ import annotations

import copy
import importlib
import importlib.util
import unittest
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from corei_os_mini.fno import chain, oc_intel, options_engine as oe, selector as sx

tf = importlib.import_module('test_fno') if importlib.util.find_spec('test_fno') else importlib.import_module('tests.test_fno')
SPEC = {'lot_size': 65, 'tick_size': Decimal('0.05')}
LOOSE = {'min_volume': 0, 'min_oi': 0, 'min_premium': '1', 'max_spread_pct': 10}


def S(selector=None, **kw):
    base = {'no_entry_first_min': 0, 'no_entry_after': '23:59', 'max_read_age_s': 3600, 'min_quality': 0, 'direction_from': 'ENGINE',
            'max_loss': Decimal('50000'), 'selector': {**LOOSE, **(selector or {})}}
    return oe.Settings(**{**base, **kw})


class Selector(unittest.TestCase):
    def setUp(self):
        self.rows, self.spot = chain.normalize_upstox(tf.payload())
        self.meta = chain.enrich(self.rows, self.spot, tf.EXPIRY, tf.NOW, r=0.0)
        intel = oc_intel.analyse(self.rows, self.spot, self.meta, tf.EXPIRY, tf.NOW, spec={'lot_size': 65})
        intel['quality']['score'] = 95
        intel['metrics'].update(iv_rank=40, vrp=0, gamma_regime=None)
        self.snap = {'id': uuid4(), 'underlying': 'NIFTY', 'expiry': tf.EXPIRY, 'taken_at': tf.NOW, 'spot': self.spot,
                     'forward': self.meta['forward'], 'rows': self.rows, 'intel': intel}

    def run_(self, s, score=60, recent=None):
        return sx.select(self.snap, recent or [], SPEC, s, tf.NOW, score)

    def test_side_follows_direction(self):
        bull, bear, flat = self.run_(S(), 60), self.run_(S(), -60), self.run_(S(), 0)
        self.assertEqual((bull['kind'], bull['chosen']['kind']), ('CE', 'CE'))
        self.assertEqual((bear['kind'], bear['chosen']['kind']), ('PE', 'PE'))
        self.assertEqual((flat['decision'], flat['candidates'], flat['chosen']), ('WAIT', [], None))
        self.assertTrue(all(c['kind'] == 'CE' for c in bull['candidates']))
        self.assertEqual(bull, self.run_(S(), 60), 'the same read, settings and score give the same answer')

    def test_band_filters_and_reasons(self):
        r = self.run_(S({'strikes_around': 3}))
        ks = sorted(float(c['strike']) for c in r['candidates'])
        self.assertEqual((len(ks), ks[0], ks[-1]), (7, 25850.0, 26150.0), 'ATM ± 3 strikes only')
        narrow = self.run_(S({'delta_min': 0.45, 'delta_max': 0.55}))
        out = [c for c in narrow['candidates'] if c['excluded']]
        self.assertTrue(out and all(any('delta' in e for e in c['excluded']) for c in out))
        self.assertTrue(all(0.45 <= abs(c['delta']) <= 0.55 for c in narrow['candidates'] if not c['excluded']))
        none = self.run_(S({'min_volume': 10 ** 9}))
        self.assertEqual(none['decision'], 'WAIT')
        self.assertTrue(any(h.startswith('NO_CONTRACT') for h in none['held']))

    def test_levels_are_tick_decimals_and_sizing_respects_budget(self):
        r = self.run_(S({'max_sl_pct': 30, 'size_on': 'STOP'}, max_loss=Decimal('20000')))
        c = r['chosen']
        e, st, tg = Decimal(c['entry']), Decimal(c['stop']), Decimal(c['target'])
        for v in (e, st, tg):
            self.assertEqual(v % Decimal('0.05'), 0, f'{v} on the tick')
        self.assertTrue(st < e < tg, c)
        self.assertGreaterEqual(st, (e * Decimal('0.70')) - Decimal('0.05'), 'the stop never risks more than 30% of the premium')
        self.assertEqual(c['rr'], str(((tg - e) / (e - st)).quantize(Decimal('0.01'))))
        self.assertLessEqual(Decimal(c['risk_rupees']), Decimal('20000'))
        self.assertEqual(Decimal(c['risk_rupees']), (e - st) * 65 * c['lots'])
        self.assertEqual(c['lots'], min(10, int(Decimal('20000') / ((e - st) * 65))), 'as many lots as the budget allows, up to max lots')
        prem = self.run_(S(max_loss=Decimal('20000')))['chosen']   # default: the whole premium paid is the max loss
        self.assertEqual(prem['lots'], min(10, int(Decimal('20000') / (Decimal(prem['entry']) * 65))))
        self.assertLessEqual(Decimal(prem['worst_case_rupees']), Decimal('20000'))
        tiny = self.run_(S(max_loss=Decimal('10')))
        self.assertEqual(tiny['decision'], 'WAIT')
        self.assertTrue(any(h.startswith('BUDGET') for h in tiny['held']))

    def test_gates_hold_with_reason(self):
        self.snap['intel']['metrics'].update(iv_rank=80, vrp=5, gamma_regime='DAMPENING')
        rich = self.run_(S())
        self.assertEqual(rich['vol_view'], 'SELL')
        self.assertEqual(rich['decision'], 'HOLD')
        self.assertTrue(any(h.startswith('RICH_IV') for h in rich['held']))
        self.assertNotIn('RICH_IV', ' '.join(self.run_(S({'avoid_rich_iv': False}))['held']))
        greedy = self.run_(S({'min_rr': 19}))
        self.assertTrue(any(h.startswith('REWARD_RISK') for h in greedy['held']))

    def test_trend_and_flow_raise_a_contract(self):
        target = 26100.0
        reads = []
        for i, f in enumerate((0.80, 0.85, 0.90, 0.95)):   # the 26100 call's premium rose read by read while its OI grew: long build-up
            rows = copy.deepcopy(self.rows)
            for x in rows:
                if x['strike'] == target:
                    for k in ('ltp', 'bid', 'ask'):
                        x['ce'][k] = round(float(x['ce'][k]) * f, 2)
                    x['ce']['oi'] = 600 + 100 * i
            reads.append({'taken_at': tf.NOW - timedelta(minutes=4 - i), 'spot': self.spot, 'rows': rows})
        only_trend = {'weights': {'edge': 0, 'flow': 0, 'trend': 100, 'iv': 0, 'liquidity': 0, 'theta': 0}}
        r = self.run_(S(only_trend), recent=reads)
        top = r['candidates'][0]
        self.assertEqual(float(top['strike']), target, 'the rising premium ranks first on trend alone')
        self.assertGreater(top['components']['trend'], 0)
        self.assertEqual(top['buildup'], 'LONG_BUILDUP')
        self.assertGreater(top['components']['flow'], 0)
        flat = [c for c in r['candidates'] if float(c['strike']) != target and not c['excluded']]
        self.assertTrue(all(c['components']['trend'] == 0 for c in flat), 'no change across reads: no trend')
        self.assertIn('premium rising', ' '.join(top['why']))

    def test_weights_reorder(self):
        liq = self.run_(S({'weights': {'edge': 0, 'flow': 0, 'trend': 0, 'iv': 0, 'liquidity': 100, 'theta': 0}}))
        ok = [c for c in liq['candidates'] if not c['excluded']]
        spreads = [c['spread_pct'] for c in ok]
        self.assertEqual(spreads, sorted(spreads), 'liquidity alone: tightest spread first')
        edge = self.run_(S({'weights': {'edge': 100, 'flow': 0, 'trend': 0, 'iv': 0, 'liquidity': 0, 'theta': 0}}))
        e = [c['components']['edge'] for c in edge['candidates'] if not c['excluded']]
        self.assertEqual(e, sorted(e, reverse=True))


    def test_selling_single_legs(self):
        """0.97.0: sell the put in a bull view (the call in a bear view), receive the bid, stop above, target below, sized on the stop."""
        naked = self.run_(S({'mode': 'SELL'}), 60)
        self.assertEqual((naked['kind'], naked['side'], naked['chosen']['side']), ('PE', 'SELL', 'SELL'))
        self.assertEqual(naked['decision'], 'HOLD')
        self.assertTrue(any(h.startswith('NAKED_SELL') for h in naked['held']), 'defined risk only is on by default')
        r = self.run_(S({'mode': 'SELL', 'min_rr': 0}, defined_risk_only=False), 60)
        c = r['chosen']
        e, st, tg = Decimal(c['entry']), Decimal(c['stop']), Decimal(c['target'])
        self.assertTrue(tg < e < st, c)
        self.assertLessEqual(st, (e * Decimal('1.60')).quantize(Decimal('0.05')) + Decimal('0.05'), 'the stop caps the rise at 60%')
        self.assertEqual((c['sized_on'], c['worst_case_rupees']), ('STOP', None))
        self.assertTrue(c['worst_case'].startswith('UNLIMITED'))
        self.assertEqual(Decimal(c['risk_rupees']), (st - e) * 65 * c['lots'])
        self.assertTrue(all(0.15 <= abs(x['delta']) <= 0.35 for x in r['candidates'] if not x['excluded']), 'sold legs further out of the money')
        bear = self.run_(S({'mode': 'SELL'}, defined_risk_only=False), -60)
        self.assertEqual(bear['kind'], 'CE')
        self.snap['intel']['metrics'].update(iv_rank=80, vrp=5, gamma_regime='DAMPENING')
        auto = self.run_(S({'mode': 'AUTO'}, defined_risk_only=False), 60)
        self.assertEqual((auto['vol_view'], auto['side']), ('SELL', 'SELL'), 'AUTO sells when the volatility view is SELL')
        self.snap['intel']['metrics'].update(iv_rank=40, vrp=0, gamma_regime=None)
        self.assertEqual(self.run_(S({'mode': 'AUTO'}), 60)['side'], 'BUY', 'and buys otherwise')

    def test_backtest_walk_for_a_sold_leg(self):
        from corei_os_mini.fno import selector_backtest as bt
        from datetime import timedelta as td

        def read(n, prem):
            return {'id': n, 'expiry': tf.EXPIRY, 'taken_at': tf.NOW + td(minutes=n), 'rows': [{'strike': 25900.0, 'pe': {'bid': prem - 0.05, 'ask': prem + 0.05, 'ltp': prem}}]}
        c = {'strike': '25900', 'kind': 'PE', 'side': 'SELL', 'entry': '100', 'stop': '130', 'target': '80', 'lots': 1}
        win = bt._walk([read(0, 100), read(1, 95), read(2, 79)], 0, c, S(), 600)
        self.assertEqual((win['why'], win['exit']), ('TARGET', '80'))
        loss = bt._walk([read(0, 100), read(1, 131)], 0, c, S(), 600)
        self.assertEqual((loss['why'], loss['exit']), ('STOP', '130'))
        t = bt._trade(c, win, Decimal(65), tf.NOW, 0)
        self.assertEqual((t['r'], t['pnl'], t['side']), (round(20 / 30, 2), '1300', 'SELL'))


if __name__ == '__main__':
    unittest.main()
