"""Signal Truth Engine · layers 4–5 and 7 (1.39.0, DEC-191): honest probabilities from few cases, tested out of sample.

Why it exists: thousands of formula × instrument × timeframe × context cells, many with a handful of cases, will produce
"100 % from 5 cases" and lucky winners unless every number is shrunk toward what is known, tested only on data the
estimate never saw, compared with chance, and corrected for the number of tests made.
Purpose:
  shrink(hits, n, prior_p, k)       empirical-Bayes Beta-Binomial mean: (hits + k·prior) / (n + k).
  PathModel                         a probability for a context: the cell's rate, then narrowed feature by feature along
                                    a path (strength → market state → volatility → session by default), each step shrunk
                                    toward the step above; reports own cases and the borrowed share.
  walk_forward(evs, ...)            purged walk-forward: test folds in time order, training only on events that ended
                                    before the fold started minus an embargo; returns the out-of-sample predictions.
  calibration(preds, hits, w)       reliability bins, expected calibration error (ECE), Brier score and the base-rate Brier.
  weighted_t(diffs, w)              mean, t-statistic and effective n (n_eff = (Σw)² / Σw²) of weighted differences.
  bh(pvalues)                       Benjamini–Hochberg q-values (false discovery rate across every test of a run).
  stability(evs, key)               share of years (or regimes) in which the edge over random was positive.
  suggest(evs, cfg)                 stop and targets learned from history: SL just beyond where winners' MAE stopped,
                                    TP1 at the median MFE, TP2 at a higher MFE quantile, in ATR.
  lifts(evs, feature, p_cell, k)    the shrunk rate per value of one feature: when the formula works and when it fails.
  live_z(preds, hits)               sequential check of live results against the predicted rates (z-score).
Must never: use an event's outcome to predict that event (walk-forward trains strictly before the fold, purged and
embargoed), report a rate without its count, or let a small cell speak without shrinkage.
Dependencies: standard library (statistics.NormalDist). Consumers: trading.truth, trading.brain, trading.cockpit.
Architectural position: Stage 3/4 research statistics, pure functions; analytics floats only.
"""
from __future__ import annotations

import math
from statistics import NormalDist

_N = NormalDist()


def shrink(hits: float, n: float, prior_p: float, k: float) -> float:
    return (hits + k * prior_p) / (n + k) if n + k > 0 else prior_p


def wilson(hits: float, n: float, z: float = 1.96) -> tuple[float | None, float | None]:
    if n <= 0:
        return None, None
    p = hits / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - m) / d), min(1.0, (c + m) / d)


def quantile(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    pos = q * (len(s) - 1)
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


class PathModel:
    """Hierarchical rate of a label along a path of context features. `prior` is the level above the cell (the same
    formula on every instrument of the timeframe), so a cell with few cases borrows from it."""

    def __init__(self, evs: list[dict], label: str, path: tuple[str, ...], prior: float, k: float):
        self.evs, self.label, self.path, self.prior, self.k = evs, label, path, prior, k
        self._idx: dict | None = None

    def _index(self) -> dict:
        """Weighted hits and cases for every prefix of the path, counted once (1.40.5). Before, each prediction filtered
        all training events again: research slowed with the square of the history (61 000 H1 bars took over 30 min)."""
        if self._idx is None:
            idx: dict = {}
            for e in self.evs:
                w = e['w']
                hit = w if e[self.label] else 0.0
                key: tuple = ()
                acc = idx.setdefault(key, [0.0, 0.0])
                acc[0] += hit
                acc[1] += w
                for feat in self.path:
                    key = key + ((feat, e['ctx'].get(feat)),)
                    acc = idx.setdefault(key, [0.0, 0.0])
                    acc[0] += hit
                    acc[1] += w
            self._idx = idx
        return self._idx

    @staticmethod
    def _counts(evs: list[dict], label: str) -> tuple[float, float]:
        n = sum(e['w'] for e in evs)
        h = sum(e['w'] for e in evs if e[label])
        return h, n

    def predict(self, ctx: dict) -> dict:
        idx = self._index()
        h, n = idx.get((), (0.0, 0.0))
        p = shrink(h, n, self.prior, self.k)
        steps = [{'level': 'cell', 'n': round(n, 2), 'p': round(p, 4)}]
        key: tuple = ()
        last_n = n
        for feat in self.path:
            v = ctx.get(feat)
            if v in (None, 'NA'):
                break
            key = key + ((feat, v),)
            h2, n2 = idx.get(key, (0.0, 0.0))
            if n2 <= 0:
                break
            p = shrink(h2, n2, p, self.k)
            steps.append({'level': feat, 'value': v, 'n': round(n2, 2), 'p': round(p, 4)})
            last_n = n2
        borrowed = self.k / (last_n + self.k) if last_n + self.k > 0 else 1.0
        return {'p': p, 'own_n': round(last_n, 2), 'borrowed': round(borrowed, 4), 'steps': steps}


def walk_forward(evs: list[dict], label: str, path: tuple[str, ...], prior: float, k: float, folds: int = 5,
                 embargo: int = 10) -> list[tuple[dict, float]]:
    """Out-of-sample predictions: the events in folds 2…F, each predicted by a model trained only on events that ended
    before its fold started minus the embargo (purged: a training trade still open at the fold start is dropped)."""
    if len(evs) < folds * 2:
        return []
    evs = sorted(evs, key=lambda e: e['i'])
    first, last = evs[0]['i'], evs[-1]['i']
    width = (last - first + 1) / folds
    out = []
    for f in range(1, folds):
        start = first + f * width
        end = first + (f + 1) * width if f < folds - 1 else last + 1
        test = [e for e in evs if start <= e['i'] < end]
        train = [e for e in evs if e['exit'] < start - embargo]
        if not test or not train:
            continue
        model = PathModel(train, label, path, prior, k)
        for e in test:
            out.append((e, model.predict(e['ctx'])['p']))
    return out


def calibration(preds: list[float], hits: list[bool], w: list[float] | None = None, bins: int = 10) -> dict:
    w = w or [1.0] * len(preds)
    total = sum(w)
    if not preds or total <= 0:
        return {'bins': [], 'ece': None, 'brier': None, 'brier_base': None, 'n': 0}
    rows = [{'lo': b / bins, 'hi': (b + 1) / bins, 'n': 0.0, 'pred': 0.0, 'obs': 0.0} for b in range(bins)]
    for p, y, wt in zip(preds, hits, w):
        b = min(bins - 1, int(p * bins))
        rows[b]['n'] += wt
        rows[b]['pred'] += wt * p
        rows[b]['obs'] += wt * (1.0 if y else 0.0)
    ece = 0.0
    for r in rows:
        if r['n']:
            r['pred'] /= r['n']
            r['obs'] /= r['n']
            ece += r['n'] / total * abs(r['pred'] - r['obs'])
    base = sum(wt * (1.0 if y else 0.0) for y, wt in zip(hits, w)) / total
    brier = sum(wt * (p - (1.0 if y else 0.0)) ** 2 for p, y, wt in zip(preds, hits, w)) / total
    brier_base = sum(wt * (base - (1.0 if y else 0.0)) ** 2 for y, wt in zip(hits, w)) / total
    return {'bins': [{**r, 'n': round(r['n'], 2), 'pred': round(r['pred'], 4), 'obs': round(r['obs'], 4)} for r in rows if r['n']],
            'ece': round(ece, 4), 'brier': round(brier, 4), 'brier_base': round(brier_base, 4), 'n': round(total, 2)}


def weighted_t(diffs: list[float], w: list[float]) -> dict:
    sw = sum(w)
    if sw <= 0 or len(diffs) < 3:
        return {'mean': None, 't': None, 'n_eff': 0.0, 'p': None}
    mean = sum(d * x for d, x in zip(diffs, w)) / sw
    var = sum(x * (d - mean) ** 2 for d, x in zip(diffs, w)) / sw
    n_eff = sw * sw / sum(x * x for x in w)
    if var <= 0 or n_eff < 2:
        return {'mean': mean, 't': None, 'n_eff': n_eff, 'p': None}
    se = math.sqrt(var / n_eff)
    t = mean / se
    return {'mean': mean, 't': t, 'n_eff': n_eff, 'p': 1 - _N.cdf(t)}


def bh(pvalues: list[float | None]) -> list[float | None]:
    idx = [(p, i) for i, p in enumerate(pvalues) if p is not None]
    m = len(idx)
    out: list[float | None] = [None] * len(pvalues)
    if not m:
        return out
    idx.sort()
    prev = 1.0
    for rank in range(m, 0, -1):
        p, i = idx[rank - 1]
        q = min(prev, p * m / rank)
        out[i] = q
        prev = q
    return out


def stability(evs: list[dict], key, min_per_group: int = 5) -> dict:
    groups: dict[str, list[dict]] = {}
    for e in evs:
        groups.setdefault(key(e), []).append(e)
    rows = []
    for g, items in sorted(groups.items()):
        sw = sum(e['w'] for e in items)
        if len(items) < min_per_group or sw <= 0:
            continue
        edge = sum(e['w'] * (e['r'] - e['r_base']) for e in items) / sw
        rows.append({'group': g, 'n': len(items), 'edge_r': round(edge, 4),
                     'hit': round(sum(e['w'] for e in items if e['tp1_before_sl']) / sw, 4)})
    share = (sum(1 for r in rows if r['edge_r'] > 0) / len(rows)) if rows else None
    return {'share': None if share is None else round(share, 4), 'groups': rows}


def suggest(evs: list[dict], q_sl: float = 0.8, pad: float = 0.1, sl_min: float = 0.5, sl_max: float = 3.0,
            q_tp2: float = 0.7) -> dict:
    winners = [e['mae'] for e in evs if e['tp1_before_sl']]
    mfe = [e['mfe'] for e in evs]
    q = quantile(winners, q_sl)
    sl = None if q is None else min(sl_max, max(sl_min, q + pad))
    tp1 = quantile(mfe, 0.5)
    tp2 = quantile(mfe, q_tp2)
    if tp1 is not None and tp2 is not None:
        tp2 = max(tp2, tp1 * 1.2)
    to1 = [e['bars_tp1'] for e in evs if e.get('bars_tp1')]
    return {'sl_atr': None if sl is None else round(sl, 3), 'tp1_atr': None if tp1 is None else round(max(0.2, tp1), 3),
            'tp2_atr': None if tp2 is None else round(max(0.3, tp2), 3), 'winners_mae_q': None if q is None else round(q, 3),
            'bars_to_tp1': None if not to1 else round(quantile([float(x) for x in to1], 0.5), 1)}


def lifts(evs: list[dict], feature: str, p_cell: float, k: float, label: str = 'tp1_before_sl', min_n: int = 10) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for e in evs:
        v = e['ctx'].get(feature, 'NA')
        if v != 'NA':
            groups.setdefault(v, []).append(e)
    out = []
    for v, items in groups.items():
        n = sum(e['w'] for e in items)
        h = sum(e['w'] for e in items if e[label])
        p = shrink(h, n, p_cell, k)
        out.append({'feature': feature, 'value': v, 'n': len(items), 'p': round(p, 4), 'lift': round(p - p_cell, 4),
                    'enough': len(items) >= min_n})
    return sorted(out, key=lambda x: -x['lift'])


def live_z(preds: list[float], hits: list[bool]) -> dict:
    n = len(preds)
    if not n:
        return {'n': 0, 'hits': 0, 'expected': 0.0, 'z': None}
    exp = sum(preds)
    var = sum(p * (1 - p) for p in preds)
    got = sum(1 for h in hits if h)
    z = (got - exp) / math.sqrt(var) if var > 0 else None
    return {'n': n, 'hits': got, 'expected': round(exp, 2), 'z': None if z is None else round(z, 3),
            'rate': round(got / n, 4), 'expected_rate': round(exp / n, 4)}


LABELS = ('tp1_before_sl', 'tp2', 'sl', 'timeout')


def trie(evs: list[dict], path: tuple[str, ...], labels: tuple[str, ...] = LABELS) -> dict:
    """Weighted counts of every label along the path (the stored form of a PathModel: same answers, no events kept)."""
    def node(items: list[dict], depth: int) -> dict:
        out = {'n': round(sum(e['w'] for e in items), 4),
               'h': {lb: round(sum(e['w'] for e in items if e[lb]), 4) for lb in labels}}
        if depth < len(path):
            feat = path[depth]
            groups: dict[str, list[dict]] = {}
            for e in items:
                v = e['ctx'].get(feat)
                if v not in (None, 'NA'):
                    groups.setdefault(v, []).append(e)
            if groups:
                out['c'] = {v: node(g, depth + 1) for v, g in groups.items()}
        return out
    return node(evs, 0)


def trie_predict(t: dict, path: tuple[str, ...], ctx: dict, label: str, prior: float, k: float) -> dict:
    """The same walk as PathModel.predict over stored counts."""
    p = shrink(t['h'].get(label, 0.0), t['n'], prior, k)
    steps = [{'level': 'cell', 'n': t['n'], 'p': round(p, 4)}]
    last_n = t['n']
    node = t
    for feat in path:
        v = ctx.get(feat)
        child = (node.get('c') or {}).get(v) if v not in (None, 'NA') else None
        if not child or child['n'] <= 0:
            break
        p = shrink(child['h'].get(label, 0.0), child['n'], p, k)
        steps.append({'level': feat, 'value': v, 'n': child['n'], 'p': round(p, 4)})
        node, last_n = child, child['n']
    borrowed = k / (last_n + k) if last_n + k > 0 else 1.0
    return {'p': p, 'own_n': round(last_n, 2), 'borrowed': round(borrowed, 4), 'steps': steps}
