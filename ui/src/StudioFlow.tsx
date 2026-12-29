/* Strategy Studio — one strategy from idea to run (1.31.0, DEC-180). A fixed header (strategy and version, stage, gates
 * G0–G6, logic fingerprint, Simple / Pro, next step) over seven stages: Ideas, Build, Test, Prove, Go live, Watch, Review.
 * Why: a strategy was built on one page, saved as another record, approved on a third and run from a fourth. Every step now
 * happens here on the version's one definition, through the same rules as before (DRAFT-only edits, approval by a Risk
 * approver, activation behind the gates). The older workflow builder and signal scanner stay under "All tools".
 * 1.32.0 (DEC-181): one navigation — the side bar lists the stages, this header has one stepper (✓ where a stage has its
 * evidence), and each stage has the same kind of sub-tabs (Prove: Funnel | Robustness | Regime | Capacity | Research log |
 * Jobs; Go live: Gates | Case & compliance | Runs | Start a run | Options; Watch: Health | Why | Challenger). The Strategies
 * screens that duplicated these were removed and their addresses open the matching stage and sub-tab here.
 * 1.37.0 (DEC-189): the header shows the strategy's name and code (✎ Rename, the code with a reason), its scope (Universal or
 * the instruments it is limited to), "n of 7 gates passed" with each gate named, and ⋯ for Archive / Restore / Delete
 * permanently (StrategyLifecycle.tsx). Build moved to StudioBuild.tsx and was redesigned as form rows.
 * Purpose: thin views over /api/studio/... and /api/strategy-intel/...; every action asks for a reason where the backend does.
 * Must never: decide anything itself, hide a failing check, edit an approved version, or act without the backend's checks. */
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { api } from './Configuration';
import { goto, setUrlParam, urlParam } from './nav';
import { ago, Kpis, Msg, num, pill, useData, when, type Ctx, type Row } from './StageShell';
import { StrategyCase, StrategyChallengers, StrategyLive, StrategyResearch, StrategyResearchLog, StrategyWhy } from './StrategyIntel';
import { Build } from './StudioBuild';
import { LifecycleActions, RenameForm, ScopeBadge } from './StrategyLifecycle';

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
const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const VERDICT: Record<string, string> = { PASS: 'ok', FAIL: 'live', WARN: 'warn', INFO: 'off' };
const GATES: [string, string][] = [['G0', 'Idea recorded'], ['G1', 'Definition valid'], ['G2', 'Research evidence'], ['G3', 'Robustness'], ['G4', 'Paper record'], ['G5', 'Pilot and compliance'], ['G6', 'Live approval']];
const ask = (q: string) => { const r = window.prompt(q); return r && r.trim().length >= 5 ? r.trim() : null; };

function useSession(): Ctx | null {
  const [user, setUser] = useState<Row | null>(null);
  useEffect(() => { void api('operator/session').then(s => setUser(s?.username ? s : null)).catch(() => setUser(null)); }, []);
  if (!user) return null;
  const roles: string[] = user.roles ?? [];
  return { user, canOps: roles.includes('TRADING_OPS') || roles.includes('ADMIN'), canRisk: roles.includes('RISK_APPROVER') || roles.includes('ADMIN'),
    open: (s: string) => goto('Strategies', s), may: (_m: string, _r: string, fallback: boolean) => fallback };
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
  const sid: string = d?.version?.strategy_id ?? '';
  const [life, , reloadLife] = useData<Row>(sid ? `config/strategies/${sid}/lifecycle` : null, 60_000, [sid]);
  const [panel, setPanel] = useState<'' | 'rename' | 'more' | 'restore'>(''), [note, setNote] = useState('');
  useEffect(() => { setPanel(''); setNote(''); }, [sid]);
  const canEditStrategy = !!ctx?.canOps;
  const refresh = () => { reload(); reloadOv(); reloadLife(); };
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
      <div className="sflow-pick">
        <label>Strategy <select aria-label="Studio strategy" value={d?.version?.strategy_id ?? ''} onChange={e => void latestOf(e.target.value)}>
          <option value="">— choose or create in Ideas —</option>
          {d?.version && !strategies.some(s => s.strategy_id === d.version.strategy_id) && <option value={d.version.strategy_id}>{d.version.code} · archived</option>}
          {strategies.map(s => <option key={s.strategy_id} value={s.strategy_id}>{s.code} · {String(s.stage).toLowerCase()}</option>)}</select></label>
        {d && <label>Version <select aria-label="Studio version" value={vid} onChange={e => pick(e.target.value)}>
          {(d.versions ?? []).map((v: Row) => <option key={v.id} value={v.id}>v{v.number} · {String(v.state).toLowerCase()} · {v.algorithm}</option>)}</select></label>}
        <label className="sflow-pro"><input type="checkbox" checked={pro} onChange={e => setPro(e.target.checked)} /> Pro view</label>
      </div>
      {d && <div className="sflow-id">
        <div className="sflow-title"><strong aria-label="Strategy name">{life?.name ?? d.version.name}</strong> <code aria-label="Strategy code">{life?.code ?? d.version.code}</code>
          {life?.status === 'ARCHIVED' ? pill('archived', 'off') : d.case && pill(d.case.stage, STAGE_CLS[d.case.stage] ?? '')}
          <ScopeBadge strategy={life?.applies_to ?? d.version.applies_to} version={d.definition?.universe?.applies_to} />
          {canEditStrategy && life?.status !== 'ARCHIVED' && <button type="button" className="link" aria-expanded={panel === 'rename'} onClick={() => setPanel(panel === 'rename' ? '' : 'rename')}>✎ Rename</button>}
          <button type="button" className="sflow-more" aria-label="More strategy actions" aria-expanded={panel === 'more'} onClick={() => setPanel(panel === 'more' ? '' : 'more')}>⋯</button></div>
        <div className="sflow-meta">
          <span className="sflow-gates" title={GATES.map(([g, n]) => `${g} ${n}: ${d.gates?.[g] === true ? 'passed' : d.gates?.[g] === false ? 'failed' : 'not run'}`).join('\n')}>
            <small>{GATES.filter(([g]) => d.gates?.[g] === true).length} of 7 gates passed</small>
            {GATES.map(([g, n]) => <span key={g} title={`${g} · ${n}: ${d.gates?.[g] === true ? 'passed' : d.gates?.[g] === false ? 'failed' : 'not run yet'}`}
              className={`cfg-pill ${d.gates?.[g] === true ? 'ok' : d.gates?.[g] === false ? 'live' : 'off'}`}>{g}</span>)}</span>
          <small title="Logic fingerprint: the same on every test, gate and run of this logic">#{String(d.hash).slice(0, 10)}</small>
          {d.tested && <small className={d.tested.same_logic ? 'up' : 'down'}>{d.tested.same_logic ? 'tested logic = current' : 'changed since the last backtest'}</small>}
        </div>
      </div>}
    </header>
    {d && life?.status === 'ARCHIVED' && <p className="cfg-note sflow-archived">Archived{life.archived_by ? ` by ${life.archived_by}` : ''}{life.archived_at ? ` ${ago(life.archived_at)}` : ''}{life.archive_reason ? `: ${life.archive_reason}` : ''}. Read-only until restored. {canEditStrategy && panel !== 'restore' && <button type="button" onClick={() => setPanel('restore')}>Restore…</button>}</p>}
    {d && life && panel === 'rename' && <RenameForm s={life} onCancel={() => setPanel('')} onDone={m => { setPanel(''); setNote(m); reloadLife(); refresh(); }} />}
    {d && life && (panel === 'more' || panel === 'restore') && <LifecycleActions key={panel} life={life} start={panel === 'restore' ? 'restore' : ''} onDone={m => { setPanel(''); setNote(m); reloadLife(); refresh(); }}
      onDeleted={c => { setPanel(''); setNote(`${c} deleted permanently.`); pick(''); reloadOv(); }} />}
    {note && <p role="status" className="cfg-ok">{note}</p>}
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

/* ---------- Build: StudioBuild.tsx (1.37.0) ---------- */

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
  const resolve = (r: Row) => { const leg = r.legs.findIndex((x: Row) => x.status === 'UNKNOWN' || x.status === 'WORKING'); const o = window.prompt('The broker shows this leg as FILLED or NOT_FILLED?', 'FILLED'); if (!o) return;
    // 1.48.0 (EX-06): what was seen at the broker, or why nothing could be seen; a reason alone does not close a leg.
    const seen = window.prompt('What did you see at the broker (where, when, which order or deal)? Leave empty if no evidence could be obtained.', '');
    const none = seen !== null && !seen.trim() ? window.prompt('Why could no broker evidence be obtained? (at least 10 characters)', '') : null;
    if (seen === null || (!seen.trim() && !none)) return;
    const why = ask('Reason:');
    if (why) void act(() => api(`studio/structures/${r.id}/resolve`, 'POST', { leg, outcome: o.toUpperCase(), reason: why,
      ...(seen.trim() ? { evidence: 'BROKER_TERMINAL', observed: seen.trim() } : { evidence: 'NONE', no_evidence_reason: none }) }), 'Leg resolved.'); };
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
