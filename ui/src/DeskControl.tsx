/* Workspace control desk: one shared workspace with Input → Processing → Output, Start / Pause / Stop, and its results.
 *
 * Why it exists: a desk must run what it shows. The saved layouts could only view and launch a read-only scan.
 * Purpose: list every workspace with its state and today's figures; edit one desk's three columns; Validate (every check
 * with why and a fix), Test run (a read-only scan), Start (confirm which existing deployments to adopt), Pause, Resume,
 * Stop (keep / cancel working orders / close positions, the last confirmed), Emergency stop; staged changes on a running
 * desk with review and apply; results by tab (runs, signals, decisions, orders, positions, log).
 * Must never: send, cancel or close anything itself (the server does it through the OMS and risk check); switch order
 * sending on; act on a run another desk controls.
 * Dependencies: Configuration.api, StageShell helpers, nav.goto, workspaceLinks. Consumers: MyWorkspaces.
 * Architectural position: UI over /api/trading/desks.
 * 0.86.0 (DEC-129): Processing in stage order; one trade plan (step 6) and one set of quality gates written to every
 * setting that reads them; the route is an Output choice; choosers open in place (one window level).
 */
import { Cockpit, CockpitSettings, useFnoIntel } from './OptionsCockpit';
import { FnoStepDetail } from './OptionsDesk';
import { FnoBar, FnoBaskets, FnoCoverage, FnoInput, FnoIntel, FnoJournal, FnoOutput, FnoPick, MiniChain, FnoPositions, FnoReadout, FnoSelector, FnoStructure, INDEX_KEYS, OPTIONS_DEFAULT, fnoChips, fnoNote, selChips, selNote, useFnoPlans, useFnoSelect } from './OptionsDesk';
import { IST } from './userSettings';
import ExecutePanel from './ExecutePanel';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api } from './Configuration';
import { goto, openScanRun, takeNew } from './nav';
import { ChooseList, Drop, FloatWin, MultiSelect } from './Pickers';
import { Icon } from './icons';
import { FlowStrip, FlowTable, FlowWindow, Spark, useDeskFlow, type LiveMode } from './DeskFlow';
import { AiStep, DecisionBoard, EngineStep, IntelStep, RouteCards, decisionOf, engineInputs, type Decision } from './DeskDecision';
import { Msg, ago, pill, statePill, useData, when, type Row } from './StageShell';
import { ReadyPill } from './Readiness';
import { usePublishRoute, launchContext } from './workspaceLinks';
import WorkspaceChart, { defaultChart, type ChartSettings } from './WorkspaceChart';

const TIMEFRAMES = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const ENVS: [string, string, string][] = [
  ['OBSERVE', 'Observe', 'Signals only. Nothing is ordered.'],
  ['PAPER', 'Paper', 'Simulated by COREI at live prices; nothing reaches a broker.'],
  ['DEMO', 'Broker DEMO', 'Real orders to a demo account (needs DEMO order sending on).'],
  ['LIVE', 'LIVE', 'Real money. Needs LIVE order sending on (owner control).'],
];
/** 0.74.0: who may start a LIVE desk, as the server decides it (Setup › Platform mode), not a fixed sentence. */
const liveRule = (a?: Row | null) => !a ? '' : a.live_start === 'SELF'
  ? ` ${a.operating} mode: you may start it yourself (${a.source}).`
  : ` ${a.operating} mode: a second person starts it (${a.source}).`;
const HANDOFFS: [string, string][] = [['SIGNAL_ONLY', 'Signal only'], ['APPROVE', 'Ask me to approve'], ['AUTO', 'Automatic (risk-checked)']];
const STOPS: [string, string][] = [
  ['KEEP', 'Stop new decisions; keep working orders and positions'],
  ['CANCEL_ORDERS', "Stop and cancel this workspace's working orders"],
  ['CLOSE_POSITIONS', "Stop, cancel orders and close this workspace's positions (asks again)"],
];
const TEMPLATES: [string, string][] = [['CUSTOM', 'Custom'], ['INSTRUMENT', 'Instrument desk'], ['SCANNER', 'Strategy scanner'],
  ['MULTI_STRATEGY', 'Multi-strategy'], ['ACCOUNT', 'Account desk'], ['RESEARCH', 'Research (signals; execute by hand)'], ['EXECUTION', 'Execution desk'],
  ['OPTIONS', 'Options desk (India)']];
const TABS = ['runs', 'signals', 'decisions', 'orders', 'positions', 'log', 'flow'] as const;
const CLOSED_KEY = 'corei-os-mini.desk-tabs.closed';   // workspace tabs closed in this browser (1.28.0)
const STATE_CLS: Record<string, string> = { RUNNING: 'ok', PARTIAL: 'warn', HELD: 'warn', PAUSED: 'warn', STOPPED: 'off' };
const MARK: Record<string, string> = { PASS: '✓', WARN: '!', FAIL: '✕' };

/** 0.73.0 selection policy: what to pass, which one, when and how much (server: trading.ideas.Selection). */
type Sel = { enabled: boolean; min_strength: number; min_probability: number; min_samples: number; min_rr: string; min_expected_r: string | null;
  mtf: string; mtf_min_probability: number; horizon_bars: number; conflict: string; entry: string; pullback_atr: string; stop: string; stop_atr: string;
  structure_bars: number; target_r: string; max_hold_bars: number; size_by_confidence: boolean; cost_ticks: number };
const SEL: Sel = { enabled: false, min_strength: 0, min_probability: 0, min_samples: 20, min_rr: '0', min_expected_r: null, mtf: 'OFF', mtf_min_probability: 0,
  horizon_bars: 10, conflict: 'SKIP', entry: 'MARKET', pullback_atr: '0.5', stop: 'ATR', stop_atr: '1.5', structure_bars: 10, target_r: '2', max_hold_bars: 50,
  size_by_confidence: false, cost_ticks: 0 };
type Cfg = {
  input: { sources: string[]; instruments: string[]; timeframes: string[]; pins?: Record<string, string> };
  processing: { strategies: { strategy_id: string; version_id: string | null; confirm?: string[] }[]; signal_expiry_bars: number; selection?: Sel; decision?: Decision;
    sizing: { method: string; quantity?: string | null; risk_pct?: string | null; atr_multiple?: string | null; notional?: string | null };
    protect: { stop_atr?: string | null; take_atr?: string | null } };
  output: { environment: string; environments?: string[]; handoff: string; accounts: string[]; order_type: string; approval_minutes: number; stop_policy: string };
};
const blank = (): Cfg => ({
  input: { sources: [], instruments: [], timeframes: [] },
  processing: { strategies: [], signal_expiry_bars: 2, sizing: { method: 'FIXED_QTY', quantity: '1' }, protect: {} },
  output: { environment: 'OBSERVE', environments: ['OBSERVE'], handoff: 'APPROVE', accounts: [], order_type: 'MARKET', approval_minutes: 10, stop_policy: 'KEEP' },
});
const templateCfg = (t: string): Cfg => {
  const c = blank();
  if (t === 'RESEARCH') c.output.handoff = 'SIGNAL_ONLY';
  if (t === 'EXECUTION') { c.output.environment = 'PAPER'; c.output.environments = ['PAPER']; c.output.handoff = 'AUTO'; }
  if (t === 'ACCOUNT' || t === 'MULTI_STRATEGY' || t === 'INSTRUMENT') { c.output.environment = 'PAPER'; c.output.environments = ['PAPER']; }
  if (t === 'OPTIONS') (c.processing as any).options = OPTIONS_DEFAULT;   // 0.91.0: underlyings, expiry rule, volatility view, structures, strikes, sizing
  return c;
};
/** 0.80.0: the chosen environments (older settings: the one environment), lowest first; the server's rule for an account. */
const RANK = ['OBSERVE', 'PAPER', 'DEMO', 'LIVE'];
// 0.86.0 Processing in the platform's own stage order (Market data → Market intelligence → Signal intelligence → Strategy
// → decision): what is known, what the strategies say, how it is combined, the independent check, then the one trade plan.
// What may go on to execution is an Output choice (one place with the hand-off).
const STEPS: [string, string][] = [['mi', 'Market intelligence'], ['si', 'Signal intelligence'], ['strategies', 'Strategies'], ['engine', 'Decision engine'],
  ['ai', 'AI check'], ['plan', 'Trade plan & size']];

/** 0.86.0: the trade plan — entry, stop, target — has one place (step 6). It is written to every setting that reads it
 *  (the engine's plan, the order's protective stop / target, the strategy-entry filter, Risk % sizing), so they never differ. */
type Plan = { entry: 'MARKET' | 'LIMIT'; pullback_atr: string; stop: 'ATR' | 'STRUCTURE' | 'STRATEGY_LINE' | 'NONE'; stop_atr: string; swing_bars: number;
  target: 'R' | 'LEVELS' | 'NONE'; target_r: string };
const SCALE = 1_000_000n;   // exact decimals (6 places) as integers: never a float
const big = (v: string) => { const [i, f = ''] = String(v || '0').split('.'); return BigInt(i || '0') * SCALE + BigInt((f + '000000').slice(0, 6)); };
const txt = (n: bigint) => { const i = n / SCALE, f = (n % SCALE).toString().padStart(6, '0').replace(/0+$/, ''); return f ? `${i}.${f}` : `${i}`; };
export const mulDec = (a: string, b: string) => txt(big(a) * big(b) / SCALE);
export const divDec = (a: string, b: string) => { const d = big(b); if (d === 0n) return '0'; const q = (big(a) * 100n + d / 2n) / d; return txt(q * SCALE / 100n); };
const selOf = (c: Cfg): Sel => ({ ...SEL, ...(c.processing.selection ?? {}) });
export function planOf(c: Cfg): Plan {
  const sel = selOf(c), e = decisionOf(c.processing.decision).engine, pr = c.processing.protect ?? {};
  if (sel.enabled) return { entry: sel.entry === 'PULLBACK' ? 'LIMIT' : 'MARKET', pullback_atr: sel.pullback_atr, stop: sel.stop as Plan['stop'], stop_atr: sel.stop_atr,
    swing_bars: sel.structure_bars, target: e.target === 'LEVELS' ? 'LEVELS' : 'R', target_r: sel.target_r };
  const k = pr.stop_atr || null;   // without the filter, orders use the protective ATR stop and target
  return { entry: 'MARKET', pullback_atr: sel.pullback_atr, stop: k ? 'ATR' : 'NONE', stop_atr: k ?? e.stop_atr, swing_bars: sel.structure_bars,
    target: pr.take_atr && k ? (e.target === 'LEVELS' ? 'LEVELS' : 'R') : 'NONE', target_r: pr.take_atr && k ? divDec(pr.take_atr, k) : sel.target_r };
}
export const forcesFilter = (p: Plan) => p.entry === 'LIMIT' ? 'the entry is a limit order' : p.stop === 'STRUCTURE' || p.stop === 'STRATEGY_LINE' ? 'the stop uses structure' : '';
export function applyPlan(c: Cfg, p: Plan): Cfg {
  const d = decisionOf(c.processing.decision);
  d.engine = { ...d.engine, entry: p.entry === 'LIMIT' ? 'LEVEL' : 'MARKET', stop: p.stop === 'STRUCTURE' || p.stop === 'STRATEGY_LINE' ? 'STRUCTURE' : 'ATR', stop_atr: p.stop_atr,
    target: p.target === 'LEVELS' ? 'LEVELS' : 'R', target_r: p.target_r };
  c.processing.decision = d;
  c.processing.protect = { stop_atr: p.stop === 'NONE' ? null : p.stop_atr, take_atr: p.stop === 'NONE' || p.target === 'NONE' ? null : mulDec(p.stop_atr, p.target_r) };
  const sel = selOf(c);
  c.processing.selection = { ...sel, entry: p.entry === 'LIMIT' ? 'PULLBACK' : 'MARKET', pullback_atr: p.pullback_atr, stop: p.stop === 'NONE' ? 'ATR' : p.stop, stop_atr: p.stop_atr,
    structure_bars: p.swing_bars, target_r: p.target_r, enabled: sel.enabled || !!forcesFilter(p) };
  if (c.processing.sizing.method === 'RISK_PCT') c.processing.sizing.atr_multiple = p.stop_atr;
  return c;
}
/** The quality gates as one set: the values that filtered orders win (the entry filter when on, else the engine's). */
function unifyGates(c: Cfg): Cfg {
  const sel = selOf(c), d = decisionOf(c.processing.decision);
  const g = sel.enabled ? { min_probability: sel.min_probability, min_samples: sel.min_samples, min_rr: sel.min_rr, horizon_bars: sel.horizon_bars }
    : { min_probability: d.engine.min_probability, min_samples: d.engine.min_samples, min_rr: d.engine.min_rr, horizon_bars: d.engine.horizon_bars };
  c.processing.decision = { ...d, engine: { ...d.engine, ...g } };
  c.processing.selection = { ...sel, ...g };
  return c;
}
const fp = (c: Cfg) => JSON.stringify([decisionOf(c.processing.decision).engine, { stop_atr: c.processing.protect?.stop_atr ?? null, take_atr: c.processing.protect?.take_atr ?? null },
  selOf(c), c.processing.sizing]);
export const unify = (c: Cfg): Cfg => applyPlan(unifyGates(c), planOf(unifyGates(c)));
const envsOf = (o: Cfg['output']) => (o.environments?.length ? o.environments : [o.environment]).slice().sort((a, b) => RANK.indexOf(a) - RANK.indexOf(b));
const envFor = (envs: string[], accountEnv: string) => (accountEnv === 'DEMO' || accountEnv === 'LIVE') && envs.includes(accountEnv) ? accountEnv
  : envs.includes('PAPER') ? 'PAPER' : envs.includes('OBSERVE') ? 'OBSERVE' : null;
const toggle = (list: string[], v: string) => list.includes(v) ? list.filter(x => x !== v) : [...list, v];
const plain = (v?: string) => String(v ?? '').toLowerCase().replaceAll('_', ' ');
const err = (e: unknown) => (e as Error).message;

export default function DeskControl({ onLayouts, lead }: { onLayouts: () => void; lead?: ReactNode }) {
  const [list, listError, reloadList] = useData<{ items: Row[] }>('trading/desks', 10_000);
  const [cat, , reloadCat] = useData<Row>('trading/desks/catalogue', 60_000);
  const routedKey = launchContext(window.location.search).section?.match(/^d-([0-9a-f]{32})$/)?.[1];
  const [selected, setSelected] = useState<string | null>(null);
  const [overview, setOverview] = useState(!routedKey);
  const items = list?.items ?? [];
  useEffect(() => {   // a copied link opens the same workspace (section d-<id without dashes>; the router allows 40 characters)
    if (routedKey && !selected && list) { const hit = list.items.find(d => d.id.replaceAll('-', '') === routedKey); if (hit) setSelected(hit.id); else setOverview(true); }
  }, [list]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // 0.80.0: the explorer opens a desk (d-<id>) or the overview (desks)
    const on = (e: Event) => { const d = (e as CustomEvent).detail; if (d?.view !== 'My Workspaces') return;
      if (d.section === 'desks') { setOverview(true); return; }
      const key = String(d.section ?? '').match(/^d-([0-9a-f]{32})$/)?.[1];
      const hit = key && list?.items.find(x => x.id.replaceAll('-', '') === key);
      if (hit) { setSelected(hit.id); setOverview(false); setNotice(''); setError(''); } };
    window.addEventListener('corei-goto', on);
    return () => window.removeEventListener('corei-goto', on);
  }, [list]);
  useEffect(() => {   // 0.80.0: "+ New" in the explorer (taken once the list is here)
    const on = () => { if (!list) return; const r = takeNew('desk'); if (r) void create(r.template); };
    on();
    window.addEventListener('corei-new-workspace', on);
    return () => window.removeEventListener('corei-new-workspace', on);
  }, [list]); // eslint-disable-line react-hooks/exhaustive-deps
  const current = items.find(d => d.id === selected) ?? null;
  // 1.28.0: each workspace tab closes (×) like a browser tab. Closing only hides the tab in this browser: the workspace,
  // its runs and its results stay; it is listed in All workspaces and the explorer, and opening it shows its tab again.
  const [closed, setClosedState] = useState<string[]>(() => { try { return JSON.parse(localStorage.getItem(CLOSED_KEY) ?? '[]'); } catch { return []; } });
  const setClosed = (ids: string[]) => { setClosedState(ids); try { localStorage.setItem(CLOSED_KEY, JSON.stringify(ids)); } catch { /* storage off: this session only */ } };
  useEffect(() => { if (selected && closed.includes(selected)) setClosed(closed.filter(x => x !== selected)); }, [selected]); // eslint-disable-line react-hooks/exhaustive-deps
  const closeTab = (id: string) => {
    const open = items.filter(d => !closed.includes(d.id) && d.id !== id);
    setClosed([...closed, id]);
    if (id === selected) { const next = open[0]; if (next) { setSelected(next.id); setOverview(false); } else { setSelected(null); setOverview(true); } }
  };
  const tabs = items.filter(d => !closed.includes(d.id) || d.id === selected);
  usePublishRoute('My Workspaces', overview || !current ? 'desks' : `d-${current.id.replaceAll('-', '')}`, '', !!list);
  const [notice, setNotice] = useState(''), [error, setError] = useState('');
  const create = async (template: string) => {
    const label = TEMPLATES.find(t => t[0] === template)?.[1] ?? 'Workspace';
    const name = window.prompt('Name for the new workspace', `${label} ${items.length + 1}`)?.trim();
    if (!name) return;
    try {
      const d = await api('trading/desks', 'POST', { name, template, config: templateCfg(template) });
      setSelected(d.id); setOverview(false); setNotice(`Created “${d.name}”. Choose its input, processing and output, then Validate.`); setError('');
      reloadList(); window.dispatchEvent(new Event('corei-workspaces-changed'));
    } catch (e) { setError(err(e)); }
  };
  return <div className="dk">
    <nav className="mw-tabs dk-tabs" aria-label="Workspaces">
      {lead}
      <button aria-current={overview ? 'page' : undefined} onClick={() => setOverview(true)}>All workspaces</button>
      {tabs.map(d => <span key={d.id} className="dk-tab">
        <button aria-current={!overview && d.id === selected ? 'page' : undefined}
          onClick={() => { setSelected(d.id); setOverview(false); setNotice(''); setError(''); }}>
          <span className={`dk-dot ${STATE_CLS[d.run_state ?? d.state] ?? ''}`} aria-hidden="true">●</span> {d.name}</button>
        <button className="dk-tab-close" aria-label={`Close tab ${d.name}`} title="Close this tab (the workspace keeps running; reopen it from All workspaces)"
          onClick={e => { e.stopPropagation(); closeTab(d.id); }}>×</button></span>)}
      {items.length > tabs.length && <button className="dk-tabs-hidden" title="Workspaces whose tabs are closed: open one from the list"
        onClick={() => setOverview(true)}>+{items.length - tabs.length} closed</button>}
      <label className="dk-new"><select aria-label="New workspace template" value="" onChange={e => { if (e.target.value) void create(e.target.value); }}>
        <option value="">+ New workspace…</option>{TEMPLATES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <button onClick={onLayouts}>Research workspaces</button>
    </nav>
    <Msg error={error || listError} notice={notice} />
    {!list ? <p role="status">Loading workspaces…</p>
      : overview || !current ? <AllDesks items={items} open={id => { setSelected(id); setOverview(false); }} onCreate={() => void create('CUSTOM')} />
        : <Desk key={current.id} desk={current} cat={cat} reloadCat={reloadCat} changed={() => { reloadList(); window.dispatchEvent(new Event('corei-workspaces-changed')); }} removed={() => { setOverview(true); setSelected(null); reloadList(); window.dispatchEvent(new Event('corei-workspaces-changed')); }} />}
  </div>;
}

function AllDesks({ items, open, onCreate }: { items: Row[]; open: (id: string) => void; onCreate: () => void }) {
  if (!items.length) return <section className="dk-empty">
    <h3>No workspaces yet</h3>
    <p>A workspace is one place to choose what to watch (input), how to decide (processing) and what to do (output), then Start, Pause or Stop it.
      Feeds, strategies, risk and brokers stay shared; a workspace starts and stops only its own runs.</p>
    <button className="primary" onClick={onCreate}>Create a workspace</button>
  </section>;
  return <table className="cfg-table dk-all"><caption>Every workspace has its own settings, state and results. Start, Pause and Stop act only on its own runs.</caption>
    <thead><tr><th>Workspace</th><th>State</th><th>Input</th><th>Processing</th><th>Output</th><th>Today</th><th>Attention</th><th /></tr></thead>
    <tbody>{items.map(d => { const c: Cfg = d.config, s = d.summary ?? {}; return <tr key={d.id}>
      <td><b>{d.name}</b><br /><small>{d.shared ? 'shared' : 'private'} · owner {d.owner}</small></td>
      <td>{pill(d.run_state ?? d.state, STATE_CLS[d.run_state ?? d.state])}{d.state_reason && <><br /><small>{d.state_reason}</small></>}</td>
      <td>{c.input.sources.length} source(s) · {c.input.instruments.length} instrument(s){c.input.timeframes.length ? ` · ${c.input.timeframes.join(', ')}` : ''}</td>
      <td>{c.processing.strategies.length} strateg{c.processing.strategies.length === 1 ? 'y' : 'ies'}</td>
      <td>{envsOf(c.output).map(e => ENVS.find(x => x[0] === e)?.[1]).join(' + ')} · {plain(c.output.environment === 'OBSERVE' ? 'SIGNAL_ONLY' : c.output.handoff)} · {c.output.accounts.length} account(s)</td>
      <td>{s.signals_today ?? 0} signals · {s.orders_today ?? 0} orders · {s.open_positions ?? 0} open</td>
      <td>{d.attention?.length ? d.attention.join('; ') : '—'}</td>
      <td><button onClick={() => open(d.id)}>Open</button></td></tr>; })}</tbody></table>;
}

function Desk({ desk, cat, reloadCat, changed, removed }: { desk: Row; cat: Row | null; reloadCat?: () => void; changed: () => void; removed: () => void }) {
  const editable: Cfg = desk.staged ?? desk.config;
  // 0.86.0: stop, entry, target and the quality gates were set in up to three places; they now have one. When the saved
  // settings disagree, the values the orders used are kept everywhere and the desk asks to be saved.
  const unified = useMemo(() => unify(JSON.parse(JSON.stringify(editable)) as Cfg), []); // eslint-disable-line react-hooks/exhaustive-deps
  const merged = !!editable.processing.decision && fp(unified) !== fp(editable);   // a new desk has nothing to merge
  const [cfg, setCfg] = useState<Cfg>(unified);
  const [name, setName] = useState<string>(desk.name);
  const [shared, setShared] = useState<boolean>(desk.shared);
  const [dirty, setDirty] = useState(merged);
  const [ver, setVer] = useState<number>(desk.version);   // follows every response, so a chained action never sends a stale version
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState({ error: '', notice: merged ? 'Stop, entry, target and the quality gates were set in more than one place. They now come from one place each (Processing 4 and 6), with the values your orders used. Save to keep this.' : '' });
  const [check, setCheck] = useState<Row | null>(desk.last_check ?? null);
  const [panel, setPanel] = useState<'' | 'start' | 'stop' | 'review' | 'execute'>('');
  const [review, setReview] = useState<Row | null>(null);
  const [adopt, setAdopt] = useState<string[]>([]);
  const [stopPolicy, setStopPolicy] = useState<string>(editable.output.stop_policy);
  const [confirmClose, setConfirmClose] = useState(false);
  const [tab, setTab] = useState<typeof TABS[number]>('runs');
  const [test] = useData<Row | null>(`trading/desks/${desk.id}/test`, 10_000, [busy]);
  useEffect(() => { setVer(v => Math.max(v, desk.version)); if (!dirty) { setCfg(unify(JSON.parse(JSON.stringify(desk.staged ?? desk.config)))); setName(desk.name); setShared(desk.shared); } }, [desk.version]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // show what is missing at once, without waiting for Validate (read-only check)
    if (!check) api('trading/desks/plan', 'POST', cfg).then(setCheck).catch(() => undefined);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // a live check of unsaved settings, so the readiness strip always matches what is on screen
    if (!dirty) return;
    const t = setTimeout(() => { api('trading/desks/plan', 'POST', cfg).then(setCheck).catch(() => undefined); }, 500);
    return () => clearTimeout(t);
  }, [cfg, dirty]);
  const edit = (f: (c: Cfg) => Cfg) => { setCfg(c => f(JSON.parse(JSON.stringify(c)) as Cfg)); setDirty(true); setMsg({ error: '', notice: '' }); };
  const [step, setStep] = useState<string>('mi'), [board, setBoard] = useState(false), [flowWin, setFlowWin] = useState(false), [procWin, setProcWin] = useState(false);
  // 0.83.0: every stage's output for this desk; 0.87.0: pushed live (the operator's choice, kept in this browser)
  const [liveMode, setLiveModeState] = useState<LiveMode>(() => { try { return (localStorage.getItem('corei.desk.live') as LiveMode) || 'live'; } catch { return 'live'; } });
  const setLiveMode = (m: LiveMode) => { setLiveModeState(m); try { localStorage.setItem('corei.desk.live', m); } catch { /* storage off: this session only */ } };
  const df = useDeskFlow(desk.id, cfg, liveMode, decisionOf(cfg.processing.decision).engine.timeframe);
  // what changed since the last update flashes on its card; each card keeps a short trend of its main value
  const [clock, setClock] = useState(Date.now());
  useEffect(() => { const t = window.setInterval(() => setClock(Date.now()), 1000); return () => window.clearInterval(t); }, []);
  const trail = useRef<Record<string, (number | null)[]>>({}), lastSig = useRef<Record<string, string>>({});
  const [flash, setFlash] = useState<Record<string, number>>({});
  useEffect(() => {
    const rs: Row[] = df.flow?.rows ?? []; if (!df.flow) return;
    const mean = (v: (number | null | undefined)[]) => { const x = v.filter((y): y is number => y != null); return x.length ? Math.round(10 * x.reduce((a, b) => a + b, 0) / x.length) / 10 : null; };
    const val: Record<string, number | null> = {
      mi: mean(rs.map(r => r.mi?.now ? (r.mi.now.regime === 'TREND_UP' ? 1 : r.mi.now.regime === 'TREND_DOWN' ? -1 : 0) * Math.round(r.mi.now.confidence ?? 0) : null)),
      si: mean(rs.map(r => r.si?.mean)), strategies: df.flow.totals?.signals_today ?? null,
      engine: mean(rs.map(r => r.engine_now?.provisional?.score ?? r.engine_now?.confirmed?.score)) };
    const sig: Record<string, string> = { mi: JSON.stringify(rs.map(r => [r.mi?.now?.regime, r.mi?.now?.confidence])), si: JSON.stringify(rs.map(r => r.si?.items?.map((x: Row) => x.score))),
      strategies: JSON.stringify(rs.map(r => [r.st?.signals_today, r.st?.last?.bar_time])), engine: JSON.stringify(rs.map(r => [r.engine_now?.confirmed?.score, r.engine_now?.provisional?.score, r.decision?.last?.at, r.oc?.taken_at])) };
    const now = Date.now(), changed: Record<string, number> = {};
    Object.keys(val).forEach(k => { trail.current[k] = [...(trail.current[k] ?? []), val[k]].slice(-40); if (lastSig.current[k] !== undefined && lastSig.current[k] !== sig[k]) changed[k] = now; lastSig.current[k] = sig[k]; });
    if (Object.keys(changed).length) setFlash(f => ({ ...f, ...changed }));
  }, [df.flow]);
  const age = df.received ? Math.round((clock - df.received) / 1000) : null;
  const pace = liveMode === 'live' ? 2 : liveMode === '1' ? 1 : liveMode === '5' ? 5 : null;
  const stale = age != null && pace != null && age > Math.max(15, pace * 4);
  const onStage = (k: string) => { const st = (df.flow?.stages ?? []).find((x: Row) => x.key === k);
    if (k === 'dec') { setBoard(true); return; }
    if (k === 'mi' || k === 'si' || k === 'st') { setStep(k === 'st' ? 'strategies' : k); setProcWin(true); return; }
    if (st?.view) goto(st.view, st.section ?? undefined); };
  const dcs = decisionOf(cfg.processing.decision);
  const setDec = (f: (d: Decision) => Decision) => edit(c => { c.processing.decision = f(decisionOf(c.processing.decision)); return c; });
  const setSel = (p: Partial<Sel>) => edit(c => { c.processing.selection = { ...selOf(c), ...p }; return c; });
  const plan = planOf(cfg), setPlan = (p: Partial<Plan>) => edit(c => applyPlan(c, { ...planOf(c), ...p }));
  const inp = engineInputs(dcs.engine), aiReady = !!cat?.ai?.configured;
  const srcName = (id?: string) => { const x = (cat?.sources ?? []).find((r: Row) => r.id === id); return x ? (x.name || x.code) : ''; };
  const chosenCodes: string[] = cfg.processing.strategies.map(p => (cat?.strategies ?? []).find((s: Row) => s.id === p.strategy_id)?.code).filter(Boolean);
  const liveSignals = new Set((df.flow?.rows ?? []).flatMap((r: Row) => (r.si?.items ?? []).map((x: Row) => x.code))).size || (df.flow?.signals ?? []).length;
  const chosenStrats = cfg.processing.strategies.map(p => (cat?.strategies ?? []).find((x: Row) => x.id === p.strategy_id)).filter(Boolean) as Row[];
  // 0.92.0: an Options desk is this desk plus an F&O layer in each column (OptionsDesk.tsx); every step above stays
  const isOpt = desk.template === 'OPTIONS';
  const opt = { ...OPTIONS_DEFAULT, ...((cfg.processing as any).options ?? {}) };
  const setOpt = (p: Record<string, any>) => edit(c => { (c.processing as any).options = { ...OPTIONS_DEFAULT, ...((c.processing as any).options ?? {}), ...p }; return c; });
  const steps: [string, string][] = isOpt ? [...STEPS, ['oc', 'Option chain intelligence'], ['opt', 'Options structure & size'], ['sel', 'Contract selector (CE/PE)']] : STEPS;
  const [fnoEvery, setFnoEvery] = useState(30), [fnoTick, setFnoTick] = useState(0);
  useEffect(() => { if (!isOpt || !fnoEvery) return; const t = setInterval(() => setFnoTick(x => x + 1), fnoEvery * 1000); return () => clearInterval(t); }, [isOpt, fnoEvery]);
  const fnoEngine: Record<string, number | null> = {};   // the desk engine's confirmed score per underlying (its index instrument's row)
  for (const r of (df.flow?.rows ?? []) as Row[]) if (r.oc?.underlying && r.engine_now?.confirmed?.score != null) fnoEngine[r.oc.underlying] = Number(r.engine_now.confirmed.score);
  const fno = useFnoPlans(isOpt ? opt : { ...opt, underlyings: [] }, desk.id, fnoTick, fnoEngine);
  const [fnoBroker] = useData<Row>(isOpt ? 'oc/broker' : null, 60_000);   // 0.94.0 login and daily preparation
  const fsel = useFnoSelect(isOpt ? opt : { ...opt, underlyings: [] }, desk.id, fnoTick, fnoEngine);   // 0.93.0 which call or put
  const [fnoFocus, setFnoFocus] = useState<string>(opt.underlyings[0] ?? 'NIFTY');
  // 0.96.0: an Options desk opens on its one-screen overview; the full desk (every input, step and output) one click away, remembered per desk
  const viewKey = `corei.od.view.${desk.id}`;
  // 0.98.0: six workspace tabs (Alt+1…6): one screen, the chain, the selector, orders & positions, the journal, the full desk
  // 1.0.0: the Cockpit first (intelligence, trade, dock) — every earlier view stays
  const VIEWS = [['cockpit', 'Cockpit'], ['overview', 'Overview'], ['chain', 'Option chain'], ['selector', 'Contract selector'], ['orders', 'Orders & positions'], ['journal', 'Journal'], ['full', 'Full desk']] as const;
  type View = typeof VIEWS[number][0];
  const [fnoView, setFnoView] = useState<View>(() => { try { const v = localStorage.getItem(viewKey); return (VIEWS.find(x => x[0] === v)?.[0] ?? 'cockpit') as View; } catch { return 'cockpit'; } });
  const setView = (v: View) => { setFnoView(v); try { localStorage.setItem(viewKey, v); } catch { /* private window */ } };
  useEffect(() => { if (!isOpt) return; const k = (e: KeyboardEvent) => { if (e.altKey && !e.ctrlKey && !e.metaKey && /^[1-7]$/.test(e.key)) { e.preventDefault(); setView(VIEWS[Number(e.key) - 1][0]); } };
    window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k); }, [isOpt]);   // eslint-disable-line react-hooks/exhaustive-deps
  const ulq = opt.underlyings.join(',');
  const [fnoSession] = useData<Row>(isOpt && ulq ? `oc/session?underlyings=${ulq}` : null, 60_000, [ulq, fnoTick]);
  const [fnoCov, , reloadCov] = useData<Row>(isOpt && ulq ? `oc/coverage?underlyings=${ulq}&rule=${encodeURIComponent(opt.expiry_rule)}${Object.keys(opt.expiry_overrides ?? {}).length ? `&overrides=${encodeURIComponent(Object.entries(opt.expiry_overrides).map(([u, r]) => `${u}:${r}`).join(','))}` : ''}` : null, 30_000, [ulq, opt.expiry_rule, JSON.stringify(opt.expiry_overrides ?? {}), fnoTick]);
  const focusU = opt.underlyings.includes(fnoFocus) ? fnoFocus : (opt.underlyings[0] ?? fnoFocus);
  const fintel = useFnoIntel(isOpt && fnoView === 'cockpit' ? opt : { ...opt, underlyings: [] }, desk.id, fnoTick, fnoEngine);   // 1.0.0 the intelligence
  const [ckSet, setCkSet] = useState(false);
  const stepNote = (k: string) => k === 'sel' ? selNote(opt) : k === 'oc' || k === 'opt' ? fnoNote(k, opt) : ({
    mi: inp.mi ? `${[dcs.engine.use_regime && 'market state', dcs.engine.use_htf && 'higher timeframes'].filter(Boolean).join(' + ')} · decides on ${dcs.engine.timeframe}` : 'not used by the engine',
    si: `engine reads ${dcs.engine.signals.length} of ${liveSignals} live signals · ${dcs.engine.library_signals.length} formula(s)`,
    strategies: `${chosenStrats.length} chosen · ${chosenStrats.filter(x => x.approved_version).length} approved · ${dcs.engine.strategies.length ? `${dcs.engine.strategies.length} vote in the engine` : 'not votes in the engine'}`,
    engine: dcs.engine.method === 'PROGRAM' ? `program · ${(dcs.engine.program ?? '').split('\n').filter(l => l.includes('=') && !l.trim().startsWith('#')).length} steps · |score| ≥ ${dcs.engine.min_score}`
      : `${dcs.engine.method.toLowerCase()} · |score| ≥ ${dcs.engine.min_score}${dcs.engine.min_probability ? ` · hit rate ≥ ${dcs.engine.min_probability}%` : ''}`,
    ai: dcs.ai.role === 'OFF' ? 'off' : `${dcs.ai.role.toLowerCase()} · ${dcs.ai.min_confidence}%`,
    plan: `${plan.entry === 'LIMIT' ? 'limit entry' : 'market entry'} · ${plan.stop === 'NONE' ? 'no stop' : plan.stop === 'ATR' ? `stop ${plan.stop_atr} ATR` : `stop at structure (else ${plan.stop_atr} ATR)`}${plan.target === 'NONE' ? '' : ` · target ${plan.target_r}R${plan.target === 'LEVELS' ? ' or next level' : ''}`}`,
  } as Record<string, string>)[k];
  // What each step says now (the stages' own outputs), on the step's card; a red chip when the step is empty or contradicts another.
  const rowsNow: Row[] = df.flow?.rows ?? [];
  const reg = (g?: string) => g === 'TREND_UP' ? '▲' : g === 'TREND_DOWN' ? '▼' : g === 'RANGE' ? '↔' : g ? '~' : '·';
  const warn = (t: string) => <span className="pp-chip bad" role="alert">⚠ {t}</span>;
  const stepOut = (k: string): ReactNode => {
    // 1.2.0: steps 7–9 show their live result for the underlying in focus inside their own card
    const det = (x: 'oc' | 'opt' | 'sel') => <FnoStepDetail k={x} opt={opt} plans={fno.plans} sels={fsel.plans} errs={fno.errs} focus={focusU} setFocus={setFnoFocus} engine={fnoEngine} open={kk => { setStep(kk); setProcWin(true); }} />;
    if (k === 'oc' || k === 'opt') return opt.underlyings.length ? <>{fnoChips(k, opt, fno.plans, fno.errs)}{det(k)}</> : warn('no underlying chosen (Input)');
    if (k === 'sel') return opt.underlyings.length ? <>{selChips(opt, fsel.plans, fsel.errs)}{det('sel')}</> : warn('no underlying chosen (Input)');
    if (k === 'mi') return !inp.mi ? warn('not used: the engine ignores the market')
      : rowsNow.length ? rowsNow.slice(0, 6).map(r => <span key={r.instrument_id} className={`pp-chip ${r.mi.now?.regime === 'TREND_UP' ? 'ok' : r.mi.now?.regime === 'TREND_DOWN' ? 'bad' : ''}`}
        title={r.mi.now ? `${r.symbol}: ${String(r.mi.now.regime).toLowerCase()} · volatility ${String(r.mi.now.volatility).toLowerCase()} · ${Math.round(r.mi.now.confidence)}%` : `${r.symbol}: not computed`}>{r.symbol} {reg(r.mi.now?.regime)}</span>)
      : <small className="pp-none">{df.flow ? 'no instruments' : 'reading…'}</small>;
    if (k === 'si') return <>{!(dcs.engine.signals.length + dcs.engine.library_signals.length) && warn('the engine reads no signal')}
      {rowsNow.slice(0, 6).map(r => <span key={r.instrument_id} className={`pp-chip ${(r.si.mean ?? 0) >= 20 ? 'ok' : (r.si.mean ?? 0) <= -20 ? 'bad' : ''}`}
        title={`${r.symbol}: mean of ${(r.si.items ?? []).length} live signal(s) · ${(r.si.items ?? []).map((x: Row) => `${x.code} ${x.score}`).join(', ') || 'no live score'}`}>{r.symbol} {r.si.mean == null ? '—' : r.si.mean > 0 ? `+${r.si.mean}` : r.si.mean}</span>)}</>;
    if (k === 'strategies') return chosenStrats.length ? <>{chosenStrats.slice(0, 4).map(x => <span key={x.id} className={`pp-chip ${x.approved_version ? '' : 'warn'}`} title={x.name}>{x.code}{x.approved_version ? ` v${x.approved_version}` : ' draft'}</span>)}
        {chosenStrats.length > 4 && <small>+{chosenStrats.length - 4}</small>}<small>{df.flow ? `· ${df.flow.totals?.signals_today ?? 0} signals today (all runs)` : ''}</small></> : warn('none chosen');
    if (k === 'engine') { const last = rowsNow.filter(r => r.decision?.last).slice(0, 4);
      const nowRows = rowsNow.filter(r => r.engine_now && !r.engine_now.error).slice(0, 4);
      const tone = (d?: string) => d === 'BUY' ? 'ok' : d === 'SELL' ? 'bad' : '';
      return <>{nowRows.map(r => { const c = r.engine_now.confirmed, p = r.engine_now.provisional; return <span key={`n${r.instrument_id}`} className="pp-pair">
          <span className={`pp-chip ${tone(c?.decision)}`} title={`Last closed bar ${when(c?.bar_time)}: ${c?.decision} · score ${c?.score} · agreement ${c?.agreement}%`}>{r.symbol} {c?.decision} {c?.score ?? '—'}</span>
          {p && <span className={`pp-chip prov ${tone(p.decision)}`} title={`Forming bar ${when(p.bar_time)} (provisional: shown only, never ordered): ${p.decision} · score ${p.score}`}>now {p.score ?? '—'}</span>}</span>; })}
        {rowsNow.filter(r => r.oc && !r.oc.stale).slice(0, 3).map(r => <span key={`oc${r.instrument_id}`} className={`pp-chip ${(r.oc.score ?? 0) >= 20 ? 'ok' : (r.oc.score ?? 0) <= -20 ? 'bad' : ''}`}
          title={`${r.oc.underlying} option chain (read ${when(r.oc.taken_at)}): ${r.oc.regime ?? ''} · PCR ${r.oc.pcr ?? '—'} · ATM IV ${r.oc.atm_iv ?? '—'} · walls ${r.oc.levels?.put_wall ?? '—'}–${r.oc.levels?.call_wall ?? '—'}${dcs.engine.use_oc ? '' : ' · not an engine input (tick Option chain in the engine step)'}`}>OC {r.oc.underlying} {r.oc.score ?? '—'}</span>)}
        {rowsNow.filter(r => r.engine_now?.error).slice(0, 2).map(r => <small key={`e${r.instrument_id}`} className="pp-none" title={r.engine_now.error}>{r.symbol}: {String(r.engine_now.error).slice(0, 60)}</small>)}{!(inp.mi || inp.si || inp.st) ? warn('no inputs: steps 1–3') : (!inp.si || !inp.st || !inp.mi) && <span className="pp-chip warn" title="Add inputs in steps 1–3">reads {[inp.mi && 'market', inp.si && 'signals', inp.st && 'strategies'].filter(Boolean).join(' + ')} only</span>}
        {nowRows.length ? null : last.length ? last.map(r => <span key={r.instrument_id} className={`pp-chip ${r.decision.last.engine === 'BUY' ? 'ok' : r.decision.last.engine === 'SELL' ? 'bad' : ''}`}
          title={`${r.decision.last.outcome === 'INFO' ? 'Decision board' : 'At run time'} · ${when(r.decision.last.at)}${(r.decision.last.reasons ?? []).length ? ' · ' + r.decision.last.reasons.join('; ') : ''}`}>{r.symbol} {r.decision.last.engine ?? '—'} {r.decision.last.score ?? ''}</span>)
          : <small className="pp-none">no decision yet · <button type="button" className="link" onClick={() => setBoard(true)}>evaluate now</button></small>}</>; }
    if (k === 'ai') return dcs.ai.role !== 'OFF' && !aiReady ? warn(`set to ${dcs.ai.role.toLowerCase()}, but the analyst is not set up`)
      : <small className={aiReady ? 'ok' : 'pp-none'}>{aiReady ? `analyst ready: ${cat.ai.provider} · ${cat.ai.model}` : 'analyst not set up on the server (Off only)'}</small>;
    return <>{plan.stop === 'NONE' && warn('no stop loss')}<small>{cfg.processing.sizing.method === 'RISK_PCT' ? `${cfg.processing.sizing.risk_pct}% risk per trade` : cfg.processing.sizing.method === 'FIXED_QTY' ? `${cfg.processing.sizing.quantity} lot(s)` : `${cfg.processing.sizing.notional} per order`}
      {selOf(cfg).size_by_confidence ? ' · scaled by confidence' : ''} · decision valid {cfg.processing.signal_expiry_bars} bar(s)</small></>;
  };
  const engineStrategy = async () => {
    const r: Row = await api('trading/desks/engine-strategy', 'POST', { name: `${desk.name} engine`.slice(0, 80), timeframe: dcs.engine.timeframe,
      components: dcs.engine.library_signals.slice(0, 12).map(kind => ({ kind, weight: 1 })), entry: dcs.engine.min_score, exit: Math.max(0, Math.min(dcs.engine.min_score - 1, 10)) });
    reloadCat?.();
    if (!cfg.processing.strategies.some(p => p.strategy_id === r.id)) edit(c => { c.processing.strategies = [...c.processing.strategies, { strategy_id: r.id, version_id: null }]; return c; });
    return `${r.code} ${r.created ? 'created as a draft' : 'already exists'} and added to Strategies: backtest and approve it in step 3 before it can trade.`;
  };
  const run = async (label: string, f: () => Promise<any>, ok?: (r: any) => string) => {
    setBusy(label); setMsg({ error: '', notice: '' });
    try { const r = await f(); if (r && typeof r.version === 'number' && (r.id === desk.id || r.checks)) setVer(r.version); setMsg({ error: '', notice: ok ? ok(r) : '' }); changed(); return r; }
    catch (e) { setMsg({ error: err(e), notice: '' }); const p = (e as any)?.detail?.plan; if (p) setCheck(p); }
    finally { setBusy(''); }
  };
  /** Unsaved settings are saved first, so Validate, Test run and Start always act on what is on screen. */
  const ensureSaved = async (): Promise<Row | null> => {
    if (!dirty) return null;
    const r = await api(`trading/desks/${desk.id}`, 'PUT', { name, shared, template: desk.template, config: cfg, version: ver });
    setDirty(false); setVer(r.version); return r;
  };
  const save = () => run('save', async () => ensureSaved(), r => r?.staged ? 'Saved as staged changes. The running settings stay until you review and apply.' : 'Workspace saved.');
  const validate = () => {
    const wasDirty = dirty;
    return run('validate', async () => {
      const saved = await ensureSaved();
      const r = await api(`trading/desks/${desk.id}/validate${(saved ?? desk).staged ? '?staged=true' : ''}`, 'POST'); setCheck(r);
      return saved ? { ...r, version: saved.version } : r;
    }, r => `${wasDirty ? 'Saved. ' : ''}${r.ready ? 'Ready to start.' : `${r.checks.filter((c: Row) => c.status === 'FAIL').length} check(s) to fix before Start — see “Next step”.`}`);
  };
  /** A reason for the audit log; a cancelled prompt does nothing, a too-short one says so instead of failing silently. */
  const reason = (q: string) => {
    const r = window.prompt(q + ' (at least 5 characters)')?.trim();
    if (r !== undefined && r.length < 5) setMsg({ error: 'Nothing was done: please give a reason of at least 5 characters.', notice: '' });
    return r ?? '';
  };
  const startable = desk.state !== 'RUNNING';
  const adoptable = (check?.runs ?? []).filter((r: Row) => r.action === 'ADOPT');
  const envs = envsOf(cfg.output), env = envs[envs.length - 1];   // env: the highest chosen
  const accounts: Row[] = cat?.accounts ?? [];
  const usableAccount = (a: Row) => a.purpose !== 'MARKET_DATA' && !!envFor(envs, a.environment);
  const setEnvs = (next: string[]) => edit(c => { const list = next.slice().sort((a, b) => RANK.indexOf(a) - RANK.indexOf(b));
    c.output.environments = list; c.output.environment = list[list.length - 1];
    c.output.accounts = c.output.accounts.filter(id => { const a = accounts.find(x => x.id === id); return !a || !!envFor(list, a.environment); }); return c; });
  const approvalOff = env === 'OBSERVE' ? 'Observe orders nothing' : cfg.output.handoff !== 'APPROVE' ? 'used with “Ask me to approve”' : '';
  const s = desk.summary ?? {};
  return <section className="dk-desk" aria-label={`Workspace ${desk.name}`}>
    <header className="dk-head">
      <div><h3>{desk.name} {pill(desk.run_state ?? desk.state, STATE_CLS[desk.run_state ?? desk.state])}</h3>
        <small>{desk.shared ? 'Shared' : 'Private'} · owner {desk.owner} · {desk.state_reason ? `${plain(desk.state)} by ${desk.state_by}: ${desk.state_reason} (${ago(desk.state_at)})` : 'never started'}</small></div>
      <span className="mw-actions">
        <button disabled={!dirty || !!busy} onClick={() => void save()}>{busy === 'save' ? 'Saving…' : 'Save'}</button>
        <button disabled={!!busy} title={dirty ? 'Saves your changes, then checks them' : 'Check every stage'} onClick={() => void validate()}>{busy === 'validate' ? 'Checking…' : 'Validate'}</button>
        <button disabled={!!busy} title="A read-only research scan: no runs, no orders"
          onClick={() => void run('test', async () => { await ensureSaved(); return api(`trading/desks/${desk.id}/test`, 'POST'); }, () => 'Test run queued with the desk\'s exact versions and sources: no runs are created and nothing is ordered.')}>Test run</button>
        {desk.state === 'RUNNING' && <button disabled={!!busy} onClick={() => { const r = reason('Why pause this workspace?'); if (r.length >= 5) void run('pause', () => api(`trading/desks/${desk.id}/pause`, 'POST', { version: ver, reason: r }), () => 'Paused: its runs make no new decisions.'); }}>Pause</button>}
        {(desk.state === 'PAUSED' || (desk.state === 'RUNNING' && s.held > 0)) &&
          <button disabled={!!busy} onClick={() => {
            const r = reason('Why resume?');
            if (r.length >= 5) void run('resume', () => api(`trading/desks/${desk.id}/resume`, 'POST', { version: ver, reason: r }),
              x => `${x.result.activated.length} resumed, ${x.result.held.length} held.`).then(x => { if (x?.result.held.length) setTab('runs'); });
          }}>{desk.state === 'PAUSED' ? 'Resume' : 'Retry held runs'}</button>}
        {desk.state !== 'STOPPED' && <button disabled={!!busy} onClick={() => { setStopPolicy(desk.config.output.stop_policy); setConfirmClose(false); setPanel('stop'); }}>Stop…</button>}
        {startable && desk.state === 'STOPPED' && <button className="primary" disabled={!!busy || !!desk.staged}
          title={dirty ? 'Saves your changes, checks them, then asks you to confirm' : 'Checks every stage, then asks you to confirm'}
          onClick={() => { setPanel('start'); setAdopt([]); void validate(); }}>{env === 'OBSERVE' ? 'Start observing…' : 'Start deployments…'}</button>}
        {/* 0.79.0: every desk template can also execute by hand, on its own accounts and instruments */}
        <button disabled={!!busy} title="An order by hand on this desk's accounts and instruments; risk-checked like every order"
          onClick={() => setPanel(panel === 'execute' ? '' : 'execute')}>Execute by hand</button>
        <Drop className="dk-more" align="right" title="More actions" label={<><Icon name="more" /> More</>}>
          <button className="danger" disabled={desk.state === 'STOPPED' || !!busy} onClick={() => {
            const r = reason('Emergency stop: every run of this workspace gets a kill switch and pauses. Releasing is done in Risk. Reason?');
            if (r.length >= 5) void run('emergency', () => api(`trading/desks/${desk.id}/emergency`, 'POST', { reason: r }), x => `Emergency stop: ${x.result.kill_switches.length} kill switch(es) engaged.`);
          }}>Emergency stop</button>
          <label><input type="checkbox" checked={shared} onChange={e => { setShared(e.target.checked); setDirty(true); }} /> Shared with other operators</label>
          <label className="dk-more-name">Name <input maxLength={80} value={name} onChange={e => { setName(e.target.value); setDirty(true); }} /></label>
          <button disabled={desk.state !== 'STOPPED' || !!busy} onClick={() => {
            if (window.confirm(`Delete “${desk.name}”? Its runs stay as paused deployments in Strategies.`))
              void run('delete', () => api(`trading/desks/${desk.id}?version=${ver}`, 'DELETE')).then(removed);
          }}>Delete workspace</button>
        </Drop>
      </span>
    </header>
    <Msg error={msg.error} notice={msg.notice || (dirty ? (desk.state === 'STOPPED' ? 'Unsaved changes' : 'Unsaved changes: saving stages them for review') : '')} />
    {desk.staged && <div className="dk-staged" role="status"><b>Changes staged</b> by {desk.staged_by}. Running settings are unchanged until you apply.
      <button onClick={() => void run('review', async () => { const r = await api(`trading/desks/${desk.id}/review`); setReview(r); setPanel('review'); return r; })}>Review & apply</button>
      <button onClick={() => { if (window.confirm('Discard the staged changes?')) void run('discard', () => api(`trading/desks/${desk.id}/discard`, 'POST', { version: ver, reason: 'Discard staged changes' }), () => 'Staged changes discarded.'); }}>Discard</button></div>}
    {panel === 'review' && review && <section className="dk-panel" aria-label="Review staged changes">
      <h4>Review staged changes</h4>
      <table className="cfg-table"><thead><tr><th>Setting</th><th>Running</th><th>Staged</th></tr></thead>
        <tbody>{review.changes.map((c: Row) => <tr key={c.setting}><td>{c.setting}</td><td><code>{JSON.stringify(c.running)}</code></td><td><code>{JSON.stringify(c.staged)}</code></td></tr>)}</tbody></table>
      {review.plan && <Checks plan={review.plan} />}
      <p className="cfg-note">Applying validates again. New runs start{desk.state === 'PAUSED' ? ' when you resume' : ' now'}; runs no longer in the settings are paused and released. Applying needs a Risk approver{env === 'LIVE' ? ' other than the person who staged the change' : ''}.</p>
      <span className="mw-actions"><button onClick={() => setPanel('')}>Cancel</button>
        <button className="primary" disabled={!review.plan?.ready || !!busy} onClick={() => { const r = reason('Reason for applying these changes?'); if (r.length >= 5)
          void run('apply', () => api(`trading/desks/${desk.id}/apply`, 'POST', { version: ver, reason: r, adopt: [] }), () => 'Changes applied.').then(x => { if (x) setPanel(''); }); }}>Apply changes</button></span>
    </section>}
    <Readiness check={check} dirty={dirty} />
    <FlowStrip flow={df.flow} error={df.error} onStage={onStage} onOpen={() => setFlowWin(true)} />
    {flowWin && <FlowWindow flow={df.flow} onReload={df.reload} onStage={onStage} onClose={() => setFlowWin(false)} />}
    {/* 0.81.0: the chart first (MT5): whatever happens is seen at once; settings and results below */}
    {isOpt && <nav className="mw-tabs od-views" aria-label="Options desk view">{VIEWS.map(([v, l], i) =>
      <button key={v} type="button" aria-current={fnoView === v ? 'page' : undefined} title={`${l} (Alt+${i + 1})`} onClick={() => setView(v)}>{l}</button>)}</nav>}
    {isOpt && ckSet && <CockpitSettings opt={opt} saved={{ ...OPTIONS_DEFAULT, ...((editable.processing as any).options ?? {}) }} setOpt={setOpt} onSave={() => void save()} dirty={dirty} close={() => setCkSet(false)} />}
    {isOpt && fnoView === 'cockpit' && <Cockpit opt={opt} setOpt={setOpt} deskId={desk.id} focus={focusU} setFocus={setFnoFocus} tick={fnoTick} intel={fintel} chart={<DeskChart desk={desk} cfg={cfg} />}
      cov={fnoCov} covReload={() => { reloadCov(); setFnoTick(x => x + 1); }} session={fnoSession} broker={fnoBroker} openSettings={() => setCkSet(true)} />}
    {isOpt && fnoView !== 'full' && fnoView !== 'cockpit' && <>
      <FnoBar opt={opt} plans={fno.plans} errs={fno.errs} focus={focusU} setFocus={setFnoFocus} every={fnoEvery} setEvery={setFnoEvery} tick={fnoTick} broker={fnoBroker} session={fnoSession} />
      <FnoCoverage cov={fnoCov} rule={opt.expiry_rule} reload={() => { reloadCov(); setFnoTick(x => x + 1); }} />
    </>}
    {isOpt && fnoView === 'chain' && <div className="od-ov-wide"><MiniChain underlying={focusU} plan={fno.plans[focusU]} sel={fsel.plans[focusU]} tick={fnoTick} span={15} cov={fnoCov?.[focusU]} /></div>}
    {isOpt && fnoView === 'selector' && <div className="od-overview od-two">
      <FnoSelector opt={opt} set={setOpt} sels={fsel.plans} errs={fsel.errs} focus={focusU} setFocus={setFnoFocus} />
      <section className="od-ov-card" aria-label="Selected contract card"><FnoPick opt={opt} sels={fsel.plans} focus={focusU} setFocus={setFnoFocus} deskId={desk.id} engine={fnoEngine} tick={fnoTick} />
        <p className="cfg-note">Changes here are saved with the desk's Save.</p></section></div>}
    {isOpt && fnoView === 'orders' && <div className="od-ov-low">
      <div><h5 className="dd-sec">Options baskets (orders)</h5><FnoBaskets /></div>
      <div><h5 className="dd-sec">Positions</h5><FnoPositions sels={fsel.plans} focus={focusU} /></div></div>}
    {isOpt && fnoView === 'journal' && <FnoJournal focus={focusU} />}
    {isOpt && fnoView === 'overview' ? <>
      {/* 0.96.0: one screen — ribbon; index chart | option chain around ATM | decision card (steps 7–9, the pick, its basket); baskets and positions */}
      <div className="od-overview">
        <div className="od-ov-chart"><DeskChart desk={desk} cfg={cfg} /></div>
        <MiniChain underlying={focusU} plan={fno.plans[focusU]} sel={fsel.plans[focusU]} tick={fnoTick} cov={fnoCov?.[focusU]} />
        <section className="od-ov-card" aria-label="Decision card">
          <FnoReadout opt={opt} plans={fno.plans} sels={fsel.plans} errs={fno.errs} focus={focusU} setFocus={setFnoFocus} engine={fnoEngine} open={k => { setView('full'); setStep(k); setProcWin(true); }} />
          <h5 className="dd-sec"><span className="dd-n">→</span> Selected contract (CE/PE)</h5>
          <FnoPick opt={opt} sels={fsel.plans} focus={focusU} setFocus={setFnoFocus} deskId={desk.id} engine={fnoEngine} tick={fnoTick} />
        </section>
      </div>
      <div className="od-ov-low">
        <div><h5 className="dd-sec">Options baskets (orders)</h5><FnoBaskets /></div>
        <div><h5 className="dd-sec">Positions</h5><FnoPositions sels={fsel.plans} focus={focusU} /></div>
      </div>
    </> : (!isOpt || fnoView === 'full') && <>
    <DeskChart desk={desk} cfg={cfg} />
    {isOpt && <FnoBar opt={opt} plans={fno.plans} errs={fno.errs} focus={focusU} setFocus={setFnoFocus} every={fnoEvery} setEvery={setFnoEvery} tick={fnoTick} broker={fnoBroker} session={fnoSession} />}
    {isOpt && <FnoCoverage cov={fnoCov} rule={opt.expiry_rule} reload={() => { reloadCov(); setFnoTick(x => x + 1); }} />}
    <div className="dk-cols">
      <fieldset className="dk-col" disabled={!!busy}><legend>01 · Input</legend>
        {isOpt && <FnoInput opt={opt} set={setOpt} deskId={desk.id} tick={fnoTick} />}   {/* 0.92.1: F&O first on an Options desk */}
        <Pick max={10} title="Data sources" hint="First is primary; others cover instruments it does not carry." items={(cat?.sources ?? []).map((r: Row) => [r.id, `${r.name || r.code} · ${plain(r.environment)}`, [r.name && r.name !== r.code ? r.code : '', r.status !== 'ACTIVE' ? 'inactive' : ''].filter(Boolean).join(' · ')])}
          value={cfg.input.sources} onChange={v => edit(c => { c.input.sources = v; return c; })} ordered />
        <Pick max={200} title="Instruments" grouped items={(cat?.instruments ?? []).filter((r: Row) => r.status === 'ACTIVE' || cfg.input.instruments.includes(r.id)).map((r: Row) => [r.id, r.symbol, r.asset_class ?? '',
            // 0.86.0: the chosen sources that carry it (others named apart), so the note never lists a broker this desk does not use
            (() => { const all = (cat?.feeds?.[r.id] ?? []) as string[]; const mine = cfg.input.sources.filter(x => all.includes(x)).map(srcName), other = all.filter(x => !cfg.input.sources.includes(x)).map(srcName);
              return mine.length ? `via ${mine.join(', ')}` : other.length ? `not on your sources · on ${other.join(', ')}` : 'no source carries it'; })()] as [string, string, string, string])}
          value={cfg.input.instruments} onChange={v => edit(c => { c.input.instruments = v; return c; })} />
        {cfg.input.instruments.length > 0 && <div className="dk-field dd-pins" aria-label="Price source per instrument"><span>Price source per instrument <small>any: the first chosen source that carries it · or pin one broker</small></span>
          <div className="dd-pin-list">{cfg.input.instruments.map(iid => { const ins = (cat?.instruments ?? []).find((r: Row) => r.id === iid); const carries: string[] = cat?.feeds?.[iid] ?? [];
            const pin = cfg.input.pins?.[iid] ?? ''; const auto = cfg.input.sources.find(sid => carries.includes(sid));
            return <label key={iid} className="dd-pin"><b>{ins?.symbol ?? iid.slice(0, 8)}</b>
              <select aria-label={`${ins?.symbol ?? iid} price source`} value={pin} onChange={e => edit(c => { const p = { ...(c.input.pins ?? {}) }; if (e.target.value) p[iid] = e.target.value; else delete p[iid]; c.input.pins = p; return c; })}>
                <option value="">{auto ? `Any (now ${srcName(auto)})` : 'Any (none carries it)'}</option>
                {(cat?.sources ?? []).filter((x: Row) => (carries.includes(x.id) && cfg.input.sources.includes(x.id)) || x.id === pin).map((x: Row) => <option key={x.id} value={x.id}>Only {x.name || x.code} · {plain(x.environment)}{x.status !== 'ACTIVE' ? ' (inactive)' : ''}</option>)}
              </select>{!auto && !pin && <small className="dk-warn">none of the chosen sources carries it</small>}</label>; })}</div></div>}
        <div className="dk-field"><span>Timeframes <small>only strategies that run on these · none ticked: every strategy on its own</small></span><div className="dk-chips">
          {TIMEFRAMES.map(tf => <label key={tf} className="dk-chip"><input type="checkbox" checked={cfg.input.timeframes.includes(tf)}
            onChange={() => edit(c => { c.input.timeframes = toggle(c.input.timeframes, tf); return c; })} />{tf}</label>)}</div></div>
        <p className="cfg-note">Feeds come from Market data plans; one subscription per symbol is shared by every workspace. <button className="link" onClick={() => goto('Market data')}>Market data ↗</button></p>
      </fieldset>
      <fieldset className="dk-col dk-proc" disabled={!!busy}><legend>02 · Processing</legend>
        <div className="pp-live" role="group" aria-label="Live updates">
          <span className="seg" role="radiogroup" aria-label="Update Processing">{([['live', 'Live'], ['1', '1 s'], ['5', '5 s'], ['bar', 'Bar close'], ['paused', 'Pause']] as [LiveMode, string][]).map(([m, l]) =>
            <button key={m} type="button" role="radio" aria-checked={liveMode === m} aria-pressed={liveMode === m} title={m === 'bar' ? `Once after each ${dcs.engine.timeframe} bar closes` : m === 'paused' ? 'Hold the values on screen' : 'Pushed by the server as data arrives'}
              onClick={() => setLiveMode(m)}>{l}</button>)}</span>
          <small className={`pp-age${stale ? ' bad' : ''}`} role="status" title={df.transport === 'stream' ? 'Pushed by the server' : df.transport === 'poll' ? 'Asked again at this rate (a push stream could not open)' : 'Paused'}>
            <span className={`sb-dot ${liveMode === 'paused' ? '' : stale ? 'bad' : 'ok'}`} /> {liveMode === 'paused' ? 'paused' : df.transport === 'stream' ? 'live' : 'polling'}
            {df.received ? ` · as of ${when(new Date(df.received).toISOString()).slice(-8)} · ${age}s ago` : ' · waiting…'}{stale ? ' · late' : ''}</small></div>
        <ol className="pp-list" aria-label="Processing steps">{steps.map(([k, l], i) => <li key={k} className={`pp-card${procWin && step === k ? ' on' : ''}${flash[k] && clock - flash[k] < 1500 ? ' flash' : ''}`}>
          <button type="button" className="pp-main" data-step={k} aria-label={`${l} settings`} onClick={() => { setStep(k); setProcWin(true); }}>
            <span className="dd-n">{i + 1}</span><span className="pp-t"><span className="dd-sl">{l}</span><small title={stepNote(k)}>{stepNote(k)}</small></span>
            {trail.current[k] && <Spark values={trail.current[k]} label={`${l} trend`} />}<span className="pp-edit">Edit</span></button>
          <div className="pp-out">{stepOut(k)}</div></li>)}</ol>
        <div className="pp-actions"><button type="button" className="primary" aria-label="Decision board" title="Per instrument: every step's result, the engine's decision, odds, plan and the AI check, now" onClick={() => setBoard(true)}><Icon name="data" /> Decision board</button>
          <small>Every step's result per instrument, now. Evaluated on each bar close; risk limits always apply after.</small></div>
        {procWin && (() => { const i = steps.findIndex(x => x[0] === step); const prev = steps[i - 1], next = steps[i + 1];
          return <FloatWin title={`Processing · ${i + 1} of ${steps.length} · ${steps[i]?.[1]}`} width={1040} height={700} onClose={() => { setProcWin(false); df.reload(); }}
          footer={<>{prev && <button type="button" onClick={() => setStep(prev[0])}>← {i}. {prev[1]}</button>}
            {next && <button type="button" onClick={() => setStep(next[0])}>{i + 2}. {next[1]} →</button>}
            <span className="push" /><small>{dirty ? 'Unsaved — Save or Validate on the desk' : 'Saved'}</small><button type="button" className="primary" onClick={() => { setProcWin(false); df.reload(); }}>Done</button></>}>
          <div className="pp-win">
            <nav className="pp-tabs" aria-label="Steps">{steps.map(([k, l], j) => <button key={k} type="button" aria-current={k === step ? 'step' : undefined} onClick={() => setStep(k)}><span className="dd-n">{j + 1}</span> {l}</button>)}</nav>
            {step === 'mi' && <IntelStep part="mi" d={dcs} set={setDec} strategyCodes={chosenCodes} flow={df.flow} onRefresh={df.reload} />}
            {step === 'si' && <IntelStep part="si" d={dcs} set={setDec} strategyCodes={chosenCodes} flow={df.flow} onRefresh={df.reload} />}
            {step === 'strategies' && <>
              <StrategyPick strategies={cat?.strategies ?? []} value={cfg.processing.strategies} timeframes={cfg.input.timeframes} reload={reloadCat} env={env}
                symbols={cfg.input.instruments.map(id => (cat?.instruments ?? []).find((r: Row) => r.id === id)?.symbol).filter(Boolean)}
                onChange={v => edit(c => { const before = c.processing.strategies.map(p => (cat?.strategies ?? []).find((x: Row) => x.id === p.strategy_id)?.code);
                  c.processing.strategies = v;
                  // strategies that vote follow the chosen list (a removed strategy stops voting; a new one votes when the others do)
                  const d = decisionOf(c.processing.decision), codes = v.map(p => (cat?.strategies ?? []).find((x: Row) => x.id === p.strategy_id)?.code).filter(Boolean) as string[];
                  const all = before.length > 0 && before.every(x => d.engine.strategies.includes(x as string));
                  d.engine.strategies = all ? codes : d.engine.strategies.filter(x => codes.includes(x)); c.processing.decision = d; return c; })} />
        {cfg.processing.strategies.length > 0 && <p className="cfg-note">To enter independently on another timeframe, copy the strategy to that timeframe, collect its evidence and approve it, then select both strategies. Confirmation timeframes only validate an entry.
          {' '}<button type="button" className="link" onClick={() => goto('Strategies', 'registry')}>Open Strategy setup ↗</button></p>}
              <IntelStep part="st" d={dcs} set={setDec} strategyCodes={chosenCodes} flow={df.flow} onRefresh={df.reload} />
              <Pipeline desk={desk} ver={desk.version} changed={changed} reloadCat={reloadCat} />
            </>}
            {step === 'engine' && <EngineStep d={dcs} set={setDec} deskTfs={cfg.input.timeframes} sel={selOf(cfg)} setSel={setSel} planForcesFilter={forcesFilter(plan)} onEngineStrategy={engineStrategy} />}
            {step === 'ai' && <AiStep d={dcs} set={setDec} status={cat?.ai} />}
            {step === 'oc' && isOpt && <FnoIntel opt={opt} set={setOpt} plans={fno.plans} focus={focusU} setFocus={setFnoFocus} engine={fnoEngine} />}
            {step === 'opt' && isOpt && <FnoStructure opt={opt} set={setOpt} plans={fno.plans} focus={focusU} setFocus={setFnoFocus} />}
            {step === 'sel' && isOpt && <FnoSelector opt={opt} set={setOpt} sels={fsel.plans} errs={fsel.errs} focus={focusU} setFocus={setFnoFocus} />}
            {step === 'plan' && <PlanStep plan={plan} setPlan={setPlan} filterOn={selOf(cfg).enabled} cfg={cfg} edit={edit} sel={selOf(cfg)} setSel={setSel} />}
          </div></FloatWin>; })()}
      </fieldset>
      <fieldset className="dk-col" disabled={!!busy}><legend>03 · Output</legend>
        <h5 className="dd-sec"><span className="dd-n">1</span> Where it runs</h5>
        <div className="dk-field" role="group" aria-label="Environment"><span>Environment <small>(one or more · each account runs in the highest it can)</small></span>
          {ENVS.map(([v, l, note]) => { const off = (v === 'DEMO' || v === 'LIVE') && !cat?.controls?.[v]?.trading_enabled; const on = envs.includes(v); return <label key={v} className="dk-radio">
            <input type="checkbox" checked={on} disabled={on && envs.length === 1} title={on && envs.length === 1 ? 'At least one environment' : undefined}
              onChange={() => setEnvs(on ? envs.filter(x => x !== v) : [...envs, v])} />
            <b>{l}</b> <small>{note}{v === 'LIVE' ? liveRule(check?.approval) : ''}{off ? ` · ${v} order sending is off` : ''}</small></label>; })}</div>
        <h5 className="dd-sec"><span className="dd-n">2</span> What happens to a decision</h5>
        <RouteCards d={dcs} set={setDec} aiReady={aiReady} />
        <div className="dk-field" role="radiogroup" aria-label="What happens to a decision"><span>Then {env === 'OBSERVE' && <small>(Observe: signal only)</small>}</span>
          {HANDOFFS.map(([v, l]) => <label key={v} className="dk-radio"><input type="radio" name={`ho-${desk.id}`} disabled={env === 'OBSERVE'} checked={env === 'OBSERVE' ? v === 'SIGNAL_ONLY' : cfg.output.handoff === v}
            onChange={() => edit(c => { c.output.handoff = v; return c; })} /> {l}</label>)}</div>
        <h5 className="dd-sec"><span className="dd-n">3</span> Accounts and orders</h5>
        {/* 0.86.0: where each chosen account really runs, and why (a broker account runs on Paper until its environment is ticked) */}
        <Pick max={20} title="Accounts" hint={accountHint(envs, cfg.output.accounts.map(id => accounts.find(a => a.id === id)).filter(Boolean) as Row[], cat?.controls)}
          items={accounts.filter(a => usableAccount(a) || cfg.output.accounts.includes(a.id)).map(a => { const where = envFor(envs, a.environment);
            return [a.id, `${a.name || a.code} · ${plain(a.environment)}`, [where ? `runs on ${plain(where)}${where !== a.environment && (a.environment === 'DEMO' || a.environment === 'LIVE') ? ` (Broker ${a.environment} not ticked)` : ''}` : 'cannot run here',
              a.trading_permission === 'DISABLED' ? 'trading off' : ''].filter(Boolean).join(' · ')]; })}
          value={cfg.output.accounts} onChange={v => edit(c => { c.output.accounts = v; return c; })} />
        <div className="dk-grid">
          <label>Order type <select value={cfg.output.order_type} onChange={e => edit(c => { c.output.order_type = e.target.value; return c; })}>
            <option value="MARKET">Market</option><option value="LIMIT">Limit (marketable)</option></select></label>
          <label title={approvalOff ? `Not used now: ${approvalOff}` : undefined}>Approval window (min){approvalOff && <small> · {approvalOff}</small>} <input type="number" min={1} max={1440} disabled={!!approvalOff} value={cfg.output.approval_minutes}
            onChange={e => edit(c => { c.output.approval_minutes = Math.max(1, Math.min(1440, Number(e.target.value) || 1)); return c; })} /></label>
          <label className="dk-wide">When you press Stop <select value={cfg.output.stop_policy} onChange={e => edit(c => { c.output.stop_policy = e.target.value; return c; })}>
            {STOPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        </div>
        <p className="cfg-note">Execution algorithms, order-type overrides and account groups stay in Execution. <button className="link" onClick={() => goto('Execution')}>Execution ↗</button></p>
        {isOpt && <><h5 className="dd-sec"><span className="dd-n">4</span> Selected contract (CE/PE)</h5>
          <FnoPick opt={opt} sels={fsel.plans} focus={focusU} setFocus={setFnoFocus} deskId={desk.id} engine={fnoEngine} tick={fnoTick} />
          <h5 className="dd-sec"><span className="dd-n">5</span> Options baskets (orders)</h5>
          <FnoBaskets />
          <h5 className="dd-sec"><span className="dd-n">6</span> Positions at the broker</h5>
          <FnoPositions sels={fsel.plans} focus={focusU} />
          <h5 className="dd-sec"><span className="dd-n">7</span> F&O plan (structure)</h5>
          <FnoOutput opt={opt} plans={fno.plans} focus={focusU} setFocus={setFnoFocus} deskId={desk.id} engine={fnoEngine} /></>}
      </fieldset>
    </div></>}
    {board && <DecisionBoard deskId={desk.id} config={cfg} aiOn={dcs.ai.role !== 'OFF' || dcs.route === 'ENGINE_AND_AI'} onClose={() => { setBoard(false); df.reload(); }} />}
    {panel === 'execute' && <ExecutePanel title={`Execute by hand · ${desk.name}`} onClose={() => setPanel('')}
      accountIds={cfg.output.accounts} instrumentIds={cfg.input.instruments} preset={{ reason: `By hand from desk ${desk.name}` }} />}
    {panel === 'start' && <section className="dk-panel" aria-label="Start workspace">
      <h4>Start “{desk.name}”?</h4>
      {check ? <Checks plan={check} /> : <p role="status">Validating…</p>}
      {adoptable.length > 0 && <fieldset><legend>Existing deployments outside any workspace</legend>
        <p className="cfg-note">Tick the ones this workspace should control. Unticked ones are only watched here and are not changed.</p>
        {adoptable.map((r: Row) => <label key={r.deployment_id} className="dk-radio"><input type="checkbox" checked={adopt.includes(r.deployment_id)}
          onChange={() => setAdopt(a => toggle(a, r.deployment_id))} /> Adopt {r.strategy_code} v{r.version_number} × {r.symbol} × {r.account_code} ({plain(r.status)})
          {r.switch_mode && <b className="dk-warn"> · moves it from {plain(r.from_mode)} to {check?.mode === 'PAPER' ? 'paper' : `broker ${plain(check?.environment)}${check?.environment === 'DEMO' ? ' (real demo orders)' : ' (real money)'}`}</b>}</label>)}</fieldset>}
      {check && check.ready && adoptable.length > 0 && !adopt.length && !(check.coverage.create + check.coverage.keep) &&
        <p role="alert" className="cfg-error">Every run here already exists outside this workspace. Tick at least one to adopt, or Start has nothing to run.</p>}
      {check && <div className="dk-will"><b>What Start will do</b><ul>
        {check.coverage.create > 0 && <li>Create and activate {check.coverage.create} run(s) owned by this workspace.</li>}
        {check.coverage.keep > 0 && <li>Activate {check.coverage.keep} run(s) it already owns.</li>}
        {adopt.length > 0 && <li>Adopt and activate {adopt.length} existing deployment(s).</li>}
        {(check.coverage.watch + adoptable.length - adopt.length) > 0 && <li>Watch {check.coverage.watch + adoptable.length - adopt.length} run(s) without controlling them.</li>}
        <li>Evaluate on each bar close; {ENVS.find(e => e[0] === check.environment)?.[2]}</li>
        <li>Hand-off: {plain(check.handoff)}. Every order passes the risk check.</li>
        <li>When you press Stop: {STOPS.find(x => x[0] === desk.config.output.stop_policy)?.[1].toLowerCase()}. Stop never touches other workspaces, shared feeds or positions opened elsewhere.</li>
      </ul></div>}
      <p className="cfg-note">Starting needs the Risk approver role{env === 'LIVE' ? (check?.approval?.live_start === 'SELF'
        ? ` (${check.approval.operating} mode: you may start it yourself)` : ', and on LIVE a person other than the one who last changed the settings') : ''}.</p>
      <span className="mw-actions"><button onClick={() => setPanel('')}>Cancel</button>
        <button className="primary" disabled={!check?.ready || !!busy} onClick={() => void run('start',
          () => api(`trading/desks/${desk.id}/start`, 'POST', { version: ver, adopt, reason: 'Started from the workspace' }),
          r => `Started: ${r.result.activated.length} run(s) active${r.result.held.length ? `, ${r.result.held.length} held (${r.result.held.map((h: Row) => h.why).join('; ')})` : ''}${r.result.watched.length ? `, ${r.result.watched.length} watched` : ''}.`).then(x => { if (x) setPanel(''); })}>
          {check && !check.ready ? 'Fix the failed checks first' : env === 'OBSERVE' ? 'Start observing' : 'Start deployments'}</button></span>
    </section>}
    {panel === 'stop' && <section className="dk-panel" aria-label="Stop workspace">
      <h4>Stop “{desk.name}”</h4>
      {STOPS.map(([v, l]) => <label key={v} className="dk-radio"><input type="radio" name={`stop-${desk.id}`} checked={stopPolicy === v} onChange={() => setStopPolicy(v)} /> {l}</label>)}
      {stopPolicy === 'CLOSE_POSITIONS' && <label className="dk-radio"><input type="checkbox" checked={confirmClose} onChange={e => setConfirmClose(e.target.checked)} />
        I confirm: send closing orders for this workspace's open positions ({s.open_positions ?? 0}). Each passes the risk check.</label>}
      <p className="cfg-note">Orders with an unknown outcome are never cancelled blind; they are listed for resolution with the broker. Trailing stops and reconciliation keep running.</p>
      <span className="mw-actions"><button onClick={() => setPanel('')}>Cancel</button>
        <button className="primary" disabled={!!busy || (stopPolicy === 'CLOSE_POSITIONS' && !confirmClose)} onClick={() => { const r = reason('Why stop this workspace?'); if (r.length >= 5)
          void run('stop', () => api(`trading/desks/${desk.id}/stop`, 'POST', { version: ver, reason: r, policy: stopPolicy, confirm_close: confirmClose }),
            x => `Stopped. ${x.result.cancelled.length} order(s) cancelled, ${x.result.close_orders.length} closing order(s)${x.result.unknown.length ? `, ${x.result.unknown.length} order(s) with an unknown outcome need resolving in Execution` : ''}${x.result.cancel_failed.length + x.result.close_failed.length ? `, ${x.result.cancel_failed.length + x.result.close_failed.length} could not be done (see the log)` : ''}.`).then(x => { if (x) setPanel(''); }); }}>Stop</button></span>
    </section>}
    <IdeasBoard desk={desk} ver={desk.version} />
    <div className="dk-today"><span>Runs {s.active ?? 0} active / {s.controlled ?? 0} controlled{s.watched ? ` · ${s.watched} watched` : ''}</span>
      <span>Today: {s.signals_today ?? 0} signals · {s.orders_today ?? 0} orders</span><span>{s.open_positions ?? 0} open position(s)</span>
      {s.approvals_waiting ? <button className="link" onClick={() => goto('Execution')}>{s.approvals_waiting} approval(s) waiting ↗</button> : null}
      {s.unknown_orders ? <button className="link" onClick={() => goto('Execution')}>{s.unknown_orders} unknown order(s) ↗</button> : null}
      {test && <span>Test run: {plain(test.status)} · {test.total} pair(s){test.pinned ? ' · exact versions and sources' : ''} <button className="link" onClick={() => openScanRun(test.id)}>open this run ↗</button></span>}</div>
    <nav className="mw-tabs" aria-label="Results">{TABS.map(t => <button key={t} aria-current={tab === t ? 'page' : undefined} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>)}</nav>
    {tab !== 'flow' && <Results desk={desk} tab={tab} />}
    {tab === 'decisions' && <><h5 className="dd-sec">Engine and AI evaluations</h5><DecisionLog deskId={desk.id} /></>}
    {tab === 'flow' && (df.flow ? <div className="dk-results"><FlowTable flow={df.flow} /></div> : <p role="status">Reading every stage…</p>)}
  </section>;
}

/** The desk's chart (0.70.0): each operator's own view of the desk, saved in their preferences, never in the desk config
 *  (a chart change must not stage a change on a running desk). Starts on the desk's first source and instrument. */
function DeskChart({ desk, cfg }: { desk: Row; cfg: Cfg }) {
  const key = `corei-os-mini.desk-chart.${desk.id}`;
  const [plans] = useData<Row>('md/plans', 120_000);
  const [value, setValue] = useState<ChartSettings | null>(null);
  const [err, setErr] = useState('');
  const timer = useRef(0);
  useEffect(() => { void api('operator/prefs').then((p: Row) => setValue(p?.[key] ?? null)).catch(() => undefined); }, [key]);
  const live = (plans?.items ?? []).filter((p: Row) => p.status !== 'ARCHIVED');
  // 0.92.1: an Options desk opens on its first underlying's index (NIFTY → NSE_INDEX|Nifty 50) when no desk instrument has a plan
  const isOpt = desk.template === 'OPTIONS', ul = ((cfg.processing as any).options?.underlyings ?? ['NIFTY'])[0] as string;
  const plan = live.find((p: Row) => cfg.input.sources.includes(p.account_id) && cfg.input.instruments.includes(p.instrument_id))
    ?? (isOpt ? live.find((p: Row) => p.broker_symbol === INDEX_KEYS[ul]) : undefined);
  const tf = cfg.input.timeframes?.[0] ?? (isOpt ? 'M5' : 'H1');
  // a saved chart with no symbol, or one no plan collects (0.95.0: e.g. 'NSE_INDEX' cut from 'NSE_INDEX|Nifty 50' by the old picker), never hides the default
  const exists = (c: { account?: string | null; symbol?: string }) => !!c.symbol && (!plans || live.some((p: Row) => p.account_id === c.account && p.broker_symbol === c.symbol));
  const saved = value?.charts?.some(c => c.symbol) && value.charts.every(c => !c.symbol || exists(c)) ? value : null;
  const shown = saved ?? defaultChart(plan?.account_id ?? null, plan?.broker_symbol ?? '', tf);
  const change = (v: ChartSettings) => {
    setValue(v); setErr('');
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void api(`operator/prefs/${encodeURIComponent(key)}`, 'PUT', { value: v }).catch(e => setErr((e as Error).message)), 800);
  };
  // 0.87.0: the chart's Decision indicator replays this desk's decision recipe (the settings on screen)
  return <>{err && <p className="cfg-error">Chart settings not saved: {err}</p>}
    {isOpt && plans && !plan && !saved && <p className="cfg-note" role="status">No market-data plan collects the {ul} index ({INDEX_KEYS[ul]}), so the chart has nothing to draw.
      <button type="button" className="link" onClick={() => goto('Market data')}>Add it in Market data ↗</button></p>}
    <WorkspaceChart value={shown} onChange={change} zone={isOpt ? IST : undefined} zoneName={isOpt ? 'IST' : undefined}
    engine={decisionOf(cfg.processing.decision).engine} engineName={`${desk.name} decision engine`} /></>;
}

/** The strategy pipeline (0.72.0): each desk strategy's stage and its one next step — backtest on the desk's collected bars,
 *  then approve on the evidence (or a recorded exception) — through the desk's own endpoints, under the Strategies rules. */
function Pipeline({ desk, ver, changed, reloadCat }: { desk: Row; ver: number; changed: () => void; reloadCat?: () => void }) {
  const [tick, setTick] = useState(0);
  const [pipe] = useData<Row>(`trading/desks/${desk.id}/pipeline`, 30_000, [ver, tick]);
  const [days, setDays] = useState(''), [spread, setSpread] = useState('0'), [commission, setCommission] = useState('0');
  const [busy, setBusy] = useState(''), [msg, setMsg] = useState({ error: '', notice: '' });
  if (!pipe?.items?.length) return null;
  const step = async (it: Row, body: Row, done: string) => {
    setBusy(it.strategy_id); setMsg({ error: '', notice: '' });
    try { await api(`trading/desks/${desk.id}/promote`, 'POST', { strategy_id: it.strategy_id, ...body }); setMsg({ error: '', notice: done }); setTick(t => t + 1); changed(); reloadCat?.(); }
    catch (e) { setMsg({ error: err(e), notice: '' }); } finally { setBusy(''); }
  };
  const backtest = (it: Row) => step(it, { step: 'BACKTEST', days: days ? Number(days) : null, spread_ticks: Number(spread) || 0, commission_per_lot: commission || '0' },
    `${it.code}: backtest recorded as evidence.`);
  const approve = (it: Row) => {
    let exception: string | undefined;
    if (it.unmet.length) {
      if (!it.exception_allowed) return setMsg({ error: `The ${pipe.profile.toLowerCase()} profile allows no approval without evidence.`, notice: '' });
      exception = window.prompt('Evidence is not met. Approve by exception? Reason for the audit log (at least 5 characters)')?.trim();
      if (!exception || exception.length < 5) return;
    }
    return step(it, { step: 'APPROVE', version: it.version, exception }, `${it.code} v${it.number} approved: it can run on Paper.`);
  };
  const NEXT: Record<string, string> = { BACKTEST: 'Backtest', APPROVE: 'Approve', PAPER_RECORD: 'Run on Paper', READY: 'Ready', RETIRED: 'Retired' };
  return <section className="dk-pipe" aria-label="Strategy pipeline">
    <h4>Strategy pipeline <small>draft → backtest → approve → paper record → LIVE · evidence profile {plain(pipe.profile)}</small></h4>
    <Msg error={msg.error} notice={msg.notice} />
    <div className="dk-grid">
      <label>History (days) <input inputMode="numeric" placeholder={String(Math.max(pipe.min_history_days ?? 0, 30))} value={days} onChange={e => setDays(e.target.value.replace(/\D/g, ''))} /></label>
      <label>Spread (ticks){pipe.require_costs ? ' · required' : ''} <input inputMode="numeric" value={spread} onChange={e => setSpread(e.target.value.replace(/\D/g, ''))} /></label>
      <Dec label="Commission per lot" v={commission} set={setCommission} />
    </div>
    {!pipe.source && <p className="cfg-note dk-warn">No collected bars for this workspace's instruments on its sources: start a collection plan in <button className="link" onClick={() => goto('Market data')}>Market data ↗</button> to backtest.</p>}
    <table className="cfg-table"><thead><tr><th>Strategy</th><th>Version</th><th>Stage</th><th>Still needed</th><th>Next</th></tr></thead>
      <tbody>{pipe.items.map((it: Row) => <tr key={it.strategy_id}>
        <td><b>{it.code}</b> <small>{it.timeframe}</small></td>
        <td>v{it.number} · {plain(it.state)}</td>
        <td>{plain(it.stage)}{it.backtest ? <small> · tested {ago(it.backtest.at)}</small> : null}
          {it.readiness ? <div aria-label={`Readiness of ${it.code}`}><ReadyPill r={it.readiness} /> <small>{it.readiness.next_step}</small></div> : null}</td>
        <td>{(it.state === 'APPROVED' ? it.live_unmet : it.unmet).length
          ? <ul className="dk-unmet">{(it.state === 'APPROVED' ? it.live_unmet : it.unmet).map((u: string) => <li key={u}>{u}</li>)}</ul>
          : <small>{it.state === 'APPROVED' ? 'LIVE evidence met' : 'Evidence met'}</small>}</td>
        <td><span className="mw-actions">
          {it.state === 'DRAFT' && <button disabled={!!busy || !pipe.source} onClick={() => void backtest(it)}>{busy === it.strategy_id ? 'Working…' : it.backtest ? 'Backtest again' : 'Backtest'}</button>}
          {it.state === 'DRAFT' && <button className={it.next === 'APPROVE' ? 'primary' : ''} disabled={!!busy} onClick={() => void approve(it)}>Approve</button>}
          {it.state !== 'DRAFT' && <small>{NEXT[it.next] ?? plain(it.next)}{it.next === 'PAPER_RECORD' && pipe.environment !== 'PAPER' ? ': set Output → Paper' : ''}</small>}</span></td>
      </tr>)}</tbody></table>
    <p className="cfg-note">Approving needs a Risk approver; backtests use this version's own parameters on the workspace's collected bars. A draft runs only in Observe (signals recorded, nothing ordered).</p>
  </section>;
}

/** ⑥ Trade plan & size (0.86.0): the only place for entry, stop, target and size. applyPlan writes them to the engine's
 *  plan, the order's protective stop and target, the strategy-entry filter and Risk % sizing, so they can never differ. */
function PlanStep({ plan, setPlan, filterOn, cfg, edit, sel, setSel }: { plan: Plan; setPlan: (p: Partial<Plan>) => void; filterOn: boolean; cfg: Cfg;
  edit: (f: (c: Cfg) => Cfg) => void; sel: Sel; setSel: (p: Partial<Sel>) => void }) {
  const sz = cfg.processing.sizing;
  const needsFilter = filterOn || !!forcesFilter(plan);
  return <div className="dd-step" aria-label="Trade plan and size">
    <p className="dd-lead">One plan for every entry this desk sends: the engine’s plan, the order’s protective stop and target, the entry checks and Risk % sizing all use these values.</p>
    <section className="dd-box"><header><b>Entry</b></header>
      <div className="dk-grid dd-3">
        <label><span className="dd-l">Entry order</span><select aria-label="Entry" value={plan.entry} onChange={e => setPlan({ entry: e.target.value as Plan['entry'] })}>
          <option value="MARKET">Market, at once</option><option value="LIMIT">Limit at a pullback (valid for the day)</option></select></label>
        {plan.entry === 'LIMIT' && <Dec label="Pullback (ATR)" v={plan.pullback_atr} set={v => setPlan({ pullback_atr: v || '0.5' })} />}
        <label><span className="dd-l">Decision valid for (bars)</span><input type="number" min={1} max={500} value={cfg.processing.signal_expiry_bars}
          onChange={e => edit(c => { c.processing.signal_expiry_bars = Math.max(1, Math.min(500, Number(e.target.value) || 1)); return c; })} /></label>
      </div></section>
    <section className="dd-box"><header><b>Stop and target</b></header>
      <div className="dk-grid dd-3">
        <label><span className="dd-l">Stop</span><select aria-label="Stop" value={plan.stop} onChange={e => setPlan({ stop: e.target.value as Plan['stop'] })}>
          <option value="ATR">ATR multiple</option><option value="STRUCTURE">Beyond the recent swing, else ATR</option>
          <option value="STRATEGY_LINE">The strategy’s own line, else swing, else ATR</option><option value="NONE" disabled={needsFilter}>No stop{needsFilter ? ' (not with entry checks)' : ''}</option></select></label>
        {plan.stop !== 'NONE' && <Dec label={plan.stop === 'ATR' ? 'Stop distance (ATR)' : 'Fallback stop (ATR)'} v={plan.stop_atr} set={v => setPlan({ stop_atr: v || '1.5' })} />}
        {(plan.stop === 'STRUCTURE' || plan.stop === 'STRATEGY_LINE') && <label><span className="dd-l">Swing look-back (bars)</span><input type="number" min={2} max={200} value={plan.swing_bars}
          onChange={e => setPlan({ swing_bars: Math.max(2, Math.min(200, Number(e.target.value) || 10)) })} /></label>}
        <label><span className="dd-l">Target</span><select aria-label="Target" value={plan.target} disabled={plan.stop === 'NONE'} onChange={e => setPlan({ target: e.target.value as Plan['target'] })}>
          <option value="R">Multiple of the stop (R)</option><option value="LEVELS">Next support / resistance, else R</option><option value="NONE" disabled={needsFilter}>No target{needsFilter ? ' (not with entry checks)' : ''}</option></select></label>
        {plan.target !== 'NONE' && plan.stop !== 'NONE' && <Dec label="Target (R)" v={plan.target_r} set={v => setPlan({ target_r: v || '2' })} />}
      </div>
      {plan.stop === 'NONE' && <p className="dd-warn" role="alert">No stop loss: orders go out without a protective stop{sz.method === 'RISK_PCT' ? ', and Risk % sizing has no distance to size to' : ''}. Choose a stop unless this is deliberate.</p>}
      {forcesFilter(plan) && <small className="cfg-note">Because {forcesFilter(plan)}, each strategy entry goes through the entry checks (step 4) to get its price.</small>}
    </section>
    <section className="dd-box"><header><b>Size</b></header>
      <div className="dk-grid dd-3">
        <label><span className="dd-l">Sizing</span><select aria-label="Sizing" value={sz.method} onChange={e => edit(c => { c.processing.sizing = e.target.value === 'FIXED_QTY' ? { method: 'FIXED_QTY', quantity: '1' }
          : e.target.value === 'RISK_PCT' ? { method: 'RISK_PCT', risk_pct: '0.5', atr_multiple: planOf(c).stop_atr, quantity: null } : { method: 'FIXED_NOTIONAL', notional: '1000', quantity: null }; return c; })}>
          <option value="FIXED_QTY">Fixed quantity</option><option value="RISK_PCT">Risk % of equity (to the stop)</option><option value="FIXED_NOTIONAL">Fixed value</option></select></label>
        {sz.method === 'FIXED_QTY' && <Dec label="Quantity (lots)" v={sz.quantity} set={v => edit(c => { c.processing.sizing.quantity = v; return c; })} />}
        {sz.method === 'RISK_PCT' && <Dec label="Risk % per trade" v={sz.risk_pct} set={v => edit(c => { c.processing.sizing.risk_pct = v; return c; })} />}
        {sz.method === 'FIXED_NOTIONAL' && <Dec label="Value per order" v={sz.notional} set={v => edit(c => { c.processing.sizing.notional = v; return c; })} />}
        <label className="dk-radio dd-check"><input type="checkbox" checked={sel.size_by_confidence} disabled={!needsFilter} onChange={e => setSel({ size_by_confidence: e.target.checked })} />
          <span>Scale by confidence (25–100%){needsFilter ? '' : ' · needs entry checks on (step 4)'}</span></label>
      </div>
      {sz.method === 'RISK_PCT' && <small className="cfg-note">Risk % sizes each order to the stop above ({plan.stop === 'NONE' ? 'none set: choose a stop' : `${plan.stop_atr} ATR or the structure stop`}).</small>}
    </section>
    <p className="cfg-note">Exits and reductions are never held. Risk limits from Risk apply after this and can never be loosened here. <button className="link" onClick={() => goto('Risk')}>Risk ↗</button></p>
  </div>;
}

/** Trade ideas (0.73.0): per instrument, trend strength on each timeframe and what that combination was followed by;
 *  per strategy its position, strength, entry / stop / target, reward-to-risk, measured hit rate and the policy verdict. */
function IdeasBoard({ desk, ver }: { desk: Row; ver: number }) {
  const [open, setOpen] = useState(false);
  const [board, error] = useData<Row>(open ? `trading/desks/${desk.id}/ideas` : null, 60_000, [ver, open]);
  const st = (x?: string | null) => x === 'UP' ? 'ok' : x === 'DOWN' ? 'bad' : 'off';
  return <details className="dk-pipe dk-ideas" aria-label="Trade ideas" open={open} onToggle={e => setOpen((e.target as HTMLDetailsElement).open)}>
    <summary><b>Trade ideas</b> <small>trend on every timeframe · each strategy's plan and odds · read-only</small></summary>
    {open && !board && !error && <p role="status">Measuring…</p>}
    {error && <p role="alert" className="cfg-error">{String(error)}</p>}
    {(board?.instruments ?? []).map((ins: Row) => <section key={ins.instrument_id} className="dk-idea">
      <h4>{ins.symbol}{ins.note ? <small className="dk-warn"> · {ins.note}</small> : null}</h4>
      {ins.mtf && <p className="dk-mtf">{(ins.mtf.now ?? []).map((t: Row) => <span key={t.timeframe} className={`dk-check ${st(t.state)}`}>{t.timeframe} {t.strength > 0 ? '+' : ''}{t.strength} {t.state}</span>)}
        {ins.mtf.combo ? <small> · {ins.mtf.combo}: up {ins.mtf.p_up ?? '—'}% / down {ins.mtf.p_down ?? '—'}% over {ins.mtf.horizon} bars ({ins.mtf.samples} times)</small>
          : <small className="dk-warn"> {ins.mtf.note ?? 'not enough history'}</small>}</p>}
      <table className="cfg-table"><thead><tr><th>Strategy</th><th>Position</th><th>Strength</th><th>Entry</th><th>Stop</th><th>Target</th><th>R:R</th><th>Hit rate</th><th>Exp. R</th><th>TF odds</th><th>Verdict</th></tr></thead>
        <tbody>{ins.strategies.map((r: Row) => { const i = r.idea; return <tr key={r.strategy_id}>
          <td><b>{r.code}</b> <small>v{r.version} · {r.timeframe}</small></td>
          <td>{r.position ?? '—'}{r.since_bars != null ? <small> · {r.since_bars} bars</small> : null}{r.note ? <small> {r.note}</small> : null}</td>
          <td>{r.strength ?? '—'}</td>
          <td>{i ? <>{i.entry} <small>{i.entry_type === 'PULLBACK' ? 'limit' : 'market'}</small></> : '—'}</td>
          <td>{i ? <>{i.stop} <small>{plain(i.stop_source)}</small></> : '—'}</td>
          <td>{i?.target ?? '—'}</td><td>{i?.rr ?? '—'}</td>
          <td title={i?.score_model ? `Replayed with ${i.score_model}${i.unfilled ? `; ${i.unfilled} pullback(s) never filled` : ''}` : undefined}>
            {i ? `${i.probability ?? '—'}% · ${i.samples} (${i.basis === 'regime' ? plain(i.regime) : 'all'})` : '—'}
            {i?.unfilled ? <small> · {i.unfilled} unfilled</small> : null}</td>
          <td>{i?.expected_r ?? '—'}</td><td>{i?.mtf_probability != null ? `${i.mtf_probability}%` : '—'}</td>
          <td>{!i ? <small>no open idea</small> : !board?.selection?.enabled ? <small>policy off</small> : r.held?.length
            ? <ul className="dk-unmet">{r.held.map((h: string) => <li key={h}>{h}</li>)}</ul> : <span className="dk-check pass">passes</span>}</td>
        </tr>; })}</tbody></table>
    </section>)}
    {board && !(board.instruments ?? []).length && <p className="cfg-note">No runs to analyse yet: choose sources, instruments and strategies.</p>}
  </details>;
}

/** 0.86.0: one true sentence about where orders go, from the ticked environments, the chosen accounts and the platform switches. */
function accountHint(envs: string[], chosen: Row[], controls?: Row): string {
  const broker = chosen.filter(a => a.environment === 'DEMO' || a.environment === 'LIVE');
  const sent = broker.filter(a => envs.includes(a.environment));
  const parked = broker.filter(a => !envs.includes(a.environment));
  const parts = [sent.length ? `Real orders go to ${sent.map(a => a.code).join(', ')}${sent.some(a => !controls?.[a.environment]?.trading_enabled) ? ' once that order sending is on' : ''}.`
    : envs.includes('PAPER') ? 'Orders are simulated on Paper; nothing is sent to a broker.' : 'Nothing is ordered (Observe).'];
  if (parked.length) parts.push(`${parked.map(a => a.code).join(', ')} run${parked.length === 1 ? 's' : ''} on Paper until Broker ${[...new Set(parked.map(a => a.environment))].join(' / ')} is ticked above — the “Orders ON” switch at the top is platform-wide.`);
  return parts.join(' ');
}

function Readiness({ check, dirty }: { check: Row | null; dirty: boolean }) {
  const [all, setAll] = useState(false);
  if (!check) return <p className="dk-ready">Readiness: checking…</p>;
  const c = check.coverage;
  const next = check.checks.find((x: Row) => x.status === 'FAIL');
  // 0.80.0: one line per item, the long text on hover (title); passed checks fold into a count unless opened.
  const clip = (t: string, n = 160) => t.length > n ? `${t.slice(0, n - 1)}…` : t;
  const nextText = next ? [next.detail, next.fix].filter(Boolean).join(' ') : '';
  const passed = check.checks.filter((x: Row) => x.status === 'PASS').length;
  return <div className="dk-ready" aria-label="Readiness">
    <p className={`dk-next ${next ? 'fail' : 'pass'}`} role="status" title={next ? `${next.title} — ${nextText}` : undefined}><b>Next step:</b>{' '}
      {next ? <>{next.title}{nextText ? ` — ${clip(nextText)}` : ''} {next.view ? <button className="primary" onClick={() => goto(next.view)}>Fix it in {next.view} →</button>
        : <small className="cfg-note">(change it in the {next.stage} column of this desk, then Validate)</small>}</>
        : dirty ? 'Settings look ready. Press Start (your changes are saved first).' : check.ready ? 'Ready. Press Start to confirm and run.' : 'Validate to check again.'}</p>
    {check.checks.filter((x: Row) => all || x.status !== 'PASS').map((x: Row, i: number) => <span key={i} className={`dk-check ${x.status.toLowerCase()}`} title={[x.title, x.detail, x.fix].filter(Boolean).join(' — ')}>
      {MARK[x.status]} {x.stage} · {x.title}</span>)}
    {passed > 0 && <button type="button" className="link dk-check pass" aria-expanded={all} onClick={() => setAll(v => !v)}>{all ? 'Hide passed' : `✓ ${passed} passed`}</button>}
    <span className="dk-cover">{c.instruments[0]}/{c.instruments[1]} instruments × {c.strategies[0]}/{c.strategies[1]} strategies × {c.accounts[0]}/{c.accounts[1]} accounts
      {c.timeframes.length ? ` · ${c.timeframes.join(', ')}` : ''} → {c.create + c.keep + c.adopt} run(s){c.watch ? `, ${c.watch} watched` : ''}{c.skip ? `, ${c.skip} skipped` : ''}</span>
  </div>;
}

function Checks({ plan }: { plan: Row }) {
  return <ul className="dk-checks">{plan.checks.map((x: Row, i: number) => <li key={i} className={x.status.toLowerCase()}>
    <b>{MARK[x.status]} {x.stage} · {x.title}</b>{x.detail && <div>{x.detail}</div>}
    {x.fix && <div className="cfg-note">Fix: {x.fix} {x.view && <button className="link" onClick={() => goto(x.view)}>{x.view} ↗</button>}</div>}</li>)}</ul>;
}

function Pick({ title, hint, items, value, onChange, ordered, max, grouped }: {
  title: string; hint?: string; items: ([string, string, string] | [string, string, string, string])[]; value: string[]; onChange: (v: string[]) => void; search?: boolean; ordered?: boolean; max?: number; grouped?: boolean;
}) {
  // 0.81.0: chosen items as chips; the full list in a dropdown (few) or a floating window with search and groups (many).
  const list = useMemo(() => items.map(([id, label, note, extra]) => ({ id, label, note: grouped ? extra || undefined : note || undefined, group: grouped ? note || 'Other' : undefined })), [items, grouped]);
  return <MultiSelect title={title} hint={hint} items={list} value={value} onChange={onChange} max={max} ordered={ordered} />;
}

const CONFIRM_TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];

/** ③ Strategies (0.86.0): one place to choose — the list opens in place (no second window), filtered to the strategies that
 *  apply to this desk's instruments; a new strategy from a formula is the one other action. Confirmation only on higher
 *  timeframes (a lower one adds nothing to the strategy's own bar). */
function StrategyPick({ strategies, value, timeframes, onChange, reload, env, symbols }: {
  strategies: Row[]; value: Cfg['processing']['strategies']; timeframes: string[]; onChange: (v: Cfg['processing']['strategies']) => void; reload?: () => void; env: string; symbols: string[];
}) {
  const shadow = env === 'OBSERVE';   // 0.72.0: Observe runs a draft as a shadow — decisions recorded, never ordered
  const [choosing, setChoosing] = useState(!value.length), [mine, setMine] = useState(true);
  // 0.71.2: any READY formula of the strategy library becomes a desk strategy (server: reused if LIB_<FORMULA>_<TF> exists, else
  // created with a draft SIGNAL_BLEND version); it runs once a Risk approver approves the version, as every strategy.
  const [lib] = useData<Row>('trading/signal-library/catalogue', 0);
  const [kind, setKind] = useState(''), [ltf, setLtf] = useState(timeframes[0] ?? 'H1'), [lerr, setLerr] = useState(''), [lbusy, setLbusy] = useState(false);
  const usable: Row[] = (lib?.items ?? []).filter((x: Row) => x.role === 'SIGNAL' && x.status === 'READY');
  const addLib = async () => {
    const x = usable.find(k => k.kind === kind); if (!x) return;
    setLerr(''); setLbusy(true);
    try {
      const st: Row = await api('trading/desks/library-strategy', 'POST', { kind: x.kind, timeframe: ltf });   // the desk's own endpoint
      if (!value.some(v => v.strategy_id === st!.id)) onChange([...value, { strategy_id: st!.id, version_id: null }]);
      setKind(''); reload?.();
    } catch (e) { setLerr((e as Error).message); } finally { setLbusy(false); }
  };
  const fits = (st: Row) => !st.applies_to?.length || !symbols.length || symbols.some(x => st.applies_to.includes(x));
  const pool = strategies.filter(st => (st.status === 'ACTIVE' && (!mine || fits(st))) || value.some(v => v.strategy_id === st.id));
  const shown = value.map(v => strategies.find(st => st.id === v.strategy_id)).filter(Boolean) as Row[];
  const drafts = shown.filter(st => !st.approved_version).length;
  return <div className="dd-step" aria-label="Strategies">
    <p className="dd-lead">The strategies this desk runs. Each runs its approved version on its own timeframe; a draft runs only in Observe until approved below.</p>
    <section className="dd-box"><header><b>Chosen</b><small className={value.length >= 100 ? 'dk-warn' : undefined}>{value.length} of at most 100 · {drafts ? `${drafts} still draft${shadow ? ' (shadow in Observe)' : ' — approve below'}` : 'all approved'}</small>
      <span className="push" /><button type="button" className="ms-open" aria-expanded={choosing} aria-label="Choose strategies" onClick={() => setChoosing(v => !v)}><Icon name={choosing ? 'close' : 'plus'} size={12} /> {choosing ? 'Close the list' : 'Add or remove…'}</button></header>
      {choosing && <div className="dd-inlist">
        <label className="dk-radio"><input type="checkbox" checked={mine} onChange={e => setMine(e.target.checked)} /> Only strategies for {symbols.length ? symbols.join(', ') : 'this desk’s instruments'} <small>· {pool.length} of {strategies.filter(st => st.status === 'ACTIVE').length}</small></label>
        <ChooseList title="Strategies" max={100} value={value.map(v => v.strategy_id)}
          items={pool.map(st => ({ id: st.id, label: st.code, note: `${st.name}${st.approved_version ? ` · v${st.approved_version} · ${st.timeframe ?? 'H1'}` : ' · draft'}${st.applies_to?.length ? ` · for ${st.applies_to.join(', ')}` : ''}`,
            group: st.approved_version ? 'Approved' : 'Draft (runs only in Observe)' }))}
          onChange={ids => onChange(ids.map(id => value.find(v => v.strategy_id === id) ?? { strategy_id: id, version_id: null }))} />
        <details className="dk-lib"><summary>Create a new strategy from a formula ({usable.length})</summary>
          <span className="dk-lib-row"><select aria-label="Library strategy" value={kind} onChange={e => setKind(e.target.value)}><option value="">Choose a formula…</option>
            {[...new Set(usable.map(x => x.family))].map(f => <optgroup key={f} label={f}>{usable.filter(x => x.family === f).map(x =>
              <option key={x.kind} value={x.kind}>{x.no}. {x.label}</option>)}</optgroup>)}</select>
          <select aria-label="Library strategy timeframe" value={ltf} onChange={e => setLtf(e.target.value)}>{CONFIRM_TFS.map(t => <option key={t}>{t}</option>)}</select>
          <button type="button" disabled={!kind || lbusy} onClick={() => void addLib()}>{lbusy ? 'Creating…' : 'Create and add'}</button></span>
          <small className="cfg-note">It is created as a draft: backtest and approve it below before it trades.</small>
          {lerr && <small className="dk-warn">{lerr}</small>}</details>
      </div>}
      <div className="dk-list">{shown.map(st => { const pick = value.find(v => v.strategy_id === st.id)!;
        const chosen = pick.version_id ? (st.versions ?? []).find((v: Row) => v.id === pick.version_id) : null;
        const tf: string = chosen?.timeframe ?? st.timeframe ?? 'H1'; const out = !!timeframes.length && !timeframes.includes(tf);
        const higher = CONFIRM_TFS.slice(CONFIRM_TFS.indexOf(tf) + 1);
        return <div key={st.id} className="dk-strat">
          <div className="dk-strat-h"><b>{st.code}</b> <small>{st.name}</small><span className="push" />
            <select aria-label={`${st.code} version`} value={pick.version_id ?? ''} onChange={e => onChange(value.map(v => v.strategy_id === st.id ? { ...v, version_id: e.target.value || null } : v))}>
              <option value="">{shadow ? 'Latest approved, else latest draft' : 'Latest approved'}</option>{(st.versions ?? []).map((v: Row) => <option key={v.id} value={v.id} disabled={v.state !== 'APPROVED' && !(shadow && v.state === 'DRAFT')}>v{v.number} · {plain(v.state)} · {v.timeframe ?? 'H1'}</option>)}</select>
            <button type="button" className="icon-btn" aria-label={`Remove ${st.code}`} title="Remove" onClick={() => onChange(value.filter(v => v.strategy_id !== st.id))}><Icon name="close" size={12} /></button></div>
          {!st.approved_version && <small className="dk-warn">Draft: {shadow ? 'runs as a shadow (no orders) until approved' : 'runs only in Observe until a version is approved'}</small>}
          {out && <small className="dk-warn">Runs on {tf}, which is not one of the desk’s timeframes ({timeframes.join(', ')}): add {tf} under Input or it is left out.</small>}
          <span className="dk-confirm" role="group" aria-label={`${st.code} confirm on`}><small>Runs on <b>{tf}</b> · {higher.length ? 'enter only when these agree:' : 'no higher timeframe to confirm on'}</small>
            {higher.map(t => { const on = (pick.confirm ?? []).includes(t); return <label key={t} className="dk-chip" title={`Enter only when the ${t} trend agrees`}>
              <input type="checkbox" checked={on} disabled={!on && (pick.confirm ?? []).length >= 4}
                onChange={() => onChange(value.map(v => v.strategy_id === st.id ? { ...v, confirm: toggle(v.confirm ?? [], t) } : v))} />{t}</label>; })}</span></div>; })}
        {!shown.length && <small className="ms-none">None chosen. {strategies.length ? 'Use “Add or remove…”.' : <button className="link" onClick={() => goto('Strategies')}>Strategies ↗</button>}</small>}</div>
    </section>
  </div>;
}

function Dec({ label, v, set }: { label: string; v?: string | null; set: (v: string) => void }) {
  const bad = !!v && !/^\d+(\.\d{1,12})?$/.test(v);   // exact decimals as text: never a float
  return <label title={label}><span className="dd-l">{label}</span><input inputMode="decimal" value={v ?? ''} aria-invalid={bad} onChange={e => set(e.target.value.trim())} />{bad && <small className="dk-warn">a plain number, e.g. 0.5</small>}</label>;
}

const COLS: Record<string, [string, (r: Row) => any][]> = {
  runs: [['Run', r => `${r.strategy_code} v${r.version_number}`], ['Instrument', r => r.symbol], ['TF', r => r.timeframe ?? 'H1'], ['Account', r => `${r.account_code} · ${plain(r.environment)}`],
    ['Role', r => pill(r.role, r.role === 'WATCH' ? 'off' : 'ok')], ['Status', r => statePill(r.status)], ['Hand-off', r => plain(r.handoff)],
    ['Last bar', r => r.last_bar_time ? when(r.last_bar_time) : '—'], ['Last result', r => r.activation_hold && r.status !== 'ACTIVE'
      ? <span className="dk-warn">{r.activation_hold.why} {r.activation_hold.fix}</span>
      : r.last_error ? <span className="dk-warn">{r.last_error}</span> : plain(r.last_evaluation?.outcome) || '—']],
  signals: [['At', r => when(r.at)], ['Instrument', r => r.symbol], ['TF', r => r.timeframe], ['Strategy', r => r.strategy_code], ['Side', r => r.side], ['Strength', r => r.strength],
    ['State', r => statePill(r.state)], ['Why', r => (r.explanation ?? []).concat(r.reasons ?? []).join('; ') || '—'], ['Account', r => r.account_code]],
  decisions: [['At', r => when(r.at)], ['Instrument', r => r.symbol], ['Strategy', r => r.strategy_code], ['Outcome', r => statePill(r.outcome)], ['Hand-off', r => plain(r.handoff)],
    ['Side · qty', r => `${r.side ?? '—'} ${r.quantity ?? ''}`], ['Why', r => (r.reasons ?? []).join('; ') || r.sizing_note || '—'], ['Account', r => r.account_code]],
  orders: [['At', r => when(r.at)], ['Instrument', r => r.symbol], ['Strategy', r => r.strategy_code ?? '—'], ['Side', r => r.side], ['Qty · filled', r => `${r.quantity} · ${r.filled_qty}`],
    ['State', r => statePill(r.state)], ['Mode', r => plain(r.mode)], ['Risk', r => (r.risk_reasons ?? []).join('; ') || 'passed'], ['Account', r => r.account_code]],
  positions: [['Instrument', r => r.symbol], ['Strategy', r => r.strategy_code], ['Mode', r => plain(r.mode)], ['Qty', r => r.quantity], ['Avg price', r => r.avg_price],
    ['Realised', r => `${r.realised_pnl ?? '0'} ${r.currency ?? ''}`], ['Stop · target', r => `${r.stop_loss ?? '—'} · ${r.take_profit ?? '—'}`], ['Account', r => r.account_code]],
  log: [['At', r => when(r.occurred_at)], ['Who', r => r.actor], ['Action', r => plain(r.action)], ['On', r => r.entity], ['Reason', r => r.reason || '—']],
};

function DecisionLog({ deskId }: { deskId: string }) {
  const [data, error] = useData<Row>(`trading/desks/${deskId}/decisions`, 15_000);
  const rows: Row[] = data?.items ?? [];
  return <div className="dk-results"><Msg error={error} />
    <table className="cfg-table"><thead><tr><th>At</th><th>Instrument</th><th>Side</th><th>Route · AI</th><th>Engine</th><th>AI</th><th>Outcome</th><th>Why</th></tr></thead>
      <tbody>{rows.map(x => <tr key={x.id}><td>{when(x.created_at)}</td><td>{x.symbol}</td><td>{x.side ?? '—'}</td><td>{plain(x.route)} · {plain(x.ai_role)}</td>
        <td>{x.engine ? `${x.engine.decision} ${x.engine.score ?? ''}` : '—'}</td><td>{x.ai ? (x.ai.error ? 'no answer' : `${x.ai.decision} ${x.ai.confidence}%`) : '—'}</td>
        <td>{statePill(x.outcome)}</td><td>{(x.reasons ?? []).join('; ') || '—'}</td></tr>)}</tbody></table>
    {!data ? <p role="status">Loading…</p> : !rows.length && <p className="cfg-note">No decisions recorded yet: they appear when the engine or AI analyst is on a run, or when you ask the AI on the board.</p>}
  </div>;
}

function Results({ desk, tab }: { desk: Row; tab: string }) {
  const [data, error] = useData<{ items: Row[] }>(`trading/desks/${desk.id}/results/${tab}`, 10_000, [desk.version]);
  const rows = data?.items ?? [];
  return <div className="dk-results"><Msg error={error} />
    <table className="cfg-table"><thead><tr>{COLS[tab].map(([h]) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={r.id ?? r.deployment_id ?? i}>{COLS[tab].map(([h, f]) => <td key={h}>{f(r)}</td>)}</tr>)}</tbody></table>
    {!data ? <p role="status">Loading…</p> : !rows.length && <p className="cfg-note">{tab === 'runs' ? 'No runs yet: Start creates them.' : `No ${tab} yet for this workspace's runs.`}</p>}
  </div>;
}
