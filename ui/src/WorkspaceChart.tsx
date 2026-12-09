/**
 * Workspace chart (0.70.0): an MT5-style chart inside My workspaces.
 *
 * Why it exists: an operator must see, on one chart, what a strategy saw and did: the bars, the lines and scores of the
 * same formulas the strategies use, their signals and decisions, the orders and fills that followed and the open
 * position with its stop and target. MT5-style: scroll and zoom the time line, crosshair with a data window, several
 * indicators on the price and in panes of their own, one to four charts linked or independent, and drawings.
 * Purpose: renders ChartSettings (saved with the workspace) with lightweight-charts; reads GET trading/chart/data
 * (server-side bars and studies, trading.chart) and trading/signal-library/catalogue (the formulas and their defaults).
 * Responsibilities: the chart toolbar (layout, links, Local/UTC, height), per chart the source, timeframe, style,
 * indicators, trade markers, deployment filter, drawing tools, data window and older-history loading.
 * Must never: compute an indicator itself (the server does, with the strategies' code), place or change an order, or
 * store a drawing price as a float (prices are kept as decimal text; the chart draws them as numbers for display only).
 * Dependencies: lightweight-charts (Apache-2.0), StageShell (useData), Configuration (api). Consumers: MyWorkspaces.
 * Architectural position: UI, My workspaces; read-only over Stages 1-8.
 * 0.80.0 (MT5 reference): icon toolbars with tooltips, small in-chart text, markers without labels by default (details in
 * the data window and on hover), refused / rejected markers hidden unless asked, a one-line OHLC legend, quick-add of the
 * common indicators, prices and quantities formatted to the symbol's digits.
 * 0.81.0: SVG icons; one tidy toolbar row per chart (symbol, period, type, zoom, indicators, objects, view); indicators in a
 * floating window (search, groups, applied list); signals & trades and drawings as dropdowns; zoom in / out; maximize a
 * chart; 0.87.0 Decision indicator: the desk's decision recipe replayed on every closed bar (server: decision/trace) —
 * each entry drawn with its entry, stop and targets as risk / reward boxes up to how it ended (stop, target 2, expired),
 * the current plan on the last closed bar (solid) and on the forming bar (provisional, dashed), the score in its own
 * pane; nothing is drawn by hand and nothing is sent; One-Click Trading panel (SELL bid · lots · BUY ask) that opens the order ticket — the ticket still confirms
 * and the server still risk-checks; nothing is sent from the chart itself.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { api as call } from './Configuration';
import {
  AreaSeries, BarSeries, CandlestickSeries, createChart, createSeriesMarkers, CrosshairMode, HistogramSeries, LineSeries, LineStyle,
  type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type SeriesMarker, type Time, type UTCTimestamp,
} from 'lightweight-charts';
import { useData, type Row } from './StageShell';
import { Icon } from './icons';
import { ChooseList, Drop, FloatWin } from './Pickers';
import { fmtTime, zoneLabel, zoneOffsetMin } from './userSettings';
import ExecutePanel from './ExecutePanel';

export type Study = { id: string; kind: string; params: Record<string, number>; lines: boolean; score: boolean; colour?: string | null; second?: string | null; third?: string | null };
export type Drawing = { id: string; type: 'trend' | 'ray' | 'hline' | 'vline' | 'rect' | 'text'; points: { t: number; p: string }[]; colour: string; text: string };
export type Pane = { account: string | null; symbol: string; timeframe: string; style: 'candles' | 'bars' | 'line' | 'area'; bars: number; studies: Study[];
  markers: { signals: boolean; decisions: boolean; orders: boolean; fills: boolean; positions: boolean; all_accounts: boolean; labels?: boolean; refused?: boolean; any_tf?: boolean; oc?: boolean };
  deployments: string[]; simulate?: string[]; drawings: Drawing[]; volume: boolean; grid: boolean; data_window: boolean; decision?: DecisionInd };
/** 0.87.0: what the Decision indicator draws. tf 'chart': the recipe on this chart's timeframe; 'recipe': on its own. */
export type DecisionInd = { on: boolean; boxes: boolean; plan: boolean; provisional: boolean; outcomes: boolean; score: boolean; labels: boolean; tf: 'chart' | 'recipe'; last: number };
export const DECISION_DEFAULT: DecisionInd = { on: true, boxes: true, plan: true, provisional: true, outcomes: true, score: false, labels: true, tf: 'chart', last: 30 };
export type ChartSettings = { visible: boolean; layout: '1' | '2' | '2v' | '3' | '4'; height: number; utc: boolean;
  link: { symbol: boolean; timeframe: boolean; crosshair: boolean; time: boolean }; charts: Pane[] };

const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const LAYOUTS: [ChartSettings['layout'], string, number, string][] = [['1', 'One chart', 1, 'layout1'], ['2', 'Two side by side', 2, 'layout2'], ['2v', 'Two stacked', 2, 'layout2v'], ['3', 'Three', 3, 'layout3'], ['4', 'Four', 4, 'layout4']];
const TOOLS: [Drawing['type'] | '', string, string][] = [['', 'Cursor', 'cursor'], ['vline', 'Vertical line', 'vline'], ['hline', 'Horizontal line', 'hline'], ['trend', 'Trend line', 'trend'], ['ray', 'Ray', 'ray'], ['rect', 'Rectangle', 'rect'], ['text', 'Text', 'text']];
const STYLES: [Pane['style'], string, string][] = [['bars', 'Bar chart', 'bars'], ['candles', 'Candlesticks', 'candles'], ['line', 'Line chart', 'line'], ['area', 'Area', 'area']];
// Quick add (MT5 "Indicators" favourites): the first catalogue formula whose kind matches, in this order.
const SIM = ['#b388ff', '#80deea', '#ffcc80', '#f48fb1', '#c5e1a5', '#90caf9'];
const QUICK: [string, string][] = [['SMA', 'MA'], ['EMA', 'EMA'], ['BOLLINGER', 'BB'], ['RSI', 'RSI'], ['MACD', 'MACD'], ['ATR', 'ATR'], ['STOCH', 'Stoch'], ['SUPERTREND', 'ST']];
/** A decimal text shown without trailing zeros (2.000000000000 → 2); a price to the symbol's digits. */
const qty = (v: unknown) => { const t = String(v ?? ''); return t.includes('.') ? t.replace(/0+$/, '').replace(/\.$/, '') : t; };
const px = (v: unknown, d: number) => v == null || v === '' || !Number.isFinite(Number(v)) ? String(v ?? '') : Number(v).toFixed(d);
const PALETTE = ['#2962ff', '#ff6d00', '#00bfa5', '#d500f9', '#ffd600', '#00b0ff', '#ff1744', '#76ff03'];
// Helper values a formula uses but a trader rarely wants drawn; shown in the data window only.
const AUX = new Set(['atr14', 'gap', 'distance', 'sigma', 'adx_factor', 'di_balance', 'log_return', 'sigma_1bar', 'position']);
const newId = () => Math.random().toString(36).slice(2, 10);
export const defaultPane = (account: string | null = null, symbol = '', timeframe = 'H1'): Pane => ({
  account, symbol, timeframe: TFS.includes(timeframe) ? timeframe : 'H1', style: 'candles', bars: 1000, studies: [],
  markers: { signals: true, decisions: true, orders: false, fills: true, positions: true, all_accounts: true, labels: false, refused: false },
  deployments: [], drawings: [], volume: true, grid: true, data_window: true });
export const defaultChart = (account: string | null, symbol: string, timeframe: string): ChartSettings => ({
  visible: true, layout: '1', height: 520, utc: false, link: { symbol: false, timeframe: false, crosshair: true, time: false },
  charts: [defaultPane(account, symbol, timeframe)] });

const sec = (iso: string) => Math.floor(Date.parse(iso) / 1000);
const digitsOf = (s?: string | null) => (String(s ?? '').split('.')[1] ?? '').replace(/0+$/, '').length || 2;
const css = (name: string, fallback: string) => { try { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback; } catch { return fallback; } };

/** Shared between the charts of one workspace: who is drawn, for crosshair and time linking. */
type Peer = { chart: IChartApi; series: ISeriesApi<any>; closeAt: (t: number) => number | null; hover: (t: number | null) => void };
type Sync = { peers: Map<number, Peer>; busy: boolean };

export default function WorkspaceChart({ value, onChange, disabled, engine, engineName, zone, zoneName }: { value: ChartSettings; onChange: (v: ChartSettings) => void; disabled?: boolean;
  zone?: string; zoneName?: string;   // 0.92.1: a fixed zone (F&O desks: IST, exchange time) in place of the platform's
  engine?: Row; engineName?: string }) {
  const sync = useRef<Sync>({ peers: new Map(), busy: false }).current;
  const [max, setMax] = useState<number | null>(null);   // a maximized chart window (MT5), not saved
  const n = LAYOUTS.find(l => l[0] === value.layout)?.[2] ?? 1;
  const set = (patch: Partial<ChartSettings>) => onChange({ ...value, ...patch });
  const setLayout = (layout: ChartSettings['layout']) => {
    const count = LAYOUTS.find(l => l[0] === layout)![2], first = value.charts[0];
    const charts = Array.from({ length: count }, (_, i) => value.charts[i] ?? { ...defaultPane(first.account, first.symbol, first.timeframe) });
    set({ layout, charts });
  };
  // Linked symbol / timeframe: a change on one chart is applied to every chart.
  const setPane = (i: number, p: Pane) => {
    const old = value.charts[i];
    set({ charts: value.charts.map((c, j) => j === i ? p : {
      ...c,
      ...(value.link.symbol && (p.account !== old.account || p.symbol !== old.symbol) ? { account: p.account, symbol: p.symbol } : {}),
      ...(value.link.timeframe && p.timeframe !== old.timeframe ? { timeframe: p.timeframe } : {}) }) });
  };
  return <section className="wc" aria-label="Workspace chart">
    <div className="wc-bar">
      <button type="button" className="icon-btn" aria-label={value.visible ? 'Hide chart' : 'Show chart'} title={value.visible ? 'Hide chart' : 'Show chart'} aria-pressed={value.visible}
        onClick={() => set({ visible: !value.visible })}><Icon name={value.visible ? 'chevron' : 'more'} /></button>
      <b className="wc-title">Charts</b>
      {value.visible && <>
        <span role="group" aria-label="Chart layout" className="seg">{LAYOUTS.map(([id, label, , icon]) =>
          <button key={id} type="button" className="icon-btn" title={label} aria-label={label} aria-pressed={value.layout === id} disabled={disabled} onClick={() => { setMax(null); setLayout(id); }}><Icon name={icon} /></button>)}</span>
        <Drop title="Link charts" label={<><Icon name="link" /> Link{Object.values(value.link).filter(Boolean).length ? ` ${Object.values(value.link).filter(Boolean).length}` : ''}</>}>
          <div className="drop-menu wc-links" aria-label="Link charts">{([['symbol', 'Symbol'], ['timeframe', 'Timeframe'], ['crosshair', 'Crosshair'], ['time', 'Scroll & zoom']] as const).map(([k, long]) =>
            <label key={k} className="dk-radio"><input type="checkbox" aria-label={`Link ${long.toLowerCase()}`} disabled={disabled} checked={value.link[k]}
              onChange={e => set({ link: { ...value.link, [k]: e.target.checked } })} /> {long}</label>)}
            <small className="cfg-note">A change on one chart applies to every chart.</small></div></Drop>
        <span className="push" />
        <span role="group" aria-label="Chart time zone" className="seg" title="Times on the charts">
          <button type="button" title={zone ? `${zoneName ?? zone}: exchange time (${zone})` : `The platform's time zone (Settings › Time & region): ${zoneLabel()}`} aria-pressed={!value.utc} onClick={() => set({ utc: false })}>{zone ? (zoneName ?? zone) : zoneLabel()}</button>
          {(zone || zoneLabel() !== 'UTC') && <button type="button" title="UTC" aria-pressed={value.utc} onClick={() => set({ utc: true })}>UTC</button>}</span>
        <label className="wc-h" title="Chart height"><Icon name="height" /><select aria-label="Chart height" value={value.height} onChange={e => set({ height: Number(e.target.value) })}>
          {[...new Set([320, 420, 520, 680, 860, 1100, value.height])].sort((x, y) => x - y).map(h => <option key={h} value={h}>{h} px</option>)}</select></label>
      </>}
    </div>
    {value.visible && <div className={`wc-grid wc-l${max != null ? '1' : value.layout}`} style={{ ['--wc-h' as string]: `${value.height}px` }}>
      {value.charts.slice(0, n).map((p, i) => max != null && max !== i ? null : <ChartView key={i} index={i} pane={p} onPane={x => setPane(i, x)} utc={value.utc} zone={zone}
        link={value.link} sync={sync} disabled={disabled} maximized={max === i} onMax={n > 1 ? () => setMax(max === i ? null : i) : undefined} engine={engine} engineName={engineName} />)}
    </div>}
    {value.visible && n > 1 && <nav className="wc-tabs" aria-label="Chart windows">{value.charts.slice(0, n).map((p, i) =>
      <button key={i} type="button" aria-current={max === i ? 'page' : undefined} title={max === i ? 'Show all charts' : 'Maximize this chart'}
        onClick={() => setMax(max === i ? null : i)}>{p.symbol || `Chart ${i + 1}`},{p.timeframe}</button>)}</nav>}
  </section>;
}

function SimPick({ value, onChange, disabled }: { value: string[]; onChange: (v: string[]) => void; disabled?: boolean }) {
  const [list] = useData<Row>('config/strategies', 0);
  const items = (list?.items ?? []).filter((s: Row) => s.status !== 'ARCHIVED').map((s: Row) => ({ id: s.id, label: s.code, note: s.name, group: s.status === 'ACTIVE' ? 'Active' : String(s.status).toLowerCase() }));
  return disabled ? <small className="cfg-note">Read-only.</small> : <ChooseList title="Strategies" items={items} max={20} value={value} onChange={onChange} />;
}

function ChartView({ index, pane, onPane, utc, zone, link, sync, disabled, maximized, onMax, engine, engineName }: { index: number; pane: Pane; onPane: (p: Pane) => void; utc: boolean; zone?: string;
  link: ChartSettings['link']; sync: Sync; disabled?: boolean; maximized?: boolean; onMax?: () => void; engine?: Row; engineName?: string }) {
  const [oneClick, setOneClick] = useState(false), [lots, setLots] = useState('0.01'), [ticket, setTicket] = useState<'BUY' | 'SELL' | null>(null);
  const [plans] = useData<Row>('md/plans', 120_000);
  const [catalogue] = useData<Row>('trading/signal-library/catalogue', 0);
  const [extra, setExtra] = useState(0);                 // older history loaded by scrolling left (not saved)
  const count = Math.min(5000, pane.bars + extra);
  const every = pane.timeframe === 'M1' ? 5000 : pane.timeframe === 'M5' ? 10_000 : 30_000;
  const studies = JSON.stringify(pane.studies.map(s => ({ id: s.id, kind: s.kind, params: s.params, ...(s.second ? { second: s.second } : {}), ...(s.third ? { third: s.third } : {}) })));
  const path = pane.account && pane.symbol ? `trading/chart/data?${new URLSearchParams({ account_id: pane.account, symbol: pane.symbol, timeframe: pane.timeframe,
    count: String(count), studies, all_accounts: String(pane.markers.all_accounts), deployments: pane.deployments.join(','),
    ...(pane.simulate?.length ? { simulate: pane.simulate.join(',') } : {}) })}` : null;
  const [raw, error] = useData<Row>(path, every);
  const data = Array.isArray(raw?.bars) ? raw : null;   // anything else is not chart data: show nothing rather than fail
  const [panel, setPanel] = useState<'' | 'studies' | 'trades' | 'decision'>('');
  // 0.87.0 Decision indicator: the recipe replayed by the server on this chart's source; refreshed with the chart.
  const di: DecisionInd = { ...DECISION_DEFAULT, on: false, ...(pane.decision ?? {}) };
  const setDi = (p: Partial<DecisionInd>) => onPane({ ...pane, decision: { ...di, ...p } });
  const [trace, setTrace] = useState<Row | null>(null), [traceErr, setTraceErr] = useState('');
  const traceKey = JSON.stringify([engine ?? {}, pane.account, pane.symbol, pane.timeframe, di.on, di.tf, di.provisional]);
  useEffect(() => {
    if (!di.on || !pane.account || !pane.symbol) { setTrace(null); return; }
    let live = true;
    const load = () => call('trading/decision/trace', 'POST', { engine: engine ?? {}, account_id: pane.account, symbol: pane.symbol,
      ...(di.tf === 'chart' ? { timeframe: pane.timeframe } : {}), provisional: di.provisional })
      .then((r: Row) => { if (live) { setTrace(r); setTraceErr(''); } }).catch((e: Error) => { if (live) setTraceErr(e.message); });
    void load();
    const t = window.setInterval(() => { if (document.visibilityState !== 'hidden') void load(); }, every);
    return () => { live = false; window.clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [traceKey, every]);
  const [barTable, setBarTable] = useState(false);
  const [iq, setIq] = useState('');
  const [tool, setTool] = useState<Drawing['type'] | ''>(''), [colour, setColour] = useState('#f5a623'), [label, setLabel] = useState('');
  const [pending, setPending] = useState<{ t: number; p: string } | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [failed, setFailed] = useState('');
  const [, redraw] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const api = useRef<{ chart: IChartApi; main: ISeriesApi<any>; vol?: ISeriesApi<any>; lines: Map<string, ISeriesApi<any>>;
    markers?: ISeriesMarkersPluginApi<Time>; priceLines: any[]; fitted: boolean } | null>(null);
  // the library draws times as UTC; 0.86.0: shifted to the platform's zone (the same as every table), not the computer's
  const shift = (t: number) => utc ? t : t + zoneOffsetMin(t * 1000, zone) * 60;
  const unshift = (t: number) => utc ? t : t - zoneOffsetMin(t * 1000, zone) * 60;
  const bars: Row[] = useMemo(() => [...(data?.bars ?? []), ...(data?.forming ? [{ ...data.forming, forming: true }] : [])], [data]);
  const times = useMemo(() => bars.map(b => sec(b.t)), [bars]);
  const digits = digitsOf(bars.at(-1)?.c);
  const now = useRef({ bars, times }); now.current = { bars, times };   // chart callbacks outlive renders: they read the current bars here
  const barAt = (t: number) => { const ts = now.current.times; let lo = 0, hi = ts.length - 1, at = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (ts[m] <= t) { at = m; lo = m + 1; } else hi = m - 1; } return at; };
  const structure = JSON.stringify([pane.style, pane.volume, pane.grid, pane.studies, utc]);

  // Build the chart when its structure changes; data is applied by the next effect.
  useEffect(() => {
    if (!box.current) return;
    let chart: IChartApi;
    // The library needs a real browser (canvas, matchMedia); without one the chart says so and its settings still work.
    if (typeof window.matchMedia !== 'function' || !document.createElement('canvas').getContext?.('2d')) { setFailed('no canvas'); return; }
    try {
      chart = createChart(box.current, {
        autoSize: true,
        layout: { background: { color: 'transparent' }, textColor: css('--text', '#c9d1d9'), fontSize: 11, panes: { separatorColor: css('--line', '#30363d') } },
        grid: { vertLines: { visible: pane.grid, color: css('--line', '#30363d') }, horzLines: { visible: pane.grid, color: css('--line', '#30363d') } },
        crosshair: { mode: CrosshairMode.Normal },
        rightPriceScale: { borderColor: css('--line', '#30363d') },
        timeScale: { timeVisible: true, secondsVisible: false, borderColor: css('--line', '#30363d'), rightOffset: 8 },
      });
    } catch (e) { setFailed((e as Error).message || 'no canvas'); return; }
    setFailed('');
    const up = '#26a69a', down = '#ef5350';
    const main = pane.style === 'candles' ? chart.addSeries(CandlestickSeries, { upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, borderVisible: false })
      : pane.style === 'bars' ? chart.addSeries(BarSeries, { upColor: up, downColor: down })
      : pane.style === 'area' ? chart.addSeries(AreaSeries, { lineColor: '#2962ff', topColor: 'rgba(41,98,255,.3)', bottomColor: 'rgba(41,98,255,0)' })
      : chart.addSeries(LineSeries, { color: '#2962ff', lineWidth: 2 });
    let vol: ISeriesApi<any> | undefined;
    if (pane.volume) { vol = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false });
      chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.86, bottom: 0 } }); }
    api.current = { chart, main, vol, lines: new Map(), priceLines: [], fitted: false };
    sync.peers.set(index, { chart, series: main, closeAt: t => { const i = barAt(unshift(t)); return i < 0 ? null : Number(now.current.bars[i]?.c); },
      hover: t => setHover(t == null ? null : barAt(unshift(t))) });
    const tick = () => redraw(x => x + 1);
    chart.subscribeCrosshairMove(param => {
      const t = typeof param.time === 'number' ? param.time : null;
      setHover(t == null ? null : barAt(unshift(t)));
      tick();
      if (!link.crosshair || sync.busy) return;
      sync.busy = true;
      sync.peers.forEach((p, k) => { if (k === index) return; const v = t == null ? null : p.closeAt(t);
        p.hover(t); if (t == null || v == null) p.chart.clearCrosshairPosition(); else p.chart.setCrosshairPosition(v, t as Time, p.series); });
      sync.busy = false;
    });
    chart.timeScale().subscribeVisibleLogicalRangeChange(r => {
      tick();
      if (r && r.from < 5 && api.current?.fitted && count < 5000) setExtra(x => Math.min(5000 - pane.bars, x + Math.max(500, pane.bars)));
      if (!link.time || sync.busy || !r) return;
      const range = chart.timeScale().getVisibleRange();
      if (!range) return;
      sync.busy = true;
      sync.peers.forEach((p, k) => { if (k !== index) try { p.chart.timeScale().setVisibleRange(range); } catch { /* the other chart has no bars there */ } });
      sync.busy = false;
    });
    return () => { sync.peers.delete(index); api.current = null; chart.remove(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structure, link.crosshair, link.time]);

  // Apply data: price, volume, study lines (lazily created per line), markers and position lines.
  useEffect(() => {
    const a = api.current;
    if (!a || !data) return;
    const num = (v: any) => v == null ? NaN : Number(v);
    const ts = (b: Row) => shift(sec(b.t)) as UTCTimestamp;
    a.main.applyOptions({ priceFormat: { type: 'price', precision: digits, minMove: 10 ** -digits } });
    a.main.setData(bars.map(b => pane.style === 'line' || pane.style === 'area' ? { time: ts(b), value: num(b.c) }
      : { time: ts(b), open: num(b.o), high: num(b.h), low: num(b.l), close: num(b.c) }));
    a.vol?.setData(bars.map(b => ({ time: ts(b), value: num(b.v) || 0, color: num(b.c) >= num(b.o) ? 'rgba(38,166,154,.22)' : 'rgba(239,83,80,.22)' })));
    let paneNo = 1;
    (data.studies ?? []).forEach((s: Row, si: number) => {
      const cfg = pane.studies.find(x => x.id === s.id); if (!cfg) return;
      const colour = (k: number) => k === 0 && cfg.colour ? cfg.colour : PALETTE[(si * 3 + k) % PALETTE.length];
      const own = s.lines.filter((l: Row) => l.pane === 'own' && !AUX.has(l.name));
      const myPane = (cfg.lines && own.length) || cfg.score ? paneNo++ : 0;
      const put = (key: string, values: (number | null)[], opts: object, paneIndex: number, hist = false) => {
        let ser = a.lines.get(key);
        if (!ser) { ser = a.chart.addSeries(hist ? HistogramSeries : LineSeries, { lineWidth: 1, priceLineVisible: false, lastValueVisible: true, ...opts }, paneIndex); a.lines.set(key, ser); }
        ser.setData(bars.slice(0, values.length).map((b, i) => values[i] == null ? { time: ts(b) } : { time: ts(b), value: values[i] }));
      };
      if (cfg.lines) s.lines.forEach((l: Row, k: number) => {
        if (l.pane === 'price') put(`${s.id}:${l.name}`, l.values, { color: colour(k), title: l.name }, 0);
        else if (!AUX.has(l.name)) put(`${s.id}:${l.name}`, l.values, { color: colour(k), title: l.name }, myPane, l.name === 'histogram');
      });
      if (cfg.score) put(`${s.id}:score`, s.score, { color: colour(2), title: `${s.label} score`, lineWidth: 2 }, myPane);
    });
    // Markers: snapped to the bar that contains the event (market time of the bar).
    const ev = data.events ?? {}, m = pane.markers, marks: SeriesMarker<Time>[] = [];
    const at = (iso: string) => { const i = barAt(sec(iso)); return i < 0 ? null : ts(bars[i]); };
    const push = (iso: string, mk: Omit<SeriesMarker<Time>, 'time'>) => { const t = at(iso); if (t != null) marks.push({ ...mk, time: t } as SeriesMarker<Time>); };
    // 0.80.0: small marks without text by default (MT5 arrows); the detail is in the data window. Refused and rejected
    // ones only when asked: they are what did NOT happen and crowd the chart.
    // 0.86.0: by default only the runs on this chart's timeframe; refused / rejected orders hidden like other refusals;
    // labels dropped when they would overlap (more than 60 marks) — the data window still has every detail.
    const tfOf = new Map((data.deployments ?? []).map((d: Row) => [d.id, d.timeframe]));
    const mine = (e: Row) => m.any_tf || !e.deployment_id || !tfOf.get(e.deployment_id) || tfOf.get(e.deployment_id) === pane.timeframe;
    const ok = (o: Row) => m.refused || !['REJECTED', 'CANCELLED', 'EXPIRED'].includes(o.state);
    const many = ['signals', 'decisions', 'orders', 'fills'].reduce((n, k) => n + (m[k as 'signals'] ? (ev[k] ?? []).filter(mine).length : 0), 0) > 60;
    const lab = (t: string) => m.labels && !many ? t : '';
    if (m.signals) (ev.signals ?? []).filter((s: Row) => mine(s) && (m.refused || s.state !== 'REJECTED')).forEach((s: Row) => push(s.at, s.side === 'BUY' ? { position: 'belowBar', shape: 'arrowUp', size: 0.7, color: s.state === 'REJECTED' ? '#7fbfb9' : '#26a69a', text: lab(`${s.strategy ?? 'signal'} ${s.strength}`) }
      : s.side === 'SELL' ? { position: 'aboveBar', shape: 'arrowDown', size: 0.7, color: s.state === 'REJECTED' ? '#e9a19f' : '#ef5350', text: lab(`${s.strategy ?? 'signal'} ${s.strength}`) }
      : { position: 'aboveBar', shape: 'circle', size: 0.5, color: '#9e9e9e', text: lab(`${s.strategy ?? ''} flat`) }));
    if (m.decisions) (ev.decisions ?? []).filter((d: Row) => mine(d) && (m.refused || d.outcome === 'ORDERED')).forEach((d: Row) => push(d.at, { position: d.target === 'SHORT' ? 'aboveBar' : 'belowBar', shape: 'circle', size: 0.4,
      color: d.outcome === 'ORDERED' ? '#2962ff' : d.outcome === 'REFUSED' ? '#ff9800' : '#9e9e9e', text: lab(d.outcome === 'ORDERED' ? '' : d.outcome.toLowerCase().replace('_', ' ')) }));
    if (m.orders) (ev.orders ?? []).filter((o: Row) => mine(o) && ok(o)).forEach((o: Row) => push(o.at, { position: o.side === 'BUY' ? 'belowBar' : 'aboveBar', shape: 'square', size: 0.4, color: '#90a4ae',
      text: lab(`${o.side.toLowerCase()} ${qty(o.quantity)} ${o.state.toLowerCase()}`) }));
    // 0.83.0: any strategy simulated on these bars (Strategy Tester style): hollow-looking violet marks, labelled "sim".
    (data.simulated ?? []).forEach((o: Row, k: number) => (o.marks ?? []).forEach((mk: Row) => push(mk.at, { position: mk.side === 'SELL' ? 'aboveBar' : 'belowBar',
      shape: mk.side === 'BUY' ? 'arrowUp' : mk.side === 'SELL' ? 'arrowDown' : 'circle', size: 0.6, color: SIM[k % SIM.length],
      text: lab(`${o.code} sim ${mk.side.toLowerCase()}`) })));
    if (m.fills) (ev.fills ?? []).filter(mine).forEach((f: Row) => push(f.at, { position: 'atPriceMiddle', price: num(f.price), shape: f.side === 'BUY' ? 'arrowUp' : 'arrowDown', size: 0.8,
      color: f.side === 'BUY' ? '#00e676' : '#ff5252', text: lab(`${f.side === 'BUY' ? 'B' : 'S'} ${qty(f.quantity)} @ ${px(f.price, digits)}`) } as any));
    marks.sort((x, y) => Number(x.time) - Number(y.time));
    if (!a.markers) a.markers = createSeriesMarkers(a.main, marks); else a.markers.setMarkers(marks);
    a.priceLines.forEach(l => a.main.removePriceLine(l)); a.priceLines = [];
    const line = (price: any, color: string, title: string, style = LineStyle.Dashed) => { if (price != null && Number.isFinite(num(price))) a.priceLines.push(a.main.createPriceLine({ price: num(price), color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title })); };
    if (m.positions) (ev.positions ?? []).forEach((p: Row) => { const tag = `${p.mode === 'PAPER' ? 'P' : 'B'} ${qty(p.quantity)}`;   // short: the axis label is narrow
      line(p.avg_price, '#2962ff', tag); line(p.stop_loss, '#ef5350', `SL ${tag}`, LineStyle.Dotted); line(p.take_profit, '#26a69a', `TP ${tag}`, LineStyle.Dotted); });
    if (data.quote?.ask) line(data.quote.ask, '#ef9a9a', 'Ask', LineStyle.Solid);
    // 0.88.0 option chain levels of the underlying (newest read within 30 min; never on an option contract's own chart)
    const oc = data.oc;
    if (m.oc !== false && oc && !oc.stale && oc.levels) { const L = oc.levels;
      line(L.call_wall, '#ef5350', 'Call wall', LineStyle.Solid); line(L.put_wall, '#26a69a', 'Put wall', LineStyle.Solid);
      line(L.gamma_flip, '#ffb300', 'γ flip'); line(L.max_pain, '#9e9e9e', 'Max pain', LineStyle.Dotted);
      line(L.range_high, '#7e57c2', 'Range ↑', LineStyle.SparseDotted); line(L.range_low, '#7e57c2', 'Range ↓', LineStyle.SparseDotted); }
    if (!a.fitted && bars.length) { a.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, bars.length - 150), to: bars.length + 5 }); a.fitted = true; }
    redraw(x => x + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, structure, pane.markers]);

  // 0.87.0 Decision indicator: the score in its own pane and the current plan's prices on the axis.
  const planLines = useRef<any[]>([]);
  useEffect(() => {
    const a = api.current; if (!a) return;
    planLines.current.forEach(l => { try { a.main.removePriceLine(l); } catch { /* the series was rebuilt */ } }); planLines.current = [];
    const key = 'decision:score';
    const old = a.lines.get(key);
    if (!di.on || !di.score || !trace) { if (old) { a.chart.removeSeries(old); a.lines.delete(key); } }
    else {
      let ser = old;
      if (!ser) { ser = a.chart.addSeries(LineSeries, { color: '#ffb300', lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: 'decision score' }, a.chart.panes().length); a.lines.set(key, ser); }
      const by = new Map((trace.scores ?? []).map((x: Row) => [sec(x.t), x.score]));
      ser.setData(bars.filter(b => !b.forming).map(b => { const v = by.get(sec(b.t)); return v == null ? { time: shift(sec(b.t)) as UTCTimestamp } : { time: shift(sec(b.t)) as UTCTimestamp, value: Number(v) }; }));
    }
    if (di.on && di.plan && trace) {
      const cur = di.provisional && trace.provisional?.plan && trace.provisional.decision !== 'WAIT' ? trace.provisional : trace.confirmed;
      const open = (trace.trades ?? []).find((t: Row) => t.outcome === 'OPEN' || t.outcome === 'WAITING');
      const pl = open ?? (cur?.decision !== 'WAIT' ? cur?.plan : null);
      if (pl) {
        const tag = open ? 'open' : cur === trace.provisional ? 'prov.' : 'now';
        const ln = (price: any, color: string, title: string, style: LineStyle) => { const v = Number(price); if (Number.isFinite(v)) planLines.current.push(a.main.createPriceLine({ price: v, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title })); };
        const st = tag === 'prov.' ? LineStyle.Dashed : LineStyle.Solid;
        ln(pl.entry, '#42a5f5', `Entry ${tag}`, st); ln(pl.stop, '#ef5350', 'SL', st); ln(pl.target1, '#26a69a', 'T1', st); ln(pl.target2, '#26a69a', 'T2', LineStyle.Dotted);
      }
    }
    redraw(x => x + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trace, di.on, di.score, di.plan, di.provisional, structure, data]);

  // Drawing tools: a click on the chart sets the points; prices are kept as decimal text.
  useEffect(() => {
    const a = api.current; if (!a || !tool) return;
    const click = (param: any) => {
      if (typeof param.time !== 'number' || !param.point) return;
      const price = a.main.coordinateToPrice(param.point.y); if (price == null) return;
      const pt = { t: unshift(param.time), p: Number(price).toFixed(digits) };
      const add = (points: { t: number; p: string }[]) => { onPane({ ...pane, drawings: [...pane.drawings, { id: newId(), type: tool, points, colour, text: tool === 'text' ? label || 'Note' : '' }] }); setPending(null); };
      if (tool === 'hline' || tool === 'vline' || tool === 'text') add([pt]);
      else if (!pending) setPending(pt); else add([pending, pt]);
    };
    a.chart.subscribeClick(click);
    return () => a.chart.unsubscribeClick(click);
  }, [tool, pending, pane, colour, label, digits, structure]);

  const a = api.current, w = box.current?.clientWidth ?? 0, h = box.current?.clientHeight ?? 0;
  const X = (t: number) => a?.chart.timeScale().timeToCoordinate(shift(t) as Time) ?? null;   // drawing points are bar times
  const Y = (p: string) => a?.main.priceToCoordinate(Number(p)) ?? null;
  const drawn = !a ? null : pane.drawings.map(d => {
    const [p1, p2] = d.points, x1 = X(p1.t), y1 = Y(p1.p), x2 = p2 ? X(p2.t) : null, y2 = p2 ? Y(p2.p) : null, c = d.colour;
    if (d.type === 'hline') return y1 == null ? null : <line key={d.id} x1={0} x2={w} y1={y1} y2={y1} stroke={c} />;
    if (d.type === 'vline') return x1 == null ? null : <line key={d.id} x1={x1} x2={x1} y1={0} y2={h} stroke={c} />;
    if (d.type === 'text') return x1 == null || y1 == null ? null : <text key={d.id} x={x1} y={y1} fill={c} fontSize={12}>{d.text}</text>;
    if (x1 == null || y1 == null || x2 == null || y2 == null) return null;
    if (d.type === 'rect') return <rect key={d.id} x={Math.min(x1, x2)} y={Math.min(y1, y2)} width={Math.abs(x2 - x1)} height={Math.abs(y2 - y1)} stroke={c} fill={c} fillOpacity={0.12} />;
    if (d.type === 'ray' && x2 !== x1) { const k = (y2 - y1) / (x2 - x1), xe = x2 > x1 ? w : 0; return <line key={d.id} x1={x1} y1={y1} x2={xe} y2={y1 + k * (xe - x1)} stroke={c} />; }
    return <line key={d.id} x1={x1} y1={y1} x2={x2} y2={y2} stroke={c} />;
  });
  // 0.87.0 Decision indicator: risk (entry→stop, red) and reward (entry→target 2, green) boxes from the entry bar to the bar
  // that ended it; entry / T1 lines; a label with side, score and R:R; the outcome at the end. Open ones reach the last bar.
  const xAt = (iso?: string | null) => { if (!iso) return null; const i = barAt(sec(iso)); return i < 0 ? null : X(times[i]); };
  const plotW = a ? a.chart.timeScale().width() : w;   // the bars' area: boxes never run over the price axis
  const lastX0 = times.length ? X(times[times.length - 1]) : null;
  const lastX = lastX0 == null ? null : Math.min(lastX0, plotW - 70);
  const OUT: Record<string, [string, string]> = { TARGET2: ['✓ T2', '#26a69a'], STOP: ['✗ SL', '#ef5350'], EXPIRED: ['⌛', '#9e9e9e'], NOT_FILLED: ['∅', '#9e9e9e'], OPEN: ['● open', '#42a5f5'], WAITING: ['… limit', '#42a5f5'] };
  const decisionSvg = !a || !di.on || !trace ? null : (trace.trades ?? []).slice(-Math.max(1, di.last)).map((t: Row, k: number) => {
    const x1 = xAt(t.at), x2 = t.exit_at ? xAt(t.exit_at) : lastX0 != null ? Math.min(lastX0 + 24, plotW - 4) : null;
    const ye = Y(t.entry), ys = Y(t.stop), y1 = Y(t.target1), y2 = Y(t.target2);
    if (x1 == null || x2 == null || ye == null || ys == null || y2 == null) return null;
    const wd = Math.max(4, x2 - x1), buy = t.side === 'BUY', [otext, ocol] = OUT[t.outcome] ?? ['', '#9e9e9e'];
    return <g key={`d${k}`} className="wc-dec" aria-label={`${t.side} at ${t.entry}: ${String(t.outcome).toLowerCase()}`}>
      {di.boxes && <><rect x={x1} width={wd} y={Math.min(ye, ys)} height={Math.abs(ys - ye)} fill="#ef5350" fillOpacity={0.14} />
        <rect x={x1} width={wd} y={Math.min(ye, y2)} height={Math.abs(y2 - ye)} fill="#26a69a" fillOpacity={0.14} /></>}
      <line x1={x1} x2={x1 + wd} y1={ye} y2={ye} stroke="#42a5f5" strokeWidth={1.2} />
      {y1 != null && <line x1={x1} x2={x1 + wd} y1={y1} y2={y1} stroke="#26a69a" strokeDasharray="3 3" />}
      <line x1={x1} x2={x1 + wd} y1={ys} y2={ys} stroke="#ef5350" strokeWidth={1} />
      <path d={buy ? `M${x1},${ye + 12} l-5,8 h10 z` : `M${x1},${ye - 12} l-5,-8 h10 z`} fill={buy ? '#26a69a' : '#ef5350'} />
      {di.labels && <text x={x1 + 3} y={buy ? ys + 12 : ys - 4} fontSize={11} fill={buy ? '#26a69a' : '#ef5350'}>{t.side} {t.score} · R:R {t.rr}</text>}
      {di.outcomes && otext && <text x={x1 + wd + 3} y={(t.exit_price ? Y(t.exit_price) : ye) ?? ye} fontSize={11} fill={ocol}>{otext}{t.outcome !== 'OPEN' && t.outcome !== 'WAITING' && t.outcome !== 'NOT_FILLED' ? ` ${t.r > 0 ? '+' : ''}${t.r}R` : ''}</text>}
    </g>; });
  const prov = a && di.on && di.provisional && trace?.provisional?.plan && trace.provisional.decision !== 'WAIT' && lastX != null ? trace.provisional : null;
  const provSvg = prov && (() => { const pl = prov.plan, ye = Y(pl.entry), ys = Y(pl.stop), y2 = Y(pl.target2); if (ye == null || ys == null || y2 == null) return null;
    const x1 = lastX! + 6, wd = 60; return <g className="wc-dec prov" aria-label={`Provisional ${prov.decision}`}>
      <rect x={x1} width={wd} y={Math.min(ye, ys)} height={Math.abs(ys - ye)} fill="none" stroke="#ef5350" strokeDasharray="4 3" />
      <rect x={x1} width={wd} y={Math.min(ye, y2)} height={Math.abs(y2 - ye)} fill="none" stroke="#26a69a" strokeDasharray="4 3" />
      <text x={x1} y={Math.min(ye, ys, y2) - 4} fontSize={11} fill="#ffb300">{prov.decision} {prov.score} provisional</text></g>; })();
  const sources: Row[] = (plans?.items ?? []).filter((p: Row) => p.status !== 'ARCHIVED');
  // 0.95.0 repair: before the fix the picker cut 'NSE_INDEX|Nifty 50' to 'NSE_INDEX'; a saved cut symbol finds its full name again
  const cut = pane.account && pane.symbol && !pane.symbol.includes('|') && !sources.some(x => x.account_id === pane.account && x.broker_symbol === pane.symbol)
    ? sources.filter(x => x.account_id === pane.account && String(x.broker_symbol).startsWith(`${pane.symbol}|`)) : [];
  useEffect(() => { if (cut.length === 1) onPane({ ...pane, symbol: cut[0].broker_symbol }); }, [cut.length === 1 ? cut[0].broker_symbol : '']);   // eslint-disable-line react-hooks/exhaustive-deps
  const hb = hover != null && hover >= 0 ? bars[hover] : bars.at(-1);
  const hi = hover != null && hover >= 0 ? hover : bars.length - 1;
  const evAt = (list: Row[] = []) => hb ? list.filter(e => barAt(sec(e.at)) === hi) : [];
  const kinds: Row[] = catalogue?.items ?? [];
  const setStudy = (id: string, s: Partial<Study>) => onPane({ ...pane, studies: pane.studies.map(x => x.id === id ? { ...x, ...s } : x) });
  const zoom = (k: number) => { const ts = a?.chart.timeScale(); if (!ts) return; const bs = ts.options().barSpacing ?? 6; ts.applyOptions({ barSpacing: Math.max(1, Math.min(60, bs * k)) }); };
  return <div className="wc-chart">
    <header className="wc-head">
      <select className="wc-sym" aria-label={`Chart ${index + 1} source`} title="Symbol" disabled={disabled} value={pane.account && pane.symbol ? `${pane.account}|${pane.symbol}` : ''}
        onChange={e => { const v = e.target.value, i = v.indexOf('|');   // 0.95.0: the account id has no '|'; Upstox symbols do (NSE_INDEX|Nifty 50)
          setExtra(0); onPane({ ...pane, account: i < 0 ? null : v.slice(0, i) || null, symbol: i < 0 ? '' : v.slice(i + 1) }); }}>
        <option value="">Choose a symbol…</option>
        {pane.account && pane.symbol && !sources.some(s => s.account_id === pane.account && s.broker_symbol === pane.symbol) && <option value={`${pane.account}|${pane.symbol}`}>{pane.symbol}</option>}
        {sources.map(s => <option key={s.id} value={`${s.account_id}|${s.broker_symbol}`}>{s.broker_symbol} · {s.account_name || s.account_code}</option>)}
      </select>
      <span role="group" aria-label={`Chart ${index + 1} timeframe`} className="seg wc-tf">{TFS.map(t =>
        <button key={t} type="button" title={`Period ${t}`} aria-pressed={pane.timeframe === t} disabled={disabled} onClick={() => { setExtra(0); onPane({ ...pane, timeframe: t }); }}>{t}</button>)}</span>
      <span role="group" aria-label={`Chart ${index + 1} style`} className="seg">{STYLES.map(([v, l, icon]) =>
        <button key={v} type="button" className="icon-btn" title={l} aria-label={l} aria-pressed={pane.style === v} disabled={disabled} onClick={() => onPane({ ...pane, style: v })}><Icon name={icon} /></button>)}</span>
      <span className="seg">
        <button type="button" className="icon-btn" aria-label="Zoom in" title="Zoom in (+)" onClick={() => zoom(1.25)}><Icon name="zoomIn" /></button>
        <button type="button" className="icon-btn" aria-label="Zoom out" title="Zoom out (−)" onClick={() => zoom(0.8)}><Icon name="zoomOut" /></button>
        <button type="button" className="icon-btn" aria-label="Fit" title="Show all loaded bars" onClick={() => a?.chart.timeScale().fitContent()}><Icon name="fit" /></button>
        <button type="button" className="icon-btn" aria-label="Now" title="Scroll to the newest bar" onClick={() => a?.chart.timeScale().scrollToRealTime()}><Icon name="now" /></button></span>
      <button type="button" className="tb-btn" aria-label={`Indicators (${pane.studies.length})`} title="Indicators: add, change, remove" aria-pressed={panel === 'studies'}
        onClick={() => setPanel(panel === 'studies' ? '' : 'studies')}><Icon name="indicators" /> Indicators{pane.studies.length ? <span className="badge">{pane.studies.length}</span> : null}</button>
      <button type="button" className="tb-btn" aria-label="Signals & trades" title="Signals, decisions, orders, fills, positions and the strategies shown" aria-pressed={panel === 'trades'}
        onClick={() => setPanel(panel === 'trades' ? '' : 'trades')}><Icon name="trades" /> Trades{pane.deployments.length ? <span className="badge">{pane.deployments.length}</span> : null}</button>
      <button type="button" className="tb-btn" aria-label="Decision indicator" title="Decision indicator: the decision recipe on every bar — entry, stop and targets drawn automatically, with how each ended"
        aria-pressed={panel === 'decision'} onClick={() => setPanel(panel === 'decision' ? '' : 'decision')}><Icon name="trade" /> Decision{di.on ? <span className="badge">on</span> : null}</button>
      <span role="group" aria-label={`Chart ${index + 1} drawing tool`} className="seg">{TOOLS.map(([t, l, icon]) =>
        <button key={l} type="button" className="icon-btn" title={l} aria-label={l} aria-pressed={tool === t} disabled={disabled && !!t} onClick={() => { setTool(t); setPending(null); }}><Icon name={icon} /></button>)}</span>
      <Drop title={`Drawings (${pane.drawings.length})`} align="right" label={<><Icon name="drawings" />{pane.drawings.length ? <span className="badge">{pane.drawings.length}</span> : null}</>}>
        <div className="drop-menu" aria-label="Drawings">
          <label className="dk-radio">Colour <input type="color" aria-label="Drawing colour" value={colour} onChange={e => setColour(e.target.value)} /></label>
          <label className="dk-radio">Text <input aria-label="Drawing text" maxLength={120} value={label} placeholder="for the Text tool" onChange={e => setLabel(e.target.value)} /></label>
          <div className="drop-cap">Objects on this chart</div>
          {pane.drawings.map(d => <div key={d.id} className="drop-row"><span style={{ color: d.colour }}>■</span> {d.type}{d.text ? ` "${d.text}"` : ''} · {d.points.map(p => p.p).join(' → ')}
            <span className="push" /><button type="button" className="icon-btn" aria-label={`Delete ${d.type}`} disabled={disabled} onClick={() => onPane({ ...pane, drawings: pane.drawings.filter(x => x.id !== d.id) })}><Icon name="close" size={12} /></button></div>)}
          {pane.drawings.length > 0 ? <button type="button" disabled={disabled} onClick={() => onPane({ ...pane, drawings: [] })}>Delete all drawings</button> : <small className="cfg-note">None. Pick a tool, then click the chart: one click for a line or text, two for a trend line, ray or rectangle.</small>}
        </div></Drop>
      <span className="push" />
      <span className="seg">
        <button type="button" className="icon-btn" aria-label="Show labels" title="Labels on the markers" aria-pressed={!!pane.markers.labels} disabled={disabled} onClick={() => onPane({ ...pane, markers: { ...pane.markers, labels: !pane.markers.labels } })}><Icon name="labels" /></button>
        <button type="button" className="icon-btn" aria-label="Show data window" title="Data window" aria-pressed={pane.data_window} disabled={disabled} onClick={() => onPane({ ...pane, data_window: !pane.data_window })}><Icon name="data" /></button>
        <button type="button" className="icon-btn" aria-label="Volume" title="Volumes" aria-pressed={pane.volume} disabled={disabled} onClick={() => onPane({ ...pane, volume: !pane.volume })}><Icon name="volume" /></button>
        <button type="button" className="icon-btn" aria-label="Grid" title="Grid" aria-pressed={pane.grid} disabled={disabled} onClick={() => onPane({ ...pane, grid: !pane.grid })}><Icon name="grid" /></button>
        <button type="button" className="icon-btn" aria-label="One-click trading" title="One-Click Trading panel: SELL at bid, BUY at ask; opens the order ticket to confirm" aria-pressed={oneClick} onClick={() => setOneClick(v => !v)}><Icon name="trade" /></button>
        {onMax && <button type="button" className="icon-btn" aria-label={maximized ? 'Restore' : 'Maximize'} title={maximized ? 'Show all charts' : 'Maximize this chart'} onClick={onMax}><Icon name={maximized ? 'restore' : 'maximize'} /></button>}</span>
    </header>
    {panel === 'trades' && <FloatWin title={`Signals & trades · ${pane.symbol || 'chart'} ${pane.timeframe}`} width={760} onClose={() => setPanel('')}
      footer={<><small>{pane.deployments.length ? `${pane.deployments.length} strateg${pane.deployments.length === 1 ? 'y' : 'ies'} shown` : 'All strategies shown'} · markers are small and silent unless labels are on; hover or the data window gives the detail</small><span className="push" /><button type="button" className="primary" onClick={() => setPanel('')}>Done</button></>}>
      <div className="wc-ind" aria-label="Signals and trades">
        <section><div className="drop-cap">Show on the chart</div>
          {([['signals', 'Signals', 'Strategy decisions BUY / SELL / FLAT (arrows)'], ['decisions', 'Decisions', 'What the desk did with each signal (dots)'], ['orders', 'Orders', 'Orders sent (squares)'],
            ['fills', 'Fills', 'Executions at their price (arrows on the price)'], ['positions', 'Open positions', 'Entry, stop and target lines']] as const).map(([k, l, n]) =>
            <label key={k} className={`dd-card ${pane.markers[k] ? 'on' : ''}`}><input type="checkbox" disabled={disabled} checked={pane.markers[k]} onChange={e => onPane({ ...pane, markers: { ...pane.markers, [k]: e.target.checked } })} />
              <b>{l} <span className="badge">{(data?.events?.[k] ?? []).length}</span></b><small>{n}</small></label>)}
          <label className={`dd-card ${pane.markers.oc !== false ? 'on' : ''}`}><input type="checkbox" disabled={disabled} checked={pane.markers.oc !== false} onChange={e => onPane({ ...pane, markers: { ...pane.markers, oc: e.target.checked } })} />
            <b>Option chain levels {data?.oc?.underlying && <span className="badge">{data.oc.stale ? 'no fresh read' : data.oc.underlying}</span>}</b><small>Call and put walls, gamma flip, max pain and the straddle range of the underlying (Option chain screen)</small></label>
          <div className="drop-cap">Options</div>
          <label className="dk-radio wc-opt"><input type="checkbox" disabled={disabled} checked={!!pane.markers.any_tf} onChange={e => onPane({ ...pane, markers: { ...pane.markers, any_tf: e.target.checked } })} /><span>Runs on other timeframes too <small>(off: only runs on {pane.timeframe})</small></span></label>
          <label className="dk-radio wc-opt"><input type="checkbox" disabled={disabled} checked={!!pane.markers.refused} onChange={e => onPane({ ...pane, markers: { ...pane.markers, refused: e.target.checked } })} /><span>Refused and rejected too</span></label>
          <label className="dk-radio wc-opt"><input type="checkbox" disabled={disabled} checked={!!pane.markers.labels} onChange={e => onPane({ ...pane, markers: { ...pane.markers, labels: e.target.checked } })} /><span>Labels on the markers <small>(dropped when more than 60 would overlap)</small></span></label>
          <label className="dk-radio wc-opt"><input type="checkbox" disabled={disabled} checked={pane.markers.all_accounts} onChange={e => onPane({ ...pane, markers: { ...pane.markers, all_accounts: e.target.checked } })} /><span>Every account <small>(off: this chart’s account only)</small></span></label>
        </section>
        <section className="wc-ind-on"><div className="drop-cap">Strategy runs on this instrument <small>(trades they really made · none ticked = all)</small></div>
          {data && !(data.deployments ?? []).length ? <small className="cfg-note">No strategy runs on this instrument yet. Simulate any strategy below.</small>
            : <ChooseList title="Runs" value={pane.deployments} onChange={ids => onPane({ ...pane, deployments: ids })}
              items={(data?.deployments ?? []).map((d: Row) => { const n = (k: string) => (data?.events?.[k] ?? []).filter((e: Row) => e.deployment_id === d.id).length;
                return { id: d.id, label: d.strategy, group: `${d.account} · ${String(d.mode).toLowerCase()}`,
                  note: `${d.timeframe ?? '?'} · ${String(d.status).toLowerCase()} · ${n('signals')} signals · ${n('fills')} fills in the ${(data?.bars ?? []).length} bars shown` }; })} />}
          <div className="drop-cap">Any strategy · simulated on these bars <small>({(pane.simulate ?? []).length}/20 · nothing is stored or sent)</small></div>
          <SimPick value={pane.simulate ?? []} disabled={disabled} onChange={ids => onPane({ ...pane, simulate: ids })} />
          {(data?.simulated ?? []).map((o: Row, k: number) => <div key={o.strategy_id} className="drop-row"><span style={{ color: SIM[k % SIM.length] }}>▲</span>
            <b>{o.code}</b> <small>{o.error ? <span className="dk-warn">{o.error}</span> : `v${o.version} ${String(o.state).toLowerCase()} · ${o.timeframe} · ${(o.marks ?? []).length} changes`}</small></div>)}
        </section></div></FloatWin>}
    {panel === 'decision' && <FloatWin title={`Decision indicator · ${pane.symbol || 'chart'} ${di.tf === 'chart' ? pane.timeframe : trace?.timeframe ?? ''}`} width={760} onClose={() => setPanel('')}
      footer={<><small>{engineName ?? 'Default recipe (market state only)'} · {trace?.gates ?? 'replayed on closed bars'}</small><span className="push" /><button type="button" className="primary" onClick={() => setPanel('')}>Done</button></>}>
      <div className="wc-ind" aria-label="Decision indicator settings">
        <section><div className="drop-cap">Show</div>
          <label className={`dd-card ${di.on ? 'on' : ''}`}><input type="checkbox" disabled={disabled} checked={di.on} onChange={e => setDi({ on: e.target.checked })} /><b>Decision indicator</b><small>Every entry the recipe makes, drawn by itself</small></label>
          {([['boxes', 'Risk / reward boxes', 'Entry → stop (red) and entry → target 2 (green)'], ['plan', 'Current plan on the price axis', 'Entry, SL, T1, T2 of the open or newest decision'],
            ['provisional', 'Provisional (forming bar)', 'Dashed; shown only, never ordered'], ['outcomes', 'Outcome at the end', '✓ target 2 · ✗ stop · ⌛ expired, with R'],
            ['labels', 'Labels', 'Side, score and reward : risk at the entry'], ['score', 'Score pane', 'The fused score −100…+100 under the chart']] as const).map(([k, l, n]) =>
            <label key={k} className="dk-radio wc-opt"><input type="checkbox" disabled={disabled || !di.on} checked={!!di[k]} onChange={e => setDi({ [k]: e.target.checked } as Partial<DecisionInd>)} /><span>{l} <small>({n})</small></span></label>)}
          <label className="dk-radio wc-opt"><span>Timeframe</span><select aria-label="Decision timeframe" disabled={disabled || !di.on} value={di.tf} onChange={e => setDi({ tf: e.target.value as DecisionInd['tf'] })}>
            <option value="chart">This chart’s ({pane.timeframe})</option><option value="recipe">The recipe’s own ({String(engine?.timeframe ?? 'H1')})</option></select></label>
          <label className="dk-radio wc-opt"><span>Entries drawn</span><select aria-label="Entries drawn" disabled={disabled || !di.on} value={di.last} onChange={e => setDi({ last: Number(e.target.value) })}>
            {[10, 30, 100, 400].map(v => <option key={v} value={v}>last {v}</option>)}</select></label>
        </section>
        <section className="wc-ind-on"><div className="drop-cap">Now</div>
          {!di.on ? <small className="cfg-note">Turn it on to replay the recipe on this chart.</small> : traceErr ? <p className="cfg-error" role="alert">{traceErr}</p> : !trace ? <small className="cfg-note">Replaying…</small> : <>
            {(['confirmed', 'provisional'] as const).map(k => { const x = trace[k]; return x ? <div key={k} className={`wc-dnow ${k}`}>
              <b>{k === 'confirmed' ? 'Last closed bar' : 'Forming bar (provisional)'}</b> <small>{fmtTime(sec(x.bar_time) * 1000, true, zone).slice(0, -3)}</small><br />
              <span className={`pill ${x.decision === 'BUY' ? 'ok' : x.decision === 'SELL' ? 'bad' : 'muted'}`}>{x.decision}</span> score {x.score ?? '—'} · agreement {x.agreement}%
              {x.plan && <><br /><small>{x.side_considered} plan: entry {px(x.plan.entry, digits)} · SL {px(x.plan.stop, digits)} · T1 {px(x.plan.target1, digits)} · T2 {px(x.plan.target2, digits)} · R:R {x.plan.rr}</small></>}</div>
              : k === 'provisional' && di.provisional ? <small key={k} className="cfg-note">No forming bar yet (no M1 bars after the last close).</small> : null; })}
            <div className="drop-cap">Replayed on {trace.bars} bars</div>
            <div className="wc-dstats">{([['Entries', trace.stats.trades], ['Reached T1', trace.stats.target1_rate == null ? '—' : `${trace.stats.target1_rate}%`], ['Won', trace.stats.win_rate == null ? '—' : `${trace.stats.win_rate}%`],
              ['Average R', trace.stats.avg_r ?? '—'], ['T2 / SL / expired', `${trace.stats.targets} / ${trace.stats.stops} / ${trace.stats.expired}`]] as [string, any][]).map(([l, v]) => <span key={l}><small>{l}</small><b>{v}</b></span>)}</div>
            <div className="dd-scroll"><table className="cfg-table wc-dlist" aria-label="Decision entries"><thead><tr><th>Entry</th><th>Side</th><th>Entry · SL · T1 · T2</th><th>Ended</th><th>R</th></tr></thead>
              <tbody>{(trace.trades ?? []).slice(-12).reverse().map((t: Row) => <tr key={t.at}><td>{fmtTime(sec(t.at) * 1000, true, zone).slice(0, -3)}</td><td className={t.side === 'BUY' ? 'ok' : 'bad'}>{t.side} {t.score}</td>
                <td className="num">{px(t.entry, digits)} · {px(t.stop, digits)} · {px(t.target1, digits)} · {px(t.target2, digits)}</td><td>{(OUT[t.outcome] ?? [t.outcome])[0]}</td><td className="num">{t.r}</td></tr>)}</tbody></table></div>
            {(trace.notes ?? []).map((nt: string) => <small key={nt} className="cfg-note">{nt}</small>)}</>}
        </section></div></FloatWin>}
    {panel === 'studies' && <FloatWin title={`Indicators · ${pane.symbol || 'chart'} ${pane.timeframe}`} width={720} onClose={() => setPanel('')}
      footer={<><small>{pane.studies.length} of 12 on this chart · calculated on the server with the strategies' own formulas, closed bars only</small><span className="push" /><button type="button" className="primary" onClick={() => setPanel('')}>Done</button></>}>
      <div className="wc-ind" aria-label="Indicators">
        <section className="wc-ind-add"><div className="cl-bar"><span className="cl-search"><Icon name="search" size={14} /><input type="search" aria-label="Search indicators" placeholder={`Search ${kinds.length} indicators…`} value={iq} onChange={e => setIq(e.target.value)} /></span></div>
          <span role="group" aria-label="Quick add" className="wc-quick">{QUICK.map(([k, short]) => { const hit = kinds.find(x => String(x.kind).startsWith(k)); return hit ? <button key={k} type="button"
            title={`Add ${hit.label}`} disabled={disabled || pane.studies.length >= 12} onClick={() => onPane({ ...pane, studies: [...pane.studies, { id: newId(), kind: hit.kind, params: { ...hit.defaults }, lines: true, score: false, colour: null }] })}>+ {short}</button> : null; })}</span>
          <div className="cl-list">{[...new Set(kinds.map(k => k.family))].map(f => { const list = kinds.filter(k => k.family === f && (!iq.trim() || `${k.label} ${k.kind} ${f}`.toLowerCase().includes(iq.trim().toLowerCase())));
            return list.length ? <div key={f} className="cl-group"><div className="cl-ghead">{f} <small>{list.length}</small></div>
              {list.map(k => <button key={k.kind} type="button" className="cl-add" data-kind={k.kind} disabled={disabled || pane.studies.length >= 12}
                title={k.status === 'NEEDS_DATA' ? `Needs ${k.needs.join(', ')}` : `Add ${k.label}`} onClick={() => onPane({ ...pane, studies: [...pane.studies, { id: newId(), kind: k.kind, params: { ...k.defaults }, lines: true, score: false, colour: null }] })}>
                <Icon name="plus" size={12} /> {k.no ? `${k.no}. ` : ''}{k.label}{k.status === 'NEEDS_DATA' ? <small> · needs {k.needs.join(', ')}</small> : null}</button>)}</div> : null; })}</div>
        </section>
        <section className="wc-ind-on"><div className="drop-cap">On this chart ({pane.studies.length})</div>
          {!pane.studies.length && <small className="cfg-note">None yet: pick one on the left. Lines that are prices go on the chart; the others and the score (−100…+100) get a pane of their own.</small>}
          {pane.studies.map(s => <div key={s.id} className="wc-study">
            <div className="wc-study-h"><input type="color" aria-label={`${s.kind} colour`} disabled={disabled} value={s.colour ?? PALETTE[0]} onChange={e => setStudy(s.id, { colour: e.target.value })} />
              <b>{kinds.find(k => k.kind === s.kind)?.label ?? s.kind}</b><span className="push" />
              <button type="button" className="icon-btn" aria-label={`Remove ${s.kind}`} title="Remove" disabled={disabled} onClick={() => onPane({ ...pane, studies: pane.studies.filter(x => x.id !== s.id) })}><Icon name="close" size={12} /></button></div>
            <div className="wc-study-p">{Object.entries(s.params).map(([k, v]) => <label key={k}>{k} <input aria-label={`${s.kind} ${k}`} type="number" step="any" disabled={disabled} value={v}
              onChange={e => setStudy(s.id, { params: { ...s.params, [k]: Number(e.target.value) } })} /></label>)}
              <label className="dk-radio"><input type="checkbox" disabled={disabled} checked={s.lines} onChange={e => setStudy(s.id, { lines: e.target.checked })} /> lines</label>
              <label className="dk-radio"><input type="checkbox" disabled={disabled} checked={s.score} onChange={e => setStudy(s.id, { score: e.target.checked })} /> score</label>
              {kinds.find(k => k.kind === s.kind)?.data?.includes('second') && <input aria-label={`${s.kind} second symbol`} placeholder="second symbol" size={9} disabled={disabled}
                value={s.second ?? ''} onChange={e => setStudy(s.id, { second: e.target.value.toUpperCase() || null })} />}
              {kinds.find(k => k.kind === s.kind)?.data?.includes('third') && <input aria-label={`${s.kind} third symbol`} placeholder="third symbol" size={9} disabled={disabled}
                value={s.third ?? ''} onChange={e => setStudy(s.id, { third: e.target.value.toUpperCase() || null })} />}
              {(data?.studies ?? []).find((x: Row) => x.id === s.id)?.needs?.length ? <small className="cfg-error">needs {(data!.studies.find((x: Row) => x.id === s.id).needs).join(', ')}</small> : null}</div></div>)}
        </section>
      </div></FloatWin>}
    {tool && <p className="wc-hint" role="status">{TOOLS.find(t => t[0] === tool)?.[1]}: {pending ? 'click the second point' : 'click the chart'} · <button type="button" className="link" onClick={() => { setTool(''); setPending(null); }}>stop drawing</button></p>}
    <div className={`wc-canvas${oneClick && pane.symbol ? ' oct-on' : ''}`}>
      <div ref={box} className="wc-box" aria-label={`${pane.symbol || 'empty'} ${pane.timeframe} chart`} />
      {(drawn || decisionSvg) && <svg className="wc-draw" width={w} height={h}>{decisionSvg}{provSvg}{drawn}</svg>}
      {pane.data_window && hb && <div className="wc-dw" aria-label="Data window">
        <b>{pane.symbol} · {pane.timeframe}</b> {utc ? `${new Date(sec(hb.t) * 1000).toISOString().slice(0, 16).replace('T', ' ')} UTC` : fmtTime(sec(hb.t) * 1000, true, zone).slice(0, -3)}{hb.forming ? ' · forming' : ''}<br />
        O <b>{px(hb.o, digits)}</b> H <b>{px(hb.h, digits)}</b> L <b>{px(hb.l, digits)}</b> C <b>{px(hb.c, digits)}</b>{hb.v != null ? <> V <b>{qty(hb.v)}</b></> : null}
        {(data?.studies ?? []).map((s: Row) => <div key={s.id}>{s.label}: {s.lines.filter((l: Row) => l.values[hi] != null).map((l: Row) => `${l.name} ${l.values[hi]}`).join(' · ')}
          {s.score[hi] != null ? ` · score ${s.score[hi]}` : ''}</div>)}
        {evAt(data?.events?.signals).map((s: Row) => <div key={s.id}>Signal {s.side} {s.strength} · {s.strategy} · {String(s.state).toLowerCase()}</div>)}
        {evAt(data?.events?.decisions).map((d: Row) => <div key={d.id}>Decision {d.target} · {String(d.outcome).toLowerCase()} · {d.strategy}</div>)}
        {evAt(data?.events?.fills).map((f: Row) => <div key={f.id}>Fill {f.side} {qty(f.quantity)} @ {px(f.price, digits)} · {f.account}</div>)}
        {di.on && (trace?.trades ?? []).filter((t: Row) => barAt(sec(t.at)) === hi).map((t: Row) => <div key={`dt${t.at}`}>Decision {t.side} {t.score} · entry {px(t.entry, digits)} SL {px(t.stop, digits)} T1 {px(t.target1, digits)} T2 {px(t.target2, digits)} · {String(t.outcome).toLowerCase()} {t.r}R</div>)}
      </div>}
      {!pane.data_window && hb && <div className="wc-legend" aria-label="Legend">{pane.symbol} · {pane.timeframe} O {px(hb.o, digits)} H {px(hb.h, digits)} L {px(hb.l, digits)} C {px(hb.c, digits)}
        {pane.studies.map((st, i) => <span key={st.id} style={{ color: st.colour ?? PALETTE[(i * 3) % PALETTE.length] }}> · {kinds.find(k => k.kind === st.kind)?.label ?? st.kind}({Object.values(st.params).join(',')})</span>)}</div>}
      {oneClick && pane.symbol && <div className="wc-oct" role="group" aria-label="One-click trading">
        <button type="button" className="oct-sell" title="Sell at bid: opens the ticket to confirm" onClick={() => setTicket('SELL')}><small>SELL</small><b>{data?.quote ? px(data.quote.bid, digits) : '—'}</b></button>
        <input aria-label="Lots" title="Volume (lots)" inputMode="decimal" value={lots} onChange={e => setLots(e.target.value.replace(/[^0-9.]/g, ''))} />
        <button type="button" className="oct-buy" title="Buy at ask: opens the ticket to confirm" onClick={() => setTicket('BUY')}><small>BUY</small><b>{data?.quote ? px(data.quote.ask, digits) : '—'}</b></button></div>}
      {!path && <p className="wc-empty">Choose a symbol to chart.</p>}
      {failed && <p className="wc-empty">Chart drawing is not available in this browser ({failed}). Settings still apply.</p>}
    </div>
    {!!data?.bars.length && <details className="wc-prices" onToggle={event => setBarTable(event.currentTarget.open)}>
      <summary>{pane.symbol} {pane.timeframe} recent closed bars</summary>
      {barTable && <div className="cfg-scroll" role="region" aria-label={`${pane.symbol} ${pane.timeframe} bar data`} tabIndex={0}>
        <table className="cfg-table compact">
          <thead><tr><th scope="col">Time ({zone ? 'IST' : 'UTC'})</th><th scope="col">Open</th><th scope="col">High</th><th scope="col">Low</th><th scope="col">Close</th><th scope="col">Volume</th></tr></thead>
          <tbody>{data.bars.slice(-20).reverse().map((bar: Row) => <tr key={bar.t}>
            <th scope="row"><time dateTime={bar.t}>{zone ? fmtTime(bar.t, true, zone) : String(bar.t).replace('T', ' ').replace(/Z$/, '')}</time></th>
            <td>{px(bar.o, digits)}</td><td>{px(bar.h, digits)}</td><td>{px(bar.l, digits)}</td><td>{px(bar.c, digits)}</td><td>{bar.v == null ? '—' : qty(bar.v)}</td>
          </tr>)}</tbody>
        </table>
      </div>}
    </details>}
    {ticket && <FloatWin title={`New order · ${pane.symbol} · ${ticket}`} width={620} onClose={() => setTicket(null)}>
      <ExecutePanel preset={{ symbol: pane.symbol, account_id: pane.account, side: ticket, quantity: lots || null, reason: `One-click from the ${pane.symbol} ${pane.timeframe} chart` }}
        title={`Execute · ${pane.symbol}`} onClose={() => setTicket(null)} /></FloatWin>}
    <footer className="wc-foot">{error ? <span role="alert" className="cfg-error">{error}</span>
      : data ? <>{data.bars.length} bars{count < 5000 ? ' · scroll left for older' : ''} · bars from {String(data.source).toLowerCase().replace(/_/g, ' ')}
        {data.quote ? ` · bid ${px(data.quote.bid, digits)} ask ${px(data.quote.ask, digits)}` : ''}</> : path ? 'Loading…' : ''}</footer>
  </div>;
}
