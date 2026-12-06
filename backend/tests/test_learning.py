"""Phase 4a (1.15.0): backtest realism (S-4.1) and overfitting control (S-4.2). Pure functions; no database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import random

from corei_os_mini.trading import backtest, overfit

T0 = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)
INS = {'tick_size': Decimal('0.00001'), 'contract_size': Decimal('100000'), 'quote_currency': 'USD'}


def _bars(opens, spread=None, volume=None):
    return [{'bar_time': T0 + timedelta(minutes=5 * i), 'open': o, 'high': o, 'low': o, 'close': o,
             'spread_avg': spread, 'volume': volume} for i, o in enumerate(opens)]


def _walk(targets):
    return [{'target': t, 'reason': 'test', 'change': True} for t in targets]


def test_recorded_spread_latency_and_participation():
    opens = [1.10000, 1.10010, 1.10020, 1.10030, 1.10040, 1.10050]
    walk = _walk(['LONG', 'LONG', 'LONG', 'FLAT', 'FLAT', 'FLAT'])
    # NEXT_OPEN with a fixed 2-tick spread: entry at bar 1's open + 2 ticks.
    base = backtest.simulate(_bars(opens), walk, INS, Decimal('1'), 2, Decimal(0), Decimal(100000), 'M5')
    assert base['trades'][0]['entry'] == '1.10012'
    # RECORDED_SPREAD: the spread the collector recorded on that bar (0.00007), not a fixed number of ticks.
    rec = backtest.simulate(_bars(opens, spread=0.00007), walk, INS, Decimal('1'), 2, Decimal(0), Decimal(100000), 'M5', fill_model='RECORDED_SPREAD')
    assert rec['trades'][0]['entry'] == '1.10017'
    # One bar of latency: decided on bar 0's close, filled at bar 2's open.
    late = backtest.simulate(_bars(opens), walk, INS, Decimal('1'), 0, Decimal(0), Decimal(100000), 'M5', latency_bars=1)
    assert late['trades'][0]['entry_time'] == (T0 + timedelta(minutes=10)).isoformat()
    assert late['trades'][0]['entry'] == '1.10020'
    # Participation cap: 10% of a bar's volume of 3 lots is 0.3 lots; a 1-lot order is filled partly.
    part = backtest.simulate(_bars(opens, volume=3), walk, INS, Decimal('1'), 0, Decimal(0), Decimal(100000), 'M5',
                             max_participation_pct=Decimal(10), lot_step=Decimal('0.01'))
    assert Decimal(part['trades'][0]['quantity']) == Decimal('0.30')
    assert part['metrics']['partial_entries'] == 1
    none = backtest.simulate(_bars(opens, volume=0.05), walk, INS, Decimal('1'), 0, Decimal(0), Decimal(100000), 'M5',
                             max_participation_pct=Decimal(10), lot_step=Decimal('0.01'))
    assert none['metrics']['trades'] == 0 and none['metrics']['volume_limited_entries'] == 1
    # Per-bar returns are available for the overfitting statistics.
    assert len(base['returns']) == len(opens) - 1


def test_deflated_sharpe_penalises_many_trials():
    rnd = random.Random(7)
    rets = [rnd.gauss(0.0004, 0.01) for _ in range(500)]
    one = overfit.deflated_sharpe(rets, trials=1)
    many = overfit.deflated_sharpe(rets, trials=200, trial_sharpe_var=0.004)
    assert 0 < many['dsr'] < one['dsr'] <= 1
    assert one['psr'] == one['dsr'], 'with one trial the deflated Sharpe is the probabilistic Sharpe against zero'
    assert many['sr0'] > 0
    # Fat tails and negative skew lower the confidence for the same mean and spread.
    skewed = [r if r > -0.015 else r * 4 for r in rets]
    assert overfit.deflated_sharpe(skewed, trials=1)['psr'] < one['psr']


def test_probability_of_backtest_overfitting():
    rnd = random.Random(11)
    noise = [[rnd.gauss(0, 0.01) for _ in range(800)] for _ in range(20)]       # 20 combinations, no real edge
    p_noise = overfit.pbo(noise, blocks=8)
    assert 0.25 < p_noise['pbo'] < 0.85, p_noise
    edge = [row[:] for row in noise]
    edge[3] = [r + 0.004 for r in edge[3]]                                     # one combination truly better everywhere
    p_edge = overfit.pbo(edge, blocks=8)
    assert p_edge['pbo'] < 0.1, p_edge
    assert p_edge['splits'] == 70


def test_confidence_interval_and_data_fingerprint():
    ci = overfit.mean_ci([Decimal('10'), Decimal('-5'), Decimal('20'), Decimal('0')])
    assert ci['n'] == 4 and Decimal(ci['low']) < Decimal(ci['mean']) < Decimal(ci['high'])
    a = _bars([1.1, 1.2])
    assert overfit.fingerprint(a) == overfit.fingerprint([dict(b) for b in a])
    b = _bars([1.1, 1.20001])
    assert overfit.fingerprint(a) != overfit.fingerprint(b)


def test_factor_keys_and_ewma_correlation():
    """S-5.2: an FX pair is long its base currency and short its quote currency; other instruments carry their quote
    currency. EWMA correlation is +1 / −1 for series that move together / opposite."""
    from corei_os_mini.trading import factors
    fx = {'symbol': 'EURUSD', 'asset_class': 'FX', 'base_currency': 'EUR', 'quote_currency': 'USD', 'underlying': '', 'sector': None}
    assert factors.factor_keys(fx) == [('ASSET_CLASS:FX', 1), ('UNDERLYING:EURUSD', 1), ('CURRENCY:EUR', 1), ('CURRENCY:USD', -1)]
    opt = {'symbol': 'NIFTY26DEC24000CE', 'asset_class': 'OPTION', 'base_currency': 'INR', 'quote_currency': 'INR', 'underlying': 'NIFTY', 'sector': 'INDEX'}
    assert factors.factor_keys(opt) == [('ASSET_CLASS:OPTION', 1), ('UNDERLYING:NIFTY', 1), ('CURRENCY:INR', 1), ('SECTOR:INDEX', 1)]
    rnd = random.Random(3)
    a = [rnd.gauss(0, 0.01) for _ in range(300)]
    m = factors.ewma_correlation({'A': a, 'B': [x * 2 for x in a], 'C': [-x for x in a]})
    assert abs(m['A']['B'] - 1) < 1e-9 and abs(m['A']['C'] + 1) < 1e-9 and m['A']['A'] == 1.0


def test_option_risk_greeks_and_scenario_grid():
    """S-5.3: a long call gains when the underlying rises and when volatility rises; the grid's centre is zero."""
    from corei_os_mini.trading import factors
    legs = [{'kind': 'CE', 'strike': 24000.0, 'years': 30 / 365, 'vol': 0.15, 'quantity': Decimal('2'), 'multiplier': Decimal('75'), 'price_now': None}]
    r = factors.option_underlying(24000.0, legs, linear_units=Decimal(0))
    assert 0.45 < r['delta_lots'] / 2 < 0.6 and r['gamma_units'] > 0 and r['vega'] > 0 and r['theta'] < 0
    grid = {(c['spot_pct'], c['vol_pts']): c['pnl'] for c in r['grid']}
    assert abs(grid[(0, 0)]) < 1e-6
    assert grid[(2, 0)] > 0 > grid[(-2, 0)] and grid[(0, 5)] > 0
    assert len(r['grid']) == 7 * 5


def _walk_bars(n, drift=0.0, seed=5):
    rnd = random.Random(seed)
    px, out = 100.0, []
    for i in range(n):
        o = px
        px = px * (1 + drift + rnd.gauss(0, 0.004))
        out.append({'bar_time': T0 + timedelta(hours=i), 'open': o, 'high': max(o, px) * 1.001, 'low': min(o, px) * 0.999, 'close': px})
    return out


def test_labels_are_point_in_time_and_triple_barrier():
    """S-4.8: the label at bar i uses only bars after i; the barrier is k × ATR known at bar i."""
    from corei_os_mini.trading import validation
    bars = _walk_bars(300)
    fwd = validation.forward_returns(bars, 5)
    assert fwd[-1] is None and fwd[-5] is None and fwd[0] == bars[5]['close'] / bars[0]['close'] - 1
    lab = validation.triple_barrier(bars, 10, 1.0)
    assert set(x for x in lab if x is not None) <= {-1, 0, 1}
    cut = validation.triple_barrier(bars[:200], 10, 1.0)
    assert cut[:150] == lab[:150], 'adding later bars never changes an earlier label once its window is complete'


def test_validation_metrics_separate_skill_from_noise():
    """A score that knows the next move scores IC > 0, Brier skill > 0 and is suggested GATING; noise is not."""
    from corei_os_mini.trading import validation
    bars = _walk_bars(1500)
    fwd = validation.forward_returns(bars, 3)
    rnd = random.Random(9)
    good = [None if f is None else max(-100, min(100, f * 20000 + rnd.gauss(0, 20))) for f in fwd]
    noise = [rnd.uniform(-100, 100) for _ in bars]
    g = validation.evaluate(bars, good, horizon=3, folds=5)
    n = validation.evaluate(bars, noise, horizon=3, folds=5)
    assert g['ic_mean'] > 0.3 and g['brier_skill'] > 0 and len(g['folds']) == 5 and len(g['reliability']) == 10
    assert abs(n['ic_mean']) < 0.1 and n['brier_skill'] < 0.02
    th = {'advisory_min': 100, 'gating_min': 300}
    assert validation.suggest(g, th) == 'GATING' and validation.suggest(n, th) == 'SHADOW'
    # Purge: events whose label window crosses into the next fold are left out.
    assert g['purged'] >= 3 * 4
