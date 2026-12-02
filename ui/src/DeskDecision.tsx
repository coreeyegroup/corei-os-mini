/**
 * Desk decision settings and board (0.82.0): what Processing collects, how the engine decides, what the AI analyst does,
 * which of them may send an entry to execution, and — per instrument — the result of all of it now.
 *
 * Why it exists: Processing listed strategies only, so the platform's market intelligence and signal intelligence never
 * reached a trade, and there was no rule-based decision stage and no independent (AI) challenge. Institutional desks
 * separate: data → alpha (signals, strategies, market state) → combination (a written rule) → challenge → route → risk.
 * Purpose: IntelStep (market and signal intelligence the engine reads), EngineStep (method, weights, gates, trade plan,
 * formula), AiStep (role, confidence, failure policy, the data sent, the desk's brief, server status), RouteCards (what
 * reaches execution; the engine as a governed strategy), DecisionBoard (per instrument: intelligence, engine decision,
 * odds, plan, AI answer; "Ask the AI analyst"), DecisionLog.
 * 0.86.0: Processing order market → signals → strategies → engine → AI → plan; choices open in place (no window inside a
 * window); the quality gates are one set of values; the route moved to Output (RouteCards) and is disabled when it cannot
 * work; every board evaluation is logged.
 * Responsibilities: edit processing.decision of the desk settings; call /desks/{id}/decide, /desks/{id}/decisions,
 * /desks/engine-strategy.
 * Must never: send an order (the board is read-only for orders), show or ask for an AI key (server configuration only),
 * or loosen a risk limit.
 * Dependencies: Configuration.api, StageShell, Pickers, icons. Consumers: DeskControl.
 * Architectural position: UI, My Workspaces › desk › Processing.
 */
import { useEffect, useRef, useState } from 'react';
import { goto } from './nav';
import { api } from './Configuration';
import { ChooseList, FloatWin } from './Pickers';
import { Icon } from './icons';
import { Msg, useData, when, type Row } from './StageShell';

export type Engine = {
  timeframe: string; use_regime: boolean; use_htf: boolean; signals: string[]; strategies: string[]; library_signals: string[]; library_strategies: string[];
  method: 'WEIGHTED' | 'MAJORITY' | 'UNANIMOUS' | 'FORMULA' | 'PROGRAM'; formula: string | null; program?: string | null; weight_mi: string; weight_si: string; weight_st: string;
  use_oc?: boolean; weight_oc?: string;   // 0.88.0 option chain intelligence of the underlying (Indian F&O)
  vote_threshold: number; min_score: number; min_agreement: number; min_probability: number; min_rr: string;
  entry: 'MARKET' | 'LEVEL'; stop: 'STRUCTURE' | 'ATR'; stop_atr: string; target: 'LEVELS' | 'R'; target_r: string;
  pivot_bars: number; level_lookback: number; horizon_bars: number; min_samples: number;
  cost_basis: 'FIXED_TICKS' | 'ENTRY_SPREAD_PLUS_TICKS'; cost_ticks: number;
};
export type Ai = { role: 'OFF' | 'ADVISE' | 'CONFIRM' | 'VETO'; min_confidence: number; on_failure: 'HOLD' | 'IGNORE'; send: string[]; bars: number; brief: string };
export type Decision = { route: 'STRATEGY' | 'ENGINE_CONFIRM' | 'ENGINE_AND_AI'; engine: Engine; ai: Ai };

export const ENGINE_DEFAULT: Engine = {
  timeframe: 'H1', use_regime: true, use_htf: true, signals: [], strategies: [], library_signals: [], library_strategies: [], method: 'WEIGHTED',
  formula: null, weight_mi: '1', weight_si: '1', weight_st: '1', use_oc: false, weight_oc: '1', vote_threshold: 20, min_score: 30, min_agreement: 0, min_probability: 0, min_rr: '0',
  entry: 'MARKET', stop: 'STRUCTURE', stop_atr: '1.5', target: 'LEVELS', target_r: '2', pivot_bars: 3, level_lookback: 300, horizon_bars: 20, min_samples: 30,
  cost_basis: 'FIXED_TICKS', cost_ticks: 0,
};
export const PARTS = [['MARKET', 'Market state'], ['SIGNALS', 'Signal scores'], ['STRATEGIES', 'Strategy positions'], ['ENGINE', 'Engine decision'],
  ['LEVELS', 'Support / resistance'], ['PLAN', 'Trade plan'], ['CALIBRATION', 'Measured odds'], ['BARS', 'Recent bars']] as const;
export const AI_DEFAULT: Ai = { role: 'OFF', min_confidence: 60, on_failure: 'HOLD', send: PARTS.filter(p => p[0] !== 'BARS').map(p => p[0]), bars: 30, brief: '' };
export const DECISION_DEFAULT: Decision = { route: 'STRATEGY', engine: ENGINE_DEFAULT, ai: AI_DEFAULT };
export const decisionOf = (d?: Partial<Decision> | null): Decision => ({ route: d?.route ?? 'STRATEGY', engine: { ...ENGINE_DEFAULT, ...(d?.engine ?? {}) }, ai: { ...AI_DEFAULT, ...(d?.ai ?? {}) } });

const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const ROUTES: [Decision['route'], string, string][] = [
  ['STRATEGY', 'The strategy’s entry', 'Each strategy’s own entry goes on; the engine and AI are only recorded beside it — use this to measure them first.'],
  ['ENGINE_CONFIRM', 'Strategy + engine agree', 'A strategy entry goes on only when the engine says the same side with every gate met.'],
  ['ENGINE_AND_AI', 'Strategy + engine + AI agree', 'As above, and the AI analyst must agree at its confidence. Fewest, best-supported trades.'],
];
const ROLES: [Ai['role'], string, string][] = [
  ['OFF', 'Off', 'Not asked.'], ['ADVISE', 'Advise', 'Asked and recorded; never blocks.'],
  ['CONFIRM', 'Confirm', 'Must say the same side at or above the confidence.'], ['VETO', 'Veto', 'May only block: an opposite call at or above the confidence.'],
];
const num = (v: string, lo: number, hi: number) => Math.max(lo, Math.min(hi, Math.round(Number(v) || 0)));

function Num({ label, v, set, lo = 0, hi = 100, hint, disabled }: { label: string; v: number; set: (n: number) => void; lo?: number; hi?: number; hint?: string; disabled?: boolean }) {
  return <label title={hint ?? label}><span className="dd-l">{label}</span><input type="number" min={lo} max={hi} value={v} disabled={disabled} onChange={e => set(num(e.target.value, lo, hi))} /></label>;
}
function DecTxt({ label, v, set, hint, disabled, optional }: { label: string; v: string; set: (s: string) => void; hint?: string; disabled?: boolean; optional?: boolean }) {
  const bad = !(optional && v === '') && !/^\d+(\.\d{1,6})?$/.test(v);
  return <label title={hint ?? label}><span className="dd-l">{label}</span><input inputMode="decimal" value={v} disabled={disabled} aria-invalid={bad} onChange={e => set(e.target.value.trim())} />{bad && <small className="dk-warn">e.g. 1.5</small>}</label>;
}

const REG: Record<string, string> = { TREND_UP: '▲ up', TREND_DOWN: '▼ down', RANGE: '↔ range', TRANSITION: '~ changing', WARMING_UP: '… warming up' };
const ARROW: Record<string, string> = { TREND_UP: '▲', TREND_DOWN: '▼', RANGE: '↔', TRANSITION: '~', WARMING_UP: '…' };
const scoreTone = (v?: number | null) => v == null ? 'muted' : v >= 20 ? 'ok' : v <= -20 ? 'bad' : 'muted';

/** What each intelligence stage gives the decision, and what it says now per instrument. 0.86.0: one part per Processing
 *  step (mi: market, si: signals, st: strategies as votes); choices open in place inside the step window, never a second window. */
export function IntelStep({ d, set, strategyCodes, flow, onRefresh, part }: { d: Decision; set: (f: (d: Decision) => Decision) => void; strategyCodes: string[]; flow?: Row | null; onRefresh?: () => void; part: 'mi' | 'si' | 'st' }) {
  const [lib] = useData<Row>(part === 'si' ? 'trading/signal-library/catalogue' : null, 0);
  const [defs] = useData<Row>(part === 'si' ? 'trading/signal-library/definitions' : null, 0);
  const [list, setList] = useState<'defs' | 'lib'>('defs');
  const e = d.engine, E = (p: Partial<Engine>) => set(x => ({ ...x, engine: { ...x.engine, ...p } }));
  const libItems = (lib?.items ?? []).map((x: Row) => ({ id: x.kind, label: `${x.no}. ${x.label}`, group: x.family, disabled: x.status !== 'READY' || x.role !== 'SIGNAL',
    note: x.status !== 'READY' ? `needs ${(x.needs ?? []).join(', ')}` : x.role !== 'SIGNAL' ? String(x.role).toLowerCase() : undefined }));
  const defItems = (defs?.items ?? []).filter((x: Row) => x.status === 'ACTIVE' || e.signals.includes(x.code)).map((x: Row) => ({ id: x.code, label: x.code.replace(/_/g, ' ').toLowerCase(),
    note: x.name, group: x.builtin ? 'Built-in signals' : 'Your signals' }));
  const libLabel = (k: string) => libItems.find((i: Row) => i.id === k)?.label ?? k;
  const sigLabel = (k: string) => k.replace(/_/g, ' ').toLowerCase();
  const useDesk = strategyCodes.length > 0 && strategyCodes.every(c => e.strategies.includes(c));
  const chips = (vals: string[], key: 'signals' | 'library_signals' | 'strategies', label: (k: string) => string = k => k) => <div className="ms-chips">
    {vals.map(k => <span key={k} className="ms-chip"><span className="ms-chip-t">{label(k)}</span>
      <button type="button" className="ms-x" aria-label={`Remove ${k}`} onClick={() => E({ [key]: vals.filter(x => x !== k) } as Partial<Engine>)}><Icon name="close" size={10} /></button></span>)}
    {!vals.length && <small className="ms-none">None chosen.</small>}</div>;
  const rows: Row[] = flow?.rows ?? [];
  const live = new Set((flow?.rows ?? []).flatMap((r: Row) => (r.si?.items ?? []).map((x: Row) => x.code))).size || (flow?.signals ?? []).length;
  const off = part === 'mi' ? !(e.use_regime || e.use_htf) : part === 'si' ? !(e.signals.length + e.library_signals.length) : !e.strategies.length;
  return <div className="dd-step" aria-label={part === 'mi' ? 'Market intelligence' : part === 'si' ? 'Signal intelligence' : 'Strategy votes'}>
    <p className="dd-lead">{part === 'mi' ? 'The market state of each instrument — direction, regime and volatility — on its decision timeframe and the higher ones (closed bars only).'
      : part === 'si' ? 'Signals score each instrument from −100 (sell) to +100 (buy). Choose which ones the decision engine reads.'
      : 'Each chosen strategy votes +100 when long, −100 when short and 0 when flat.'}</p>
    {off && <p className="dd-warn" role="alert">{part === 'mi' ? 'Not used: the decision engine ignores the market state.' : part === 'si'
      ? `The decision engine reads no signal${live ? ` (${live} are live on this desk)` : ''}. Choose some below, or it decides without them.`
      : 'The decision engine reads no strategy vote. Tick “Use the chosen strategies as votes” below to include them.'}</p>}
    {part === 'mi' && <section className="dd-box"><header><span className="dd-tag mi">MI</span><b>Use in the decision</b></header>
      <label className="dk-radio"><input type="checkbox" checked={e.use_regime} onChange={x => E({ use_regime: x.target.checked })} /> Market state on the decision timeframe ({e.timeframe})</label>
      <label className="dk-radio"><input type="checkbox" checked={e.use_htf} onChange={x => E({ use_htf: x.target.checked })} /> Higher timeframes must agree</label>
      <small className="dd-help">The decision timeframe is set in step 4 (Decision engine).</small></section>}
    {part === 'si' && <section className="dd-box"><header><span className="dd-tag si">SI</span><b>Read by the engine</b>
      <small>{e.signals.length} of {Math.max(defItems.length, live)} live signals · {e.library_signals.length} formulas</small></header>
      <small className="dd-sub">Live signals</small>{chips(e.signals, 'signals', sigLabel)}
      <small className="dd-sub">Formulas (computed on this desk’s bars)</small>{chips(e.library_signals, 'library_signals', libLabel)}
      <span className="seg dd-switch" role="tablist" aria-label="Add from">
        <button type="button" role="tab" aria-selected={list === 'defs'} aria-pressed={list === 'defs'} onClick={() => setList('defs')}>Add live signals ({defItems.length})</button>
        <button type="button" role="tab" aria-selected={list === 'lib'} aria-pressed={list === 'lib'} onClick={() => setList('lib')}>Add formulas ({libItems.length})</button></span>
      <div className="dd-inlist">{list === 'defs'
        ? <ChooseList title="Signals" items={defItems} max={30} value={e.signals} onChange={v => E({ signals: v })} />
        : <ChooseList title="Formulas" items={libItems} max={100} value={e.library_signals} onChange={v => E({ library_signals: v })} />}</div></section>}
    {part === 'st' && <section className="dd-box"><header><span className="dd-tag st">ST</span><b>Strategies as votes in the decision</b></header>
      <label className="dk-radio"><input type="checkbox" aria-label="Use this desk's strategies as engine inputs" checked={useDesk} disabled={!strategyCodes.length}
        onChange={x => E({ strategies: x.target.checked ? [...new Set([...e.strategies, ...strategyCodes])].slice(0, 30) : e.strategies.filter(c => !strategyCodes.includes(c)) })} /> Use the chosen strategies as votes ({strategyCodes.length})</label>
      {chips(e.strategies, 'strategies')}</section>}
    <section className="dd-box" aria-label="Results now"><header><Icon name="data" /> <b>Now, per instrument</b><small>{flow ? `${rows.length} instrument(s) · ${flow.timeframe} · ${when(flow.at)}` : 'loading…'}</small>
      <span className="push" />{onRefresh && <button type="button" className="tb-btn" onClick={onRefresh}><Icon name="now" /> Refresh</button>}</header>
      {!rows.length ? <small className="cfg-note">{flow ? 'Choose instruments under Input.' : 'Loading the stages’ results…'}</small> :
        <div className="dd-scroll"><table className="cfg-table dd-out"><thead><tr><th>Instrument</th>
          {part === 'mi' && <><th>Feed</th><th>Market ({flow?.timeframe})</th><th>By timeframe</th></>}
          {part === 'si' && <><th>Mean score</th><th>Each signal</th></>}
          {part === 'st' && <><th>Runs</th><th>Last strategy signal</th></>}</tr></thead>
          <tbody>{rows.map((r: Row) => <tr key={r.instrument_id}>
            <td><b>{r.symbol}</b><br /><small>{r.source_name ?? r.source ?? '—'}{r.pinned ? ' · pinned' : ''}</small></td>
            {part === 'mi' && <><td><span className={`pill ${r.md.state === 'LIVE' ? 'ok' : r.md.state === 'CLOSED' ? 'muted' : 'bad'}`}>{String(r.md.state).toLowerCase().replace('_', ' ')}</span>
              {r.md.age_s != null && <><br /><small>{r.md.age_s < 120 ? `${r.md.age_s}s ago` : `${Math.round(r.md.age_s / 60)} min ago`}</small></>}</td>
            <td>{r.mi.now ? <><span className={`pill ${r.mi.now.regime === 'TREND_UP' ? 'ok' : r.mi.now.regime === 'TREND_DOWN' ? 'bad' : 'muted'}`}>{REG[r.mi.now.regime] ?? r.mi.now.regime}</span>
              <br /><small>volatility {String(r.mi.now.volatility ?? '—').toLowerCase()} · confidence {Math.round(r.mi.now.confidence)}%</small></> : <small className="cfg-note">not computed</small>}</td>
            <td className="dd-tfs">{Object.entries(r.mi.by_tf ?? {}).map(([t, g]) => <span key={t} className={`dd-tf ${g === 'TREND_UP' ? 'ok' : g === 'TREND_DOWN' ? 'bad' : ''}`} title={`${t}: ${String(g).toLowerCase().replace('_', ' ')}`}>{t} {ARROW[String(g)] ?? '·'}</span>)}</td></>}
            {part === 'si' && <><td>{r.si.mean == null ? <small className="cfg-note">no live score</small> : <><span className={`num pill ${scoreTone(r.si.mean)}`}>{r.si.mean > 0 ? `+${r.si.mean}` : r.si.mean}</span><br /><small>{r.si.long} buy · {r.si.short} sell</small></>}</td>
            <td className="dd-sis">{(r.si.items ?? []).slice(0, 12).map((x: Row) => <span key={x.code} className={`dd-si ${scoreTone(x.score)} ${e.signals.includes(x.code) ? 'used' : ''}`} title={`${x.code}: ${x.score} (was ${x.previous})${e.signals.includes(x.code) ? ' · read by the engine' : ''}`}>
              {x.code.replace(/_/g, ' ').toLowerCase()} <b className="num">{x.score == null ? '—' : Math.round(x.score)}</b></span>)}{(r.si.items ?? []).length > 12 && <small> +{r.si.items.length - 12}</small>}</td></>}
            {part === 'st' && <><td>{r.st.runs}</td><td>{r.st.last ? <small className={r.st.last.side === 'BUY' ? 'ok' : r.st.last.side === 'SELL' ? 'bad' : ''}>{r.st.last.code}: {r.st.last.side} · {when(r.st.last.bar_time)}</small> : <small className="cfg-note">none yet</small>}</td></>}
          </tr>)}</tbody></table></div>}
      {part === 'mi' && <small className="dd-help">▲ up · ▼ down · ↔ range · ~ changing · … warming up. From the Market intelligence stage. <button type="button" className="link" onClick={() => goto('Intelligence')}>Market intelligence ↗</button></small>}
      {part === 'si' && <small className="dd-help">Underlined signals are read by the engine. From the Signal intelligence stage. <button type="button" className="link" onClick={() => goto('Signals')}>Signal intelligence ↗</button></small>}
      {part === 'st' && <small className="dd-help">From this desk’s strategy runs.</small>}
    </section>
  </div>;
}

const TEMPLATES: [string, string][] = [
  ['Trend with confirmation', `# 1. Market: trend on this timeframe and the higher ones
trend = 0.6*mi_trend + 0.4*coalesce(mi_htf, mi_trend)
# 2. Signals: the mean live signal score, and its change over 3 bars
signals = coalesce(si_score, 0)
momentum = coalesce(si_score - si_score[t-3], 0)
# 3. Strategies: the desk's strategies as a vote
strategies = coalesce(st_score, 0)
# 4. Combine: market leads, signals confirm, strategies add
score = clamp(0.45*trend + 0.35*signals + 0.10*momentum + 0.10*strategies, -100, 100)
# 5. Gates: only with the market state
allow_buy = mi_regime >= 0 and mi_vol < 90
allow_sell = mi_regime <= 0 and mi_vol < 90`],
  ['Regime switch', `# Trend-follow in trends, fade in ranges
trending = abs(mi_regime) > 30
follow = 0.5*mi_trend + 0.5*coalesce(si_score, 0)
fade = -0.7*coalesce(si_score, 0)
score = clamp(if(trending, follow, fade), -100, 100)
allow_buy = mi_vol < 85
allow_sell = mi_vol < 85`],
  ['Signals vote, market filter', `# Signals decide; the market only filters
votes = coalesce(si_score, 0)
score = clamp(votes, -100, 100)
allow_buy = mi_trend > -20 and coalesce(mi_htf, 0) > -30
allow_sell = mi_trend < 20 and coalesce(mi_htf, 0) < 30`],
];

/** The decision program editor: line numbers, the inputs to insert, templates, check (server) with the steps it found. */
function ProgramEditor({ engine, names, onChange }: { engine: Engine; names: string[]; onChange: (p: string) => void }) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const [chk, setChk] = useState<{ ok: boolean; text: string; steps?: Row[] } | null>(null), [busy, setBusy] = useState(false);
  const text = engine.program ?? '';
  const lines = text.split('\n').length;
  const insert = (w: string) => { const el = ta.current; if (!el) { onChange(text + w); return; }
    const a = el.selectionStart ?? text.length, b = el.selectionEnd ?? text.length; onChange(text.slice(0, a) + w + text.slice(b));
    requestAnimationFrame(() => { el.focus(); el.selectionStart = el.selectionEnd = a + w.length; }); };
  const check = async () => { setBusy(true); try { const r: Row = await api('trading/desks/check-program', 'POST', { ...engine, method: 'PROGRAM', program: text });
    setChk({ ok: true, text: `OK: ${r.steps.length} steps · looks back ${r.lookback} bar(s) · reads ${r.uses.join(', ') || 'nothing'}`, steps: r.steps }); }
    catch (e) { setChk({ ok: false, text: String((e as Error).message) }); } finally { setBusy(false); } };
  return <div className="dd-prog" aria-label="Decision program">
    <div className="dd-prog-bar"><label className="dd-inline">Start from <select aria-label="Program template" value="" onChange={x => { const t = TEMPLATES.find(y => y[0] === x.target.value); if (t) onChange(t[1]); }}>
      <option value="">a template…</option>{TEMPLATES.map(([l]) => <option key={l}>{l}</option>)}</select></label>
      <span className="push" /><small>{lines} line(s) · {text.length}/8000</small>
      <button type="button" className="primary" disabled={busy || !text.trim()} onClick={check}><Icon name="search" size={12} /> Check</button></div>
    <div className="dd-code"><pre className="dd-gutter" aria-hidden="true">{Array.from({ length: lines }, (_, i) => i + 1).join('\n')}</pre>
      <textarea ref={ta} aria-label="Program" spellCheck={false} rows={Math.min(22, Math.max(8, lines + 1))} value={text}
        onChange={x => { onChange(x.target.value); setChk(null); }}
        onKeyDown={x => { if (x.key === 'Tab') { x.preventDefault(); insert('  '); } }} /></div>
    {chk && <p className={chk.ok ? 'dd-ok' : 'cfg-error'} role="status">{chk.text}</p>}
    {chk?.steps && <div className="dd-steplist">{chk.steps.map((x: Row) => <span key={x.name} className="dd-node">L{x.line} {x.name} <small>{x.kind === 'bool' ? 'true/false' : 'number'}</small></span>)}</div>}
    <details className="dd-ref"><summary>Inputs and language</summary>
      <div className="dd-names">{names.map(n => <button key={n} type="button" className="dd-name" title={`Insert ${n}`} onClick={() => insert(n)}>{n}</button>)}</div>
      <small className="dd-help">One step per line: <code>name = expression</code>; <code># comment</code>. Numbers, + − * / ^, comparisons, <code>and or not</code>,
        <code>x[t-1]</code> (earlier bars only), functions abs min max clamp sqrt log exp round sign if(cond, a, b) coalesce(x, y) floor ceil.
        Inputs are −100…+100 (mi_vol 0…100). Must set <code>score</code>; <code>allow_buy</code> / <code>allow_sell</code> are optional true/false gates.
        Same closed bars → same result; runs in a sandbox (no code execution, no data outside the inputs).</small></details>
  </div>;
}

/** What the engine has to work with: market on/off and how many signals, formulas and strategy votes. */
export const engineInputs = (e: Engine) => ({ mi: e.use_regime || e.use_htf, si: e.signals.length + e.library_signals.length, st: e.strategies.length });

/** ④ The rule-based engine: the decision timeframe, how the inputs combine, and every gate in one place. 0.86.0: the quality
 *  gates (hit rate, trades, reward : risk, horizon) are one set of values used by the engine and by the strategy-entry filter;
 *  the trade plan (entry, stop, target) moved to step 6, its only place. */
export function EngineStep({ d, set, deskTfs, sel, setSel, planForcesFilter, onEngineStrategy }: { d: Decision; set: (f: (d: Decision) => Decision) => void; deskTfs: string[];
  sel: Row; setSel: (p: Row) => void; planForcesFilter: string; onEngineStrategy: () => Promise<string> }) {
  const e = d.engine, E = (p: Partial<Engine>) => set(x => ({ ...x, engine: { ...x.engine, ...p } }));
  const both = (p: Partial<Engine>, q: Row) => { E(p); setSel(q); };   // one value, written where the engine and the entry filter read it
  const inp = engineInputs(e);
  const [msg, setMsg] = useState(''), [busy, setBusy] = useState(false);
  const names = ['mi_trend', 'mi_regime', 'mi_htf', 'mi_vol', 'mi_score', 'si_score', 'st_score', ...e.signals.map(k => `si_${k.toLowerCase()}`),
    ...e.library_signals.map(k => `si_lib_${k.toLowerCase()}`), ...e.strategies.map(c => `st_${c.toLowerCase()}`)];
  const missing = [!inp.mi && 'market', !inp.si && 'signals', !inp.st && 'strategy votes'].filter(Boolean) as string[];
  const hitOff = !e.min_probability;
  return <div className="dd-step" aria-label="Decision engine">
    <p className="dd-lead">The engine turns the inputs of steps 1–3 into BUY, SELL or WAIT. Same closed bars, same decision.</p>
    <section className="dd-box"><header><b>Inputs</b><small>from steps 1–3</small></header>
      <div className="dd-inputs">
        <span className={`pp-chip ${inp.mi ? 'ok' : 'bad'}`}>1 · Market {inp.mi ? 'on' : 'off'}</span>
        <span className={`pp-chip ${inp.si ? 'ok' : 'bad'}`}>2 · {inp.si} signal(s)</span>
        <span className={`pp-chip ${inp.st ? 'ok' : 'bad'}`}>3 · {inp.st} strategy vote(s)</span>
        <label className={`pp-chip ${e.use_oc ? 'ok' : ''}`} title="The OC score of the newest option-chain read taken by each bar's end (never a later one). Only for instruments whose underlying has a chain (NIFTY, BANKNIFTY…)."><input type="checkbox" aria-label="Use option chain intelligence" checked={!!e.use_oc} onChange={x => E({ use_oc: x.target.checked })} /> Option chain</label>
        <label className="dd-inline">Decide on <select aria-label="Decision timeframe" value={e.timeframe} onChange={x => E({ timeframe: x.target.value })}>{TFS.map(t => <option key={t}>{t}</option>)}</select></label>
      </div>
      {missing.length > 0 && <p className="dd-warn" role="alert">{missing.length === 3 ? 'No inputs: the engine has nothing to decide on — choose them in steps 1–3.'
        : `No ${missing.join(' and ')}: the engine decides on ${[inp.mi && 'the market', inp.si && 'signals', inp.st && 'strategy votes'].filter(Boolean).join(' and ')} only. Add them in steps 1–3, or keep it so on purpose.`}</p>}
      {deskTfs.length > 0 && !deskTfs.includes(e.timeframe) && <p className="dd-warn">The desk’s timeframes are {deskTfs.join(', ')}; the engine decides on {e.timeframe}.</p>}
    </section>
    <section className="dd-box"><header><b>Combine</b></header>
      <span className="seg" role="radiogroup" aria-label="Engine method">{(['WEIGHTED', 'MAJORITY', 'UNANIMOUS', 'FORMULA', 'PROGRAM'] as const).map(m =>
        <button key={m} type="button" role="radio" aria-checked={e.method === m} aria-pressed={e.method === m} onClick={() => E({ method: m,
          formula: m === 'FORMULA' ? (e.formula || '0.4*mi_score + 0.4*si_score + 0.2*st_score') : e.formula, program: m === 'PROGRAM' ? (e.program || TEMPLATES[0][1]) : e.program })}>
          {m === 'PROGRAM' ? 'Program' : m[0] + m.slice(1).toLowerCase()}</button>)}</span>
      <small className="dd-help">{{ WEIGHTED: 'Score = the weighted average of market, signals and strategies (each −100…+100).', MAJORITY: 'Each input votes when its value reaches the vote level; the score is the net vote.', UNANIMOUS: 'Every voting input must agree.', FORMULA: 'One expression over the named inputs (no code, no look-ahead).', PROGRAM: 'Your own decision program: named steps, one per line; it must set score (and may set allow_buy / allow_sell).' }[e.method]}</small>
      {e.method === 'PROGRAM' && <ProgramEditor engine={e} names={names} onChange={program => E({ program })} />}
      {e.method === 'WEIGHTED' && <div className="dk-grid dd-3">
        <DecTxt label={`Weight · market${inp.mi ? '' : ' (off)'}`} v={e.weight_mi} set={v => E({ weight_mi: v })} disabled={!inp.mi} />
        <DecTxt label={`Weight · signals${inp.si ? '' : ' (none)'}`} v={e.weight_si} set={v => E({ weight_si: v })} disabled={!inp.si} />
        <DecTxt label={`Weight · strategies${inp.st ? '' : ' (none)'}`} v={e.weight_st} set={v => E({ weight_st: v })} disabled={!inp.st} />
        {e.use_oc && <DecTxt label="Weight · option chain" v={e.weight_oc ?? '1'} set={v => E({ weight_oc: v })} />}</div>}
      {e.method === 'FORMULA' && <><textarea aria-label="Engine formula" rows={3} spellCheck={false} value={e.formula ?? ''} onChange={x => E({ formula: x.target.value })} />
        <small className="dd-help">Names: {names.join(', ')}</small></>}
    </section>
    <section className="dd-box"><header><b>Gates</b><small>all must hold for BUY / SELL; otherwise WAIT</small></header>
      <div className="dk-grid dd-3">
        <Num label="Min |score|" v={e.min_score} lo={1} set={v => E({ min_score: v })} />
        <Num label="Min agreement %" v={e.min_agreement} set={v => E({ min_agreement: v })} hint="% of voting inputs on the side" />
        <Num label="Vote level" v={e.vote_threshold} set={v => E({ vote_threshold: v })} hint="an input votes only from this |value|" />
      </div>
      <small className="dd-sub">Quality — measured by replaying the plan on history (0 = off)</small>
      <div className="dk-grid dd-3">
        <Num label="Min hit rate %" v={e.min_probability} set={v => both({ min_probability: v }, { min_probability: v })} hint="0 = not checked" />
        <Num label="Min trades measured" v={e.min_samples} lo={1} hi={10000} disabled={hitOff} set={v => both({ min_samples: v }, { min_samples: v })} hint={hitOff ? 'used with a minimum hit rate' : undefined} />
        <DecTxt label="Min reward : risk" v={e.min_rr} set={v => both({ min_rr: v }, { min_rr: v || '0' })} />
        <Num label="Measure over (bars)" v={e.horizon_bars} lo={1} hi={500} set={v => both({ horizon_bars: v }, { horizon_bars: v })} />
        <Num label="Max bars held (test)" v={Number(sel.max_hold_bars)} lo={1} hi={1000} set={v => setSel({ max_hold_bars: v })} />
        <Num label="Costs per trade (ticks)" v={Number(sel.cost_ticks)} hi={100000} set={v => setSel({ cost_ticks: v })} />
        <label>Replay cost basis <select value={e.cost_basis} onChange={x => E({ cost_basis: x.target.value as Engine['cost_basis'] })}>
          <option value="FIXED_TICKS">Fixed round-trip ticks</option>
          <option value="ENTRY_SPREAD_PLUS_TICKS">Historical entry spread plus ticks</option>
        </select></label>
        <Num label={e.cost_basis === 'ENTRY_SPREAD_PLUS_TICKS' ? 'Commission and slippage (ticks)' : 'Round-trip cost (ticks)'}
          v={e.cost_ticks} hi={100000} set={v => E({ cost_ticks: v })} />
      </div>
    </section>
    <section className="dd-box"><header><b>Strategy entries</b><small>extra checks on each strategy’s own entry</small></header>
      <label className="dk-radio"><input type="checkbox" checked={!!sel.enabled || !!planForcesFilter} disabled={!!planForcesFilter} onChange={x => setSel({ enabled: x.target.checked })} />
        <span><b>Check each strategy entry</b><br /><small>With the quality gates above and these filters. Off: entries pass as they are (risk still checks every order).{planForcesFilter ? ` On because ${planForcesFilter} (step 6).` : ''}</small></span></label>
      {(sel.enabled || planForcesFilter) && <div className="dk-grid dd-3">
        <Num label="Min strategy strength" v={Number(sel.min_strength)} set={v => setSel({ min_strength: v })} />
        <DecTxt label="Min expected R (blank: off)" v={sel.min_expected_r ?? ''} optional set={v => setSel({ min_expected_r: v || null })} />
        <label>Timeframes must <select value={sel.mtf} onChange={x => setSel({ mtf: x.target.value })}>
          <option value="OFF">not checked</option><option value="HIGHER_AGREES">agree on the higher ones</option><option value="ALL_AGREE">all agree</option></select></label>
        <Num label="Min timeframe odds %" v={Number(sel.mtf_min_probability)} disabled={sel.mtf === 'OFF'} set={v => setSel({ mtf_min_probability: v })} />
        <label>Two runs on one instrument <select value={sel.conflict} onChange={x => setSel({ conflict: x.target.value })}>
          <option value="SKIP">take the first only</option><option value="ALLOW">allow both</option></select></label>
      </div>}
    </section>
    <section className="dd-box"><header><b>Let the engine open trades itself</b><small>optional</small></header>
      <small className="dd-help">An engine that opens trades is a model like any strategy: it becomes a draft strategy of the engine’s formulas, then is backtested and approved in step 3 before it can trade (Paper first).</small>
      <span className="mw-actions"><button type="button" disabled={busy || !e.library_signals.length} onClick={async () => { setBusy(true); setMsg(''); try { setMsg(await onEngineStrategy()); } catch (x) { setMsg(String((x as Error).message)); } finally { setBusy(false); } }}>
        Make the engine a strategy</button>{!e.library_signals.length && <small className="cfg-note">Needs formulas chosen in step 2.</small>}</span>
      {msg && <p className="cfg-note" role="status">{msg}</p>}</section>
  </div>;
}

/** ⑤ The AI check: role, confidence, failure policy, the evidence sent and the desk's brief. Roles other than Off need the
 *  analyst configured on the server. */
export function AiStep({ d, set, status }: { d: Decision; set: (f: (d: Decision) => Decision) => void; status?: Row }) {
  const a = d.ai, A = (p: Partial<Ai>) => set(x => ({ ...x, ai: { ...x.ai, ...p } }));
  const ready = !!status?.configured;
  return <div className="dd-step" aria-label="AI analyst">
    <p className={`dd-status ${ready ? 'ok' : 'off'}`} role="status"><span className="sb-dot" /> {ready
      ? <>AI analyst ready: <b>{status!.provider}</b> · {status!.model} · answers within {status!.timeout_s}s</>
      : <>The AI analyst is not set up on the server, so it can only be Off. The owner sets it up on the server (provider, model and key file); the key never reaches this screen.</>}</p>
    <section className="dd-box"><header><b>Role</b></header>
      <div className="dd-cards" role="radiogroup" aria-label="AI role">{ROLES.map(([v, l, n]) => { const dis = v !== 'OFF' && !ready && a.role !== v; return <label key={v} className={`dd-card ${a.role === v ? 'on' : ''} ${dis ? 'dis' : ''}`} title={dis ? 'Needs the analyst set up on the server' : undefined}>
        <input type="radio" name="ai-role" checked={a.role === v} disabled={dis} onChange={() => A({ role: v })} /><b>{l}</b><small>{n}</small></label>; })}</div>
      {a.role !== 'OFF' && !ready && <p className="dd-warn" role="alert">This role is set but the analyst is not set up: {a.on_failure === 'HOLD' ? 'every entry it checks is held.' : 'it is skipped.'} Set it to Off, or have it set up.</p>}
      <div className="dk-grid dd-3">
        <Num label="Confidence % (confirm / veto)" v={a.min_confidence} disabled={a.role === 'OFF' || a.role === 'ADVISE'} set={v => A({ min_confidence: v })} />
        <label>When it does not answer <select aria-label="AI on failure" value={a.on_failure} disabled={a.role === 'OFF'} onChange={x => A({ on_failure: x.target.value as Ai['on_failure'] })}>
          <option value="HOLD">Hold the entry</option><option value="IGNORE">Go on without it</option></select></label>
      </div></section>
    <section className="dd-box"><header><b>What it is sent</b><small>only these parts; prices as exact text; never an account or key</small></header>
      <div className="dk-chips" role="group" aria-label="AI evidence">{PARTS.map(([k, l]) => <label key={k} className="dk-chip"><input type="checkbox" checked={a.send.includes(k)}
        onChange={() => A({ send: a.send.includes(k) ? a.send.filter(x => x !== k) : [...a.send, k] })} />{l}</label>)}</div>
      {a.send.includes('BARS') && <Num label="Recent bars" v={a.bars} lo={1} hi={200} set={v => A({ bars: v })} />}
      <label className="dd-brief">Desk brief to the analyst <textarea aria-label="AI brief" rows={3} maxLength={2000} placeholder="e.g. Trend-following desk; prefer WAIT around high-impact news; never fight the D1 trend."
        value={a.brief} onChange={x => A({ brief: x.target.value })} /></label>
      <small className="dd-help">It answers BUY, SELL or WAIT with a confidence (0–100), its reasons, risks and what would prove it wrong. Every answer is kept in the decision log.</small>
    </section>
  </div>;
}

/** Output › what happens to a decision (0.86.0, moved from Processing): which decision may go on to execution. A choice
 *  that cannot work (no engine inputs, no analyst) is disabled with the reason. */
export function RouteCards({ d, set, aiReady }: { d: Decision; set: (f: (d: Decision) => Decision) => void; aiReady: boolean }) {
  const inp = engineInputs(d.engine), noEngine = !(inp.mi || inp.si || inp.st);
  const why: Record<string, string> = { ENGINE_CONFIRM: noEngine ? 'the engine has no inputs (Processing 1–3)' : '', ENGINE_AND_AI: noEngine ? 'the engine has no inputs (Processing 1–3)' : !aiReady ? 'the AI analyst is not set up' : '' };
  return <div className="dk-field" role="radiogroup" aria-label="Which decision goes on"><span>Which decision goes on</span>
    {ROUTES.map(([v, l, n]) => <label key={v} className="dk-radio" title={why[v] ? `Not available: ${why[v]}` : undefined}>
      <input type="radio" name="route" checked={d.route === v} disabled={!!why[v] && d.route !== v} onChange={() => set(x => ({ ...x, route: v }))} />
      <b>{l}</b> <small>{n}{why[v] ? ` · not available: ${why[v]}` : ''}</small></label>)}
    {d.route !== 'STRATEGY' && why[d.route] && <small className="dk-warn" role="alert">Chosen, but {why[d.route]}: entries will be held.</small>}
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
  const minTrades: number = (config as Row)?.processing?.decision?.engine?.min_samples ?? 30;
  return <FloatWin title="Decision board" width={1400} height={680} onClose={onClose}
    footer={<><small>{res ? `${res.rows.length} instrument(s) · decision timeframe ${res.timeframe} · route ${String(res.route).toLowerCase().replaceAll('_', ' ')} · AI ${String(res.ai_role).toLowerCase()}` : ''}</small><span className="push" />
      <button type="button" disabled={!!busy} onClick={() => void run(false)}><Icon name="now" /> Evaluate now</button>
      <button type="button" className="primary" disabled={!!busy || !aiOn || !res?.ai_status?.configured} title={!res?.ai_status?.configured ? res?.ai_status?.why : !aiOn ? 'Choose an AI role first' : 'Up to 10 instruments a press; each answer is recorded'}
        onClick={() => void run(true)}>{busy === 'ai' ? 'Asking…' : 'Ask the AI analyst'}</button></>}>
    <Msg error={err} />
    {busy && !res && <p role="status">Evaluating…</p>}
    {res && <div className="dd-scroll"><table className="cfg-table dd-board" aria-label="Decision board table"><thead><tr><th>Instrument</th><th>Source</th><th>Market</th><th title="market · signals · strategies">Groups mi · si · st</th>
      <th>Engine</th><th>Replay hit rate</th><th>Plan entry · stop · target</th><th>AI analyst</th><th>Entry now</th></tr></thead>
      <tbody>{res.rows.map((r: Row) => { const e = r.engine; const vb = r.verdict?.BUY ?? [], vs = r.verdict?.SELL ?? [];
        return [<tr key={r.instrument_id} className={open === r.instrument_id ? 'sel' : ''} onClick={() => setOpen(open === r.instrument_id ? null : r.instrument_id)}>
          <td><b>{r.symbol}</b></td><td>{r.source_name ?? r.source}{r.pinned ? ' · pinned' : ''}<br /><small>{r.broker_symbol}</small></td>
          {!e ? <td colSpan={7} className="cfg-note">{r.note}</td> : <>
            <td>{String(e.market?.regime ?? '').toLowerCase().replaceAll('_', ' ')}<br /><small>vol {String(e.market?.volatility ?? '').toLowerCase()} · {e.market?.confidence}%</small></td>
            <td className="num">{['mi', 'si', 'st'].map(g => e.groups?.[g] == null ? '—' : e.groups[g]).join(' · ')}</td>
            <td><span className={`pill ${tone(e.decision)}`}>{e.decision}</span> <span className="num">{e.score ?? '—'}</span><br /><small>{e.agreement}% agree · {e.timeframe}</small></td>
            <td className="num">{r.odds?.probability != null ? `${r.odds.probability}%` : '—'}<br /><small className={(r.odds?.trades ?? 0) < minTrades ? 'dk-warn' : undefined}
              title={(r.odds?.trades ?? 0) < minTrades ? `Fewer than ${minTrades} trades: too few to trust; the hit-rate gate holds when it is on` : undefined}>{r.odds?.trades ?? 0} trades{(r.odds?.trades ?? 0) < minTrades ? ` · few (< ${minTrades})` : ''}</small></td>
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
          </div></td></tr>]; })}</tbody></table></div>}
    <details className="dd-log" open><summary>Decision log ({log?.items?.length ?? 0}) — every evaluation, at run time and on this board, kept unchanged</summary>
      <table className="cfg-table"><thead><tr><th>When</th><th>Instrument</th><th>Side</th><th>Route · AI</th><th>Engine</th><th>AI</th><th>Outcome</th><th>Why</th></tr></thead>
        <tbody>{(log?.items ?? []).map((x: Row) => <tr key={x.id}><td>{when(x.created_at)}</td><td>{x.symbol}</td><td>{x.side ?? '—'}</td>
          <td><small>{String(x.route).toLowerCase().replaceAll('_', ' ')} · {String(x.ai_role).toLowerCase()}</small></td>
          <td>{x.engine ? `${x.engine.decision} ${x.engine.score ?? ''}` : '—'}</td><td>{x.ai ? (x.ai.error ? 'no answer' : `${x.ai.decision} ${x.ai.confidence}%`) : '—'}</td>
          <td><span className={`pill ${x.outcome === 'PASS' ? 'ok' : x.outcome === 'HOLD' ? 'bad' : 'muted'}`}>{x.outcome}</span></td><td><small>{(x.reasons ?? []).join('; ')}</small></td></tr>)}</tbody></table></details>
  </FloatWin>;
}
