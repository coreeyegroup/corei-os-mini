"""The Studio's views over one definition (1.31.0, SI-2/SI-24): Guided answers, a plain-language description, the
Rules rows, and the conversion of rules into a calculation graph.

Why it exists: retail traders start from an idea in words or a few answers (Streak's three steps); traders write
condition rows (Streak, Tradetron); builders and quants want the full graph (NinjaTrader's builder over real code). All of
them edit the same definition here, so a strategy started in one view can be continued in another.
Purpose: IDEAS (the guided entry ideas); guided(answers) → Definition with RULES logic; describe(text) → a guided draft
from a sentence, with what was understood and what was not (deterministic, no AI needed); rules_to_graph(definition) →
a STRATEGY_RULE calculation-graph definition (for the Graph view; it becomes a strategy once that graph is approved).
Must never: invent a number the user did not give (missing values keep the stated defaults, listed in `assumed`); write
anything (callers save); claim a conversion it cannot make (exit rules a graph latch cannot hold are refused with the
reason).
Dependencies: studio.definition, calc.nodes (feature names). Consumers: studio.service, studio_api.
Architectural position: Stage 4, builder views.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .definition import Context, Definition, Logic, Plan, TestSettings, Timeframes, Universe

IDEAS = {
    'TREND_FOLLOW': ('Trend following: enter when the fast EMA crosses the slow EMA, exit on the opposite cross',
                     [('ema20', 'CROSSES_ABOVE', 'ema50')], [('ema20', 'CROSSES_BELOW', 'ema50')]),
    'PULLBACK': ('Pullback in a trend: long when price is above EMA 50 and RSI dips under 40, exit when RSI passes 60',
                 [('close', '>', 'ema50'), ('rsi14', '<', '40')], [('rsi14', '>', '60')]),
    'MEAN_REVERSION': ('Mean reversion: long when RSI rises back above 30, exit at 50 (short mirrored at 70)',
                       [('rsi14', 'CROSSES_ABOVE', '30')], [('rsi14', '>=', '50')]),
    'BREAKOUT': ('Breakout: long when the close crosses above the 20-bar high, exit under the 20-bar low',
                 [('close', 'CROSSES_ABOVE', 'donchian_high20')], [('close', 'CROSSES_BELOW', 'donchian_low20')]),
    'MOMENTUM': ('Momentum: long when the MACD histogram turns positive with ADX above 20, exit when it turns negative',
                 [('macd_hist', 'CROSSES_ABOVE', '0'), ('adx14', '>', '20')], [('macd_hist', 'CROSSES_BELOW', '0')]),
    'BAND_REVERSION': ('Band reversion: long when the close comes back above the lower Bollinger band, exit at the middle',
                       [('close', 'CROSSES_ABOVE', 'bb_lower')], [('close', '>=', 'bb_mid')]),
}
MIRROR = {'>': '<', '<': '>', '>=': '<=', '<=': '>=', 'CROSSES_ABOVE': 'CROSSES_BELOW', 'CROSSES_BELOW': 'CROSSES_ABOVE'}
SHORT_LEVEL = {('rsi14', '30'): '70', ('rsi14', '40'): '60', ('rsi14', '60'): '40', ('rsi14', '50'): '50',
               ('close', 'donchian_high20'): 'donchian_low20', ('close', 'donchian_low20'): 'donchian_high20',
               ('close', 'bb_lower'): 'bb_upper', ('close', 'bb_upper'): 'bb_lower'}


class GuidedIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    idea: Literal['TREND_FOLLOW', 'PULLBACK', 'MEAN_REVERSION', 'BREAKOUT', 'MOMENTUM', 'BAND_REVERSION']
    symbols: list[str] = Field(default_factory=list, max_length=100)
    timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] = 'H1'
    direction: Literal['BOTH', 'LONG_ONLY', 'SHORT_ONLY'] = 'BOTH'
    stop_atr: Decimal | None = Field(Decimal('2'), gt=0, le=50)
    target_r: Decimal | None = Field(Decimal('2'), gt=0, le=50)
    risk_pct: Decimal | None = Field(None, gt=0, le=10)       # risk per trade (% of equity); None = fixed quantity
    quantity: Decimal = Field(Decimal(1), gt=0)
    confirm_timeframe: Literal['', 'M15', 'M30', 'H1', 'H4', 'D1'] = ''   # trade only with the higher-timeframe trend


def _short(cond: tuple) -> dict:
    f, op, v = cond
    return {'field': f, 'op': MIRROR[op], 'value': SHORT_LEVEL.get((f, v), v)}


def guided(a: GuidedIn) -> Definition:
    _, entry, exit_ = IDEAS[a.idea]
    params = {'long_entry': [{'field': f, 'op': o, 'value': v} for f, o, v in entry],
              'long_exit': [{'field': f, 'op': o, 'value': v} for f, o, v in exit_]}
    if a.direction != 'LONG_ONLY':
        params |= {'short_entry': [_short(c) for c in entry], 'short_exit': [_short(c) for c in exit_]}
    if a.direction == 'SHORT_ONLY':
        params['long_entry'], params['long_exit'] = [], []
    confirm = []
    if a.confirm_timeframe:
        confirm = [{'timeframe': a.confirm_timeframe, 'field': 'close', 'op': '>', 'value': 'ema50', 'side': 'LONG'},
                   {'timeframe': a.confirm_timeframe, 'field': 'close', 'op': '<', 'value': 'ema50', 'side': 'SHORT'}]
    sizing = {'method': 'RISK_PCT', 'risk_pct': str(a.risk_pct), 'atr_multiple': str(a.stop_atr or 2)} if a.risk_pct else \
        {'method': 'FIXED_QTY', 'quantity': str(a.quantity)}
    return Definition(universe=Universe(applies_to=[s.upper() for s in a.symbols]), timeframes=Timeframes(base=a.timeframe, confirm=confirm),
                      context=Context(), logic=Logic(algorithm='RULES', parameters=params, direction=a.direction),
                      plan=Plan(stop_atr=a.stop_atr, target_r=a.target_r), sizing=sizing, test_settings=TestSettings(),
                      notes=IDEAS[a.idea][0])


_TF = {'1m': 'M1', '1 min': 'M1', '5m': 'M5', '5 min': 'M5', '15m': 'M15', '15 min': 'M15', '30m': 'M30', '30 min': 'M30',
       '1h': 'H1', 'hourly': 'H1', '1 hour': 'H1', '4h': 'H4', '4 hour': 'H4', 'daily': 'D1', '1d': 'D1', 'day': 'D1'}
_FEATURE = {'ema 20': 'ema20', 'ema20': 'ema20', '20 ema': 'ema20', 'ema 50': 'ema50', 'ema50': 'ema50', '50 ema': 'ema50', 'ema 200': 'ema200',
            'ema200': 'ema200', '200 ema': 'ema200', 'rsi': 'rsi14', 'macd': 'macd_hist', 'adx': 'adx14', 'price': 'close', 'close': 'close',
            'vwap': 'vwap20', 'upper band': 'bb_upper', 'lower band': 'bb_lower', '20 day high': 'donchian_high20', '20 bar high': 'donchian_high20',
            '20 day low': 'donchian_low20', '20 bar low': 'donchian_low20'}


def describe(text: str) -> dict:
    """A guided draft from a sentence. Deterministic: recognised phrases become rules; the rest is listed as not understood."""
    t = ' ' + re.sub(r'\s+', ' ', text.lower()) + ' '
    understood, assumed = [], []
    tf = next((v for k, v in _TF.items() if f' {k} ' in t or f'{k} chart' in t or f'on {k}' in t), None)
    if not tf:
        tf, _ = 'H1', assumed.append('timeframe H1 (none named)')
    else:
        understood.append(f'timeframe {tf}')
    symbols = [s for s in re.findall(r'\b[A-Z][A-Z0-9&]{2,19}\b', text) if s not in ('EMA', 'RSI', 'MACD', 'ADX', 'ATR', 'VWAP', 'AND', 'OR', 'SMA', 'ATM', 'OTM', 'ITM')
               and not re.fullmatch(r'[MHD]\d{1,2}', s)]
    if symbols:
        understood.append('instruments ' + ', '.join(symbols))
    idea = None
    if 'cross' in t and ('ema' in t or 'moving average' in t):
        idea = 'TREND_FOLLOW'
    elif 'breakout' in t or 'breaks above' in t or 'high' in t and 'break' in t:
        idea = 'BREAKOUT'
    elif 'rsi' in t and ('oversold' in t or 'below 30' in t or 'under 30' in t or 'reversion' in t):
        idea = 'MEAN_REVERSION'
    elif 'pullback' in t or 'dip' in t:
        idea = 'PULLBACK'
    elif 'macd' in t or 'momentum' in t:
        idea = 'MOMENTUM'
    elif 'band' in t or 'bollinger' in t:
        idea = 'BAND_REVERSION'
    if idea:
        understood.append(f'idea {idea.lower().replace("_", " ")}')
    else:
        idea = 'TREND_FOLLOW'
        assumed.append('idea trend following (no known pattern named)')
    direction = 'LONG_ONLY' if re.search(r'\b(long only|only long|only buy|buy only)\b', t) else \
        'SHORT_ONLY' if re.search(r'\b(short only|only short|only sell)\b', t) else 'BOTH'
    stop = re.search(r'stop[^0-9]{0,12}(\d+(?:\.\d+)?)\s*(?:x\s*)?atr', t)
    target = re.search(r'(?:target|take profit|tp)[^0-9]{0,12}(\d+(?:\.\d+)?)\s*r\b', t)
    risk = re.search(r'risk[^0-9]{0,12}(\d+(?:\.\d+)?)\s*%', t)
    confirm = re.search(r'(daily|4h|1h|hourly) trend', t)
    if stop:
        understood.append(f'stop {stop.group(1)} ATR')
    else:
        assumed.append('stop 2 ATR')
    if target:
        understood.append(f'target {target.group(1)} R')
    else:
        assumed.append('target 2 R')
    if risk:
        understood.append(f'risk {risk.group(1)}% per trade')
    g = GuidedIn(idea=idea, symbols=symbols, timeframe=tf, direction=direction, stop_atr=Decimal(stop.group(1)) if stop else Decimal(2),
                 target_r=Decimal(target.group(1)) if target else Decimal(2), risk_pct=Decimal(risk.group(1)) if risk else None,
                 confirm_timeframe={'daily': 'D1', '4h': 'H4', '1h': 'H1', 'hourly': 'H1'}[confirm.group(1)] if confirm else '')
    if confirm:
        understood.append(f'confirmation on the {g.confirm_timeframe} trend')
    feats = sorted({v for k, v in _FEATURE.items() if k in t})
    return {'guided': g.model_dump(mode='json'), 'definition': guided(g).model_dump(mode='json'), 'understood': understood, 'assumed': assumed,
            'features_mentioned': feats, 'reading': f"{IDEAS[idea][0]}; {tf}; {direction.lower().replace('_', ' ')}.",
            'note': 'A draft to review: nothing is saved, approved or run until you save it in the Studio.'}


def rules_to_graph(d: Definition, name: str) -> dict:
    """RULES logic as a STRATEGY_RULE calculation graph: features → comparisons → AND → latch → rule. Exit rows a latch
    cannot express (an exit that is not the opposite entry) are refused with the reason."""
    from ..calc.nodes.sources import FEATURES
    p = d.logic.parameters or {}
    if p.get('long_exit') or p.get('short_exit'):
        raise HTTPException(422, 'A graph latch reverses on the opposite entry; separate exit rows stay in the Rules view (convert after removing '
                                 'them, or keep the strategy as rules — both run the same way).')
    nodes, edges, n = [], [], [0]

    def nid(prefix):
        n[0] += 1
        return f'{prefix}{n[0]}'

    def operand(v: str) -> str:
        try:
            float(v)
            i = nid('k')
            nodes.append({'id': i, 'type': 'source.constant', 'params': {'value': float(v)}})
        except ValueError:
            if v not in FEATURES:
                raise HTTPException(422, f'{v} is not a feature a graph can read (choose one of {", ".join(FEATURES)})') from None
            i = nid('f')
            nodes.append({'id': i, 'type': 'source.feature', 'params': {'name': v}})
        return f'{i}.value'

    def side(conds: list[dict]) -> str | None:
        outs = []
        for c in conds:
            a, b = operand(c['field']), operand(str(c['value']))
            if c['op'] in ('CROSSES_ABOVE', 'CROSSES_BELOW'):
                i = nid('x')
                nodes.append({'id': i, 'type': 'logic.crosses', 'params': {'direction': 'above' if c['op'] == 'CROSSES_ABOVE' else 'below'}})
            else:
                i = nid('c')
                nodes.append({'id': i, 'type': 'logic.compare', 'params': {'op': c['op']}})
            edges.extend([{'from': a, 'to': f'{i}.a'}, {'from': b, 'to': f'{i}.b'}])
            outs.append(f'{i}.out')
        while len(outs) > 1:
            i = nid('and')
            nodes.append({'id': i, 'type': 'logic.and', 'params': {}})
            edges.extend([{'from': outs.pop(0), 'to': f'{i}.a'}, {'from': outs.pop(0), 'to': f'{i}.b'}])
            outs.insert(0, f'{i}.out')
        return outs[0] if outs else None

    long_out, short_out = side(p.get('long_entry') or []), side(p.get('short_entry') or [])
    for label, out in (('long', long_out), ('short', short_out)):
        if out is None:
            i = nid('b')
            nodes.append({'id': i, 'type': 'source.constant_bool', 'params': {'value': False}})
            if label == 'long':
                long_out = f'{i}.value'
            else:
                short_out = f'{i}.value'
    nodes.append({'id': 'latch', 'type': 'logic.latch', 'params': {'direction': d.logic.direction}})
    nodes.append({'id': 'rule', 'type': 'output.rule', 'params': {'reason': name[:200]}})
    edges.extend([{'from': long_out, 'to': 'latch.long'}, {'from': short_out, 'to': 'latch.short'}, {'from': 'latch.target', 'to': 'rule.target'}])
    for k, node in enumerate(nodes):
        node['position'] = [240 * (k % 6), 140 * (k // 6)]
    definition = {'purpose': 'STRATEGY_RULE', 'nodes': nodes, 'edges': edges}
    from ..calc.run import GraphInvalid, compile_graph
    try:
        compile_graph(definition)
    except GraphInvalid as exc:
        raise HTTPException(422, f'The graph would not compile: {exc}') from exc
    return definition


# ---------- 1.32.0 (SI-24): AI drafting, with the deterministic reader as the fallback ----------

AI_SYSTEM = ("You turn a trader's description of a trading strategy into a JSON draft for a rule engine. Answer with ONE JSON object and "
             "nothing else: {\"symbols\": [..], \"timeframe\": \"M1|M5|M15|M30|H1|H4|D1\", \"direction\": \"BOTH|LONG_ONLY|SHORT_ONLY\", "
             "\"long_entry\": [cond], \"long_exit\": [cond], \"short_entry\": [cond], \"short_exit\": [cond], \"stop_atr\": number|null, "
             "\"target_r\": number|null, \"risk_pct\": number|null, \"confirm\": [{\"timeframe\": .., \"field\": .., \"op\": \">|<|>=|<=\", \"value\": .., "
             "\"side\": \"LONG|SHORT|BOTH\"}], \"notes\": \"<=300 chars: what you assumed\"}. A cond is {\"field\": f, \"op\": "
             "\">|<|>=|<=|CROSSES_ABOVE|CROSSES_BELOW\", \"value\": number-or-field}. Fields: close, open, high, low, ema9, ema20, ema50, ema200, "
             "sma20, sma50, sma200, rsi14, adx14, plus_di14, minus_di14, macd, macd_signal, macd_hist, atr14, bb_upper, bb_mid, bb_lower, "
             "donchian_high20, donchian_low20, vwap20, stoch_k, stoch_d, event_window, minutes_to_event, oc_pcr, oc_atm_iv, oc_iv_rank. "
             "Use only what the description says; leave out what it does not.")


def ai_draft(text: str) -> dict:
    """An AI draft (when an AI analyst is configured), validated as a RULES definition; any failure falls back to the
    deterministic reader and says why. Nothing is saved."""
    import json as _json
    from ..trading import decision
    base = describe(text)
    st = decision.ai_status()
    if not st['configured']:
        return base | {'source': 'RULE_READER', 'ai': f"not used: {st['why']}"}
    c = decision.ai_config()
    try:
        if c['provider'] == 'anthropic':
            r = decision._post(c['url'], {'x-api-key': c['key'], 'anthropic-version': '2023-06-01'},
                               {'model': c['model'], 'max_tokens': 900, 'system': AI_SYSTEM, 'messages': [{'role': 'user', 'content': text[:2000]}]}, c['timeout'])
            out = ''.join(b.get('text', '') for b in r.get('content', []) if isinstance(b, dict))
        else:
            r = decision._post(c['url'], {'Authorization': f"Bearer {c['key']}"},
                               {'model': c['model'], 'temperature': 0, 'max_tokens': 900,
                                'messages': [{'role': 'system', 'content': AI_SYSTEM}, {'role': 'user', 'content': text[:2000]}]}, c['timeout'])
            out = (((r.get('choices') or [{}])[0].get('message') or {}).get('content')) or ''
        j = _json.loads(out[out.index('{'):out.rindex('}') + 1])
        params = {k: j.get(k) or [] for k in ('long_entry', 'long_exit', 'short_entry', 'short_exit')}
        d = Definition(universe=Universe(applies_to=[str(x).upper() for x in j.get('symbols') or []][:100]),
                       timeframes=Timeframes(base=j.get('timeframe') or 'H1', confirm=j.get('confirm') or []),
                       logic=Logic(algorithm='RULES', parameters=params, direction=j.get('direction') or 'BOTH'),
                       plan=Plan(stop_atr=Decimal(str(j['stop_atr'])) if j.get('stop_atr') else None,
                                 target_r=Decimal(str(j['target_r'])) if j.get('target_r') else None),
                       sizing={'method': 'RISK_PCT', 'risk_pct': str(j['risk_pct']), 'atr_multiple': str(j.get('stop_atr') or 2)} if j.get('risk_pct') else {},
                       notes=str(j.get('notes') or '')[:4000])
        from ..strategy_registry import validate_parameters
        from .definition import compose
        algorithm, p = compose(d)
        validate_parameters(algorithm, p)
        return {'definition': d.model_dump(mode='json'), 'source': 'AI', 'ai_model': f"{c['provider']} {c['model']}",
                'reading': d.notes or 'AI draft', 'understood': [f"{len(params['long_entry']) + len(params['short_entry'])} entry conditions",
                                                                  f"timeframe {d.timeframes.base}"],
                'assumed': [d.notes] if d.notes else [], 'rule_reader': base,
                'note': 'An AI draft to review: nothing is saved, approved or run until you save it in the Studio.'}
    except Exception as exc:  # noqa: BLE001 - the deterministic reading stands
        return base | {'source': 'RULE_READER', 'ai': f'AI draft not usable ({type(exc).__name__}): the rule reader drafted it instead'}
