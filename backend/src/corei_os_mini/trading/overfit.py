"""Overfitting control for strategy research (S-4.2, release 1.15.0): how much a backtest result can be trusted.

Why it exists: try enough parameter sets and one will look good by luck. A desk needs to see the chance that the best
result is luck, not only the result. These are the standard measures from the research literature (Bailey and López de
Prado: the probabilistic and the deflated Sharpe ratio, 2012/2014; Bailey, Borwein, López de Prado and Zhu: the
probability of backtest overfitting by combinatorially symmetric cross-validation, 2015).
Purpose:
  deflated_sharpe(returns, trials, trial_sharpe_var)  probability that the true Sharpe ratio is above zero (PSR) and above
      the best Sharpe expected from `trials` unskilled tries (DSR); per-period returns, adjusted for skew and fat tails.
  pbo(matrix, blocks)  share of in-sample/out-of-sample splits in which the in-sample winner ranks in the bottom half
      out of sample (0 = robust choice, ≥ 0.5 = the choice is no better than chance).
  mean_ci(values)  mean with a 95 % confidence interval (Student t), e.g. of per-trade P&L.
  fingerprint(bars)  SHA-256 of the exact bars a run used, so two runs on the same data can be recognised.
Must never: change a strategy or a result; claim significance it cannot show (few returns → wide intervals, low PSR).
Dependencies: standard library (statistics.NormalDist). Consumers: trading.backtest, trading.optimise.
Architectural position: Stage 4 (research), pure functions.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
from decimal import Decimal
from statistics import NormalDist

N = NormalDist()
EULER = 0.5772156649015329
# Two-sided 95 % Student t critical values for 1..30 degrees of freedom; above 30 the normal 1.96 is close enough.
T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
       2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


def _moments(x: list[float]) -> tuple[float, float, float, float]:
    n = len(x)
    m = sum(x) / n
    var = sum((v - m) ** 2 for v in x) / (n - 1)
    sd = math.sqrt(var)
    if sd == 0:
        return m, 0.0, 0.0, 3.0
    skew = sum(((v - m) / sd) ** 3 for v in x) / n
    kurt = sum(((v - m) / sd) ** 4 for v in x) / n
    return m, sd, skew, kurt


def sharpe(x: list[float]) -> float:
    if len(x) < 2:
        return 0.0
    m, sd, _, _ = _moments(x)
    return m / sd if sd else 0.0


def deflated_sharpe(returns: list[float], trials: int = 1, trial_sharpe_var: float | None = None) -> dict:
    t = len(returns)
    if t < 3:
        return {'n': t, 'trials': trials, 'sr': None, 'psr': None, 'dsr': None, 'sr0': None, 'note': 'too few returns'}
    m, sd, skew, kurt = _moments(returns)
    sr = m / sd if sd else 0.0
    denom = math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4 * sr * sr))
    psr = lambda target: N.cdf((sr - target) * math.sqrt(t - 1) / denom)  # noqa: E731
    if trials > 1:
        var = trial_sharpe_var if trial_sharpe_var is not None else denom ** 2 / (t - 1)
        sr0 = math.sqrt(var) * ((1 - EULER) * N.inv_cdf(1 - 1 / trials) + EULER * N.inv_cdf(1 - 1 / (trials * math.e)))
    else:
        sr0 = 0.0
    return {'n': t, 'trials': trials, 'sr': round(sr, 6), 'skew': round(skew, 4), 'kurtosis': round(kurt, 4),
            'psr': round(psr(0.0), 4), 'sr0': round(sr0, 6), 'dsr': round(psr(sr0), 4)}


def pbo(matrix: list[list[float]], blocks: int = 8) -> dict:
    """matrix[combination][period]: per-period returns of every combination over the same periods."""
    k, t = len(matrix), min(len(r) for r in matrix) if matrix else 0
    blocks = blocks - blocks % 2
    if k < 2 or t < blocks * 2 or blocks < 2:
        return {'pbo': None, 'splits': 0, 'note': 'needs at least 2 combinations and enough returns'}
    size = t // blocks
    parts = [[row[b * size:(b + 1) * size] for b in range(blocks)] for row in matrix]
    logits, degraded = [], 0
    for chosen in itertools.combinations(range(blocks), blocks // 2):
        rest = [b for b in range(blocks) if b not in chosen]
        is_perf = [sharpe([v for b in chosen for v in p[b]]) for p in parts]
        oos_perf = [sharpe([v for b in rest for v in p[b]]) for p in parts]
        best = max(range(k), key=lambda i: is_perf[i])
        rank = sum(1 for v in oos_perf if v < oos_perf[best]) + 1 + sum(1 for v in oos_perf if v == oos_perf[best]) / 2 - 0.5
        omega = rank / (k + 1)
        logits.append(math.log(omega / (1 - omega)))
        degraded += oos_perf[best] < is_perf[best]
    return {'pbo': round(sum(1 for x in logits if x <= 0) / len(logits), 4), 'splits': len(logits), 'blocks': blocks,
            'combinations': k, 'oos_below_is_pct': round(100 * degraded / len(logits), 1)}


def mean_ci(values: list[Decimal]) -> dict:
    n = len(values)
    if n == 0:
        return {'n': 0, 'mean': None, 'low': None, 'high': None}
    mean = sum(values, Decimal(0)) / n
    if n == 1:
        return {'n': 1, 'mean': str(mean.quantize(Decimal('0.01'))), 'low': None, 'high': None}
    var = sum(((v - mean) ** 2 for v in values), Decimal(0)) / (n - 1)
    half = Decimal(str(T95[n - 2] if n - 1 <= 30 else 1.96)) * var.sqrt() / Decimal(n).sqrt()
    q = Decimal('0.01')
    return {'n': n, 'mean': str(mean.quantize(q)), 'low': str((mean - half).quantize(q)), 'high': str((mean + half).quantize(q))}


def fingerprint(bars: list[dict]) -> str:
    h = hashlib.sha256()
    for b in bars:
        t = b['bar_time']
        h.update(json.dumps([t.isoformat() if hasattr(t, 'isoformat') else str(t), *(str(b.get(k)) for k in
                             ('open', 'high', 'low', 'close', 'volume', 'spread_avg'))]).encode())
    return h.hexdigest()
