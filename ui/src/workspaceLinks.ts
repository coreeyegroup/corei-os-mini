/* The browser address records the active view, its section, and open panels in My Workspaces. */
import { useEffect, useLayoutEffect, useRef, useSyncExternalStore } from 'react';
import { defaults, restore, views, type Layout, type View } from './layout';
import { useViewFocused } from './visibility';

type Route = { view: View; section?: string; panels?: string; decision?: string };
const panelPattern = /^[a-z-]+(?:,[a-z-]+){0,7}$/;
const routeEvent = 'corei-address';
export const recordRouteEvent = 'corei-record-address';
let recordRevision = 0;
const sectionViews = new Set<View>(['Market data', 'Intelligence', 'Signals', 'Strategies', 'Strategy Studio', 'Risk',
  'Portfolio', 'Execution', 'Post-trade', 'Configuration', 'Infrastructure', 'Flow', 'My Workspaces']);
const evidenceFields = ['account', 'instrument', 'broker_symbol', 'strategy', 'strategy_version', 'timeframe', 'bar_at'] as const;
const recordFields = ['account', 'deployment', 'intent', 'order', 'instrument', 'mode', 'run', 'plan',
  'broker_symbol', 'strategy', 'strategy_version', 'timeframe', 'bar_at'] as const;
type RecordField = typeof recordFields[number];
type RecordContext = Partial<Record<RecordField, string>>;
const routeFields: Partial<Record<View, Record<string, readonly RecordField[]>>> = {
  'Market data': { plans: ['plan'] },
  Intelligence: { instrument: evidenceFields },
  Configuration: { strategies: ['strategy', 'strategy_version'], deployments: ['strategy', 'strategy_version', 'instrument'] },
  Strategies: { workflow: ['strategy', 'strategy_version'], registry: ['strategy', 'strategy_version'], deployments: ['strategy', 'strategy_version', 'instrument'], research: ['run', 'strategy', 'strategy_version'], runtime: ['deployment'], signals: ['deployment'], intents: ['deployment'], backtest: [...evidenceFields, 'run'] },
  'Strategy Studio': { results: ['run'] },
  Risk: { decisions: ['order'] },
  Portfolio: { positions: ['account'], broker: ['account'] },
  Execution: { orders: ['order'], today: ['order'], waiting: ['order'], unknown: ['order'], queue: ['deployment', 'intent'], ticket: ['account', 'instrument', 'mode'] },
  'Post-trade': { breaks: ['account'], cash: ['account'] },
};
const scanFields = ['group', 'status', 'offset', 'pair'];
const recordPattern = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/;

function recordValue(field: RecordField, value: string | null | undefined) {
  if (!value) return '';
  if (field === 'mode') return value === 'PAPER' || value === 'BROKER' ? value : '';
  if (field === 'timeframe') return /^(M1|M5|M15|M30|H1|H4|D1)$/.test(value) ? value : '';
  if (field === 'bar_at') return /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : '';
  if (field === 'instrument' || field === 'broker_symbol') return /^[\p{L}\p{N} ._:/@!#=^&+%|-]{1,128}$/u.test(value) ? value : '';
  return recordPattern.test(value) ? value : '';
}

function onRecordRoute(change: () => void) {
  window.addEventListener(recordRouteEvent, change);
  window.addEventListener('popstate', change);
  return () => {
    window.removeEventListener(recordRouteEvent, change);
    window.removeEventListener('popstate', change);
  };
}

export function readRecordField(view: View, section: string, field: RecordField) {
  const address = new URLSearchParams(window.location.search);
  if (address.get('view') !== view || address.get('section') !== section || !routeFields[view]?.[section]?.includes(field)) return '';
  return recordValue(field, address.get(field));
}

export function useRecordField(view: View, section: string, field: RecordField) {
  return useSyncExternalStore(onRecordRoute, () => readRecordField(view, section, field));
}

export function launchContext(search: string) {
  const p = new URLSearchParams(search);
  const view = p.get('view') as View;
  const section = p.get('section') ?? '';
  const panels = p.get('panels') ?? '';
  const decision = p.get('decision') ?? '';
  return {
    view: views.includes(view) ? view : null,
    detached: p.get('detached') === '1',
    section: /^[a-z0-9-]{1,40}$/.test(section) ? section : undefined,
    decision: view === 'My Workspaces' && /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(decision) ? decision : undefined,
    panels: view === 'My Workspaces' && panels.length <= 120 && panelPattern.test(panels) ? panels : undefined,
  };
}

export function writeRecordContext(view: View, section: string, context: RecordContext) {
  const url = new URL(window.location.href);
  const prior = launchContext(url.search);
  if (view === 'Strategy Studio' && section === 'results' && url.searchParams.get('run') !== context.run) {
    for (const field of scanFields) url.searchParams.delete(field);
  }
  setRoute(url, { view, section }, prior.detached);
  for (const field of routeFields[view]?.[section] ?? []) {
    const value = recordValue(field, context[field]);
    if (value) url.searchParams.set(field, value);
    else url.searchParams.delete(field);
  }
  if (url.href === window.location.href) return;
  recordRevision += 1;
  window.history.pushState(window.history.state, '', url);
  window.dispatchEvent(new Event(recordRouteEvent));
}

function setRoute(url: URL, route: Route, detached: boolean) {
  const sameSection = url.searchParams.get('view') === route.view && url.searchParams.get('section') === route.section;
  const fields = route.section && routeFields[route.view]?.[route.section];
  for (const field of recordFields) {
    if (!sameSection || !fields || !fields.includes(field)) url.searchParams.delete(field);
  }
  if (!sameSection) for (const field of scanFields) url.searchParams.delete(field);
  url.searchParams.set('view', route.view);
  const fieldsToSet = { section: route.section, panels: route.panels, decision: route.decision, detached: detached ? '1' : undefined };
  for (const [field, value] of Object.entries(fieldsToSet)) {
    if (value) url.searchParams.set(field, value);
    else url.searchParams.delete(field);
  }
}

export function usePublishRoute(view: View, section?: string, panels?: string, ready = true, decision?: string) {
  const focused = useViewFocused();
  useEffect(() => {
    if (focused && ready) window.dispatchEvent(new CustomEvent<Route>(routeEvent, { detail: { view, section, panels, decision } }));
  }, [view, section, panels, focused, ready, decision]);
}

export function useAddressBar(active: View, detached: boolean, navigate: (view: View, section?: string) => void) {
  const current = useRef(active);
  const onNavigate = useRef(navigate);
  const replace = useRef(true);
  current.current = active;
  onNavigate.current = navigate;

  useLayoutEffect(() => {
    let timeout: number | undefined;
    const update = (route: Route) => {
      window.clearTimeout(timeout);
      const revision = recordRevision;
      timeout = window.setTimeout(() => {
        if (route.view !== current.current || revision !== recordRevision) return;
        const url = new URL(window.location.href);
        const prior = url.href;
        setRoute(url, route, detached);
        if (url.href !== prior) {
          if (replace.current) window.history.replaceState(window.history.state, '', url);
          else window.history.pushState(window.history.state, '', url);
          window.dispatchEvent(new Event(recordRouteEvent));
        }
        replace.current = false;
      }, 0);
    };
    const publish = (event: Event) => {
      const route = (event as CustomEvent<Route>).detail;
      if (route.view === current.current) update(route);
    };
    const pop = () => {
      window.clearTimeout(timeout);
      const { view, section } = launchContext(window.location.search);
      replace.current = !view || (!section && sectionViews.has(view));
      onNavigate.current(view ?? 'Overview', section);
    };
    window.addEventListener(routeEvent, publish);
    window.addEventListener('popstate', pop);
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener(routeEvent, publish);
      window.removeEventListener('popstate', pop);
    };
  }, [detached]);

  usePublishRoute(active, undefined, undefined, !sectionViews.has(active));
}

export function workspaceUrl(view: View, section?: string) {
  const url = new URL('/', window.location.origin);
  const current = launchContext(window.location.search);
  setRoute(url, { view, section: section ?? (current.view === view ? current.section : undefined),
    panels: !section && current.view === view ? current.panels : undefined,
    decision: !section && current.view === view ? current.decision : undefined }, true);
  if (current.view === view && current.section && (!section || section === current.section)) {
    const params = new URLSearchParams(window.location.search);
    for (const field of routeFields[view]?.[current.section] ?? []) {
      const value = recordValue(field, params.get(field));
      if (value) url.searchParams.set(field, value);
    }
    if (view === 'Strategy Studio' && current.section === 'results') {
      for (const field of scanFields) if (params.has(field)) url.searchParams.set(field, params.get(field)!);
    }
  }
  return url.href;
}

export function openWorkspace(view: View, newWindow: boolean, section?: string) {
  const name = newWindow ? `corei-${view}-${section ?? 'all'}-${Date.now()}` : '_blank';
  window.open(workspaceUrl(view, section), name, newWindow ? 'popup=yes,width=1440,height=960,left=60,top=40,noopener,noreferrer' : 'noopener,noreferrer');
}

export function initialLayout(raw: string | null): Layout {
  const { view, detached } = launchContext(window.location.search);
  const layout = restore(raw);
  if (!view) return layout;
  if (detached) return { ...defaults(), groups: [[view]], active: [view], activity: view, left: false, right: false, bottom: false };
  const at = layout.groups.findIndex(group => group.includes(view));
  const focus = at < 0 ? layout.focus : at;
  return { ...layout, activity: view, focus,
    groups: layout.groups.map((group, i) => i === focus && at < 0 ? [...group, view] : group),
    active: layout.active.map((prior, i) => i === focus ? view : prior) };
}
