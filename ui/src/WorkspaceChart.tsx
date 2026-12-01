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
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AreaSeries, BarSeries, CandlestickSeries, createChart, createSeriesMarkers, CrosshairMode, HistogramSeries, LineSeries, LineStyle,
  type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type SeriesMarker, type Time, type UTCTimestamp,
} from 'lightweight-charts';
import { useData, type Row } from './StageShell';

export type Study = { id: string; kind: string; params: Record<string, number>; lines: boolean; score: boolean; colour?: string | null; second?: string | null; third?: string | null };
export type Drawing = { id: string; type: 'trend' | 'ray' | 'hline' | 'vline' | 'rect' | 'text'; points: { t: number; p: string }[]; colour: string; text: string };
export type Pane = { account: string | null; symbol: string; timeframe: string; style: 'candles' | 'bars' | 'line' | 'area'; bars: number; studies: Study[];
  markers: { signals: boolean; decisions: boolean; orders: boolean; fills: boolean; positions: boolean; all_accounts: boolean; labels?: boolean; refused?: boolean };
  deployments: string[]; drawings: Drawing[]; volume: boolean; grid: boolean; data_window: boolean };
export type ChartSettings = { visible: boolean; layout: '1' | '2' | '2v' | '3' | '4'; height: number; utc: boolean;
  link: { symbol: boolean; timeframe: boolean; crosshair: boolean; time: boolean }; charts: Pane[] };

const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const LAYOUTS: [ChartSettings['layout'], string, number, string][] = [['1', 'One chart', 1, '▢'], ['2', 'Two side by side', 2, '◫'], ['2v', 'Two stacked', 2, '⊟'], ['3', 'Three', 3, '▥'], ['4', 'Four', 4, '⊞']];
const TOOLS: [Drawing['type'] | '', string, string][] = [['', 'Cursor', '↖'], ['trend', 'Trend line', '╱'], ['ray', 'Ray', '⟋'], ['hline', 'Horizontal line', '─'], ['vline', 'Vertical line', '│'], ['rect', 'Rectangle', '▭'], ['text', 'Text', 'T']];
const STYLES: [Pane['style'], string, string][] = [['candles', 'Candles', '🕯'], ['bars', 'Bars', '┤'], ['line', 'Line', '⌇'], ['area', 'Area', '◭']];
// Quick add (MT5 "Indicators" favourites): the first catalogue formula whose kind matches, in this order.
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

export default function WorkspaceChart({ value, onChange, disabled }: { value: ChartSettings; onChange: (v: ChartSettings) => void; disabled?: boolean }) {
  const sync = useRef<Sync>({ peers: new Map(), busy: false }).current;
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
      <b>Chart</b>
      <button type="button" className="wc-ico" aria-label={value.visible ? 'Hide chart' : 'Show chart'} title={value.visible ? 'Hide chart' : 'Show chart'} aria-pressed={value.visible} onClick={() => set({ visible: !value.visible })}>{value.visible ? '▾' : '▸'}</button>
      {value.visible && <>
        <span role="group" aria-label="Chart layout" className="wc-seg">{LAYOUTS.map(([id, label, , icon]) =>
          <button key={id} type="button" className="wc-ico" title={label} aria-label={label} aria-pressed={value.layout === id} disabled={disabled} onClick={() => setLayout(id)}>{icon}</button>)}</span>
        <span className="wc-links" aria-label="Link charts" title="Link the charts: a change on one applies to all">🔗
          {([['symbol', 'Sym', 'Symbol'], ['timeframe', 'TF', 'Timeframe'], ['crosshair', '✛', 'Crosshair'], ['time', '⇔', 'Scroll & zoom']] as const).map(([k, short, long]) =>
            <label key={k} title={`Link ${long.toLowerCase()}`}><input type="checkbox" aria-label={`Link ${long.toLowerCase()}`} disabled={disabled} checked={value.link[k]}
              onChange={e => set({ link: { ...value.link, [k]: e.target.checked } })} />{short}</label>)}</span>
        <span role="group" aria-label="Chart time zone" className="wc-seg">
          <button type="button" title="Local time" aria-pressed={!value.utc} onClick={() => set({ utc: false })}>Local</button>
          <button type="button" title="UTC" aria-pressed={value.utc} onClick={() => set({ utc: true })}>UTC</button></span>
        <select aria-label="Chart height" title="Chart height" value={value.height} onChange={e => set({ height: Number(e.target.value) })}>
          {[...new Set([320, 420, 520, 680, 860, 1100, value.height])].sort((x, y) => x - y).map(h => <option key={h} value={h}>↕ {h}</option>)}</select>
      </>}
    </div>
    {value.visible && <div className={`wc-grid wc-l${value.layout}`} style={{ ['--wc-h' as string]: `${value.height}px` }}>
      {value.charts.slice(0, n).map((p, i) => <ChartView key={i} index={i} pane={p} onPane={x => setPane(i, x)} utc={value.utc}
        link={value.link} sync={sync} disabled={disabled} />)}
    </div>}
  </section>;
}

function ChartView({ index, pane, onPane, utc, link, sync, disabled }: { index: number; pane: Pane; onPane: (p: Pane) => void; utc: boolean;
  link: ChartSettings['link']; sync: Sync; disabled?: boolean }) {
  const [plans] = useData<Row>('md/plans', 120_000);
  const [catalogue] = useData<Row>('trading/signal-library/catalogue', 0);
  const [extra, setExtra] = useState(0);                 // older history loaded by scrolling left (not saved)
  const count = Math.min(5000, pane.bars + extra);
  const every = pane.timeframe === 'M1' ? 5000 : pane.timeframe === 'M5' ? 10_000 : 30_000;
  const studies = JSON.stringify(pane.studies.map(s => ({ id: s.id, kind: s.kind, params: s.params, ...(s.second ? { second: s.second } : {}), ...(s.third ? { third: s.third } : {}) })));
  const path = pane.account && pane.symbol ? `trading/chart/data?${new URLSearchParams({ account_id: pane.account, symbol: pane.symbol, timeframe: pane.timeframe,
    count: String(count), studies, all_accounts: String(pane.markers.all_accounts), deployments: pane.deployments.join(',') })}` : null;
  const [raw, error] = useData<Row>(path, every);
  const data = Array.isArray(raw?.bars) ? raw : null;   // anything else is not chart data: show nothing rather than fail
  const [panel, setPanel] = useState<'' | 'studies' | 'trades' | 'drawings'>('');
  const [tool, setTool] = useState<Drawing['type'] | ''>(''), [colour, setColour] = useState('#f5a623'), [label, setLabel] = useState('');
  const [pending, setPending] = useState<{ t: number; p: string } | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [failed, setFailed] = useState('');
  const [, redraw] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const api = useRef<{ chart: IChartApi; main: ISeriesApi<any>; vol?: ISeriesApi<any>; lines: Map<string, ISeriesApi<any>>;
    markers?: ISeriesMarkersPluginApi<Time>; priceLines: any[]; fitted: boolean } | null>(null);
  const shift = (t: number) => utc ? t : t - new Date(t * 1000).getTimezoneOffset() * 60;   // the library draws times as UTC
  const unshift = (t: number) => utc ? t : t + new Date(t * 1000).getTimezoneOffset() * 60;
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
        layout: { background: { color: 'transparent' }, textColor: css('--text', '#c9d1d9'), fontSize: 10, panes: { separatorColor: css('--line', '#30363d') } },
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
      chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } }); }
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
    a.vol?.setData(bars.map(b => ({ time: ts(b), value: num(b.v) || 0, color: num(b.c) >= num(b.o) ? 'rgba(38,166,154,.35)' : 'rgba(239,83,80,.35)' })));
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
    const lab = (t: string) => m.labels ? t : '';
    if (m.signals) (ev.signals ?? []).filter((s: Row) => m.refused || s.state !== 'REJECTED').forEach((s: Row) => push(s.at, s.side === 'BUY' ? { position: 'belowBar', shape: 'arrowUp', size: 0.7, color: s.state === 'REJECTED' ? '#7fbfb9' : '#26a69a', text: lab(`${s.strategy ?? 'signal'} ${s.strength}`) }
      : s.side === 'SELL' ? { position: 'aboveBar', shape: 'arrowDown', size: 0.7, color: s.state === 'REJECTED' ? '#e9a19f' : '#ef5350', text: lab(`${s.strategy ?? 'signal'} ${s.strength}`) }
      : { position: 'aboveBar', shape: 'circle', size: 0.5, color: '#9e9e9e', text: lab(`${s.strategy ?? ''} flat`) }));
    if (m.decisions) (ev.decisions ?? []).filter((d: Row) => m.refused || d.outcome === 'ORDERED').forEach((d: Row) => push(d.at, { position: d.target === 'SHORT' ? 'aboveBar' : 'belowBar', shape: 'circle', size: 0.4,
      color: d.outcome === 'ORDERED' ? '#2962ff' : d.outcome === 'REFUSED' ? '#ff9800' : '#9e9e9e', text: lab(d.outcome === 'ORDERED' ? '' : d.outcome.toLowerCase().replace('_', ' ')) }));
    if (m.orders) (ev.orders ?? []).forEach((o: Row) => push(o.at, { position: o.side === 'BUY' ? 'belowBar' : 'aboveBar', shape: 'square', size: 0.4, color: '#90a4ae',
      text: lab(`${o.side.toLowerCase()} ${qty(o.quantity)} ${o.state.toLowerCase()}`) }));
    if (m.fills) (ev.fills ?? []).forEach((f: Row) => push(f.at, { position: 'atPriceMiddle', price: num(f.price), shape: f.side === 'BUY' ? 'arrowUp' : 'arrowDown', size: 0.8,
      color: f.side === 'BUY' ? '#00e676' : '#ff5252', text: lab(`${f.side === 'BUY' ? 'B' : 'S'} ${qty(f.quantity)} @ ${px(f.price, digits)}`) } as any));
    marks.sort((x, y) => Number(x.time) - Number(y.time));
    if (!a.markers) a.markers = createSeriesMarkers(a.main, marks); else a.markers.setMarkers(marks);
    a.priceLines.forEach(l => a.main.removePriceLine(l)); a.priceLines = [];
    const line = (price: any, color: string, title: string, style = LineStyle.Dashed) => { if (price != null && Number.isFinite(num(price))) a.priceLines.push(a.main.createPriceLine({ price: num(price), color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title })); };
    if (m.positions) (ev.positions ?? []).forEach((p: Row) => { const tag = `${p.mode === 'PAPER' ? 'P' : 'B'} ${qty(p.quantity)}`;   // short: the axis label is narrow
      line(p.avg_price, '#2962ff', tag); line(p.stop_loss, '#ef5350', `SL ${tag}`, LineStyle.Dotted); line(p.take_profit, '#26a69a', `TP ${tag}`, LineStyle.Dotted); });
    if (data.quote?.ask) line(data.quote.ask, '#ef9a9a', 'Ask', LineStyle.Solid);
    if (!a.fitted && bars.length) { a.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, bars.length - 150), to: bars.length + 5 }); a.fitted = true; }
    redraw(x => x + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, structure, pane.markers]);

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
  const sources: Row[] = (plans?.items ?? []).filter((p: Row) => p.status !== 'ARCHIVED');
  const hb = hover != null && hover >= 0 ? bars[hover] : bars.at(-1);
  const hi = hover != null && hover >= 0 ? hover : bars.length - 1;
  const evAt = (list: Row[] = []) => hb ? list.filter(e => barAt(sec(e.at)) === hi) : [];
  const kinds: Row[] = catalogue?.items ?? [];
  const setStudy = (id: string, s: Partial<Study>) => onPane({ ...pane, studies: pane.studies.map(x => x.id === id ? { ...x, ...s } : x) });
  return <div className="wc-chart">
    <header className="wc-head">
      <select aria-label={`Chart ${index + 1} source`} disabled={disabled} value={pane.account && pane.symbol ? `${pane.account}|${pane.symbol}` : ''}
        onChange={e => { const [account, symbol] = e.target.value.split('|'); setExtra(0); onPane({ ...pane, account: account || null, symbol: symbol ?? '' }); }}>
        <option value="">Choose a symbol…</option>
        {pane.account && pane.symbol && !sources.some(s => s.account_id === pane.account && s.broker_symbol === pane.symbol) && <option value={`${pane.account}|${pane.symbol}`}>{pane.symbol}</option>}
        {sources.map(s => <option key={s.id} value={`${s.account_id}|${s.broker_symbol}`}>{s.broker_symbol} · {s.account_name || s.account_code}</option>)}
      </select>
      <span role="group" aria-label={`Chart ${index + 1} timeframe`} className="wc-seg">{TFS.map(t =>
        <button key={t} type="button" aria-pressed={pane.timeframe === t} disabled={disabled} onClick={() => { setExtra(0); onPane({ ...pane, timeframe: t }); }}>{t}</button>)}</span>
      <span role="group" aria-label={`Chart ${index + 1} style`} className="wc-seg">{STYLES.map(([v, l, icon]) =>
        <button key={v} type="button" className="wc-ico" title={l} aria-label={l} aria-pressed={pane.style === v} disabled={disabled} onClick={() => onPane({ ...pane, style: v })}>{icon}</button>)}</span>
      <span className="wc-sep" aria-hidden="true" />
      <button type="button" className="wc-ico" aria-label={`Indicators (${pane.studies.length})`} title={`Indicators (${pane.studies.length})`} aria-pressed={panel === 'studies'} onClick={() => setPanel(panel === 'studies' ? '' : 'studies')}>ƒx<sup>{pane.studies.length || ''}</sup></button>
      <button type="button" className="wc-ico" aria-label="Signals & trades" title="Signals, decisions, orders, fills, positions and the strategies shown" aria-pressed={panel === 'trades'} onClick={() => setPanel(panel === 'trades' ? '' : 'trades')}>⇅<sup>{pane.deployments.length || ''}</sup></button>
      <button type="button" className="wc-ico" aria-label={`Drawings (${pane.drawings.length})`} title={`Drawings (${pane.drawings.length})`} aria-pressed={panel === 'drawings'} onClick={() => setPanel(panel === 'drawings' ? '' : 'drawings')}>✎<sup>{pane.drawings.length || ''}</sup></button>
      <span role="group" aria-label={`Chart ${index + 1} drawing tool`} className="wc-seg wc-tools">{TOOLS.map(([t, l, icon]) =>
        <button key={l} type="button" className="wc-ico" title={l} aria-label={l} aria-pressed={tool === t} disabled={disabled && !!t} onClick={() => { setTool(t); setPending(null); }}>{icon}</button>)}</span>
      <span className="wc-sep" aria-hidden="true" />
      <button type="button" className="wc-ico" aria-label="Show labels" title="Labels on the markers" aria-pressed={!!pane.markers.labels} disabled={disabled} onClick={() => onPane({ ...pane, markers: { ...pane.markers, labels: !pane.markers.labels } })}>Aa</button>
      <button type="button" className="wc-ico" aria-label="Show data window" title="Data window (Ctrl+D in MT5)" aria-pressed={pane.data_window} disabled={disabled} onClick={() => onPane({ ...pane, data_window: !pane.data_window })}>▤</button>
      <button type="button" className="wc-ico" aria-label="Volume" title="Volume" aria-pressed={pane.volume} disabled={disabled} onClick={() => onPane({ ...pane, volume: !pane.volume })}>▁▃</button>
      <button type="button" className="wc-ico" aria-label="Grid" title="Grid" aria-pressed={pane.grid} disabled={disabled} onClick={() => onPane({ ...pane, grid: !pane.grid })}>#</button>
      <button type="button" className="wc-ico" aria-label="Fit" title="Show all loaded bars" onClick={() => a?.chart.timeScale().fitContent()}>⤢</button>
      <button type="button" className="wc-ico" aria-label="Now" title="Go to the newest bar" onClick={() => a?.chart.timeScale().scrollToRealTime()}>⇥</button>
    </header>
    {panel === 'studies' && <div className="wc-panel" aria-label="Indicators">
      <span role="group" aria-label="Quick add" className="wc-quick">{QUICK.map(([k, short]) => { const hit = kinds.find(x => String(x.kind).startsWith(k)); return hit ? <button key={k} type="button"
        title={`Add ${hit.label}`} disabled={disabled || pane.studies.length >= 12} onClick={() => onPane({ ...pane, studies: [...pane.studies, { id: newId(), kind: hit.kind, params: { ...hit.defaults }, lines: true, score: false, colour: null }] })}>+{short}</button> : null; })}</span>
      <label>Add indicator <select aria-label="Add indicator" disabled={disabled || pane.studies.length >= 12} value="" onChange={e => { const k = kinds.find(x => x.kind === e.target.value); if (k)
        onPane({ ...pane, studies: [...pane.studies, { id: newId(), kind: k.kind, params: { ...k.defaults }, lines: true, score: false, colour: null }] }); }}>
        <option value="">Choose…</option>{[...new Set(kinds.map(k => k.family))].map(f => <optgroup key={f} label={f}>
          {kinds.filter(k => k.family === f).map(k => <option key={k.kind} value={k.kind}>{k.no ? `${k.no}. ` : ''}{k.label}{k.status === 'NEEDS_DATA' ? ` (needs ${k.needs.join(', ')})` : ''}</option>)}</optgroup>)}</select></label>
      {pane.studies.map(s => <div key={s.id} className="wc-study">
        <b>{kinds.find(k => k.kind === s.kind)?.label ?? s.kind}</b>
        {Object.entries(s.params).map(([k, v]) => <label key={k}>{k} <input aria-label={`${s.kind} ${k}`} type="number" step="any" disabled={disabled} value={v}
          onChange={e => setStudy(s.id, { params: { ...s.params, [k]: Number(e.target.value) } })} /></label>)}
        <label><input type="checkbox" disabled={disabled} checked={s.lines} onChange={e => setStudy(s.id, { lines: e.target.checked })} /> lines</label>
        <label><input type="checkbox" disabled={disabled} checked={s.score} onChange={e => setStudy(s.id, { score: e.target.checked })} /> score</label>
        {kinds.find(k => k.kind === s.kind)?.data?.includes('second') && <input aria-label={`${s.kind} second symbol`} placeholder="second symbol" size={9} disabled={disabled}
          value={s.second ?? ''} onChange={e => setStudy(s.id, { second: e.target.value.toUpperCase() || null })} />}
        {kinds.find(k => k.kind === s.kind)?.data?.includes('third') && <input aria-label={`${s.kind} third symbol`} placeholder="third symbol" size={9} disabled={disabled}
          value={s.third ?? ''} onChange={e => setStudy(s.id, { third: e.target.value.toUpperCase() || null })} />}
        {(data?.studies ?? []).find((x: Row) => x.id === s.id)?.needs?.length ? <small className="cfg-error">needs {(data!.studies.find((x: Row) => x.id === s.id).needs).join(', ')}</small> : null}
        <input type="color" aria-label={`${s.kind} colour`} disabled={disabled} value={s.colour ?? PALETTE[0]} onChange={e => setStudy(s.id, { colour: e.target.value })} />
        <button type="button" disabled={disabled} onClick={() => onPane({ ...pane, studies: pane.studies.filter(x => x.id !== s.id) })}>Remove</button></div>)}
      <small className="cfg-note">All {kinds.length} formulas of the strategy library (Strategies › Strategy library). Pair, benchmark and VIX formulas take a second symbol of the same account. Calculated on the server with the strategies' own formulas, on closed bars only (the forming bar has no value, as for a strategy).
        Lines that are prices go on the chart; the others and the score (−100…+100) get a pane of their own.</small>
    </div>}
    {panel === 'trades' && <div className="wc-panel" aria-label="Signals and trades">
      {(['signals', 'decisions', 'orders', 'fills', 'positions'] as const).map(k => <label key={k}><input type="checkbox" disabled={disabled} checked={pane.markers[k]}
        onChange={e => onPane({ ...pane, markers: { ...pane.markers, [k]: e.target.checked } })} /> {k === 'positions' ? 'open positions (entry, SL, TP)' : k}</label>)}
      <label><input type="checkbox" disabled={disabled} checked={!!pane.markers.refused} onChange={e => onPane({ ...pane, markers: { ...pane.markers, refused: e.target.checked } })} /> refused and rejected too</label>
      <label><input type="checkbox" disabled={disabled} checked={!!pane.markers.labels} onChange={e => onPane({ ...pane, markers: { ...pane.markers, labels: e.target.checked } })} /> labels on the markers</label>
      <label><input type="checkbox" disabled={disabled} checked={pane.markers.all_accounts} onChange={e => onPane({ ...pane, markers: { ...pane.markers, all_accounts: e.target.checked } })} /> trades on every account (off: this account only)</label>
      <fieldset><legend>Strategies (none ticked = all)</legend>
        {(data?.deployments ?? []).map((d: Row) => <label key={d.id}><input type="checkbox" disabled={disabled} checked={pane.deployments.includes(d.id)}
          onChange={e => onPane({ ...pane, deployments: e.target.checked ? [...pane.deployments, d.id] : pane.deployments.filter(x => x !== d.id) })} /> {d.strategy} · {d.account} · {String(d.mode).toLowerCase()} · {String(d.status).toLowerCase()}</label>)}
        {data && !(data.deployments ?? []).length && <small className="cfg-note">No strategy runs on this instrument.</small>}</fieldset>
    </div>}
    {panel === 'drawings' && <div className="wc-panel" aria-label="Drawings">
      <label>Colour <input type="color" aria-label="Drawing colour" value={colour} onChange={e => setColour(e.target.value)} /></label>
      <label>Text <input aria-label="Drawing text" maxLength={120} value={label} placeholder="for the Text tool" onChange={e => setLabel(e.target.value)} /></label>
      {pane.drawings.map(d => <div key={d.id} className="wc-study"><span style={{ color: d.colour }}>■</span> {d.type}{d.text ? ` "${d.text}"` : ''} · {d.points.map(p => p.p).join(' → ')}
        <button type="button" disabled={disabled} onClick={() => onPane({ ...pane, drawings: pane.drawings.filter(x => x.id !== d.id) })}>Delete</button></div>)}
      {pane.drawings.length > 0 && <button type="button" disabled={disabled} onClick={() => onPane({ ...pane, drawings: [] })}>Delete all drawings</button>}
      <small className="cfg-note">Pick a tool, then click the chart: one click for a horizontal or vertical line and text, two for a trend line, ray or rectangle.</small>
    </div>}
    {tool && <p className="wc-hint" role="status">{TOOLS.find(t => t[0] === tool)?.[1]}: {pending ? 'click the second point' : 'click the chart'} · <button type="button" className="link" onClick={() => { setTool(''); setPending(null); }}>stop drawing</button></p>}
    <div className="wc-canvas">
      <div ref={box} className="wc-box" aria-label={`${pane.symbol || 'empty'} ${pane.timeframe} chart`} />
      {drawn && <svg className="wc-draw" width={w} height={h}>{drawn}</svg>}
      {pane.data_window && hb && <div className="wc-dw" aria-label="Data window">
        <b>{pane.symbol} · {pane.timeframe}</b> {new Date(shift(sec(hb.t)) * 1000).toISOString().slice(0, 16).replace('T', ' ')}{utc ? ' UTC' : ''}{hb.forming ? ' · forming' : ''}<br />
        O <b>{px(hb.o, digits)}</b> H <b>{px(hb.h, digits)}</b> L <b>{px(hb.l, digits)}</b> C <b>{px(hb.c, digits)}</b>{hb.v != null ? <> V <b>{qty(hb.v)}</b></> : null}
        {(data?.studies ?? []).map((s: Row) => <div key={s.id}>{s.label}: {s.lines.filter((l: Row) => l.values[hi] != null).map((l: Row) => `${l.name} ${l.values[hi]}`).join(' · ')}
          {s.score[hi] != null ? ` · score ${s.score[hi]}` : ''}</div>)}
        {evAt(data?.events?.signals).map((s: Row) => <div key={s.id}>Signal {s.side} {s.strength} · {s.strategy} · {String(s.state).toLowerCase()}</div>)}
        {evAt(data?.events?.decisions).map((d: Row) => <div key={d.id}>Decision {d.target} · {String(d.outcome).toLowerCase()} · {d.strategy}</div>)}
        {evAt(data?.events?.fills).map((f: Row) => <div key={f.id}>Fill {f.side} {qty(f.quantity)} @ {px(f.price, digits)} · {f.account}</div>)}
      </div>}
      {!pane.data_window && hb && <div className="wc-legend" aria-label="Legend">{pane.symbol} · {pane.timeframe} O {px(hb.o, digits)} H {px(hb.h, digits)} L {px(hb.l, digits)} C {px(hb.c, digits)}
        {pane.studies.map((st, i) => <span key={st.id} style={{ color: st.colour ?? PALETTE[(i * 3) % PALETTE.length] }}> · {kinds.find(k => k.kind === st.kind)?.label ?? st.kind}({Object.values(st.params).join(',')})</span>)}</div>}
      {!path && <p className="wc-empty">Choose a symbol to chart.</p>}
      {failed && <p className="wc-empty">Chart drawing is not available in this browser ({failed}). Settings still apply.</p>}
    </div>
    <footer className="wc-foot">{error ? <span role="alert" className="cfg-error">{error}</span>
      : data ? <>{data.bars.length} bars{count < 5000 ? ' · scroll left for older' : ''} · bars from {String(data.source).toLowerCase().replace(/_/g, ' ')}
        {data.quote ? ` · bid ${px(data.quote.bid, digits)} ask ${px(data.quote.ask, digits)}` : ''}</> : path ? 'Loading…' : ''}</footer>
  </div>;
}
