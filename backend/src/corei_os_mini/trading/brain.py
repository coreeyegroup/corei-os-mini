"""Combination Brain (1.39.0, DEC-191, MW-87): should we take this trade now, and how big? (Step 3, mechanisms C1–C8)

Why it exists: a hundred formulas are not a hundred opinions, and the strongest-looking signal is often the one that
fails in today's conditions. The Brain decides from measured evidence only: it learns which formulas say the same
thing, lets only the ones proven in the current market state speak, asks a second model whether this particular setup
is worth taking, steps aside when independent views disagree, weights views by recent results without chasing them,
checks that its own selection rule is not luck, sizes for what is already open, and says why — and what would change
its mind.
Purpose:
  correlation(a, b), clusters(series, corr_min)   C1: groups learned from how alike the formulas' scores are on this
      instrument (average linkage); the number of groups is the number of independent views.
  specialists(...)    C2: a group's representative votes only when its measured probability in the current market state
      beats its random baseline with enough own cases there; otherwise it is muted, with the reason.
  meta(...)           C3: a small L2-regularised logistic model (meta-labelling) trained in time order on the
      representatives' past events: agreement among the views and the context → probability that TP1 comes before SL.
      Tested on the last 30 % before use; used only when it beats the base rate there, else the table average.
  conflict            C4: independent views on opposite sides, both confident and close → ABSTAIN.
  weights(...)        C5: each view's weight follows its recent edge (exponentially weighted) shrunk toward its long-run
      edge, never negative, capped (40 % by default).
  selection_test(...) C6: the rule "trust the top-k views by trailing edge" replayed in time order for every k tried,
      with the deflated Sharpe ratio (trials = the k's tried) and the probability of backtest overfitting.
  portfolio(...)      C7: currency / asset exposure of open positions; a trade that adds to a currency already at its
      budget is cut or refused.
  decide(...)         C8 and the decision: TAKE / SKIP / ABSTAIN, probability, edge, size multiplier (fractional Kelly ×
      confidence, capped), each view's contribution in percentage points, and what would change the decision.
Must never: use a formula's own outcome to weight it at that same time (weights and the selection test use only events
before), let a muted or unproven view vote (candidates only when the person asks for the research view, and then the
decision is marked research-only), place an order, or treat analytics floats as money.
Dependencies: trading.truth (cells, predict, settings), truth_context, truth_stats, trading.overfit.
Consumers: trading.cockpit (the instrument cockpit and the watches).
Architectural position: Stage 4 combination layer, pure over its inputs.
"""
from __future__ import annotations

import math
from datetime import datetime

from . import overfit, truth, truth_context as tc, truth_stats as ts
from .truth_events import bucket, score_of

BINARY = (('regime', 'TREND_WITH'), ('regime', 'RANGE'), ('vol', 'HIGH'), ('vol', 'LOW'), ('htf', 'ALIGNED'), ('level', 'NEAR'),
          ('event', 'YES'), ('spread', 'WIDE'), ('speed', 'RISING'), ('since', 'FRESH'), ('cross', 'AGREE'))


# ---------- C1: groups learned from the data ----------

def correlation(a: list, b: list) -> float | None:
    xs, ys = [], []
    for x, y in zip(a, b):
        if x is not None and y is not None:
            xs.append(x)
            ys.append(y)
    n = len(xs)
    if n < 20:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(vx * vy)


def clusters(series: dict[str, list], corr_min: float) -> tuple[list[list[str]], dict]:
    """Average-linkage grouping: merge the two closest groups while their average correlation is ≥ corr_min."""
    kinds = sorted(series)
    corr: dict[tuple[str, str], float] = {}
    for i, a in enumerate(kinds):
        for b in kinds[i + 1:]:
            c = correlation(series[a], series[b])
            corr[(a, b)] = corr[(b, a)] = 0.0 if c is None else c
    groups = [[k] for k in kinds]

    def link(g1, g2):
        vals = [corr[(a, b)] for a in g1 for b in g2]
        return sum(vals) / len(vals) if vals else 0.0
    while len(groups) > 1:
        best, pair = -2.0, None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                v = link(groups[i], groups[j])
                if v > best:
                    best, pair = v, (i, j)
        if best < corr_min or pair is None:
            break
        i, j = pair
        groups[i] = groups[i] + groups[j]
        del groups[j]
    return groups, {f'{a}|{b}': round(v, 3) for (a, b), v in corr.items() if a < b}


# ---------- C5: weights ----------

def weights(views: list[dict], halflife: int, shrink: float, cap: float) -> dict[str, float]:
    """Per view: shrink·long-run edge + (1−shrink)·recent edge (exponentially weighted), floored at 0, capped, summing to 1."""
    raw = {}
    for v in views:
        evs = v['events']
        if not evs:
            raw[v['kind']] = 0.0
            continue
        diffs = [e['r'] - e.get('r_base', 0.0) for e in evs]
        long_run = sum(diffs) / len(diffs)
        lam = math.log(2) / max(1, halflife)
        ws = [math.exp(-lam * (len(diffs) - 1 - i)) for i in range(len(diffs))]
        recent = sum(w * d for w, d in zip(ws, diffs)) / sum(ws)
        raw[v['kind']] = max(0.0, shrink * long_run + (1 - shrink) * recent)
    total = sum(raw.values())
    if total <= 0:
        n = len(raw)
        return {k: 1.0 / n for k in raw} if n else {}
    w = {k: x / total for k, x in raw.items()}
    for _ in range(20):                    # cap and spread the excess over the others
        over = {k: x for k, x in w.items() if x > cap + 1e-12}
        if not over:
            break
        excess = sum(x - cap for x in over.values())
        free = {k: x for k, x in w.items() if x < cap - 1e-12}
        for k in over:
            w[k] = cap
        fs = sum(free.values())
        if fs <= 0:
            break
        for k, x in free.items():
            w[k] = x + excess * x / fs
    return {k: round(x, 4) for k, x in w.items()}


# ---------- C3: meta-labelling ----------

def _sigmoid(z: float) -> float:
    if z < -30:
        return 0.0
    if z > 30:
        return 1.0
    return 1 / (1 + math.exp(-z))


def fit_logistic(X: list[list[float]], y: list[int], l2: float, iters: int = 300, lr: float = 0.5) -> list[float]:
    """L2-regularised logistic regression by gradient descent (intercept first, not penalised). Deterministic."""
    d = len(X[0]) if X else 0
    w = [0.0] * (d + 1)
    n = len(X)
    for _ in range(iters):
        g = [0.0] * (d + 1)
        for xi, yi in zip(X, y):
            p = _sigmoid(w[0] + sum(a * b for a, b in zip(w[1:], xi)))
            e = p - yi
            g[0] += e
            for j in range(d):
                g[j + 1] += e * xi[j]
        for j in range(d + 1):
            reg = l2 * w[j] if j else 0.0
            w[j] -= lr * (g[j] / n + reg / n)
    return w


def logistic_p(w: list[float], x: list[float]) -> float:
    return _sigmoid(w[0] + sum(a * b for a, b in zip(w[1:], x)))


def features(ctx: dict, agreement: float) -> list[float]:
    return [agreement] + [1.0 if ctx.get(f) == v else 0.0 for f, v in BINARY]


FEATURE_NAMES = ['agreement'] + [f'{tc.LABELS[f]} {v.lower().replace("_", " ")}' for f, v in BINARY]


def meta(train: list[tuple[list[float], int]], x_now: list[float], l2: float, min_events: int) -> dict:
    if len(train) < min_events:
        return {'used': False, 'why': f'{len(train)} past events (need {min_events}) — the table average is used'}
    cut = int(len(train) * 0.7)
    tr, te_ = train[:cut], train[cut:]
    w = fit_logistic([x for x, _ in tr], [y for _, y in tr], l2)
    preds = [logistic_p(w, x) for x, _ in te_]
    cal = ts.calibration(preds, [bool(y) for _, y in te_])
    helps = cal['brier'] is not None and cal['brier_base'] is not None and cal['brier'] <= cal['brier_base']
    w_all = fit_logistic([x for x, _ in train], [y for _, y in train], l2)
    p_now = logistic_p(w_all, x_now)
    means = [sum(x[j] for x, _ in train) / len(train) for j in range(len(x_now))]
    contrib = []
    for j, name in enumerate(FEATURE_NAMES):
        x2 = list(x_now)
        x2[j] = means[j]
        contrib.append({'feature': name, 'value': round(x_now[j], 3), 'pp': round(100 * (p_now - logistic_p(w_all, x2)), 2)})
    contrib.sort(key=lambda c: -abs(c['pp']))
    return {'used': helps, 'p': round(p_now, 4), 'test': cal, 'n_train': len(tr), 'n_test': len(te_),
            'why': 'beats the base rate on the last 30 %' if helps else 'does not beat the base rate on the last 30 % — the table average is used',
            'weights': [round(v, 4) for v in w_all], 'contributions': contrib[:8], 'w': w_all, 'means': means}


# ---------- C6: the selection rule itself ----------

def selection_test(views: list[dict], ks: list[int]) -> dict:
    """Replay "trust the top-k views by trailing edge" in time order for each k; deflated Sharpe and PBO over the ks."""
    allev = sorted(((e['t'], v['kind'], e['r'] - e.get('r_base', 0.0)) for v in views for e in v['events']), key=lambda x: x[0])
    if len(allev) < 30 or len(views) < 2:
        return {'note': 'needs at least two views and 30 past events', 'variants': []}
    variants = []
    month_rows = []
    months = sorted({t[:7] for t, _, _ in allev})
    for k in ks:
        hist: dict[str, list[float]] = {}
        taken: list[tuple[str, float]] = []
        for t, kind, d in allev:
            ranked = sorted(((sum(h) / len(h), kd) for kd, h in hist.items() if len(h) >= 5), reverse=True)
            top = {kd for _, kd in ranked[:k]}
            if kind in top:
                taken.append((t, d))
            hist.setdefault(kind, []).append(d)
        rets = [d for _, d in taken]
        ds = overfit.deflated_sharpe(rets, trials=len(ks)) if len(rets) >= 3 else {'sr': None, 'dsr': None}
        by_m = {m: 0.0 for m in months}
        for t, d in taken:
            by_m[t[:7]] += d
        month_rows.append([by_m[m] for m in months])
        variants.append({'k': k, 'trades': len(rets), 'mean_r': None if not rets else round(sum(rets) / len(rets), 4),
                         'sr': ds.get('sr') and round(ds['sr'], 4), 'dsr': ds.get('dsr') and round(ds['dsr'], 4)})
    pb = overfit.pbo(month_rows, 8) if len(months) >= 16 else {'pbo': None, 'note': 'needs at least 16 months'}
    best = max((v for v in variants if v['mean_r'] is not None), key=lambda v: v['mean_r'], default=None)
    return {'variants': variants, 'trials': len(ks), 'pbo': pb.get('pbo'), 'pbo_note': pb.get('note'),
            'best_k': best['k'] if best else None}


# ---------- C7: what is already open ----------

def legs(instrument: dict, side: str) -> dict[str, int]:
    d = 1 if side == 'BUY' else -1
    base, quote = (instrument.get('base_currency') or '').upper(), (instrument.get('quote_currency') or '').upper()
    cls = (instrument.get('asset_class') or '').upper()
    if cls == 'FX' or (len(base) == 3 and len(quote) == 3 and base != quote and cls in ('', 'METAL', 'COMMODITY', 'CRYPTO')):
        return {base: d, quote: -d}
    sym = instrument.get('symbol') or base or 'ASSET'
    return {sym: d}


def portfolio(open_positions: list[dict], instrument: dict, side: str, budget: float) -> dict:
    """Exposure per currency or asset of the open positions (one unit per position, by direction) and the size cut a new
    trade needs so that no leg goes beyond the budget."""
    expo: dict[str, int] = {}
    for p in open_positions:
        for ccy, d in legs(p, p['side']).items():
            expo[ccy] = expo.get(ccy, 0) + d
    new = legs(instrument, side)
    mult = 1.0
    notes = []
    for ccy, d in new.items():
        same = expo.get(ccy, 0) * d
        room = budget - same
        if room <= 0:
            mult = 0.0
            notes.append(f'{ccy}: already {same} same-direction position(s) (budget {budget:g})')
        elif room < 1:
            mult = min(mult, room)
            notes.append(f'{ccy}: {same} same-direction position(s); size cut to {room:.2f}×')
    return {'exposure': expo, 'legs': new, 'multiplier': round(mult, 4), 'notes': notes}


# ---------- the decision ----------

def kelly(p: float, b: float) -> float:
    return (p * b - (1 - p)) / b if b > 0 else 0.0


def decide(*, views_all: list[dict], series: dict[str, list], bar_index: dict[str, int], ctx_now: dict[str, dict], cfg: dict,
           instrument: dict, open_positions: list[dict], include_candidates: bool = False, manual: list[str] | None = None) -> dict:
    """views_all: per computable formula {kind, label, family, score, side, cell (truth cell row with stats/events) or None}.
    series: per kind the score series aligned with the bars; bar_index: bar time (ISO) → index; ctx_now: per side the
    context fingerprint of the last closed bar."""
    statuses = set(cfg['brain_statuses']) | ({'CANDIDATE'} if include_candidates else set())
    if manual:
        eligible = [v for v in views_all if v['kind'] in set(manual) and v.get('cell')]
    else:
        eligible = [v for v in views_all if v.get('cell') and v['cell']['status'] in statuses]
    research_only = bool(manual) and any(v['cell']['status'] not in cfg['brain_statuses'] for v in eligible) or \
        (include_candidates and any(v['cell']['status'] == 'CANDIDATE' for v in eligible))
    window = int(cfg['cluster_window'])
    all_series = {v['kind']: [score_of(x) for x in series[v['kind']][-window:]] for v in views_all if v['kind'] in series}
    groups_all, _ = clusters(all_series, cfg['cluster_corr']) if all_series else ([], {})
    out = {'formulas': len(views_all), 'independent_views': len(groups_all), 'eligible': len(eligible), 'research_only': research_only,
           'groups_all': [{'members': g, 'size': len(g)} for g in groups_all]}
    if not eligible:
        why = ('none of the chosen formulas has research results here' if manual else
               f"no formula is {' or '.join(s.title() for s in sorted(statuses))} on this instrument and timeframe yet")
        return {**out, 'decision': 'SKIP', 'side': None, 'p': None, 'why': [why], 'views': [], 'groups': []}
    el_series = {v['kind']: all_series.get(v['kind'], []) for v in eligible}
    groups, corr = clusters(el_series, cfg['cluster_corr'])
    by_kind = {v['kind']: v for v in eligible}
    views = []
    for g in groups:
        rep = max(g, key=lambda k: (by_kind[k]['cell'].get('edge_r') or -9, by_kind[k]['cell'].get('n_eff') or 0))
        v = by_kind[rep]
        cell = v['cell']
        fam = sorted({by_kind[k]['family'] for k in g})
        view = {'kind': rep, 'label': v['label'], 'family': ', '.join(fam), 'members': g, 'status': cell['status'], 'score': v['score'],
                'side': v['side'], 'events': list(cell.get('events') or []), 'cell_id': str(cell['id']), 'baseline_p': float(cell['baseline_p']) if cell.get('baseline_p') is not None else None,
                'edge_r': cell.get('edge_r'), 'n_eff': cell.get('n_eff')}
        if v['side'] is None:
            view.update(active=False, mute='no signal on the last closed bar')
        else:
            ctx_v = dict(ctx_now[v['side']])
            ctx_v['bucket'] = str(bucket(v['score'], tuple(cfg['buckets']))) if v['score'] is not None else 'NA'
            pr = truth.predict(cell, ctx_v)
            p1 = pr.get('tp1', {})
            reg_step = next((s for s in p1.get('steps', []) if s['level'] == 'regime'), None)
            view.update(p=round(p1.get('p', 0.0), 4), own_n=p1.get('own_n'), borrowed=p1.get('borrowed'), steps=p1.get('steps'),
                        p_tp2=round(pr.get('tp2', {}).get('p', 0.0), 4), p_sl=round(pr.get('sl', {}).get('p', 0.0), 4))
            base = float(cell.get('baseline_p') or 0.5)
            regime = ctx_now[v['side']].get('regime')
            if regime not in (None, 'NA') and (reg_step is None or reg_step['n'] < cfg['min_regime_cases']):
                view.update(active=False, mute=f"not proven in this market state ({regime.lower().replace('_', ' ')}: "
                                               f"{0 if reg_step is None else reg_step['n']:.0f} cases, need {cfg['min_regime_cases']})")
            elif view['p'] <= base:
                view.update(active=False, mute=f"in conditions like now {round(100 * view['p'])} % is not above its random baseline "
                                               f"{round(100 * base)} %")
            else:
                view.update(active=True, mute=None)
        views.append(view)
    w = weights([x for x in views if x.get('active')], int(cfg['weight_halflife']), cfg['weight_shrink'], cfg['weight_cap'])
    for x in views:
        x['weight'] = w.get(x['kind'], 0.0)
    active = [x for x in views if x.get('active') and x['weight'] > 0]
    sel = selection_test(views, list(cfg['top_k']))
    out.update(groups=[{'rep': x['kind'], 'members': x['members']} for x in views], correlations=corr, selection=sel)
    if not active:
        return {**out, 'decision': 'SKIP', 'side': None, 'p': None, 'views': _strip(views),
                'why': ['no proven view speaks in conditions like now'] + [f"{x['kind']}: {x['mute']}" for x in views if x.get('mute')]}
    support = {'BUY': 0.0, 'SELL': 0.0}
    best = {'BUY': 0.0, 'SELL': 0.0}
    for x in active:
        support[x['side']] += x['weight'] * (x['p'] - 0.5)
        best[x['side']] = max(best[x['side']], x['p'])
    side = 'BUY' if support['BUY'] >= support['SELL'] else 'SELL'
    if best['BUY'] >= cfg['conflict_min_p'] and best['SELL'] >= cfg['conflict_min_p'] and abs(best['BUY'] - best['SELL']) < cfg['conflict_margin']:
        why = [f"independent views disagree: long {round(100 * best['BUY'])} % against short {round(100 * best['SELL'])} %"]
        return {**out, 'decision': 'ABSTAIN', 'side': None, 'p': None, 'views': _strip(views), 'why': why}
    on_side = [x for x in active if x['side'] == side]
    sw = sum(x['weight'] for x in on_side)
    p_table = sum(x['weight'] * x['p'] for x in on_side) / sw if sw else 0.5
    agreement = len(on_side) / len(active)
    # C3: second opinion from the views' past events
    train = []
    kinds_on = [x['kind'] for x in active]
    for x in on_side:
        for e in x['events']:
            i = bar_index.get(e['t'])
            if i is None:
                continue
            same = 0
            others = 0
            for k2 in kinds_on:
                if k2 == x['kind'] or k2 not in series or i >= len(series[k2]):
                    continue
                s2 = score_of(series[k2][i])
                if s2 is None:
                    continue
                others += 1
                if (s2 >= cfg['threshold'] and e['side'] == 'BUY') or (s2 <= -cfg['threshold'] and e['side'] == 'SELL'):
                    same += 1
            ag = (same + 1) / (others + 1)
            train.append((e['t'], features(e['ctx'], ag), int(bool(e['tp1_before_sl']))))
    train.sort(key=lambda r: r[0])
    m = meta([(x, y) for _, x, y in train], features(ctx_now[side], agreement), cfg['meta_l2'], int(cfg['meta_min_events']))
    p_final = m['p'] if m.get('used') else p_table
    base = sum(x['weight'] * float(x.get('baseline_p') or 0.5) for x in on_side) / sw if sw else 0.5   # 1.40.7: stored as numeric (Decimal)
    wins = [e['r'] for x in on_side for e in x['events'] if e['r'] > 0]
    losses = [-e['r'] for x in on_side for e in x['events'] if e['r'] < 0]
    b = (sum(wins) / len(wins)) / (sum(losses) / len(losses)) if wins and losses else 1.0
    f = kelly(p_final, b)
    f_ref = kelly(min(0.95, cfg['take_p'] + 0.05), b)
    confidence = 1 - min(1.0, sum(x['weight'] * (x.get('borrowed') or 0) for x in on_side) / sw if sw else 1.0)
    pf = portfolio(open_positions, instrument, side, cfg['currency_budget'])
    mult = 0.0 if f <= 0 or f_ref <= 0 else min(cfg['size_cap'], f / f_ref) * confidence * pf['multiplier']
    edge_p = p_final - base
    contrib = []
    total = sum(x['weight'] * (x['p'] - 0.5) for x in on_side)
    for x in active:
        share = x['weight'] * (x['p'] - 0.5)
        pp = 0.0 if not total else 100 * (p_final - 0.5) * share / total if x['side'] == side else -100 * x['weight'] * (x['p'] - 0.5)
        contrib.append({'view': x['kind'], 'family': x['family'], 'side': x['side'], 'pp': round(pp, 2)})
    reasons = []
    decision = 'TAKE'
    if p_final < cfg['take_p']:
        decision = 'SKIP'
        reasons.append(f"probability {round(100 * p_final)} % is below the take level {round(100 * cfg['take_p'])} %")
    if edge_p <= 0:
        decision = 'SKIP'
        reasons.append(f"no edge over the random baseline ({round(100 * p_final)} % against {round(100 * base)} %)")
    if pf['multiplier'] <= 0:
        decision = 'SKIP'
        reasons.extend(pf['notes'])
    if research_only and decision == 'TAKE':
        reasons.append('research view: candidates or a manual pick were used — shown, never executed')
    counter = []
    if m.get('used'):
        for j, (feat, val) in enumerate(BINARY, start=1):
            x2 = features(ctx_now[side], agreement)
            x2[j] = 1.0 - x2[j]
            p2 = logistic_p(m['w'], x2)
            d2 = 'TAKE' if p2 >= cfg['take_p'] and p2 - base > 0 else 'SKIP'
            if d2 != decision:
                counter.append(f"if {tc.LABELS[feat].lower()} {'becomes' if x2[j] else 'stops being'} {val.lower().replace('_', ' ')}: "
                               f"{round(100 * p2)} % → {d2}")
    for x in on_side:
        counter.append(f"if {x['kind']} loses its {side.lower()} side, its {round(100 * x['weight'])} % weight leaves the decision")
    return {**out, 'decision': decision, 'side': side, 'p': round(p_final, 4), 'p_table': round(p_table, 4), 'baseline_p': round(base, 4),
            'edge_p': round(edge_p, 4), 'agreement': round(agreement, 3), 'payoff_ratio': round(b, 3), 'kelly': round(f, 4),
            'confidence': round(confidence, 3), 'size_multiplier': round(mult, 3), 'portfolio': pf, 'meta': {k: v for k, v in m.items() if k not in ('w', 'means')},
            'contributions': contrib, 'counterfactual': counter[:8], 'why': reasons, 'views': _strip(views), 'research_only': research_only,
            'support': {k: round(v, 4) for k, v in support.items()}}


def _strip(views: list[dict]) -> list[dict]:
    return [{k: v for k, v in x.items() if k != 'events'} | {'events': len(x['events'])} for x in views]


def now_iso(t) -> str:
    return t.isoformat() if isinstance(t, datetime) else str(t)
