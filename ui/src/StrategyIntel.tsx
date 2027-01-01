/* Strategy intelligence screens (1.30.0): cockpit, strategy case with gates and approvals, robustness, regime fitness,
 * capacity, research log and leaderboard, options structures, live health and decay, decisions and why, champion /
 * challenger, strategy portfolio and settings — new tabs of the Strategies page beside the existing ones.
 * Why: a strategy's life (idea → research → paper → pilot → live → retire) was spread over many tabs with no single
 * answer to "where is it, what is missing, is it still working". The case and its gates give that answer.
 * Purpose: thin views over /api/strategy-intel/... ; every action asks for a reason and the backend audits it.
 * Must never: decide anything itself, hide a reason or failing check the backend gave, or act without a reason. */
import { useEffect, useState, type FormEvent } from 'react';
import { api } from './Configuration';
import { openStudio } from './nav';
import { GatePills, GATE_WORD, ReadinessPanel, ReadyPill } from './Readiness';
import { ago, Kpis, money, Msg, num, pill, useData, when, type Ctx, type Row } from './StageShell';

const SI = 'strategy-intel';
const STAGE_CLS: Record<string, string> = { IDEA: 'off', DRAFT: 'off', RESEARCH: 'demo', VALIDATED: 'demo', PAPER: 'ok', PILOT: 'warn', LIVE: 'live', PAUSED: 'warn', RETIRED: 'off' };
const stagePill = (s: string) => pill(s, STAGE_CLS[s] ?? '');
const decayPill = (s?: string) => s ? pill(s, s === 'DECAY' ? 'live' : s === 'WATCH' ? 'warn' : s === 'OK' ? 'ok' : 'off') : <span className="cfg-note">–</span>;
const ask = (q: string) => { const r = window.prompt(q); return r && r.trim().length >= 5 ? r.trim() : null; };
const STAGES = ['IDEA', 'DRAFT', 'RESEARCH', 'VALIDATED', 'PAPER', 'PILOT', 'LIVE', 'PAUSED', 'RETIRED'];

function useSimple(): [boolean, (v: boolean) => void] {
  const [simple, set] = useState(() => { try { return localStorage.getItem('si-simple') !== '0'; } catch { return true; } });
  return [simple, (v: boolean) => { set(v); try { localStorage.setItem('si-simple', v ? '1' : '0'); } catch { /* per-viewer convenience only */ } }];
}

// 1.32.0: a fixed strategy (the Studio passes the one it has open) hides the picker; standalone screens keep it.
function useStrategyPick(fixed?: string): [string, (id: string) => void, Row[]] {
  const [d] = useData<Row>(fixed ? null : `${SI}/cases`, 0);
  const [id, setId] = useState(() => { try { return new URL(window.location.href).searchParams.get('si_strategy') ?? ''; } catch { return ''; } });
  const items: Row[] = d?.items ?? [];
  useEffect(() => { if (!fixed && !id && items.length) setId(items[0].strategy_id); }, [id, items.length, fixed]);
  return [fixed ?? id, setId, items];
}

function StrategyPicker({ id, setId, items }: { id: string; setId: (id: string) => void; items: Row[] }) {
  if (!items.length) return null;
  return <label>Strategy <select aria-label="Strategy case" value={id} onChange={e => setId(e.target.value)}>
    {items.map(c => <option key={c.strategy_id} value={c.strategy_id}>{c.code} · {c.stage.toLowerCase()}</option>)}</select></label>;
}

/* ---------- Cockpit ---------- */

export function StrategyCockpit({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>(`${SI}/cases`, 20_000);
  const [stage, setStage] = useState(''), [simple, setSimple] = useSimple();
  const items: Row[] = (d?.items ?? []).filter((c: Row) => !stage || c.stage === stage);
  const all: Row[] = d?.items ?? [];
  const count = (s: string) => all.filter(c => c.stage === s).length;
  return <section className="intel"><Msg error={error} />
    <div className="intel-bar"><label>Stage <select value={stage} onChange={e => setStage(e.target.value)}><option value="">All</option>{STAGES.map(s => <option key={s}>{s}</option>)}</select></label>
      <label><input type="checkbox" checked={!simple} onChange={e => setSimple(!e.target.checked)} /> Pro columns</label>
      <button onClick={() => openStudio(undefined, 'flow-watch', undefined, 'health')}>Health & decay</button><button onClick={reload}>Refresh</button></div>
    <Kpis items={[['Strategies', all.length], ['Research', count('RESEARCH') + count('DRAFT') + count('IDEA')], ['Validated', count('VALIDATED')],
      ['Paper', count('PAPER')], ['Pilot', count('PILOT'), '', count('PILOT') ? 'warn' : ''], ['Live', count('LIVE')],
      ['Decaying', all.filter(c => c.decay === 'DECAY').length, 'Edge decay against the backtest', all.some(c => c.decay === 'DECAY') ? 'warn' : ''],
      ['Ready for Pilot', all.filter(c => c.readiness?.state === 'READY_FOR_PILOT').length, 'The Paper record of the exact candidate passes gate G4'],
      ['Review paper', all.filter(c => c.readiness?.state === 'REVIEW_PAPER').length, 'A measured Paper result fails: loss after costs, decay or low health',
        all.some(c => c.readiness?.state === 'REVIEW_PAPER') ? 'warn' : ''],
      ['Records differ', all.filter(c => c.stage_mismatch).length, 'The case stage differs from what deployments and versions show; each row says what differs']]} />
    {d?.runs && <p className={`ready-line ${!d.runs.active && d.runs.paused ? 'warn' : ''}`} role="status" aria-label="Runs">{d.runs.text}</p>}
    <table className="cfg-table compact intel-table"><thead><tr><th>Strategy</th><th>Stage</th><th>Readiness</th><th>Mode</th><th>Gates</th><th>Health</th><th>Decay</th><th>P&amp;L today</th>
      {!simple && <><th>Records show</th><th>Owner</th><th>Algo type</th><th>Updated</th></>}<th>Next step</th></tr></thead>
      <tbody>{items.map(c => <tr key={c.strategy_id}><td><b>{c.code}</b> <small>{c.name}</small></td><td>{stagePill(c.stage)}</td><td><ReadyPill r={c.readiness} /></td><td>{String(c.mode_effective ?? c.mode ?? '').toLowerCase()}</td>
        <td><GatePills states={c.gate_states} /></td>
        <td title="Operational health: data, signals, refusals, slippage, decay. It has no profit input.">{c.health ?? '–'}{c.health != null && c.health_at ? <small> · {ago(c.health_at)}</small> : null}</td><td>{decayPill(c.decay)}</td><td className={Number(c.pnl_today) >= 0 ? 'up' : 'down'}>{c.pnl_today != null ? num(c.pnl_today, 2) : '–'}</td>
        {!simple && <><td>{c.stage_mismatch ? <span className="cfg-pill warn" title={c.records_differ?.text}>{String(c.observed_stage).toLowerCase()}</span> : '='}{c.records_differ ? <small> {c.records_differ.text}</small> : null}</td><td>{c.owner || '–'}</td>
          <td>{c.box_type || '–'}{c.algo_id ? ` · ${c.algo_id}` : ''}</td><td>{ago(c.updated_at)}</td></>}
        <td><small>{c.next_action}</small> <button onClick={() => openStudio('', 'flow-live', c.code, 'gates')}>Open in Studio</button></td></tr>)}
        {d && !items.length && <tr><td colSpan={13} className="cfg-note">No strategies yet: create one in Strategies & evidence or the Strategy Studio.</td></tr>}</tbody></table>
    <p className="cfg-note">Every strategy has one case: its stage, the gates G0–G6 that let it move (each with measured checks and the threshold of its mode), and its history.
      Retail, professional and institutional modes set the thresholds (Strategy intelligence settings). Nothing here trades: deployments and versions still do.</p>
  </section>;
}

/* ---------- Strategy case: idea, gates, move, waive, assistant, history ---------- */

export function StrategyCase({ ctx, strategyId, embedded }: { ctx: Ctx; strategyId?: string; embedded?: boolean }) {
  const [id, setId, items] = useStrategyPick(strategyId);
  const [d, error, reload] = useData<Row>(id ? `${SI}/cases/${id}` : null, 30_000, [id]);
  const [form, setForm] = useState<Row>({}), [reason, setReason] = useState(''), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const [gates, setGates] = useState<Row[] | null>(null), [answer, setAnswer] = useState<Row | null>(null), [question, setQuestion] = useState('');
  useEffect(() => { setForm({}); setGates(null); setAnswer(null); }, [id]);
  const v = (k: string) => form[k] ?? d?.[k] ?? '';
  const act = async (fn: () => Promise<unknown>, done: string) => { setErr(''); setMsg(''); try { await fn(); setMsg(done); reload(); } catch (x) { setErr((x as Error).message); } };
  const save = (e: FormEvent) => { e.preventDefault();
    const body: Row = { ...form, reason };
    if (typeof body.allowed_regimes === 'string') body.allowed_regimes = body.allowed_regimes.split(',').map((s: string) => s.trim()).filter(Boolean);
    if (typeof body.tags === 'string') body.tags = body.tags.split(',').map((s: string) => s.trim()).filter(Boolean);
    void act(() => api(`${SI}/cases/${id}`, 'PUT', body), 'Saved.').then(() => { setForm({}); setReason(''); }); };
  const evaluate = () => void act(async () => setGates((await api(`${SI}/cases/${id}/gates`, 'POST')).items), 'Gates evaluated.');
  const move = (to: string) => { const r = ask(`Move ${d?.code} from ${d?.stage} to ${to}? Reason:`); if (r) void act(() => api(`${SI}/cases/${id}/move`, 'POST', { to_stage: to, reason: r }), `Moved to ${to}.`); };
  const waive = (gate: string) => { const r = window.prompt(`Waive ${gate} for how many days? (then the reason)`, '14'); if (!r) return; const why = ask(`Reason to waive ${gate} (at least 10 characters):`); if (!why) return;
    void act(() => api(`${SI}/cases/${id}/waive`, 'POST', { gate, days: Number(r), reason: why }), `${gate} waived.`); };
  const assistant = () => void act(async () => setAnswer(await api(`${SI}/cases/${id}/assistant`, 'POST', { question })), '');
  const [cand, setCand] = useState<Row>({});
  useEffect(() => { setCand({}); }, [id]);
  const nameCandidate = (e: FormEvent) => { e.preventDefault();
    void act(() => api(`${SI}/cases/${id}/candidate`, 'POST', { version_id: (cand.version_id ?? d?.candidate_version_id) || null,
      paper_deployment_id: (cand.paper_deployment_id ?? d?.paper_deployment_id) || null, reason: cand.reason }), 'Candidate recorded.').then(() => setCand({})); };
  const stored: Record<string, Row> = Object.fromEntries((gates ?? d?.gates ?? []).map((g: Row) => [g.gate, g]));
  const states: Record<string, Row> = d?.gate_states ?? {};
  // 1.49.0: all seven gates are always listed with their state; a gate that was never evaluated says so
  const shown: Row[] = d ? ['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6'].map(g => ({ gate: g, name: states[g]?.name, ...(stored[g] ?? {}), st: gates ? null : states[g] })) : [];
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <div className="intel-bar"><StrategyPicker id={id} setId={setId} items={items} />
      {d && <span>{stagePill(d.stage)} {d.stage !== d.observed_stage && <small className="cfg-note" title={d.records_differ?.text}>records show {String(d.observed_stage).toLowerCase()}</small>}</span>}
      {d && <>
        {ctx.may('POST', '/api/strategy-intel/cases/{strategy_id}/gates', ctx.canOps || ctx.canRisk) && <button onClick={evaluate}>Evaluate gates</button>}
        {ctx.may('POST', '/api/strategy-intel/cases/{strategy_id}/move', ctx.canOps || ctx.canRisk) && <select aria-label="Move to stage" value="" onChange={e => e.target.value && move(e.target.value)}><option value="">Move to…</option>{STAGES.filter(s => s !== d.stage).map(s => <option key={s}>{s}</option>)}</select>}</>}</div>
    {d && <>
      <ReadinessPanel r={d.readiness} />
      {ctx.may('POST', '/api/strategy-intel/cases/{strategy_id}/candidate', ctx.canOps || ctx.canRisk) && <form className="intel-bar" aria-label="Candidate" onSubmit={nameCandidate}>
        <label>Candidate version <select aria-label="Candidate version" value={cand.version_id ?? d.candidate_version_id ?? ''} onChange={e => setCand({ ...cand, version_id: e.target.value, paper_deployment_id: '' })}>
          <option value="">By rule (research: latest version · promotion: latest approved)</option>
          {(d.versions ?? []).filter((x: Row) => x.state !== 'RETIRED').map((x: Row) => <option key={x.id} value={x.id}>v{x.number} · {String(x.state).toLowerCase()}</option>)}</select></label>
        <label>Paper record <select aria-label="Paper record" value={cand.paper_deployment_id ?? d.paper_deployment_id ?? ''} onChange={e => setCand({ ...cand, paper_deployment_id: e.target.value })}>
          <option value="">By rule (the only activated Paper run of the candidate)</option>
          {(d.paper_runs ?? []).map((x: Row) => <option key={x.deployment_id} value={x.deployment_id}>v{x.version_number} · {x.name} · {String(x.status).toLowerCase()}</option>)}</select></label>
        <input aria-label="Reason for the candidate" placeholder="Reason (at least 5 characters)" minLength={5} required value={cand.reason ?? ''} onChange={e => setCand({ ...cand, reason: e.target.value })} />
        <button disabled={String(cand.reason ?? '').trim().length < 5}>Record candidate</button></form>}
      <h4>Gates</h4>
      <table className="cfg-table compact"><thead><tr><th>Gate</th><th>State</th><th>Checks</th><th>Mode</th><th>When</th><th></th></tr></thead>
        <tbody>{shown.map((g: Row) => { const st: Row | null = g.st; const state = st ? st.state : g.passed ? 'PASSED' : g.waived ? 'WAIVED' : 'FAILED';
          return <tr key={g.gate}><td>{g.gate} {g.name ? <small>{g.name}</small> : null}</td>
          <td>{pill(GATE_WORD[state] ?? state, state === 'PASSED' ? 'ok' : state === 'FAILED' ? 'live' : state === 'NEVER' ? 'off' : 'warn')}{st && state !== 'NEVER' ? <div><small>{st.text}</small></div> : null}</td>
          <td>{state === 'NEVER' ? <small>Never evaluated: press Evaluate gates.</small> : (g.checks ?? []).map((c: Row) => <div key={c.name}><span className={c.kind === 'INFO' ? '' : c.passed ? 'up' : 'down'}>{c.kind === 'INFO' ? 'ⓘ' : c.passed ? '✓' : '✗'}</span> {c.name}{c.value != null ? `: ${c.value}` : ''}
            {c.threshold != null ? <small> (needs {c.threshold})</small> : null} <small>{c.detail}</small></div>)}</td>
          <td>{String(g.mode ?? '').toLowerCase()}</td><td>{g.at ? ago(g.at) : st ? '–' : 'now'}</td>
          <td>{ctx.may('POST', '/api/strategy-intel/cases/{strategy_id}/waive', ctx.canRisk) && state !== 'PASSED' && g.gate !== 'G6' && <button onClick={() => waive(g.gate)}>Waive…</button>}</td></tr>; })}</tbody></table>
      <form className="cfg-form" onSubmit={save} aria-label="Strategy case"><h4>The idea and its rules</h4>
        <label>Hypothesis (why it should make money) <textarea value={v('hypothesis')} onChange={e => setForm({ ...form, hypothesis: e.target.value })} rows={2} /></label>
        <label>Expected regime <input value={v('expected_regime')} onChange={e => setForm({ ...form, expected_regime: e.target.value })} /></label>
        <label>Failure condition (what proves it wrong) <input value={v('failure_condition')} onChange={e => setForm({ ...form, failure_condition: e.target.value })} /></label>
        <label>Owner <input value={v('owner')} onChange={e => setForm({ ...form, owner: e.target.value })} /></label>
        <label>Mode <select value={v('mode')} onChange={e => setForm({ ...form, mode: e.target.value })}><option value="">desk default</option><option>RETAIL</option><option>PROFESSIONAL</option><option>INSTITUTIONAL</option></select></label>
        <label>Algo type (SEBI) <select value={v('box_type')} onChange={e => setForm({ ...form, box_type: e.target.value })}><option value="">not set</option><option>WHITE</option><option>BLACK</option></select></label>
        <label>Exchange algo ID <input value={v('algo_id')} onChange={e => setForm({ ...form, algo_id: e.target.value })} /></label>
        <label>Allowed regimes (comma: TREND_UP|NORMAL, RANGE|*) <input value={Array.isArray(v('allowed_regimes')) ? v('allowed_regimes').join(', ') : v('allowed_regimes')}
          onChange={e => setForm({ ...form, allowed_regimes: e.target.value })} /></label>
        <label>Tags <input value={Array.isArray(v('tags')) ? v('tags').join(', ') : v('tags')} onChange={e => setForm({ ...form, tags: e.target.value })} /></label>
        <label>Reason <input value={reason} onChange={e => setReason(e.target.value)} minLength={5} required /></label>
        <button disabled={!Object.keys(form).length || reason.trim().length < 5}>Save</button></form>
      <h4>Assistant</h4>
      <div className="intel-bar"><input aria-label="Ask about this strategy" value={question} onChange={e => setQuestion(e.target.value)} placeholder="Ask (optional): what should I check next?" style={{ minWidth: 320 }} />
        <button onClick={assistant}>Explain</button></div>
      {answer && <div className="cfg-note"><p>{answer.text}</p>{answer.ai_text && <p><b>AI analyst</b> ({answer.ai_model}): {answer.ai_text}</p>}
        {!!answer.ai_risks?.length && <p>Risks: {answer.ai_risks.join('; ')}</p>}{answer.ai && <p><small>{answer.ai}</small></p>}<small>The assistant drafts; it changes nothing.</small></div>}
      {!embedded && <><h4>Versions</h4>
      <table className="cfg-table compact"><thead><tr><th>Version</th><th>State</th><th>Rule</th><th>Definition</th><th>Approved by</th><th>Approval record</th></tr></thead>
        <tbody>{(d.versions ?? []).map((x: Row) => <tr key={x.id}><td>v{x.number}</td><td>{pill(x.state)}</td><td>{x.algorithm}</td><td><small>{x.definition_kind} {String(x.definition_hash ?? '').slice(0, 10)}</small></td>
          <td>{x.approved_by ? `${x.approved_by} · ${when(x.approved_at)}` : '–'}</td><td><small>{x.approval_record ?? '–'}</small></td></tr>)}</tbody></table></>}
      <h4>History</h4>
      <table className="cfg-table compact"><tbody>{(d.history ?? []).map((e: Row) => <tr key={e.id}><td>{when(e.at)}</td><td>{pill(e.kind)}</td>
        <td>{e.from_stage ? `${e.from_stage} → ${e.to_stage}` : e.to_stage ?? ''}{e.gate ? ` ${e.gate}` : ''}</td><td>{e.actor}</td><td>{e.reason}</td></tr>)}</tbody></table>
    </>}
  </section>;
}

/* ---------- Research: robustness, regime, capacity ---------- */

function BacktestPick({ backtests, bt, setBt }: { backtests: Row[]; bt: string; setBt: (v: string) => void }) {
  return <label>Backtest <select aria-label="Backtest" value={bt} onChange={e => setBt(e.target.value)}><option value="">— choose —</option>
    {backtests.map(b => <option key={b.id} value={b.id}>{b.broker_symbol} {b.timeframe} · {String(b.range_from).slice(0, 10)}→{String(b.range_to).slice(0, 10)} · {b.metrics?.trades} trades · net {b.metrics?.net_pnl}</option>)}</select></label>;
}

export function StrategyResearch({ ctx, kind, strategyId }: { ctx: Ctx; kind: 'robustness' | 'regime' | 'capacity'; strategyId?: string }) {
  const [id, setId, items] = useStrategyPick(strategyId);
  const [d] = useData<Row>(id ? `${SI}/cases/${id}` : null, 0, [id]);
  const [bt, setBt] = useState(''), [res, setRes] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const last = (d?.runs ?? []).find((r: Row) => r.kind === kind.toUpperCase());
  const shown = res ?? last?.result ?? null;
  const run = async () => { setErr(''); setBusy(true);
    try { setRes(await api(kind === 'capacity' ? `${SI}/research/capacity/${id}` : `${SI}/research/${kind}/${bt}`, 'POST')); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  return <section className="intel"><Msg error={err} />
    <div className="intel-bar"><StrategyPicker id={id} setId={setId} items={items} />
      {kind !== 'capacity' && <BacktestPick backtests={d?.backtests ?? []} bt={bt} setBt={setBt} />}
      {(ctx.canOps || ctx.canRisk) && <button disabled={busy || (kind !== 'capacity' && !bt)} onClick={() => void run()}>{busy ? 'Running…' : 'Run'}</button>}
      {last && !res && <small className="cfg-note">last run {ago(last.created_at)} by {last.created_by}</small>}</div>
    {kind === 'robustness' && <p className="cfg-note">Does the result survive? Trade-order resampling (Monte Carlo), noise on prices, doubled costs, ±% on every parameter, walk-forward
      efficiency, probability of overfitting and the deflated Sharpe — one score of 0–100 with each part, replayed in memory (not counted as extra trials).</p>}
    {kind === 'regime' && <p className="cfg-note">Where does it make money? Each trade placed in its market regime (trend × volatility), session and event window. Cells with enough
      trades and a positive average are proposed as the allowed regimes (set them on the case; the live check refuses or warns by mode).</p>}
    {kind === 'capacity' && <p className="cfg-note">How big can it get? Slippage paid against size (own fills), the order book's cost for larger sizes, and the cost per trade at which
      the average backtest trade breaks even.</p>}
    {shown && kind === 'robustness' && <>
      <Kpis items={[['Score', `${shown.score} / 100`, '', Number(shown.score) < 50 ? 'warn' : ''], ['Years of data', shown.data_years ?? '–'],
        ['Years needed', shown.min_backtest_years ?? '–', 'Minimum backtest length for this Sharpe and number of tries', shown.enough_history === false ? 'warn' : ''],
        ['Not measured', (shown.missing ?? []).join(', ') || 'none']]} />
      <table className="cfg-table compact"><thead><tr><th>Part</th><th>Score</th><th>Detail</th></tr></thead>
        <tbody>{Object.entries(shown.parts ?? {}).map(([k, p]: [string, any]) => <tr key={k}><td>{k}</td><td>{p?.score ?? '–'}</td>
          <td><small>{Object.entries(p ?? {}).filter(([x]) => !['score', 'variants', 'paths'].includes(x)).map(([x, y]) => `${x} ${typeof y === 'object' ? JSON.stringify(y) : y}`).join(' · ')}</small></td></tr>)}</tbody></table>
      <p className="cfg-note">{shown.note}</p></>}
    {shown && kind === 'regime' && <>
      <table className="cfg-table compact"><thead><tr><th>Cell</th><th>Trades</th><th>Win %</th><th>Avg</th><th>P&amp;L</th><th>Bars %</th></tr></thead>
        <tbody>{(shown.cells ?? []).map((c: Row) => <tr key={c.cell}><td>{c.cell}</td><td>{c.trades}</td><td>{c.win_rate}</td><td className={Number(c.avg) >= 0 ? 'up' : 'down'}>{c.avg}</td><td>{c.pnl}</td><td>{c.bars_share_pct ?? ''}</td></tr>)}</tbody></table>
      <p className="cfg-note">Proposed allowed: <b>{(shown.proposed_allowed ?? []).join(', ') || 'none'}</b>{shown.too_few_trades?.length ? ` · too few trades: ${shown.too_few_trades.join(', ')}` : ''}. {shown.note}</p></>}
    {shown && kind === 'capacity' && <>
      {shown.break_even && <Kpis items={[['Average trade', shown.break_even.avg_trade], ['Extra cost to break even', `${shown.break_even.extra_cost_bps_to_break_even} bps`]]} />}
      <table className="cfg-table compact"><thead><tr><th>Instrument</th><th>Own fills</th><th>Slippage by size</th><th>Book walk (size × → bps)</th></tr></thead>
        <tbody>{(shown.per_instrument ?? []).map((x: Row) => <tr key={x.symbol}><td>{x.symbol}</td><td>{x.fills}</td>
          <td><small>{Object.entries(x.slippage_by_size ?? {}).map(([k, v]) => `${k}: ${v}`).join(' · ') || '–'}</small></td>
          <td><small>{(x.depth_walk ?? []).map((w: Row) => `${w.size_x}× ${w.slippage_bps} bps${w.unfilled ? ' (book too thin)' : ''}`).join(' · ') || 'no depth'}</small></td></tr>)}</tbody></table>
      <p className="cfg-note">{shown.note}</p></>}
  </section>;
}

export function StrategyResearchLog({ strategyId }: { strategyId?: string } = {}) {
  const [id, setId, items] = useStrategyPick(strategyId);
  const [all, setAll] = useState(false);
  const [d, error] = useData<Row>(`${SI}/research/log${all || !id ? '' : `?strategy_id=${id}`}`, 30_000, [id, all]);
  return <section className="intel"><Msg error={error} />
    <div className="intel-bar"><StrategyPicker id={id} setId={setId} items={items} /><label><input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} /> every strategy</label></div>
    <p className="cfg-note">Every test ever run — backtests, optimisations, campaigns, scans, validations and robustness / regime / capacity runs — so the number of tries behind a
      result is visible (the deflated Sharpe counts them).</p>
    <table className="cfg-table compact"><thead><tr><th>When</th><th>Kind</th><th>Strategy</th><th>What</th><th>By</th></tr></thead>
      <tbody>{(d?.items ?? []).map((r: Row) => <tr key={`${r.kind}${r.id}`}><td>{when(r.at)}</td><td>{pill(r.kind)}</td><td>{r.strategy}</td><td><small>{r.what} {r.headline}</small></td><td>{r.by}</td></tr>)}</tbody></table>
  </section>;
}

export function StrategyLeaderboard() {
  const [d, error] = useData<Row>(`${SI}/research/leaderboard`, 60_000);
  return <section className="intel"><Msg error={error} />
    <p className="cfg-note">Strategies ranked on evidence, with admission tests (WorldQuant-style): enough trades, profit after costs, robustness, and not a copy of what already
      runs (correlation of daily results with live strategies).</p>
    <table className="cfg-table compact"><thead><tr><th>#</th><th>Strategy</th><th>Stage</th><th>Source</th><th>Trades</th><th>Net</th><th>Sharpe</th><th>DSR</th><th>Robustness</th><th>Max corr. to live</th><th>Admission</th></tr></thead>
      <tbody>{(d?.items ?? []).map((r: Row, i: number) => <tr key={r.backtest_id}><td>{i + 1}</td><td>{r.strategy} v{r.version}</td><td>{stagePill(r.stage ?? '')}</td><td>{r.symbol} {r.timeframe}</td><td>{r.trades ?? '–'}</td>
        <td>{r.net_pnl ?? '–'}</td><td>{r.sharpe ?? '–'}</td><td>{r.dsr ?? '–'}</td><td>{r.robustness ?? '–'}</td><td>{r.max_corr_to_live ?? '–'}</td>
        <td>{r.admitted ? pill('admitted', 'ok') : null} {Object.entries(r.tests ?? {}).filter(([, ok]) => !ok).map(([n]) => <span key={n} className="cfg-pill live">{n.replace('_', ' ')}</span>)}</td></tr>)}
        {d && !(d.items ?? []).length && <tr><td colSpan={11} className="cfg-note">No backtests of strategy versions yet.</td></tr>}</tbody></table>
    <p className="cfg-note">Thresholds of the {String(d?.mode ?? '').toLowerCase()} mode.</p>
  </section>;
}

/* ---------- Options structures ---------- */

export function StrategyOptions() {
  const [cat] = useData<Row>(`${SI}/options/catalogue`, 0);
  const [f, setF] = useState<Row>({ underlying: 'NIFTY', structure: 'IRON_CONDOR', forward: '', vol_pct: '', strike_step: '50', width_steps: 2, wing_steps: 4, expiry_days: 7, far_expiry_days: 35, lots: 1, lot_size: '75' });
  const [res, setRes] = useState<Row | null>(null), [err, setErr] = useState('');
  const preview = async (e: FormEvent) => { e.preventDefault(); setErr('');
    const body: Row = { ...f }; for (const k of ['forward', 'vol_pct']) if (!body[k]) delete body[k];
    if (body.structure !== 'CUSTOM') delete body.legs; else body.legs = JSON.parse(body.legs || '[]');
    try { setRes(await api(`${SI}/options/preview`, 'POST', body)); } catch (x) { setErr((x as Error).message); } };
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const pay: Row[] = res?.payoff ?? [];
  const lo = Math.min(...pay.map(p => Number(p.pnl)), 0), hi = Math.max(...pay.map(p => Number(p.pnl)), 0);
  return <section className="intel"><Msg error={err} />
    <form className="cfg-form" onSubmit={preview} aria-label="Options structure"><h4>Structure</h4>
      <label>Underlying <input value={f.underlying} onChange={set('underlying')} /></label>
      <label>Structure <select value={f.structure} onChange={set('structure')}>{(cat?.items ?? []).map((c: Row) => <option key={c.code} value={c.code}>{c.code.toLowerCase().replace(/_/g, ' ')}</option>)}</select></label>
      <label>Forward (empty = option chain) <input value={f.forward} onChange={set('forward')} /></label><label>Volatility % (empty = chain ATM IV) <input value={f.vol_pct} onChange={set('vol_pct')} /></label>
      <label>Strike step <input value={f.strike_step} onChange={set('strike_step')} /></label><label>Width (steps) <input type="number" value={f.width_steps} onChange={e => setF({ ...f, width_steps: Number(e.target.value) })} /></label>
      <label>Wings (steps) <input type="number" value={f.wing_steps} onChange={e => setF({ ...f, wing_steps: Number(e.target.value) })} /></label>
      <label>Expiry (days) <input type="number" value={f.expiry_days} onChange={e => setF({ ...f, expiry_days: Number(e.target.value) })} /></label>
      <label>Far expiry (days) <input type="number" value={f.far_expiry_days} onChange={e => setF({ ...f, far_expiry_days: Number(e.target.value) })} /></label>
      <label>Lots <input type="number" min={1} value={f.lots} onChange={e => setF({ ...f, lots: Number(e.target.value) })} /></label><label>Lot size <input value={f.lot_size} onChange={set('lot_size')} /></label>
      {f.structure === 'CUSTOM' && <label>Legs (JSON) <textarea rows={3} value={f.legs ?? '[{"kind":"CE","strike":"24000","lots":1,"expiry_days":7}]'} onChange={set('legs')} /></label>}
      <button>Preview</button></form>
    <small className="cfg-note">{(cat?.items ?? []).find((c: Row) => c.code === f.structure)?.description}</small>
    {res && <>
      <Kpis items={[['Net premium', `${res.net_premium} ${res.credit ? '(credit)' : '(debit)'}`], ['Max profit', res.max_profit ?? 'unlimited'], ['Max loss', res.max_loss ?? 'unlimited', '', res.max_loss == null ? 'warn' : ''],
        ['Breakevens', (res.breakevens ?? []).join(' · ') || '–'], ['Margin (SPAN-style)', money(res.margin?.total, 'INR')], ['ATM', res.atm], ['Vol', `${res.vol_pct}%`]]} />
      <svg viewBox="0 0 400 120" style={{ width: '100%', maxWidth: 640, height: 140 }} aria-label="Payoff at expiry">
        <line x1="0" x2="400" y1={120 * hi / ((hi - lo) || 1)} y2={120 * hi / ((hi - lo) || 1)} stroke="currentColor" strokeOpacity="0.3" />
        <polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={pay.map((p, i) => `${(i / Math.max(1, pay.length - 1)) * 400},${120 * (hi - Number(p.pnl)) / ((hi - lo) || 1)}`).join(' ')} /></svg>
      <table className="cfg-table compact"><thead><tr><th>Side</th><th>Kind</th><th>Strike</th><th>Lots</th><th>Expiry</th><th>Price</th></tr></thead>
        <tbody>{res.legs.map((l: Row, i: number) => <tr key={i}><td>{l.side}</td><td>{l.kind}</td><td>{l.strike ?? '–'}</td><td>{l.lots}</td><td>{l.expiry_days} d</td><td>{l.price}</td></tr>)}</tbody></table>
      <p className="cfg-note">{res.note}</p></>}
  </section>;
}

/* ---------- Live: health & decay, decisions & why ---------- */

export function StrategyLive({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>(`${SI}/live`, 20_000);
  const [mon] = useData<Row>(`${SI}/monitor`, 30_000);
  const [err, setErr] = useState('');
  const run = async () => { try { await api(`${SI}/monitor/run`, 'POST'); reload(); } catch (x) { setErr((x as Error).message); } };
  return <section className="intel"><Msg error={error || err} />
    <div className="intel-bar"><span>Monitor {pill(mon?.status ?? '…', mon?.status === 'OK' ? 'ok' : 'warn')} {mon?.last ? <small>{ago(mon.last.at)} · {mon.last.deployments} deployments</small> : null}</span>
      {(ctx.canOps || ctx.canRisk) && <button onClick={() => void run()}>Measure now</button>}</div>
    <table className="cfg-table compact intel-table"><thead><tr><th>Strategy</th><th>Instrument</th><th>Account</th><th>Mode</th><th>Health</th><th>Parts</th><th>Decay</th><th>Since</th><th>Trades</th><th>Live vs backtest</th><th>Updated</th></tr></thead>
      <tbody>{(d?.items ?? []).map((m: Row) => <tr key={m.deployment_id}><td>{m.code}</td><td>{m.symbol}</td><td>{m.account_code}</td><td>{String(m.mode).toLowerCase()}{m.pilot ? ' · pilot' : ''}</td>
        <td className={m.health < 60 ? 'down' : ''}>{m.health}</td><td><small>{Object.entries(m.health_parts ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ')}</small></td>
        <td>{decayPill(m.decay)}</td><td>{m.decay_since ? ago(m.decay_since) : ''}</td><td>{m.trades}</td><td><small>{m.shortfall?.detail ?? '–'}</small></td><td>{ago(m.updated_at)}</td></tr>)}
        {d && !(d.items ?? []).length && <tr><td colSpan={11} className="cfg-note">No running deployment measured yet.</td></tr>}</tbody></table>
    <p className="cfg-note">Health (0–100) weighs data freshness, signals arriving, risk refusals, slippage against the backtest's average trade, and edge decay (a sequential CUSUM test on
      results per lot against the evidence backtest). On decay the mode acts: retail pauses the deployment, professional notifies, institutional opens a risk case. Re-validation and
      retirement are proposed in the case history; a person decides.</p>
  </section>;
}

export function StrategyWhy() {
  const [deps] = useData<Row>('config/deployments', 0);
  const [dep, setDep] = useState('');
  const [tr, error] = useData<Row>(dep ? `${SI}/traces/${dep}` : null, 15_000, [dep]);
  const [cx] = useData<Row>(dep ? `${SI}/context/${dep}` : null, 30_000, [dep]);
  return <section className="intel"><Msg error={error} />
    <div className="intel-bar"><label>Deployment <select aria-label="Deployment" value={dep} onChange={e => setDep(e.target.value)}><option value="">— choose —</option>
      {(deps?.items ?? []).map((d: Row) => <option key={d.id} value={d.id}>{d.strategy_code} · {d.instrument_symbol} · {d.account_code} ({String(d.status).toLowerCase()})</option>)}</select></label></div>
    {tr && <><p><b>{tr.answer}</b></p>
      {tr.nearest_miss && <p className="cfg-note">Nearest miss: {when(tr.nearest_miss.at)} at the {tr.nearest_miss.stage} stage — {(tr.nearest_miss.reasons ?? []).join('; ')}</p>}
      <p className="cfg-note">{Object.entries(tr.counts ?? {}).map(([k, v]) => `${k.toLowerCase().replace(':', ' at ')} ${v}`).join(' · ')}</p></>}
    {cx && <><h4>Market context now</h4>
      <Kpis items={[['Regime', cx.regime ? `${cx.regime.trend} · ${cx.regime.vol}` : 'unknown'], ['Session', cx.session_open == null ? '–' : cx.session_open ? 'open' : 'closed'],
        ['Spread', cx.spread_bps ? `${cx.spread_bps} bps` : '–'], ['Data age', cx.data_age_s != null ? `${cx.data_age_s} s` : '–', '', Number(cx.data_age_s) > 120 ? 'warn' : ''],
        ['Depth', cx.depth ? `${cx.depth.bid_levels}/${cx.depth.ask_levels} levels` : 'none'], ['Option chain', cx.option_chain ? `IV ${cx.option_chain.atm_iv ?? '–'} · PCR ${cx.option_chain.pcr ?? '–'}` : '–']]} /></>}
    {tr && <table className="cfg-table compact"><thead><tr><th>When</th><th>Outcome</th><th>Stage</th><th>Target</th><th>Held</th><th>Wanted</th><th>Reasons</th><th>Inputs</th></tr></thead>
      <tbody>{(tr.items ?? []).map((t: Row) => <tr key={t.id}><td>{when(t.at)}</td><td>{pill(t.outcome, t.outcome === 'ORDERED' ? 'ok' : t.outcome === 'REFUSED' ? 'live' : 'off')}</td><td>{t.stage}</td>
        <td>{t.target}</td><td>{num(t.current_qty, 4)}</td><td>{t.target_qty != null ? num(t.target_qty, 4) : '–'}</td><td><small>{(t.reasons ?? []).join('; ')}</small></td>
        <td><small>{Object.entries(t.context ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ')}</small></td></tr>)}</tbody></table>}
  </section>;
}

/* ---------- Champion / challenger and the strategy portfolio ---------- */

export function StrategyChallengers({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>(`${SI}/challengers`, 30_000);
  const [deps] = useData<Row>('config/deployments', 0);
  const [champ, setChamp] = useState(''), [chal, setChal] = useState(''), [reason, setReason] = useState(''), [err, setErr] = useState(''), [res, setRes] = useState<Row | null>(null);
  const champion = (deps?.items ?? []).find((x: Row) => x.id === champ);
  const [vers] = useData<Row>(champion ? `config/strategies/${champion.strategy_id}/versions` : null, 0, [champion?.strategy_id]);
  const start = async (e: FormEvent) => { e.preventDefault(); setErr('');
    try { await api(`${SI}/challengers`, 'POST', { champion_deployment_id: champ, challenger_version_id: chal, reason }); setReason(''); reload(); } catch (x) { setErr((x as Error).message); } };
  const evaluate = async (id: string) => { setErr(''); try { setRes(await api(`${SI}/challengers/${id}/evaluate`, 'POST')); reload(); } catch (x) { setErr((x as Error).message); } };
  const end = async (id: string, outcome: string) => { const r = ask(`${outcome.toLowerCase()} this challenger? Reason:`); if (!r) return;
    try { await api(`${SI}/challengers/${id}/end`, 'POST', { outcome, reason: r }); reload(); } catch (x) { setErr((x as Error).message); } };
  return <section className="intel"><Msg error={error || err} />
    <p className="cfg-note">A challenger version runs live beside the champion as a shadow run (same instrument and account, every decision recorded, never ordered), and is also
      replayed on the champion's own data since it started. It is compared on net, Sharpe, hit rate and profit factor without a worse drawdown, and on the live signals' result;
      a challenger that is not better live is not proposed. Promotion stays the owner's: approve the challenger version and change the deployment.</p>
    <table className="cfg-table compact"><thead><tr><th>Strategy</th><th>Instrument</th><th>Champion</th><th>Challenger</th><th>Status</th><th>Better on</th><th>Started</th><th></th></tr></thead>
      <tbody>{(d?.items ?? []).map((c: Row) => <tr key={c.id}><td>{c.code}</td><td>{c.symbol}</td><td>v{c.champion_number}</td><td>v{c.challenger_number}</td><td>{pill(c.status, c.status === 'PROMOTE' ? 'ok' : '')}</td>
        <td>{(c.result?.better_on ?? []).join(', ') || '–'}</td><td>{ago(c.started_at)}</td>
        <td>{(ctx.canOps || ctx.canRisk) && ['RUNNING', 'PROMOTE'].includes(c.status) && <><button onClick={() => void evaluate(c.id)}>Evaluate</button>
          <button onClick={() => void end(c.id, 'KEEP')}>Keep champion</button><button onClick={() => void end(c.id, 'PROMOTE')}>Mark promoted</button></>}</td></tr>)}</tbody></table>
    {res && <pre className="cfg-note" style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify({ verdict: res.verdict, better_on: res.better_on, live: res.live, champion: res.champion, challenger: res.challenger }, null, 2)}</pre>}
    {(ctx.canOps || ctx.canRisk) && <form className="cfg-form" onSubmit={start} aria-label="Start a challenger"><h4>Start a challenger</h4>
      <label>Champion (running deployment) <select value={champ} onChange={e => setChamp(e.target.value)}><option value="">— choose —</option>
        {(deps?.items ?? []).filter((x: Row) => x.status === 'ACTIVE').map((x: Row) => <option key={x.id} value={x.id}>{x.strategy_code} · {x.instrument_symbol} · {x.account_code}</option>)}</select></label>
      <label>Challenger version <select value={chal} onChange={e => setChal(e.target.value)}><option value="">— choose —</option>
        {(vers?.items ?? []).filter((v: Row) => v.id !== champion?.strategy_version_id)
          .map((v: Row) => <option key={v.id} value={v.id}>v{v.number} · {v.algorithm} ({String(v.state).toLowerCase()})</option>)}</select></label>
      <label>Reason <input value={reason} onChange={e => setReason(e.target.value)} minLength={5} required /></label>
      <button disabled={!champ || !chal || reason.trim().length < 5}>Start</button></form>}
  </section>;
}

export function StrategyPortfolio({ ctx }: { ctx: Ctx }) {
  const [days, setDays] = useState(90);
  const [d, error, reload] = useData<Row>(`${SI}/portfolio?days=${days}`, 60_000, [days]);
  const [method, setMethod] = useState('EQUAL_RISK'), [reason, setReason] = useState(''), [err, setErr] = useState('');
  const propose = async (e: FormEvent) => { e.preventDefault(); setErr(''); try { await api(`${SI}/portfolio/proposals`, 'POST', { method, reason }); setReason(''); reload(); } catch (x) { setErr((x as Error).message); } };
  const decide = async (id: string, approve: boolean) => { const r = ask(`${approve ? 'Approve' : 'Reject'} this allocation? Reason:`); if (!r) return;
    try { await api(`${SI}/portfolio/proposals/${id}/decide`, 'POST', { approve, reason: r }); reload(); } catch (x) { setErr((x as Error).message); } };
  return <section className="intel"><Msg error={error || err} />
    <div className="intel-bar"><label>Look-back (days) <input type="number" min={10} max={1000} value={days} onChange={e => setDays(Number(e.target.value))} /></label>
      <span>Diversification ratio: {Object.entries(d?.diversification_ratio ?? {}).map(([c, v]) => `${c} ${v ?? '–'}`).join(' · ') || '–'}</span></div>
    <table className="cfg-table compact"><thead><tr><th>Strategy</th><th>Instrument</th><th>Account</th><th>Mode</th><th>Weight</th><th>Days</th><th>Net</th><th>Daily vol</th></tr></thead>
      <tbody>{(d?.items ?? []).map((x: Row) => <tr key={x.deployment_id}><td>{x.strategy}</td><td>{x.symbol}</td><td>{x.account}</td><td>{String(x.mode).toLowerCase()}</td><td>{x.weight}</td><td>{x.days}</td>
        <td className={Number(x.net) >= 0 ? 'up' : 'down'}>{money(x.net, x.currency)}</td><td>{x.daily_vol}</td></tr>)}</tbody></table>
    {!!d?.pairs?.length && <><h4>Most correlated pairs</h4><table className="cfg-table compact"><tbody>{d.pairs.slice(0, 10).map((p: Row, i: number) => <tr key={i}><td>{p.a}</td><td>{p.b}</td>
      <td className={Math.abs(Number(p.corr)) > 0.7 ? 'down' : ''}>{p.corr}</td></tr>)}</tbody></table></>}
    {(ctx.canOps || ctx.canRisk) && <form className="cfg-form" onSubmit={propose} aria-label="Propose an allocation"><h4>Propose an allocation</h4>
      <label>Method <select value={method} onChange={e => setMethod(e.target.value)}>{['EQUAL', 'EQUAL_RISK', 'RISK_PARITY', 'KELLY_CAPPED'].map(m => <option key={m}>{m}</option>)}</select></label>
      <label>Reason <input value={reason} onChange={e => setReason(e.target.value)} minLength={5} required /></label><button disabled={reason.trim().length < 5}>Propose</button></form>}
    <h4>Proposals</h4>
    <table className="cfg-table compact"><thead><tr><th>When</th><th>Method</th><th>Weights</th><th>Status</th><th>By</th><th></th></tr></thead>
      <tbody>{(d?.proposals ?? []).map((p: Row) => <tr key={p.id}><td>{when(p.created_at)}</td><td>{p.method}</td>
        <td><small>{(p.weights ?? []).map((w: Row) => `${w.strategy} ${w.symbol} ${w.weight_pct}% → ×${w.applied_weight}`).join(' · ')}</small></td><td>{pill(p.status)}</td><td>{p.proposed_by}{p.decided_by ? ` / ${p.decided_by}` : ''}</td>
        <td>{ctx.canRisk && p.status === 'PROPOSED' && <><button onClick={() => void decide(p.id, true)}>Approve</button><button onClick={() => void decide(p.id, false)}>Reject</button></>}</td></tr>)}</tbody></table>
    <p className="cfg-note">Approving sets each deployment's weight multiplier (audited, on the case history). Raising a real-money deployment needs an approver other than the proposer.</p>
  </section>;
}

/* ---------- Settings ---------- */

export function StrategyIntelSettings({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>(`${SI}/settings`, 0);
  const [text, setText] = useState(''), [reason, setReason] = useState(''), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const current = text || (d ? JSON.stringify(d.values, null, 2) : '');
  const cur: Row = (() => { try { return JSON.parse(current || '{}'); } catch { return d?.values ?? {}; } })();
  const patch = (k: string, val: unknown) => setText(JSON.stringify({ ...cur, [k]: val }, null, 2));
  const save = async (e: FormEvent) => { e.preventDefault(); setErr(''); setMsg('');
    try { await api(`${SI}/settings`, 'PUT', { values: JSON.parse(current), reason }); setMsg('Saved.'); setText(''); setReason(''); reload(); } catch (x) { setErr((x as Error).message); } };
  const modes: string[] = d?.modes ?? ['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL'];
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <form className="cfg-form" onSubmit={save} aria-label="Strategy intelligence settings">
      <label>Desk mode <select value={cur.mode ?? ''} onChange={e => patch('mode', e.target.value)}>{modes.map(m => <option key={m}>{m}</option>)}</select></label>
      {d?.other_policy && <p className="ready-line" aria-label="Two policies"><b>{d.policy_name}:</b> {String(cur.mode ?? '').toLowerCase()} · a separate policy,{' '}
        <b>{d.other_policy.name}:</b> {String(d.other_policy.value).toLowerCase()} ({d.other_policy.where}). Each keeps its own values; changing one does not change the other.</p>}
      <small className="cfg-note">A case can set its own mode. Retail: lighter evidence, automatic pause on decay, no waivers. Professional: full evidence, waivers allowed. Institutional: strictest, four-eyes, live gates enforced.</small>
      <table className="cfg-table compact"><thead><tr><th>Mode</th><th>Min trades</th><th>Min days</th><th>Robustness</th><th title="Days on which the run evaluated a closed bar; paused days do not count">Active paper days</th><th title="Active days at pilot size">Pilot days</th><th title="Closed trades the Paper record needs (0 = none)">Paper closed trades</th><th title="Ticked: an unmeasured edge-decay reading fails gate G4">Decay must be measured</th><th>Enforce live gates</th><th>Regime check</th><th>On decay</th><th>AI assistant</th></tr></thead>
        <tbody>{modes.map(m => { const t = cur.thresholds?.[m] ?? {};
          const setT = (k: string, val: unknown) => patch('thresholds', { ...cur.thresholds, [m]: { ...t, [k]: val } });
          return <tr key={m}><td>{m.toLowerCase()}</td>
            {(['min_trades', 'min_days', 'robustness_min', 'paper_days', 'pilot_days', 'paper_trades'] as const).map(k => <td key={k}><input type="number" min={0} aria-label={`${m} ${k}`} style={{ width: 70 }} value={t[k] ?? 0} onChange={e => setT(k, Number(e.target.value))} /></td>)}
            <td><input type="checkbox" aria-label={`${m} paper_require_decay`} checked={!!t.paper_require_decay} onChange={e => setT('paper_require_decay', e.target.checked)} /></td>
            <td><input type="checkbox" checked={!!cur.enforce_live_gates?.[m]} onChange={e => patch('enforce_live_gates', { ...cur.enforce_live_gates, [m]: e.target.checked })} /></td>
            <td><select value={cur.regime?.check?.[m] ?? 'WARN'} onChange={e => patch('regime', { ...cur.regime, check: { ...cur.regime?.check, [m]: e.target.value } })}><option>OFF</option><option>WARN</option><option>REFUSE</option></select></td>
            <td><select value={cur.decay?.action?.[m] ?? 'NOTIFY'} onChange={e => patch('decay', { ...cur.decay, action: { ...cur.decay?.action, [m]: e.target.value } })}><option>PAUSE</option><option>NOTIFY</option><option>CASE</option></select></td>
            <td><input type="checkbox" checked={!!cur.assistant?.[m]} onChange={e => patch('assistant', { ...cur.assistant, [m]: e.target.checked })} /></td></tr>; })}</tbody></table>
      <label>Monitor every (s) <input type="number" min={10} max={3600} value={cur.monitor_seconds ?? 60} onChange={e => patch('monitor_seconds', Number(e.target.value))} /></label>
      <label>Allocation method <select value={cur.portfolio?.method ?? 'EQUAL_RISK'} onChange={e => patch('portfolio', { ...cur.portfolio, method: e.target.value })}>
        {['EQUAL', 'EQUAL_RISK', 'RISK_PARITY', 'KELLY_CAPPED', 'OWNER'].map(m => <option key={m}>{m}</option>)}</select></label>
      <label>Largest share of one strategy (%) <input type="number" min={5} max={100} value={cur.portfolio?.max_share_pct ?? 40} onChange={e => patch('portfolio', { ...cur.portfolio, max_share_pct: Number(e.target.value) })} /></label>
      <details><summary>All settings (JSON: thresholds per mode incl. PBO / DSR / WFE / correlation, decay CUSUM, health weights, robustness runs, waivers, compliance)</summary>
        <textarea aria-label="Strategy settings JSON" rows={18} value={current} onChange={e => setText(e.target.value)} style={{ width: '100%', fontFamily: 'monospace' }} /></details>
      {ctx.canRisk && <><label>Reason <input value={reason} onChange={e => setReason(e.target.value)} minLength={5} required /></label><button disabled={reason.trim().length < 5}>Save</button></>}
    </form>
  </section>;
}
