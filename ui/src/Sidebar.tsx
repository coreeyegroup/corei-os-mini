/* The side bar: live content for the chosen area, as collapsible views (VS Code
 * "views", MT5 "Market Watch" / "Navigator"). Market: Market Watch + Feeds + sections.
 * Setup: sections with counts + order-sending state. System: sections + every table.
 * Home / Monitor: problems + feeds. Dense rows; a click goes straight to the item. */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { CATS, catId } from './SettingsView';
import { api } from './Configuration';
import type { View } from './layout';
import { useAudience } from './audience';
import { current, digitsOf, DESTINATIONS, goto, gotoTable, INTEL_GROUPS, layoutsShown, openRef, openSetupItem, requestNew, SETUP_GROUPS, setupRowOf, stageSections, type Overview } from './nav';
import { FlowList } from './Pipeline';
import { stageOf } from './flow';

type Row = Record<string, any>;

function usePoll<T>(path: string | null, every: number): T | null {
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    const load = () => { if (document.visibilityState !== 'hidden') api(path).then(d => { if (alive) setData(d); }).catch(() => {}); };
    load();
    const t = every ? window.setInterval(load, every) : 0;
    return () => { alive = false; if (t) window.clearInterval(t); };
  }, [path, every]);
  return data;
}

function useCurrent(view: View) {
  const [section, setSection] = useState(current[view]);
  useEffect(() => {
    const on = (e: Event) => { const d = (e as CustomEvent).detail; if (d.view === view) setSection(d.section); };
    window.addEventListener('corei-section', on);
    return () => window.removeEventListener('corei-section', on);
  }, [view]);
  return section;
}

export function Pane({ title, count, actions, children, initiallyOpen = true }: { title: string; count?: ReactNode; actions?: ReactNode; children: ReactNode; initiallyOpen?: boolean }) {
  const key = 'corei-os-mini.pane.' + title;
  const [open, setOpen] = useState(() => { try { const v = localStorage.getItem(key); return v == null ? initiallyOpen : v === '1'; } catch { return initiallyOpen; } });
  return <section className="sb-pane">
    <header onClick={() => { setOpen(!open); try { localStorage.setItem(key, open ? '0' : '1'); } catch { /* convenience only */ } }}>
      <span className="sb-caret">{open ? '▾' : '▸'}</span><span className="sb-title">{title}</span>{count != null && <span className="sb-count">{count}</span>}
      <span className="sb-actions" onClick={e => e.stopPropagation()}>{actions}</span>
    </header>
    {open && <div className="sb-body">{children}</div>}
  </section>;
}

function Sections({ view }: { view: View }) {
  const section = useCurrent(view);
  return <>{DESTINATIONS.filter(d => d.view === view && d.section).map(d =>
    <button key={d.label} className={`sb-row ${section === d.section ? 'selected' : ''}`} onClick={() => goto(view, d.section)}>{d.label}</button>)}</>;
}

/* MT5-style Market Watch: symbol, bid, ask, spread; the price flashes up/down; old prices dim. */
export function MarketWatch() {
  const data = usePoll<{ items: Row[] }>('md/latest', 1500);
  const prev = useRef<Record<string, number>>({});
  const items = data?.items ?? [];
  const rows = items.map(l => {
    const key = l.account_id + l.broker_symbol, bid = Number(l.bid), before = prev.current[key];
    const dir = before == null || bid === before ? '' : bid > before ? 'up' : 'down';
    return { l, key, dir };
  });
  useEffect(() => { for (const r of rows) prev.current[r.key] = Number(r.l.bid); });
  return <table className="sb-table">
    <thead><tr><th>Symbol</th><th className="num">Bid</th><th className="num">Ask</th><th className="num">Spr</th></tr></thead>
    <tbody>{rows.map(({ l, key, dir }) => {
      const digits = digitsOf(l), stale = Number(l.age_seconds) > 10;
      return <tr key={key} className={stale ? 'stale' : ''} title={`${l.account_name || l.account_code} · ${Number(l.age_seconds).toFixed(1)} s old`} onClick={() => goto('Market data', 'live')}>
        <td>{l.broker_symbol}</td><td className={`num ${dir}`}>{l.bid != null ? Number(l.bid).toFixed(digits) : '—'}</td>
        <td className={`num ${dir}`}>{l.ask != null ? Number(l.ask).toFixed(digits) : '—'}</td>
        <td className="num">{l.bid != null && l.ask != null ? Math.round((Number(l.ask) - Number(l.bid)) * 10 ** digits) : ''}</td></tr>;
    })}
    {data && !items.length && <tr><td colSpan={4} className="sb-empty">No prices</td></tr>}</tbody></table>;
}

export function Feeds() {
  const data = usePoll<{ items: Row[] }>('md/collectors', 5000);
  const items = data?.items ?? [];
  return <>{items.map(c => <button key={c.account_id} className="sb-row sb-feed" title={c.problem ? `${c.problem.title}: ${c.problem.raw}` : c.host ?? ''} onClick={() => goto('Market data', 'live')}>
    <span className={`sb-dot ${c.state === 'CONNECTED' ? 'ok' : c.state === 'FAILED' ? 'bad' : c.state === 'RECONNECTING' ? 'warn' : ''}`} />
    <span className="sb-grow">{c.account_name || c.account_code}</span>
    <span className="sb-meta">{c.state === 'CONNECTED' ? `${Math.round(Number(c.lag_ms ?? 0))} ms` : c.problem?.title ?? c.state.toLowerCase()}</span></button>)}
    {data && !items.length && <div className="sb-empty">No collector running</div>}</>;
}

export function Problems({ overview }: { overview: Overview | null }) {
  const items = overview?.attention ?? [];
  return <>{items.map((a, i) => <button key={i} className="sb-row sb-problem" title={a.detail} onClick={() => { if (!openRef(a.ref, a.title)) goto(a.goto.view, a.goto.section); }}>
    <span className={`sb-sev ${a.severity}`}>{a.severity === 'CRITICAL' ? '⛔' : '⚠'}</span><span className="sb-grow">{a.title}</span></button>)}
    {overview && !items.length && <div className="sb-empty">No problems</div>}</>;
}

function SetupTree() {
  const summary = usePoll<Row>('config/summary', 15000);
  const section = setupRowOf(useCurrent('Configuration') ?? 'guide');
  const aud = useAudience();
  const counts = summary?.counts ?? {};
  const countOf = (id: string) => id === 'brokers' ? counts.accounts : counts[id];
  return <>
    {SETUP_GROUPS.map(([g, all]) => [g, all.filter(([id]) => aud.sees(id.startsWith('@') ? id.slice(1) : `Configuration:${id}`))] as const).filter(([, items]) => items.length).map(([g, items]) => <div key={g}><div className="sb-group">{g}</div>
      {items.map(([id, label]) => <button key={id} className={`sb-row sb-indent ${section === id ? 'selected' : ''}`} onClick={() => openSetupItem(id, x => goto('Configuration', x))}>
        <span className="sb-grow">{label}</span>{countOf(id) != null && <span className={`sb-meta ${id === 'approvals' && countOf(id) ? 'warn' : ''}`}>{countOf(id)}</span>}
        {id === 'controls' && summary && <span className="sb-meta">{(summary.execution_controls ?? []).map((c: Row) => `${c.environment} ${c.trading_enabled ? 'ON' : 'off'}`).join(' · ')}</span>}
      </button>)}</div>)}
  </>;
}

function IntelTree() {
  const section = useCurrent('Intelligence') ?? 'dashboard';
  return <>{INTEL_GROUPS.map(([g, items]) => <div key={g}><div className="sb-group">{g}</div>
    {items.map(([id, label]) => <button key={id} className={`sb-row sb-indent ${section === id ? 'selected' : ''}`} onClick={() => goto('Intelligence', id)}>
      <span className="sb-grow">{label}</span></button>)}</div>)}</>;
}

/* Settings categories: the side bar is the settings table of contents (the screen hides its own list then). */
function SettingsTree() {
  const section = useCurrent('Settings') ?? 'appearance';
  return <>{CATS.map(c => <button key={c} className={`sb-row ${section === catId(c) ? 'selected' : ''}`} onClick={() => goto('Settings', catId(c))}><span className="sb-grow">{c}</span></button>)}</>;
}

export function StageTree({ view }: { view: View }) {
  const section = useCurrent(view);
  const [, bump] = useState(0);
  useEffect(() => {
    const on = (e: Event) => { if ((e as CustomEvent).detail?.view === view) bump(n => n + 1); };
    window.addEventListener('corei-stage-sections', on);
    return () => window.removeEventListener('corei-stage-sections', on);
  }, [view]);
  const list = stageSections[view] ?? [];
  const groups = [...new Set(list.map(s => s.group))];
  if (!list.length) return <div className="sb-empty">Loading…</div>;
  return <>{groups.map(g => <div key={g}><div className="sb-group">{g}</div>
    {list.filter(s => s.group === g).map(s => <button key={s.id} className={`sb-row sb-indent ${(section ?? list[0].id) === s.id ? 'selected' : ''}`} onClick={() => goto(view, s.id)}>
      <span className="sb-grow">{s.label}</span></button>)}</div>)}</>;
}

function TablesList() {
  const data = usePoll<{ tables: Row[] }>('infra/database', 60000);
  const [filter, setFilter] = useState('');
  const tables = (data?.tables ?? []).filter(t => t.name.includes(filter.toLowerCase()));
  return <>
    <input className="sb-filter" placeholder="Filter tables" aria-label="Filter tables" value={filter} onChange={e => setFilter(e.target.value)} />
    {tables.map(t => <button key={t.name} className="sb-row" title={t.why} onClick={() => gotoTable(t.name)}>
      <span className="sb-grow sb-mono">{t.mode === 'READ_ONLY' ? '🔒 ' : ''}{t.name}</span><span className="sb-meta">{Number(t.rows).toLocaleString()}</span></button>)}
    {!data && <div className="sb-empty">Administrators only</div>}</>;
}

/* 0.80.0 My Workspaces explorer (MT5 "Navigator"): every deployment desk with its state, environments and today's
 * activity, and every research / execution-intelligence layout; search; "+ New" by template. New desks appear on the next
 * poll or at once on 'corei-workspaces-changed'; layouts as the page holds them (unsaved ones marked). */
const DESK_TEMPLATES: [string, string][] = [['CUSTOM', 'Custom desk'], ['INSTRUMENT', 'Instrument desk'], ['SCANNER', 'Strategy scanner'],
  ['MULTI_STRATEGY', 'Multi-strategy'], ['ACCOUNT', 'Account desk'], ['RESEARCH', 'Research (signals; execute by hand)'], ['EXECUTION', 'Execution desk']];
const ENV_SHORT: Record<string, string> = { OBSERVE: 'OBS', PAPER: 'PAPER', DEMO: 'DEMO', LIVE: 'LIVE' };
function WorkspaceExplorer() {
  const [tick, setTick] = useState(0);
  const [desks, setDesks] = useState<Row[] | null>(null);
  const [layouts, setLayouts] = useState(layoutsShown.items);
  const [q, setQ] = useState('');
  const section = useCurrent('My Workspaces');
  useEffect(() => {
    let alive = true;
    const load = () => { if (document.visibilityState !== 'hidden') api('trading/desks').then(d => { if (alive) setDesks(d?.items ?? []); }).catch(() => {}); };
    load();
    const t = window.setInterval(load, 10_000);
    return () => { alive = false; window.clearInterval(t); };
  }, [tick]);
  useEffect(() => {
    const changed = () => setTick(x => x + 1), shown = () => setLayouts(layoutsShown.items ? [...layoutsShown.items] : null);
    window.addEventListener('corei-workspaces-changed', changed); window.addEventListener('corei-layouts', shown);
    return () => { window.removeEventListener('corei-workspaces-changed', changed); window.removeEventListener('corei-layouts', shown); };
  }, []);
  const f = q.trim().toLowerCase();
  const hit = (...t: (string | undefined)[]) => !f || t.join(' ').toLowerCase().includes(f);
  const order: Record<string, number> = { RUNNING: 0, PAUSED: 1, STOPPED: 2 };
  const shownDesks = (desks ?? []).filter(d => hit(d.name, d.template, d.state)).sort((a, b) => (order[a.state] ?? 3) - (order[b.state] ?? 3) || a.name.localeCompare(b.name));
  const shownLayouts = (layouts ?? []).filter(l => hit(l.name, l.symbol, l.template));
  const envs = (d: Row) => (d.config?.output?.environments?.length ? d.config.output.environments : [d.config?.output?.environment]).filter(Boolean).map((e: string) => ENV_SHORT[e] ?? e).join('+');
  const newSelect = <select className="sb-new" aria-label="New workspace from the explorer" value="" onChange={e => { const v = e.target.value; if (!v) return;
      const [kind, template] = v.split(':'); requestNew({ kind: kind as 'desk' | 'layout', template }); }}>
    <option value="">+ New…</option>
    <optgroup label="Deployment desk">{DESK_TEMPLATES.map(([v, l]) => <option key={v} value={`desk:${v}`}>{l}</option>)}</optgroup>
    <optgroup label="Research workspace"><option value="layout:RESEARCH">Research desk (chart, scan, stages)</option><option value="layout:EXECUTION">Execution intelligence</option></optgroup></select>;
  return <>
    <Pane title="My Workspaces" actions={newSelect}>
      <input className="sb-filter" type="search" placeholder="Search workspaces" aria-label="Search workspaces" value={q} onChange={e => setQ(e.target.value)} />
      <button className={`sb-row ${section === 'desks' ? 'selected' : ''}`} onClick={() => goto('My Workspaces', 'desks')}><span className="sb-grow">All deployment desks</span><span className="sb-meta">{desks?.length ?? ''}</span></button>
    </Pane>
    <Pane title="Deployment desks" count={desks ? `${desks.filter(d => d.state === 'RUNNING').length}/${desks.length}` : undefined}>
      {shownDesks.map(d => { const key = `d-${d.id.replaceAll('-', '')}`, s = d.summary ?? {}; return <button key={d.id} className={`sb-row sb-workspace ${section === key ? 'selected' : ''}`}
        title={`${d.name} · ${String(d.state).toLowerCase()}${d.template ? ` · ${String(d.template).toLowerCase().replace('_', '-')}` : ''}${d.attention?.length ? ` · ${d.attention.join('; ')}` : ''}`}
        onClick={() => goto('My Workspaces', key)}>
        <span className={`sb-dot ${d.state === 'RUNNING' ? 'ok' : d.state === 'PAUSED' ? 'warn' : ''}`} aria-label={String(d.state).toLowerCase()} />
        <span className="sb-grow">{d.name}</span>
        {d.attention?.length ? <span className="sb-meta warn" title={d.attention.join('; ')}>!{d.attention.length}</span> : null}
        <span className="sb-meta">{envs(d)}{s.open_positions ? ` · ${s.open_positions} open` : ''}</span></button>; })}
      {desks && !shownDesks.length && <div className="sb-empty">{f ? 'No match' : 'No desks yet: + New…'}</div>}
    </Pane>
    <Pane title="Research workspaces" count={layouts ? layouts.length : undefined}>
      {shownLayouts.map(l => { const key = `workspace-${l.number}`; return <button key={l.number} className={`sb-row sb-workspace ${section === key || (layoutsShown.active === l.number && section?.startsWith('workspace-')) ? 'selected' : ''}`}
        title={`${l.name || `Workspace ${l.number}`}${l.saved ? '' : ' · not saved yet'}`} onClick={() => goto('My Workspaces', key)}>
        <span className="sb-icon" aria-hidden="true">{l.template === 'EXECUTION' ? '⚡' : '▤'}</span>
        <span className="sb-grow">{l.name || `Workspace ${l.number}`}{l.saved ? '' : ' *'}</span>
        <span className="sb-meta">{[l.symbol, l.mode].filter(Boolean).join(' · ')}</span></button>; })}
      {layouts == null ? <button className="sb-row" onClick={() => goto('My Workspaces', 'layouts')}><span className="sb-grow">Open research workspaces</span></button>
        : !shownLayouts.length && <div className="sb-empty">{f ? 'No match' : 'None yet: + New…'}</div>}
    </Pane>
    <Pane title="Go to" initiallyOpen={false}>
      <button className="sb-row" onClick={() => goto('Overview')}>Platform overview</button>
      <button className="sb-row" onClick={() => goto('Strategies')}>Strategies</button>
      <button className="sb-row" onClick={() => goto('Risk')}>Risk</button>
    </Pane>
  </>;
}

export default function Sidebar({ view, overview }: { view: View; overview: Overview | null }) {
  const problems = overview?.attention.length ?? 0;
  const aud = useAudience();
  // A domain's side bar lists that domain's own items — the same names and order as its sub-tabs — then its own tools.
  // The main workspaces (stages, Setup, System) are in the rail and the main tabs, not repeated here.
  if (view === 'My Workspaces') return <WorkspaceExplorer />;
  if (view === 'Market data') return <>
    <Pane title="Market data"><StageTree view="Market data" /></Pane>
    <Pane title="Market watch"><MarketWatch /></Pane>
    <Pane title="Feeds" count={overview ? `${overview.feeds.live}/${overview.feeds.collectors}` : undefined}><Feeds /></Pane>
  </>;
  if (view === 'Configuration') return <Pane title="Setup"><SetupTree /></Pane>;
  if (view === 'Settings') return <Pane title="Settings"><SettingsTree /></Pane>;
  if (view === 'Infrastructure') return <>
    <Pane title="System"><StageTree view="Infrastructure" /></Pane>
    <Pane title="Tables"><TablesList /></Pane>
  </>;
  if (view === 'Intelligence') return <Pane title="Market intelligence"><IntelTree /></Pane>;
  if (stageOf(view)) return <Pane title={stageOf(view)!.title}><StageTree view={view} /></Pane>;
  if (view === 'Strategy Studio') return <StageTree view={view} />;
  if (view === 'Flow') return <Pane title="Calculation flow"><StageTree view={view} /></Pane>;
  if (view === 'Option chain') return <Pane title="Option chain"><StageTree view={view} /></Pane>;
  if (view === 'Access') return <Pane title="Access & organisations"><StageTree view="Access" /></Pane>;
  if (view === 'Overview' || view === 'Operations') return <>
    <Pane title="Problems" count={problems || undefined}><Problems overview={overview} /></Pane>
    <Pane title="Trading flow"><FlowList view={view} open={v => goto(v)} counts={aud.platform} /></Pane>
    <Pane title="Feeds" count={overview ? `${overview.feeds.live}/${overview.feeds.collectors}` : undefined}><Feeds /></Pane>
    <Pane title="Market watch"><MarketWatch /></Pane>
  </>;
  // A screen that publishes its own sections lists them; only a screen without sections falls back to a short Go to list.
  if (stageSections[view]?.length) return <Pane title={view}><StageTree view={view} /></Pane>;
  return <Pane title="Go to">{DESTINATIONS.filter(d => d.group !== 'Home').slice(0, 12).map(d =>
    <button key={d.label} className="sb-row" onClick={() => goto(d.view, d.section)}>{d.group} › {d.label}</button>)}</Pane>;
}
