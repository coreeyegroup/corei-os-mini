/* Market data: what is collected, from where, how it is kept, how good it is.
 * Live prices and collectors · Plans (matrix + form with size estimate) · Quality and
 * broker comparison · Events · Backfill · Controls · Archive and backups. */
import { FormEvent, useEffect, useMemo, useState } from 'react';
import { api, Field } from './Configuration';
import FloatingWindow from './FloatingWindow';
import SourceBoard, { HEALTH } from './SourceBoard';
import { SignIn } from './Infrastructure';
import { useAudience } from './audience';
import { clearPlanFocus, digitsOf, goto, openPlan, usePlanFocus, useSection } from './nav';
import { NextStep } from './NextStep';
import { StageBar, Workspace } from './StageShell';
import { Formulas } from './SignalLibrary';
import { SubWorkspace } from './SubWorkspace';
import { publishSections } from './nav';
import { useViewVisible } from './visibility';
import './configuration.css';
import './infrastructure.css';
import './marketdata.css';
import { splitSource } from './source';

type Row = Record<string, any>;
type Tab = 'workspace' | 'dashboard' | 'live' | 'plans' | 'quality' | 'gaps' | 'events' | 'backfill' | 'controls' | 'archive' | 'formulas';
const TABS: { id: Tab; label: string; hint: string }[] = [
  { id: 'workspace', label: 'All panels', hint: 'Every item of market data on one page — sources, live table, plans, quality, events, backfill, controls, archive — each opens and closes.' },
  { id: 'dashboard', label: 'Dashboard', hint: 'Stage 1 · collect and watch: workspaces › sources › instruments. Add instruments per source, pause, backfill, details. Comparing and charting across sources is Stage 2 · Market intelligence.' },
  { id: 'live', label: 'Table', hint: 'Latest price per account and symbol, its age and quality, and each collector.' },
  { id: 'plans', label: 'Collection plans', hint: 'What is collected, from which account, when, and how long it is kept.' },
  { id: 'backfill', label: 'Backfill', hint: 'Fetch bars from the broker’s history. Live bars are never overwritten.' },
  { id: 'quality', label: 'Quality', hint: 'Latency, gaps, frozen prices, spreads, spikes and deviation from other sources — compare brokers.' },
  { id: 'gaps', label: 'Gaps & collector', hint: 'Nightly scan: minutes the market was open with no stored bar, and their backfill. Which collector holds the lease.' },
  { id: 'events', label: 'Events', hint: 'Outages, gaps, feed switches, backfills, archive, fingerprint checks, backups and disk.' },
  { id: 'formulas', label: 'Calculations & formulas', hint: 'How bars, latency, the feed quality score, spikes and deviation are calculated.' },
  { id: 'controls', label: 'Controls', hint: 'Pause collection for everything or one account. Separate from order sending.' },
  { id: 'archive', label: 'Archive', hint: 'History files with fingerprints, and backups. Query history under Infrastructure › History.' },
];
const FRAMES = ['S1', 'M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const DAYS = [[1, 'Mon'], [2, 'Tue'], [3, 'Wed'], [4, 'Thu'], [5, 'Fri'], [6, 'Sat'], [7, 'Sun']] as const;
const when = (v?: string | null) => v ? new Date(v).toLocaleString() : '—';
const ago = (v?: number | string | null) => { const s = v == null || v === '' ? null : Math.max(0, Number(v)); return s == null || !Number.isFinite(s) ? '—' : s < 1 ? 'now' : s < 60 ? `${s.toFixed(s < 10 ? 1 : 0)} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`; };
const num = (v: any, d: any = 5) => v == null || v === '' || !Number.isFinite(Number(v)) ? '—' : Number(v).toFixed(Number(d) || 0);
const scoreClass = (v?: number | string | null) => { const s = v == null ? null : Number(v); return s == null || !Number.isFinite(s) ? '' : s >= 80 ? 'ok' : s >= 50 ? 'warn' : 'bad'; };

const groupOf = (id: string) => id === 'workspace' ? 'All' : ['dashboard', 'live'].includes(id) ? 'Watch' : ['plans', 'backfill'].includes(id) ? 'Collect' : ['quality', 'gaps', 'events', 'formulas'].includes(id) ? 'Check' : 'Control';

/** S-2.5 / S-2.2: what the nightly gap scan found, and which collector collects now (a second one waits on standby). */
function Gaps() {
  const [rows, setRows] = useState<Row[] | null>(null), [held, setHeld] = useState<Row | null>(null), [err, setErr] = useState('');
  useEffect(() => { Promise.all([api('md/gaps'), api('md/leases')]).then(([g, l]) => { setRows(g.items); setHeld(l.items[0] ?? null); })
    .catch(e => setErr((e as Error).message)); }, []);
  if (err) return <p role="alert" className="cfg-error">{err}</p>;
  if (!rows) return <p className="cfg-note">Loading…</p>;
  return <div className="cfg-pane">
    <p className="cfg-note" aria-label="Collector lease">{held ? <>Collecting: <b>{held.holder}</b> (lease renewed {when(held.renewed_at)}, {held.live ? 'live' : 'expired — a standby collector may take over'}).</>
      : 'No collector holds the lease yet.'} A second collector on another machine waits on standby and takes over if this one stops renewing.</p>
    {rows.length === 0 ? <p className="cfg-empty">The nightly scan found no missing stretches.</p> :
      <table className="cfg-table" aria-label="Gaps"><thead><tr><th>Day</th><th>Plan</th><th>Open minutes</th><th>Stored bars</th><th>Missing stretches (UTC)</th><th>Backfill</th></tr></thead>
        <tbody>{rows.map(g => <tr key={g.plan_id + g.day}><td>{String(g.day).slice(0, 10)}</td><td>{g.code} · {g.broker_symbol}</td><td>{g.expected_minutes}</td><td>{g.stored_minutes}</td>
          <td>{(g.missing ?? []).map(([a, b]: string[]) => `${a.slice(11, 16)}–${b.slice(11, 16)}`).join(', ')}</td><td>{g.backfill_queued ? 'queued' : 'waits for the next night'}</td></tr>)}</tbody></table>}
  </div>;
}

export default function MarketData() {
  const aud = useAudience();   // 1.40.0 (DEC-192): Archive is the platform team's; plans, backfill and gaps are advanced
  const [user, setUser] = useState<Row | null | undefined>(undefined), [tab0, setTab] = useSection<Tab>('Market data', 'workspace', TABS.map(t => t.id));
  const tabs = TABS.filter(t => aud.sees(`Market data:${t.id}`) || (t.id === tab0 && aud.opens(`Market data:${t.id}`))), shown = tabs.map(t => t.id).join(',');
  useEffect(() => { publishSections('Market data', tabs.map(t => ({ id: t.id, label: t.label, group: groupOf(t.id) }))); }, [shown]);   // eslint-disable-line react-hooks/exhaustive-deps
  const tab: Tab = tabs.some(t => t.id === tab0) ? tab0 : 'workspace';
  useEffect(() => {
    const check = () => void api('operator/session').then(s => setUser(s?.username ? s : null)).catch(() => setUser(null));
    check();
    window.addEventListener('corei-session', check);
    return () => window.removeEventListener('corei-session', check);
  }, []);
  if (user === undefined) return <div className="content"><p>Checking sign-in…</p></div>;
  if (user === null) return <SignIn title="MARKET DATA" done={s => setUser(s)} />;
  const canEdit = (user.roles ?? []).includes('TRADING_OPS');
  const current = tabs.find(t => t.id === tab) ?? TABS[0];
  const panel = (t: Tab) => t === 'dashboard' ? <SourceBoard canEdit={canEdit} /> : t === 'live' ? <Live /> : t === 'plans' ? <Plans canEdit={canEdit} /> : t === 'quality' ? <Quality />
    : t === 'gaps' ? <Gaps /> : t === 'events' ? <Events /> : t === 'backfill' ? <Backfill canEdit={canEdit} /> : t === 'controls' ? <Controls canEdit={canEdit} /> : t === 'formulas' ? <Formulas stage="Market data" /> : <Archive />;
  return <div className="cfg md">
    <div className="cfg-topbar"><span className="eyebrow">MARKET DATA</span>
      <nav className="cfg-nav" aria-label="Market data sections">{tabs.map(t =>
        <button key={t.id} aria-current={tab === t.id ? 'page' : undefined} onClick={() => setTab(t.id)}><span>{t.label}</span></button>)}</nav>
      <div className="cfg-user">{user.username}</div></div>
    <section className="cfg-main">
      <StageBar view="Market data" title={current.label} hint={current.hint} />
      <SubWorkspace view="Market data" label="Market data" tab={tab} setTab={id => setTab(id as Tab)} items={tabs.map(t => ({ id: t.id, label: t.label, hint: t.hint, group: groupOf(t.id) }))}
        render={id => <div className="cfg-pane">{id === 'workspace' ? <Workspace view="Market data" groups={['Watch', 'Collect', 'Check', 'Control']} alone={x => setTab(x as Tab)}
          sections={tabs.filter(t => t.id !== 'workspace').map(t => ({ id: t.id, label: t.label, hint: t.hint, render: () => panel(t.id), group: groupOf(t.id) }))} />
          : panel(id as Tab)}</div>} />
    </section>
  </div>;
}

function useLoad<T>(path: string, every = 0): [T | null, string, () => Promise<void>] {
  const [data, setData] = useState<T | null>(null), [error, setError] = useState('');
  const load = async () => { try { setData(await api(path)); setError(''); } catch (e) { setError((e as Error).message); } };
  const visible = useViewVisible(); // a hidden sub-tab does not poll; shown again, it reloads
  useEffect(() => { if (!visible) return; void load(); if (!every) return; const t = window.setInterval(() => void load(), every); return () => window.clearInterval(t); }, [path, visible]);
  return [data, error, load];
}

/* ---------- live ---------- */

function Live() {
  const [latest, error] = useLoad<Row>('md/latest', 2000);
  const [collectors] = useLoad<Row>('md/collectors', 5000);
  const [plans] = useLoad<Row>('md/plans', 10000);
  const byKey = useMemo(() => Object.fromEntries((plans?.items ?? []).map((p: Row) => [`${p.account_id}|${p.broker_symbol}`, p])), [plans]);
  return <>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    {(collectors?.items ?? []).filter((c: Row) => c.problem).map((c: Row) => <div key={'p' + c.account_id} className={`md-problem ${c.state}`} role="alert">
      <strong>{c.account_name || c.account_code}: {c.problem.title}</strong>
      <p>{c.problem.detail}</p>
      <small>Broker said: <code>{c.problem.raw}</code> · {c.state === 'FAILED' ? 'retrying every 5 minutes' : 'retrying'} · <button className="link" onClick={() => goto('Configuration', 'accounts')}>Open the account</button></small>
    </div>)}
    <div className="md-collectors">{(collectors?.items ?? []).map((c: Row) => <div key={c.account_id} className={`md-collector ${c.state}`} title={c.account_code}>
      <span className={`infra-dot ${c.state === 'CONNECTED' ? 'OK' : c.state === 'RECONNECTING' ? 'WARN' : c.state === 'FAILED' ? 'FAIL' : ''}`} />
      <strong>{c.account_name || c.account_code}</strong><span>{({ CONNECTED: 'live', RECONNECTING: 'reconnecting', FAILED: 'login refused', STARTING: 'starting', STOPPED: 'stopped', PAUSED: 'paused', UNSUPPORTED: 'not supported yet' } as Row)[c.state] ?? c.state.toLowerCase()}</span>
      <small>{c.host ? `${c.host}:${c.port}` : ''}{c.lag_ms != null ? ` · lag ${Math.round(Number(c.lag_ms))} ms` : ''} · {c.subscribed} symbol{c.subscribed === 1 ? '' : 's'} · {Number(c.ticks_total).toLocaleString()} prices
        {c.backlog ? ` · ${c.backlog} waiting` : ''} · updated {ago(c.heartbeat_age_seconds)} ago</small></div>)}
      {collectors && !collectors.items.length && <p className="cfg-note">No collector is running. Create a collection plan and start it; the collector picks it up within a few seconds.</p>}</div>
    <table className="cfg-table compact md-live"><thead><tr><th>Symbol</th><th>Account</th><th>Role</th><th className="num">Bid</th><th className="num">Ask</th>
      <th className="num">Spread</th><th className="num">Age</th><th className="num">Score</th></tr></thead>
      <tbody>{(latest?.items ?? []).map((l: Row) => { const p = byKey[`${l.account_id}|${l.broker_symbol}`] ?? {};
        const stale = Number(l.age_seconds) > (p.stale_seconds ?? 10);
        return <tr key={`${l.account_id}${l.broker_symbol}`}><td><strong>{l.broker_symbol}</strong>{p.instrument_symbol && p.instrument_symbol !== l.broker_symbol ? <small> · {p.instrument_symbol}</small> : null}</td>
          <td title={l.account_code}>{l.account_name || l.account_code}</td><td>{p.feed_role ? <span className={`cfg-pill ${p.active_feed ? 'ok' : ''}`}>{p.feed_role.toLowerCase()}{p.active_feed ? ' · active' : ''}</span> : '—'}</td>
          <td className="num">{num(l.bid, digitsOf(l))}</td><td className="num">{num(l.ask, digitsOf(l))}</td>
          <td className="num">{l.bid && l.ask ? Math.round((Number(l.ask) - Number(l.bid)) * 10 ** digitsOf(l)) : '—'}</td>
          <td className={`num ${stale ? 'md-bad' : ''}`}>{ago(l.age_seconds)}</td>
          <td className="num"><span className={`md-score ${scoreClass(l.score)}`}>{l.score ?? '—'}</span></td></tr>; })}
        {latest && !latest.items.length && <tr><td colSpan={8} className="infra-placeholder">No prices yet{(collectors?.items ?? []).some((c: Row) => c.problem) ? ' — see the problem above' : ''}.</td></tr>}</tbody></table>
  </>;
}

/* ---------- plans ---------- */

export const BLANK: Row = { code: '', account_id: '', broker_symbol: '', instrument_id: '', purpose: 'RESEARCH', feed_role: 'PRIMARY', data_types: ['QUOTES', 'BARS'],
  bar_timeframes: ['M1'], depth_levels: 0, schedule: 'ALWAYS', window_start: '', window_end: '', window_days: [1, 2, 3, 4, 5], conflate_ms: 0, hot_days: 14,
  bars_hot_days: 365, archive: true, backfill_from: '', backfill_per_minute: 30, max_latency_ms: 1500, max_gap_seconds: 60, max_spread_points: '',
  stale_seconds: 10, on_breach: 'ALERT' };

// Only the fields a plan accepts are sent (0.68.0): read-only fields the server adds later (health, errors…) can
// no longer break saving ("Extra inputs are not permitted").
const PLAN_FIELDS = ['code', 'name', 'account_id', 'broker_symbol', 'instrument_id', 'purpose', 'feed_role', 'data_types', 'bar_timeframes', 'depth_levels',
  'schedule', 'window_start', 'window_end', 'window_days', 'conflate_ms', 'hot_days', 'bars_hot_days', 'archive', 'backfill_from', 'backfill_per_minute',
  'max_latency_ms', 'max_gap_seconds', 'max_spread_points', 'stale_seconds', 'on_breach'];
function body(f: Row): Row {
  const out: Row = Object.fromEntries(PLAN_FIELDS.filter(k => k in f).map(k => [k, f[k]]));
  out.name = out.name ?? '';
  for (const k of ['instrument_id', 'window_start', 'window_end', 'backfill_from', 'max_spread_points']) if (out[k] === '' || out[k] == null) out[k] = null;
  for (const k of ['depth_levels', 'conflate_ms', 'hot_days', 'bars_hot_days', 'backfill_per_minute', 'max_latency_ms', 'max_gap_seconds', 'stale_seconds']) out[k] = Number(out[k]);
  if (out.max_spread_points != null) out.max_spread_points = Number(out.max_spread_points);
  return out;
}

/** 1.50.0 (L-01): the plans the disk guard paused, and one audited step for a person to resume them once the disk is below
 *  the pause level. Never hidden (a paused plan collects nothing); nothing resumes by itself. */
function DiskPaused({ canEdit, changed }: { canEdit: boolean; changed: unknown }) {
  const [d, setD] = useState<Row | null>(null), [msg, setMsg] = useState(''), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const load = () => void api('md/plans/disk-paused').then(setD).catch(() => setD(null));
  useEffect(() => { load(); }, [changed]);   // with every reload of the plans list (10 s)
  const resume = async () => {
    const reason = window.prompt(`Resume ${d?.items.length} plan(s) the disk guard paused. Reason (kept in the audit log)`)?.trim() ?? '';
    if (reason.length < 3) return;
    setBusy(true); setErr(''); setMsg('');
    try { const r = await api('md/plans/disk-paused/resume', 'POST', { reason });
      setMsg(`Resumed: ${r.resumed.join(', ') || 'none'}.${r.skipped.length ? ` Not resumed: ${r.skipped.map((x: Row) => `${x.code ?? x.id} (${x.why})`).join('; ')}.` : ''}`);
      load(); window.dispatchEvent(new Event('corei-md-plans-changed')); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  if (!d?.items?.length && !msg) return null;
  const k = d?.disk ?? {};
  return <div className="md-disk-paused" aria-label="Paused by the disk guard">
    {err && <p role="alert" className="cfg-error">{err}</p>}
    {msg && <p aria-live="polite" className="cfg-ok">{msg}</p>}
    {!!d?.items?.length && <p className={`next-step ${d.can_resume ? 'todo' : 'wait'} warn`} role="status"><b>Paused by the disk guard:</b>
      <span>{d.items.length} plan(s) collect nothing: {d.items.map((p: Row) => `${p.code} (${p.broker_symbol}, ${p.account_code})`).join(', ')}.
        {' '}Disk now {k.used_pct ?? '?'}% full, {k.free_gb ?? '?'} GB free (the guard pauses at {k.pause_pct}%). {d.why_not ?? 'The disk is below the pause level.'}</span>
      <button type="button" onClick={load}>Check again</button>
      {canEdit && <button type="button" className={d.can_resume ? 'primary' : undefined} disabled={!d.can_resume || busy} onClick={() => void resume()}>{busy ? 'Resuming…' : `Resume all ${d.items.length} →`}</button>}</p>}
  </div>;
}

function Plans({ canEdit }: { canEdit: boolean }) {
  const [plans, error, reload] = useLoad<Row>('md/plans', 10000);
  const [accounts] = useLoad<Row>('config/accounts');
  const [instruments] = useLoad<Row>('config/instruments');
  const [draft, setDraft] = useState<Row | null>(null);
  const [savedPlan, setSavedPlan] = useState<{ plan: Row; notice: string } | null>(null);
  const [view, setView] = useState<'matrix' | 'list'>('list');
  const items: Row[] = plans?.items ?? [];
  const focusPlan = usePlanFocus();
  const linkedPlan = items.find(p => p.id === focusPlan);
  const savedMatch = savedPlan?.plan.id === focusPlan ? savedPlan : null;
  const open = focusPlan
    ? !error && (savedMatch && (!linkedPlan || linkedPlan.version < savedMatch.plan.version) ? savedMatch.plan : linkedPlan)
    : draft;
  const newPlan = () => { if (focusPlan) clearPlanFocus(); setSavedPlan(null); setDraft({ ...BLANK }); };
  const close = () => { if (focusPlan) clearPlanFocus(); setSavedPlan(null); setDraft(null); };
  const usedAccounts = [...new Map(items.map(p => [p.account_id, p.account_name || p.account_code])).entries()];
  const usedInstruments = [...new Map(items.map(p => [p.instrument_id ?? `sym:${p.broker_symbol}`, p.instrument_symbol ?? p.broker_symbol])).entries()];
  return <>
    <div className="infra-toolbar">
      <div className="md-seg" role="group" aria-label="View"><button aria-pressed={view === 'list'} onClick={() => setView('list')}>List</button><button aria-pressed={view === 'matrix'} onClick={() => setView('matrix')}>Matrix</button></div>
      <span className="infra-spacer" />
      {canEdit && <button className="primary" onClick={newPlan}>New collection plan</button>}
    </div>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    <DiskPaused canEdit={canEdit} changed={plans} />
    {plans && (() => { const todo = items.find(p => p.next_step);   // 0.77.0: the first plan that needs something, with the way in
      return !items.length ? <NextStep text="Add a collection plan: choose an account and a symbol to collect." action={canEdit ? 'New plan' : undefined} onAction={newPlan} />
        : todo ? <NextStep text={`${todo.code} (${todo.broker_symbol}): ${todo.next_step}`} action="Open" onAction={() => openPlan(todo.id)} />
        : <NextStep tone="done" label="All set" text="Every plan is collecting or waiting for its market to open." />; })()}
    {view === 'matrix' ? <div className="infra-grid md-matrix"><table><thead><tr><th>Instrument / symbol</th>{usedAccounts.map(([id, code]) => <th key={id}>{code}</th>)}</tr></thead>
      <tbody>{usedInstruments.map(([key, label]) => <tr key={key}><td><strong>{label}</strong></td>{usedAccounts.map(([aid]) => {
        const p = items.find(x => x.account_id === aid && (x.instrument_id ?? `sym:${x.broker_symbol}`) === key);
        return <td key={aid} className={p ? 'md-cell' : 'infra-placeholder'} title={p ? `${p.name || p.code} · ${p.data_types.join(', ').toLowerCase()} · ${p.bar_timeframes.join(',')}${p.collector_error ? ' · ' + p.collector_error : ''}` : ''}>{p ? <button className="md-cell-line link" onClick={() => openPlan(p.id)} aria-label={`Open ${p.name || p.code} for ${p.account_name || p.account_code}`}>
          <span className={`sb-dot ${p.status === 'ACTIVE' ? (['LIVE', 'CLOSED'].includes(p.health) ? 'ok' : p.bid == null || ['ERROR', 'INVALID_SYMBOL', 'STALE'].includes(p.health) ? 'bad' : 'ok') : ''}`} />{p.status === 'ACTIVE' && p.health ? HEALTH[p.health] ?? p.health : p.status.toLowerCase()} · {p.feed_role.toLowerCase()}{p.active_feed ? '*' : ''}
          {p.bid == null ? <span className="md-nodata">{p.status === 'ACTIVE' ? 'no data' : ''}</span> : p.score != null && <span className={`md-score ${scoreClass(p.score)}`}>{p.score}</span>}</button> : '—'}</td>; })}</tr>)}
        {!items.length && <tr><td className="infra-placeholder">No plans yet.</td></tr>}</tbody></table></div>
      : <div className="cfg-scroll" tabIndex={0} role="region" aria-label="Collection plans table"><table className="cfg-table"><thead><tr><th>Plan</th><th>Account</th><th>Symbol</th><th>Instrument</th><th>Purpose</th><th>Role</th><th>Data</th><th>When</th><th>Keep</th><th>Status</th><th>Health</th><th>Next step</th></tr></thead>
        <tbody>{items.map(p => <tr key={p.id}><td><button className="link" onClick={() => openPlan(p.id)}>{p.code}</button>{p.name ? <><br /><small>{p.name}</small></> : null}</td><td title={p.account_code}>{p.account_name || p.account_code}</td><td>{p.broker_symbol}</td><td>{p.instrument_symbol ?? '—'}</td>
          <td>{p.purpose.replace('_', ' ').toLowerCase()}</td><td>{p.feed_role.toLowerCase()}</td><td>{p.data_types.join(', ').toLowerCase()}</td><td>{p.schedule.replace('_', ' ').toLowerCase()}</td>
          <td>{p.hot_days} d{p.archive ? ' → archive' : ''}</td><td><span className={`md-status ${p.status}`}>{p.status.toLowerCase()}</span>{p.pending_changes > 0 && <small> · awaiting approval</small>}</td>
          <td>{p.status === 'ACTIVE' && p.health ? <span className={`sb-plan H-${p.health}`} title={p.health_detail || undefined}>{HEALTH[p.health] ?? p.health}</span> : '—'}</td>
          <td className={p.next_step ? 'next-cell' : undefined}>{p.next_step || '—'}</td></tr>)}</tbody></table></div>}
    {focusPlan && !plans && !error && <p role="status">Loading the linked collection plan…</p>}
    {focusPlan && (error || plans && !open) && <div className="intel-bar"><p role="alert" className="cfg-error">The linked collection plan is unavailable.</p><button onClick={close}>Clear plan selection</button></div>}
    {open && <PlanWindow key={open.id ?? 'new'} plan={open} canEdit={canEdit} accounts={accounts?.items ?? []} instruments={instruments?.items ?? []}
      initialNotice={savedMatch?.notice} close={close} saved={(plan, notice) => {
        setSavedPlan({ plan, notice }); setDraft(null); openPlan(plan.id); void reload();
      }} />}
  </>;
}

export function PlanWindow({ plan, canEdit, accounts, instruments, close, saved, initialNotice = '' }: { plan: Row; canEdit: boolean; accounts: Row[]; instruments: Row[];
  close: () => void; saved: (p: Row, notice: string) => void; initialNotice?: string }) {
  const [f, setF] = useState<Row>(() => ({ ...BLANK, ...plan, instrument_id: plan.instrument_id ?? '', max_spread_points: plan.max_spread_points ?? '',
    backfill_from: plan.backfill_from ?? '', window_start: plan.window_start ?? '', window_end: plan.window_end ?? '' }));
  const [est, setEst] = useState<Row | null>(null), [estError, setEstError] = useState(''), [error, setError] = useState(''), [notice, setNotice] = useState(initialNotice);
  const [statusTo, setStatusTo] = useState<string | null>(null), [reason, setReason] = useState('');
  const isNew = !plan.id, locked = !canEdit || plan.status === 'ARCHIVED';
  // A trading feed needs an instrument; without one the plan just collects (Research). Picking an
  // instrument on a new plan makes it the trading feed, clearing it makes it Research again.
  const set = (k: string, v: unknown) => setF(k === 'instrument_id' && isNew
    ? { ...f, instrument_id: v, purpose: v ? 'TRADING_FEED' : (f.purpose === 'TRADING_FEED' ? 'RESEARCH' : f.purpose) } : { ...f, [k]: v });
  const toggle = (k: string, v: any) => set(k, f[k].includes(v) ? f[k].filter((x: any) => x !== v) : [...f[k], v]);
  useEffect(() => {
    if (!f.account_id || !f.broker_symbol || !f.code) { setEst(null); return; }
    const t = window.setTimeout(() => { void api('md/estimate', 'POST', body(f)).then(e => { setEst(e); setEstError(''); }).catch(e => { setEst(null); setEstError((e as Error).message); }); }, 400);
    return () => window.clearTimeout(t);
  }, [JSON.stringify(f)]);
  async function save(e: FormEvent) {
    e.preventDefault(); setError(''); setNotice('');
    try {
      let draft = f;
      // One step from a broker symbol (0.68.0): the COREI instrument and its symbol mapping are created from the
      // source's own details when the plan is saved, unless "research only" was chosen.
      if (isNew && picked && !f.instrument_id && autoInstrument) {
        const i = await api(`md/catalog/${f.account_id}/instrument`, 'POST', { broker_symbol: f.broker_symbol });
        setMade(m => [...m, i]); draft = { ...f, instrument_id: i.id, purpose: f.purpose === 'RESEARCH' ? 'TRADING_FEED' : f.purpose };
      }
      let reason = '';
      if (!isNew && (draft.account_id !== plan.account_id || draft.broker_symbol !== plan.broker_symbol)) {
        const r = window.prompt('You are changing where this plan collects from. Data already collected stays under the old source. Reason (audit log):');
        if (r === null) return;
        reason = r.trim();
      }
      const p = isNew ? await api('md/plans', 'POST', body(draft)) : await api(`md/plans/${plan.id}`, 'PUT', { ...body(draft), version: plan.version, ...(reason ? { reason } : {}) });
      const message = isNew && draft.instrument_id !== f.instrument_id ? 'Saved, with its instrument and symbol mapping.' : 'Saved.';
      saved(p, message); setNotice(message);
    }
    catch (err) { setError((err as Error).message); }
  }
  async function changeStatus(e: FormEvent) {
    e.preventDefault(); setError('');
    try { const r = await api(`md/plans/${plan.id}/status`, 'POST', { status: statusTo, version: plan.version, reason });
      if (r?.change_request) { setNotice(`Sent for approval: ${r.change_request.summary}. A second person approves it under Config › Approvals.`); }
      else { const message = `Plan ${String(statusTo).toLowerCase()}.`; saved(r, message); setNotice(message); }
      setStatusTo(null); setReason(''); }
    catch (err) { setError((err as Error).message); }
  }
  const account = accounts.find(a => a.id === f.account_id);
  // Broker symbol: searched in the source's own list (MT5 symbols, the Upstox file: NSE/BSE/MCX indices, stocks, F&O),
  // so nobody types "NSE_INDEX|Nifty Bank" by hand; picking it links or creates the COREI instrument.
  const [hits, setHits] = useState<Row[] | null>(null), [picked, setPicked] = useState<Row | null>(null), [made, setMade] = useState<Row[]>([]);
  const [insQ, setInsQ] = useState(''), [catSize, setCatSize] = useState<number | null>(null), [autoInstrument, setAutoInstrument] = useState(true);
  const sourceLocked = !isNew && plan.status === 'ACTIVE';   // account and symbol change while the plan is not collecting
  useEffect(() => {
    if (!isNew || !f.account_id || !f.broker_symbol || f.broker_symbol === picked?.broker_symbol) { setHits(null); return; }
    const t = window.setTimeout(() => void api(`md/catalog/${f.account_id}?q=${encodeURIComponent(f.broker_symbol)}&limit=12`)
      .then(d => { setHits(d.items); setCatSize(d.catalogue_size); }).catch(() => setHits(null)), 250);
    return () => window.clearTimeout(t);
  }, [f.account_id, f.broker_symbol]);
  const choose = (r: Row) => {
    setPicked(r); setHits(null);
    setF({ ...f, broker_symbol: r.broker_symbol, instrument_id: r.instrument_id ?? f.instrument_id,
      purpose: r.instrument_id ? 'TRADING_FEED' : f.purpose, code: f.code || `${account?.code ?? ''}_${r.suggested_instrument || r.display_symbol}`.toUpperCase().replace(/[^A-Z0-9_.-]/g, '_').slice(0, 60) });
  };
  const createInstrument = async () => {
    try { const i = await api(`md/catalog/${f.account_id}/instrument`, 'POST', { broker_symbol: f.broker_symbol });
      setMade([...made, i]); setF({ ...f, instrument_id: i.id, purpose: 'TRADING_FEED' }); setNotice(`Instrument ${i.symbol} ready (${i.market || 'no market'}${i.aliases?.length ? `, also called ${i.aliases.join(', ')}` : ''}).`); }
    catch (err) { setError((err as Error).message); }
  };
  const allInstruments = [...instruments, ...made.filter(m => !instruments.some(i => i.id === m.id))];
  const shownInstruments = allInstruments.filter(i => !insQ || `${i.symbol} ${i.name} ${(i.aliases ?? []).join(' ')}`.toLowerCase().includes(insQ.toLowerCase()) || i.id === f.instrument_id);
  const byClass: Record<string, Row[]> = shownInstruments.reduce((m: Record<string, Row[]>, i: Row) => ({ ...m, [i.asset_class]: [...(m[i.asset_class] ?? []), i] }), {});
  return <FloatingWindow title={isNew ? 'New collection plan' : `Plan ${plan.code}`} subtitle={isNew ? 'What to collect, from where and how to keep it' : `${plan.status.toLowerCase()} · ${plan.account_code} · ${plan.broker_symbol}`}
    onClose={close} width={760} storageKey="corei-os-mini.window.md-plan"
    footer={<div className="cfg-actions">
      {!locked && <button className="primary" form="md-plan-form">{isNew ? 'Create (as draft)' : 'Save changes'}</button>}
      {!isNew && canEdit && plan.status !== 'ACTIVE' && plan.status !== 'ARCHIVED' && <button onClick={() => setStatusTo('ACTIVE')}>Start collecting…</button>}
      {!isNew && canEdit && plan.status === 'ACTIVE' && <button onClick={() => setStatusTo('PAUSED')}>Pause…</button>}
      {!isNew && canEdit && plan.status !== 'ARCHIVED' && <button className="danger" onClick={() => setStatusTo('ARCHIVED')}>Archive…</button>}
      <button onClick={close}>Close</button></div>}>
    <form id="md-plan-form" className="cfg-form md-plan" onSubmit={save}><fieldset disabled={locked} className="cfg-plain">
      <section className="cfg-section"><h4><span>1</span>What and from where</h4><div className="cfg-section-body">
        <div className="cfg-pair"><Field label="Plan code" hint="Short, for logs: SOURCE_INSTRUMENT, e.g. MQDEMO_EURUSD"><input aria-label="Plan code" required value={f.code} onChange={e => set('code', e.target.value.toUpperCase())} /></Field>
          <Field label="Name" hint="Shown on screens, e.g. EURUSD · MetaQuotes demo · main feed"><input aria-label="Plan name" maxLength={120} value={f.name ?? ''} onChange={e => set('name', e.target.value)} /></Field></div>
        <div className="cfg-pair">
          <Field label="Account (source)" hint={sourceLocked ? 'Pause the plan to change its source' : undefined}><select aria-label="Plan account" required disabled={sourceLocked} value={f.account_id} onChange={e => set('account_id', e.target.value)}>
            <option value="">Choose…</option>{accounts.map(a => <option key={a.id} value={a.id}>{a.code} · {a.provider_code} {a.environment}</option>)}</select></Field>
        <Field label="Broker symbol" hint={isNew ? 'Type a name: nifty, banknifty, reliance, gold, EURUSD… and pick from the source\'s own list. Or type the exact symbol (MT5 XAUUSD.r; Upstox key NSE_INDEX|Nifty 50).' : undefined}>
            <div className="md-suggest-wrap"><input aria-label="Broker symbol" required disabled={sourceLocked} autoComplete="off" value={f.broker_symbol}
              placeholder={f.account_id ? 'Search this source…' : 'Choose the account first'} onChange={e => { setPicked(null); set('broker_symbol', e.target.value); }} />
              {hits && <ul className="md-suggest" role="listbox" aria-label="Matching symbols">
                {hits.map(r => <li key={r.broker_symbol} role="option" aria-selected={false} onMouseDown={e => { e.preventDefault(); choose(r); }}>
                  <b>{r.display_symbol}</b> <small>{r.description}</small>
                  <span className="cfg-note"> {r.asset_class.toLowerCase()}{r.exchange ? ` · ${r.exchange}` : ''}{r.expiry ? ` · exp ${r.expiry}` : ''}{r.strike ? ` · ${r.strike}` : ''}{r.plan_id ? ' · already collected' : ''}</span></li>)}
                {!hits.length && <li className="cfg-note">{catSize === 0 ? 'This source\'s list is not loaded yet: Sources › this source › Available › Refresh symbols (or keep the exact symbol you typed).' : 'No match in this source\'s list; the exact symbol you typed is used.'}</li>}
              </ul>}</div></Field>
          <Field label="Instrument" hint="The COREI instrument (one name across brokers). Needed for a trading feed; links sources of the same instrument for comparison and switching.">
            <input aria-label="Filter instruments" placeholder={`Filter ${allInstruments.length} instruments (name or alias)…`} value={insQ} onChange={e => setInsQ(e.target.value)} />
            <select aria-label="Plan instrument" value={f.instrument_id} onChange={e => set('instrument_id', e.target.value)}><option value="">None (research only)</option>
              {Object.entries(byClass).sort(([a], [b]) => a.localeCompare(b)).map(([cls, list]) => <optgroup key={cls} label={cls}>
                {[...(list as Row[])].sort((a, b) => a.symbol.localeCompare(b.symbol)).map((i: Row) => <option key={i.id} value={i.id}>{i.symbol} — {i.name}</option>)}</optgroup>)}</select>
            {isNew && picked && !f.instrument_id && <label className="md-auto"><input type="checkbox" aria-label="Create the instrument automatically" checked={autoInstrument} onChange={e => setAutoInstrument(e.target.checked)} />
              {' '}On save, create instrument <b>{picked.suggested_instrument}</b> and its symbol mapping from the source's details (untick for research only)</label>}
            {isNew && picked && !f.instrument_id && !autoInstrument && <button type="button" onClick={() => void createInstrument()}>Create it now</button>}
          </Field></div>
        <div className="cfg-pair"><Field label="Purpose"><select aria-label="Plan purpose" value={f.purpose} onChange={e => set('purpose', e.target.value)}>
            {[['RESEARCH', 'Collect (research)'], ['TRADING_FEED', 'Trading feed (needs an instrument)'], ['REFERENCE', 'Reference (comparison)'], ['MONITORING', 'Quality monitoring']].map(([v, l]) => <option key={v} value={v} disabled={v === 'TRADING_FEED' && !f.instrument_id}>{l}</option>)}</select></Field>
          <Field label="Feed role"><select aria-label="Plan role" value={f.feed_role} onChange={e => set('feed_role', e.target.value)}>
            {[['PRIMARY', 'Primary'], ['BACKUP', 'Backup'], ['REFERENCE', 'Reference']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field></div>
        {account && !['MT5', 'REST_API', 'FIX'].includes(account.platform) && <p className="cfg-note">The collector for {account.platform} accounts is not built yet; the plan is kept and starts when it is.</p>}
        {account?.platform === 'REST_API' && <p className="cfg-note">Upstox: prices are read once a second (best bid/ask, last, volume) and bars from its history; it needs today's broker login (Setup › the account › Log in to Upstox).
          Indian markets trade 09:15–15:30 IST (MCX to 23:30): choose <em>Market hours</em> under When, or keep Always; no stale alarm is raised while the market is closed.</p>}
      </div></section>
      <section className="cfg-section"><h4><span>2</span>Data</h4><div className="cfg-section-body">
        <div className="cfg-actions"><button type="button" title="Every price update, bars on every timeframe (with tick and real volume and the bar spread), and order-book depth where the broker publishes it"
          onClick={() => setF({ ...f, data_types: ['QUOTES', 'BARS', 'DEPTH'], bar_timeframes: [...FRAMES], depth_levels: f.depth_levels || 10, conflate_ms: 0 })}>Collect everything</button>
          <small className="cfg-note">Bars always carry open, high, low, close, tick volume, real volume (exchange instruments) and the average spread.</small></div>
        <Field label="Collect"><div className="cfg-checks">{[['QUOTES', 'Every price update (bid/ask)'], ['BARS', 'Bars'], ['DEPTH', 'Order-book depth']].map(([v, l]) =>
          <label key={v}><input type="checkbox" checked={f.data_types.includes(v)} onChange={() => toggle('data_types', v)} /> {l}</label>)}</div></Field>
        {f.data_types.includes('BARS') && <Field label="Bar timeframes"><div className="cfg-checks">{FRAMES.map(t => <label key={t}><input type="checkbox" checked={f.bar_timeframes.includes(t)} onChange={() => toggle('bar_timeframes', t)} /> {t}</label>)}</div></Field>}
        <div className="cfg-pair">{f.data_types.includes('DEPTH') && <Field label="Depth levels"><input aria-label="Depth levels" type="number" min={1} max={50} value={f.depth_levels} onChange={e => set('depth_levels', e.target.value)} /></Field>}
          <Field label="Store at most one price every (ms)" hint="0 = every update. Live prices and quality always use every update."><input aria-label="Conflate ms" type="number" min={0} max={60000} value={f.conflate_ms} onChange={e => set('conflate_ms', e.target.value)} /></Field></div>
      </div></section>
      <section className="cfg-section"><h4><span>3</span>When</h4><div className="cfg-section-body">
        <Field label="Schedule"><select aria-label="Plan schedule" value={f.schedule} onChange={e => set('schedule', e.target.value)}>
          {[['ALWAYS', 'Always'], ['SESSIONS', 'Market hours of the instrument (NSE 09:00–15:30 IST, MCX, FX…; holidays excluded)'], ['WHILE_DEPLOYED', 'Only while a deployment uses it'], ['WINDOW', 'A time window (UTC)']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        {f.schedule === 'WINDOW' && <><div className="cfg-pair"><Field label="From (UTC)"><input aria-label="Window start" type="time" required value={f.window_start} onChange={e => set('window_start', e.target.value)} /></Field>
          <Field label="To (UTC)"><input aria-label="Window end" type="time" required value={f.window_end} onChange={e => set('window_end', e.target.value)} /></Field></div>
          <Field label="Days"><div className="cfg-checks">{DAYS.map(([d, l]) => <label key={d}><input type="checkbox" checked={f.window_days.includes(d)} onChange={() => toggle('window_days', d)} /> {l}</label>)}</div></Field></>}
      </div></section>
      <section className="cfg-section"><h4><span>4</span>Keep</h4><div className="cfg-section-body">
        <div className="cfg-pair"><Field label="Days of prices in the database"><input aria-label="Hot days" type="number" min={1} max={365} value={f.hot_days} onChange={e => set('hot_days', e.target.value)} /></Field>
          <Field label="Days of bars in the database"><input aria-label="Bars hot days" type="number" min={1} max={3650} value={f.bars_hot_days} onChange={e => set('bars_hot_days', e.target.value)} /></Field></div>
        <label className="cfg-check"><input type="checkbox" checked={f.archive} onChange={e => set('archive', e.target.checked)} /> Move older data to history files (Parquet, fingerprinted) instead of deleting it</label>
        <div className="cfg-pair"><Field label="Fetch history from (optional)"><input aria-label="Backfill from" type="date" value={f.backfill_from} onChange={e => set('backfill_from', e.target.value)} /></Field>
          <Field label="History requests per minute"><input aria-label="Backfill rate" type="number" min={1} max={600} value={f.backfill_per_minute} onChange={e => set('backfill_per_minute', e.target.value)} /></Field></div>
      </div></section>
      <section className="cfg-section"><h4><span>5</span>Quality rules</h4><div className="cfg-section-body">
        <div className="cfg-pair"><Field label="Max latency (ms)"><input aria-label="Max latency" type="number" min={1} value={f.max_latency_ms} onChange={e => set('max_latency_ms', e.target.value)} /></Field>
          <Field label="Max silence while open (s)"><input aria-label="Max gap" type="number" min={1} value={f.max_gap_seconds} onChange={e => set('max_gap_seconds', e.target.value)} /></Field></div>
        <div className="cfg-pair"><Field label="Price too old to trade after (s)"><input aria-label="Stale seconds" type="number" min={1} value={f.stale_seconds} onChange={e => set('stale_seconds', e.target.value)} /></Field>
          <Field label="Max spread (points, optional)"><input aria-label="Max spread" inputMode="decimal" value={f.max_spread_points} onChange={e => set('max_spread_points', e.target.value)} /></Field></div>
        <Field label="When a rule is broken"><select aria-label="On breach" value={f.on_breach} onChange={e => set('on_breach', e.target.value)}>
          <option value="ALERT">Alert</option><option value="SWITCH">Alert and switch to the backup feed (primary only)</option></select></Field>
      </div></section>
    </fieldset></form>
    <div className="cfg-panel md-estimate" aria-label="Size estimate"><header><strong>Size estimate</strong></header>
      {est ? <dl className="cfg-facts">
        <div><dt>Updates</dt><dd>{est.ticks_per_second}/s ({est.rate_source === 'MEASURED' ? 'measured' : 'typical'})</dd></div>
        <div><dt>Rows per day</dt><dd>{Number(est.rows_per_day).toLocaleString()}</dd></div>
        <div><dt>Database (steady)</dt><dd>{est.database_gb_steady} GB</dd></div>
        <div><dt>History per year</dt><dd>{est.archive_gb_per_year} GB</dd></div>
        <div><dt>Account symbols</dt><dd>{est.account_active_symbols} of {est.account_symbol_limit}</dd></div>
      </dl> : <p className="cfg-note">{estError || 'Fill in the code, account and symbol to see rows and storage per day.'}</p>}
      {est?.notes?.map((n: string) => <p key={n} className="cfg-note">{n}</p>)}</div>
    {plan.status === 'ACTIVE' && plan.health && <p className={['ERROR', 'INVALID_SYMBOL', 'STALE'].includes(plan.health) ? 'mb-problem' : 'cfg-note'} role="status">
      <b>Health: {HEALTH[plan.health] ?? plan.health}.</b> {plan.health_detail}{plan.health === 'INVALID_SYMBOL' && <> This plan can never receive a price: archive it and create one
      with the source's spelling{plan.health_suggestions?.length ? <> (for example <b>{plan.health_suggestions[0]}</b>)</> : ''}, or add the instrument from Market data › the source › Available.</>}</p>}
    {plan.status_reason && <p className="cfg-note">Last status change: {plan.status_reason}</p>}
    {error && <p role="alert" className="cfg-error">{error}</p>}
    {notice && <p role="status" className="cfg-ok">{notice}</p>}
    {statusTo && <div className="cfg-modal" role="dialog" aria-modal="true" aria-label="Change plan status"><form className="cfg-form cfg-modal-box" onSubmit={changeStatus}>
      <h3>{statusTo === 'ACTIVE' ? 'Start collecting' : statusTo === 'PAUSED' ? 'Pause collecting' : 'Archive this plan'}</h3>
      {statusTo === 'ACTIVE' && plan.environment === 'LIVE' && plan.purpose === 'TRADING_FEED' && <p className="cfg-note">A LIVE trading feed may need a second person’s approval.</p>}
      <Field label="Reason"><input aria-label="Status reason" required minLength={3} autoFocus value={reason} onChange={e => setReason(e.target.value)} /></Field>
      <div className="cfg-actions"><button className="primary">Confirm</button><button type="button" onClick={() => setStatusTo(null)}>Cancel</button></div></form></div>}
  </FloatingWindow>;
}

/* ---------- quality ---------- */

function Quality() {
  const [hours, setHours] = useState(24);
  const [data, error] = useLoad<Row>(`md/quality?hours=${hours}`, 30000);
  const [detail, setDetail] = useState<Row | null>(null), [minutes, setMinutes] = useState<Row[] | null>(null);
  useEffect(() => { if (!detail) return; void api(`md/quality/${detail.account_id}/${encodeURIComponent(detail.broker_symbol)}?minutes=120`).then(d => setMinutes(d.items)).catch(() => setMinutes([])); }, [detail]);
  const groups = useMemo(() => { const g: Record<string, Row[]> = {}; for (const r of data?.items ?? []) (g[r.instrument_symbol ?? r.broker_symbol] ??= []).push(r); return g; }, [data]);
  return <>
    <div className="infra-toolbar"><label>Period <select aria-label="Quality period" value={hours} onChange={e => setHours(Number(e.target.value))}>
      {[[1, 'Last hour'], [24, 'Last 24 hours'], [168, 'Last 7 days'], [720, 'Last 30 days']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label></div>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    <table className="cfg-table compact md-quality"><thead><tr><th>Instrument</th><th>Account</th><th>Connection</th><th className="num">Score</th><th className="num">Prices</th><th className="num">Latency p50 / p95</th>
      <th className="num">Spread avg / max</th><th className="num">Longest gap</th><th className="num">Spikes</th><th className="num">Deviation</th><th className="num">Empty min</th></tr></thead>
      <tbody>{Object.entries(groups).flatMap(([name, rows]) => rows.map((r, i) => <tr key={name + r.account_id + r.broker_symbol} onClick={() => setDetail(r)}
        className={`${i === 0 ? 'md-group-start' : ''} ${detail?.account_id === r.account_id && detail?.broker_symbol === r.broker_symbol ? 'selected' : ''}`}>
        <td>{i === 0 ? <b>{name}</b> : ''}</td><td>{r.account_code}</td><td>{r.connection_code}</td><td className="num"><span className={`md-score ${scoreClass(Number(r.score))}`}>{r.score}</span></td>
        <td className="num">{Number(r.ticks).toLocaleString()}</td><td className="num">{r.latency_p50_ms ?? '—'} / {r.latency_p95_ms ?? '—'} ms</td>
        <td className="num">{r.spread_avg ?? '—'} / {r.spread_max ?? '—'}</td><td className="num">{r.max_gap_seconds ?? '—'} s</td><td className="num">{r.spikes}</td>
        <td className="num">{r.deviation_bp != null ? `${r.deviation_bp} bp` : '—'}</td><td className="num">{r.empty_minutes}</td></tr>))}</tbody></table>
    {data && !data.items.length && <p className="cfg-note">No quality measured yet in this period.</p>}
    {detail && minutes && <section className="cfg-panel"><header><strong>{detail.account_code} · {detail.broker_symbol} · last 2 hours by minute</strong><button onClick={() => setDetail(null)}>Close</button></header>
      <div className="md-spark" aria-label="Score by minute">{[...minutes].reverse().map(m => <span key={m.minute} title={`${new Date(m.minute).toLocaleTimeString()} · score ${m.score} · ${m.ticks} prices`}
        className={`md-bar ${scoreClass(m.score)}`} style={{ height: `${Math.max(4, m.score)}%` }} />)}</div></section>}
  </>;
}

/* ---------- events ---------- */

export function eventSummary(e: Row): string {
  const d = e.detail ?? {};
  const first = d.message ?? d.reason ?? d.error ?? d.warning;
  if (e.kind === 'CONNECTED') return `${d.host ?? ''}${d.outage_seconds ? ` after ${Math.round(d.outage_seconds)} s outage` : ''}`;
  if (e.kind === 'FEED_SWITCH' || e.kind === 'FEED_RESTORED') return `${d.from} → ${d.to}`;
  if (e.kind === 'GAP') return `${d.gap_seconds} s without prices`;
  if (e.kind === 'STALE') return d.state === 'cleared' ? 'prices flowing again' : `no price for ${d.seconds_since_last_price ?? '?'} s`;
  if (e.kind === 'ARCHIVE') return `${d.tick_files ?? 0} tick files, ${d.bar_files ?? 0} bar files${d.errors?.length ? `, ${d.errors.length} errors` : ''}`;
  if (e.kind === 'VERIFY') return `${d.ok ?? 0} of ${d.checked ?? 0} files match`;
  if (e.kind === 'SYMBOL_INVALID') return `not in the source's symbol list${d.suggestions?.length ? ` · did you mean ${d.suggestions.slice(0, 3).join(', ')}?` : ''}`;
  if (e.kind === 'BACKFILL_HELD') return String(d.reason ?? 'automatic backfill held');
  if (e.kind === 'BACKFILL') return `${d.bars_saved ?? 0} bars · ${String(d.status ?? '').toLowerCase()}`;
  return typeof first === 'string' ? first : d.state ? String(d.state) : '';
}

const KINDS = ['', 'CONNECTED', 'DISCONNECTED', 'GAP', 'STALE', 'FROZEN', 'SPIKE', 'LATENCY', 'SPREAD', 'DEVIATION', 'FEED_SWITCH', 'FEED_RESTORED', 'BACKFILL', 'ARCHIVE', 'VERIFY', 'BACKUP', 'DISK', 'BACKLOG', 'ERROR', 'SYMBOL_INVALID', 'BACKFILL_HELD', 'CLOCK_MEASURED', 'CLOCK_SKEW', 'CLOCK_UNSURE', 'CONFIG_CHANGED', 'FEED_FROZEN', 'FEED_DISPUTE', 'GAP_SCAN', 'LEASE'];

function Events() {
  const [kind, setKind] = useState('');
  const [data, error] = useLoad<Row>(`md/events${kind ? `?kind=${kind}` : ''}`, 5000);
  return <>
    <div className="infra-toolbar"><label>Kind <select aria-label="Event kind" value={kind} onChange={e => setKind(e.target.value)}>{KINDS.map(k => <option key={k} value={k}>{k ? k.replace('_', ' ').toLowerCase() : 'All'}</option>)}</select></label></div>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    <table className="cfg-table compact md-events"><thead><tr><th>Time</th><th>Severity</th><th>What happened</th><th>Account</th><th>Symbol</th></tr></thead>
      <tbody>{(data?.items ?? []).map((e: Row) => <tr key={e.id} className={`md-sev-${e.severity}`}><td>{when(e.at)}</td><td>{e.severity.toLowerCase()}</td>
        <td><details><summary><b>{e.kind.replace(/_/g, ' ').toLowerCase()}</b>{eventSummary(e) ? ` — ${eventSummary(e)}` : ''}</summary>
          <div className="md-detail">{Object.entries(e.detail ?? {}).map(([k, v]) => <div key={k}><span>{k.replace(/_/g, ' ')}</span><code>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</code></div>)}</div></details></td>
        <td>{e.account_code ?? '—'}</td><td>{e.broker_symbol ?? '—'}</td></tr>)}
        {data && !data.items.length && <tr><td colSpan={5} className="infra-placeholder">No events.</td></tr>}</tbody></table>
  </>;
}

/* ---------- backfill ---------- */

function Backfill({ canEdit }: { canEdit: boolean }) {
  const [data, error, reload] = useLoad<Row>('md/jobs', 5000);
  const [plans] = useLoad<Row>('md/plans');
  const [f, setF] = useState<Row>({ plan_id: '', timeframe: 'M1', range_from: '', range_to: '', reason: '' }), [msg, setMsg] = useState('');
  async function create(e: FormEvent) {
    e.preventDefault(); setMsg('');
    try { await api('md/jobs', 'POST', { ...f, range_from: new Date(f.range_from).toISOString(), range_to: new Date(f.range_to).toISOString() }); setF({ ...f, reason: '' }); await reload(); }
    catch (err) { setMsg((err as Error).message); }
  }
  return <>
    {canEdit && <form className="cfg-form cfg-panel md-backfill" onSubmit={create}><header><strong>Fetch history from the broker</strong></header>
      <div className="cfg-pair"><Field label="Plan"><select aria-label="Backfill plan" required value={f.plan_id} onChange={e => setF({ ...f, plan_id: e.target.value })}><option value="">Choose…</option>
        {(plans?.items ?? []).map((p: Row) => <option key={p.id} value={p.id}>{p.name || p.code} · {p.account_code} · {p.broker_symbol}</option>)}</select></Field>
        <Field label="Timeframe"><select aria-label="Backfill timeframe" value={f.timeframe} onChange={e => setF({ ...f, timeframe: e.target.value })}>{FRAMES.slice(1).map(t => <option key={t}>{t}</option>)}</select></Field></div>
      <div className="cfg-pair"><Field label="From"><input aria-label="Backfill start" type="datetime-local" required value={f.range_from} onChange={e => setF({ ...f, range_from: e.target.value })} /></Field>
        <Field label="To"><input aria-label="Backfill end" type="datetime-local" required value={f.range_to} onChange={e => setF({ ...f, range_to: e.target.value })} /></Field></div>
      <Field label="Reason"><input aria-label="Backfill reason" required minLength={3} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Queue backfill</button><span className="cfg-note">Runs while the account’s collector is connected, at the plan’s request rate. Broker bars fill gaps only.</span></div>
      {msg && <p role="alert" className="cfg-error">{msg}</p>}</form>}
    {error && <p role="alert" className="cfg-error">{error}</p>}
    <table className="cfg-table compact"><thead><tr><th>Created</th><th>Plan</th><th>Timeframe</th><th>Range</th><th>Progress</th><th>Status</th><th>By</th><th /></tr></thead>
      <tbody>{(data?.items ?? []).map((j: Row) => { const total = new Date(j.range_to).getTime() - new Date(j.range_from).getTime();
        const done = j.done_until ? Math.min(100, Math.round((new Date(j.done_until).getTime() - new Date(j.range_from).getTime()) / total * 100)) : 0;
        return <tr key={j.id}><td>{when(j.created_at)}</td><td>{j.plan_code} · {j.broker_symbol}</td><td>{j.timeframe}</td><td>{when(j.range_from)} → {when(j.range_to)}</td>
          <td><span className="md-progress"><span style={{ width: `${j.status === 'DONE' ? 100 : done}%` }} /></span> {j.bars_saved} bars</td>
          <td>{j.status.toLowerCase()}{j.error ? `: ${j.error}` : ''}</td><td>{j.requested_by}</td>
          <td>{canEdit && ['QUEUED', 'RUNNING'].includes(j.status) && <button onClick={() => void api(`md/jobs/${j.id}/cancel`, 'POST').then(reload)}>Cancel</button>}</td></tr>; })}</tbody></table>
    <ImportBars canEdit={canEdit} plans={plans?.items ?? []} />
  </>;
}

/** 1.18.0 (S-4.7): bars from a vendor file, kept with vendor, licence and file fingerprint; they fill gaps only. */
function ImportBars({ canEdit, plans }: { canEdit: boolean; plans: Row[] }) {
  const [data, error, reload] = useLoad<Row>('md/imports', 30_000);
  const blank = { source: '', timeframe: 'H1', vendor: '', licence: '', reason: '', csv: '' };
  const [f, setF] = useState<Row>(blank), [msg, setMsg] = useState(''), [ok, setOk] = useState('');
  const sources = [...new Map(plans.map((p: Row) => [`${p.account_id}|${p.broker_symbol}`, `${p.account_code} · ${p.broker_symbol}`])).entries()];
  async function send(e: FormEvent) {
    e.preventDefault(); setMsg(''); setOk('');
    const [account_id, broker_symbol] = splitSource(f.source);
    try { const r = await api('md/imports', 'POST', { account_id, broker_symbol, timeframe: f.timeframe, vendor: f.vendor, licence: f.licence, reason: f.reason, csv: f.csv });
      setOk(`Imported ${r.rows_added} bars; ${r.rows_skipped} already there were kept.`); setF(blank); await reload(); }
    catch (err) { setMsg((err as Error).message); }
  }
  return <>
    {canEdit && <form className="cfg-form cfg-panel" onSubmit={send} aria-label="Import bars"><header><strong>Import history from a file</strong></header>
      <div className="cfg-pair"><Field label="Instrument (collected source)"><select aria-label="Import source" required value={f.source} onChange={e => setF({ ...f, source: e.target.value })}><option value="">Choose…</option>
        {sources.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select></Field>
        <Field label="Timeframe"><select aria-label="Import timeframe" value={f.timeframe} onChange={e => setF({ ...f, timeframe: e.target.value })}>{FRAMES.slice(1).map(t => <option key={t}>{t}</option>)}</select></Field></div>
      <div className="cfg-pair"><Field label="Vendor"><input aria-label="Import vendor" required value={f.vendor} onChange={e => setF({ ...f, vendor: e.target.value })} /></Field>
        <Field label="Licence" hint="The terms you may use this data under"><input aria-label="Import licence" required value={f.licence} onChange={e => setF({ ...f, licence: e.target.value })} /></Field></div>
      <label className="cfg-filebutton">Choose CSV file…<input type="file" accept=".csv,text/csv" onChange={async e => { const file = e.target.files?.[0]; if (file) setF({ ...f, csv: await file.text() }); }} /></label>
      <Field label="CSV" hint="Header: time, open, high, low, close[, volume, spread]; time in ISO 8601 (UTC unless an offset is given)"><textarea aria-label="Import CSV" rows={5} value={f.csv} onChange={e => setF({ ...f, csv: e.target.value })} /></Field>
      <Field label="Reason"><input aria-label="Import reason" required minLength={5} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary" disabled={!f.csv}>Import</button><span className="cfg-note">A row that does not check out refuses the whole file. Collected and broker bars are never overwritten.</span></div>
      {msg && <p role="alert" className="cfg-error">{msg}</p>}{ok && <p role="status" className="cfg-ok">{ok}</p>}</form>}
    {error && <p role="alert" className="cfg-error">{error}</p>}
    <table className="cfg-table compact" aria-label="Imports"><thead><tr><th>When</th><th>Instrument</th><th>Timeframe</th><th>Vendor</th><th>Licence</th><th>Bars</th><th>Range</th><th>File</th><th>By</th></tr></thead>
      <tbody>{(data?.items ?? []).map((m: Row) => <tr key={m.id}><td>{when(m.created_at)}</td><td>{m.account_code} · {m.broker_symbol}</td><td>{m.timeframe}</td><td>{m.vendor}</td>
        <td><small>{m.licence}</small></td><td>{m.rows_added} added · {m.rows_skipped} kept</td><td><small>{when(m.first_bar)} → {when(m.last_bar)}</small></td>
        <td><code>{String(m.file_sha256).slice(0, 12)}</code></td><td>{m.created_by}</td></tr>)}
        {data && !(data.items ?? []).length && <tr><td colSpan={9} className="infra-placeholder">No imports yet.</td></tr>}</tbody></table>
  </>;
}

/* ---------- controls ---------- */

function Controls({ canEdit }: { canEdit: boolean }) {
  const [data, error, reload] = useLoad<Row>('md/controls');
  const [accounts] = useLoad<Row>('config/accounts');
  const [change, setChange] = useState<Row | null>(null), [reason, setReason] = useState(''), [msg, setMsg] = useState('');
  const all = (data?.items ?? []).find((c: Row) => c.scope === 'ALL');
  const scoped = Object.fromEntries((data?.items ?? []).filter((c: Row) => c.scope !== 'ALL').map((c: Row) => [c.scope, c]));
  async function apply(e: FormEvent) {
    e.preventDefault(); setMsg('');
    try { await api(`md/controls/${change!.scope}`, 'PUT', { paused: change!.paused, version: change!.version ?? 0, reason }); setChange(null); setReason(''); await reload(); }
    catch (err) { setMsg((err as Error).message); }
  }
  return <>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    {all && <section className={`cfg-panel md-switch ${all.paused ? 'paused' : ''}`}><header><strong>All market-data collection</strong>
      <span className={`cfg-pill ${all.paused ? 'off' : 'ok'}`}>{all.paused ? 'PAUSED' : 'running'}</span>
      {canEdit && <button className={all.paused ? 'primary' : 'danger'} onClick={() => setChange({ scope: 'ALL', paused: !all.paused, version: all.version })}>{all.paused ? 'Resume…' : 'Pause everything…'}</button>}</header>
      <p className="cfg-note">{all.reason} · {all.updated_by} · {when(all.updated_at)}. Order sending has its own switch (Config › Order sending).</p></section>}
    <table className="cfg-table compact"><thead><tr><th>Account</th><th>Collection</th><th>Last change</th><th /></tr></thead>
      <tbody>{(accounts?.items ?? []).map((a: Row) => { const c = scoped[`account:${a.id}`];
        return <tr key={a.id}><td>{a.code}</td><td><span className={`cfg-pill ${c?.paused ? 'off' : 'ok'}`}>{c?.paused ? 'paused' : 'on'}</span></td>
          <td>{c ? `${c.reason} · ${c.updated_by} · ${when(c.updated_at)}` : '—'}</td>
          <td>{canEdit && <button onClick={() => setChange({ scope: `account:${a.id}`, paused: !c?.paused, version: c?.version ?? 0 })}>{c?.paused ? 'Resume…' : 'Pause…'}</button>}</td></tr>; })}</tbody></table>
    <p className="cfg-note">Disk guard, deviation limit, symbols per account, journal days and backups are policies under Config › Order sending › Policies.</p>
    {change && <div className="cfg-modal" role="dialog" aria-modal="true" aria-label="Collection switch"><form className="cfg-form cfg-modal-box" onSubmit={apply}>
      <h3>{change.paused ? 'Pause' : 'Resume'} {change.scope === 'ALL' ? 'all collection' : 'this account'}</h3>
      <Field label="Reason"><input aria-label="Switch reason" required minLength={3} autoFocus value={reason} onChange={e => setReason(e.target.value)} /></Field>
      {msg && <p role="alert" className="cfg-error">{msg}</p>}
      <div className="cfg-actions"><button className="primary">Confirm</button><button type="button" onClick={() => setChange(null)}>Cancel</button></div></form></div>}
  </>;
}

/* ---------- archive ---------- */

function Archive() {
  const [files, error] = useLoad<Row>('md/files');
  const [backups, , reloadBackups] = useLoad<Row>('md/backups', 15000);
  const [backupMsg, setBackupMsg] = useState('');
  const runBackup = async () => { try { setBackupMsg((await api('md/backups/run', 'POST', {})).message); void reloadBackups(); } catch (e) { setBackupMsg((e as Error).message); } };
  const size = (b: number) => b > 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`;
  return <>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    <section className="cfg-panel"><header><strong>Backups</strong> <button type="button" onClick={() => void runBackup()}>Run backup now</button>
      {backupMsg && <small className="cfg-note"> {backupMsg}</small>}</header>
      <table className="cfg-table compact"><thead><tr><th>Started</th><th>Kind</th><th>Result</th><th>Where</th><th className="num">Size / files</th></tr></thead>
        <tbody>{(backups?.items ?? []).map((b: Row) => <tr key={b.id}><td>{when(b.started_at)}</td><td>{b.kind.toLowerCase()}</td>
          <td><span className={`cfg-pill ${b.ok ? 'ok' : 'off'}`}>{b.ok ? 'ok' : 'failed'}</span>{b.error ? ` ${b.error}` : ''}</td><td className="infra-query" title={b.path}>{b.path ?? '—'}</td>
          <td className="num">{b.bytes ? size(b.bytes) : ''}{b.files != null ? ` ${b.files} files` : ''}</td></tr>)}
          {backups && !backups.items.length && <tr><td colSpan={5} className="infra-placeholder">No backup has run yet (nightly at 02:30 IST; set COREI_BACKUP_DIR on the server).</td></tr>}</tbody></table></section>
    <section className="cfg-panel"><header><strong>History files ({files?.items.length ?? 0})</strong></header>
      <table className="cfg-table compact"><thead><tr><th>Day</th><th>Kind</th><th>Account</th><th>Symbol</th><th className="num">Rows</th><th className="num">Size</th><th>Fingerprint</th><th>Checked</th></tr></thead>
        <tbody>{(files?.items ?? []).map((f: Row) => <tr key={f.id}><td>{f.day}</td><td>{f.kind.toLowerCase()}</td><td>{f.account_code ?? '—'}</td><td>{f.broker_symbol ?? '—'}</td>
          <td className="num">{f.rows != null ? Number(f.rows).toLocaleString() : '—'}</td><td className="num">{size(f.bytes)}</td>
          <td title={f.sha256}><code>{f.sha256.slice(0, 12)}…</code></td>
          <td><span className={`cfg-pill ${f.verify_status === 'OK' ? 'ok' : f.verify_status === 'RETIRED' ? '' : 'off'}`}>{f.verify_status.toLowerCase()}</span> {when(f.verified_at)}</td></tr>)}
          {files && !files.items.length && <tr><td colSpan={8} className="infra-placeholder">Nothing archived yet. Prices move here after their plan’s days in the database.</td></tr>}</tbody></table></section>
  </>;
}
