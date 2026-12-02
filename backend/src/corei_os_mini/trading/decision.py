"""Desk decision engine (release 0.82.0): market, signal and strategy intelligence fused by a rule-based engine, an
optional AI analyst on the same evidence, and the route that says which of them may send an entry to execution.

Why it exists: a desk ran strategies and sent each strategy's own signal on, while the platform's market intelligence
(regime, trend per timeframe, volatility) and signal intelligence (the strategy library's scores) were left unused at
the point of decision. Institutional desks split the decision into layers — data, alpha models, combination,
independent challenge, risk — and keep a record of why each trade was or was not taken. This module is the combination
and challenge layers for a desk:
  1. Engine (hard-coded, deterministic): the execution-intelligence recipe (trading.execution_intel.Profile) run on the
     desk's instruments — groups, weights or vote or a safe formula, gates (score, agreement, measured hit rate,
     reward-to-risk) and a trade plan. Same inputs → same answer.
  2. AI analyst (optional): the same evidence as a JSON packet to a configured model, which must answer in a strict JSON
     schema (decision, confidence, rationale, risks, invalidation). Its role is chosen per desk: ADVISE (recorded,
     never blocks), CONFIRM (must agree), VETO (may only block). Its answer is recorded and never asked again for the same
     decision, so a replay reads the record.
  3. Route (what reaches execution): STRATEGY (strategy signals as before; the engine and AI are shown only),
     ENGINE_CONFIRM (a strategy entry needs the engine's BUY / SELL on the same side), ENGINE_AND_AI (and the AI's
     agreement as well). Exits and reductions always pass.
Purpose: DecisionCfg (desk settings), board() (on demand, per instrument), gate() (at run time, for a strategy entry),
ai_status(), the append-only tr_decisions log.
Must never: send, size or approve an order (signals.process and risk stay in charge, after this gate); hold an exit;
read a bar the decision could not have seen; put a key in a log, a packet, a response or the database (the key is read
from COREI_AI_KEY_FILE / COREI_AI_KEY on the server only); call an AI that the owner has not configured on the server;
treat an AI failure as a yes when the desk chose to hold on failure.
Dependencies: trading.execution_intel, intel.engine, config_store, urllib (stdlib). Consumers: trading.signals
(gate), trading.workspace_control (settings, board), trading_api.
Architectural position: Stage 4 → 5, between strategy signals and risk / execution.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import execution_intel as ei

log = logging.getLogger(__name__)

Route = Literal['STRATEGY', 'ENGINE_CONFIRM', 'ENGINE_AND_AI']
AiRole = Literal['OFF', 'ADVISE', 'CONFIRM', 'VETO']
Part = Literal['MARKET', 'SIGNALS', 'STRATEGIES', 'ENGINE', 'LEVELS', 'PLAN', 'CALIBRATION', 'BARS']
PARTS_DEFAULT: list = ['MARKET', 'SIGNALS', 'STRATEGIES', 'ENGINE', 'LEVELS', 'PLAN', 'CALIBRATION']


class AiCfg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role: AiRole = 'OFF'
    min_confidence: int = Field(60, ge=0, le=100, description='CONFIRM: agree with at least this confidence; VETO: block only at or above it')
    on_failure: Literal['HOLD', 'IGNORE'] = 'HOLD'      # no answer, a bad answer or a timeout
    send: list[Part] = Field(default_factory=lambda: list(PARTS_DEFAULT), max_length=8)
    bars: int = Field(30, ge=0, le=200, description='Closed bars sent with BARS')
    brief: str = Field('', max_length=2000, description="The desk's own instructions to the analyst")


class DecisionCfg(BaseModel):
    """A desk's decision settings: the engine recipe, the AI analyst and the route to execution."""
    model_config = ConfigDict(extra='forbid')
    route: Route = 'STRATEGY'
    engine: ei.Profile = Field(default_factory=ei.Profile)
    ai: AiCfg = Field(default_factory=AiCfg)


# ---------- AI provider (server configuration only) ----------

def ai_config() -> dict:
    """The analyst the server owner configured. The key never leaves this function's caller."""
    provider = os.getenv('COREI_AI_PROVIDER', '').strip().lower()
    key = os.getenv('COREI_AI_KEY', '').strip()
    kf = os.getenv('COREI_AI_KEY_FILE', '').strip()
    if not key and kf:
        try:
            key = Path(kf).read_text().strip()
        except OSError:
            key = ''
    url = os.getenv('COREI_AI_URL', '').strip() or {'anthropic': 'https://api.anthropic.com/v1/messages',
                                                    'openai': 'https://api.openai.com/v1/chat/completions'}.get(provider, '')
    return {'provider': provider, 'model': os.getenv('COREI_AI_MODEL', '').strip(), 'url': url, 'key': key,
            'timeout': max(2, min(60, int(os.getenv('COREI_AI_TIMEOUT', '20') or 20)))}


def ai_status() -> dict:
    c = ai_config()
    ok = c['provider'] in ('anthropic', 'openai') and bool(c['model'] and c['url'] and c['key'])
    why = '' if ok else ('COREI_AI_PROVIDER is not set (anthropic or openai)' if c['provider'] not in ('anthropic', 'openai')
                         else 'COREI_AI_MODEL is not set' if not c['model'] else 'no key: set COREI_AI_KEY_FILE (a file outside the repository)')
    return {'configured': ok, 'provider': c['provider'] or None, 'model': c['model'] or None, 'why': why, 'timeout_s': c['timeout']}


SYSTEM = ("You are the independent trade analyst of a regulated trading desk. You receive a JSON evidence packet for one "
          "instrument: market state, signal and strategy scores (each -100..+100), the desk engine's rule-based decision, "
          "support/resistance, a trade plan and measured hit rates. Judge only from the packet; do not invent prices or news. "
          "Answer with ONE JSON object and nothing else: {\"decision\": \"BUY\"|\"SELL\"|\"WAIT\", \"confidence\": 0-100, "
          "\"rationale\": \"<=600 chars\", \"risks\": [\"...\"], \"invalidation\": \"<=200 chars\"}. "
          "Say WAIT when the evidence is mixed or thin.")


class AiError(Exception):
    pass


def _post(url: str, headers: dict, body: dict, timeout: int) -> dict:   # the one network call; tests replace it
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json', **headers}, method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 - the URL is the owner's server configuration
        return json.loads(r.read().decode())


def parse_answer(text: str) -> dict:
    """The analyst's answer, strictly: one JSON object with a known decision and a 0-100 confidence."""
    t = text.strip()
    if t.startswith('```'):
        t = t.strip('`').split('\n', 1)[-1] if '\n' in t else t
    start, end = t.find('{'), t.rfind('}')
    if start < 0 or end < start:
        raise AiError('the answer is not a JSON object')
    try:
        a = json.loads(t[start:end + 1])
    except ValueError as e:
        raise AiError(f'the answer is not valid JSON ({e.msg})') from e
    d = str(a.get('decision', '')).upper()
    if d not in ('BUY', 'SELL', 'WAIT'):
        raise AiError(f'unknown decision {d!r}')
    try:
        conf = int(round(float(a.get('confidence'))))
    except (TypeError, ValueError) as e:
        raise AiError('confidence is not a number') from e
    if not 0 <= conf <= 100:
        raise AiError('confidence is outside 0-100')
    risks = a.get('risks') if isinstance(a.get('risks'), list) else []
    return {'decision': d, 'confidence': conf, 'rationale': str(a.get('rationale', ''))[:600],
            'risks': [str(x)[:200] for x in risks[:6]], 'invalidation': str(a.get('invalidation', ''))[:200]}


def ask_ai(packet: dict, brief: str = '') -> dict:
    """One analyst answer for the packet, or AiError. Records provider, model, packet hash and latency (never the key)."""
    c = ai_config()
    st = ai_status()
    if not st['configured']:
        raise AiError(f"the AI analyst is not configured on the server: {st['why']}")
    user = json.dumps(packet, default=str, separators=(',', ':'))
    if brief.strip():
        user = f"Desk instructions: {brief.strip()}\n\nEvidence: {user}"
    t0 = time.monotonic()
    try:
        if c['provider'] == 'anthropic':
            r = _post(c['url'], {'x-api-key': c['key'], 'anthropic-version': '2023-06-01'},
                      {'model': c['model'], 'max_tokens': 600, 'system': SYSTEM, 'messages': [{'role': 'user', 'content': user}]}, c['timeout'])
            text = ''.join(b.get('text', '') for b in r.get('content', []) if isinstance(b, dict))
        else:
            r = _post(c['url'], {'Authorization': f"Bearer {c['key']}"},
                      {'model': c['model'], 'temperature': 0, 'max_tokens': 600,
                       'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': user}]}, c['timeout'])
            text = (((r.get('choices') or [{}])[0].get('message') or {}).get('content')) or ''
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise AiError(f'the analyst did not answer ({type(e).__name__})') from e
    ans = parse_answer(text)
    return {**ans, 'provider': c['provider'], 'model': c['model'], 'latency_ms': int((time.monotonic() - t0) * 1000),
            'packet_sha256': hashlib.sha256(user.encode()).hexdigest()[:16]}


# ---------- evidence ----------

def packet(ev: dict, send: list[str], bars: list[dict] | None = None) -> dict:
    """The evidence an analyst sees: only the parts the desk chose; prices as text (exact), no account or key."""
    p: dict = {'symbol': ev['symbol'], 'timeframe': ev['timeframe'], 'bar_time': ev['bar_time'], 'close': str(ev['close'])}
    if 'MARKET' in send:
        p['market'] = {**ev['market'], 'group_score': ev['groups'].get('mi')}
    if 'SIGNALS' in send:
        p['signals'] = [c for c in ev['components'] if c['group'] == 'si']
    if 'STRATEGIES' in send:
        p['strategies'] = [c for c in ev['components'] if c['group'] == 'st']
    if 'ENGINE' in send:
        p['engine'] = {'decision': ev['decision'], 'score': ev['score'], 'agreement_pct': ev['agreement'], 'method': ev['method'], 'holds': ev['holds']}
    if 'LEVELS' in send:
        p['levels'] = ev['levels']
    if 'PLAN' in send and ev.get('plan'):
        p['plan'] = ev['plan']
    if 'CALIBRATION' in send:
        p['calibration'] = ev['calibration'].get('now')
    if 'BARS' in send and bars:
        p['bars'] = [{'t': b['bar_time'], 'o': str(b['open']), 'h': str(b['high']), 'l': str(b['low']), 'c': str(b['close'])} for b in bars]
    return json.loads(json.dumps(p, default=str))


def _engine_summary(ev: dict) -> dict:
    return {k: ev.get(k) for k in ('decision', 'score', 'agreement', 'holds', 'groups', 'method', 'input_fingerprint', 'timeframe')}


def evaluate(db, cfg: DecisionCfg, account_id, symbol: str, instrument_id, timeframe: str | None = None, ask: bool = False) -> dict:
    """Engine (always) and, when asked and the role is not OFF, the AI analyst, for one instrument on its data source."""
    prof = cfg.engine.model_copy(update={'timeframe': timeframe}) if timeframe else cfg.engine
    ev = ei.evaluate(db, prof, UUID(str(account_id)), symbol, UUID(str(instrument_id)) if instrument_id else None)
    out = {'engine': ev, 'ai': None}
    if ask and cfg.ai.role != 'OFF':
        bars = None
        if 'BARS' in cfg.ai.send and cfg.ai.bars:
            from . import ideas
            bars = ideas.history(db, account_id, symbol, prof.timeframe, None)[0][-cfg.ai.bars:]
        try:
            out['ai'] = ask_ai(packet(ev, cfg.ai.send, bars), cfg.ai.brief)
        except AiError as e:
            out['ai'] = {'error': str(e)}
    return out


def verdict(cfg: DecisionCfg, side: str, ev: dict, ai: dict | None) -> list[str]:
    """Why an entry on this side is held (empty: it passes). Exits never come here."""
    held: list[str] = []
    if cfg.route in ('ENGINE_CONFIRM', 'ENGINE_AND_AI') and ev['decision'] != side:
        held.append(f"ENGINE: {ev['decision']} (score {ev['score']}, agreement {ev['agreement']}%)"
                    + (f" — {'; '.join(ev['holds'][:2])}" if ev['holds'] else '') + f'; the entry needs {side}')
    role = 'CONFIRM' if cfg.route == 'ENGINE_AND_AI' and cfg.ai.role != 'VETO' else cfg.ai.role
    if role in ('CONFIRM', 'VETO'):
        if ai is None or ai.get('error'):
            if cfg.ai.on_failure == 'HOLD':
                held.append(f"AI_UNAVAILABLE: {(ai or {}).get('error') or 'no answer'} (the desk holds on failure)")
        elif role == 'CONFIRM' and not (ai['decision'] == side and ai['confidence'] >= cfg.ai.min_confidence):
            held.append(f"AI: {ai['decision']} at {ai['confidence']}% (CONFIRM needs {side} at {cfg.ai.min_confidence}% or more)")
        elif role == 'VETO' and ai['decision'] != side and ai['confidence'] >= cfg.ai.min_confidence:
            held.append(f"AI_VETO: {ai['decision']} at {ai['confidence']}% — {ai['rationale'][:160]}")
    return held


def record(db, *, actor: str, symbol: str, cfg: DecisionCfg, outcome: str, reasons: list[str], ev: dict | None, ai: dict | None,
           desk_id=None, deployment_id=None, signal_id=None, instrument_id=None, side: str | None = None) -> str:
    rid = uuid4()
    db.execute("""INSERT INTO tr_decisions(id, desk_id, deployment_id, signal_id, instrument_id, symbol, timeframe, bar_time, side, route, ai_role,
                                          engine, ai, outcome, reasons, actor)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
               (rid, desk_id, deployment_id, signal_id, instrument_id, symbol, ev and ev.get('timeframe'), ev and ev.get('bar_time'), side,
                cfg.route, cfg.ai.role, Jsonb(json.loads(json.dumps(_engine_summary(ev), default=str))) if ev else None,
                Jsonb(ai) if ai else None, outcome, Jsonb(reasons), actor))
    return str(rid)


def gate(db, sig: dict, dep: dict, src: tuple | None, raw: dict | None) -> list[str]:
    """At run time, for a strategy entry: the desk route and AI role decide whether it may go on. Recorded either way."""
    cfg = DecisionCfg.model_validate(raw or {})
    if cfg.route == 'STRATEGY' and cfg.ai.role == 'OFF':
        return []
    if not dep.get('desk_id'):
        w = db.execute('SELECT workspace_id FROM ws_runs WHERE deployment_id=%s LIMIT 1', (str(dep['id']),)).fetchone()
        dep = {**dep, 'desk_id': w and w['workspace_id']}
    if not src:
        held = ['DECISION_NO_DATA: the deployment has no collected data source for the engine']
        record(db, actor='runtime', symbol=dep.get('instrument_symbol') or '?', cfg=cfg, outcome='HOLD', reasons=held, ev=None, ai=None,
               desk_id=dep.get('desk_id'), deployment_id=dep['id'], signal_id=sig['id'], instrument_id=dep['instrument_id'], side=sig['side'])
        return held if cfg.route != 'STRATEGY' else []
    try:
        close = ((sig.get('features') or {}).get('_workspace_bar') or {}).get('closed_at')
        as_of = datetime.fromisoformat(close) if close else None
        ev = ei.evaluate(db, cfg.engine, UUID(str(src[0])), src[1], UUID(str(dep['instrument_id'])), as_of=as_of)
    except Exception as e:  # noqa: BLE001 - an engine that cannot run holds an engine-routed entry, with its reason
        log.warning('decision engine failed for %s: %s', dep.get('id'), e)
        held = [f'ENGINE_ERROR: {getattr(e, "detail", None) or e}'] if cfg.route != 'STRATEGY' else []
        record(db, actor='runtime', symbol=src[1], cfg=cfg, outcome='HOLD' if held else 'INFO', reasons=held or [str(e)[:300]], ev=None, ai=None,
               desk_id=dep.get('desk_id'), deployment_id=dep['id'], signal_id=sig['id'], instrument_id=dep['instrument_id'], side=sig['side'])
        return held
    ai = None
    if cfg.ai.role != 'OFF' or cfg.route == 'ENGINE_AND_AI':
        try:
            ai = ask_ai(packet(ev, cfg.ai.send), cfg.ai.brief)
        except AiError as e:
            ai = {'error': str(e)}
    held = verdict(cfg, sig['side'], ev, ai)
    record(db, actor='runtime', symbol=src[1], cfg=cfg, outcome='HOLD' if held else 'PASS', reasons=held, ev=ev, ai=ai,
           desk_id=dep.get('desk_id'), deployment_id=dep['id'], signal_id=sig['id'], instrument_id=dep['instrument_id'], side=sig['side'])
    return held


def recent(db, desk_id, limit: int = 50) -> list[dict]:
    return [dict(r) for r in db.execute('SELECT * FROM tr_decisions WHERE desk_id=%s ORDER BY created_at DESC LIMIT %s', (str(desk_id), limit)).fetchall()]
