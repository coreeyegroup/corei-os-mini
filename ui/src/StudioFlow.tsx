/* Strategy Studio — one strategy from idea to run (1.31.0, DEC-180). A fixed header (strategy and version, stage, gates
 * G0–G6, logic fingerprint, Simple / Pro, next step) over seven stages: Ideas, Build, Test, Prove, Go live, Watch, Review.
 * Why: a strategy was built on one page, saved as another record, approved on a third and run from a fourth. Every step now
 * happens here on the version's one definition, through the same rules as before (DRAFT-only edits, approval by a Risk
 * approver, activation behind the gates). The older workflow builder and signal scanner stay under "All tools".
 * 1.32.0 (DEC-181): one navigation — the side bar lists the stages, this header has one stepper (✓ where a stage has its
 * evidence), and each stage has the same kind of sub-tabs (Prove: Funnel | Robustness | Regime | Capacity | Research log |
 * Jobs; Go live: Gates | Case & compliance | Runs | Start a run | Options; Watch: Health | Why | Challenger). The Strategies
 * screens that duplicated these were removed and their addresses open the matching stage and sub-tab here.
 * Purpose: thin views over /api/studio/... and /api/strategy-intel/...; every action asks for a reason where the backend does.
 * Must never: decide anything itself, hide a failing check, edit an approved version, or act without the backend's checks. */
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { api } from './Configuration';
import { goto, setUrlParam, urlParam } from './nav';
import { ago, Kpis, Msg, num, pill, useData, when, type Ctx, type Row } from './StageShell';
import { StrategyCase, StrategyChallengers, StrategyLive, StrategyOptions, StrategyResearch, StrategyResearchLog, StrategyWhy } from './StrategyIntel';

export const FLOW = [
  { id: 'flow-start', label: 'Ideas', hint: 'New strategy from answers, words or a copy; the idea and how it could fail' },
  { id: 'flow-build', label: 'Build', hint: 'One definition: universe, timeframes, context, logic, plan, sizing, risk, execution, test settings' },
  { id: 'flow-test', label: 'Test', hint: 'Preview every condition on closed bars, backtest with the saved test settings' },
  { id: 'flow-prove', label: 'Prove', hint: 'Robustness funnel, regime, capacity, other markets, walk-forward' },
  { id: 'flow-live', label: 'Go live', hint: 'Gates and approvals, paper / pilot / live runs, decision pipeline, overrides, options on paper' },
  { id: 'flow-watch', label: 'Watch', hint: 'Health and decay, why it traded, challenger' },
  { id: 'flow-review', label: 'Review', hint: 'Revisions, versions, research jobs, case history, desks as groups of runs' },
] as const;
export type FlowId = typeof FLOW[number]['id'];
const STAGE_CLS: Record<string, string> = { IDEA: 'off', DRAFT: 'off', RESEARCH: 'demo', VALIDATED: 'demo', PAPER: 'ok', PILOT: 'warn', LIVE: 'live', PAUSED: 'warn', RETIRED: 'off' };
const OPS = ['>', '<', '>=', '<=', 'CROSSES_ABOVE', 'CROSSES_BELOW'];
const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const REGIMES = ['TREND_UP', 'TREND_DOWN', 'RANGE', 'TRANSITION'];
const VERDICT: Record<string, string> = { PASS: 'ok', FAIL: 'live', WARN: 'warn', INFO: 'off' };
const ask = (q: string) => { const r = window.prompt(q); return r && r.trim().length >= 5 ? r.trim() : null; };
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

function useSession(): Ctx | null {
  const [user, setUser] = useState<Row | null>(null);
  useEffect(() => { void api('operator/session').then(s => setUser(s?.username ? s : null)).catch(() => setUser(null)); }, []);
  if (!user) return null;
  const roles: string[] = user.roles ?? [];
  return { user, canOps: roles.includes('TRADING_OPS') || roles.includes('ADMIN'), canRisk: roles.includes('RISK_APPROVER') || roles.includes('ADMIN'),
    open: (s: string) => goto('Strategies', s) };
}

function useView(): [boolean, (v: boolean) => void] {
  const [pro, set] = useState(() => { try { return localStorage.getItem('studio-pro') === '1'; } catch { return false; } });
  return [pro, (v: boolean) => { set(v); try { localStorage.setItem('studio-pro', v ? '1' : '0'); } catch { /* per-viewer convenience */ } }];
}

/* ---------- the shell: header + stage ---------- */

export function StudioFlow({ stage, go }: { stage: FlowId; go: (s: string) => void }) {
  const ctx = useSession();
  const [pro, setPro] = useView();
  const [vid, setVid] = useState(() => urlParam('studio_version'));
  const [wantCode, setWantCode] = useState(() => urlParam('studio_strategy'));
  const [ov, ovError, reloadOv] = useData<Row>('studio/overview', 60_000);
  useEffect(() => {   // openStudio(...) from anywhere: the book, the registry, the library, a redirected old address
    const on = (e: Event) => { const x = (e as CustomEvent).detail as { version: string; strategy: string };
      if (x.version) setVid(x.version); else if (x.strategy) { setVid(''); setWantCode(x.strategy); } };
    window.addEventListener('corei-studio-open', on); return () => window.removeEventListener('corei-studio-open', on);
  }, []);
  const [d, dError, reload] = useData<Row>(vid ? `studio/versions/${vid}` : null, 20_000, [vid]);
  const pick = (v: string) => { setVid(v); setUrlParam('studio_version', v || null); };
  const strategies: Row[] = ov?.strategies ?? [];
  const latestOf = async (strategyId: string) => {
    const vs = await api(`config/strategies/${strategyId}/versions`);
    const v = (vs.items ?? [])[0];
    if (v) pick(v.id);
  };
  useEffect(() => {   // a link by strategy code opens its latest version
    if (!wantCode || !ov) return;
    const s = strategies.find(x => x.code === wantCode);
    setWantCode(''); setUrlParam('studio_strategy', null);
    if (s) void latestOf(s.strategy_id);
  }, [wantCode, ov]);
  const refresh = () => { reload(); reloadOv(); };
  const shared = { d, vid, pick, refresh, ctx, pro, go, ov };
  const runs: Row[] = d?.runs ?? [];
  const done: Record<string, boolean> = d ? { 'flow-start': true, 'flow-build': (d.views ?? []).length > 0, 'flow-test': !!d.tested,
    'flow-prove': Number(d.trials?.jobs ?? 0) > 0, 'flow-live': runs.length > 0, 'flow-watch': runs.some(r => r.status === 'ACTIVE'), 'flow-review': false } : {};
  return <section className="sflow" aria-label="Strategy Studio">
    <nav className="sflow-bar sflow-steps" aria-label="Strategy flow">
      {FLOW.map(({ id, label, hint }, i) => <button key={id} type="button" title={hint} aria-current={stage === id ? 'page' : undefined}
        className={done[id] ? 'done' : ''} onClick={() => go(id)}><span className="sflow-n">{done[id] ? '✓' : i + 1}</span> {label}</button>)}
      <select className="sflow-tools" aria-label="All tools" value="" onChange={e => e.target.value && go(e.target.value)}>
        <option value="">All tools…</option><option value="templates">Workflow builder</option><option value="scan">Signal scanner</option></select>
    </nav>
    <header className="sflow-head">
      <label>Strategy <select aria-label="Studio strategy" value={d?.version?.strategy_id ?? ''} onChange={e => void latestOf(e.target.value)}>
        <option value="">— choose or create in Ideas —</option>
        {strategies.map(s => <option key={s.strategy_id} value={s.strategy_id}>{s.code} · {String(s.stage).toLowerCase()}</option>)}</select></label>
      {d && <label>Version <select aria-label="Studio version" value={vid} onChange={e => pick(e.target.value)}>
        {(d.versions ?? []).map((v: Row) => <option key={v.id} value={v.id}>v{v.number} · {String(v.state).toLowerCase()} · {v.algorithm}</option>)}</select></label>}
      {d?.case && pill(d.case.stage, STAGE_CLS[d.case.stage] ?? '')}
      {d && <span className="sflow-gates" title="Latest gate results (Go live › Gates)">{['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6'].map(g =>
        <span key={g} className={`cfg-pill ${d.gates?.[g] === true ? 'ok' : d.gates?.[g] === false ? 'live' : 'off'}`}>{g}</span>)}</span>}
      {d && <small title="Logic fingerprint: the same on every test, gate and run of this logic">#{String(d.hash).slice(0, 10)}</small>}
      {d?.tested && <small className={d.tested.same_logic ? 'up' : 'down'}>{d.tested.same_logic ? 'tested logic = current' : 'changed since the last backtest'}</small>}
      <label className="sflow-pro"><input type="checkbox" checked={pro} onChange={e => setPro(e.target.checked)} /> Pro view</label>
    </header>
    <Msg error={ovError || dError} />
    {d?.next_action && <p className="cfg-note"><b>Next step:</b> {d.next_action}</p>}
    {stage === 'flow-start' && <Ideas {...shared} />}
    {stage === 'flow-build' && (d ? <Build {...shared} /> : <Choose go={go} />)}
    {stage === 'flow-test' && (d ? <Test {...shared} /> : <Choose go={go} />)}
    {stage === 'flow-prove' && (d ? <Prove {...shared} /> : <Choose go={go} />)}
    {stage === 'flow-live' && (d ? <GoLive {...shared} /> : <Choose go={go} />)}
    {stage === 'flow-watch' && (ctx ? <Watch ctx={ctx} pro={pro} /> : <p>Checking sign-in…</p>)}
    {stage === 'flow-review' && (d ? <Review {...shared} /> : <Choose go={go} />)}
  </section>;
}

type Shared = { d: Row | null; vid: string; pick: (v: string) => void; refresh: () => void; ctx: Ctx | null; pro: boolean; go: (s: string) => void; ov: Row | null };

function Choose({ go }: { go: (s: string) => void }) {
  return <p className="cfg-note">Choose a strategy in the header, or <button onClick={() => go('flow-start')}>start a new one in Ideas</button>.</p>;
}

/* One kind of sub-tab in every stage; the chosen tab is kept in the address (studio_tab) so a link opens it. */
function useSubTab<T extends string>(tabs: readonly (readonly [T, string])[], initial: T): [T, ReactNode] {
  const ids = tabs.map(([id]) => id);
  const [tab, setTab] = useState<T>(() => { const u = urlParam('studio_tab') as T; return ids.includes(u) ? u : initial; });
  useEffect(() => {
    const on = (e: Event) => { const t = ((e as CustomEvent).detail?.tab ?? '') as T; if (ids.includes(t)) setTab(t); };
    window.addEventListener('corei-studio-open', on); return () => window.removeEventListener('corei-studio-open', on);
  }, [ids.join()]);
  const choose = (t: T) => { setTab(t); setUrlParam('studio_tab', t === initial ? null : t); };
  return [tab, <div className="intel-bar sflow-tabs" role="tablist" key="tabs">{tabs.map(([id, label]) =>
    <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => choose(id)}>{label}</button>)}</div>];
}

function useAct(refresh: () => void): [string, string, (fn: () => Promise<unknown>, ok: string) => Promise<void>] {
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const act = async (fn: () => Promise<unknown>, ok: string) => { setErr(''); setMsg(''); try { await fn(); setMsg(ok); refresh(); } catch (x) { setErr((x as Error).message); } };
  return [err, msg, act];
}

/* ---------- Ideas ---------- */

function Ideas({ pick, refresh, ctx, go, ov, pro }: Shared) {
  const [src, setSrc] = useState<'GUIDED' | 'DESCRIBE' | 'COPY'>('GUIDED');
  const [f, setF] = useState<Row>({ code: '', name: '', idea: 'TREND_FOLLOW', symbols: '', timeframe: 'H1', direction: 'BOTH', stop_atr: '2', target_r: '2', risk_pct: '',
    quantity: '1', confirm_timeframe: '', text: '', copy: '', hypothesis: '', expected_regime: '', failure_condition: '' });
  const [reading, setReading] = useState<Row | null>(null);
  const [err, msg, act] = useAct(refresh);
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const read = () => void act(async () => setReading(await api('studio/describe', 'POST', { text: f.text })), '');
  const create = (e: FormEvent) => { e.preventDefault();
    const body: Row = { code: f.code.toUpperCase(), name: f.name || f.code, source: src, hypothesis: f.hypothesis, expected_regime: f.expected_regime, failure_condition: f.failure_condition };
    if (src === 'GUIDED') body.guided = { idea: f.idea, symbols: f.symbols.split(',').map((s: string) => s.trim()).filter(Boolean), timeframe: f.timeframe, direction: f.direction,
      stop_atr: f.stop_atr || null, target_r: f.target_r || null, risk_pct: f.risk_pct || null, quantity: f.quantity || '1', confirm_timeframe: f.confirm_timeframe };
    if (src === 'DESCRIBE') body.text = f.text;
    if (src === 'COPY') body.copy_version_id = f.copy;
    void act(async () => { const out = await api('studio/strategies', 'POST', body); pick(out.version_id); go('flow-build'); }, 'Created: version 1 is a draft.');
  };
  const list: Row[] = ov?.strategies ?? [];
  return <div className="sflow-body"><Msg error={err} notice={msg} />
    <div className="sflow-cols">
      <form className="cfg-form" onSubmit={create} aria-label="New strategy"><h4>New strategy</h4>
        <div className="intel-bar" role="radiogroup" aria-label="Start from">
          {(['GUIDED', 'DESCRIBE', 'COPY'] as const).map(s => <label key={s}><input type="radio" checked={src === s} onChange={() => setSrc(s)} />
            {s === 'GUIDED' ? ' A few answers' : s === 'DESCRIBE' ? ' Describe it in words' : ' Copy a version'}</label>)}</div>
        <label>Code <input value={f.code} onChange={set('code')} required pattern="[A-Za-z][A-Za-z0-9_]{1,31}" /></label>
        <label>Name <input value={f.name} onChange={set('name')} /></label>
        {src === 'GUIDED' && <>
          <label>Entry idea <select value={f.idea} onChange={set('idea')}>{(ov?.ideas ?? []).map((i: Row) => <option key={i.code} value={i.code}>{i.description}</option>)}</select></label>
          <label>Instruments (comma; empty = any) <input value={f.symbols} onChange={set('symbols')} /></label>
          <label>Timeframe <select value={f.timeframe} onChange={set('timeframe')}>{TFS.map(t => <option key={t}>{t}</option>)}</select></label>
          <label>Direction <select value={f.direction} onChange={set('direction')}><option>BOTH</option><option>LONG_ONLY</option><option>SHORT_ONLY</option></select></label>
          <label>Stop (ATR) <input value={f.stop_atr} onChange={set('stop_atr')} /></label><label>Target (R) <input value={f.target_r} onChange={set('target_r')} /></label>
          <label>Risk per trade % (empty = fixed quantity) <input value={f.risk_pct} onChange={set('risk_pct')} /></label>
          {!f.risk_pct && <label>Quantity <input value={f.quantity} onChange={set('quantity')} /></label>}
          <label>Trade with the higher-timeframe trend <select value={f.confirm_timeframe} onChange={set('confirm_timeframe')}><option value="">off</option>{TFS.slice(2).map(t => <option key={t}>{t}</option>)}</select></label>
        </>}
        {src === 'DESCRIBE' && <>
          <label>Your idea <textarea rows={3} value={f.text} onChange={set('text')} placeholder="Buy NIFTY on 15 min when ema 20 crosses above ema 50 with the daily trend, stop 1.5 atr, target 2r, risk 1%" /></label>
          <button type="button" onClick={read} disabled={f.text.trim().length < 10}>Read it</button>
          {reading && <div className="cfg-note"><p><b>{reading.source === 'AI' ? `AI draft (${reading.ai_model})` : 'Rule reader'}:</b> {reading.reading}</p>
            {reading.ai && <p><small>{reading.ai}</small></p>}<p>Understood: {(reading.understood ?? []).join('; ') || '—'}</p>
            <p>Assumed: {(reading.assumed ?? []).join('; ') || '—'}</p><small>{reading.note}</small></div>}
        </>}
        {src === 'COPY' && <label>Version to copy (id) <input value={f.copy} onChange={set('copy')} /></label>}
        <h4>The idea (gate G0)</h4>
        <label>Why it should make money <textarea rows={2} value={f.hypothesis} onChange={set('hypothesis')} /></label>
        <label>When it should work <input value={f.expected_regime} onChange={set('expected_regime')} /></label>
        <label>What would prove it wrong <input value={f.failure_condition} onChange={set('failure_condition')} /></label>
        {(ctx?.canOps || ctx?.canRisk) && <button className="primary" disabled={!f.code}>Create the strategy</button>}
      </form>
      <div><h4>Strategies</h4>
        <table className="cfg-table compact"><thead><tr><th>Strategy</th><th>Stage</th>{pro && <th>Health</th>}<th>Next step</th><th></th></tr></thead>
          <tbody>{list.map(s => <tr key={s.strategy_id}><td><b>{s.code}</b> <small>{s.name}</small></td><td>{pill(s.stage, STAGE_CLS[s.stage] ?? '')}</td>
            {pro && <td>{s.health ?? '–'}</td>}<td><small>{s.next_action}</small></td>
            <td><button onClick={() => void api(`config/strategies/${s.strategy_id}/versions`).then(v => { if (v.items?.[0]) { pick(v.items[0].id); go('flow-build'); } })}>Open</button></td></tr>)}</tbody></table>
        <p className="cfg-note">Find ideas: <button onClick={() => goto('Strategy Studio', 'scan')}>Signal scanner</button> <button onClick={() => goto('Strategies', 'library')}>Strategy library</button>{' '}
          <button onClick={() => goto('Signals', 'research')}>Signal research</button></p>
      </div>
    </div>
  </div>;
}

/* ---------- Build: one definition, several views ---------- */

function Rows({ title, rows, set, readOnly }: { title: string; rows: Row[]; set: (r: Row[]) => void; readOnly: boolean }) {
  return <fieldset className="sflow-rows"><legend>{title}</legend>
    {rows.map((r, i) => <div key={i} className="intel-bar">
      <input aria-label={`${title} field`} value={r.field} disabled={readOnly} onChange={e => set(rows.map((x, j) => j === i ? { ...x, field: e.target.value } : x))} style={{ width: 120 }} />
      <select aria-label={`${title} operator`} value={r.op} disabled={readOnly} onChange={e => set(rows.map((x, j) => j === i ? { ...x, op: e.target.value } : x))}>{OPS.map(o => <option key={o}>{o}</option>)}</select>
      <input aria-label={`${title} value`} value={r.value} disabled={readOnly} onChange={e => set(rows.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} style={{ width: 120 }} />
      {!readOnly && <button type="button" onClick={() => set(rows.filter((_, j) => j !== i))}>Remove</button>}</div>)}
    {!readOnly && <button type="button" onClick={() => set([...rows, { field: 'close', op: '>', value: 'ema50' }])}>Add condition</button>}
  </fieldset>;
}

function Build({ d, vid, refresh, ctx, pro, go, ov }: Shared) {
  const [def, setDef] = useState<Row>(() => clone(d!.definition));
  const [view, setView] = useState<'RULES' | 'GUIDED' | 'GRAPH' | 'CODE' | 'OPTIONS'>('RULES');   // 1.32.0: the forms open first for every algorithm
  const [code, setCode] = useState(''), [note, setNote] = useState(''), [check, setCheck] = useState<Row | null>(null);
  const [err, msg, act] = useAct(refresh);
  useEffect(() => { setDef(clone(d!.definition)); setCode(''); }, [vid, d?.hash]);
  const ro = !d!.editable || !(ctx?.canOps || ctx?.canRisk);
  const p: Row = def.logic.parameters ?? {};
  const setP = (k: string, v: unknown) => setDef({ ...def, logic: { ...def.logic, parameters: { ...p, [k]: v } } });
  const setL = (layer: string, k: string, v: unknown) => setDef({ ...def, [layer]: { ...def[layer], [k]: v } });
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
  const setX = (k: string, v: unknown) => setDef({ ...def, execution: { ...(def.execution ?? {}), [k]: v } });
  return <div className="sflow-body"><Msg error={err} notice={msg} />
    {!d!.editable && <p className="cfg-note">This version is {String(d!.version.state).toLowerCase()}: approved versions are frozen. {(ctx?.canOps || ctx?.canRisk) && <button onClick={next}>Make the next version</button>}</p>}
    <div className="intel-bar" role="tablist" aria-label="Definition views">{tabs.filter(([t]) => pro || t !== 'GRAPH' || views.includes('GRAPH')).map(([t, l]) =>
      <button key={t} role="tab" aria-selected={view === t} onClick={() => setView(t)}>{l}{views.includes(t) ? '' : ' ·'}</button>)}</div>
    {view === 'RULES' && (def.logic.algorithm === 'RULES' ? <>
      <Rows title="Long entry (all must hold)" rows={p.long_entry ?? []} set={r => setP('long_entry', r)} readOnly={ro} />
      <Rows title="Long exit (any)" rows={p.long_exit ?? []} set={r => setP('long_exit', r)} readOnly={ro} />
      <Rows title="Short entry (all must hold)" rows={p.short_entry ?? []} set={r => setP('short_entry', r)} readOnly={ro} />
      <Rows title="Short exit (any)" rows={p.short_exit ?? []} set={r => setP('short_exit', r)} readOnly={ro} />
      <small className="cfg-note">Fields are platform features (close, ema20, ema50, ema200, rsi14, adx14, macd_hist, bb_upper, bb_lower, donchian_high20, atr14 …) or custom indicators; a value is a number or another feature.
        Context fields (point-in-time, from the event calendar and option-chain snapshots): event_window (1 inside a high-impact event window), minutes_to_event, minutes_since_event,
        oc_pcr, oc_atm_iv, oc_iv_rank, oc_max_pain_gap_pct, oc_age_min.</small>
    </> : <ParamEditor algorithm={def.logic.algorithm} params={p} set={next => setDef({ ...def, logic: { ...def.logic, parameters: next } })} readOnly={ro}
      graph={def.logic.algorithm === 'GRAPH' ? () => goto('Strategies', 'graphs') : undefined} />)}
    {view === 'GUIDED' && <div className="cfg-note"><p>{def.notes || 'Rules strategy'}</p><p>Timeframe {def.timeframes.base}; direction {String(def.logic.direction).toLowerCase()}; stop {def.plan.stop_atr ?? '–'} ATR; target {def.plan.target_r ?? '–'} R;
      sizing {def.sizing?.method ?? 'per run'}{def.sizing?.risk_pct ? ` ${def.sizing.risk_pct}%` : ''}.</p><p>Change the answers by creating a new strategy in Ideas, or edit the rules here in Rules.</p></div>}
    {view === 'GRAPH' && <div className="cfg-note">{def.logic.algorithm === 'GRAPH' ? <p>Graph {p.graph_code} v{p.graph_version}. <button onClick={() => goto('Strategies', 'graphs')}>Open in Calculation graphs</button></p> :
      def.logic.algorithm === 'RULES' ? <p>Rules convert to a calculation graph when they have entries only (a graph latch reverses on the opposite entry). {!ro && <button onClick={toGraph}>Convert to a graph draft</button>}</p> :
      <p>{def.logic.algorithm} runs as one block.</p>}</div>}
    {view === 'OPTIONS' && <><p className="cfg-note">Options structures: preview here; run on paper in Go live › Options on paper.</p><StrategyOptions /></>}
    {view === 'CODE' && <label>Definition (JSON) <textarea aria-label="Definition JSON" rows={22} value={code || JSON.stringify(def, null, 2)} disabled={ro}
      onChange={e => setCode(e.target.value)} style={{ width: '100%', fontFamily: 'monospace' }} /></label>}
    {view !== 'CODE' && view !== 'OPTIONS' && <div className="sflow-cols">
      <fieldset><legend>Universe & timeframes</legend>
        <label>Instruments (comma; empty = any) <input value={(def.universe.applies_to ?? []).join(', ')} disabled={ro}
          onChange={e => setL('universe', 'applies_to', e.target.value.split(',').map(s => s.trim()).filter(Boolean))} /></label>
        <label>Timeframe <select value={def.timeframes.base} disabled={ro} onChange={e => setL('timeframes', 'base', e.target.value)}>{TFS.map(t => <option key={t}>{t}</option>)}</select></label>
        <label>Direction <select value={def.logic.direction} disabled={ro} onChange={e => setDef({ ...def, logic: { ...def.logic, direction: e.target.value } })}>
          <option>BOTH</option><option>LONG_ONLY</option><option>SHORT_ONLY</option></select></label>
        {pro && <>{(def.timeframes.confirm ?? []).map((c: Row, i: number) => <div key={i} className="intel-bar"><small>Confirm</small>
          <select value={c.timeframe} disabled={ro} onChange={e => setL('timeframes', 'confirm', def.timeframes.confirm.map((x: Row, j: number) => j === i ? { ...x, timeframe: e.target.value } : x))}>{TFS.map(t => <option key={t}>{t}</option>)}</select>
          <input value={c.field} disabled={ro} style={{ width: 80 }} onChange={e => setL('timeframes', 'confirm', def.timeframes.confirm.map((x: Row, j: number) => j === i ? { ...x, field: e.target.value } : x))} />
          <select value={c.op} disabled={ro} onChange={e => setL('timeframes', 'confirm', def.timeframes.confirm.map((x: Row, j: number) => j === i ? { ...x, op: e.target.value } : x))}>{OPS.slice(0, 4).map(o => <option key={o}>{o}</option>)}</select>
          <input value={c.value} disabled={ro} style={{ width: 80 }} onChange={e => setL('timeframes', 'confirm', def.timeframes.confirm.map((x: Row, j: number) => j === i ? { ...x, value: e.target.value } : x))} />
          <select value={c.side} disabled={ro} onChange={e => setL('timeframes', 'confirm', def.timeframes.confirm.map((x: Row, j: number) => j === i ? { ...x, side: e.target.value } : x))}><option>BOTH</option><option>LONG</option><option>SHORT</option></select>
          {!ro && <button type="button" onClick={() => setL('timeframes', 'confirm', def.timeframes.confirm.filter((_: Row, j: number) => j !== i))}>Remove</button>}</div>)}
          {!ro && <button type="button" onClick={() => setL('timeframes', 'confirm', [...(def.timeframes.confirm ?? []), { timeframe: 'D1', field: 'close', op: '>', value: 'ema50', side: 'LONG' }])}>Add higher-timeframe confirmation</button>}</>}
      </fieldset>
      <fieldset><legend>Context</legend>
        <div>Allowed regimes: {REGIMES.map(r => <label key={r}><input type="checkbox" disabled={ro} checked={(def.context.allowed_regimes ?? []).includes(r)}
          onChange={e => setL('context', 'allowed_regimes', e.target.checked ? [...(def.context.allowed_regimes ?? []), r] : def.context.allowed_regimes.filter((x: string) => x !== r))} /> {r.toLowerCase().replace('_', ' ')}</label>)}</div>
        {pro && <div>Blocked volatility: {['HIGH', 'NORMAL', 'LOW'].map(r => <label key={r}><input type="checkbox" disabled={ro} checked={(def.context.blocked_volatility ?? []).includes(r)}
          onChange={e => setL('context', 'blocked_volatility', e.target.checked ? [...(def.context.blocked_volatility ?? []), r] : def.context.blocked_volatility.filter((x: string) => x !== r))} /> {r.toLowerCase()}</label>)}</div>}
        {pro && <label>Live regime check <select value={def.context.regime_check} disabled={ro} onChange={e => setL('context', 'regime_check', e.target.value)}>
          <option value="INHERIT">mode setting</option><option>OFF</option><option>WARN</option><option>REFUSE</option></select></label>}
      </fieldset>
      <fieldset><legend>Trade plan & sizing</legend>
        <label>Stop (ATR) <input value={def.plan.stop_atr ?? ''} disabled={ro} onChange={e => setL('plan', 'stop_atr', e.target.value || null)} /></label>
        <label>Target (R) <input value={def.plan.target_r ?? ''} disabled={ro} onChange={e => setL('plan', 'target_r', e.target.value || null)} /></label>
        {pro && <><label>Trailing (ATR) <input value={def.plan.trailing_atr ?? ''} disabled={ro} onChange={e => setL('plan', 'trailing_atr', e.target.value || null)} /></label>
          <label>Time exit (bars) <input value={def.plan.time_exit_bars ?? ''} disabled={ro} onChange={e => setL('plan', 'time_exit_bars', e.target.value ? Number(e.target.value) : null)} /></label></>}
        <label>Sizing <select value={def.sizing?.method ?? ''} disabled={ro} onChange={e => setDef({ ...def, sizing: e.target.value ? { method: e.target.value, quantity: '1' } : {} })}>
          <option value="">set per run</option><option>FIXED_QTY</option><option>RISK_PCT</option><option>FIXED_NOTIONAL</option></select></label>
        {def.sizing?.method === 'FIXED_QTY' && <label>Quantity <input value={def.sizing.quantity ?? ''} disabled={ro} onChange={e => setL('sizing', 'quantity', e.target.value)} /></label>}
        {def.sizing?.method === 'RISK_PCT' && <><label>Risk % <input value={def.sizing.risk_pct ?? ''} disabled={ro} onChange={e => setL('sizing', 'risk_pct', e.target.value)} /></label>
          <label>Stop for sizing (ATR) <input value={def.sizing.atr_multiple ?? ''} disabled={ro} onChange={e => setL('sizing', 'atr_multiple', e.target.value)} /></label></>}
        {def.sizing?.method === 'FIXED_NOTIONAL' && <label>Notional <input value={def.sizing.notional ?? ''} disabled={ro} onChange={e => setL('sizing', 'notional', e.target.value)} /></label>}
      </fieldset>
      <fieldset><legend>Test settings (saved with the strategy)</legend>
        <label>Data account id <input value={def.test_settings.account_id ?? ''} disabled={ro} onChange={e => setL('test_settings', 'account_id', e.target.value || null)} /></label>
        <label>Broker symbol <input value={def.test_settings.broker_symbol ?? ''} disabled={ro} onChange={e => setL('test_settings', 'broker_symbol', e.target.value || null)} /></label>
        <label>Days <input type="number" value={def.test_settings.days} disabled={ro} onChange={e => setL('test_settings', 'days', Number(e.target.value))} /></label>
        <label>Spread (ticks) <input type="number" value={def.test_settings.spread_ticks} disabled={ro} onChange={e => setL('test_settings', 'spread_ticks', Number(e.target.value))} /></label>
        <label>Commission / lot <input value={def.test_settings.commission_per_lot} disabled={ro} onChange={e => setL('test_settings', 'commission_per_lot', e.target.value)} /></label>
        <label>Slippage (bps) <input value={def.test_settings.slippage_bps} disabled={ro} onChange={e => setL('test_settings', 'slippage_bps', e.target.value)} /></label>
        {pro && <><label>Cost model <select value={def.test_settings.cost_model} disabled={ro} onChange={e => setL('test_settings', 'cost_model', e.target.value)}><option>FLAT</option><option>SCHEDULE</option></select></label>
          <label>Fill model <select value={def.test_settings.fill_model} disabled={ro} onChange={e => setL('test_settings', 'fill_model', e.target.value)}><option>NEXT_OPEN</option><option>RECORDED_SPREAD</option></select></label>
          <label>Other instruments (comma) <input value={(def.test_settings.other_markets ?? []).join(', ')} disabled={ro}
            onChange={e => setL('test_settings', 'other_markets', e.target.value.split(',').map(s => s.trim()).filter(Boolean))} /></label>
          <label>Other timeframes (comma) <input value={(def.test_settings.other_timeframes ?? []).join(', ')} disabled={ro}
            onChange={e => setL('test_settings', 'other_timeframes', e.target.value.split(',').map(s => s.trim()).filter(Boolean))} /></label></>}
      </fieldset>
      <fieldset><legend>Execution (applied when a run starts)</legend>
        <label>Handoff <select value={def.execution?.handoff ?? ''} disabled={ro} onChange={e => setX('handoff', e.target.value || undefined)}>
          <option value="">desk default</option><option value="AUTO">automatic</option><option value="APPROVE">each order approved</option><option value="SIGNAL_ONLY">signals only (never ordered)</option></select></label>
        <label>Order type <select value={def.execution?.order_type ?? ''} disabled={ro} onChange={e => setX('order_type', e.target.value || undefined)}>
          <option value="">desk default</option><option>MARKET</option><option>LIMIT</option></select></label>
        {def.execution?.order_type === 'LIMIT' && <label>Limit offset (ticks) <input value={def.execution?.limit_offset_ticks ?? ''} disabled={ro} onChange={e => setX('limit_offset_ticks', e.target.value ? Number(e.target.value) : undefined)} /></label>}
        <label>Time in force <select value={def.execution?.time_in_force ?? ''} disabled={ro} onChange={e => setX('time_in_force', e.target.value || undefined)}>
          <option value="">desk default</option><option>DAY</option><option>GTC</option><option>IOC</option></select></label>
        <small className="cfg-note">Risk limits of the definition (Pro view) are created as strategy limits when a run starts; loosening an existing limit waits for a second person.</small>
      </fieldset>
      {pro && <fieldset><legend>Risk & execution (JSON)</legend>
        <label>Risk <textarea rows={3} disabled={ro} defaultValue={JSON.stringify(def.risk ?? {})} onBlur={e => { try { setDef({ ...def, risk: JSON.parse(e.target.value || '{}') }); } catch { /* fixed on save */ } }} /></label>
        <label>Execution <textarea rows={3} disabled={ro} defaultValue={JSON.stringify(def.execution ?? {})} onBlur={e => { try { setDef({ ...def, execution: JSON.parse(e.target.value || '{}') }); } catch { /* fixed on save */ } }} /></label>
        <label>F&O contract rule (JSON, optional) <textarea rows={3} disabled={ro} defaultValue={def.universe.contract_rule ? JSON.stringify(def.universe.contract_rule) : ''}
          onBlur={e => { try { setL('universe', 'contract_rule', e.target.value ? JSON.parse(e.target.value) : null); } catch { /* fixed on save */ } }} /></label>
      </fieldset>}
    </div>}
    {check && <p className={check.valid ? 'cfg-ok' : 'cfg-error'}>{check.valid ? `Valid: runs as ${check.algorithm}; views ${check.views.join(', ').toLowerCase()}.` : check.problems.join('; ')}</p>}
    {!ro && <div className="intel-bar"><button onClick={validate}>Check</button><input aria-label="Revision note" value={note} onChange={e => setNote(e.target.value)} placeholder="What changed (optional)" />
      <button className="primary" onClick={save}>Save revision</button><button onClick={() => go('flow-test')}>Next: test</button></div>}
    <small className="cfg-note">{(ov?.algorithms ?? []).length} algorithms available (rules, graphs, signal blends, ensembles of approved versions and the built-ins).</small>
  </div>;
}

/* 1.32.0: every algorithm other than Rules is edited here too: each parameter as a field (numbers and words) or as JSON
 * (lists and objects). The backend validates the whole definition on save. */
function ParamEditor({ algorithm, params, set, readOnly, graph }: { algorithm: string; params: Row; set: (p: Row) => void; readOnly: boolean; graph?: () => void }) {
  const [add, setAdd] = useState('');
  const entries = Object.entries(params ?? {});
  const put = (k: string, raw: string, json: boolean) => { if (!json) { set({ ...params, [k]: raw === '' ? null : /^-?\d+(\.\d+)?$/.test(raw) && typeof params[k] === 'number' ? Number(raw) : raw }); return; }
    try { set({ ...params, [k]: JSON.parse(raw) }); } catch { /* left as typed until it parses */ } };
  return <fieldset aria-label="Algorithm parameters"><legend>{algorithm} parameters</legend>
    {graph && <p className="cfg-note">A calculation graph runs this version. <button type="button" onClick={graph}>Open it in Calculation graphs</button></p>}
    {entries.map(([k, v]) => { const json = typeof v === 'object' && v !== null;
      return <label key={k}>{k}{json ? <textarea rows={3} disabled={readOnly} defaultValue={JSON.stringify(v)} onBlur={e => put(k, e.target.value, true)} style={{ fontFamily: 'monospace' }} />
        : <input value={v == null ? '' : String(v)} disabled={readOnly} onChange={e => put(k, e.target.value, false)} />}
        {!readOnly && <button type="button" onClick={() => { const n = { ...params }; delete n[k]; set(n); }}>Remove</button>}</label>; })}
    {!entries.length && <p className="cfg-note">No parameters: {algorithm} runs with its defaults.</p>}
    {!readOnly && <div className="intel-bar"><input aria-label="New parameter" value={add} onChange={e => setAdd(e.target.value)} placeholder="new parameter name" />
      <button type="button" disabled={!/^[a-z][a-z0-9_]{0,40}$/.test(add)} onClick={() => { set({ ...params, [add]: '' }); setAdd(''); }}>Add</button></div>}
    <small className="cfg-note">Parameter names and ranges per algorithm: Strategies › Settings › Strategy rules. Check validates before saving.</small>
  </fieldset>;
}

/* ---------- Test ---------- */

function JobList({ items, kinds }: { items: Row[]; kinds?: string[] }) {
  const rows = items.filter(j => !kinds || kinds.includes(j.kind));
  return <table className="cfg-table compact"><thead><tr><th>When</th><th>Kind</th><th>Version</th><th>Status</th><th>Verdict</th><th>Result</th><th>By</th></tr></thead>
    <tbody>{rows.map(j => <tr key={j.id}><td>{ago(j.created_at)}</td><td>{pill(j.kind)}</td><td>{j.number ? `v${j.number}` : '–'}</td><td>{pill(j.status, j.status === 'FAILED' ? 'live' : '')}</td>
      <td>{j.verdict ? pill(j.verdict, VERDICT[j.verdict]) : ''}</td><td><small>{j.error || j.headline}</small></td><td>{j.created_by}</td></tr>)}
      {!rows.length && <tr><td colSpan={7} className="cfg-note">No runs yet.</td></tr>}</tbody></table>;
}

function Test({ d, vid, refresh, ctx, go }: Shared) {
  const [pv, setPv] = useState<Row | null>(null), [bars, setBars] = useState(100), [row, setRow] = useState<number | null>(null);
  const [jobs, , reloadJobs] = useData<Row>(`studio/research?version_id=${vid}`, 0, [vid]);
  const [err, msg, act] = useAct(() => { refresh(); reloadJobs(); });
  const preview = () => void act(async () => { setPv(await api(`studio/versions/${vid}/preview`, 'POST', { bars })); setRow(null); }, '');
  const backtest = () => void act(() => api('studio/research', 'POST', { version_id: vid, kind: 'BACKTEST' }), 'Backtest finished: see the result below.');
  const shown: Row[] = pv?.bars ?? [];
  const sel = row != null ? shown[row] : pv?.now;
  return <div className="sflow-body"><Msg error={err} notice={msg} />
    <div className="intel-bar"><label>Bars <input type="number" min={20} max={5000} value={bars} onChange={e => setBars(Number(e.target.value))} /></label>
      <button onClick={preview}>Preview on closed bars</button>{(ctx?.canOps || ctx?.canRisk) && <button className="primary" onClick={backtest}>Backtest with the test settings</button>}
      <button onClick={() => go('flow-prove')}>Next: prove</button></div>
    {d!.tested && <Kpis items={[['Last backtest', ago(d!.tested.at)], ['Trades', d!.tested.metrics.trades ?? '–'], ['Net', d!.tested.metrics.net_pnl ?? '–'],
      ['Sharpe', d!.tested.metrics.sharpe ?? '–'], ['Max DD %', d!.tested.metrics.max_drawdown_pct ?? '–'],
      ['Tested logic', d!.tested.same_logic ? 'current' : 'changed since', '', d!.tested.same_logic ? '' : 'warn']]} />}
    {pv && <>
      <p className="cfg-note">{pv.timeframe} · {pv.source.broker_symbol} ({pv.source.bars_source}) · {pv.changes} target changes in {shown.length} bars. {pv.note}</p>
      {pv.nearest_miss && <p><b>Nearest miss now:</b> {pv.nearest_miss.group.replace('_', ' ')} — {pv.nearest_miss.holding} of {pv.nearest_miss.of} conditions hold; missing: {pv.nearest_miss.missing.join('; ')}</p>}
      {sel?.conditions && <table className="cfg-table compact" aria-label="Conditions on the selected bar"><caption>Conditions on {when(sel.bar_time)}</caption>
        <thead><tr><th>Group</th><th>Rule</th><th>Left</th><th>Right</th><th>Holds</th></tr></thead>
        <tbody>{sel.conditions.map((c: Row, i: number) => <tr key={i}><td>{c.group.replace('_', ' ')}</td><td>{c.rule}</td><td>{c.left ?? '–'}</td><td>{c.right ?? '–'}</td>
          <td className={c.holds ? 'up' : 'down'}>{c.holds ? '✓' : '✗'}</td></tr>)}</tbody></table>}
      <table className="cfg-table compact"><thead><tr><th>Bar</th><th>Close</th><th>Target</th><th>Reason</th><th></th></tr></thead>
        <tbody>{shown.slice().reverse().slice(0, 60).map((b, k) => { const i = shown.length - 1 - k; return <tr key={b.bar_time} className={b.change ? 'sflow-change' : ''}>
          <td>{when(b.bar_time)}</td><td>{b.close}</td><td>{pill(b.target, b.target === 'LONG' ? 'ok' : b.target === 'SHORT' ? 'live' : 'off')}</td><td><small>{b.reason}</small></td>
          <td>{b.conditions && <button onClick={() => setRow(i)}>Why</button>}</td></tr>; })}</tbody></table></>}
    <h4>Backtests</h4><JobList items={jobs?.items ?? []} kinds={['BACKTEST']} />
  </div>;
}

/* ---------- Prove ---------- */

function Prove({ d, vid, refresh, ctx, go, pro }: Shared) {
  const [jobs, , reloadJobs] = useData<Row>(`studio/research?strategy_id=${d!.version.strategy_id}`, 0, [vid]);
  const [grid, setGrid] = useState('{"fast": [5, 9, 12], "slow": [21, 34, 50]}');
  const [err, msg, act] = useAct(() => { refresh(); reloadJobs(); });
  const run = (kind: string, params: Row = {}) => void act(() => api('studio/research', 'POST', { version_id: vid, kind, params }), `${kind.toLowerCase().replace('_', ' ')} finished.`);
  const items: Row[] = jobs?.items ?? [];
  const funnel = items.find(j => j.kind === 'FUNNEL' && j.status === 'DONE');
  const can = ctx?.canOps || ctx?.canRisk;
  const sid = d!.version.strategy_id;
  const [tab, bar] = useSubTab([['funnel', 'Funnel'], ['robustness', 'Robustness'], ['regime', 'Regime'], ['capacity', 'Capacity'], ['log', 'Research log'], ['jobs', 'Jobs']] as const, 'funnel');
  return <div className="sflow-body">{bar}<Msg error={err} notice={msg} />
    {ctx && (tab === 'robustness' || tab === 'regime' || tab === 'capacity') && <StrategyResearch ctx={ctx} kind={tab} strategyId={sid} />}
    {tab === 'log' && <StrategyResearchLog strategyId={sid} />}
    {tab === 'jobs' && <><h4>Research jobs (all kinds, this strategy)</h4><JobList items={items} /></>}
    {tab === 'funnel' && <>
    {can && <div className="intel-bar"><button className="primary" onClick={() => run('FUNNEL')}>Run the robustness funnel</button>
      <button onClick={() => run('ROBUSTNESS')}>Robustness score</button><button onClick={() => run('REGIME')}>Regime fitness</button>
      <button onClick={() => run('OTHER_MARKETS')}>Other markets & timeframes</button><button onClick={() => run('CAPACITY')}>Capacity</button>
      {pro && <><input aria-label="Optimisation grid" value={grid} onChange={e => setGrid(e.target.value)} style={{ minWidth: 260 }} />
        <button onClick={() => { try { run('WALK_FORWARD', { grid: JSON.parse(grid), folds: 4 }); } catch { /* shown by the backend */ } }}>Walk-forward</button>
        <button onClick={() => { try { run('OPTIMISE', { grid: JSON.parse(grid) }); } catch { /* shown by the backend */ } }}>Optimise</button></>}
      <button onClick={() => go('flow-live')}>Next: go live</button></div>}
    <Kpis items={[['Research trials', d!.trials.trials, 'Every backtest and optimisation counts (the deflated Sharpe accounts for them)'], ['Failed runs', d!.trials.failed], ['Jobs', d!.trials.jobs]]} />
    {funnel && <><h4>Latest funnel {pill(funnel.verdict, VERDICT[funnel.verdict])} <small>{ago(funnel.created_at)}</small></h4>
      <ol className="sflow-funnel">{(funnel.result.steps ?? []).map((s: Row, i: number) => <li key={i}>{pill(s.verdict, VERDICT[s.verdict])} <b>{s.check}</b> <small>{s.detail}</small></li>)}</ol>
      {funnel.result.stopped_at && <p className="cfg-note">Stopped at {funnel.result.stopped_at}: later checks did not run.</p>}</>}
    <p className="cfg-note">The funnel runs the checks in order and stops at the first failure (marks from the case's mode): backtest after costs → costs doubled → robustness
      score → probability of overfitting → deflated Sharpe → other markets and timeframes → regime fitness.</p></>}
  </div>;
}

/* ---------- Go live ---------- */

function GoLive({ d, vid, refresh, ctx, pro }: Shared) {
  const sid = d!.version.strategy_id;
  const [gates, setGates] = useState<Row[] | null>(null);
  const [ins] = useData<Row>('config/instruments', 0), [accs] = useData<Row>('config/accounts', 0), [maps] = useData<Row>('config/mappings', 0);
  const [ovr, , reloadOvr] = useData<Row>('studio/overrides', 30_000);
  const [f, setF] = useState<Row>({ instrument_id: '', account_id: '', data_mapping_id: '', mode: 'PAPER', run_as: 'NORMAL', pilot_max_quantity: '', pilot_max_loss: '',
    regime_check: 'ON', selection_policy: 'ADVISORY', desk_decision: 'ADVISORY', timeframe_confirm: 'ON', activate: false, reason: '' });
  const [err, msg, act] = useAct(() => { refresh(); reloadOvr(); });
  const evaluate = () => void act(async () => setGates((await api(`strategy-intel/cases/${sid}/gates`, 'POST')).items), '');
  const move = (to: string) => { const r = ask(`Move the case to ${to}. Reason:`); if (r) void act(() => api(`strategy-intel/cases/${sid}/move`, 'POST', { to_stage: to, reason: r }), `Moved to ${to}.`); };
  const start = (e: FormEvent) => { e.preventDefault();
    const body: Row = { instrument_id: f.instrument_id, account_id: f.account_id, data_mapping_id: f.data_mapping_id, mode: f.mode, run_as: f.run_as, activate: f.activate, reason: f.reason,
      pipeline: { regime_check: f.regime_check, selection_policy: f.selection_policy, desk_decision: f.desk_decision, timeframe_confirm: f.timeframe_confirm } };
    if (f.pilot_max_quantity) body.pilot_max_quantity = f.pilot_max_quantity;
    if (f.pilot_max_loss) body.pilot_max_loss = f.pilot_max_loss;
    void act(() => api(`studio/versions/${vid}/go-live`, 'POST', body), f.activate ? 'Run created and activated.' : 'Run created (proposed): activate it when ready.');
  };
  const activate = (r: Row) => { const why = ask('Activate this run. Reason:'); if (why) void act(() => api(`config/deployments/${r.id}/activate`, 'POST', { version: r.version, reason: why }), 'Activated.'); };
  const pause = (r: Row) => { const why = ask('Pause this run. Reason:'); if (why) void act(() => api(`config/deployments/${r.id}/pause`, 'POST', { version: r.version, reason: why }), 'Paused.'); };
  const override = (r: Row, kind: string) => { const hours = Number(window.prompt('Hours (max 720):', '24') || 0); if (!hours) return;
    const weight = kind === 'WEIGHT' ? window.prompt('Weight multiplier (e.g. 0.5):', '0.5') : null; const why = ask('Reason:'); if (!why) return;
    void act(() => api('studio/overrides', 'POST', { deployment_id: r.id, kind, hours, reason: why, ...(weight ? { weight } : {}) }), 'Override set; it ends by itself.'); };
  const setPipe = (r: Row) => { const s = window.prompt('Stage (timeframe_confirm, selection_policy, desk_decision, regime_check):', 'regime_check'); if (!s) return;
    const m = window.prompt('ON, ADVISORY or OFF:', 'ADVISORY'); const why = ask('Reason:'); if (m && why) void act(() => api(`studio/deployments/${r.id}/pipeline`, 'PUT', { pipeline: { ...(r.pipeline ?? {}), [s]: m.toUpperCase() }, reason: why }), 'Pipeline saved.'); };
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const can = ctx?.canOps || ctx?.canRisk;
  const myMaps = (maps?.items ?? []).filter((m: Row) => !f.instrument_id || m.instrument_id === f.instrument_id);
  const shown = gates ?? [];
  const [tab, bar] = useSubTab([['gates', 'Gates'], ['case', 'Case & compliance'], ['runs', `Runs (${(d!.runs ?? []).length})`], ['start', 'Start a run'], ['options', 'Options']] as const, 'gates');
  const roll = (r: Row) => { if (window.confirm(`Roll ${r.symbol} to the contract its rule points at today? (only a flat run rolls; real money is proposed for activation)`))
    void act(() => api(`studio/deployments/${r.id}/roll`, 'POST'), 'Rolled: the new run is on the new contract.'); };
  return <div className="sflow-body">{bar}<Msg error={err} notice={msg} />
    {tab === 'case' && ctx && <StrategyCase ctx={ctx} strategyId={sid} embedded />}
    {tab === 'options' && <StructureRuns ctx={ctx} vid={vid} runs={d!.runs ?? []} />}
    {tab === 'gates' && <><h4>Gates and approvals</h4>
    {can && <div className="intel-bar"><button onClick={evaluate}>Evaluate gates</button>
      <select aria-label="Move case to" value="" onChange={e => e.target.value && move(e.target.value)}><option value="">Move the case to…</option>
        {['RESEARCH', 'VALIDATED', 'PAPER', 'PILOT', 'LIVE', 'PAUSED', 'RETIRED'].map(s => <option key={s}>{s}</option>)}</select>
      <button onClick={() => goto('Strategies', 'registry')}>Approve a version (Strategies & evidence)</button></div>}
    <p className="cfg-note">Waivers, the idea, SEBI algo type and ID, owner and the assistant are under Case & compliance.</p>
    {shown.length > 0 && <table className="cfg-table compact"><tbody>{shown.map(g => <tr key={g.gate}><td>{g.gate} <small>{g.name}</small></td>
      <td>{g.passed ? pill('pass', 'ok') : g.waived ? pill('waived', 'warn') : pill('not yet', 'live')}</td>
      <td>{(g.checks ?? []).map((c: Row) => <div key={c.name}><span className={c.passed ? 'up' : 'down'}>{c.passed ? '✓' : '✗'}</span> {c.name}{c.value != null ? `: ${c.value}` : ''}{c.threshold != null ? <small> (needs {c.threshold})</small> : null} <small className="cfg-note">{c.detail}</small></div>)}</td></tr>)}</tbody></table>}</>}
    {tab === 'runs' && <><h4>Runs of this strategy</h4>
    <table className="cfg-table compact"><thead><tr><th>Instrument</th><th>Account</th><th>Mode</th><th>Status</th><th>Weight</th><th>Health</th><th>Decay</th>{pro && <th>Pipeline</th>}<th></th></tr></thead>
      <tbody>{(d!.runs ?? []).map((r: Row) => <tr key={r.id}><td>{r.symbol}</td><td>{r.account_code}</td><td>{String(r.mode).toLowerCase()}{r.pilot ? ' · pilot' : ''}{r.role === 'SHADOW' ? ' · shadow' : ''}
        {r.origin && r.origin !== 'STUDIO' && r.origin !== 'STRATEGIES' ? <small> · from {String(r.origin).toLowerCase()}</small> : null}</td><td>{pill(r.status)}</td>
        <td>{num(r.weight, 3)}</td><td>{r.health ?? '–'}</td><td>{r.decay ? pill(r.decay) : '–'}</td>
        {pro && <td><small>{Object.entries(r.pipeline ?? {}).filter(([, v]) => v !== 'ON').map(([k, v]) => `${k} ${String(v).toLowerCase()}`).join(', ') || 'all on'}</small></td>}
        <td>{can && <>{r.status !== 'ACTIVE' && ctx?.canRisk && <button onClick={() => activate(r)}>Activate</button>}{r.status === 'ACTIVE' && <button onClick={() => pause(r)}>Pause</button>}
          <button onClick={() => override(r, 'WEIGHT')}>Size override</button><button onClick={() => override(r, 'PAUSE')}>Pause for…</button>{pro && <button onClick={() => setPipe(r)}>Pipeline</button>}
          {d!.definition?.universe?.contract_rule && r.role !== 'SHADOW' && <button onClick={() => roll(r)}>Roll contract</button>}</>}</td></tr>)}
        {!(d!.runs ?? []).length && <tr><td colSpan={9} className="cfg-note">No runs yet: Start a run.</td></tr>}</tbody></table>
    {d!.definition?.universe?.contract_rule && <p className="cfg-note">F&O contract rule: the monitor rolls a flat paper run to the next contract by itself (Strategy intelligence settings › rolls);
      a run holding a position, or on real money, gets a roll proposal in the case history.</p>}
    <h4>Overrides</h4>
    <table className="cfg-table compact"><tbody>{(ovr?.items ?? []).filter((o: Row) => o.code === d!.version.code).map((o: Row) => <tr key={o.id}><td>{o.symbol}</td><td>{pill(o.kind)}</td>
      <td>{JSON.stringify(o.value)}</td><td>{pill(o.status, o.status === 'ACTIVE' ? 'warn' : 'off')}</td><td>until {when(o.expires_at)}</td><td>{o.reason}</td>
      <td>{o.status === 'ACTIVE' && can && <button onClick={() => void act(() => api(`studio/overrides/${o.id}/end`, 'POST'), 'Override ended.')}>End</button>}</td></tr>)}</tbody></table></>}
    {tab === 'start' && !can && <p className="cfg-note">Starting a run needs the Trading operations or Risk approver role.</p>}
    {tab === 'start' && can && <form className="cfg-form" onSubmit={start} aria-label="Start a run"><h4>Start a run (paper, pilot or live)</h4>
      <label>Instrument <select value={f.instrument_id} onChange={set('instrument_id')} required><option value="">— choose —</option>{(ins?.items ?? []).map((i: Row) => <option key={i.id} value={i.id}>{i.symbol}</option>)}</select></label>
      <label>Trading account <select value={f.account_id} onChange={set('account_id')} required><option value="">— choose —</option>{(accs?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code} ({String(a.environment ?? '').toLowerCase()})</option>)}</select></label>
      <label>Price source <select value={f.data_mapping_id} onChange={set('data_mapping_id')} required><option value="">— choose —</option>{myMaps.map((m: Row) => <option key={m.id} value={m.id}>{m.broker_symbol} · {m.connection_code ?? m.connection_id}</option>)}</select></label>
      <label>Mode <select value={f.mode} onChange={set('mode')}><option value="PAPER">paper</option><option value="BROKER">real money (broker)</option></select></label>
      {f.mode === 'PAPER' && <label>Run as <select value={f.run_as} onChange={set('run_as')}><option value="NORMAL">normal paper run</option><option value="SHADOW">shadow (recorded, never ordered)</option></select></label>}
      {f.mode === 'BROKER' && <><label>Pilot max quantity <input value={f.pilot_max_quantity} onChange={set('pilot_max_quantity')} /></label><label>Pilot max loss <input value={f.pilot_max_loss} onChange={set('pilot_max_loss')} /></label></>}
      {pro && ['timeframe_confirm', 'selection_policy', 'desk_decision', 'regime_check'].map(k => <label key={k}>{k.replace('_', ' ')} <select value={f[k]} onChange={set(k)}><option>ON</option><option>ADVISORY</option><option>OFF</option></select></label>)}
      {ctx?.canRisk && <label><input type="checkbox" checked={f.activate} onChange={e => setF({ ...f, activate: e.target.checked })} /> Activate now (Risk approver; the gates and activation rules apply)</label>}
      <label>Reason <input value={f.reason} onChange={set('reason')} minLength={5} required /></label>
      <small className="cfg-note">The definition's execution settings (handoff, order type, time in force) and risk limits are applied to the new run; a shadow run is
        always signals-only and runs beside the normal run of the same version.</small>
      <button className="primary">Start the run</button></form>}
  </div>;
}

function StructureRuns({ ctx, vid, runs }: { ctx: Ctx | null; vid: string; runs: Row[] }) {
  const [list, error, reload] = useData<Row>('studio/structures', 30_000);
  const [accs] = useData<Row>('config/accounts', 0);
  const [f, setF] = useState<Row>({ underlying: 'NIFTY', structure: 'IRON_CONDOR', forward: '', vol_pct: '', strike_step: '50', width_steps: 2, wing_steps: 4, expiry_days: 7, lots: 1, lot_size: '75',
    max_abs_delta: '', max_abs_vega: '', min_theta: '', max_loss: '', reason: '', execution: 'MODEL', account_id: '', mode: 'PAPER', trigger: '', on: 'ANY' });
  const [err, msg, act] = useAct(reload);
  const can = ctx?.canOps || ctx?.canRisk;
  const open = (e: FormEvent) => { e.preventDefault();
    const preview: Row = { underlying: f.underlying, structure: f.structure, strike_step: f.strike_step, width_steps: Number(f.width_steps), wing_steps: Number(f.wing_steps),
      expiry_days: Number(f.expiry_days), lots: Number(f.lots), lot_size: f.lot_size };
    if (f.forward) preview.forward = f.forward; if (f.vol_pct) preview.vol_pct = f.vol_pct;
    const limits: Row = {}; for (const k of ['max_abs_delta', 'max_abs_vega', 'min_theta', 'max_loss']) if (f[k]) limits[k] = f[k];
    const body: Row = { preview, limits, reason: f.reason, strategy_version_id: vid || undefined, execution: f.execution, mode: f.mode };
    if (f.execution === 'OMS') body.account_id = f.account_id;
    if (f.trigger) body.trigger = { deployment_id: f.trigger, on: f.on };
    void act(() => api('studio/structures', 'POST', body), f.trigger ? 'Structure armed: it opens when the run turns.' : f.execution === 'OMS' ? 'Structure sent through the order engine.' : 'Structure opened on paper.');
  };
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const adjust = (r: Row) => { const a = window.prompt('SHIFT (steps), CLOSE_LEG (leg #):', 'SHIFT 1'); if (!a) return; const [kind, n] = a.split(/\s+/); const why = ask('Reason:'); if (!why) return;
    void act(() => api(`studio/structures/${r.id}/adjust`, 'POST', kind === 'SHIFT' ? { action: 'SHIFT', steps: Number(n || 1), reason: why } : { action: 'CLOSE_LEG', leg: Number(n), reason: why }), 'Adjusted.'); };
  const resolve = (r: Row) => { const leg = r.legs.findIndex((x: Row) => x.status === 'UNKNOWN' || x.status === 'WORKING'); const o = window.prompt('The broker shows this leg as FILLED or NOT_FILLED?', 'FILLED'); const why = ask('Reason:');
    if (o && why) void act(() => api(`studio/structures/${r.id}/resolve`, 'POST', { leg, outcome: o.toUpperCase(), reason: why }), 'Leg resolved.'); };
  const close = (r: Row) => { const why = ask('Close the structure. Reason:'); if (why) void act(() => api(`studio/structures/${r.id}/close`, 'POST', { reason: why }), 'Closed.'); };
  return <><h4>Options structures</h4><Msg error={error || err} notice={msg} />
    <table className="cfg-table compact"><thead><tr><th>Opened</th><th>Structure</th><th>How</th><th>Status</th><th>Legs</th><th>P&amp;L</th><th>Greeks</th><th></th></tr></thead>
      <tbody>{(list?.items ?? []).map((r: Row) => <tr key={r.id}><td>{ago(r.created_at)}</td><td>{r.underlying} {String(r.structure).toLowerCase().replace(/_/g, ' ')}</td>
        <td><small>{r.execution === 'OMS' ? 'order engine' : 'model price'} · {String(r.mode).toLowerCase()}{r.trigger?.deployment_id ? ` · on ${String(r.trigger.on).toLowerCase()}` : ''}</small></td>
        <td>{pill(r.status, r.status === 'HALTED' ? 'live' : r.status === 'OPEN' ? 'ok' : r.status === 'ARMED' ? 'warn' : 'off')}</td>
        <td><small>{r.legs.map((x: Row) => `${x.lots > 0 ? '+' : ''}${x.lots} ${x.kind} ${x.strike ?? ''} ${String(x.status).toLowerCase()}`).join(' · ')}</small></td>
        <td>{r.mark?.total ?? r.pnl}</td><td><small>{r.mark?.greeks ? `Δ ${r.mark.greeks.delta} · ν ${r.mark.greeks.vega} · θ ${r.mark.greeks.theta}` : ''}{r.mark?.breaches?.length ? ` · ${r.mark.breaches.join('; ')}` : ''}</small></td>
        <td>{can && <>{r.status === 'OPEN' && <button onClick={() => adjust(r)}>Adjust</button>}{r.status === 'HALTED' && ctx?.canRisk && r.legs.some((x: Row) => x.status === 'UNKNOWN' || x.status === 'WORKING') && <button onClick={() => resolve(r)}>Resolve leg</button>}
          {r.status !== 'CLOSED' && <button onClick={() => close(r)}>{r.status === 'ARMED' ? 'Disarm' : 'Close'}</button>}</>}</td></tr>)}</tbody></table>
    {can && <form className="cfg-form" onSubmit={open} aria-label="Open a structure on paper">
      <label>Underlying <input value={f.underlying} onChange={set('underlying')} /></label>
      <label>Structure <select value={f.structure} onChange={set('structure')}>{['BULL_CALL_SPREAD', 'BEAR_PUT_SPREAD', 'BULL_PUT_SPREAD', 'BEAR_CALL_SPREAD', 'LONG_STRADDLE', 'SHORT_STRADDLE',
        'LONG_STRANGLE', 'SHORT_STRANGLE', 'IRON_CONDOR', 'IRON_FLY', 'CALL_CALENDAR', 'LONG_CALL', 'LONG_PUT'].map(s => <option key={s} value={s}>{s.toLowerCase().replace(/_/g, ' ')}</option>)}</select></label>
      <label>Forward (empty = chain) <input value={f.forward} onChange={set('forward')} /></label><label>Vol % (empty = chain) <input value={f.vol_pct} onChange={set('vol_pct')} /></label>
      <label>Strike step <input value={f.strike_step} onChange={set('strike_step')} /></label><label>Width <input value={f.width_steps} onChange={set('width_steps')} /></label>
      <label>Wings <input value={f.wing_steps} onChange={set('wing_steps')} /></label><label>Expiry (days) <input value={f.expiry_days} onChange={set('expiry_days')} /></label>
      <label>Lots <input value={f.lots} onChange={set('lots')} /></label><label>Lot size <input value={f.lot_size} onChange={set('lot_size')} /></label>
      <label>Max |delta| <input value={f.max_abs_delta} onChange={set('max_abs_delta')} /></label><label>Max |vega| <input value={f.max_abs_vega} onChange={set('max_abs_vega')} /></label>
      <label>Min theta <input value={f.min_theta} onChange={set('min_theta')} /></label><label>Max loss <input value={f.max_loss} onChange={set('max_loss')} /></label>
      <label>Fill <select value={f.execution} onChange={set('execution')}><option value="MODEL">at the model price (paper)</option><option value="OMS">order tickets through the order engine</option></select></label>
      {f.execution === 'OMS' && <><label>Account <select value={f.account_id} onChange={set('account_id')} required><option value="">— choose —</option>
        {(accs?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code} ({String(a.environment ?? '').toLowerCase()})</option>)}</select></label>
        <label>Money <select value={f.mode} onChange={set('mode')}><option value="PAPER">paper</option><option value="LIVE">real (broker; needs studio.options_live and a Risk approver)</option></select></label></>}
      <label>Open when a run turns (optional) <select value={f.trigger} onChange={set('trigger')}><option value="">open now</option>
        {runs.filter(r => r.status === 'ACTIVE').map(r => <option key={r.id} value={r.id}>{r.symbol} · {r.account_code} ({String(r.mode).toLowerCase()})</option>)}</select></label>
      {f.trigger && <label>Side <select value={f.on} onChange={set('on')}><option value="ANY">long or short</option><option value="LONG">long</option><option value="SHORT">short</option></select></label>}
      <label>Reason <input value={f.reason} onChange={set('reason')} minLength={5} required /></label>
      <button>{f.trigger ? 'Arm' : f.execution === 'OMS' ? 'Send the legs' : 'Open on paper'}</button>
      <small className="cfg-note">Hedges (bought legs) go first, then shorts; each leg waits for the one before. A leg that is unknown, rejected or still working halts the structure and
        is never re-sent: a Risk approver resolves it from the broker's record. Order-engine legs use the instrument master's option contracts (same underlying, type and strike,
        nearest expiry). An armed structure opens when the chosen run's target turns to the side, and closes when it turns away.</small></form>}</>;
}

/* ---------- Watch / Review ---------- */

function Watch({ ctx }: { ctx: Ctx; pro: boolean }) {
  const [tab, bar] = useSubTab([['health', 'Health & decay'], ['why', 'Why it traded'], ['challenger', 'Challenger']] as const, 'health');
  return <div className="sflow-body">{bar}
    {tab === 'health' && <StrategyLive ctx={ctx} />}{tab === 'why' && <StrategyWhy />}{tab === 'challenger' && <StrategyChallengers ctx={ctx} />}</div>;
}

function Review({ d, vid, pick }: Shared) {
  const sid = d!.version.strategy_id;
  const [jobs] = useData<Row>(`studio/research?strategy_id=${sid}`, 0, [vid]);
  const [hist] = useData<Row>(`strategy-intel/cases/${sid}/history`, 0, [sid]);
  const [groups] = useData<Row>('studio/groups', 0);
  const [rev, setRev] = useState<Row | null>(null);
  const open = (n: number) => void api(`studio/versions/${vid}/revisions/${n}`).then(setRev);
  const section = (title: string, body: ReactNode) => <><h4>{title}</h4>{body}</>;
  const mine = useMemo(() => (groups?.items ?? []).map((g: Row) => ({ ...g, runs: g.runs.filter((r: Row) => r.code === d!.version.code) })).filter((g: Row) => g.runs.length), [groups, d]);
  return <div className="sflow-body">
    {section('Revisions of this version', <table className="cfg-table compact"><tbody>{(d!.revisions ?? []).map((r: Row) => <tr key={r.id}><td>#{r.number}</td><td>{when(r.created_at)}</td>
      <td>{pill(r.view)}</td><td>{r.created_by}</td><td><small>{r.note}</small></td><td><small>#{String(r.hash).slice(0, 10)}</small></td><td><button onClick={() => open(r.number)}>Show</button></td></tr>)}</tbody></table>)}
    {rev && <pre className="cfg-note" style={{ whiteSpace: 'pre-wrap', maxHeight: 300, overflow: 'auto' }}>{JSON.stringify(rev.definition, null, 2)}</pre>}
    {section('Versions', <table className="cfg-table compact"><tbody>{(d!.versions ?? []).map((v: Row) => <tr key={v.id}><td>v{v.number}</td><td>{pill(v.state)}</td><td>{v.algorithm}</td>
      <td>{v.approved_by ?? ''}</td><td>{v.id !== vid && <button onClick={() => pick(v.id)}>Open</button>}</td></tr>)}</tbody></table>)}
    {section('Runs by desk (a desk is a group of runs)', <table className="cfg-table compact"><tbody>{mine.map((g: Row) => <tr key={g.group}><td>{g.group}</td>
      <td>{g.runs.map((r: Row) => `${r.symbol} ${String(r.mode).toLowerCase()} ${String(r.status).toLowerCase()}`).join(' · ')}</td>
      <td>{g.desk_id && <button onClick={() => goto('My Workspaces', 'desks')}>Open desk</button>}</td></tr>)}</tbody></table>)}
    {section('Case history', <table className="cfg-table compact"><tbody>{(hist?.items ?? []).map((e: Row) => <tr key={e.id}><td>{when(e.at)}</td><td>{pill(e.kind)}</td>
      <td>{e.from_stage ? `${e.from_stage} → ${e.to_stage}` : e.to_stage ?? ''}</td><td>{e.actor}</td><td><small>{e.reason}</small></td></tr>)}</tbody></table>)}
    {section('Research jobs', <JobList items={jobs?.items ?? []} />)}
    <p className="cfg-note">Retire: move the case to RETIRED in Go live (its evidence is kept); retirement proposals from the monitor appear in the case history.</p>
  </div>;
}
