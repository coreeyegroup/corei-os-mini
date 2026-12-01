/**
 * Desk decision settings and board (0.82.0): what Processing collects, how the engine decides, what the AI analyst does,
 * which of them may send an entry to execution, and — per instrument — the result of all of it now.
 *
 * Why it exists: Processing listed strategies only, so the platform's market intelligence and signal intelligence never
 * reached a trade, and there was no rule-based decision stage and no independent (AI) challenge. Institutional desks
 * separate: data → alpha (signals, strategies, market state) → combination (a written rule) → challenge → route → risk.
 * Purpose: IntelStep (market and signal intelligence the engine reads), EngineStep (method, weights, gates, trade plan,
 * formula), AiStep (role, confidence, failure policy, the data sent, the desk's brief, server status), RouteStep (what
 * reaches execution; the engine as a governed strategy), DecisionBoard (per instrument: intelligence, engine decision,
 * odds, plan, AI answer; "Ask the AI analyst"), DecisionLog.
 * Responsibilities: edit processing.decision of the desk settings; call /desks/{id}/decide, /desks/{id}/decisions,
 * /desks/engine-strategy.
 * Must never: send an order (the board is read-only for orders), show or ask for an AI key (server configuration only),
 * or loosen a risk limit.
 * Dependencies: Configuration.api, StageShell, Pickers, icons. Consumers: DeskControl.
 * Architectural position: UI, My Workspaces › desk › Processing.
 */
import { useEffect, useState } from 'react';
import { api } from './Configuration';
import { ChooseList, FloatWin } from './Pickers';
import { Icon } from './icons';
import { Msg, useData, when, type Row } from './StageShell';

export type Engine = {
  timeframe: string; use_regime: boolean; use_htf: boolean; signals: string[]; strategies: string[]; library_signals: string[]; library_strategies: string[];
  method: 'WEIGHTED' | 'MAJORITY' | 'UNANIMOUS' | 'FORMULA'; formula: string | null; weight_mi: string; weight_si: string; weight_st: string;
  vote_threshold: number; min_score: number; min_agreement: number; min_probability: number; min_rr: string;
  entry: 'MARKET' | 'LEVEL'; stop: 'STRUCTURE' | 'ATR'; stop_atr: string; target: 'LEVELS' | 'R'; target_r: string;
  pivot_bars: number; level_lookback: number; horizon_bars: number; min_samples: number;
};
export type Ai = { role: 'OFF' | 'ADVISE' | 'CONFIRM' | 'VETO'; min_confidence: number; on_failure: 'HOLD' | 'IGNORE'; send: string[]; bars: number; brief: string };
export type Decision = { route: 'STRATEGY' | 'ENGINE_CONFIRM' | 'ENGINE_AND_AI'; engine: Engine; ai: Ai };

export const ENGINE_DEFAULT: Engine = {
  timeframe: 'H1', use_regime: true, use_htf: true, signals: [], strategies: [], library_signals: [], library_strategies: [], method: 'WEIGHTED',
  formula: null, weight_mi: '1', weight_si: '1', weight_st: '1', vote_threshold: 20, min_score: 30, min_agreement: 0, min_probability: 0, min_rr: '0',
  entry: 'MARKET', stop: 'STRUCTURE', stop_atr: '1.5', target: 'LEVELS', target_r: '2', pivot_bars: 3, level_lookback: 300, horizon_bars: 20, min_samples: 30,
};
export const PARTS = [['MARKET', 'Market state'], ['SIGNALS', 'Signal scores'], ['STRATEGIES', 'Strategy positions'], ['ENGINE', 'Engine decision'],
  ['LEVELS', 'Support / resistance'], ['PLAN', 'Trade plan'], ['CALIBRATION', 'Measured odds'], ['BARS', 'Recent bars']] as const;
export const AI_DEFAULT: Ai = { role: 'OFF', min_confidence: 60, on_failure: 'HOLD', send: PARTS.filter(p => p[0] !== 'BARS').map(p => p[0]), bars: 30, brief: '' };
export const DECISION_DEFAULT: Decision = { route: 'STRATEGY', engine: ENGINE_DEFAULT, ai: AI_DEFAULT };
export const decisionOf = (d?: Partial<Decision> | null): Decision => ({ route: d?.route ?? 'STRATEGY', engine: { ...ENGINE_DEFAULT, ...(d?.engine ?? {}) }, ai: { ...AI_DEFAULT, ...(d?.ai ?? {}) } });

const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const ROUTES: [Decision['route'], string, string][] = [
  ['STRATEGY', 'Strategy signals', 'Each strategy’s own entry goes on. The engine and the AI analyst are recorded beside it (shadow) — use this to measure them first.'],
  ['ENGINE_CONFIRM', 'Strategy + engine', 'A strategy entry goes on only when the engine decides the same side with all its gates met.'],
  ['ENGINE_AND_AI', 'Strategy + engine + AI', 'As above, and the AI analyst must agree at the chosen confidence. Highest bar: fewest, best-supported trades.'],
];
const ROLES: [Ai['role'], string, string][] = [
  ['OFF', 'Off', 'Not asked.'], ['ADVISE', 'Advise', 'Asked and recorded; never blocks.'],
  ['CONFIRM', 'Confirm', 'Must say the same side at or above the confidence.'], ['VETO', 'Veto', 'May only block: an opposite call at or above the confidence.'],
];
const num = (v: string, lo: number, hi: number) => Math.max(lo, Math.min(hi, Math.round(Number(v) || 0)));

function Num({ label, v, set, lo = 0, hi = 100, hint }: { label: string; v: number; set: (n: number) => void; lo?: number; hi?: number; hint?: string }) {
  return <label title={hint}>{label} <input type="number" min={lo} max={hi} value={v} onChange={e => set(num(e.target.value, lo, hi))} /></label>;
}
function DecTxt({ label, v, set, hint }: { label: string; v: string; set: (s: string) => void; hint?: string }) {
  const bad = !/^\d+(\.\d{1,6})?$/.test(v);
  return <label title={hint}>{label} <input inputMode="decimal" value={v} aria-invalid={bad} onChange={e => set(e.target.value.trim())} />{bad && <small className="dk-warn">e.g. 1.5</small>}</label>;
}

/** ① What the engine reads: market intelligence, signal intelligence, strategy intelligence. */
export function IntelStep({ d, set, strategyCodes }: { d: Decision; set: (f: (d: Decision) => Decision) => void; strategyCodes: string[] }) {
  const [lib] = useData<Row>('trading/signal-library/catalogue', 0);
  const [win, setWin] = useState<'' | 'signals' | 'strategies'>('');
  const e = d.engine, E = (p: Partial<Engine>) => set(x => ({ ...x, engine: { ...x.engine, ...p } }));
  const items = (lib?.items ?? []).map((x: Row) => ({ id: x.kind, label: `${x.no}. ${x.label}`, group: x.family,
    note: x.status !== 'READY' ? `needs ${(x.needs ?? []).join(', ')}` : x.role !== 'SIGNAL' ? String(x.role).toLowerCase() : undefined }));
  const label = (k: string) => items.find((i: Row) => i.id === k)?.label ?? k;
  const useDesk = strategyCodes.length > 0 && strategyCodes.every(c => e.strategies.includes(c));
  return <div className="dd-step" aria-label="Intelligence collected">
    <p className="dd-lead">What the decision reads for each instrument, on its own price source, closed bars only (a higher timeframe counts once its bar has closed).</p>
    <section className="dd-box"><header><Icon name="indicators" /> <b>Market intelligence</b><small>regime, trend, volatility</small></header>
      <div className="dd-row">
        <label className="dk-radio"><input type="checkbox" checked={e.use_regime} onChange={x => E({ use_regime: x.target.checked })} /> Market state (regime, trend strength, volatility rank)</label>
        <label className="dk-radio"><input type="checkbox" checked={e.use_htf} onChange={x => E({ use_htf: x.target.checked })} /> Higher timeframes (H4, D1 … trend, closed bars only)</label>
        <label>Decision timeframe <select aria-label="Decision timeframe" value={e.timeframe} onChange={x => E({ timeframe: x.target.value })}>{TFS.map(t => <option key={t}>{t}</option>)}</select></label>
      </div></section>
    <section className="dd-box"><header><Icon name="trades" /> <b>Signal intelligence</b><small>{e.library_signals.length} of 100 · each −100…+100</small>
      <span className="push" /><button type="button" className="ms-open" aria-expanded={win === 'signals'} aria-label="Choose signals" onClick={() => setWin('signals')}><Icon name="plus" size={12} /> Choose signals…</button></header>
      <div className="ms-chips">{e.library_signals.map(k => <span key={k} className="ms-chip"><span className="ms-chip-t">{label(k)}</span>
        <button type="button" className="ms-x" aria-label={`Remove ${k}`} onClick={() => E({ library_signals: e.library_signals.filter(x => x !== k) })}><Icon name="close" size={10} /></button></span>)}
        {!e.library_signals.length && <small className="ms-none">None: the engine reads market state and strategies only.</small>}</div></section>
    <section className="dd-box"><header><Icon name="link" /> <b>Strategy intelligence</b><small>{e.strategies.length} as inputs · +100 long, −100 short, 0 flat</small><span className="push" />
      <label className="dk-radio"><input type="checkbox" aria-label="Use this desk's strategies as engine inputs" checked={useDesk} disabled={!strategyCodes.length}
        onChange={x => E({ strategies: x.target.checked ? [...new Set([...e.strategies, ...strategyCodes])].slice(0, 30) : e.strategies.filter(c => !strategyCodes.includes(c)) })} /> this desk’s strategies</label></header>
      <div className="ms-chips">{e.strategies.map(c => <span key={c} className="ms-chip"><span className="ms-chip-t">{c}</span>
        <button type="button" className="ms-x" aria-label={`Remove ${c}`} onClick={() => E({ strategies: e.strategies.filter(x => x !== c) })}><Icon name="close" size={10} /></button></span>)}
        {!e.strategies.length && <small className="ms-none">None.</small>}</div></section>
    {win === 'signals' && <FloatWin title="Choose signals for the engine" width={760} onClose={() => setWin('')}
      footer={<><small>{e.library_signals.length} chosen · computed on the server with the library's own formulas</small><span className="push" /><button type="button" className="primary" onClick={() => setWin('')}>Done</button></>}>
      <ChooseList title="Signals" items={items} max={100} value={e.library_signals} onChange={v => E({ library_signals: v })} /></FloatWin>}
  </div>;
}

/** ② The rule-based engine: how inputs combine and what must hold before it says BUY or SELL. */
export function EngineStep({ d, set }: { d: Decision; set: (f: (d: Decision) => Decision) => void }) {
  const e = d.engine, E = (p: Partial<Engine>) => set(x => ({ ...x, engine: { ...x.engine, ...p } }));
  const names = ['mi_trend', 'mi_regime', 'mi_htf', 'mi_vol', 'mi_score', 'si_score', 'st_score', ...e.library_signals.map(k => `si_lib_${k.toLowerCase()}`), ...e.strategies.map(c => `st_${c.toLowerCase()}`)];
  return <div className="dd-step" aria-label="Decision engine">
    <p className="dd-lead">Deterministic: the same closed bars give the same decision. Market (mi), signal (si) and strategy (st) groups are each −100…+100.</p>
    <section className="dd-box"><header><b>Combine</b></header>
      <span className="seg" role="radiogroup" aria-label="Engine method">{(['WEIGHTED', 'MAJORITY', 'UNANIMOUS', 'FORMULA'] as const).map(m =>
        <button key={m} type="button" role="radio" aria-checked={e.method === m} aria-pressed={e.method === m} onClick={() => E({ method: m, formula: m === 'FORMULA' ? (e.formula || '0.4*mi_score + 0.4*si_score + 0.2*st_score') : e.formula })}>
          {m[0] + m.slice(1).toLowerCase()}</button>)}</span>
      <small className="dd-help">{{ WEIGHTED: 'score = Σ weight × group ÷ Σ weight', MAJORITY: 'each input votes when |value| ≥ the vote level; score = net votes', UNANIMOUS: 'every voting input must agree', FORMULA: 'your own expression over the named inputs (no code, no look-ahead)' }[e.method]}</small>
      {e.method === 'WEIGHTED' && <div className="dk-grid dd-3"><DecTxt label="Weight · market" v={e.weight_mi} set={v => E({ weight_mi: v })} /><DecTxt label="Weight · signals" v={e.weight_si} set={v => E({ weight_si: v })} /><DecTxt label="Weight · strategies" v={e.weight_st} set={v => E({ weight_st: v })} /></div>}
      {e.method === 'FORMULA' && <><textarea aria-label="Engine formula" rows={3} spellCheck={false} value={e.formula ?? ''} onChange={x => E({ formula: x.target.value })} />
        <small className="dd-help">Names: {names.join(', ')}</small></>}
    </section>
    <section className="dd-box"><header><b>Gates</b><small>all must hold for BUY / SELL; otherwise WAIT</small></header>
      <div className="dk-grid dd-3">
        <Num label="|Score| at least" v={e.min_score} lo={1} set={v => E({ min_score: v })} />
        <Num label="Agreement % at least" v={e.min_agreement} set={v => E({ min_agreement: v })} hint="% of voting inputs on the side" />
        <Num label="Vote level |value|" v={e.vote_threshold} set={v => E({ vote_threshold: v })} hint="an input votes only from this value" />
        <Num label="Measured hit rate % at least" v={e.min_probability} set={v => E({ min_probability: v })} hint="from replaying this recipe on history" />
        <Num label="…on at least (trades)" v={e.min_samples} lo={1} hi={10000} set={v => E({ min_samples: v })} />
        <DecTxt label="Reward : risk at least" v={e.min_rr} set={v => E({ min_rr: v })} />
      </div></section>
    <section className="dd-box"><header><b>Trade plan</b><small>entry, stop, targets from structure or ATR</small></header>
      <div className="dk-grid dd-3">
        <label>Entry <select value={e.entry} onChange={x => E({ entry: x.target.value as Engine['entry'] })}><option value="MARKET">At market</option><option value="LEVEL">At the nearest level</option></select></label>
        <label>Stop <select value={e.stop} onChange={x => E({ stop: x.target.value as Engine['stop'] })}><option value="STRUCTURE">Beyond structure</option><option value="ATR">ATR multiple</option></select></label>
        {e.stop === 'ATR' ? <DecTxt label="Stop (ATR)" v={e.stop_atr} set={v => E({ stop_atr: v })} /> : <Num label="Swing confirm (bars)" v={e.pivot_bars} lo={2} hi={20} set={v => E({ pivot_bars: v })} />}
        <label>Targets <select value={e.target} onChange={x => E({ target: x.target.value as Engine['target'] })}><option value="LEVELS">Next levels</option><option value="R">R multiple</option></select></label>
        {e.target === 'R' && <DecTxt label="Target (R)" v={e.target_r} set={v => E({ target_r: v })} />}
        <Num label="Replay horizon (bars)" v={e.horizon_bars} lo={1} hi={500} set={v => E({ horizon_bars: v })} />
      </div></section>
  </div>;
}

/** ③ The AI analyst: role, confidence, failure policy, the evidence sent and the desk's brief. */
export function AiStep({ d, set, status }: { d: Decision; set: (f: (d: Decision) => Decision) => void; status?: Row }) {
  const a = d.ai, A = (p: Partial<Ai>) => set(x => ({ ...x, ai: { ...x.ai, ...p } }));
  return <div className="dd-step" aria-label="AI analyst">
    <p className={`dd-status ${status?.configured ? 'ok' : 'off'}`} role="status"><span className="sb-dot" /> {status?.configured
      ? <>Analyst configured on the server: <b>{status.provider}</b> · {status.model} · {status.timeout_s}s timeout</>
      : <>Analyst not configured on the server{status?.why ? `: ${status.why}` : ''}. The owner sets COREI_AI_PROVIDER, COREI_AI_MODEL and COREI_AI_KEY_FILE; the key never reaches this screen.</>}</p>
    <section className="dd-box"><header><b>Role</b></header>
      <div className="dd-cards" role="radiogroup" aria-label="AI role">{ROLES.map(([v, l, n]) => <label key={v} className={`dd-card ${a.role === v ? 'on' : ''}`}>
        <input type="radio" name="ai-role" checked={a.role === v} onChange={() => A({ role: v })} /><b>{l}</b><small>{n}</small></label>)}</div>
      <div className="dk-grid dd-3">
        <Num label="Confidence % (confirm / veto)" v={a.min_confidence} set={v => A({ min_confidence: v })} />
        <label>When it does not answer <select aria-label="AI on failure" value={a.on_failure} onChange={x => A({ on_failure: x.target.value as Ai['on_failure'] })}>
          <option value="HOLD">Hold the entry</option><option value="IGNORE">Go on without it</option></select></label>
      </div></section>
    <section className="dd-box"><header><b>Evidence sent</b><small>only these parts; prices as exact text; no account, no key</small></header>
      <div className="dk-chips" role="group" aria-label="AI evidence">{PARTS.map(([k, l]) => <label key={k} className="dk-chip"><input type="checkbox" checked={a.send.includes(k)}
        onChange={() => A({ send: a.send.includes(k) ? a.send.filter(x => x !== k) : [...a.send, k] })} />{l}</label>)}</div>
      {a.send.includes('BARS') && <Num label="Recent bars" v={a.bars} lo={1} hi={200} set={v => A({ bars: v })} />}
      <label className="dd-brief">Desk brief to the analyst <textarea aria-label="AI brief" rows={3} maxLength={2000} placeholder="e.g. Trend-following desk; prefer WAIT around high-impact news; never fight the D1 trend."
        value={a.brief} onChange={x => A({ brief: x.target.value })} /></label>
      <small className="dd-help">The analyst must answer one JSON object: decision BUY / SELL / WAIT, confidence 0–100, rationale, risks, invalidation. Anything else counts as no answer. Every answer is recorded in the decision log and never asked again for the same decision.</small>
    </section>
  </div>;
}

/** ④ What may send an entry to execution; the engine as a governed strategy. */
export function RouteStep({ d, set, onEngineStrategy }: { d: Decision; set: (f: (d: Decision) => Decision) => void; onEngineStrategy: () => Promise<string> }) {
  const [msg, setMsg] = useState(''), [busy, setBusy] = useState(false);
  return <div className="dd-step" aria-label="Route to execution">
    <p className="dd-lead">Decides which entries may reach risk and order sending. Exits and reductions always pass; risk limits and kill switches apply after this, always.</p>
    <div className="dd-cards dd-routes" role="radiogroup" aria-label="Route">{ROUTES.map(([v, l, n], i) => <label key={v} className={`dd-card ${d.route === v ? 'on' : ''}`}>
      <input type="radio" name="route" checked={d.route === v} onChange={() => set(x => ({ ...x, route: v }))} /><b><span className="dd-n">{i + 1}</span> {l}</b><small>{n}</small></label>)}</div>
    <div className="dd-flow" aria-label="Decision flow">{['Strategy signal', d.route !== 'STRATEGY' ? 'Engine agrees' : 'Engine (recorded)',
      d.route === 'ENGINE_AND_AI' ? 'AI agrees' : d.ai.role === 'OFF' ? 'AI off' : `AI ${d.ai.role.toLowerCase()}`, 'Risk check', 'Order / approval'].map((s, i) =>
      <span key={i} className="dd-node">{s}</span>)}</div>
    <section className="dd-box"><header><b>Let the engine originate entries</b></header>
      <small className="dd-help">An engine that opens trades by itself is a model like any strategy: it is created as a draft SIGNAL_BLEND of the engine's chosen signals, then backtested and approved in the Strategy pipeline before it can trade (paper first).</small>
      <span className="mw-actions"><button type="button" disabled={busy || !d.engine.library_signals.length} onClick={async () => { setBusy(true); setMsg(''); try { setMsg(await onEngineStrategy()); } catch (e) { setMsg(String((e as Error).message)); } finally { setBusy(false); } }}>
        Make the engine a strategy</button>{!d.engine.library_signals.length && <small className="cfg-note">Choose signals under Intelligence first.</small>}</span>
      {msg && <p className="cfg-note" role="status">{msg}</p>}</section>
  </div>;
}

const tone = (d?: string | null) => d === 'BUY' ? 'ok' : d === 'SELL' ? 'bad' : 'muted';

/** The board: per instrument, everything collected and decided now; "Ask the AI analyst" records each answer. */
export function DecisionBoard({ deskId, config, onClose, aiOn }: { deskId: string; config: unknown; onClose: () => void; aiOn: boolean }) {
  const [res, setRes] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(''), [open, setOpen] = useState<string | null>(null);
  const [log, , reloadLog] = useData<Row>(`trading/desks/${deskId}/decisions`, 30_000);
  const run = async (ask: boolean) => { setBusy(ask ? 'ai' : 'engine'); setErr('');
    try { setRes(await api(`trading/desks/${deskId}/decide`, 'POST', { config, ask_ai: ask })); reloadLog(); } catch (e) { setErr(String((e as Error).message)); } finally { setBusy(''); } };
  useEffect(() => { void run(false); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <FloatWin title="Decision board" width={1400} onClose={onClose}
    footer={<><small>{res ? `${res.rows.length} instrument(s) · decision timeframe ${res.timeframe} · route ${String(res.route).toLowerCase().replaceAll('_', ' ')} · AI ${String(res.ai_role).toLowerCase()}` : ''}</small><span className="push" />
      <button type="button" disabled={!!busy} onClick={() => void run(false)}><Icon name="now" /> Evaluate now</button>
      <button type="button" className="primary" disabled={!!busy || !aiOn || !res?.ai_status?.configured} title={!res?.ai_status?.configured ? res?.ai_status?.why : !aiOn ? 'Choose an AI role first' : 'Up to 10 instruments a press; each answer is recorded'}
        onClick={() => void run(true)}>{busy === 'ai' ? 'Asking…' : 'Ask the AI analyst'}</button></>}>
    <Msg error={err} />
    {busy && !res && <p role="status">Evaluating…</p>}
    {res && <table className="cfg-table dd-board" aria-label="Decision board table"><thead><tr><th>Instrument</th><th>Source</th><th>Market</th><th title="market · signals · strategies">Groups mi · si · st</th>
      <th>Engine</th><th>Odds</th><th>Plan entry · stop · target</th><th>AI analyst</th><th>Entry now</th></tr></thead>
      <tbody>{res.rows.map((r: Row) => { const e = r.engine; const vb = r.verdict?.BUY ?? [], vs = r.verdict?.SELL ?? [];
        return [<tr key={r.instrument_id} className={open === r.instrument_id ? 'sel' : ''} onClick={() => setOpen(open === r.instrument_id ? null : r.instrument_id)}>
          <td><b>{r.symbol}</b></td><td>{r.source}{r.pinned ? ' 📌' : ''}<br /><small>{r.broker_symbol}</small></td>
          {!e ? <td colSpan={7} className="cfg-note">{r.note}</td> : <>
            <td>{String(e.market?.regime ?? '').toLowerCase().replaceAll('_', ' ')}<br /><small>vol {String(e.market?.volatility ?? '').toLowerCase()} · {e.market?.confidence}%</small></td>
            <td className="num">{['mi', 'si', 'st'].map(g => e.groups?.[g] == null ? '—' : e.groups[g]).join(' · ')}</td>
            <td><span className={`pill ${tone(e.decision)}`}>{e.decision}</span> <span className="num">{e.score ?? '—'}</span><br /><small>{e.agreement}% agree · {e.timeframe}</small></td>
            <td className="num">{r.odds?.probability != null ? `${r.odds.probability}%` : '—'}<br /><small>{r.odds?.trades ?? 0} trades</small></td>
            <td className="num">{e.plan ? <>{e.plan.entry} · {e.plan.stop} · {(e.plan.targets ?? [])[0] ?? '—'}<br /><small>R:R {e.plan.rr}</small></> : '—'}</td>
            <td>{!r.ai ? <small className="cfg-note">not asked</small> : r.ai.error ? <small className="dk-warn">{r.ai.error}</small>
              : <><span className={`pill ${tone(r.ai.decision)}`}>{r.ai.decision}</span> <span className="num">{r.ai.confidence}%</span><br /><small title={r.ai.rationale}>{String(r.ai.rationale).slice(0, 70)}</small></>}</td>
            <td><small className={vb.length ? 'dk-warn' : 'ok'}>BUY {vb.length ? 'held' : 'passes'}</small><br /><small className={vs.length ? 'dk-warn' : 'ok'}>SELL {vs.length ? 'held' : 'passes'}</small></td></>}
        </tr>, open === r.instrument_id && e && <tr key={`${r.instrument_id}-x`} className="dd-detail"><td colSpan={9}>
          <div className="dd-detail-grid">
            <div><b>Inputs</b>{(e.components ?? []).map((c: Row) => <div key={c.name} className="dd-kv"><span>{c.name}</span><span className="num">{c.value ?? '—'}</span><small>{c.vote}</small></div>)}</div>
            <div><b>Why it waits</b>{(e.holds ?? []).length ? e.holds.map((h: string, i: number) => <div key={i}><small>{h}</small></div>) : <div><small>Every gate holds.</small></div>}
              {vb.concat(vs).length > 0 && <><b>Entry held</b>{[...vb.map((h: string) => `BUY: ${h}`), ...vs.map((h: string) => `SELL: ${h}`)].map((h, i) => <div key={i}><small>{h}</small></div>)}</>}</div>
            <div><b>AI analyst</b>{r.ai && !r.ai.error ? <><div><small>{r.ai.rationale}</small></div>{(r.ai.risks ?? []).map((x: string, i: number) => <div key={i}><small>• {x}</small></div>)}
              <div><small>Invalidation: {r.ai.invalidation}</small></div><div><small>{r.ai.provider} · {r.ai.model} · {r.ai.latency_ms} ms · packet {r.ai.packet_sha256}</small></div></> : <div><small>Not asked.</small></div>}</div>
          </div></td></tr>]; })}</tbody></table>}
    <details className="dd-log"><summary>Decision log ({log?.items?.length ?? 0}) — every engine / AI evaluation at run time and on this board, append-only</summary>
      <table className="cfg-table"><thead><tr><th>When</th><th>Instrument</th><th>Side</th><th>Route · AI</th><th>Engine</th><th>AI</th><th>Outcome</th><th>Why</th></tr></thead>
        <tbody>{(log?.items ?? []).map((x: Row) => <tr key={x.id}><td>{when(x.created_at)}</td><td>{x.symbol}</td><td>{x.side ?? '—'}</td>
          <td><small>{String(x.route).toLowerCase().replaceAll('_', ' ')} · {String(x.ai_role).toLowerCase()}</small></td>
          <td>{x.engine ? `${x.engine.decision} ${x.engine.score ?? ''}` : '—'}</td><td>{x.ai ? (x.ai.error ? 'no answer' : `${x.ai.decision} ${x.ai.confidence}%`) : '—'}</td>
          <td><span className={`pill ${x.outcome === 'PASS' ? 'ok' : x.outcome === 'HOLD' ? 'bad' : 'muted'}`}>{x.outcome}</span></td><td><small>{(x.reasons ?? []).join('; ')}</small></td></tr>)}</tbody></table></details>
  </FloatWin>;
}
