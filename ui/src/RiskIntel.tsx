/* Risk intelligence screens (1.28.0): cockpit, utilisation, trading states, playbooks and approvals, limit options,
 * profiles and budgets, what-if, explain, cases, models, concentration, brokers and liquidity, attribution, reports,
 * health and risk settings — the new tabs of the Risk page, beside the existing ones in TradingViews.tsx.
 * Why: risk was a gate you met only when an order was refused. These screens show it continuously (how close each
 * limit is, what state each scope is in, what the response will be) and let a Risk approver act with a reason.
 * Purpose: thin views over /api/trading/risk/... ; every action asks for a reason and the backend audits it.
 * Must never: decide anything itself, hide a reason the backend gave, or act without a reason. */
import { useState, type FormEvent, type ReactNode } from 'react';
import { api } from './Configuration';
import { ago, Kpis, money, Msg, num, pill, Reasons, useData, when, type Ctx, type Row } from './StageShell';

const SCOPES = ['FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER'] as const;
const STATE_CLS: Record<string, string> = { ACTIVE: 'ok', CAUTION: 'demo', REDUCING: 'warn', HALTED: 'live', FLATTEN: 'live' };
const statePill = (s: string) => pill(s, STATE_CLS[s] ?? '');
const ask = (q: string) => { const r = window.prompt(q); return r && r.trim().length >= 5 ? r.trim() : null; };
const levelCls = (p: number) => p >= 100 ? 'down' : p >= 80 ? 'warn' : '';

function useTargets() {
  const [acc] = useData<Row>('config/accounts', 0), [str] = useData<Row>('config/strategies', 0), [ins] = useData<Row>('config/instruments', 0);
  const [dep] = useData<Row>('config/deployments', 0), [desk] = useData<Row>('trading/desks', 0), [prov] = useData<Row>('config/providers', 0);
  const [users] = useData<Row>('admin/users', 0);   // administrators only; others type the id
  return (scope: string): [string, string][] => scope === 'ACCOUNT' ? (acc?.items ?? []).map((a: Row) => [a.id, a.code])
    : scope === 'STRATEGY' ? (str?.items ?? []).map((s: Row) => [s.id, s.code]) : scope === 'INSTRUMENT' ? (ins?.items ?? []).map((i: Row) => [i.id, i.symbol])
    : scope === 'DEPLOYMENT' ? (dep?.items ?? []).map((d: Row) => [d.id, `${d.strategy_code} · ${d.instrument_symbol} · ${d.account_code}`])
    : scope === 'DESK' ? (desk?.items ?? []).map((d: Row) => [d.id, d.name]) : scope === 'BROKER' ? (prov?.items ?? []).map((p: Row) => [p.id, p.name ?? p.code])
    : scope === 'USER' ? (users?.items ?? []).map((u: Row) => [u.id, u.username]) : [];
}

function TargetPicker({ scope, setScope, target, setTarget, scopes = SCOPES }: { scope: string; setScope: (s: string) => void; target: string; setTarget: (t: string) => void; scopes?: readonly string[] }) {
  const list = useTargets()(scope);
  return <>
    <label>Scope <select value={scope} onChange={e => { setScope(e.target.value); setTarget(''); }}>{scopes.map(s => <option key={s} value={s}>{s.toLowerCase()}</option>)}</select></label>
    {scope !== 'FIRM' && (list.length ? <label>Target <select value={target} onChange={e => setTarget(e.target.value)}><option value="">— choose —</option>
      {list.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select></label>
      : <label>Target id <input value={target} onChange={e => setTarget(e.target.value)} placeholder="uuid" /></label>)}
  </>;
}

function Bar({ pct }: { pct: number }) {
  return <span className="ri-bar" title={`${pct}%`}><span className={levelCls(pct)} style={{ width: `${Math.min(100, Math.max(0, pct))}%`, display: 'block', height: 6,
    background: pct >= 100 ? 'var(--down, #c33)' : pct >= 80 ? 'var(--warn, #c90)' : 'var(--ok, #393)' }} /></span>;
}

/* ---------- Cockpit ---------- */

export function RiskCockpit({ ctx }: { ctx: Ctx }) {
  const [mode, setMode] = useState('');
  const [d, error, reload] = useData<Row>(`trading/risk/cockpit${mode ? `?mode=${mode}` : ''}`, 10_000, [mode]);
  const h: Row = d?.headline ?? {};
  return <section className="intel"><Msg error={error} />
    <div className="intel-bar"><label>Book <select value={mode} onChange={e => setMode(e.target.value)}><option value="">All</option><option>PAPER</option><option>BROKER</option></select></label>
      <span>Risk mode {pill(d?.mode ?? '…')}</span>
      <button onClick={() => ctx.open('states')}>Trading states</button><button onClick={() => ctx.open('approvals')}>Approvals</button>
      <button onClick={() => ctx.open('whatif')}>What-if</button><button onClick={reload}>Refresh</button></div>
    <Kpis items={[['Closest to a limit', `${num(h.worst_utilisation_pct, 1)}%`, 'Highest utilisation of any watched limit', Number(h.worst_utilisation_pct) >= 80 ? 'warn' : ''],
      ['Scopes not active', h.states ?? '–', 'Caution, reducing, halted or flattening (kill switches included)'], ['Halted', h.halted ?? '–', '', h.halted ? 'warn' : ''],
      ['Waiting approvals', h.approvals ?? '–', 'Playbook steps waiting for a Risk approver', h.approvals ? 'warn' : ''],
      ['Open cases', h.open_cases ?? '–'], ['Refused today', h.refused_today ?? '–'], ['Monitor', h.monitor ?? '–', 'Risk monitor health', h.monitor === 'OK' ? '' : 'warn']]} />
    <h4>Accounts</h4>
    <table className="cfg-table compact"><thead><tr><th>Account</th><th>Equity</th><th>Today</th><th>Drawdown</th><th>Gross</th><th>Net</th></tr></thead>
      <tbody>{(d?.accounts ?? []).map((a: Row) => <tr key={a.account_id}><td>{a.account}</td><td>{money(a.equity, a.currency)}</td>
        <td className={Number(a.day_pnl) >= 0 ? 'up' : 'down'}>{money(a.day_pnl)}</td><td>{a.drawdown_pct}%</td><td>{money(a.gross)}</td><td>{money(a.net)}</td></tr>)}</tbody></table>
    {!!d?.unvalued?.length && <p className="cfg-error">Not valued (no FX rate): {d.unvalued.map((u: Row) => u.symbol).join(', ')}</p>}
    <h4>Utilisation</h4><UtilTable rows={d?.utilisation ?? []} />
    <h4>States</h4><StateTable rows={d?.states ?? []} ctx={ctx} reload={reload} />
    <h4>Latest risk events</h4><EventList rows={d?.events ?? []} />
  </section>;
}

function UtilTable({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="cfg-note">Nothing measured yet: the monitor fills this for accounts with limits and activity (Risk › Health).</p>;
  return <table className="cfg-table compact"><thead><tr><th>Scope</th><th>For</th><th>Book</th><th>Limit</th><th>Now</th><th>Limit value</th><th>Used</th><th></th><th>Breach in</th><th>At</th></tr></thead>
    <tbody>{rows.map((u: Row) => <tr key={`${u.scope}${u.target_id}${u.mode}${u.kind}`}><td>{String(u.scope ?? 'ACCOUNT').toLowerCase()}</td>
      <td title={u.scope !== 'ACCOUNT' && u.account_id ? 'closest account to the limit' : undefined}>{u.target_name ?? u.account ?? u.target_id}{u.scope !== 'ACCOUNT' && u.account_code ? <small> · worst: {u.account_code}</small> : null}</td><td>{u.mode}</td><td>{u.kind}</td><td>{num(u.value)}</td>
      <td>{num(u.threshold)}</td><td className={levelCls(Number(u.pct))}>{num(u.pct, 1)}%</td><td style={{ minWidth: 90 }}><Bar pct={Number(u.pct)} /></td>
      <td>{u.projection_minutes != null ? `~${u.projection_minutes} min` : '–'}</td><td>{ago(u.at)}</td></tr>)}</tbody></table>;
}

function EventList({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="cfg-note">No risk events yet.</p>;
  return <table className="cfg-table compact"><tbody>{rows.map((e: Row) => <tr key={e.id}><td>{when(e.at)}</td><td>{pill(e.kind)}</td>
    <td>{pill(e.level, e.level === 'CRITICAL' ? 'live' : e.level === 'WARN' ? 'warn' : '')}</td><td>{e.scope?.toLowerCase()}</td><td>{e.message}</td></tr>)}</tbody></table>;
}

export function RiskUtilisation() {
  const [d, error] = useData<Row>('trading/risk/utilisation', 10_000);
  const [ev] = useData<Row>('trading/risk/events?kind=WARNING&limit=100', 20_000);
  return <section className="intel"><Msg error={error} />
    <p className="cfg-note">Each watched limit measured continuously (every few seconds) with its warning ladder (default 50 / 80 / 95% and 100% = breach). “Breach in” projects
      the current rate of change; it is an estimate, not a forecast.</p>
    <UtilTable rows={d?.items ?? []} /><h4>Warnings</h4><EventList rows={ev?.items ?? []} /></section>;
}

/* ---------- Trading states ---------- */

function StateTable({ rows, ctx, reload }: { rows: Row[]; ctx: Ctx; reload: () => void }) {
  const [err, setErr] = useState('');
  const release = async (s: Row) => { const reason = ask(`Release ${s.scope.toLowerCase()} ${s.target_name ?? ''} back to ACTIVE? Reason:`); if (!reason) return;
    try { await api(s.kill_switch ? `trading/risk/kill-switches/${s.id}/release` : `trading/risk/states/${s.id}/release`, 'POST', { reason }); reload(); } catch (e) { setErr((e as Error).message); } };
  if (!rows.length) return <p className="cfg-note">Every scope is ACTIVE.</p>;
  return <><Msg error={err} /><table className="cfg-table compact"><thead><tr><th>Scope</th><th>Target</th><th>State</th><th>Size</th><th>Trigger</th><th>Reason</th><th>By</th><th>Since</th><th>Ends</th><th></th></tr></thead>
    <tbody>{rows.map((s: Row) => <tr key={s.id}><td>{s.scope.toLowerCase()}</td><td>{s.target_name ?? (s.scope === 'FIRM' ? 'Firm' : s.target_id)}</td><td>{statePill(s.state)}</td>
      <td>{s.size_factor ? `${Math.round(Number(s.size_factor) * 100)}%` : ''}</td><td>{s.trigger}{s.playbook_code ? ` · ${s.playbook_code}` : ''}</td><td>{s.reason}</td><td>{s.set_by}</td>
      <td>{ago(s.since)}</td><td>{s.auto_release_at ? when(s.auto_release_at) : ''}</td><td>{ctx.canRisk && <button onClick={() => void release(s)}>Release</button>}</td></tr>)}</tbody></table></>;
}

export function RiskStates({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/states', 10_000);
  const [scope, setScope] = useState('ACCOUNT'), [target, setTarget] = useState(''), [state, setState] = useState('REDUCING');
  const [cancel, setCancel] = useState('RISK_ADDING'), [factor, setFactor] = useState('0.5'), [until, setUntil] = useState(''), [reason, setReason] = useState('');
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const submit = async (e: FormEvent) => { e.preventDefault(); setErr(''); setMsg('');
    try { await api('trading/risk/states', 'POST', { scope, target_id: scope === 'FIRM' ? null : target || null, state, cancel_working: cancel,
      size_factor: state === 'CAUTION' ? Number(factor) : null, auto_release_at: until ? new Date(until).toISOString() : null, reason });
      setMsg(`${scope.toLowerCase()} set to ${state}.`); setReason(''); reload(); } catch (x) { setErr((x as Error).message); } };
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <p className="cfg-note">Graded responses instead of on/off: <b>CAUTION</b> (new risk at a cut size) → <b>REDUCING</b> (only orders that make a position smaller) →
      <b> HALTED</b> (no new orders; cancels and an operator's flatten still work) → <b>FLATTEN</b> (the monitor closes the positions, then HALTED). The tightest state covering an order applies;
      kill switches are listed as HALTED. Leaving a state set by hand on a LIVE scope needs a second Risk approver.</p>
    <StateTable rows={d?.items ?? []} ctx={ctx} reload={reload} />
    {ctx.may('POST', '/api/trading/risk/states', ctx.canOps || ctx.canRisk) && <form className="cfg-form" onSubmit={submit} aria-label="Set a trading state"><h4>Set a state</h4>
      <TargetPicker scope={scope} setScope={setScope} target={target} setTarget={setTarget} />
      <label>State <select value={state} onChange={e => setState(e.target.value)}>{['CAUTION', 'REDUCING', 'HALTED', 'FLATTEN'].map(s => <option key={s}>{s}</option>)}</select></label>
      {state === 'CAUTION' && <label>Size factor <input type="number" min="0.05" max="1" step="0.05" value={factor} onChange={e => setFactor(e.target.value)} /></label>}
      <label>Working orders <select value={cancel} onChange={e => setCancel(e.target.value)}><option value="NONE">keep</option><option value="RISK_ADDING">cancel those adding risk</option><option value="ALL">cancel all</option></select></label>
      <label>Ends at (optional) <input type="datetime-local" value={until} onChange={e => setUntil(e.target.value)} /></label>
      <label>Reason <input value={reason} onChange={e => setReason(e.target.value)} minLength={5} required /></label>
      <button disabled={reason.trim().length < 5 || (scope !== 'FIRM' && !target)}>Set</button></form>}
  </section>;
}

/* ---------- Playbooks and approvals ---------- */

export function RiskPlaybooks({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/playbooks', 30_000);
  const [sim, setSim] = useState<Row | null>(null), [err, setErr] = useState(''), [edit, setEdit] = useState<Row | null>(null), [text, setText] = useState('');
  const simulate = async (code: string) => { try { setSim(await api(`trading/risk/playbooks/${code}/simulate?scope=FIRM`)); } catch (e) { setErr((e as Error).message); } };
  const toggle = async (p: Row) => { const reason = ask(`${p.enabled ? 'Switch off' : 'Switch on'} playbook ${p.code}? Reason:`); if (!reason) return;
    try { await api(`trading/risk/playbooks/${p.id}`, 'PUT', { code: p.code, name: p.name, trigger: p.trigger, steps: p.steps, modes: p.modes, enabled: !p.enabled, reason }); reload(); }
    catch (e) { setErr((e as Error).message); } };
  const save = async () => { const reason = ask('Reason for this playbook change:'); if (!reason || !edit) return;
    try { const body = { ...JSON.parse(text), reason }; await (edit.id ? api(`trading/risk/playbooks/${edit.id}`, 'PUT', body) : api('trading/risk/playbooks', 'POST', body));
      setEdit(null); reload(); } catch (e) { setErr((e as Error).message); } };
  const open = (p: Row | null) => { const base = p ?? { code: 'MY_PLAYBOOK', name: 'My playbook', trigger: { event: 'BREACH', kinds: ['MAX_DAILY_LOSS'] }, steps: [{ action: 'NOTIFY' }], modes: ['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM'], enabled: true };
    setEdit(p ?? {}); setText(JSON.stringify({ code: base.code, name: base.name, trigger: base.trigger, steps: base.steps, modes: base.modes, enabled: base.enabled }, null, 2)); };
  return <section className="intel"><Msg error={error || err} />
    <p className="cfg-note">A playbook is the written response to a warning, breach or signal: its steps run in order, once per trigger. A step marked for approval in the current
      risk mode waits for a Risk approver (Approvals). Owner defaults: Retail responds automatically; Institutional is approval-led, with an automatic HALT at 100%. Actions:
      {' '}{(d?.actions ?? []).join(', ').toLowerCase()}.</p>
    {ctx.canRisk && <div className="intel-bar"><button onClick={() => open(null)}>New playbook</button></div>}
    <table className="cfg-table compact"><thead><tr><th>Code</th><th>Name</th><th>When</th><th>Steps</th><th>Modes</th><th>On</th><th></th></tr></thead>
      <tbody>{(d?.items ?? []).map((p: Row) => <tr key={p.id}><td><code>{p.code}</code>{p.built_in && <small> built-in</small>}</td><td>{p.name}</td>
        <td>{p.trigger.event.toLowerCase()}{p.trigger.kinds?.length ? `: ${p.trigger.kinds.join(', ')}` : ''}{p.trigger.min_level ? ` ≥ ${p.trigger.min_level}%` : ''}</td>
        <td>{p.steps.map((s: Row, i: number) => <span key={i}>{i ? ' → ' : ''}{s.action.toLowerCase()}{s.approval_modes?.length ? ` (approval: ${s.approval_modes.join('/').toLowerCase()})` : ''}</span>)}</td>
        <td>{p.modes.join(', ').toLowerCase()}</td><td>{p.enabled ? 'yes' : 'no'}</td>
        <td><button onClick={() => void simulate(p.code)}>Simulate</button>{ctx.may('PUT', '/api/trading/risk/playbooks/{playbook_id}', ctx.canRisk) && <><button onClick={() => void toggle(p)}>{p.enabled ? 'Switch off' : 'Switch on'}</button>
          <button onClick={() => open(p)}>Edit</button></>}</td></tr>)}</tbody></table>
    {sim && <div className="st-card"><b>Simulation · {sim.code} on {sim.scope.toLowerCase()} ({sim.mode.toLowerCase()} mode)</b>
      <ol>{sim.steps.map((s: Row) => <li key={s.step}>{s.action.toLowerCase()}{s.needs_approval ? ' — waits for approval' : ''}{s.would_cancel != null ? ` — would cancel ${s.would_cancel} order(s)` : ''}
        {s.would_close != null ? ` — would close ${s.would_close} position(s)` : ''}</li>)}</ol><button onClick={() => setSim(null)}>Close</button></div>}
    {edit && <div className="st-card"><b>{edit.id ? `Edit ${edit.code}` : 'New playbook'}</b>
      <textarea rows={14} style={{ width: '100%', fontFamily: 'monospace' }} value={text} onChange={e => setText(e.target.value)} aria-label="Playbook definition" />
      <small className="cfg-note">trigger.event: WARNING, BREACH, SIGNAL, BEHAVIOUR, SQUARE_OFF, MAX_HOLDING, MANUAL · step: action, approval_modes, factor, cancel_working, severity, cooldown</small>
      <div className="intel-bar"><button onClick={() => void save()}>Save</button><button onClick={() => setEdit(null)}>Cancel</button></div></div>}
  </section>;
}

export function RiskApprovals({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/actions', 10_000);
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const decide = async (a: Row, approve: boolean) => { const reason = ask(`${approve ? 'Approve' : 'Reject'} ${a.action.toLowerCase()} on ${a.scope?.toLowerCase()}? Reason:`); if (!reason) return;
    try { const r = await api(`trading/risk/actions/${a.id}/decide`, 'POST', { approve, reason }); setMsg(approve ? `Approved: ${(r.actions ?? []).length} order action(s) run.` : 'Rejected.'); reload(); }
    catch (e) { setErr((e as Error).message); } };
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <h4>Waiting for a Risk approver</h4>
    {!(d?.waiting ?? []).length ? <p className="cfg-note">Nothing waiting.</p> :
      <table className="cfg-table compact"><tbody>{d!.waiting.map((a: Row) => <tr key={a.id}><td>{when(a.at)}</td><td><code>{a.playbook_code}</code></td><td>{a.action.toLowerCase()}</td>
        <td>{a.scope?.toLowerCase()}</td><td>{a.detail?.context?.message}</td><td>{a.due_at && new Date(a.due_at) < new Date() ? pill('overdue', 'live') : `due ${when(a.due_at)}`}</td>
        <td>{ctx.may('POST', '/api/trading/risk/actions/{action_id}/decide', ctx.canRisk) && <><button onClick={() => void decide(a, true)}>Approve</button><button onClick={() => void decide(a, false)}>Reject</button></>}</td></tr>)}</tbody></table>}
    <h4>History</h4>
    <table className="cfg-table compact"><tbody>{(d?.history ?? []).map((a: Row) => <tr key={a.id}><td>{when(a.at)}</td><td><code>{a.playbook_code}</code></td><td>{a.step_no + 1}</td>
      <td>{a.action.toLowerCase()}</td><td>{pill(a.status, a.status === 'DONE' ? 'ok' : a.status === 'FAILED' ? 'live' : '')}</td><td>{a.scope?.toLowerCase()}</td><td>{a.decided_by ?? 'automatic'}</td></tr>)}</tbody></table>
  </section>;
}

/* ---------- Limit options (ladder, warn-only, adaptive, schedule, manual vs strategy) ---------- */

export function LimitOptions({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/limits', 30_000);
  const [sel, setSel] = useState(''), [f, setF] = useState<Row>({}), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const items: Row[] = d?.items ?? [];
  const pick = (id: string) => { setSel(id); const l = items.find(x => x.id === id); if (!l) return;
    setF({ warn: (l.warn_levels ?? [50, 80, 95]).map(String).join(', '), hard: l.hard !== false, adaptive: !!l.adaptive?.on, floor: l.adaptive?.floor ?? '0.5',
      expires: l.expires_at ? String(l.expires_at).slice(0, 16) : '', from: l.effective_from ? String(l.effective_from).slice(0, 16) : '', applies: l.applies_to ?? 'BOTH', reason: '' }); };
  const save = async (e: FormEvent) => { e.preventDefault(); const l = items.find(x => x.id === sel); if (!l) return; setErr(''); setMsg('');
    try { const r = await api(`trading/risk/limits/${l.id}`, 'PUT', { scope: l.scope, target_id: l.target_id, kind: l.kind, value: l.value, enabled: l.enabled, note: l.note ?? '',
      factor: l.factor ?? null, version: l.version, warn_levels: String(f.warn).split(',').map(s => s.trim()).filter(Boolean), hard: f.hard,
      adaptive: f.adaptive ? { on: true, floor: f.floor } : null, expires_at: f.expires ? new Date(f.expires).toISOString() : null,
      effective_from: f.from ? new Date(f.from).toISOString() : null, applies_to: f.applies, reason: f.reason });
      setMsg(r?.change_request ? 'This loosens a LIVE limit: it waits for a second Risk approver (Approvals).' : 'Saved.'); reload(); } catch (x) { setErr((x as Error).message); } };
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <p className="cfg-note">Options of a limit beyond its value: the warning ladder (% of the limit at which you are told), <b>warn only</b> (never refuses; recorded on the decision),
      <b> adaptive</b> (tightens with volatility down to the floor × value, never loosens), a start and an end time (temporary or scheduled limits), and whether it applies to
      manual orders, strategy orders or both. Set values in Limits; set options here.</p>
    <label>Limit <select value={sel} onChange={e => pick(e.target.value)}><option value="">— choose —</option>
      {items.map(l => <option key={l.id} value={l.id}>{l.scope.toLowerCase()} · {l.target_name} · {l.kind} = {l.value}{l.hard === false ? ' (warn only)' : ''}</option>)}</select></label>
    {sel && <form className="cfg-form" onSubmit={save}>
      <label>Warning levels (%) <input value={f.warn} onChange={e => setF({ ...f, warn: e.target.value })} /></label>
      <label><input type="checkbox" checked={!f.hard} onChange={e => setF({ ...f, hard: !e.target.checked })} /> Warn only (soft)</label>
      <label><input type="checkbox" checked={f.adaptive} onChange={e => setF({ ...f, adaptive: e.target.checked })} /> Adaptive to volatility</label>
      {f.adaptive && <label>Floor (× value) <input type="number" min="0.05" max="1" step="0.05" value={f.floor} onChange={e => setF({ ...f, floor: e.target.value })} /></label>}
      <label>Starts <input type="datetime-local" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></label>
      <label>Ends <input type="datetime-local" value={f.expires} onChange={e => setF({ ...f, expires: e.target.value })} /></label>
      <label>Applies to <select value={f.applies} onChange={e => setF({ ...f, applies: e.target.value })}><option value="BOTH">all orders</option><option value="MANUAL">manual orders</option><option value="STRATEGY">strategy orders</option></select></label>
      <label>Reason <input value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} required minLength={5} /></label>
      <button disabled={!ctx.canRisk || String(f.reason ?? '').trim().length < 5}>Save options</button></form>}
  </section>;
}

/* ---------- Profiles and budgets ---------- */

export function RiskProfileBudgets({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/profile', 60_000);
  const [b, berror, breload] = useData<Row>('trading/risk/budgets', 30_000);
  const [mode, setMode] = useState('RETAIL'), [scope, setScope] = useState('FIRM'), [target, setTarget] = useState('');
  const [preview, setPreview] = useState<Row | null>(null), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const [nb, setNb] = useState<Row>({ scope: 'FIRM', target: '', kind: 'MAX_DAILY_LOSS', amount: '', method: 'AMOUNT', parent: '' });
  const body = () => ({ mode, scope, target_id: scope === 'FIRM' ? null : target || null, reason: 'profile preview' });
  const run = async (f: () => Promise<void>) => { setErr(''); setMsg(''); try { await f(); } catch (e) { setErr((e as Error).message); } };
  const doPreview = () => run(async () => setPreview(await api('trading/risk/profile/preview', 'POST', body())));
  const doApply = () => run(async () => { const reason = ask(`Save and apply the ${mode.toLowerCase()} profile to ${scope.toLowerCase()}? Reason:`); if (!reason) return;
    const v = await api('trading/risk/profile', 'POST', { ...body(), reason }); const r = await api(`trading/risk/profile/${v.version}/apply`, 'POST', { reason });
    setMsg(`Profile v${v.version}: ${r.applied.length} applied, ${r.pending_second_person.length} waiting for a second person, ${r.failed.length} failed.`); setPreview(null); reload(); });
  const addBudget = (e: FormEvent) => { e.preventDefault(); void run(async () => { const reason = ask('Reason for this budget:'); if (!reason) return;
    await api('trading/risk/budgets', 'POST', { parent_id: nb.parent || null, scope: nb.scope, target_id: nb.scope === 'FIRM' ? null : nb.target || null, kind: nb.kind, amount: nb.amount,
      method: nb.method, reason }); breload(); }); };
  const applyBudget = (x: Row) => run(async () => { const reason = ask('Write this budget (and its children) as limits? Reason:'); if (!reason) return;
    const r = await api(`trading/risk/budgets/${x.id}/apply`, 'POST', { reason }); setMsg(r.applied.map((a: Row) => `${a.kind} ${a.value}: ${a.result.toLowerCase()}`).join('; ')); breload(); });
  return <section className="intel"><Msg error={error || berror || err} notice={msg} />
    <h4>Risk profile</h4>
    <p className="cfg-note">A profile is a set of percentage and count limits for one risk mode — preview the changes, then apply them through the ordinary limit path (loosening a LIVE limit still
      needs a second person). The presets are illustrative starting points to review, not advice. Current mode: {pill(d?.mode ?? '…')}.</p>
    <div className="cfg-form"><label>Profile <select value={mode} onChange={e => setMode(e.target.value)}>{['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL'].map(m => <option key={m}>{m}</option>)}</select></label>
      <TargetPicker scope={scope} setScope={setScope} target={target} setTarget={setTarget} scopes={['FIRM', 'ACCOUNT', 'DESK', 'BROKER', 'STRATEGY']} />
      <button onClick={() => void doPreview()}>Preview</button>{ctx.may('POST', '/api/trading/risk/profile', ctx.canRisk) && <button onClick={() => void doApply()}>Save &amp; apply</button>}</div>
    {preview && <table className="cfg-table compact"><thead><tr><th>Limit</th><th>From</th><th>To</th><th>Change</th></tr></thead><tbody>{preview.changes.map((c: Row) =>
      <tr key={c.kind}><td title={c.kind}>{c.plain}</td><td>{c.from ?? '–'}</td><td>{c.to} {c.unit}</td><td>{pill(c.change, c.change === 'LOOSEN' ? 'warn' : c.change === 'TIGHTEN' ? 'ok' : '')}</td></tr>)}</tbody></table>}
    <details><summary>Saved profile versions ({(d?.versions ?? []).length})</summary><table className="cfg-table compact"><tbody>{(d?.versions ?? []).map((v: Row) =>
      <tr key={v.id}><td>v{v.version}</td><td>{v.mode}</td><td>{v.values.scope?.toLowerCase()}</td><td>{v.values.limits.length} limits</td><td>{v.created_by}</td><td>{when(v.created_at)}</td><td>{v.reason}</td></tr>)}</tbody></table></details>
    <h4>Risk budgets</h4>
    <p className="cfg-note">Allocate risk top-down: a firm amount split between accounts, desks or strategies (an amount, a % of the parent, or an equal share). Children never add up to more
      than their parent. “Apply” writes the node and its children as limits, so the pre-trade gate enforces them.</p>
    <table className="cfg-table compact"><thead><tr><th>Scope</th><th>Kind</th><th>Set as</th><th>Resolved</th><th>Allocated</th><th>Free</th><th></th></tr></thead>
      <tbody>{(b?.items ?? []).map((x: Row) => <tr key={x.id}><td>{x.parent_id ? '↳ ' : ''}{x.scope.toLowerCase()}</td><td>{x.kind}</td><td>{x.amount} {x.method === 'PERCENT_OF_PARENT' ? '% of parent' : x.method === 'EQUAL' ? '(equal share)' : ''}</td>
        <td>{x.resolved}</td><td>{x.allocated ?? '–'}</td><td>{x.unallocated ?? '–'}</td><td>{ctx.canRisk && <button onClick={() => void applyBudget(x)}>Apply</button>}</td></tr>)}</tbody></table>
    {ctx.may('POST', '/api/trading/risk/budgets', ctx.canRisk) && <form className="cfg-form" onSubmit={addBudget}><b>Add a budget</b>
      <label>Parent <select value={nb.parent} onChange={e => setNb({ ...nb, parent: e.target.value })}><option value="">— top level —</option>{(b?.items ?? []).map((x: Row) => <option key={x.id} value={x.id}>{x.scope.toLowerCase()} {x.kind} {x.resolved}</option>)}</select></label>
      <TargetPicker scope={nb.scope} setScope={s => setNb({ ...nb, scope: s })} target={nb.target} setTarget={t => setNb({ ...nb, target: t })} />
      <label>Kind <select value={nb.kind} onChange={e => setNb({ ...nb, kind: e.target.value })}>{['MAX_DAILY_LOSS', 'MAX_GROSS_EXPOSURE', 'MAX_VAR_PCT', 'MAX_DRAWDOWN_PCT'].map(k => <option key={k}>{k}</option>)}</select></label>
      <label>Method <select value={nb.method} onChange={e => setNb({ ...nb, method: e.target.value })}><option value="AMOUNT">amount</option><option value="PERCENT_OF_PARENT">% of parent</option><option value="EQUAL">equal share</option></select></label>
      <label>Amount <input value={nb.amount} onChange={e => setNb({ ...nb, amount: e.target.value })} required /></label><button>Add</button></form>}
  </section>;
}

/* ---------- What-if ---------- */

export function RiskWhatIf() {
  const [acc] = useData<Row>('config/accounts', 0), [ins] = useData<Row>('config/instruments', 0);
  const [account, setAccount] = useState(''), [mode, setMode] = useState('PAPER');
  const [rows, setRows] = useState<Row[]>([{ instrument_id: '', side: 'BUY', quantity: '', stop_loss: '' }]);
  const [lims, setLims] = useState<Row[]>([]), [res, setRes] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const run = async (e: FormEvent) => { e.preventDefault(); setErr(''); setBusy(true);
    try { setRes(await api('trading/risk/whatif', 'POST', { account_id: account, mode, changes: rows.filter(r => r.instrument_id && r.quantity).map(r => ({ instrument_id: r.instrument_id, side: r.side,
      quantity: r.quantity, ...(r.stop_loss ? { stop_loss: r.stop_loss } : {}) })), limit_changes: lims.filter(l => l.kind && l.value) })); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  const set = (i: number, k: string, v: string) => setRows(rows.map((r, j) => j === i ? { ...r, [k]: v } : r));
  const book = (t: string, x: Row) => <div className="st-card"><b>{t}</b><table className="cfg-table compact"><tbody>
    <tr><td>Gross</td><td>{money(x.gross, res?.currency)}</td></tr><tr><td>Positions</td><td>{x.positions}</td></tr>
    <tr><td>Largest</td><td>{x.largest ? `${x.largest.symbol} ${x.largest.share_pct}%` : '–'}</td></tr>
    <tr><td>VaR / ES</td><td>{x.var ? `${money(x.var)} / ${money(x.es)}` : <small>{x.var_problem}</small>}</td></tr>
    {x.stress.map((s: Row) => <tr key={s.name}><td><small>{s.name}</small></td><td className={Number(s.pnl) < 0 ? 'down' : ''}>{money(s.pnl)}</td></tr>)}</tbody></table></div>;
  return <section className="intel"><Msg error={err} />
    <p className="cfg-note">Ask what a trade, a basket or a limit change would do before doing it. Each change runs through the real pre-trade gate inside a transaction that is always rolled back:
      nothing is kept and nothing reaches a broker.</p>
    <form className="cfg-form" onSubmit={run}>
      <label>Account <select value={account} onChange={e => setAccount(e.target.value)} required><option value="">— choose —</option>{(acc?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code}</option>)}</select></label>
      <label>Book <select value={mode} onChange={e => setMode(e.target.value)}><option>PAPER</option><option>BROKER</option></select></label>
      {rows.map((r, i) => <div key={i} className="intel-bar"><select aria-label="Instrument" value={r.instrument_id} onChange={e => set(i, 'instrument_id', e.target.value)}><option value="">instrument</option>
        {(ins?.items ?? []).map((x: Row) => <option key={x.id} value={x.id}>{x.symbol}</option>)}</select>
        <select aria-label="Side" value={r.side} onChange={e => set(i, 'side', e.target.value)}><option>BUY</option><option>SELL</option></select>
        <input aria-label="Quantity" placeholder="quantity" value={r.quantity} onChange={e => set(i, 'quantity', e.target.value)} />
        <input aria-label="Stop-loss" placeholder="stop-loss (optional)" value={r.stop_loss} onChange={e => set(i, 'stop_loss', e.target.value)} /></div>)}
      <div className="intel-bar"><button type="button" onClick={() => setRows([...rows, { instrument_id: '', side: 'BUY', quantity: '', stop_loss: '' }])}>Add a trade</button>
        <button type="button" onClick={() => setLims([...lims, { kind: 'MAX_DAILY_LOSS', value: '' }])}>Add a limit change</button></div>
      {lims.map((l, i) => <div key={i} className="intel-bar"><input aria-label="Limit kind" value={l.kind} onChange={e => setLims(lims.map((x, j) => j === i ? { ...x, kind: e.target.value } : x))} />
        <input aria-label="Proposed value" placeholder="proposed value" value={l.value} onChange={e => setLims(lims.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} /></div>)}
      <button disabled={busy || !account}>{busy ? 'Checking…' : 'Check'}</button></form>
    {res && <><Kpis items={[['All pass', res.all_pass ? 'yes' : 'no', '', res.all_pass ? '' : 'warn'], ['Equity', money(res.equity, res.currency)]]} />
      {res.verdicts.map((v: Row) => <div key={v.change} className="st-card"><b>Trade {v.change}: {v.side} {v.quantity} — {v.approved ? 'passes' : 'refused'}</b>
        {v.explain && <p>{v.explain}</p>}<Reasons list={v.reasons} />{!!v.soft_warnings?.length && <Reasons list={v.soft_warnings} />}</div>)}
      <div className="st-cards">{book('Book now', res.before)}{book('Book after the passing trades', res.after)}</div>
      {res.span && <p>Indian F&amp;O margin (SPAN-style): {money(res.span.before, 'INR')} → <b>{money(res.span.after, 'INR')}</b>{res.span.complete ? '' : ` (incomplete: ${res.span.problems.join('; ')})`}</p>}
      {!!res.limits.length && <table className="cfg-table compact"><tbody>{res.limits.map((l: Row) => <tr key={l.kind}><td>{l.plain}</td><td>now {l.now ?? '–'}</td><td>proposed {l.proposed}</td>
        <td>{l.used_pct != null ? `${l.used_pct}% used` : l.note}</td><td>{l.would_breach ? pill('would breach', 'live') : ''}</td></tr>)}</tbody></table>}
      <small className="cfg-note">{res.note}</small></>}
  </section>;
}

/* ---------- Explain ---------- */

export function RiskExplain() {
  const [d, error] = useData<Row>('trading/risk/decisions?approved=false&limit=50', 20_000);
  const [id, setId] = useState(''), [res, setRes] = useState<Row | null>(null), [err, setErr] = useState('');
  const look = async (x: string) => { setErr(''); try { setRes(await api(`trading/risk/explain/${x}`)); } catch (e) { setErr((e as Error).message); } };
  return <section className="intel"><Msg error={error || err} />
    <p className="cfg-note">Every refusal in plain words: what was checked, the figure against the limit, and what to do next.</p>
    <div className="intel-bar"><input aria-label="Order or decision id" placeholder="order or decision id" value={id} onChange={e => setId(e.target.value)} /><button onClick={() => void look(id)} disabled={!id}>Explain</button></div>
    {res && <div className="st-card"><p>{res.explain}</p><ul>{res.lines.map((l: string, i: number) => <li key={i}>{l}</li>)}</ul></div>}
    <h4>Recent refusals</h4>
    <table className="cfg-table compact"><tbody>{(d?.items ?? []).map((x: Row) => <tr key={x.id}><td>{when(x.at)}</td><td>{x.side} {x.requested_qty}</td><td>{x.explain ?? (x.reasons ?? []).join('; ')}</td>
      <td><button onClick={() => void look(x.id)}>Explain</button></td></tr>)}</tbody></table>
  </section>;
}

/* ---------- Cases ---------- */

export function RiskCases({ ctx }: { ctx: Ctx }) {
  const [status, setStatus] = useState('');
  const [d, error, reload] = useData<Row>(`trading/risk/cases${status ? `?status=${status}` : ''}`, 20_000, [status]);
  const [open, setOpen] = useState<Row | null>(null), [err, setErr] = useState('');
  const show = async (c: Row) => { try { setOpen(await api(`trading/risk/cases/${c.id}`)); } catch (e) { setErr((e as Error).message); } };
  const act = async (action: string) => { if (!open) return; const reason = ask(`${action.toLowerCase()} — reason or note:`); if (!reason) return;
    const extra: Row = {};
    if (action === 'CLOSE') { const cause = window.prompt('Cause: MARKET_MOVE, SIZING, MODEL, OPERATIONAL, BEHAVIOUR, LIMIT_SETTING or OTHER', 'MARKET_MOVE'); const lessons = window.prompt('Lesson learned');
      if (!cause || !lessons) return; extra.cause = cause.trim().toUpperCase(); extra.lessons = lessons; }
    if (action === 'ASSIGN') { const owner = window.prompt('Owner'); if (!owner) return; extra.owner = owner; }
    try { await api(`trading/risk/cases/${open.id}`, 'POST', { action, note: reason, reason, ...extra }); await show(open); reload(); } catch (e) { setErr((e as Error).message); } };
  const add = async () => { const title = ask('Case title:'); if (!title) return; try { await api('trading/risk/cases', 'POST', { title, severity: 'MEDIUM' }); reload(); } catch (e) { setErr((e as Error).message); } };
  return <section className="intel"><Msg error={error || err} />
    <div className="intel-bar"><label>Status <select value={status} onChange={e => setStatus(e.target.value)}><option value="">open first</option><option>OPEN</option><option>ACKNOWLEDGED</option><option>CLOSED</option></select></label>
      {ctx.may('POST', '/api/trading/risk/cases', ctx.canOps || ctx.canRisk) && <button onClick={() => void add()}>Open a case</button>}</div>
    <table className="cfg-table compact"><tbody>{(d?.items ?? []).map((c: Row) => <tr key={c.id} onClick={() => void show(c)} style={{ cursor: 'pointer' }}><td>{when(c.opened_at)}</td>
      <td>{pill(c.severity, c.severity === 'CRITICAL' || c.severity === 'HIGH' ? 'live' : '')}</td><td>{pill(c.status)}</td><td>{c.title}</td><td>{c.owner ?? ''}</td><td>{c.cause ?? ''}</td></tr>)}</tbody></table>
    {open && <div className="st-card"><b>{open.title}</b> {pill(open.status)} <small>{open.scope?.toLowerCase()}</small>
      {open.lessons && <p><b>Lesson:</b> {open.lessons} ({open.cause})</p>}
      <ul>{(open.notes ?? []).map((n: Row, i: number) => <li key={i}>{when(n.at)} {n.by}: {n.action ? `${n.action.toLowerCase()} — ` : ''}{n.text}</li>)}</ul>
      {!!open.actions?.length && <><b>Actions</b><ul>{open.actions.map((a: Row) => <li key={a.id}>{a.action.toLowerCase()} · {a.status.toLowerCase()} · {a.decided_by ?? 'automatic'}</li>)}</ul></>}
      {!!open.events?.length && <EventList rows={open.events.slice(0, 15)} />}
      {ctx.may('POST', '/api/trading/risk/cases/{case_id}', ctx.canOps || ctx.canRisk) && <div className="intel-bar">{['ACKNOWLEDGE', 'NOTE', 'ASSIGN', 'CLOSE', 'REOPEN'].map(a => <button key={a} onClick={() => void act(a)}>{a.toLowerCase()}</button>)}
        <button onClick={() => setOpen(null)}>Close panel</button></div>}</div>}
  </section>;
}

/* ---------- Models ---------- */

export function RiskModels() {
  const [acc] = useData<Row>('config/accounts', 0);
  const [h, error, reload] = useData<Row>('trading/risk/models', 60_000);
  const [f, setF] = useState<Row>({ kind: 'BACKTEST', account_id: '', mode: '', confidence: '99', window: '', loss_pct: '10' });
  const [res, setRes] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const run = async (e: FormEvent) => { e.preventDefault(); setErr(''); setBusy(true);
    try { setRes(await api('trading/risk/models', 'POST', { kind: f.kind, account_id: f.account_id, mode: f.mode || null, confidence: Number(f.confidence),
      ...(f.window ? { window: Number(f.window) } : {}), ...(f.kind === 'REVERSE_STRESS' ? { loss_pct: Number(f.loss_pct) } : {}),
      ...(f.kind === 'MONTE_CARLO' ? { paths: Number(f.paths ?? 5000), seed: Number(f.seed ?? 7), distribution: f.distribution ?? 'NORMAL' } : {}) })); reload(); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  const show = (r: Row): ReactNode => r.error ? <p className="cfg-error">{r.error}</p> : <>
    <Kpis items={Object.entries(r).filter(([k, v]) => typeof v !== 'object' && !['kind', 'note', 'inputs_hash'].includes(k)).slice(0, 12).map(([k, v]) => [k.replace(/_/g, ' '), String(v)])} />
    {r.note && <small className="cfg-note">{r.note}</small>}
    {r.rows && <details><summary>Daily backtest ({r.rows.length} latest)</summary><table className="cfg-table compact"><tbody>{r.rows.map((x: Row) => <tr key={x.at} className={x.exception ? 'down' : ''}>
      <td>{x.at.slice(0, 10)}</td><td>VaR {x.var}</td><td>P&amp;L {x.pnl}</td><td>{x.exception ? 'exception' : ''}</td></tr>)}</tbody></table></details>}
    {r.per_position && <table className="cfg-table compact"><tbody>{r.per_position.map((p: Row) => <tr key={p.symbol}><td>{p.symbol}</td><td>{p.value}</td><td>alone: {p.move_pct_alone}%</td></tr>)}</tbody></table>}
    {r.positions && <table className="cfg-table compact"><tbody>{r.positions.map((p: Row) => <tr key={p.symbol}><td>{p.symbol}</td><td>{p.value}</td><td>worst bar {p.worst_bar_move_pct}%</td><td>gap loss {p.gap_loss}</td><td>{p.stop_loss ? `stop ${p.stop_loss}` : ''}</td></tr>)}</tbody></table>}
    <small>Inputs hash {r.inputs_hash}: the same book and data reproduce this figure.</small></>;
  return <section className="intel"><Msg error={error || err} />
    <p className="cfg-note">Compare VaR methods and test them: <b>parametric</b> vs historical, a <b>backtest</b> of the VaR against the book's hypothetical daily P&amp;L (Kupiec test,
      Basel traffic light at 99%), <b>stressed</b> VaR (the worst window in the history), <b>reverse stress</b> (what move loses X%), <b>gap</b> risk and
      <b> Monte Carlo</b> (correlated paths from the sample covariance, normal or fat-tailed, seeded so the figure can be reproduced).</p>
    <form className="cfg-form" onSubmit={run}>
      <label>Model <select value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}>{['PARAMETRIC', 'BACKTEST', 'STRESSED', 'REVERSE_STRESS', 'GAP', 'MONTE_CARLO'].map(k => <option key={k}>{k}</option>)}</select></label>
      <label>Account <select value={f.account_id} onChange={e => setF({ ...f, account_id: e.target.value })} required><option value="">— choose —</option>{(acc?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code}</option>)}</select></label>
      <label>Book <select value={f.mode} onChange={e => setF({ ...f, mode: e.target.value })}><option value="">all</option><option>PAPER</option><option>BROKER</option></select></label>
      <label>Confidence <select value={f.confidence} onChange={e => setF({ ...f, confidence: e.target.value })}>{['95', '97.5', '99', '99.5'].map(c => <option key={c}>{c}</option>)}</select></label>
      <label>Window (bars) <input value={f.window} onChange={e => setF({ ...f, window: e.target.value })} placeholder="default" /></label>
      {f.kind === 'MONTE_CARLO' && <><label>Paths <input value={f.paths ?? '5000'} onChange={e => setF({ ...f, paths: e.target.value })} /></label>
        <label>Distribution <select value={f.distribution ?? 'NORMAL'} onChange={e => setF({ ...f, distribution: e.target.value })}><option value="NORMAL">normal</option><option value="STUDENT_T">Student-t (fat tails)</option></select></label>
        <label>Seed <input value={f.seed ?? '7'} onChange={e => setF({ ...f, seed: e.target.value })} /></label></>}
      {f.kind === 'REVERSE_STRESS' && <label>Loss % of equity <input value={f.loss_pct} onChange={e => setF({ ...f, loss_pct: e.target.value })} /></label>}
      <button disabled={busy || !f.account_id}>{busy ? 'Running…' : 'Run'}</button></form>
    {res && <div className="st-card"><b>{res.kind}</b>{show(res)}</div>}
    <h4>Recent runs</h4><table className="cfg-table compact"><tbody>{(h?.items ?? []).map((r: Row) => <tr key={r.id} onClick={() => setRes({ kind: r.kind, inputs_hash: r.inputs_hash, ...r.result })} style={{ cursor: 'pointer' }}>
      <td>{when(r.at)}</td><td>{r.kind}</td><td>{r.inputs_hash}</td><td>{r.created_by}</td></tr>)}</tbody></table>
  </section>;
}

/* ---------- Analytics: concentration, brokers & liquidity, attribution, reports ---------- */

export function RiskConcentration() {
  const [mode, setMode] = useState('');
  const [d, error] = useData<Row>(`trading/risk/concentration${mode ? `?mode=${mode}` : ''}`, 30_000, [mode]);
  return <section className="intel"><Msg error={error} />
    <div className="intel-bar"><label>Book <select value={mode} onChange={e => setMode(e.target.value)}><option value="">All</option><option>PAPER</option><option>BROKER</option></select></label></div>
    <p className="cfg-note">HHI = sum of squared weights (1 = everything in one position); effective N = 1 / HHI (how many equal positions the book behaves like).</p>
    {(d?.items ?? []).map((a: Row) => <div key={a.account_id} className="st-card"><b>{a.account}</b> gross {money(a.gross, a.currency)} · HHI {a.hhi} · effective N {a.effective_n} · top 3 {a.top3_pct}%
      <table className="cfg-table compact"><tbody>{a.positions.map((p: Row) => <tr key={p.symbol}><td>{p.symbol}</td><td>{money(p.gross)}</td><td>{money(p.net)}</td><td style={{ minWidth: 90 }}><Bar pct={Number(p.share_pct)} /></td><td>{p.share_pct}%</td></tr>)}</tbody></table></div>)}
    {d && !(d.items ?? []).length && <p className="cfg-note">No open positions.</p>}</section>;
}

export function RiskBrokersLiquidity() {
  const [b, e1] = useData<Row>('trading/risk/brokers', 30_000), [l, e2] = useData<Row>('trading/risk/liquidity', 30_000);
  const [dp, e3] = useData<Row>('trading/risk/depth', 10_000);
  const lv = (x: string[][], cls: string) => x.slice(0, 5).map((v, i) => <div key={i} className={cls}><span>{v[0]}</span> <small>{v[1]}</small></div>);
  return <section className="intel"><Msg error={e1 || e2 || e3} />
    <h4>Order book and time to exit (what is held)</h4>
    <p className="cfg-note">From the collector's order-book depth (Upstox: 5 levels) or the depth API. “Exit walk” = closing the whole position into today's visible book:
      the share it would take, the average price and the slippage. “Time to exit” = minutes of recent one-minute volume at {dp?.settings?.participation_pct ?? 10}% participation.
      Depth older than {dp?.settings?.max_age_seconds ?? 10} s is not used. Limits: MAX_DEPTH_SHARE_PCT and MAX_EXIT_MINUTES.</p>
    <table className="cfg-table compact"><thead><tr><th>Symbol</th><th>Book</th><th>Units</th><th>Bids</th><th>Asks</th><th>Exit share</th><th>Avg price</th><th>Slippage bps</th><th>Time to exit</th></tr></thead>
      <tbody>{(dp?.items ?? []).map((x: Row, i: number) => <tr key={i}><td>{x.symbol}</td><td>{x.mode}</td><td>{num(x.units)}</td>
        <td>{x.book ? lv(x.book.bids, 'up') : <small>no fresh depth</small>}</td><td>{x.book ? lv(x.book.asks, 'down') : ''}</td>
        <td className={Number(x.exit_walk?.share_pct) > 50 ? 'warn' : ''}>{x.exit_walk ? `${x.exit_walk.share_pct}%` : '–'}{x.exit_walk && Number(x.exit_walk.unfilled) > 0 ? <small> · {x.exit_walk.unfilled} beyond the book</small> : null}</td>
        <td>{x.exit_walk?.avg_price ?? '–'}</td><td>{x.exit_walk?.slippage_bps ?? '–'}</td>
        <td>{x.exit_time?.minutes != null ? `${x.exit_time.minutes} min` : <small>{x.exit_time?.problem}</small>}</td></tr>)}</tbody></table>
    <h4>Exposure per broker (counterparty)</h4>
    <table className="cfg-table compact"><thead><tr><th>Broker</th><th>Currency</th><th>Gross</th><th>Net</th><th>Accounts</th></tr></thead><tbody>{(b?.items ?? []).map((x: Row) =>
      <tr key={`${x.broker}${x.currency}`}><td>{x.broker}</td><td>{x.currency}</td><td>{money(x.gross)}</td><td>{money(x.net)}</td><td>{x.accounts.join(', ')}</td></tr>)}</tbody></table>
    <h4>Liquidity of what is held</h4>
    <p className="cfg-note">Spread now against its 30-day normal at our fills, and the slippage paid. “Wide” = more than twice normal.</p>
    <table className="cfg-table compact"><thead><tr><th>Symbol</th><th>Spread now %</th><th>Normal %</th><th>Ratio</th><th>Avg slippage</th><th>Fills 30 d</th><th></th></tr></thead><tbody>{(l?.items ?? []).map((x: Row) =>
      <tr key={`${x.account_id}${x.symbol}`}><td>{x.symbol}</td><td>{x.spread_pct_now ?? '–'}</td><td>{x.spread_pct_normal ?? '–'}</td><td>{x.spread_ratio ?? '–'}</td><td>{x.avg_slippage ?? '–'}</td><td>{x.fills_30d}</td>
        <td>{x.flag && pill(x.flag, 'warn')}</td></tr>)}</tbody></table></section>;
}

export function RiskAttribution() {
  const [d, error] = useData<Row>('trading/risk/attribution', 30_000);
  return <section className="intel"><Msg error={error} /><p className="cfg-note">Today's realised P&amp;L and the open unrealised P&amp;L per strategy (manual trading shown as Manual), per currency.</p>
    <table className="cfg-table compact"><thead><tr><th>Strategy</th><th>Currency</th><th>Realised</th><th>Open</th><th>Fills</th><th>Runs</th><th>Symbols</th></tr></thead><tbody>{(d?.items ?? []).map((x: Row) =>
      <tr key={`${x.strategy}${x.currency}`}><td>{x.strategy}</td><td>{x.currency}</td><td className={Number(x.realised) >= 0 ? 'up' : 'down'}>{money(x.realised)}</td><td>{money(x.open_unrealised)}</td>
        <td>{x.fills}</td><td>{x.runs}</td><td>{x.symbols.join(', ')}</td></tr>)}</tbody></table></section>;
}

export function RiskReports({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/reports', 60_000);
  const [r, setR] = useState<Row | null>(null), [err, setErr] = useState('');
  const make = async () => { try { await api('trading/risk/reports', 'POST'); reload(); } catch (e) { setErr((e as Error).message); } };
  const show = async (x: Row) => { try { setR(await api(`trading/risk/reports/${x.id}`)); } catch (e) { setErr((e as Error).message); } };
  const download = () => { if (!r) return; const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(r.content, null, 2)], { type: 'application/json' }));
    a.download = `risk-report-${r.trading_day}.json`; a.click(); };
  return <section className="intel"><Msg error={error || err} />
    <p className="cfg-note">A daily report is frozen at the report time (Risk settings): cockpit, attribution, concentration, brokers, every breach and state change, every refusal and the cases.</p>
    {ctx.may('POST', '/api/trading/risk/reports', ctx.canOps || ctx.canRisk) && <div className="intel-bar"><button onClick={() => void make()}>Make a report now</button></div>}
    <table className="cfg-table compact"><tbody>{(d?.items ?? []).map((x: Row) => <tr key={x.id} onClick={() => void show(x)} style={{ cursor: 'pointer' }}><td>{x.trading_day}</td><td>{pill(x.kind)}</td><td>{x.created_by}</td><td>{when(x.at)}</td></tr>)}</tbody></table>
    {r && <div className="st-card"><b>{r.kind} report · {r.trading_day}</b> <button onClick={download}>Download JSON</button>
      <Kpis items={[['Breaches & states', r.content.breaches?.length ?? 0], ['Refused orders', r.content.refused?.length ?? 0], ['Cases', r.content.cases?.length ?? 0],
        ['Worst utilisation', `${r.content.cockpit?.headline?.worst_utilisation_pct ?? '–'}%`]]} />
      <EventList rows={(r.content.breaches ?? []).slice(-20)} /></div>}
  </section>;
}

/* ---------- Health and settings ---------- */

export function RiskHealth({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/health', 10_000);
  const [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const run = async () => { try { const r = await api('trading/risk/monitor/run', 'POST'); setMsg(`Ran in ${r.ms} ms; ${r.errors.length} error(s).`); reload(); } catch (e) { setErr((e as Error).message); } };
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <Kpis items={[['Status', d?.status ?? '…', '', d?.status === 'OK' ? '' : 'warn'], ['Last good run', d?.age_seconds != null ? `${d.age_seconds} s ago` : 'never'],
      ['Runs last hour', d?.hour?.n ?? '–'], ['Avg ms', d?.hour?.ms ?? '–'], ['Failed runs', d?.hour?.failed ?? '–'], ['Lease holder', d?.lease?.holder ?? '–']]} />
    {d?.degraded && <p className="cfg-error">Degraded: {d.degraded.why}. New risk is refused ({d.degraded.state}) until the monitor is current again.</p>}
    {d?.status === 'NEVER_RUN' && <p className="cfg-note">The monitor has not run yet. It starts inside the API (COREI_RISK=off disables it) or as the optional service corei-os-mini-risk.</p>}
    <p className="cfg-note">Operational signals now: {Object.entries(d?.signals ?? {}).map(([k, v]) => `${k.toLowerCase().replace(/_/g, ' ')} ${v}`).join(' · ')}.</p>
    {(ctx.canOps || ctx.canRisk) && <button onClick={() => void run()}>Run the monitor now</button>}
    <h4>Recent runs</h4><table className="cfg-table compact"><tbody>{(d?.recent ?? []).map((r: Row) => <tr key={r.id}><td>{when(r.at)}</td><td>{r.holder}</td><td>{r.ms} ms</td>
      <td>{r.accounts} accounts</td><td>{r.events} events</td><td>{(r.errors ?? []).map((e: Row) => `${e.stage}: ${e.error}`).join('; ')}</td></tr>)}</tbody></table></section>;
}

export function RiskSettings({ ctx }: { ctx: Ctx }) {
  const [d, error, reload] = useData<Row>('trading/risk/settings', 0);
  const [text, setText] = useState(''), [reason, setReason] = useState(''), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const v: Row = d?.values ?? {};
  const current = text || (d ? JSON.stringify(v, null, 2) : '');
  const patch = (k: string, val: unknown) => setText(JSON.stringify({ ...JSON.parse(current || '{}'), [k]: val }, null, 2));
  const cur: Row = (() => { try { return JSON.parse(current || '{}'); } catch { return v; } })();
  const save = async (e: FormEvent) => { e.preventDefault(); setErr(''); setMsg('');
    try { await api('trading/risk/settings', 'PUT', { values: JSON.parse(current), reason }); setMsg('Saved.'); setText(''); setReason(''); reload(); } catch (x) { setErr((x as Error).message); } };
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <form className="cfg-form" onSubmit={save} aria-label="Risk intelligence settings">
      <label>Risk mode <select value={cur.mode ?? ''} onChange={e => patch('mode', e.target.value)}>{(d?.modes ?? []).map((m: string) => <option key={m}>{m}</option>)}</select></label>
      <small className="cfg-note">Retail: automatic responses, behaviour guard on. Professional: automatic with approvals for flatten. Institutional: approval-led, automatic HALT at 100%.</small>
      <label>Monitor every (s) <input type="number" min={1} max={60} value={cur.monitor_seconds ?? 5} onChange={e => patch('monitor_seconds', Number(e.target.value))} /></label>
      <label><input type="checkbox" checked={!!cur.monitor_required} onChange={e => patch('monitor_required', e.target.checked)} /> Refuse new risk when the monitor is behind</label>
      <label>Behind after (s) <input type="number" min={15} max={3600} value={cur.degraded_after_seconds ?? 60} onChange={e => patch('degraded_after_seconds', Number(e.target.value))} /></label>
      <label>When degraded <select value={cur.degraded_state ?? 'REDUCING'} onChange={e => patch('degraded_state', e.target.value)}><option>REDUCING</option><option>HALTED</option></select></label>
      <label>On halt, cancel <select value={cur.default_cancel_on_halt ?? 'RISK_ADDING'} onChange={e => patch('default_cancel_on_halt', e.target.value)}><option value="NONE">nothing</option><option value="RISK_ADDING">risk-adding orders</option><option value="ALL">all working orders</option></select></label>
      <label>Approval escalates after (min) <input type="number" min={1} max={1440} value={cur.approval_timeout_minutes ?? 15} onChange={e => patch('approval_timeout_minutes', Number(e.target.value))} /></label>
      <label>Daily report at <input value={cur.report_time ?? '18:00'} onChange={e => patch('report_time', e.target.value)} /></label>
      {(['UNKNOWN_ORDER', 'RECON_BREAK', 'FEED_FROZEN'] as const).map(s => <label key={s}>{s.toLowerCase().replace(/_/g, ' ')} → <select value={cur.ops_signals?.[s] ?? 'REDUCING'}
        onChange={e => patch('ops_signals', { ...(cur.ops_signals ?? {}), [s]: e.target.value })}><option>NONE</option><option>REDUCING</option><option>HALTED</option></select></label>)}
      <label><input type="checkbox" checked={!!cur.behaviour?.on} onChange={e => patch('behaviour', { ...(cur.behaviour ?? {}), on: e.target.checked })} /> Behaviour guard (always on in Retail)</label>
      <label><input type="checkbox" checked={!!cur.event_block?.on} onChange={e => patch('event_block', { ...(cur.event_block ?? {}), on: e.target.checked })} /> Block new risk around high-impact events</label>
      <label><input type="checkbox" checked={!!cur.india_span?.gate} onChange={e => patch('india_span', { ...(cur.india_span ?? {}), gate: e.target.checked })} /> Indian F&amp;O margin in the gate: SPAN-style (else notional ÷ leverage)</label>
      <label><input type="checkbox" checked={!!cur.correlation_sizing?.on} onChange={e => patch('correlation_sizing', { ...(cur.correlation_sizing ?? {}), on: e.target.checked })} /> Size new strategy positions by correlation with the book</label>
      <label><input type="checkbox" checked={cur.risk_graphs?.on !== false} onChange={e => patch('risk_graphs', { ...(cur.risk_graphs ?? {}), on: e.target.checked })} /> Run my risk-check graphs in the gate</label>
      <label>A risk graph that cannot run <select value={cur.risk_graphs?.on_error ?? 'REFUSE'} onChange={e => patch('risk_graphs', { ...(cur.risk_graphs ?? {}), on_error: e.target.value })}><option value="REFUSE">refuses (fail closed)</option><option value="WARN">warns</option></select></label>
      <label>Depth fresh for (s) <input type="number" min={1} max={300} value={cur.depth?.max_age_seconds ?? 10} onChange={e => patch('depth', { ...(cur.depth ?? {}), max_age_seconds: Number(e.target.value) })} /></label>
      <label>Exit participation (% of volume) <input type="number" min={1} max={100} value={cur.depth?.participation_pct ?? 10} onChange={e => patch('depth', { ...(cur.depth ?? {}), participation_pct: Number(e.target.value) })} /></label>
      <details><summary>All settings (JSON: no-trade windows, square-off times, behaviour thresholds, event window, adaptive look-back)</summary>
        <textarea rows={18} style={{ width: '100%', fontFamily: 'monospace' }} value={current} onChange={e => setText(e.target.value)} aria-label="Risk settings JSON" />
        <small className="cfg-note">no_trade_windows: [{'{'}"start":"HH:MM","end":"HH:MM","zone":"Asia/Kolkata","days":[1,2,3,4,5]{'}'}] · square_off: [{'{'}"scope":"ACCOUNT","target_id":"…","time":"15:15","zone":"Asia/Kolkata"{'}'}]</small></details>
      <label>Reason <input value={reason} onChange={e => setReason(e.target.value)} required minLength={5} /></label>
      <button disabled={!ctx.canRisk || reason.trim().length < 5}>Save</button></form></section>;
}

/* ---------- 1.29.0: SPAN margin (India F&O) ---------- */

export function RiskSpan({ ctx }: { ctx: Ctx }) {
  const [acc] = useData<Row>('config/accounts', 0);
  const [account, setAccount] = useState(''), [mode, setMode] = useState('');
  const q = account ? `?account_id=${account}${mode ? `&mode=${mode}` : ''}` : '';
  const [d, error, reload] = useData<Row>(`trading/risk/span${q}`, 30_000, [q]);
  const [edit, setEdit] = useState<Row | null>(null), [err, setErr] = useState(''), [msg, setMsg] = useState(''), [open, setOpen] = useState('');
  const save = async (e: FormEvent) => { e.preventDefault(); if (!edit) return; setErr(''); setMsg('');
    try { await api('trading/risk/span/params', 'PUT', edit); setMsg(`Saved ${edit.underlying}.`); setEdit(null); reload(); } catch (x) { setErr((x as Error).message); } };
  const m: Row | undefined = d?.margin;
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <p className="cfg-note">Indian index and stock F&amp;O margined the way the clearing corporation does it: the whole position of an underlying is revalued under 16 scenarios
      (price ±⅓, ⅔ and the full scan range, volatility up and down, two extreme moves counted at 35%), the worst loss is the SPAN margin (at least the short-option minimum),
      plus exposure margin. Black-76 on the forward and ATM volatility of the latest option-chain read. In the pre-trade gate: {d?.gate ? <b>on</b> : <b>off</b>} (Risk settings ›
      india_span.gate); limit MAX_SPAN_MARGIN_PCT works either way. <b>Parameters marked ILLUSTRATIVE are not the exchange's</b> — load the values from the NSE/BSE SPAN risk parameter file.
      Your broker's margin is the binding figure.</p>
    <div className="intel-bar"><label>Account <select value={account} onChange={e => setAccount(e.target.value)}><option value="">— choose —</option>{(acc?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code}</option>)}</select></label>
      <label>Book <select value={mode} onChange={e => setMode(e.target.value)}><option value="">all</option><option>PAPER</option><option>BROKER</option></select></label></div>
    {m && <><Kpis items={[['F&O margin (INR)', money(m.total, 'INR')], ['Underlyings', m.underlyings.length], ['Complete', m.complete ? 'yes' : 'no', m.problems.join('; '), m.complete ? '' : 'warn']]} />
      <table className="cfg-table compact"><thead><tr><th>Underlying</th><th>Forward</th><th>Vol %</th><th>Scan risk</th><th>Short-option min</th><th>SPAN</th><th>Exposure</th><th>Total</th><th>Params</th><th></th></tr></thead>
        <tbody>{m.underlyings.map((u: Row) => <tr key={u.underlying}><td>{u.underlying}</td>{u.complete ? <><td>{u.forward}</td><td>{u.vol_pct}</td><td>{money(u.scan_risk)}</td><td>{money(u.short_option_minimum)}</td>
          <td>{money(u.span)}</td><td>{money(u.exposure_margin)}</td><td><b>{money(u.total)}</b></td><td>{pill(u.params_source, u.params_source === 'ILLUSTRATIVE' ? 'warn' : 'ok')} v{u.params_version}</td>
          <td><button onClick={() => setOpen(open === u.underlying ? '' : u.underlying)}>{open === u.underlying ? 'Hide' : 'Scenarios'}</button></td></> : <td colSpan={9} className="cfg-error">{u.problem}</td>}</tr>)}</tbody></table>
      {m.underlyings.filter((u: Row) => u.underlying === open && u.complete).map((u: Row) => <div key={u.underlying} className="st-card"><b>{u.underlying}: 16 scenarios (worst #{u.worst_scenario})</b>
        <table className="cfg-table compact"><tbody>{u.scenarios.map((x: Row) => <tr key={x.scenario} className={x.scenario === u.worst_scenario ? 'down' : ''}><td>#{x.scenario}</td><td>price {x.price_move_pct}%</td><td>vol {x.vol}</td><td>{money(x.pnl)}</td></tr>)}</tbody></table>
        <small>Legs: {u.legs.map((l: Row) => `${l.symbol} ${l.quantity}`).join(', ')} · net option value {money(u.net_option_value)}</small></div>)}</>}
    <h4>Parameters per underlying</h4>
    <table className="cfg-table compact"><thead><tr><th>Underlying</th><th>Price scan %</th><th>Vol scan %</th><th>Short-option min %</th><th>Exposure %</th><th>Extreme ×/cover</th><th>Default vol %</th><th>Source</th><th></th></tr></thead>
      <tbody>{(d?.params ?? []).map((p: Row) => <tr key={p.underlying}><td>{p.underlying === '*' ? 'any other' : p.underlying}</td><td>{p.price_scan_pct}</td><td>{p.vol_scan_pct}</td><td>{p.short_option_min_pct}</td>
        <td>{p.exposure_pct}</td><td>{p.extreme_multiple} / {p.extreme_cover}</td><td>{p.default_vol_pct}</td><td>{pill(p.source, p.source === 'ILLUSTRATIVE' ? 'warn' : 'ok')} v{p.version}</td>
        <td>{ctx.canRisk && <button onClick={() => setEdit({ underlying: p.underlying, price_scan_pct: p.price_scan_pct, vol_scan_pct: p.vol_scan_pct, short_option_min_pct: p.short_option_min_pct,
          exposure_pct: p.exposure_pct, extreme_multiple: p.extreme_multiple, extreme_cover: p.extreme_cover, default_vol_pct: p.default_vol_pct, source: p.source === 'ILLUSTRATIVE' ? '' : p.source, reason: '' })}>Edit</button>}</td></tr>)}</tbody></table>
    {ctx.canRisk && !edit && <button onClick={() => setEdit({ underlying: '', price_scan_pct: '10', vol_scan_pct: '5', short_option_min_pct: '4', exposure_pct: '3.5', extreme_multiple: '2', extreme_cover: '0.35', default_vol_pct: '25', source: '', reason: '' })}>Add an underlying</button>}
    {edit && <form className="cfg-form" onSubmit={save} aria-label="SPAN parameters">
      {(['underlying', 'price_scan_pct', 'vol_scan_pct', 'short_option_min_pct', 'exposure_pct', 'extreme_multiple', 'extreme_cover', 'default_vol_pct', 'source', 'reason'] as const).map(k =>
        <label key={k}>{k.replace(/_/g, ' ')} <input value={edit[k] ?? ''} onChange={e => setEdit({ ...edit, [k]: e.target.value })} required={k !== 'extreme_multiple' && k !== 'extreme_cover' && k !== 'default_vol_pct'} /></label>)}
      <small className="cfg-note">Source: where the numbers come from (e.g. “NSE SPAN file 2026-12-08”).</small>
      <div className="intel-bar"><button>Save</button><button type="button" onClick={() => setEdit(null)}>Cancel</button></div></form>}
  </section>;
}

/* ---------- 1.29.0: correlation ---------- */

export function RiskCorrelation() {
  const [acc] = useData<Row>('config/accounts', 0);
  const [account, setAccount] = useState('');
  const [d, error] = useData<Row>(account ? `trading/risk/correlation?account_id=${account}` : null, 60_000, [account]);
  const names = d?.matrix ? Object.keys(d.matrix) : [];
  const shade = (v: string | null) => { const x = Number(v); return v == null ? undefined : { background: x >= 0 ? `rgba(200,60,60,${Math.min(0.6, Math.abs(x) * 0.6)})` : `rgba(60,140,200,${Math.min(0.6, Math.abs(x) * 0.6)})` }; };
  return <section className="intel"><Msg error={error} />
    <p className="cfg-note">How the positions of one account move together (EWMA correlation, λ 0.94). Diversification ratio = stand-alone risks added up ÷ the book's risk
      (1 = everything moves as one). With Risk settings › correlation_sizing.on, a new strategy position that doubles up on what is held is sized down
      (1 − strength × weighted correlation, never below the floor, never enlarged).</p>
    <label>Account <select value={account} onChange={e => setAccount(e.target.value)}><option value="">— choose —</option>{(acc?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code}</option>)}</select></label>
    {d && <><Kpis items={[['Positions', d.positions], ['Shared returns', d.observations ?? '–'], ['Diversification ratio', d.diversification_ratio ?? '–'], ['Book risk (1 bar)', d.portfolio_vol ?? '–']]} />
      {d.note && <p className="cfg-note">{d.note}</p>}
      {d.matrix && <table className="cfg-table compact"><thead><tr><th></th>{names.map(n => <th key={n}>{n}</th>)}</tr></thead>
        <tbody>{names.map(a => <tr key={a}><th>{a}</th>{names.map(b => <td key={b} style={shade(d.matrix[a][b])}>{d.matrix[a][b] ?? '–'}</td>)}</tr>)}</tbody></table>}</>}
  </section>;
}
