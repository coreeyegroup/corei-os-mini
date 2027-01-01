/* The frame every trading stage uses, so every stage looks and reads the same.
 * Why: 1000+ users move between eight stages; the same layout everywhere means learning it once.
 * Purpose: sign-in, the stage header (number, title, the question it answers, what comes in and goes out, with
 * links to the neighbouring stages), the grouped section bar (Overview · Work · Monitor · Configure, plus the stage
 * map), the section's title and one-line explanation, and the re-authentication dialog.
 * Must never: hold stage data (each stage view does). */
import { Fragment, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { openWorkspace } from './workspaceLinks';
import { SubWorkspace } from './SubWorkspace';
import { useViewVisible } from './visibility';
import { api } from './Configuration';
import { SignIn } from './Infrastructure';
import Stage from './Pipeline';
import { PIPELINE, stageOf } from './flow';
import type { View } from './layout';
import { goto, homeOf, publishSections, useSection } from './nav';
import { StartHere } from './QuickStart';
import ErrorBoundary from './ErrorBoundary';
import './configuration.css';
import './infrastructure.css';
import './marketdata.css';
import { fmtTime } from './userSettings';
import { Info } from './Info';

export type Row = Record<string, any>;
export type Section = { id: string; label: string; group: 'Overview' | 'Work' | 'Monitor' | 'Configure'; hint: string; render: (ctx: Ctx) => ReactNode };
/* 1.48.0 (AC-03): may(method, route) is the server's own answer for one action (POST /api/access/may), so a button is
 * shown exactly when the click would be accepted. While it is not known (loading, an older server) the broad role flag
 * given as fallback decides, as before. */
export type Ctx = { user: Row; canOps: boolean; canRisk: boolean; open: (section: string) => void; may: (method: string, route: string, fallback: boolean) => boolean };
export const ACTIONS: [string, string][] = [
  ['POST', '/api/cockpit/decisions/{decision_id}/approve'], ['POST', '/api/cockpit/decisions/{decision_id}/reject'],
  ['POST', '/api/cockpit/protection/{step_id}/resolve'], ['POST', '/api/cockpit/tick'], ['POST', '/api/cockpit/watches'],
  ['POST', '/api/trading/execution/decisions/{intent_id}/execute'], ['POST', '/api/trading/execution/decisions/{intent_id}/decline'],
  ['POST', '/api/trading/orders'], ['POST', '/api/trading/orders/{order_id}/cancel'], ['POST', '/api/trading/orders/{order_id}/modify'],
  ['POST', '/api/trading/orders/{order_id}/resolve'], ['POST', '/api/trading/orders/{order_id}/resolve-replace'],
  ['POST', '/api/trading/orders/{order_id}/release'], ['POST', '/api/trading/orders/{order_id}/check-broker'],
  // 1.50.0 (AC-03, continued): risk, portfolio, post-trade, execution and strategy-case controls ask the same check
  ['DELETE', '/api/calc/bindings/{binding_id}'], ['DELETE', '/api/trading/portfolio/copy-links/{link_id}'], ['DELETE', '/api/trading/portfolio/partitions/{partition_id}'],
  ['DELETE', '/api/trading/risk/scenarios/{scenario_id}'], ['POST', '/api/calc/graphs/{code}/versions/{n}/{action}'], ['POST', '/api/cockpit/truth/cells/{cell_id}/library'],
  ['POST', '/api/cockpit/truth/cells/{cell_id}/status'], ['POST', '/api/cockpit/truth/run'], ['POST', '/api/cockpit/watches'], ['POST', '/api/strategy-intel/cases/{strategy_id}/candidate'],
  ['POST', '/api/strategy-intel/cases/{strategy_id}/gates'], ['POST', '/api/strategy-intel/cases/{strategy_id}/move'], ['POST', '/api/strategy-intel/cases/{strategy_id}/waive'],
  ['POST', '/api/trading/execution/algos-tick'], ['POST', '/api/trading/execution/dispatch'], ['POST', '/api/trading/posttrade/reconcile/{account_id}'], ['POST', '/api/trading/orders/{order_id}/check-broker'],
  ['POST', '/api/trading/orders/{order_id}/release'], ['POST', '/api/trading/posttrade/broker/{account_id}/read'], ['POST', '/api/trading/risk/actions/{action_id}/decide'],
  ['POST', '/api/trading/risk/budgets'], ['POST', '/api/trading/risk/cases'], ['POST', '/api/trading/risk/cases/{case_id}'], ['POST', '/api/trading/risk/profile'],
  ['POST', '/api/trading/risk/reports'], ['POST', '/api/trading/risk/states'], ['PUT', '/api/strategy-intel/cases/{strategy_id}'], ['PUT', '/api/strategy-intel/settings'],
  ['PUT', '/api/trading/intelligence-stages'], ['PUT', '/api/trading/risk/playbooks/{playbook_id}'],
];
const GROUPS = ['Overview', 'Work', 'Monitor', 'Configure'] as const;

/* "All panels": every item of the domain on one page, each a panel that opens and closes (remembered per viewer), with
 * an index. Each panel opens as its own sub-tab (⤢), in a new browser tab (↗) or window (⧉). */
export type Panel = { id: string; label: string; group: string; hint: string; render: () => ReactNode };
function readJson<T>(k: string, fallback: T): T { try { const v = JSON.parse(localStorage.getItem(k) ?? 'null'); return v ?? fallback; } catch { return fallback; } }
function writeJson(k: string, v: unknown) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } }
export function Workspace({ view, sections, alone, groups = GROUPS }: { view: View; sections: Panel[]; alone: (id: string) => void; groups?: readonly string[] }) {
  const panelGroup = useId();
  const storeKey = `corei.workspace.closed.${view}`;
  const [closed, setClosed] = useState<string[]>(() => readJson(storeKey, []));
  const save = (next: string[]) => { setClosed(next); writeJson(storeKey, next); };
  const toggle = (id: string) => save(closed.includes(id) ? closed.filter(x => x !== id) : [...closed, id]);
  return <div className="ws">
    <nav className="ws-index ws-index-slim" aria-label="All panels">
      <Info label="About All panels">Every item of this area on one page. Click a header to open or close it (remembered); ⤢ opens one as its own sub-tab, ↗ in a new browser tab, ⧉ in a new window.</Info>
      <span className="ws-index-all"><button onClick={() => save([])}>Open all</button><button onClick={() => save(sections.map(x => x.id))}>Close all</button></span>
    </nav>
    {sections.map(s => <section key={s.id} id={`ws-${view}-${s.id}`} className={`ws-panel ${closed.includes(s.id) ? 'closed' : ''}`} aria-label={s.label}>
      <header className="ws-head" onClick={event => { if (event.target === event.currentTarget) toggle(s.id); }}>
        <button type="button" className="ws-toggle" aria-expanded={!closed.includes(s.id)} aria-controls={`${panelGroup}-${s.id}`} onClick={() => toggle(s.id)}>
          <span className="ws-caret" aria-hidden="true">{closed.includes(s.id) ? '▸' : '▾'}</span><b>{s.label}</b>
        </button>
        <small className="cfg-pill">{s.group}</small><Info label={`About ${s.label}`}>{s.hint}</Info>
        {homeOf(view, s.id) && <button className="linkish ws-home" title="The page that owns this record (full history and actions); this view stays here too."
          onClick={() => { const h = homeOf(view, s.id)!; goto(h.view as View, h.section); }}>Home: {homeOf(view, s.id)!.label} ↗</button>}
        <span className="ws-tools">
          <button className="ws-ico" aria-label={`Open ${s.label} alone`} title="Open as its own sub-tab" onClick={() => alone(s.id)}>⤢</button>
          <button className="ws-ico" aria-label={`Open ${s.label} in new tab`} title="Open this item in a new browser tab" onClick={() => openWorkspace(view, false, s.id)}>↗</button>
          <button className="ws-ico" aria-label={`Open ${s.label} in new window`} title="Open this item in a new browser window" onClick={() => openWorkspace(view, true, s.id)}>⧉</button>
        </span>
      </header>
      <div id={`${panelGroup}-${s.id}`} className={closed.includes(s.id) ? undefined : "ws-body"} hidden={closed.includes(s.id)}>
        {!closed.includes(s.id) && <ErrorBoundary name={s.label}>{s.render()}</ErrorBoundary>}
      </div>
    </section>)}
  </div>;
}

/* The same header on every stage workspace: the item shown and what it is for, then what this stage answers and what
 * it hands on. The stages themselves are the main workspaces (rail and main tabs), so they are not repeated here. */
export function StageBar({ view, title, hint }: { view: View; title: string; hint: string }) {
  const stage = stageOf(view);
  if (!stage) return <header className="cfg-head page-head"><h1>{title}</h1><Info label={`About ${title}`} intro={`${view}:${title}`}>{hint}</Info></header>;
  return <header className="cfg-head page-head stage-head">
    <span className="st-crumb">{stage.n} · {stage.title} ›</span><h1>{title}</h1>
    <Info label={`About ${title}`} intro={`${view}:${title}`}><b>{title}:</b> {hint}<br /><b>This stage answers:</b> {stage.question}<br /><b>It hands on:</b> {stage.feeds}.</Info>
  </header>;
}

/* 1.38.0 (Access gap N3): `single` shows one section at a time — the side list is the only way to move, nothing piles up
 * as tabs. Re-selecting the current section sends corei-section-reselect, so a page that drilled into a detail (a person,
 * an organisation) returns to its list (N5). Groups with no section are not drawn. */
export default function StageShell({ view, sections, title, allPanels = true, defaultSection, initialTabs, groupLabels, single }: { view: View; sections: Section[]; title?: string; allPanels?: boolean; defaultSection?: string; initialTabs?: string[]; groupLabels?: Partial<Record<Section['group'], string>>; single?: boolean }) {
  const isStage = Boolean(stageOf(view));
  const all = [...(allPanels ? [{ id: 'workspace', label: 'All panels', group: (groupLabels ? 'Configure' : 'Overview') as Section['group'], hint: 'Every item of this stage on one page — dashboards, work, monitors and settings — each opens and closes.', render: () => null }] : []),
    ...sections, ...(isStage ? [{ id: 'stage', label: 'Stage map', group: 'Configure' as const, hint: 'What this stage does, its components and how far each is built.', render: () => null }] : [])];
  // One order everywhere: by group (Overview, Work, Monitor, Configure), as the side bar shows them.
  all.sort((a, b) => GROUPS.indexOf(a.group as typeof GROUPS[number]) - GROUPS.indexOf(b.group as typeof GROUPS[number]));
  const [tab, setTab] = useSection<string>(view, defaultSection ?? all[0].id, all.map(s => s.id));
  useEffect(() => { publishSections(view, all.map(s => ({ id: s.id, label: s.label, group: groupLabels?.[s.group] ?? s.group }))); }, [view, all.map(s => s.id).join()]);
  const [user, setUser] = useState<Row | null | undefined>(undefined);
  useEffect(() => {
    const check = () => void api('operator/session').then(s => setUser(s?.username ? s : null)).catch(() => setUser(null));
    check(); window.addEventListener('corei-session', check); return () => window.removeEventListener('corei-session', check);
  }, []);
  const [allowed, setAllowed] = useState<Record<string, boolean | null>>({});
  useEffect(() => {
    if (!user) { setAllowed({}); return; }
    void api('access/may', 'POST', { items: ACTIONS }).then(r => setAllowed(Object.fromEntries((r?.items ?? []).map((x: Row) => [`${x.method} ${x.path}`, x.allowed]))))
      .catch(() => setAllowed({}));   // an older server: the role flags decide, as before
  }, [user?.username, user?.tenant_id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const stage = stageOf(view) ?? { title: title ?? String(view) };
  const current = all.find(s => s.id === tab) ?? all[0];
  const nav = <nav className="cfg-nav" aria-label={`${stage.title} sections`}>
    {GROUPS.filter(g => all.some(s => s.group === g)).map(g => <Fragment key={g}><span className="cfg-nav-group">{groupLabels?.[g] ?? g}</span>
      {all.filter(s => s.group === g).map(s => <button key={s.id} aria-current={tab === s.id ? 'page' : undefined} onClick={() => {
        if (s.id === tab) window.dispatchEvent(new CustomEvent('corei-section-reselect', { detail: { view, section: s.id } }));
        setTab(s.id); }}><span>{s.label}</span></button>)}</Fragment>)}
  </nav>;
  if (tab === 'stage' && !user) return <div className="cfg md">{nav}<Stage view={view} open={v => goto(v)} /></div>;
  if (user === undefined) return <div className="cfg md">{nav}<div className="content"><p>Checking sign-in…</p></div></div>;
  if (user === null) return <div className="cfg md">{nav}<SignIn title={stage.title.toUpperCase()} done={s => setUser(s)} /></div>;
  const roles: string[] = user.roles ?? [];
  const ctx: Ctx = { user, canOps: roles.includes('TRADING_OPS') || roles.includes('ADMIN'), canRisk: roles.includes('RISK_APPROVER') || roles.includes('ADMIN'), open: setTab,
    may: (method, route, fallback) => { const v = allowed[`${method} ${route}`]; return v === undefined || v === null ? fallback : v; } };
  return <div className="cfg md">
    {nav}
    <section className="cfg-main">
      <StageBar view={view} title={current.label} hint={current.hint} />
      {isStage && tab === 'workspace' && <StartHere ctx={ctx} />}
      {single ? <div className="cfg-pane">{current.render(ctx)}</div> :
      <SubWorkspace view={view} label={stage.title} tab={tab} setTab={setTab} initial={initialTabs ?? all.map(x => x.id)}
        items={all.map(x => ({ id: x.id, label: x.label, group: groupLabels?.[x.group] ?? x.group, hint: x.hint }))}
        render={id => <div className="cfg-pane">{id === 'workspace' ? <Workspace view={view} sections={sections.map(x => ({ ...x, render: () => x.render(ctx) }))} alone={setTab} />
          : id === 'stage' ? <Stage view={view} open={v => goto(v)} /> : (all.find(x => x.id === id) ?? all[0]).render(ctx)}</div>} />}
    </section>
  </div>;
}

/* Small shared pieces for the stage views. */
export function useData<T = Row>(path: string | null, every = 15_000, deps: unknown[] = []): [T | null, string, () => void] {
  const [result, setResult] = useState<{ path: string; data: T | null; error: string } | null>(null);
  const [n, setN] = useState(0);
  const visible = useViewVisible();
  useEffect(() => {
    if (!path) return;
    // 1.40.3: a background workspace loads nothing until it is first shown (each page load used to fetch every open tab's
    // data, ~100 requests); once shown it keeps what it has and polls again when shown.
    if (!visible) return;
    let live = true;
    const load = () => void api(path).then(d => { if (live) setResult({ path, data: d, error: '' }); }).catch(e => {
      if (live) setResult(previous => ({ path, data: previous?.path === path ? previous.data : null, error: (e as Error).message }));
    });
    load();
    const t = every ? window.setInterval(load, every) : 0;
    return () => { live = false; if (t) window.clearInterval(t); };
  }, [path, n, visible, ...deps]);
  return [result?.path === path ? result.data : null, result?.path === path ? result.error : '', () => setN(x => x + 1)];
}

export function DeploymentFilter({ label, clear }: { label: string; clear: () => void }) {
  return <div className="intel-bar"><span>Deployment <strong>{label}</strong></span>
    <button onClick={clear}>Show all deployments</button></div>;
}

export const when = (v?: string | null) => fmtTime(v);
export const ago = (v?: string | null) => { if (!v) return '—'; const s = (Date.now() - new Date(v).getTime()) / 1000; return s < 90 ? `${Math.round(s)} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : when(v); };
export const num = (v: any, d = 2) => v == null || v === '' ? '–' : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
export const money = (v: any, ccy?: string) => v == null ? '–' : `${Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}${ccy ? ' ' + ccy : ''}`;
export const pill = (v: string, cls = '') => <span className={`cfg-pill ${cls}`}>{String(v).toLowerCase().replace(/_/g, ' ')}</span>;
export const STATE_CLS: Record<string, string> = { FILLED: 'ok', ACTED: 'ok', VALID: 'ok', ACTIVE: 'ok', APPROVED: 'ok', ACKNOWLEDGED: 'demo', SUBMITTED: 'demo', NEW: 'demo',
  PARTIALLY_FILLED: 'demo', REJECTED: 'live', UNKNOWN: 'live', CANCELLED: 'off', EXPIRED: 'off', CANCEL_PENDING: 'warn', REPLACE_PENDING: 'warn', REFUSED: 'live', NO_CHANGE: 'off', ORDERED: 'ok' };
export const statePill = (v: string) => pill(v, STATE_CLS[v] ?? '');
export function Kpis({ items }: { items: [string, ReactNode, string?, string?][] }) {
  return <div className="intel-kpis">{items.map(([l, v, hint, cls]) => <div key={l} className={`intel-kpi ${cls ?? ''}`} title={hint}><small>{l}</small><b>{v}</b></div>)}</div>;
}
export function Msg({ error, notice }: { error?: string; notice?: string }) {
  return <>{error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}</>;
}
export function Reasons({ list }: { list?: string[] }) {
  if (!list?.length) return null;
  return <ul className="st-reasons">{list.map((r, i) => { const [code, ...rest] = String(r).split(': '); return <li key={i}><code>{code}</code>{rest.length ? ` ${rest.join(': ')}` : ''}</li>; })}</ul>;
}
export const key = () => 'k' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
