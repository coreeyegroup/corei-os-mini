/* One way to go anywhere: goto(view, section) opens a screen at a section, from the
 * rail, the search (Ctrl+K), Home's attention list, status-bar chips or any link.
 * Screens read their section with useSection(); the requested section survives the
 * screen mounting after the request. */
import { useEffect, useMemo, useRef, useState } from 'react';
import type { View } from './layout';
import { launchContext, readRecordField, recordRouteEvent, usePublishRoute, useRecordField, writeRecordContext } from './workspaceLinks';

const pending: Partial<Record<View, string>> = {};
const pendingAt: Partial<Record<View, number>> = {};
/* The section each screen is showing now (for the side bar's highlight). */
export const current: Partial<Record<View, string>> = {};

/* Each stage screen's sections, published for the side bar (which replaces the section bar when it is open). */
export type StageSection = { id: string; label: string; group: string };
export const stageSections: Partial<Record<View, StageSection[]>> = {};
export function publishSections(view: View, list: StageSection[]) {
  stageSections[view] = list;
  window.dispatchEvent(new CustomEvent('corei-stage-sections', { detail: { view } }));
}

/** 1.32.0: the Strategies screens that duplicated the Studio were removed; their addresses open the Studio stage (and sub-tab)
 * that now holds them, so old links and bookmarks still land in the right place. */
export const STUDIO_REDIRECTS: Record<string, [string, string]> = {
  workflow: ['flow-build', ''], 'si-case': ['flow-live', 'case'], 'si-options': ['flow-live', 'options'],
  'si-robustness': ['flow-prove', 'robustness'], 'si-regime': ['flow-prove', 'regime'], 'si-capacity': ['flow-prove', 'capacity'], 'si-log': ['flow-prove', 'log'],
  'si-live': ['flow-watch', 'health'], 'si-why': ['flow-watch', 'why'], 'si-challengers': ['flow-watch', 'challenger'],
};

/** Open the Studio on a version (or on a strategy's latest version, by code) at a stage and optional sub-tab. */
export function openStudio(version?: string, stage = 'flow-build', strategyCode?: string, tab?: string) {
  if (version !== undefined || strategyCode !== undefined) {
    setUrlParam('studio_version', version || null);
    setUrlParam('studio_strategy', version ? null : strategyCode || null);
  }
  setUrlParam('studio_tab', tab || null);
  window.dispatchEvent(new CustomEvent('corei-studio-open', { detail: { version: version ?? '', strategy: strategyCode ?? '', tab: tab ?? '' } }));
  goto('Strategy Studio', stage);
}

export function goto(view: View, section?: string) {
  if (view === 'Strategies' && section && STUDIO_REDIRECTS[section]) {
    const [stage, tab] = STUDIO_REDIRECTS[section];
    return openStudio(undefined, stage, undefined, tab);
  }
  if (section) { pending[view] = section; pendingAt[view] = Date.now(); }
  window.dispatchEvent(new CustomEvent('corei-goto', { detail: { view, section } }));
}

export function openStrategyVersion(target: 'review' | 'backtest' | 'deploy' | 'research', strategy: string, version: string, instrument?: string, run?: string) {
  const view = 'Strategies';
  const section = target === 'review' ? 'registry' : target === 'deploy' ? 'deployments' : target;
  writeRecordContext(view, section, { strategy, strategy_version: version, instrument, run });
  goto(view, section);
}

type AccountDestination = 'positions' | 'broker' | 'breaks' | 'cash';
const accountView = (destination: AccountDestination): View => destination === 'breaks' || destination === 'cash' ? 'Post-trade' : 'Portfolio';

export function openAccountView(destination: AccountDestination, accountId: string) {
  const view = accountView(destination);
  writeRecordContext(view, destination, { account: accountId });
  goto(view, destination);
}

export function useAccountView(destination: AccountDestination) {
  const view = accountView(destination);
  const linked = useRecordField(view, destination, 'account');
  const change = (account: string) => openAccountView(destination, account);
  return [linked, change] as const;
}

type DeploymentDestination = 'runtime' | 'signals' | 'intents' | 'queue';
type DeploymentFocus = { id: string; label: string; intentId?: string };
const deploymentView = (destination: DeploymentDestination): View => destination === 'queue' ? 'Execution' : 'Strategies';

export function openDeployment(destination: DeploymentDestination, focus: DeploymentFocus) {
  const view = deploymentView(destination);
  writeRecordContext(view, destination, { deployment: focus.id, intent: focus.intentId });
  goto(view, destination);
}

export function useDeploymentFocus(destination: DeploymentDestination, enabled = true) {
  const view = deploymentView(destination);
  const id = useRecordField(view, destination, 'deployment');
  const intentId = useRecordField(view, destination, 'intent');
  const clear = () => writeRecordContext(view, destination, {});
  return [enabled && id ? { id, intentId: intentId || undefined } : undefined, clear] as const;
}

export function openOrderRisk(id: string) {
  writeRecordContext('Risk', 'decisions', { order: id });
  goto('Risk', 'decisions');
}

export function useRiskOrder() {
  return useRecordField('Risk', 'decisions', 'order');
}

export function clearRiskOrder() {
  writeRecordContext('Risk', 'decisions', {});
}

type OrderSection = 'orders' | 'today' | 'waiting' | 'unknown';

export function openOrder(id: string, section: OrderSection = 'orders') {
  writeRecordContext('Execution', section, { order: id });
  goto('Execution', section);
}

export function useOrderFocus(section: OrderSection) {
  return useRecordField('Execution', section, 'order');
}

export function clearOrderFocus(section: OrderSection) {
  writeRecordContext('Execution', section, {});
}

export type TicketOrigin = { kind: 'EI_EVALUATION'; evaluation_id: string } |
  { kind: 'RESEARCH_SCAN'; run_id: string; instrument: string; strategy: string; result_fingerprint: string };
export type TicketScope = {
  account_id: string; instrument_id: string; mode: 'PAPER' | 'BROKER';
  side?: 'BUY' | 'SELL'; quantity?: string; order_type?: 'MARKET' | 'LIMIT' | 'STOP';
  limit_price?: string; stop_price?: string; stop_loss?: string; take_profit?: string;
  time_in_force?: 'GTC' | 'DAY' | 'IOC'; reason?: string; ticket_key?: string; origin?: TicketOrigin;
};
// 1.26.0 (CR-36): the ticket draft (with its idempotency key) is also kept in this tab's session storage, so a refresh
// keeps the draft; re-sending after a refresh reuses the same key and is refused as a duplicate, never sent twice.
const TICKET_DRAFT = 'corei-os-mini.ticket-draft.v1';
let ticketHandoff: TicketScope | null = (() => { try { return JSON.parse(sessionStorage.getItem(TICKET_DRAFT) || 'null'); } catch { return null; } })();
export function saveTicketDraft(d: TicketScope | null) {
  ticketHandoff = d;
  try { if (d) sessionStorage.setItem(TICKET_DRAFT, JSON.stringify(d)); else sessionStorage.removeItem(TICKET_DRAFT); } catch { /* storage unavailable */ }
}

function notifyTicket() {
  ticketHandoff = null;
  window.dispatchEvent(new Event('corei-ticket-scope'));
}

export function watchTicketScope(change: () => void) {
  window.addEventListener('corei-ticket-scope', change);
  window.addEventListener('popstate', notifyTicket);
  window.addEventListener(recordRouteEvent, notifyTicket);
  return () => {
    window.removeEventListener('corei-ticket-scope', change);
    window.removeEventListener('popstate', notifyTicket);
    window.removeEventListener(recordRouteEvent, notifyTicket);
  };
}

export function openScopedTicket(scope: TicketScope) {
  writeRecordContext('Execution', 'ticket', { account: scope.account_id, instrument: scope.instrument_id, mode: scope.mode });
  saveTicketDraft(scope);
  goto('Execution', 'ticket');
  window.dispatchEvent(new Event('corei-ticket-scope'));
}

export function takeTicketScope(): TicketScope | null {
  const account_id = readRecordField('Execution', 'ticket', 'account');
  const instrument_id = readRecordField('Execution', 'ticket', 'instrument');
  const mode = readRecordField('Execution', 'ticket', 'mode');
  const draft = ticketHandoff;
  if (!account_id || !instrument_id || (mode !== 'PAPER' && mode !== 'BROKER')) return null;
  if (draft?.account_id === account_id && draft.instrument_id === instrument_id && draft.mode === mode) return draft;
  return { account_id, instrument_id, mode };
}

export type StrategyRule = { code: string; version: number; name: string };
let pendingStrategyRule: StrategyRule | null = null;

export function setupStrategyFromRule(rule: StrategyRule) {
  pendingStrategyRule = rule;
  goto('Strategies', 'registry');
  window.dispatchEvent(new Event('corei-strategy-rule'));
}

export function takeStrategyRule(): StrategyRule | null {
  const rule = pendingStrategyRule;
  pendingStrategyRule = null;
  return rule;
}

export type ScanEvidence = {
  instrument_symbol: string; strategy_code: string; strategy_version_id?: string;
  account_id: string; broker_symbol: string; timeframe: string;
  account_code?: string; bar_time?: string;
};
type EvidenceTarget = 'chart' | 'backtest';
const evidenceRoute = (target: EvidenceTarget): [View, string] => target === 'chart'
  ? ['Intelligence', 'instrument'] : ['Strategies', 'backtest'];

export function openScanEvidence(target: EvidenceTarget, evidence: ScanEvidence) {
  const [view, section] = evidenceRoute(target);
  writeRecordContext(view, section, {
    account: evidence.account_id,
    instrument: evidence.instrument_symbol,
    broker_symbol: evidence.broker_symbol,
    strategy: evidence.strategy_code,
    strategy_version: evidence.strategy_version_id,
    timeframe: evidence.timeframe,
    bar_at: evidence.bar_time,
  });
  goto(view, section);
}

export function useScanEvidence(target: EvidenceTarget): ScanEvidence | null {
  const [view, section] = evidenceRoute(target);
  const account_id = useRecordField(view, section, 'account');
  const broker_symbol = useRecordField(view, section, 'broker_symbol');
  const timeframe = useRecordField(view, section, 'timeframe');
  const instrument_symbol = useRecordField(view, section, 'instrument');
  const strategy_code = useRecordField(view, section, 'strategy');
  const strategyVersion = useRecordField(view, section, 'strategy_version');
  const barTime = useRecordField(view, section, 'bar_at');
  return useMemo(() => account_id && broker_symbol && timeframe
    ? { account_id, broker_symbol, timeframe, instrument_symbol, strategy_code,
      strategy_version_id: strategyVersion || undefined, bar_time: barTime || undefined }
    : null, [account_id, broker_symbol, timeframe, instrument_symbol, strategy_code, strategyVersion, barTime]);
}

export function useSection<T extends string>(view: View, initial: T, valid: readonly T[]): [T, (s: T) => void] {
  // A requested section stays available for a few seconds, so a screen that mounts twice while it opens (sign-in check,
  // layout change) still opens at it; the event below consumes it for a screen that is already open.
  const peek = () => { const s = pending[view] as T | undefined; return s && valid.includes(s) && Date.now() - (pendingAt[view] ?? 0) < 4000 ? s : undefined; };
  const [section, setSection] = useState<T>(() => {
    const address = launchContext(window.location.search);
    const linked = address.view === view ? address.section as T | undefined : undefined;
    return peek() ?? (linked && valid.includes(linked) ? linked : initial);
  });
  usePublishRoute(view, section);
  // 1.38.1: the listener reads the sections valid NOW — a screen whose sections arrive after loading (Access) used to keep
  // the list from its first render and ignore every other section chosen in the side list.
  const validRef = useRef(valid);
  validRef.current = valid;
  useEffect(() => {
    current[view] = section;
    window.dispatchEvent(new CustomEvent('corei-section', { detail: { view, section } }));
  }, [view, section]);
  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent).detail as { view: View; section?: string };
      if (d.view !== view || !d.section) return;
      const s = d.section as T;
      if (validRef.current.includes(s)) setSection(s);
    };
    window.addEventListener('corei-goto', on);
    return () => window.removeEventListener('corei-goto', on);
  }, [view]);
  return [section, setSection];
}

/* Every destination, for the search, the navigator and links. */
/* 1.35.1: `platform` marks a destination only the developer team (platform roles) can open. */
export const DESTINATIONS: { view: View; section?: string; label: string; group: string; keywords?: string; platform?: boolean }[] = [
  { view: 'My Workspaces', label: 'My Workspaces', group: 'Home', keywords: 'saved custom desk layout market trade lifecycle' },
  { view: 'Overview', label: 'Home', group: 'Home', keywords: 'today attention dashboard' },
  { view: 'Market data', section: 'live', label: 'Live prices', group: 'Market data', keywords: 'quotes bid ask feeds collectors' },
  { view: 'Market data', section: 'plans', label: 'Collection plans', group: 'Market data', keywords: 'collect subscribe symbols' },
  { view: 'Market data', section: 'quality', label: 'Feed quality & broker comparison', group: 'Market data', keywords: 'latency spread gaps score' },
  { view: 'Market data', section: 'events', label: 'Market-data events', group: 'Market data', keywords: 'outage disconnect switch' },
  { view: 'Market data', section: 'backfill', label: 'Backfill history', group: 'Market data', keywords: 'history bars download' },
  { view: 'Market data', section: 'controls', label: 'Collection controls', group: 'Market data', keywords: 'pause resume stop' },
  { view: 'Market data', section: 'archive', label: 'Archive & backups', group: 'Market data', keywords: 'parquet fingerprint backup' },
  { view: 'Configuration', section: 'health', label: 'Overview (readiness)', group: 'Setup', keywords: 'can trade blockers health checklist' },
  { view: 'Configuration', section: 'brokers', label: 'Connectivity', group: 'Setup', keywords: 'technology provider who broker exchange ecn feed data centre server session fix api account login tree add mt5 mt4 ctrader upstox' },
  { view: 'Configuration', section: 'providers', label: 'Providers (list)', group: 'Setup', keywords: 'broker vendor provider exchange ecn feed' },
  { view: 'Configuration', section: 'connections', label: 'Servers (list)', group: 'Setup', keywords: 'servers addresses mt5 server connection fix session api' },
  { view: 'Configuration', section: 'accounts', label: 'Accounts (list)', group: 'Setup', keywords: 'login password mt5 account' },
  { view: 'Configuration', section: 'groups', label: 'Account groups', group: 'Setup' },
  { view: 'Configuration', section: 'instruments', label: 'Instruments', group: 'Setup', keywords: 'symbols contracts' },
  { view: 'Configuration', section: 'mappings', label: 'Symbol mappings', group: 'Setup' },
  { view: 'Strategies', section: 'registry', label: 'Strategies & evidence', group: 'Strategies' },
  { view: 'Strategies', section: 'deployments', label: 'Deployments', group: 'Strategies' },
  { view: 'Configuration', section: 'approvals', label: 'Approvals', group: 'Controls', keywords: 'four eyes review' },
  { view: 'Configuration', section: 'reference', label: 'Reference data', group: 'Setup', keywords: 'holiday calendar corporate action split dividend fee schedule commission swap cost market session' },
  { view: 'Configuration', section: 'capabilities', label: 'Provider capabilities', group: 'Setup', keywords: 'adapter broker capability matrix contract' },
  { view: 'Configuration', section: 'evidence', label: 'Readiness evidence', group: 'Controls', keywords: 'evidence register readiness proof drill test run gap' },
  { view: 'Strategies', section: 'algorithms', label: 'Strategy rules', group: 'Strategies', keywords: 'algorithms rule sets equations ema crossover blend' },
  { view: 'Execution', section: 'algos', label: 'Execution algorithms', group: 'Execution', keywords: 'algorithms twap vwap pov iceberg child orders' },
  { view: 'Settings', section: 'glossary', label: 'Glossary', group: 'Help', keywords: 'words meaning terms definitions evidence signal workspace desk' },
  { view: 'Configuration', section: 'controls', label: 'Order sending & policies', group: 'Controls', keywords: 'kill switch trading on off' },
  { view: 'Configuration', section: 'alerts', label: 'Alert channels', group: 'Controls', keywords: 'email telegram webhook' },
  { view: 'Configuration', section: 'users', label: 'Users & roles', group: 'Controls' },
  { view: 'Configuration', section: 'audit', label: 'Audit log', group: 'Controls', keywords: 'history changes' },
  { view: 'Configuration', section: 'database', label: 'Database', group: 'Controls', keywords: 'postgres postgresql table row column sql edit delete' },
  { view: 'Operations', label: 'Monitor', group: 'System', keywords: 'status health attention' },
  { view: 'Access', section: 'me', label: 'My account', group: 'Access', keywords: 'profile password two-factor 2fa qr code authenticator recovery codes sessions devices sign-in history login who am i my roles' },
  { view: 'Access', section: 'members', label: 'Team (people)', group: 'Access', keywords: 'users people members add person invite invitation import csv groups desk lock unlock reset password two-factor staff limits owner transfer' },
  { view: 'Access', section: 'roles', label: 'Roles', group: 'Access', keywords: 'permissions custom role trader quant risk manager owner' },
  { view: 'Access', section: 'approvals', label: 'Approvals', group: 'Access', keywords: 'approve grant role request consent inbox' },
  { view: 'Access', section: 'delegations', label: 'Family & delegates', group: 'Access', keywords: 'family delegate advisor share accounts view trade' },
  { view: 'Access', section: 'reviews', label: 'Access reviews', group: 'Access', keywords: 'recertify review keep remove' },
  { view: 'Access', section: 'activity', label: 'Access activity', group: 'Access', keywords: 'audit who changed access log export' },
  { view: 'Access', section: 'permissions', label: 'Platform · Permission map', group: 'Access', platform: true, keywords: 'endpoint permission can i api' },
  { view: 'Access', section: 'settings', label: 'Organisation settings', group: 'Access', keywords: 'security password policy lock-out idle timeout sessions ip address two-factor approvals duties invitations sign-up transparency close organisation details' },
  { view: 'Access', section: 'platform-orgs', label: 'Platform · Organisations (new firm or individual)', group: 'Access', platform: true, keywords: 'developer create firm individual family organisation tenant owner login enter' },
  { view: 'Access', section: 'platform-users', label: 'Platform · Logins', group: 'Access', platform: true, keywords: 'developer users logins platform roles lock delete reset' },
  { view: 'Access', section: 'platform-invites', label: 'Platform · Invitations', group: 'Access', platform: true, keywords: 'developer invitations codes links revoke resend' },
  { view: 'Access', section: 'platform-settings', label: 'Platform · Settings', group: 'Access', platform: true, keywords: 'developer onboarding ceilings jurisdictions plans billing legal terms privacy' },
  { view: 'Access', section: 'platform-tiers', label: 'Platform · Isolation tiers', group: 'Access', platform: true, keywords: 'schema dedicated database move' },
  { view: 'Access', section: 'platform-log', label: 'Platform · Access log', group: 'Access', platform: true, keywords: 'developer entries consent emergency' },
  { view: 'Infrastructure', section: 'health', label: 'System health', group: 'System', keywords: 'server postgres disk services' },
  { view: 'Infrastructure', section: 'tables', label: 'Database console (tables & structure)', group: 'System', keywords: 'postgres excel edit rows columns migration structure database tables' },
  { view: 'Infrastructure', section: 'history', label: 'History query', group: 'System', keywords: 'duckdb parquet' },
  { view: 'Infrastructure', section: 'sql', label: 'SQL console', group: 'System' },
  { view: 'Infrastructure', section: 'database', label: 'Database sessions', group: 'System' },
  { view: 'Infrastructure', section: 'edits', label: 'Table edit log', group: 'System' },
  { view: 'Intelligence', label: '2 Market intelligence', group: 'Trading flow', keywords: 'features indicators regime screening' },
  { view: 'Intelligence', section: 'screener', label: 'Intelligence › Screener', group: 'Trading flow', keywords: 'rank attention regime trend range volatility adx rsi atr' },
  { view: 'Intelligence', section: 'instrument', label: 'Intelligence › Instrument', group: 'Trading flow', keywords: 'features timeframes chart ema bollinger csv' },
  { view: 'Intelligence', section: 'sessions', label: 'Intelligence › Sessions', group: 'Trading flow', keywords: 'london new york tokyo sydney overlap rollover' },
  { view: 'Intelligence', section: 'dashboard', label: 'Intelligence › Dashboard', group: 'Trading flow', keywords: 'coverage regime mix warming history engine controls' },
  { view: 'Intelligence', section: 'sources', label: 'Intelligence › Sources', group: 'Trading flow', keywords: 'brokers accounts compare deviation spread latency best' },
  { view: 'Intelligence', section: 'correlation', label: 'Intelligence › Correlation', group: 'Trading flow', keywords: 'correlation matrix returns' },
  { view: 'Intelligence', section: 'strength', label: 'Intelligence › Strength', group: 'Trading flow', keywords: 'currency strength meter fx' },
  { view: 'Intelligence', section: 'watchlists', label: 'Intelligence › Watchlists', group: 'Trading flow', keywords: 'lists groups' },
  { view: 'Intelligence', section: 'rules', label: 'Intelligence › Rules & alerts', group: 'Trading flow', keywords: 'conditions alerts rsi cross regime' },
  { view: 'Configuration', section: 'bridges', label: 'Setup › Bridge nodes', group: 'Setup', keywords: 'windows vps pc bridge terminal mt5 fingerprint token install enrol tunnel' },
  { view: 'Intelligence', section: 'indicators', label: 'Intelligence › Indicators', group: 'Trading flow', keywords: 'ema sma custom period bollinger macd vwap volume strategy' },
  { view: 'Intelligence', section: 'settings', label: 'Intelligence › Engine settings', group: 'Trading flow', keywords: 'engine cycle pause timeframes retention exclude' },
  { view: 'Intelligence', section: 'calendar', label: 'Intelligence › Calendar', group: 'Trading flow', keywords: 'economic events news holidays cpi nfp csv' },
  { view: 'Signals', label: '3 Signals', group: 'Trading flow', keywords: 'signal decision intent' },
  { view: 'Strategies', label: '4 Strategies', group: 'Trading flow' },
  { view: 'Risk', label: '5 Risk', group: 'Trading flow', keywords: 'limits sizing drawdown margin exposure var' },
  { view: 'Execution', label: '7 Orders (execution)', group: 'Trading flow', keywords: 'oms ems order fill routing' },
  { view: 'Portfolio', label: '6 Portfolio', group: 'Trading flow', keywords: 'positions pnl exposure capital' },
  { view: 'Post-trade', label: '8 Post-trade', group: 'Trading flow', keywords: 'reconciliation tca reports compliance' },
  { view: 'Flow', label: 'Calculation flow (n8n)', group: 'Trading flow', keywords: 'n8n graph nodes formula equation calculation workflow canvas' },
  { view: 'Flow', section: 'formulas', label: 'Flow › Every formula', group: 'Trading flow', keywords: 'formula equation calculation try numbers' },
  { view: 'Settings', label: 'Appearance & layout', group: 'Settings', keywords: 'theme font density' },
];

export type Overview = { platform_mode?: { mode: 'DEVELOPMENT' | 'PRODUCTION'; allow_live_in_development: boolean; live_blocked: boolean; chosen?: boolean; updated_by?: string | null; updated_at?: string | null };
  user: { username: string; roles: string[] };
  feeds: { active_plans: number; collectors: number; live: number; problems: number; paused: boolean };
  order_sending: { environment: string; enabled: boolean }[];
  order_adapter?: boolean;
  setup?: { done: number; total: number; next: { step: string; goto: { view: View; section?: string } } | null; steps: { step: string; done: boolean; section: string }[] };
  approvals: number;
  attention: { severity: 'CRITICAL' | 'WARNING' | 'INFO'; area: string; title: string; detail: string; goto: { view: View; section?: string }; ref?: Ref | null }[];
};

/* Open a database table in System › Tables. */
let pendingTable: string | null = null;
export function gotoTable(name: string) {
  pendingTable = name;
  goto('Infrastructure', 'tables');
  window.dispatchEvent(new CustomEvent('corei-table', { detail: name }));
}
export function takeTable(): string | null { const t = pendingTable; pendingTable = null; return t; }

/* Decimals for a symbol: the broker's digits when read, else the decimals its prices carry. */
export function digitsOf(row: { digits?: number | null; bid?: number | string | null; ask?: number | string | null }): number {
  if (row.digits != null && Number.isFinite(Number(row.digits))) return Number(row.digits);
  // Round to 6 places first so binary noise (67210.45999999) does not count as decimals.
  const dec = (v: unknown) => { if (v == null || !Number.isFinite(Number(v))) return 0; const t = Number(v).toFixed(6).replace(/0+$/, ''); const i = t.indexOf('.'); return i < 0 ? 0 : t.length - i - 1; };
  return Math.max(dec(row.bid), dec(row.ask));
}
export const ago = (v?: number | string | null) => { const s = v == null || v === '' ? null : Number(v);
  return s == null || !Number.isFinite(s) ? '—' : s < 1 ? 'now' : s < 60 ? `${s.toFixed(s < 10 ? 1 : 0)} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`; };

/* Setup, in the order a firm sets itself up. One tree, used by the side bar and the Setup screen;
 * the three record lists behind "Connectivity" are views of that one screen. */
/** Setup in the order the work is done: set up, connect, markets, risk, strategies, run, settings, admin. An id
 * "@View:section" opens that stage's own page (one home per object; Setup links to it rather than copying it). */
export const SETUP_GROUPS: [string, [string, string][]][] = [
  ['1 · Setup', [['operate', 'Operate path'], ['guide', 'Setup path'], ['health', 'Readiness per account'], ['gates', 'Gates & overrides']]],
  ['2 · Connect', [['@Portfolio:paper', 'Paper accounts ↗'], ['brokers', 'Connectivity map'], ['providers', 'Providers'], ['connections', 'Servers'], ['accounts', 'Accounts'], ['bridges', 'Bridge nodes'], ['groups', 'Account groups'], ['capabilities', 'Provider capabilities'], ['reference', 'Reference data']]],
  ['3 · Markets', [['instruments', 'Instruments'], ['mappings', 'Symbol mappings'], ['fx', 'FX rates'], ['@Market data:plans', 'Market data plans ↗']]],
  ['4 · Risk', [['@Risk:limits', 'Profiles & limits ↗'], ['@Risk:kill', 'Kill switches ↗']]],
  ['5 · Strategies', [['@Strategies:registry', 'Strategy workspace ↗']]],
  ['6 · Run', [['@My Workspaces:desks', 'Workspaces ↗'], ['controls', 'Order sending']]],
  ['7 · Team & alerts', [['approvals', 'Approvals (four-eyes)'], ['evidence', 'Evidence register'], ['alerts', 'Alerts'], ['users', 'Users & roles']]],
  ['8 · Integrate', [['integrations', 'Integrations']]],
  ['9 · Admin', [['mode', 'Platform mode'], ['audit', 'Audit log'], ['database', 'Database']]],
];
/** Open a Setup menu item: a Setup section, or another stage's page for "@View:section". */
export function openSetupItem(id: string, local: (id: string) => void) {
  if (id.startsWith('@')) { const [view, section] = id.slice(1).split(':'); goto(view as View, section); return; }
  local(id);
}
/** Market intelligence, in the order an analyst works: look, analyse, watch, configure. */
export const INTEL_GROUPS: [string, [string, string][]][] = [
  ['Overview', [['workspace', 'All panels'], ['dashboard', 'Dashboard'], ['screener', 'Screener'], ['instrument', 'Instrument']]],
  ['Analyse', [['sources', 'Sources'], ['correlation', 'Correlation'], ['strength', 'Currency strength'], ['sessions', 'Sessions'], ['compare', 'Select & compare']]],
  ['Monitor', [['watchlists', 'Watchlists'], ['rules', 'Rules & alerts'], ['calendar', 'Calendar']]],
  ['Configure', [['indicators', 'Indicators'], ['settings', 'Engine settings'], ['formulas', 'Calculations & formulas'], ['graphs', 'Calculation graphs'], ['stage', 'Stage map']]],
];
export const BROKER_VIEWS = ['brokers', 'providers', 'connections', 'accounts'] as const;
/** The side-bar row a Setup section belongs to (the record lists highlight "Connectivity"). */
export const setupRowOf = (section: string) => section;

/** 0.74.0: open one exact Studio scan run (a desk test, a workspace scan) — not the run history. */
export function openScanRun(id: string) {
  writeRecordContext('Strategy Studio', 'results', { run: id });
  goto('Strategy Studio', 'results');
}
export function useScanRun() {
  return useRecordField('Strategy Studio', 'results', 'run');
}
export function clearScanRun() {
  if (readRecordField('Strategy Studio', 'results', 'run')) writeRecordContext('Strategy Studio', 'results', {});
}

/** 0.75.0: small pieces of screen state kept in the address (refresh and a copied link restore them). */
export function urlParam(key: string): string {
  try { return new URL(window.location.href).searchParams.get(key) ?? ''; } catch { return ''; }
}
export function setUrlParam(key: string, value: string | null) {
  try {
    const url = new URL(window.location.href);
    if (value) url.searchParams.set(key, value); else url.searchParams.delete(key);
    if (url.href !== window.location.href) window.history.replaceState(window.history.state, '', url);
  } catch { /* address only */ }
}

/** 0.75.0: a registry search that found nothing continues in the broker catalogue (Studio › Scan by instrument). */
let pendingCatalogue: string | null = null;
export function openCatalogueSearch(query: string) {
  pendingCatalogue = query;
  goto('Strategy Studio', 'scan');
  window.dispatchEvent(new CustomEvent('corei-catalogue-search', { detail: query }));
}
export const hasCatalogueSearch = () => pendingCatalogue !== null;
export function takeCatalogueSearch(): string | null {
  const q = pendingCatalogue;
  pendingCatalogue = null;
  return q;
}

// 0.76.0: problems and alerts name the record they are about; this opens that record, not only its screen.
export type Ref = { order_id?: string; deployment_id?: string; run_id?: string; plan_id?: string; account_id?: string; symbol?: string; kill_switch_id?: string };
export function openPlan(id: string) {
  writeRecordContext('Market data', 'plans', { plan: id });
  goto('Market data', 'plans');
}
export function usePlanFocus() {
  return useRecordField('Market data', 'plans', 'plan');
}
export function clearPlanFocus() {
  writeRecordContext('Market data', 'plans', {});
}
export function hasRef(ref?: Ref | null): boolean { return !!ref && !!(ref.order_id || ref.deployment_id || ref.run_id || ref.plan_id); }
/** Open the exact record; returns false when the ref names nothing openable (the caller then opens the screen). */
export function openRef(ref?: Ref | null, label = ''): boolean {
  if (!ref) return false;
  if (ref.order_id) { openOrder(ref.order_id); return true; }
  if (ref.run_id) { openScanRun(ref.run_id); return true; }
  if (ref.deployment_id) { openDeployment('runtime', { id: ref.deployment_id, label: label || ref.symbol || 'Deployment' }); return true; }
  if (ref.plan_id) { openPlan(ref.plan_id); return true; }
  return false;
}

/* 0.80.0 My Workspaces explorer: "+ New" from the side bar. The request waits here until the desk list or the research
 * layouts are on screen (they may mount after the event), then the one that matches takes it. */
export type NewWorkspace = { kind: 'desk' | 'layout'; template: string };
let pendingNew: NewWorkspace | null = null;
export function requestNew(req: NewWorkspace) {
  pendingNew = req;
  goto('My Workspaces', req.kind === 'desk' ? 'desks' : 'layouts');
  window.dispatchEvent(new CustomEvent('corei-new-workspace', { detail: req }));
}
export function takeNew(kind: NewWorkspace['kind']): NewWorkspace | null {
  if (pendingNew?.kind !== kind) return null;
  const r = pendingNew; pendingNew = null; return r;
}
/* The research layouts as the page holds them (saved or not), for the explorer; null until the page has loaded them. */
export const layoutsShown: { items: { number: number; name: string; template?: string; mode?: string; symbol?: string; saved: boolean }[] | null; active: number | null } = { items: null, active: null };

/** P-C (1.26.0): one home per record. Where the same record is shown on two pages, both stay (each in the context
 * it serves) and the other page names the home — the place that owns the full record, its history and its actions. */
export const HOMES: Record<string, { view: string; section: string; label: string }> = {
  'Strategies:performance': { view: 'Portfolio', section: 'attribution', label: 'Portfolio › Performance' },
  'Configuration:paper': { view: 'Portfolio', section: 'paper', label: 'Portfolio › Paper accounts' },
  'Configuration:deployments': { view: 'Strategies', section: 'deployments', label: 'Strategies › Deployments' },
  'Configuration:strategies': { view: 'Strategies', section: 'registry', label: 'Strategies › Strategies & evidence' },
  'Configuration:database': { view: 'Infrastructure', section: 'tables', label: 'Infrastructure › Tables (database console)' },
};
export const homeOf = (view: string, section: string) => HOMES[`${view}:${section}`];
