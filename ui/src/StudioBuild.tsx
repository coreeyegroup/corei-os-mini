/* Strategy Studio › Build, redesigned (1.37.0, DEC-189).
 * Why it exists: the Build stage put each label on the same line as its box, so labels wrapped next to the wrong field;
 * parameters, components, risk and execution were raw JSON boxes; the test account was an id typed by hand; and a required
 * parameter could be removed by mistake.
 * Purpose: the same one definition (universe, timeframes, context, logic, plan, sizing, risk, execution, test settings) as
 * form rows — label left, control right, unit and help underneath, one column when narrow — with pickers for instruments
 * and data sources, parameters drawn from each algorithm's own schema (required ones cannot be removed), signal-blend
 * components and filters as tables, and typed strategy limits. Pro view keeps every advanced control; raw JSON stays
 * available under "Advanced (JSON)" and in the Code view. Nothing that could be set before is lost.
 * Must never: decide validity itself (Check and Save go to the server), edit an approved or archived version, or drop a
 * value it does not show (unknown parameters and risk keys are kept and shown under Advanced). */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { api } from './Configuration';
import { goto } from './nav';
import { joinSource, splitSource } from './source';
import { Msg, useData, type Ctx, type Row } from './StageShell';
import { StrategyOptions } from './StrategyIntel';

const OPS = ['>', '<', '>=', '<=', 'CROSSES_ABOVE', 'CROSSES_BELOW'];
export const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const REGIMES = ['TREND_UP', 'TREND_DOWN', 'RANGE', 'TRANSITION'];
const SPLIT = ['timeframe', 'direction', 'allowed_regimes', 'blocked_volatility', 'confirm'];   // held in their own layers
const RISK_KINDS: [string, string, string, string][] = [
  ['MAX_DAILY_LOSS', 'Daily loss stop', 'account ccy', 'New entries stop for the day at this loss'],
  ['MAX_DRAWDOWN_PCT', 'Drawdown stop', '%', 'From the run\'s equity peak'],
  ['MAX_ORDER_QTY', 'Largest order', 'lots', ''],
  ['MAX_POSITION_QTY', 'Largest position', 'lots', 'Net, per instrument'],
  ['MAX_OPEN_POSITIONS', 'Open positions', 'positions', ''],
  ['MAX_TRADES_PER_DAY', 'Trades per day', 'orders', ''],
  ['MAX_LOSING_STREAK', 'Losing streak', 'closes', 'Losing closes in a row today before new risk stops'],
];
const ask = (q: string) => { const r = window.prompt(q); return r && r.trim().length >= 5 ? r.trim() : null; };
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

export type BuildProps = { d: Row | null; vid: string; refresh: () => void; ctx: Ctx | null; pro: boolean; go: (s: string) => void; ov: Row | null };

/* One form row: label left, control (and unit) right, help underneath. Stacks on narrow panels (strategy-studio.css). */
export function F({ label, unit, help, children, wide }: { label: string; unit?: string; help?: ReactNode; children: ReactNode; wide?: boolean }) {
  return <label className={`sf${wide ? ' sf-wide' : ''}`}><span className="sf-l">{label}</span>
    <span className="sf-c">{children}{unit && <em className="sf-u">{unit}</em>}</span>{help && <small className="sf-h">{help}</small>}</label>;
}

function Section({ title, help, children, className }: { title: string; help?: string; children: ReactNode; className?: string }) {
  return <fieldset className={`sf-sec ${className ?? ''}`}><legend>{title}</legend>{help && <p className="sf-note">{help}</p>}{children}</fieldset>;
}

function Checks({ label, options, value, set, ro, help }: { label: string; options: [string, string][]; value: string[]; set: (v: string[]) => void; ro: boolean; help?: string }) {
  return <div className="sf" role="group" aria-label={label}><span className="sf-l">{label}</span>
    <span className="sf-c sf-checks">{options.map(([v, l]) => <label key={v} className="sf-check"><input type="checkbox" disabled={ro} checked={value.includes(v)}
      onChange={e => set(e.target.checked ? [...value, v] : value.filter(x => x !== v))} /> {l}</label>)}</span>{help && <small className="sf-h">{help}</small>}</div>;
}

/* Several values chosen from a list, shown as removable chips (instruments, other markets). */
function Chips({ label, options, value, set, ro, empty, help }: { label: string; options: [string, string][]; value: string[]; set: (v: string[]) => void; ro: boolean; empty: string; help?: string }) {
  const left = options.filter(([v]) => !value.includes(v));
  return <div className="sf" role="group" aria-label={label}><span className="sf-l">{label}</span>
    <span className="sf-c sf-chips">{value.length ? value.map(v => <span key={v} className="sf-chip">{options.find(o => o[0] === v)?.[1] ?? v}
      {!ro && <button type="button" aria-label={`Remove ${v}`} onClick={() => set(value.filter(x => x !== v))}>×</button>}</span>) : <span className="sf-empty">{empty}</span>}
      {!ro && left.length > 0 && <select aria-label={`Add to ${label}`} value="" onChange={e => e.target.value && set([...value, e.target.value])}>
        <option value="">+ add…</option>{left.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}</span>
    {help && <small className="sf-h">{help}</small>}</div>;
}

function Rows({ title, rows, set, readOnly }: { title: string; rows: Row[]; set: (r: Row[]) => void; readOnly: boolean }) {
  return <fieldset className="sflow-rows"><legend>{title}</legend>
    {rows.map((r, i) => <div key={i} className="sf-rule">
      <input aria-label={`${title} field`} value={r.field} disabled={readOnly} onChange={e => set(rows.map((x, j) => j === i ? { ...x, field: e.target.value } : x))} />
      <select aria-label={`${title} operator`} value={r.op} disabled={readOnly} onChange={e => set(rows.map((x, j) => j === i ? { ...x, op: e.target.value } : x))}>{OPS.map(o => <option key={o}>{o}</option>)}</select>
      <input aria-label={`${title} value`} value={r.value} disabled={readOnly} onChange={e => set(rows.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} />
      {!readOnly && <button type="button" aria-label={`Remove ${title} condition ${i + 1}`} onClick={() => set(rows.filter((_, j) => j !== i))}>×</button>}</div>)}
    {!readOnly && <button type="button" onClick={() => set([...rows, { field: 'close', op: '>', value: 'ema50' }])}>Add condition</button>}
  </fieldset>;
}

/* ---------- parameters from the algorithm's own schema ---------- */

const typeOf = (p: Row): string => p.type ?? (p.anyOf ?? []).map((x: Row) => x.type).find((t: string) => t && t !== 'null') ?? (p.enum ? 'string' : 'object');
const enumOf = (p: Row, defs: Row): string[] | null => p.enum ?? (p.anyOf ?? []).map((x: Row) => x.enum ?? (x.$ref ? defs[x.$ref.split('/').pop()]?.enum : null)).find(Boolean)
  ?? (p.$ref ? defs[p.$ref.split('/').pop()]?.enum : null) ?? null;
function rangeText(p: Row): string {
  const lo = p.minimum ?? p.exclusiveMinimum, hi = p.maximum ?? p.exclusiveMaximum;
  if (lo == null && hi == null) return '';
  return `${lo ?? '…'}${p.exclusiveMinimum != null ? ' <' : ' ≤'} value${p.exclusiveMaximum != null ? ' <' : ' ≤'} ${hi ?? '…'}`;
}

function ParamForm({ algorithm, params, set, ro, pro, timeframe }: { algorithm: string; params: Row; set: (p: Row) => void; ro: boolean; pro: boolean; timeframe: string }) {
  const [algos] = useData<Row>('config/algorithms', 0);
  const [cat] = useData<Row>(algorithm === 'SIGNAL_BLEND' ? 'trading/signal-library/catalogue' : null, 0);
  const [add, setAdd] = useState('');
  const spec = (algos?.items ?? []).find((a: Row) => a.id === algorithm);
  const schema: Row = spec?.schema ?? { properties: {}, required: [] };
  const defs: Row = schema.$defs ?? {};
  const props = Object.entries(schema.properties ?? {}).filter(([k]) => !SPLIT.includes(k)) as [string, Row][];
  const required = new Set<string>(schema.required ?? []);
  const known = new Set(props.map(([k]) => k));
  const extra = Object.keys(params ?? {}).filter(k => !known.has(k));
  const put = (k: string, v: unknown) => { const n = { ...params }; if (v === undefined) delete n[k]; else n[k] = v; set(n); };
  const blend = algorithm === 'SIGNAL_BLEND';
  if (!spec) return <Section title={`${algorithm} parameters`}><p className="sf-note">Loading the parameters of {algorithm}…</p></Section>;
  return <Section title={`${spec.label ?? algorithm} parameters`} help={spec.description}>
    {props.map(([k, p]) => {
      const t = typeOf(p), opts = enumOf(p, defs), v = params?.[k];
      if (blend && (k === 'components' || k === 'gates'))
        return <BlendTable key={k} role={k === 'components' ? 'SIGNAL' : 'FILTER'} rows={v ?? []} set={r => put(k, r)} ro={ro} cat={cat?.items ?? []} timeframe={timeframe} />;
      if (t === 'array' || t === 'object')
        return <F key={k} label={p.title ?? k} help={<>{p.description}{' '}{pro ? 'Edit it under Advanced (JSON) below or in the Code view.' : 'Switch on Pro view to edit it.'}</>}>
          <span className="sf-ro">{Array.isArray(v) ? `${v.length} item(s)` : v && typeof v === 'object' ? `${Object.keys(v).length} setting(s)` : 'default'}</span></F>;
      const help = [p.description, rangeText(p), p.default !== undefined ? `default ${JSON.stringify(p.default)}` : '', required.has(k) ? 'required' : ''].filter(Boolean).join(' · ');
      const control = opts ? <select aria-label={`${algorithm} ${k}`} disabled={ro} value={v ?? ''} onChange={e => put(k, e.target.value || undefined)}>
          {!required.has(k) && <option value="">default</option>}{opts.map(o => <option key={o}>{o}</option>)}</select>
        : t === 'boolean' ? <input type="checkbox" aria-label={`${algorithm} ${k}`} disabled={ro} checked={!!(v ?? p.default)} onChange={e => put(k, e.target.checked)} />
        : <input aria-label={`${algorithm} ${k}`} disabled={ro} inputMode={t === 'string' ? 'text' : 'decimal'} placeholder={p.default !== undefined ? String(p.default) : ''}
            value={v == null ? '' : String(v)} onChange={e => { const raw = e.target.value;
              put(k, raw === '' ? (required.has(k) ? '' : undefined) : t === 'integer' && /^-?\d+$/.test(raw) ? Number(raw) : t === 'number' && /^-?\d+(\.\d+)?$/.test(raw) ? Number(raw) : raw); }} />;
      return <F key={k} label={p.title ?? k} help={help}>{control}</F>;
    })}
    {pro && extra.length > 0 && <F label="Other parameters" help="Not in this algorithm's schema; the server reports them on Check.">
      <span className="sf-ro">{extra.join(', ')}</span></F>}
    {pro && !ro && <div className="sf"><span className="sf-l">Add a parameter</span><span className="sf-c"><input aria-label="New parameter" value={add} onChange={e => setAdd(e.target.value)} placeholder="name" />
      <button type="button" disabled={!/^[a-z][a-z0-9_]{0,40}$/.test(add) || known.has(add)} onClick={() => { put(add, ''); setAdd(''); }}>Add</button></span></div>}
  </Section>;
}

/* Signal-blend components (signals with weights) or gates (filters with a score window). */
function BlendTable({ role, rows, set, ro, cat, timeframe }: { role: 'SIGNAL' | 'FILTER'; rows: Row[]; set: (r: Row[]) => void; ro: boolean; cat: Row[]; timeframe: string }) {
  const choices = cat.filter(x => x.role === role);
  const label = role === 'SIGNAL' ? 'Signals (weighted)' : 'Filters (must agree)';
  const edit = (i: number, patch: Row) => set(rows.map((r, j) => j === i ? { ...r, ...patch } : r));
  const blank = role === 'SIGNAL' ? { kind: choices[0]?.kind ?? 'EMA_TREND', parameters: {}, weight: 1 } : { kind: choices[0]?.kind ?? 'CHOPPINESS', parameters: {}, min_score: -100, max_score: 100 };
  return <div className="sf sf-wide" role="group" aria-label={label}><span className="sf-l">{label}</span><span className="sf-c">
    <table className="cfg-table compact sf-table"><thead><tr><th>Formula</th>{role === 'SIGNAL' ? <th>Weight</th> : <><th>Min score</th><th>Max score</th></>}<th>Settings</th><th /></tr></thead>
      <tbody>{rows.map((r, i) => { const e = cat.find(x => x.kind === r.kind); const defaults: Row = e?.defaults ?? {};
        return <tr key={i}>
          <td><select aria-label={`${label} ${i + 1} formula`} disabled={ro || !!r.definition} value={r.kind} onChange={ev => edit(i, { kind: ev.target.value, parameters: {} })}>
            {!choices.some(c => c.kind === r.kind) && <option>{r.kind}</option>}{choices.map(c => <option key={c.kind} value={c.kind} disabled={c.status !== 'READY'}>{c.label}{c.status !== 'READY' ? ' (needs data)' : ''}</option>)}</select>
            {r.definition && <small className="sf-h">definition {r.definition}{r.definition_version ? ` v${r.definition_version}` : ''} (pinned)</small>}</td>
          {role === 'SIGNAL' ? <td><input aria-label={`${label} ${i + 1} weight`} disabled={ro} inputMode="decimal" value={r.weight ?? 1} onChange={ev => edit(i, { weight: ev.target.value === '' ? 1 : Number(ev.target.value) })} /></td>
            : <><td><input aria-label={`${label} ${i + 1} min`} disabled={ro} inputMode="decimal" value={r.min_score ?? -100} onChange={ev => edit(i, { min_score: Number(ev.target.value) })} /></td>
              <td><input aria-label={`${label} ${i + 1} max`} disabled={ro} inputMode="decimal" value={r.max_score ?? 100} onChange={ev => edit(i, { max_score: Number(ev.target.value) })} /></td></>}
          <td><div className="sf-params">{Object.keys(defaults).length ? Object.entries(defaults).map(([k, dv]) =>
            <label key={k} className="sf-mini">{k}<input aria-label={`${label} ${i + 1} ${k}`} disabled={ro || !!r.definition} placeholder={String(dv)} value={r.parameters?.[k] ?? ''}
              onChange={ev => { const p = { ...(r.parameters ?? {}) }; if (ev.target.value === '') delete p[k]; else p[k] = /^-?\d+(\.\d+)?$/.test(ev.target.value) ? Number(ev.target.value) : ev.target.value; edit(i, { parameters: p }); }} /></label>)
            : <small className="sf-h">library defaults</small>}</div></td>
          <td>{!ro && (role === 'FILTER' || rows.length > 1) && <button type="button" aria-label={`Remove ${label} ${i + 1}`} onClick={() => set(rows.filter((_, j) => j !== i))}>×</button>}</td>
        </tr>; })}</tbody></table>
    {!ro && rows.length < (role === 'SIGNAL' ? 12 : 6) && <button type="button" onClick={() => set([...rows, blank])}>{role === 'SIGNAL' ? 'Add signal' : 'Add filter'}</button>}
  </span><small className="sf-h">{role === 'SIGNAL' ? `Combined score = Σ weight × score ÷ Σ |weight| on ${timeframe} bars; a negative weight inverts a signal. At least one signal.`
    : 'Entries only while every filter\'s score is inside its window; exits are never blocked. Empty settings use the library defaults.'}</small></div>;
}

/* ---------- Build ---------- */

export function Build({ d, vid, refresh, ctx, pro, go, ov }: BuildProps) {
  const [def, setDef] = useState<Row>(() => clone(d!.definition));
  const [view, setView] = useState<'RULES' | 'GUIDED' | 'GRAPH' | 'CODE' | 'OPTIONS'>('RULES');
  const [code, setCode] = useState(''), [note, setNote] = useState(''), [check, setCheck] = useState<Row | null>(null);
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const act = async (fn: () => Promise<unknown>, ok: string) => { setErr(''); setMsg(''); try { await fn(); setMsg(ok); refresh(); } catch (x) { setErr((x as Error).message); } };
  const [sourcesData] = useData<Row>('trading/sources', 120_000);
  const [instrumentsData] = useData<Row>('config/instruments', 300_000);
  useEffect(() => { setDef(clone(d!.definition)); setCode(''); }, [vid, d?.hash]);
  const archived = d!.strategy_status === 'ARCHIVED' || d!.case?.strategy_status === 'ARCHIVED';
  const ro = !d!.editable || archived || !(ctx?.canOps || ctx?.canRisk);
  const p: Row = def.logic.parameters ?? {};
  const setP = (k: string, v: unknown) => setDef({ ...def, logic: { ...def.logic, parameters: { ...p, [k]: v } } });
  const setL = (layer: string, k: string, v: unknown) => setDef({ ...def, [layer]: { ...(def[layer] ?? {}), [k]: v } });
  const ts: Row = def.test_settings ?? {};
  const current = view === 'CODE' && code ? (() => { try { return JSON.parse(code); } catch { return null; } })() : def;
  const save = () => void act(async () => {
    if (!current) throw new Error('The JSON does not parse.');
    await api(`studio/versions/${vid}/definition`, 'PUT', { definition: current, view, note: note || `saved in ${view.toLowerCase()} view`, version: d!.version.version });
    setNote('');
  }, 'Saved as a new revision.');
  const validate = () => void act(async () => setCheck(await api(`studio/versions/${vid}/validate`, 'POST', current)), '');
  const next = () => { const n = ask('Make the next version (a draft copy of this one). Note:'); if (n) void act(() => api(`studio/versions/${vid}/next`, 'POST', { note: n }), 'Next version created: pick it in the header.'); };
  const toGraph = () => { const c = window.prompt('Calculation graph code (A–Z, 0–9, _):', `${d!.version.code}_G`); if (!c) return; const r = ask('Reason:'); if (r)
    void act(() => api(`studio/versions/${vid}/to-graph`, 'POST', { code: c.toUpperCase(), reason: r }), 'Graph draft created: approve it in Calculation graphs, then make a GRAPH version.'); };
  const views = d!.views as string[];
  const tabs: [typeof view, string][] = [['RULES', def.logic.algorithm === 'RULES' ? 'Rules' : 'Logic & parameters'], ['GUIDED', 'Guided summary'], ['GRAPH', 'Graph'], ['CODE', 'Code'], ['OPTIONS', 'Options']];
  const setX = (k: string, v: unknown) => { const x = { ...(def.execution ?? {}) }; if (v === undefined) delete x[k]; else x[k] = v; setDef({ ...def, execution: x }); };
  const setRisk = (k: string, v: string) => { const r = { ...(def.risk ?? {}) }; if (v === '') delete r[k]; else r[k] = v; setDef({ ...def, risk: r }); };
  const sources: Row[] = sourcesData?.items ?? [];
  const srcValue = ts.account_id && ts.broker_symbol ? joinSource(ts.account_id, ts.broker_symbol) : '';
  const srcOptions = useMemo(() => {
    const o: [string, string][] = sources.map(s => [joinSource(s.account_id, s.broker_symbol), `${s.account_code} · ${s.broker_symbol}${s.instrument ? ` (${s.instrument})` : ''}`]);
    if (srcValue && !o.some(x => x[0] === srcValue)) o.unshift([srcValue, `${ts.broker_symbol} (not collected now)`]);
    return o;
  }, [sources, srcValue]);
  const sameAccount: [string, string][] = sources.filter(s => s.account_id === ts.account_id && s.broker_symbol !== ts.broker_symbol).map(s => [s.broker_symbol, s.broker_symbol]);
  const symbols: [string, string][] = (instrumentsData?.items ?? []).map((i: Row) => [i.symbol, `${i.symbol}${i.name ? ` · ${i.name}` : ''}`]);
  const cr: Row | null = def.universe?.contract_rule ?? null;
  const setCR = (k: string, v: unknown) => setL('universe', 'contract_rule', { ...(cr ?? { underlying: 'NIFTY', expiry: 'NEAREST_WEEKLY', instrument: 'FUTURE', strike: 'ATM', offset_steps: 0, roll_days_before_expiry: 1 }), [k]: v });
  const knownRisk = new Set(RISK_KINDS.map(r => r[0]));
  const otherRisk = Object.keys(def.risk ?? {}).filter(k => !knownRisk.has(k));
  return <div className="sflow-body sflow-build"><Msg error={err} notice={msg} />
    {!d!.editable && d!.version.state !== 'DRAFT' && <p className="cfg-note">This version is {String(d!.version.state).toLowerCase()}: approved versions are frozen. {(ctx?.canOps || ctx?.canRisk) && !archived && <button onClick={next}>Make the next version</button>}</p>}
    <div className="intel-bar" role="tablist" aria-label="Definition views">{tabs.filter(([t]) => pro || t !== 'GRAPH' || views.includes('GRAPH')).map(([t, l]) =>
      <button key={t} role="tab" aria-selected={view === t} onClick={() => setView(t)}>{l}{views.includes(t) ? '' : ' ·'}</button>)}</div>

    {view === 'RULES' && (def.logic.algorithm === 'RULES' ? <Section title="Rules" help="Long entries need every condition; exits need any one.">
      <Rows title="Long entry (all must hold)" rows={p.long_entry ?? []} set={r => setP('long_entry', r)} readOnly={ro} />
      <Rows title="Long exit (any)" rows={p.long_exit ?? []} set={r => setP('long_exit', r)} readOnly={ro} />
      <Rows title="Short entry (all must hold)" rows={p.short_entry ?? []} set={r => setP('short_entry', r)} readOnly={ro} />
      <Rows title="Short exit (any)" rows={p.short_exit ?? []} set={r => setP('short_exit', r)} readOnly={ro} />
      <small className="sf-h">Fields are platform features (close, ema20, ema50, ema200, rsi14, adx14, macd_hist, bb_upper, bb_lower, donchian_high20, atr14 …) or custom indicators; a value is a number or another feature.
        Context fields (point-in-time): event_window, minutes_to_event, minutes_since_event, oc_pcr, oc_atm_iv, oc_iv_rank, oc_max_pain_gap_pct, oc_age_min.</small>
    </Section> : def.logic.algorithm === 'GRAPH' ? <Section title="Calculation graph"><p className="sf-note">Graph {p.graph_code} v{p.graph_version} runs this version. <button type="button" onClick={() => goto('Strategies', 'graphs')}>Open it in Calculation graphs</button></p></Section>
      : <ParamForm algorithm={def.logic.algorithm} params={p} set={n => setDef({ ...def, logic: { ...def.logic, parameters: n } })} ro={ro} pro={pro} timeframe={def.timeframes.base} />)}
    {view === 'GUIDED' && <div className="cfg-note"><p>{def.notes || 'Rules strategy'}</p><p>Timeframe {def.timeframes.base}; direction {String(def.logic.direction).toLowerCase()}; stop {def.plan.stop_atr ?? '–'} ATR; target {def.plan.target_r ?? '–'} R;
      sizing {def.sizing?.method ?? 'per run'}{def.sizing?.risk_pct ? ` ${def.sizing.risk_pct}%` : ''}.</p><p>Change the answers by creating a new strategy in Ideas, or edit the rules here in Rules.</p></div>}
    {view === 'GRAPH' && <div className="cfg-note">{def.logic.algorithm === 'GRAPH' ? <p>Graph {p.graph_code} v{p.graph_version}. <button onClick={() => goto('Strategies', 'graphs')}>Open in Calculation graphs</button></p> :
      def.logic.algorithm === 'RULES' ? <p>Rules convert to a calculation graph when they have entries only (a graph latch reverses on the opposite entry). {!ro && <button onClick={toGraph}>Convert to a graph draft</button>}</p> :
      <p>{def.logic.algorithm} runs as one block.</p>}</div>}
    {view === 'OPTIONS' && <><p className="cfg-note">Options structures: preview here; run on paper in Go live › Options on paper.</p><StrategyOptions /></>}
    {view === 'CODE' && <label>Definition (JSON) <textarea aria-label="Definition JSON" rows={22} value={code || JSON.stringify(def, null, 2)} disabled={ro}
      onChange={e => setCode(e.target.value)} style={{ width: '100%', fontFamily: 'monospace' }} /></label>}

    {view !== 'CODE' && view !== 'OPTIONS' && <div className="sf-grid">
      <Section title="Universe & timeframe" help="Where it may run and on which bars.">
        <Chips label="Runs only on" options={symbols} value={def.universe.applies_to ?? []} set={v => setL('universe', 'applies_to', v)} ro={ro}
          empty="Any instrument (universal)" help="Registered instruments. Leave empty for a universal strategy; the header shows the scope." />
        <F label="Timeframe" help="Bar period of the signals."><select aria-label="Timeframe" value={def.timeframes.base} disabled={ro} onChange={e => setL('timeframes', 'base', e.target.value)}>{TFS.map(t => <option key={t}>{t}</option>)}</select></F>
        <F label="Direction"><select aria-label="Direction" value={def.logic.direction} disabled={ro} onChange={e => setDef({ ...def, logic: { ...def.logic, direction: e.target.value } })}>
          <option value="BOTH">Long and short</option><option value="LONG_ONLY">Long only</option><option value="SHORT_ONLY">Short only</option></select></F>
        {pro && <div className="sf sf-wide" role="group" aria-label="Higher-timeframe confirmation"><span className="sf-l">Confirmation</span><span className="sf-c">
          {(def.timeframes.confirm ?? []).map((c: Row, i: number) => { const upd = (k: string, v: string) => setL('timeframes', 'confirm', def.timeframes.confirm.map((x: Row, j: number) => j === i ? { ...x, [k]: v } : x));
            return <div key={i} className="sf-rule">
              <select aria-label={`Confirmation ${i + 1} timeframe`} value={c.timeframe} disabled={ro} onChange={e => upd('timeframe', e.target.value)}>{TFS.map(t => <option key={t}>{t}</option>)}</select>
              <input aria-label={`Confirmation ${i + 1} field`} value={c.field} disabled={ro} onChange={e => upd('field', e.target.value)} />
              <select aria-label={`Confirmation ${i + 1} operator`} value={c.op} disabled={ro} onChange={e => upd('op', e.target.value)}>{OPS.slice(0, 4).map(o => <option key={o}>{o}</option>)}</select>
              <input aria-label={`Confirmation ${i + 1} value`} value={c.value} disabled={ro} onChange={e => upd('value', e.target.value)} />
              <select aria-label={`Confirmation ${i + 1} side`} value={c.side} disabled={ro} onChange={e => upd('side', e.target.value)}><option>BOTH</option><option>LONG</option><option>SHORT</option></select>
              {!ro && <button type="button" aria-label={`Remove confirmation ${i + 1}`} onClick={() => setL('timeframes', 'confirm', def.timeframes.confirm.filter((_: Row, j: number) => j !== i))}>×</button>}</div>; })}
          {!ro && <button type="button" onClick={() => setL('timeframes', 'confirm', [...(def.timeframes.confirm ?? []), { timeframe: 'D1', field: 'close', op: '>', value: 'ema50', side: 'LONG' }])}>Add higher-timeframe confirmation</button>}
        </span><small className="sf-h">Entries only when a higher timeframe agrees (point-in-time). Exits are never blocked.</small></div>}
        {pro && <>
          <F label="F&O contract" help="Trade a derivative of the signal's underlying (rolled before expiry).">
            <select aria-label="F&O contract rule" value={cr ? 'ON' : ''} disabled={ro} onChange={e => setL('universe', 'contract_rule', e.target.value ? { underlying: 'NIFTY', expiry: 'NEAREST_WEEKLY', instrument: 'FUTURE', strike: 'ATM', offset_steps: 0, roll_days_before_expiry: 1 } : null)}>
              <option value="">none (trade the instrument itself)</option><option value="ON">use a contract rule</option></select></F>
          {cr && <>
            <F label="Underlying"><input aria-label="Contract underlying" value={cr.underlying ?? ''} disabled={ro} onChange={e => setCR('underlying', e.target.value.toUpperCase())} /></F>
            <F label="Expiry"><select aria-label="Contract expiry" value={cr.expiry} disabled={ro} onChange={e => setCR('expiry', e.target.value)}>
              <option value="NEAREST_WEEKLY">nearest weekly</option><option value="NEAREST_MONTHLY">nearest monthly</option><option value="NEXT_MONTHLY">next monthly</option></select></F>
            <F label="Contract"><select aria-label="Contract instrument" value={cr.instrument} disabled={ro} onChange={e => setCR('instrument', e.target.value)}>
              <option value="FUTURE">future</option><option value="CE">call (CE)</option><option value="PE">put (PE)</option></select></F>
            {cr.instrument !== 'FUTURE' && <F label="Strike"><select aria-label="Contract strike" value={cr.strike} disabled={ro} onChange={e => setCR('strike', e.target.value)}>
              <option value="ATM">at the money</option><option value="OFFSET_STEPS">steps from ATM</option><option value="DELTA">by delta</option></select></F>}
            {cr.instrument !== 'FUTURE' && cr.strike === 'OFFSET_STEPS' && <F label="Steps" help="-50 … 50"><input aria-label="Contract offset steps" inputMode="numeric" value={cr.offset_steps ?? 0} disabled={ro} onChange={e => setCR('offset_steps', Number(e.target.value) || 0)} /></F>}
            {cr.instrument !== 'FUTURE' && cr.strike === 'DELTA' && <F label="Delta" help="0 < delta < 1"><input aria-label="Contract delta" inputMode="decimal" value={cr.delta ?? ''} disabled={ro} onChange={e => setCR('delta', e.target.value || null)} /></F>}
            <F label="Roll" unit="days before expiry"><input aria-label="Contract roll days" inputMode="numeric" value={cr.roll_days_before_expiry ?? 1} disabled={ro} onChange={e => setCR('roll_days_before_expiry', Number(e.target.value) || 0)} /></F>
          </>}</>}
      </Section>

      <Section title="Context" help="Market states it may enter in. Exits are never blocked.">
        <Checks label="Allowed regimes" options={REGIMES.map(r => [r, r.toLowerCase().replace('_', ' ')])} value={def.context.allowed_regimes ?? []} set={v => setL('context', 'allowed_regimes', v)} ro={ro} help="None ticked = any regime." />
        {pro && <Checks label="Blocked volatility" options={[['HIGH', 'high'], ['NORMAL', 'normal'], ['LOW', 'low']]} value={def.context.blocked_volatility ?? []} set={v => setL('context', 'blocked_volatility', v)} ro={ro} />}
        {pro && <F label="Live regime check" help="Checked again before sizing a live entry."><select aria-label="Live regime check" value={def.context.regime_check} disabled={ro} onChange={e => setL('context', 'regime_check', e.target.value)}>
          <option value="INHERIT">mode setting</option><option value="OFF">off</option><option value="WARN">warn</option><option value="REFUSE">refuse</option></select></F>}
      </Section>

      <Section title="Trade plan & sizing" help="Exits and size of each entry. Empty = not used.">
        <F label="Stop" unit="× ATR" help="Distance from entry; 2 is common."><input aria-label="Stop (ATR)" inputMode="decimal" placeholder="e.g. 2" value={def.plan.stop_atr ?? ''} disabled={ro} onChange={e => setL('plan', 'stop_atr', e.target.value || null)} /></F>
        <F label="Target" unit="× stop (R)" help="Take profit at this multiple of the stop."><input aria-label="Target (R)" inputMode="decimal" placeholder="e.g. 2" value={def.plan.target_r ?? ''} disabled={ro} onChange={e => setL('plan', 'target_r', e.target.value || null)} /></F>
        {pro && <>
          <F label="Trailing stop" unit="× ATR"><input aria-label="Trailing (ATR)" inputMode="decimal" placeholder="off" value={def.plan.trailing_atr ?? ''} disabled={ro} onChange={e => setL('plan', 'trailing_atr', e.target.value || null)} /></F>
          <F label="Time exit" unit="bars"><input aria-label="Time exit (bars)" inputMode="numeric" placeholder="off" value={def.plan.time_exit_bars ?? ''} disabled={ro} onChange={e => setL('plan', 'time_exit_bars', e.target.value ? Number(e.target.value) : null)} /></F>
          <F label="Re-entry wait" unit="bars"><input aria-label="Re-entry wait (bars)" inputMode="numeric" value={def.plan.re_entry_wait_bars ?? 0} disabled={ro} onChange={e => setL('plan', 're_entry_wait_bars', Number(e.target.value) || 0)} /></F></>}
        <F label="Sizing" help="Default for new runs; a run may override it."><select aria-label="Sizing" value={def.sizing?.method ?? ''} disabled={ro} onChange={e => setDef({ ...def, sizing: e.target.value ? { method: e.target.value, ...(e.target.value === 'FIXED_QTY' ? { quantity: '1' } : {}) } : {} })}>
          <option value="">set per run</option><option value="FIXED_QTY">fixed quantity</option><option value="RISK_PCT">risk % of equity</option><option value="FIXED_NOTIONAL">fixed value</option></select></F>
        {def.sizing?.method === 'FIXED_QTY' && <F label="Quantity" unit="lots"><input aria-label="Quantity" inputMode="decimal" value={def.sizing.quantity ?? ''} disabled={ro} onChange={e => setL('sizing', 'quantity', e.target.value)} /></F>}
        {def.sizing?.method === 'RISK_PCT' && <>
          <F label="Risk per trade" unit="% of equity" help="1 is common."><input aria-label="Risk %" inputMode="decimal" placeholder="e.g. 1" value={def.sizing.risk_pct ?? ''} disabled={ro} onChange={e => setL('sizing', 'risk_pct', e.target.value)} /></F>
          <F label="Stop for sizing" unit="× ATR"><input aria-label="Stop for sizing (ATR)" inputMode="decimal" placeholder="e.g. 2" value={def.sizing.atr_multiple ?? ''} disabled={ro} onChange={e => setL('sizing', 'atr_multiple', e.target.value)} /></F></>}
        {def.sizing?.method === 'FIXED_NOTIONAL' && <F label="Value per entry" unit="account ccy"><input aria-label="Notional" inputMode="decimal" value={def.sizing.notional ?? ''} disabled={ro} onChange={e => setL('sizing', 'notional', e.target.value)} /></F>}
      </Section>

      <Section title="Strategy limits" help="Created as strategy limits when a run starts; loosening an existing limit waits for a second person. Empty = none.">
        {RISK_KINDS.filter(([k], i) => pro || i < 3 || def.risk?.[k] != null).map(([k, label, unit, help]) =>
          <F key={k} label={label} unit={unit} help={help || undefined}><input aria-label={label} inputMode="decimal" placeholder="none" value={def.risk?.[k] ?? ''} disabled={ro} onChange={e => setRisk(k, e.target.value)} /></F>)}
        {otherRisk.length > 0 && <F label="Other limits" help="Edit under Advanced (JSON)."><span className="sf-ro">{otherRisk.map(k => `${k} ${JSON.stringify(def.risk[k])}`).join(' · ')}</span></F>}
      </Section>

      <Section title="Execution" help="Applied when a run starts.">
        <F label="Handoff"><select aria-label="Handoff" value={def.execution?.handoff ?? ''} disabled={ro} onChange={e => setX('handoff', e.target.value || undefined)}>
          <option value="">desk default</option><option value="AUTO">automatic</option><option value="APPROVE">each order approved</option><option value="SIGNAL_ONLY">signals only (never ordered)</option></select></F>
        <F label="Order type"><select aria-label="Order type" value={def.execution?.order_type ?? ''} disabled={ro} onChange={e => setX('order_type', e.target.value || undefined)}>
          <option value="">desk default</option><option>MARKET</option><option>LIMIT</option></select></F>
        {def.execution?.order_type === 'LIMIT' && <F label="Limit offset" unit="ticks"><input aria-label="Limit offset (ticks)" inputMode="numeric" value={def.execution?.limit_offset_ticks ?? ''} disabled={ro} onChange={e => setX('limit_offset_ticks', e.target.value ? Number(e.target.value) : undefined)} /></F>}
        <F label="Time in force"><select aria-label="Time in force" value={def.execution?.time_in_force ?? ''} disabled={ro} onChange={e => setX('time_in_force', e.target.value || undefined)}>
          <option value="">desk default</option><option>DAY</option><option>GTC</option><option>IOC</option></select></F>
      </Section>

      <Section title="Test settings" help="Saved with the strategy; Test and Prove use them." className="sf-sec-wide">
        <F label="Data" help="Collected account and instrument the backtest reads." wide><select aria-label="Test data source" value={srcValue} disabled={ro}
          onChange={e => { const [a, s] = splitSource(e.target.value); setDef({ ...def, test_settings: { ...ts, account_id: a || null, broker_symbol: s || null } }); }}>
          <option value="">choose collected data…</option>{srcOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></F>
        <F label="Window" unit="days" help={ts.range_from || ts.range_to ? 'A fixed window is set below (Pro); it wins over days.' : 'The last N days.'}>
          <input aria-label="Days" inputMode="numeric" value={ts.days ?? 365} disabled={ro} onChange={e => setL('test_settings', 'days', Number(e.target.value) || 1)} /></F>
        {pro && <><F label="Fixed window from" help="Optional: test a fixed period and keep later data for a final check.">
            <input aria-label="Window from" type="date" value={String(ts.range_from ?? '').slice(0, 10)} disabled={ro} onChange={e => setL('test_settings', 'range_from', e.target.value ? `${e.target.value}T00:00:00Z` : null)} /></F>
          <F label="Fixed window to"><input aria-label="Window to" type="date" value={String(ts.range_to ?? '').slice(0, 10)} disabled={ro} onChange={e => setL('test_settings', 'range_to', e.target.value ? `${e.target.value}T00:00:00Z` : null)} /></F>
          <F label="Quantity" unit="lots"><input aria-label="Test quantity" inputMode="decimal" value={ts.quantity ?? '1'} disabled={ro} onChange={e => setL('test_settings', 'quantity', e.target.value)} /></F>
          <F label="Starting capital" unit="account ccy"><input aria-label="Starting capital" inputMode="decimal" value={ts.starting_capital ?? '100000'} disabled={ro} onChange={e => setL('test_settings', 'starting_capital', e.target.value)} /></F></>}
        <F label="Spread" unit="ticks"><input aria-label="Spread (ticks)" inputMode="numeric" value={ts.spread_ticks ?? 0} disabled={ro} onChange={e => setL('test_settings', 'spread_ticks', Number(e.target.value) || 0)} /></F>
        <F label="Commission" unit="per lot"><input aria-label="Commission / lot" inputMode="decimal" value={ts.commission_per_lot ?? '0'} disabled={ro} onChange={e => setL('test_settings', 'commission_per_lot', e.target.value)} /></F>
        <F label="Slippage" unit="bps"><input aria-label="Slippage (bps)" inputMode="decimal" value={ts.slippage_bps ?? '0'} disabled={ro} onChange={e => setL('test_settings', 'slippage_bps', e.target.value)} /></F>
        {Number(ts.spread_ticks ?? 0) === 0 && Number(ts.commission_per_lot ?? 0) === 0 && Number(ts.slippage_bps ?? 0) === 0 &&
          <p className="sf-warn" role="note">No costs set: results will look better than real trading.</p>}
        {pro && <>
          <F label="Cost model"><select aria-label="Cost model" value={ts.cost_model ?? 'FLAT'} disabled={ro} onChange={e => setL('test_settings', 'cost_model', e.target.value)}><option value="FLAT">flat (fields above)</option><option value="SCHEDULE">account fee schedule</option></select></F>
          <F label="Fill model"><select aria-label="Fill model" value={ts.fill_model ?? 'NEXT_OPEN'} disabled={ro} onChange={e => setL('test_settings', 'fill_model', e.target.value)}><option value="NEXT_OPEN">next bar open</option><option value="RECORDED_SPREAD">recorded bid/ask</option></select></F>
          <F label="Latency" unit="bars"><input aria-label="Latency (bars)" inputMode="numeric" value={ts.latency_bars ?? 0} disabled={ro} onChange={e => setL('test_settings', 'latency_bars', Number(e.target.value) || 0)} /></F>
          <Chips label="Other markets" options={sameAccount} value={ts.other_markets ?? []} set={v => setL('test_settings', 'other_markets', v)} ro={ro} empty="none" help="Same account; used by Prove › other markets." />
          <Checks label="Other timeframes" options={TFS.map(t => [t, t])} value={ts.other_timeframes ?? []} set={v => setL('test_settings', 'other_timeframes', v)} ro={ro} />
        </>}
      </Section>
    </div>}

    {pro && view !== 'CODE' && view !== 'OPTIONS' && <details className="sf-adv"><summary>Advanced (JSON)</summary>
      <F label="Parameters" wide><textarea aria-label="Parameters JSON" rows={4} disabled={ro} key={`p-${vid}-${d?.hash}`} defaultValue={JSON.stringify(def.logic.parameters ?? {}, null, 1)}
        onBlur={e => { try { setDef({ ...def, logic: { ...def.logic, parameters: JSON.parse(e.target.value || '{}') } }); } catch { setErr('Parameters JSON does not parse.'); } }} /></F>
      <F label="Strategy limits" wide><textarea aria-label="Risk JSON" rows={3} disabled={ro} key={`r-${vid}-${d?.hash}`} defaultValue={JSON.stringify(def.risk ?? {})}
        onBlur={e => { try { setDef({ ...def, risk: JSON.parse(e.target.value || '{}') }); } catch { setErr('Strategy limits JSON does not parse.'); } }} /></F>
      <F label="Execution" wide><textarea aria-label="Execution JSON" rows={3} disabled={ro} key={`x-${vid}-${d?.hash}`} defaultValue={JSON.stringify(def.execution ?? {})}
        onBlur={e => { try { setDef({ ...def, execution: JSON.parse(e.target.value || '{}') }); } catch { setErr('Execution JSON does not parse.'); } }} /></F>
    </details>}

    {check && <p className={check.valid ? 'cfg-ok' : 'cfg-error'}>{check.valid ? `Valid: runs as ${check.algorithm}; views ${check.views.join(', ').toLowerCase()}.` : check.problems.join('; ')}</p>}
    {!ro && <div className="sf-actions" role="toolbar" aria-label="Build actions"><button onClick={validate}>Check</button>
      <input aria-label="Revision note" value={note} onChange={e => setNote(e.target.value)} placeholder="What changed (optional)" />
      <button className="primary" onClick={save}>Save revision</button><button onClick={() => go('flow-test')}>Next: test</button></div>}
    {archived && <p className="cfg-note">This strategy is archived: read-only until it is restored (header › ⋯).</p>}
    <small className="cfg-note">{(ov?.algorithms ?? []).length} algorithms available (rules, graphs, signal blends, ensembles of approved versions and the built-ins).</small>
  </div>;
}
