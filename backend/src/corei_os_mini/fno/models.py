"""Forecast models for the options intelligence: a pluggable registry, trained on COREI's own labelled signals (release 1.1.0).

Why it exists: the 1.0.0 forecast is one hand-set prior. A professional desk compares models on the same signals and
promotes the one that measures best — without locking the platform into one library. The registry keeps every option
open: the stated prior (no training), a regularised logistic regression written here (no dependency), and gradient
boosting through scikit-learn when that library is installed on the server (reported as unavailable, with the reason,
when it is not). Every model scores every signal (stored with the signal), so the report compares them on identical data.
Purpose: `catalogue(db, underlying, horizon)` (each model: available, why not, trained on how many labels), `score_all`
(p(up) from every available model for one signal's inputs), `train` (fit on labelled signals, cached per data fingerprint).
Responsibilities: one input vector for all models (the forecast's named inputs, missing = 0), deterministic training
(fixed order, fixed iterations, no randomness), a holdout Brier score per model for the "auto" choice.
Must never: train on a signal's own future (labels come only from fno_signal_labels), use a model that is not trained on
at least the desk's minimum number of labels, or import an optional library at module load (only when asked).
Dependencies: fno.signals (labelled rows), standard library; scikit-learn optional.
Consumers: fno.intelligence (score, pick), fno.signals.report (per-model Brier), oc_api (/api/oc/intel/models).
Architectural position: model layer of the options intelligence; pure apart from reading labelled signals.
"""
from __future__ import annotations

import hashlib
import importlib.util
import math

KEYS = ('trend', 'oc_score', 'buildup', 'wall_room', 'pcr_change', 'max_pain', 'engine')
MODELS = {
    'prior-v1': 'Stated prior (hand-set weights, capped 0.35–0.65): no training',
    'logit-v1': 'Logistic regression on the forecast inputs, L2-regularised, trained on labelled signals (no dependency)',
    'sklearn-gbm': 'Gradient boosting (scikit-learn) on the same inputs, when scikit-learn is installed',
}
_CACHE: dict[tuple, dict] = {}


def vector(contributions: list[dict]) -> list[float]:
    v = {c['key']: float(c['value']) for c in contributions or []}
    return [v.get(k, 0.0) for k in KEYS]


def _labelled(db, underlying: str, horizon: int, days: int = 120) -> list[tuple[list[float], int]]:
    rows = db.execute("""SELECT s.forecast->'contributions' AS c, l.up FROM fno_signals s JOIN fno_signal_labels l ON l.signal_id=s.id
                         WHERE s.underlying=%s AND s.horizon_min=%s AND s.taken_at > (SELECT max(taken_at) FROM fno_signals) - make_interval(days => %s)
                         ORDER BY s.taken_at, s.id""", (underlying, horizon, days)).fetchall()
    return [(vector(r['c'] or []), int(r['up'])) for r in rows]


def _logit_fit(data: list[tuple[list[float], int]], l2: float = 1.0, iters: int = 400, lr: float = 0.5) -> list[float]:
    n, k = len(data), len(KEYS) + 1
    w = [0.0] * k
    for _ in range(iters):
        g = [0.0] * k
        for x, y in data:
            z = w[0] + sum(wi * xi for wi, xi in zip(w[1:], x))
            p = 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))
            e = p - y
            g[0] += e
            for j, xi in enumerate(x, start=1):
                g[j] += e * xi
        w = [w[j] - lr * (g[j] / n + (l2 / n * w[j] if j else 0.0)) for j in range(k)]
    return w


def _logit_p(w: list[float], x: list[float]) -> float:
    z = w[0] + sum(wi * xi for wi, xi in zip(w[1:], x))
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def sklearn_ok() -> tuple[bool, str]:
    if importlib.util.find_spec('sklearn') is None:
        return False, 'scikit-learn is not installed on the server (optional: pip install scikit-learn)'
    return True, ''


def train(db, underlying: str, horizon: int, min_samples: int) -> dict:
    """Fit every trainable model on the labelled signals (first 80% in time order) and measure it on the rest."""
    data = _labelled(db, underlying, horizon)
    # retrained when the labels grow by 5% (at least 20): a new label on every read must not refit on every read
    step = max(20, len(data) // 20)
    fp = hashlib.sha256(repr((underlying, horizon, len(data) // step)).encode()).hexdigest()[:16]
    key = (underlying, horizon, min_samples)
    if key in _CACHE and _CACHE[key]['fingerprint'] == fp:
        return _CACHE[key]
    out = {'fingerprint': fp, 'n': len(data), 'models': {}}
    cut = int(len(data) * 0.8)
    train_d, test_d = data[:cut], data[cut:]

    def brier(pf) -> float | None:
        return round(sum((pf(x) - y) ** 2 for x, y in test_d) / len(test_d), 4) if test_d else None
    if len(data) >= min_samples:
        w = _logit_fit(train_d)
        wf = _logit_fit(data)
        out['models']['logit-v1'] = {'weights': [round(x, 5) for x in wf], 'holdout_brier': brier(lambda x: _logit_p(w, x)), 'fn': lambda x, w=wf: _logit_p(w, x)}
        ok, _ = sklearn_ok()
        if ok:
            from sklearn.ensemble import GradientBoostingClassifier   # optional dependency, imported only here
            ys = {y for _, y in train_d}
            if len(ys) == 2:
                m = GradientBoostingClassifier(n_estimators=100, max_depth=2, learning_rate=0.05, random_state=0).fit([x for x, _ in train_d], [y for _, y in train_d])
                full = GradientBoostingClassifier(n_estimators=100, max_depth=2, learning_rate=0.05, random_state=0).fit([x for x, _ in data], [y for _, y in data])
                out['models']['sklearn-gbm'] = {'holdout_brier': brier(lambda x: float(m.predict_proba([x])[0][1])), 'fn': lambda x, m=full: float(m.predict_proba([x])[0][1])}
    out['coin_flip'] = 0.25 if test_d else None
    _CACHE[key] = out
    return out


def catalogue(db, underlying: str, horizon: int, min_samples: int) -> list[dict]:
    t = train(db, underlying, horizon, min_samples)
    ok, why = sklearn_ok()
    items = [{'id': 'prior-v1', 'label': MODELS['prior-v1'], 'available': True, 'reason': '', 'trained_on': 0, 'holdout_brier': None}]
    for mid in ('logit-v1', 'sklearn-gbm'):
        m = t['models'].get(mid)
        reason = '' if m else (why if mid == 'sklearn-gbm' and not ok else f'needs {min_samples} labelled signals ({t["n"]} so far)')
        items.append({'id': mid, 'label': MODELS[mid], 'available': bool(m), 'reason': reason, 'trained_on': t['n'] if m else 0,
                      'holdout_brier': m.get('holdout_brier') if m else None})
    return items


def score_all(db, underlying: str, horizon: int, min_samples: int, contributions: list[dict], p_prior: float) -> dict:
    t = train(db, underlying, horizon, min_samples)
    x = vector(contributions)
    out = {'prior-v1': round(p_prior, 4)}
    for mid, m in t['models'].items():
        out[mid] = round(m['fn'](x), 4)
    return out


def pick(db, underlying: str, horizon: int, min_samples: int, wanted: str) -> str:
    """The model that drives decisions: the desk's choice when it is trained; 'auto' = the lowest holdout Brier that beats
    the coin flip; otherwise the prior."""
    t = train(db, underlying, horizon, min_samples)
    if wanted == 'auto':
        best = sorted(((m['holdout_brier'], mid) for mid, m in t['models'].items() if m.get('holdout_brier') is not None and m['holdout_brier'] < 0.25))
        return best[0][1] if best else 'prior-v1'
    return wanted if wanted == 'prior-v1' or wanted in t['models'] else 'prior-v1'
