"""Strategy signals and decisions (Stage 4 · the output of a running strategy).

Why it exists: a strategy's output must be recorded, checked and turned into exactly one decision per deployment,
with the reason for every refusal visible, before anything is sized or sent.
Purpose: create a signal (from the runtime on a closed bar, or by hand), validate it (deployment active, live and
fresh price, spread against ATR, market open, event risk, duplicate, minimum strength), decide the deployment's
target (latest signal, or N agreeing signals), compare with the position held, and pass the order needed to risk and
execution; expire and cancel signals; measure each signal's forward return (signal quality), from the bar the signal
fell in, and the same net of the spread paid at the decision.
Responsibilities: tr_signals, tr_signal_events, tr_intents. Signal states: NEW → VALID → ACTED, or REJECTED / EXPIRED
/ CANCELLED.
Must never: size or send an order itself (risk sizes, execution sends), or skip validation for a manual signal.
Dependencies: trading.common, trading.risk, trading.oms, trading.portfolio, md.markets, intel.workspace.
Consumers: trading.runtime, trading_api.
Architectural position: the output side of Stage 4 (a running strategy's signal and its decision), before risk (Stage
5) and execution (Stage 7). How the decision reaches execution is the deployment's execution policy (trading.handoff):
AUTO places the order now, APPROVE leaves it waiting in the execution queue, SIGNAL_ONLY records it. Manual signals are
an operator's decision and are always placed — except that a version not approved (a 0.72.0 shadow draft) only ever
records, whatever the policy or source.
Selection (0.73.0): with the desk's policy on, a runtime entry passes only if its trade idea (trading.ideas) meets
it — refused at the 'selection' stage with every reason otherwise; a passing entry takes the idea's stop, target, size
basis and (pullback) entry. Exits, reductions and manual signals are never filtered.
Note on time: the bar timestamp identifies the bar opening, and runtime evidence records when it closed. The
operational clock still governs freshness, market-session safety and expiration at execution.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..md import markets
from . import handoff, ideas, oms, portfolio, risk
from .common import D, TIMEFRAME_SECONDS, ZERO, data_source, deployments, instrument, quote, settings

log = logging.getLogger(__name__)

SIDE_TARGET = {'BUY': 'LONG', 'SELL': 'SHORT', 'FLAT': 'FLAT'}


def _event(db, signal_id, state: str, detail: str, actor: str) -> None:
    db.execute('INSERT INTO tr_signal_events(signal_id, state, detail, actor) VALUES (%s,%s,%s,%s)', (str(signal_id), state, detail[:1000], actor))


def _set(db, signal_id, state: str, actor: str, detail: str = '', reasons: list[str] | None = None) -> None:
    db.execute('UPDATE tr_signals SET state=%s, reasons=COALESCE(%s, reasons), updated_at=now() WHERE id=%s',
               (state, json.dumps(reasons) if reasons is not None else None, str(signal_id)))
    _event(db, signal_id, state, detail, actor)


def create(db, dep: dict, *, side: str, strength: int, bar_time: datetime, timeframe: str, features: dict, explanation: list[str],
           source: str, actor: str, price: Decimal | None, bar_evidence: dict | None = None,
           expires_from: datetime | None = None) -> dict | None:
    """Record a signal (once per deployment and bar for the runtime). Returns None when that bar already has one.
    expires_from (1.25.0): a manual signal is stamped with the last closed bar but its expiry runs from when it was made."""
    closed_at = (bar_evidence or {}).get('closed_at')
    event_time = expires_from or (datetime.fromisoformat(closed_at) if closed_at else bar_time)
    expiry = event_time + timedelta(seconds=TIMEFRAME_SECONDS.get(timeframe, 60) * int(dep.get('signal_expiry_bars') or 2))
    stored_features = {k: v for k, v in features.items() if isinstance(v, (int, float)) and k in KEEP}
    if bar_evidence is not None:
        stored_features['_workspace_bar'] = bar_evidence
    row = db.execute("""INSERT INTO tr_signals(id, deployment_id, strategy_id, strategy_version_id, account_id, instrument_id, timeframe, bar_time, side, strength,
                                horizon_bars, expires_at, source, features, explanation, price, created_by)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT DO NOTHING RETURNING *""",
                     (uuid4(), str(dep['id']), str(dep['strategy_id']), str(dep['strategy_version_id']), str(dep['account_id']), str(dep['instrument_id']),
                      timeframe, bar_time, side, max(0, min(100, int(strength))), 10, expiry, source,
                      json.dumps(stored_features),
                      json.dumps(explanation), price, actor)).fetchone()
    if not row:
        return None
    _event(db, row['id'], 'NEW', '; '.join(explanation)[:1000], actor)
    return dict(row)


KEEP = {'close', 'atr14', 'atr_pct', 'rsi14', 'adx14', 'ema20', 'ema50', 'ema200', 'macd_hist', 'zscore20', 'rel_volume20', 'bb_width_pct', 'er20'}


def validate(db, sig: dict, dep: dict, now: datetime, cfg: dict, q: dict | None) -> list[str]:
    reasons: list[str] = []
    if dep['status'] != 'ACTIVE':
        reasons.append(f"DEPLOYMENT_NOT_ACTIVE: the deployment is {dep['status'].lower()}")
    if sig['expires_at'] <= now:
        reasons.append('EXPIRED_ON_ARRIVAL: the signal expired before it was checked')
    if q is None:
        reasons.append('NO_PRICE: no live price for this instrument')
    else:
        age = (now - q['received_at']).total_seconds()
        if age > int(cfg['max_quote_age_seconds']):
            reasons.append(f"STALE_PRICE: the last price is {age:.0f} s old (limit {cfg['max_quote_age_seconds']} s)")
        atr = D((sig.get('features') or {}).get('atr14'))
        if atr is not None and atr.is_finite() and atr > 0:
            spread = (D(q['ask']) - D(q['bid'])) * 100
            limit = D(cfg['max_spread_atr_pct'])
            if spread > atr * limit:
                reasons.append(f"SPREAD_TOO_WIDE: spread is {spread / atr:.4g}% of ATR (limit {limit.normalize()}%)")
    market = markets.market_for(dep.get('instrument_market'), q['broker_symbol'] if q else '', dep.get('platform') or '', dep.get('asset_class') or '')
    from . import reference   # 1.26.0 (CR-21): an exchange holiday is a closed market for a signal too
    if not reference.is_open(db, market, now, dep.get('instrument_id')):
        reasons.append(f'MARKET_CLOSED: {market} is closed')
    if cfg.get('block_on_event'):
        from ..intel import engine as intel_engine, workspace
        try:
            window = int(intel_engine.settings().get('event_window_minutes') or 30)   # Market intelligence › Engine settings
            near = workspace.event_risk(dep['instrument_symbol'], dep.get('base_currency'), dep.get('quote_currency'), now, window,
                                        workspace.events(now - timedelta(minutes=window), now + timedelta(minutes=window)), market)
        except Exception as exc:  # noqa: BLE001 - 0.76.0: an unreadable calendar is unknown evidence, not "no events"
            near = None
            reasons.append(f'EVENT_CHECK_UNAVAILABLE: the economic calendar could not be read ({type(exc).__name__}); '
                           'block-on-event cannot be confirmed')
        if near:
            reasons.append('EVENT_RISK: ' + ', '.join(f"{e['currency']} {e['title']}" for e in near)[:200])
    if sig['strength'] < int(cfg.get('min_strength') or 0):
        reasons.append(f"WEAK_SIGNAL: strength {sig['strength']} below the minimum {cfg['min_strength']}")
    dup = db.execute("SELECT 1 FROM tr_signals WHERE deployment_id=%s AND id<>%s AND side=%s AND state='VALID' AND expires_at > %s",
                     (str(dep['id']), str(sig['id']), sig['side'], now)).fetchone()
    if dup:
        reasons.append('DUPLICATE: the same signal is already live for this deployment')
    return reasons


def decide(db, sig: dict, dep: dict, cfg: dict) -> tuple[str | None, str]:
    """The deployment's target position from its valid signals."""
    target = SIDE_TARGET[sig['side']]
    if cfg.get('decision_mode') == 'AGREE' and target != 'FLAT':
        n = int(cfg.get('agree_count') or 2)
        recent = db.execute("SELECT side FROM tr_signals WHERE deployment_id=%s AND state IN ('VALID','ACTED') AND side<>'FLAT' "
                            "AND (bar_time, created_at, id) <= (%s, %s, %s) ORDER BY bar_time DESC, created_at DESC, id DESC LIMIT %s",
                            (str(dep['id']), sig['bar_time'], sig['created_at'], sig['id'], n)).fetchall()
        if len(recent) < n or any(r['side'] != sig['side'] for r in recent):
            return None, f'waiting for {n} agreeing signals'
    return target, 'latest signal' if cfg.get('decision_mode') != 'AGREE' else 'signals agree'


def process(db, sig: dict, dep: dict, now: datetime, actor: str = 'runtime') -> dict:
    """Validate → decide → order (sized and checked by risk, executed by the order engine)."""
    cfg = settings(db)
    src = data_source(db, dep)
    q = quote(db, dep['account_id'], dep['instrument_id'], src)
    problems = validate(db, sig, dep, now, cfg, q)
    if problems:
        _set(db, sig['id'], 'REJECTED', 'validation', '; '.join(problems), problems)
        return {'state': 'REJECTED', 'reasons': problems}
    _set(db, sig['id'], 'VALID', 'validation', 'all checks passed', [])
    target, why = decide(db, sig, dep, cfg)
    if target is None:
        return {'state': 'VALID', 'note': why}
    current = portfolio.position_qty(db, dep['account_id'], dep['instrument_id'], dep['id'], dep.get('mode') or 'PAPER')
    # An earlier order of this deployment still working (or with an unknown outcome) settles first: deciding from the
    # position alone could double it.
    working = db.execute("SELECT client_order_id, state FROM oms_orders WHERE deployment_id=%s AND state = ANY(%s) ORDER BY created_at DESC LIMIT 1",
                         (str(dep['id']), list(oms.OPEN))).fetchone()
    if not working:
        algo = db.execute("SELECT algo, state FROM ex_parent_orders WHERE deployment_id=%s AND state IN ('WORKING','PAUSED') LIMIT 1", (str(dep['id']),)).fetchone()
        if algo:
            return _intent(db, sig, dep, target, current, None, 'REFUSED',
                           [f"WORKING_ORDER: a {algo['algo']} execution of this deployment is {algo['state'].lower()}; the next decision waits for it"])
    if working:
        why = (f"WORKING_ORDER: order {working['client_order_id'][:12]}… is {working['state'].lower().replace('_', ' ')}"
               + ('; its outcome at the broker is being looked up' if working['state'] == 'UNKNOWN' else '; the next decision waits for it'))
        return _intent(db, sig, dep, target, current, None, 'REFUSED', [why])
    # 0.73.0 selection: the desk's policy filters entries only (never an exit or a reduction); a manual signal is the
    # operator's own decision and passes.
    sel = ideas.selection(dep.get('selection'))
    idea = sig.get('idea')
    opening = target != 'FLAT' and not ((target == 'LONG' and current > 0) or (target == 'SHORT' and current < 0))
    use_idea = sel.enabled and opening and sig['source'] == 'RUNTIME'
    if opening and dep.get('applies_to') and dep.get('instrument_symbol') not in dep['applies_to']:
        # 0.75.0: a strategy limited to other instruments opens nothing here (exits and reductions still pass)
        return _intent(db, sig, dep, target, current, None, 'REFUSED',
                       [f"STRATEGY_NOT_APPLICABLE: {dep.get('strategy_code')} runs only on {', '.join(dep['applies_to'][:6])}"], stage='selection')
    # 1.31.0 (SI-4): one decision pipeline. Each stage of the deployment's pipeline is ON (may refuse), ADVISORY (recorded
    # in the trace, never refuses) or OFF (skipped). An empty pipeline keeps every stage ON (the behaviour before 1.31.0).
    pipe = _pipeline(dep)
    steps = sig.setdefault('_steps', [{'stage': 'logic', 'mode': 'ON', 'result': 'PASS', 'detail': f'target {target}'}])

    def stage(name: str, held: list, label: str):
        mode = pipe[name]
        if mode == 'OFF':
            steps.append({'stage': name, 'mode': 'OFF', 'result': 'SKIPPED', 'detail': ''})
            return None
        steps.append({'stage': name, 'mode': mode, 'result': ('HOLD' if mode == 'ON' else 'ADVISORY') if held else 'PASS', 'detail': '; '.join(held)[:500]})
        if held and mode == 'ON':
            return _intent(db, sig, dep, target, current, None, 'REFUSED', held, stage=label)
        return None
    if use_idea and pipe['selection_policy'] != 'OFF':
        held = ideas.verdict(idea, sel)
        if sel.conflict == 'SKIP':
            clash = ideas.conflict(db, dep, sig['side'])
            if clash:
                held.append(clash)
        out = stage('selection_policy', held, 'selection')
        if out:
            return out
    elif opening and sig['source'] == 'RUNTIME' and sel.confirm and pipe['timeframe_confirm'] != 'OFF':   # 0.80.0: confirmation timeframes, policy off
        out = stage('timeframe_confirm', ideas.confirmed(idea, sel), 'selection')
        if out:
            return out
    if opening and sig['source'] == 'RUNTIME' and sel.decision and pipe['desk_decision'] != 'OFF':   # 0.82.0: the desk's engine / AI analyst / route
        from . import decision
        out = stage('desk_decision', decision.gate(db, sig, dep, src, sel.decision), 'decision')
        if out:
            return out
    regime_note = None
    if opening and sig['source'] == 'RUNTIME' and pipe['regime_check'] != 'OFF':
        # 1.30.0 (SI-9): the strategy case's allowed regimes — REFUSE or a warning note, by mode (Strategy settings › regime)
        regime_note = _regime(db, dep)
        if regime_note and regime_note[0] == 'REFUSE' and pipe['regime_check'] == 'ADVISORY':
            regime_note = ('WARN', regime_note[1])
        steps.append({'stage': 'regime_check', 'mode': pipe['regime_check'], 'result': ('HOLD' if regime_note[0] == 'REFUSE' else 'WARN') if regime_note else 'PASS',
                      'detail': regime_note[1] if regime_note else ''})
        if regime_note and regime_note[0] == 'REFUSE':
            return _intent(db, sig, dep, target, current, None, 'REFUSED', [regime_note[1]], stage='regime')
    want, note = ZERO, ''
    if target != 'FLAT':
        if (target == 'LONG' and current > 0) or (target == 'SHORT' and current < 0):
            want = current  # already on that side: keep the position (no pyramiding)
        else:
            raw, note = risk.size(db, dep, q['mid'], (sig.get('features') or {}).get('atr14'), D(idea['risk']) if use_idea else None,
                                  side='BUY' if target == 'LONG' else 'SELL')
            if raw is None:
                return _intent(db, sig, dep, target, current, None, 'REFUSED', [note])
            if use_idea and sel.size_by_confidence:
                factor = Decimal(max(25, min(100, int(idea['confidence'])))) / 100
                raw, note = raw * factor, f"{note}; × {factor} confidence".lstrip('; ')
            qty, problem = risk.lot(db, dep['instrument_id'], raw * Decimal(dep.get('allocation_weight_bps') or 10000) / 10000)
            if problem:
                return _intent(db, sig, dep, target, current, qty, 'REFUSED', [problem])
            want = qty if target == 'LONG' else -qty
    if regime_note:   # WARN: trades, and the sizing note carries the warning
        note = f"{note}; warning {regime_note[1]}".lstrip('; ')
    delta = want - current
    if delta == 0:
        return _intent(db, sig, dep, target, current, want, 'NO_CHANGE', [])
    intent_id = uuid4()
    stop_loss, take_profit = protective_levels(dep, target, want, current, q, (sig.get('features') or {}).get('atr14'))
    if use_idea:
        stop_loss, take_profit = D(idea['stop']), D(idea['target'])   # the idea's own levels (strategy line, swing or ATR; R target)
    pol = handoff.policy(dep)
    if dep.get('role') == 'SHADOW':
        # 1.32.0: a shadow run (a challenger beside its champion) records every decision and never orders, from any source.
        return handoff.record(db, sig, dep, target=target, current=current, want=want, stop=stop_loss, take=take_profit, q=q,
                              note=note, reasons=['SHADOW run: recorded only, never ordered'])
    if dep.get('version_state') != 'APPROVED':
        # A shadow run of a draft version (0.72.0): recorded only, whatever the hand-off says — a draft never orders.
        return handoff.record(db, sig, dep, target=target, current=current, want=want, stop=stop_loss, take=take_profit, q=q,
                              note=note, reasons=[f"SHADOW: v{dep.get('version_number')} is {str(dep.get('version_state')).lower()}, not approved; recorded only"])
    if sig['source'] == 'RUNTIME' and pol['handoff'] == 'APPROVE':
        return handoff.pend(db, sig, dep, target=target, current=current, want=want, stop=stop_loss, take=take_profit, q=q, note=note, now=now)
    if sig['source'] == 'RUNTIME' and pol['handoff'] == 'SIGNAL_ONLY':
        return handoff.record(db, sig, dep, target=target, current=current, want=want, stop=stop_loss, take=take_profit, q=q, note=note)
    side = 'BUY' if delta > 0 else 'SELL'
    otype, limit, tif = handoff.order_terms(pol, side, q, D(instrument(db, dep['instrument_id']).get('tick_size')) or Decimal('0.00001'))
    if use_idea and sel.entry == 'PULLBACK':
        # shortcut: the pullback limit lives for the trading day (DAY), not for exactly N bars; a bar-count expiry needs OMS support
        otype, limit, tif = 'LIMIT', D(idea['entry']), 'DAY'
    order = oms.place(db, account_id=dep['account_id'], instrument_id=dep['instrument_id'], side=side, quantity=abs(delta), order_type=otype, limit_price=limit,
                      time_in_force=tif, mode=dep.get('mode') or 'PAPER', deployment=dep, intent_id=intent_id, seed=f"intent:{dep['id']}:{sig['id']}", actor=actor,
                      source=('REALIGN' if sig.get('realign') else 'RUNTIME') if sig['source'] == 'RUNTIME' else 'MANUAL', at=now, data_source=src,
                      stop_loss=stop_loss, take_profit=take_profit)
    refused = order['state'] == 'REJECTED'
    _intent(db, sig, dep, target, current, want, 'REFUSED' if refused else 'ORDERED', order.get('reasons') or [], intent_id=intent_id, order_id=order['id'])
    db.execute('UPDATE tr_intents SET side=%s, quantity=%s, order_type=%s, limit_price=%s, time_in_force=%s, stop_loss=%s, take_profit=%s, decision_bid=%s, '
               'decision_ask=%s, sizing_note=%s, decided_by=%s, decided_at=now() WHERE id=%s',
               (side, abs(delta), otype, limit, tif, stop_loss, take_profit, q and q['bid'], q and q['ask'], note or None, actor, str(intent_id)))
    _set(db, sig['id'], 'REJECTED' if refused else 'ACTED', 'risk' if refused else 'execution',
         ('; '.join(order.get('reasons') or [])) if refused else f"order {order['client_order_id']} {order['state'].lower()} ({note or 'kept size'})",
         order.get('reasons') if refused else None)
    return {'state': 'REJECTED' if refused else 'ACTED', 'order': order}


def protective_levels(dep: dict, target: str, want: Decimal, current: Decimal, q: dict | None, atr) -> tuple[Decimal | None, Decimal | None]:
    """Stop-loss and take-profit for an order that opens (or reverses) a position: entry ∓ ATR × the deployment's
    multiples (a RISK_PCT size without its own stop uses its atr_multiple, so the sized-for stop is the placed stop)."""
    if target == 'FLAT' or q is None or not atr or (want > 0) == (current > 0) and current != 0:
        return None, None
    p = dep.get('protect') or {}
    sizing = dep.get('sizing') or {}
    stop_atr = p.get('stop_atr') or (sizing.get('atr_multiple') if sizing.get('method') == 'RISK_PCT' else None)
    take_atr = p.get('take_atr')
    a = Decimal(str(atr))
    long = want > 0
    entry = q['ask'] if long else q['bid']
    stop = (entry - a * Decimal(str(stop_atr)) if long else entry + a * Decimal(str(stop_atr))) if stop_atr else None
    take = (entry + a * Decimal(str(take_atr)) if long else entry - a * Decimal(str(take_atr))) if take_atr else None
    return (stop if stop and stop > 0 else None), (take if take and take > 0 else None)


def _intent(db, sig, dep, target, current, want, outcome, reasons, intent_id=None, order_id=None, stage='risk') -> dict:
    db.execute('INSERT INTO tr_intents(id, signal_id, deployment_id, account_id, instrument_id, target, current_qty, target_qty, outcome, reasons, order_id) '
               'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (intent_id or uuid4(), str(sig['id']), str(dep['id']), str(dep['account_id']), str(dep['instrument_id']), target, current, want, outcome,
                json.dumps(reasons), str(order_id) if order_id else None))
    _trace(db, sig, dep, target, current, want, outcome, reasons, stage)
    if outcome == 'REFUSED' and not order_id:
        _set(db, sig['id'], 'REJECTED', stage, '; '.join(reasons), reasons)
    elif outcome == 'NO_CHANGE':
        _set(db, sig['id'], 'ACTED', 'decision', f'position already {target.lower()}')
    return {'state': outcome, 'reasons': reasons}


def _pipeline(dep: dict) -> dict:
    p = dep.get('pipeline') or {}
    out = {k: 'ON' for k in ('logic', 'timeframe_confirm', 'selection_policy', 'desk_decision', 'regime_check', 'risk_sizing')}
    out.update({k: v for k, v in p.items() if k in out and v in ('ON', 'ADVISORY', 'OFF')})
    out['logic'] = out['risk_sizing'] = 'ON'   # the strategy itself and risk can always decide
    return out


def _rule_values(dep: dict, features: dict) -> list[dict]:
    """SI-16: each condition of a RULES strategy with its value on the decision bar (crosses need the previous bar too)."""
    if dep.get('algorithm') != 'RULES':
        return []
    from .algorithms import Condition, _value
    out = []
    for group in ('long_entry', 'long_exit', 'short_entry', 'short_exit'):
        for c in (dep.get('parameters') or {}).get(group) or []:
            try:
                cond = Condition.model_validate(c)
            except Exception:  # noqa: BLE001
                continue
            a, x = features.get(cond.field), _value(cond.value, features)
            holds = None
            if a is not None and x is not None and cond.op in ('>', '<', '>=', '<='):
                a, x = float(a), float(x)
                holds = {'>': a > x, '<': a < x, '>=': a >= x, '<=': a <= x}[cond.op]
            out.append({'group': group, 'rule': f'{cond.field} {cond.op.lower().replace("_", " ")} {cond.value}', 'left': a, 'right': x, 'holds': holds})
    return out


def _regime(db, dep) -> tuple[str, str] | None:
    """The live regime check of the strategy case; an error in it never blocks trading on its own (it is logged)."""
    try:
        with db.transaction():
            from ..stratintel import research
            case = db.execute('SELECT * FROM si_cases WHERE strategy_id=%s', (str(dep['strategy_id']),)).fetchone()
            return research.live_check(db, dep, dict(case) if case else None)
    except Exception:  # noqa: BLE001
        log.exception('regime check failed for deployment %s', dep.get('id'))
        return None


def _trace(db, sig, dep, target, current, want, outcome, reasons, stage) -> None:
    """1.30.0 (SI-19): every decision with its context, for "why did (or didn't) it trade" — kept traces_keep_days."""
    try:
        with db.transaction():
            f = sig.get('features') or {}
            ctx = {k: str(f[k]) for k in ('atr14', 'rsi14', 'adx14', 'close', 'ema20', 'ema50') if f.get(k) is not None}
            ctx |= {'side': sig.get('side'), 'strength': sig.get('strength'), 'source': sig.get('source'), 'bar_time': str(sig.get('bar_time'))}
            steps = list(sig.get('_steps') or [])
            if outcome in ('ORDERED', 'REFUSED') and stage == 'risk':
                steps.append({'stage': 'risk_sizing', 'mode': 'ON', 'result': 'PASS' if outcome == 'ORDERED' else 'HOLD', 'detail': '; '.join(reasons)[:500]})
            conds = _rule_values(dep, f)
            if conds:
                steps.append({'stage': 'conditions', 'mode': 'INFO', 'result': 'VALUES', 'conditions': conds})
            db.execute('INSERT INTO si_traces(id, deployment_id, signal_id, outcome, stage, target, current_qty, target_qty, reasons, context, steps) '
                       'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                       (uuid4(), str(dep['id']), str(sig['id']), outcome, stage, target, current, want, json.dumps(reasons, default=str),
                        json.dumps(ctx, default=str), json.dumps(steps, default=str)))
    except Exception:  # noqa: BLE001 - a trace never stops a decision
        log.exception('decision trace failed')


def expire(db, now: datetime) -> int:
    rows = db.execute("UPDATE tr_signals SET state='EXPIRED', updated_at=now() WHERE state IN ('NEW','VALID') AND expires_at <= %s RETURNING id", (now,)).fetchall()
    for r in rows:
        _event(db, r['id'], 'EXPIRED', 'expiry passed', 'runtime')
    return len(rows)


class ManualIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    deployment_id: UUID
    side: Literal['BUY', 'SELL', 'FLAT']
    strength: int = Field(60, ge=0, le=100)
    reason: str = Field(min_length=5, max_length=500)


def manual(actor: str, data: ManualIn) -> dict:
    """An operator's signal on a deployment: same validation, decision, risk and execution as the runtime's."""
    with store.transaction('write') as db:
        deps = deployments(db, None, data.deployment_id)
        if not deps:
            raise HTTPException(404, 'Deployment not found.')
        dep = deps[0]
        now = datetime.now(timezone.utc)
        tf = dep['parameters'].get('timeframe', 'H1')
        snap = db.execute('SELECT features, bar_time FROM intel_snapshot s WHERE s.account_id=%s AND s.broker_symbol=%s AND s.timeframe=%s',
                          (*(data_source(db, dep) or (None, None)), tf)).fetchone()
        # 1.25.0 (G-18): governed event time — the deployment's last closed bar, not the server clock. With no bar yet
        # (no market intelligence for this source), the clock is used and the explanation says so.
        fresh = snap and snap['bar_time'] and now - snap['bar_time'] <= timedelta(seconds=3 * TIMEFRAME_SECONDS.get(tf, 3600))
        bar_time = snap['bar_time'] if fresh else now
        stamp = f"bar {bar_time.isoformat()}" if fresh else 'no recent closed bar: stamped with the server clock'
        sig = create(db, dep, side=data.side, strength=data.strength, bar_time=bar_time, timeframe=tf, expires_from=now,
                     features=(snap and snap['features']) or {}, explanation=[f'Manual: {data.reason}', f'Time: {stamp}'],
                     source='MANUAL', actor=actor, price=None)
        store.audit(db, actor, 'MANUAL_SIGNAL', 'signal', sig['id'], None, store.clean(sig), data.reason)
        result = process(db, sig, dep, now, actor)
        return {'signal': store.clean(db.execute('SELECT * FROM tr_signals WHERE id=%s', (sig['id'],)).fetchone()), 'result': store.clean(result) if isinstance(result, dict) else result}


def cancel(actor: str, signal_id: UUID, reason: str) -> dict:
    with store.transaction('write') as db:
        s = db.execute('SELECT * FROM tr_signals WHERE id=%s FOR UPDATE', (signal_id,)).fetchone()
        if not s:
            raise HTTPException(404, 'Signal not found.')
        if s['state'] not in ('NEW', 'VALID'):
            raise HTTPException(409, f"A {s['state'].lower()} signal cannot be cancelled.")
        _set(db, signal_id, 'CANCELLED', actor, reason)
        store.audit(db, actor, 'CANCEL_SIGNAL', 'signal', signal_id, store.clean(s), {'state': 'CANCELLED'}, reason)
        return store.clean(db.execute('SELECT * FROM tr_signals WHERE id=%s', (signal_id,)).fetchone())


def evaluate_quality(db, now: datetime, closes: dict) -> int:
    """Forward return of each signal at its horizon, signed by its side (+ = the market went the signal's way).
    `closes` maps (deployment_id) → [(bar_time, close)] of its strategy timeframe, from the runtime."""
    n = 0
    rows = db.execute("SELECT id, deployment_id, bar_time, side, horizon_bars, timeframe, price FROM tr_signals WHERE forward_return_pct IS NULL "
                      "AND side <> 'FLAT' AND deployment_id IS NOT NULL AND bar_time < %s ORDER BY bar_time LIMIT 500", (now,)).fetchall()
    for r in rows:
        series = closes.get(str(r['deployment_id']))
        if not series:
            continue
        # The bar the signal was decided on: its own bar (runtime), or the last bar closed before it (a manual signal
        # is stamped with the time it was raised, which falls inside a bar).
        idx = next((i for i in range(len(series) - 1, -1, -1) if series[i][0] <= r['bar_time']), None)
        if idx is None or idx + r['horizon_bars'] >= len(series):
            continue
        start, end = series[idx][1], series[idx + r['horizon_bars']][1]
        if not start:
            continue
        ret = (end / start - 1) * 100 * (1 if r['side'] == 'BUY' else -1)
        db.execute('UPDATE tr_signals SET forward_return_pct=%s, evaluated_at=now() WHERE id=%s', (round(ret, 6), r['id']))
        n += 1
    return n


def quality(db) -> list[dict]:
    """Were the signals right? Per strategy, instrument and timeframe: the move over the horizon signed by side, and
    the same net of the spread paid at the decision (half-spread in, half-spread out = one spread, from the intent's
    bid and ask): a strategy can be right more often than not and still lose to cost."""
    rows = db.execute("""SELECT s.strategy_id, st.code AS strategy, i.symbol, s.timeframe, count(*) AS signals,
                                count(*) FILTER (WHERE s.forward_return_pct IS NOT NULL) AS measured,
                                count(*) FILTER (WHERE s.forward_return_pct > 0) AS right,
                                avg(s.forward_return_pct) AS avg_return_pct,
                                avg(c.cost_pct) FILTER (WHERE s.forward_return_pct IS NOT NULL) AS avg_cost_pct,
                                count(*) FILTER (WHERE s.forward_return_pct IS NOT NULL AND c.cost_pct IS NOT NULL
                                                 AND s.forward_return_pct > c.cost_pct) AS right_after_cost,
                                count(*) FILTER (WHERE s.forward_return_pct IS NOT NULL AND c.cost_pct IS NOT NULL) AS measured_with_cost,
                                count(*) FILTER (WHERE s.state='REJECTED') AS rejected, count(*) FILTER (WHERE s.state='ACTED') AS acted
                         FROM tr_signals s JOIN cfg_strategies st ON st.id=s.strategy_id JOIN cfg_instruments i ON i.id=s.instrument_id
                         LEFT JOIN LATERAL (SELECT 100 * (t.decision_ask - t.decision_bid) / NULLIF((t.decision_ask + t.decision_bid) / 2, 0) AS cost_pct
                                            FROM tr_intents t WHERE t.signal_id = s.id AND t.decision_bid IS NOT NULL ORDER BY t.created_at DESC LIMIT 1) c ON true
                         GROUP BY 1, 2, 3, 4 ORDER BY 2, 3""").fetchall()
    out = []
    for r in rows:
        r = store.clean(r)
        r['hit_rate_pct'] = round(100 * r['right'] / r['measured'], 1) if r['measured'] else None
        r['hit_rate_after_cost_pct'] = round(100 * r['right_after_cost'] / r['measured_with_cost'], 1) if r['measured_with_cost'] else None
        ret, cost = r.get('avg_return_pct'), r.get('avg_cost_pct')
        r['net_return_pct'] = None if ret is None or cost is None else float(ret) - float(cost)
        out.append(r)
    return out


def listing(db, state: str | None = None, deployment_id=None, limit: int = 300) -> list[dict]:
    where, args = ['TRUE'], []
    if state:
        where.append('s.state=%s'); args.append(state)
    if deployment_id:
        where.append('s.deployment_id=%s'); args.append(str(deployment_id))
    rows = db.execute(f"""SELECT s.*, st.code AS strategy_code, v.number AS version_number, i.symbol, a.code AS account_code, d.mode
                          FROM tr_signals s LEFT JOIN cfg_strategies st ON st.id=s.strategy_id LEFT JOIN cfg_strategy_versions v ON v.id=s.strategy_version_id
                          JOIN cfg_instruments i ON i.id=s.instrument_id JOIN cfg_accounts a ON a.id=s.account_id LEFT JOIN cfg_deployments d ON d.id=s.deployment_id
                          WHERE {' AND '.join(where)} ORDER BY s.created_at DESC LIMIT %s""", [*args, limit]).fetchall()
    return [store.clean(r) for r in rows]


def history(db, signal_id: UUID) -> dict:
    s = db.execute('SELECT * FROM tr_signals WHERE id=%s', (signal_id,)).fetchone()
    if not s:
        raise HTTPException(404, 'Signal not found.')
    ev = db.execute('SELECT * FROM tr_signal_events WHERE signal_id=%s ORDER BY id', (signal_id,)).fetchall()
    intent = db.execute('SELECT * FROM tr_intents WHERE signal_id=%s ORDER BY created_at DESC LIMIT 1', (signal_id,)).fetchone()
    return {**store.clean(s), 'events': [store.clean(e) for e in ev], 'intent': store.clean(intent)}


def instrument_name(db, instrument_id) -> str:
    return instrument(db, instrument_id).get('symbol', '?')
