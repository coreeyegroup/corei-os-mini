/* Instrument cockpit (1.39.0, DEC-191, MW-87): one instrument × timeframe — every formula's measured truth, the Combination
 * Brain's decision and why, the trade plan (entry, SL, TP1, TP2, size, the odds of each level), the chart with past outcomes,
 * and execution under control (Show / Ask / Auto watches, held plans to approve). Plus the research factory (runs, cells,
 * statuses), the research settings and the evidence grades.
 * Why it exists: the pieces existed on many screens in different words; an operator needs one place per instrument that
 * says what every formula says now, how often that worked here in conditions like now, what the proven views decide
 * together, the exact trade, and lets the person show, ask or automate it.
 * Must never: place an order itself (approve goes through the API and the order engine), hide a warning (research-only,
 * LIVE, muted views, blocked AUTO), or show a probability without its count. Consumers: App.tsx (view "Cockpit"). */
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { CandlestickSeries, LineSeries, createChart, createSeriesMarkers, type IChartApi, type SeriesMarker, type Time } from 'lightweight-charts';
import { api } from './Configuration';
import { goto, setUrlParam, urlParam } from './nav';
import FormulaProof from './FormulaProof';
import StageShell, { Kpis, Msg, ago, pill, useData, type Ctx, type Row } from './StageShell';
import { Info } from './Info';
import './cockpit.css';

const TFS = ['M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const STATUS_CLS: Record<string, string> = { PRODUCTION: 'ok', VALIDATED: 'ok', WATCH: 'warn', CANDIDATE: '', NEEDS_DATA: 'muted', RETIRED: 'muted', NOT_MEASURED: 'muted' };
const DEC_CLS: Record<string, string> = { TAKE: 'ok', SKIP: '', ABSTAIN: 'warn' };
const pct = (v: any, d = 0) => v == null ? '–' : `${(100 * Number(v)).toFixed(d)} %`;
const f = (v: any, d = 2) => v == null || v === '' ? '–' : Number(v).toFixed(d);
const sp = (v?: string) => (v ?? '').toLowerCase().replace(/_/g, ' ');
const act = async (fn: () => Promise<unknown>, set: (e: string) => void, ok?: (r: any) => void) => { set(''); try { const r = await fn(); ok?.(r); } catch (e) { set((e as Error).message); } };

/* ---------- shared pickers ---------- */

function useTargets() {
  const [d] = useData<Row>('cockpit/targets', 60_000);
  return d;
}

const LAST_TARGET = 'corei-os-mini.cockpit.target';
const keyOf = (i: Row) => `${i.account_id}|${i.broker_symbol}`;

/* 1.40.6: opens on the instrument in the link (?target=), else the last one used here, else the one with the most proven
 * formulas (the list is sorted researched-first). Before, it opened on the first plan by account id, never researched. */
function TargetPick({ value, change, tf, setTf }: { value: string; change: (v: string) => void; tf: string; setTf: (v: string) => void }) {
  const t = useTargets();
  const items: Row[] = t?.items ?? [];
  useEffect(() => {
    if (value || !items.length) return;
    let last = '';
    try { last = localStorage.getItem(LAST_TARGET) ?? ''; } catch { /* storage off */ }
    const want = [urlParam('target'), last].find(k => k && items.some(i => keyOf(i) === k));
    change(want || keyOf(items[0]));
  }, [items.length]);
  const pick = (k: string) => { try { localStorage.setItem(LAST_TARGET, k); } catch { /* storage off */ } setUrlParam('target', k); change(k); };
  return <>
    <label>Instrument <select aria-label="Cockpit instrument" value={value} onChange={e => pick(e.target.value)}>
      {!items.length && <option value="">— no collection plan —</option>}
      {items.map(i => <option key={keyOf(i)} value={keyOf(i)}>{i.broker_symbol} · {i.account_code}{i.proven ? ` · ${i.proven} proven` : i.measured ? ' · researched' : ' · not researched'}</option>)}</select></label>
    <label>Timeframe <select aria-label="Cockpit timeframe" value={tf} onChange={e => setTf(e.target.value)}>{TFS.map(x => <option key={x}>{x}</option>)}</select></label>
  </>;
}

/* 1.40.6: the cockpit is a front panel; each subject has its home elsewhere and opens there. */
function Homes() {
  return <nav className="sck-homes" aria-label="Open in its home">
    <span>Open in its home:</span>
    <button type="button" onClick={() => goto('Market data', 'plans')}>Data · Market data</button>
    <button type="button" onClick={() => goto('Signals', 'explain')}>Signals on an instrument</button>
    <button type="button" onClick={() => goto('Signals', 'proof')}>Formula proof · Signals</button>
    <button type="button" onClick={() => goto('Strategies', 'deployments')}>Strategy deployments</button>
    <button type="button" onClick={() => goto('Execution', 'queue')}>Decision queue</button>
    <button type="button" onClick={() => goto('Risk', 'limits')}>Risk limits</button>
    <button type="button" onClick={() => goto('Risk', 'kill')}>Kill switches</button>
  </nav>;
}

/* ---------- chart ---------- */

function CockpitChart({ chart, plan, precision = 5 }: { chart: Row; plan: Row | null; precision?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState('');
  useEffect(() => {
    if (!box.current) return;
    let c: IChartApi;
    // The library needs a real browser (canvas, matchMedia); without one the plan levels are shown as text.
    if (typeof window.matchMedia !== 'function' || !document.createElement('canvas').getContext?.('2d')) { setFailed('no canvas'); return; }
    try {
      c = createChart(box.current, { autoSize: true, layout: { background: { color: 'transparent' }, textColor: '#c9d1d9', fontSize: 11 },
        grid: { vertLines: { visible: false }, horzLines: { color: '#30363d' } }, timeScale: { timeVisible: true, secondsVisible: false } });
    } catch (e) { setFailed((e as Error).message || 'no canvas'); return; }
    setFailed('');
    const t = (s: string) => Math.floor(new Date(s).getTime() / 1000) as Time;
    const pf = { type: 'price' as const, precision, minMove: Math.pow(10, -precision) };
    const main = c.addSeries(CandlestickSeries, { priceFormat: pf, upColor: '#26a69a', downColor: '#ef5350', wickUpColor: '#26a69a', wickDownColor: '#ef5350', borderVisible: false });
    main.setData((chart.bars ?? []).map((b: Row) => ({ time: t(b.t), open: b.o, high: b.h, low: b.l, close: b.c })));
    const colours = ['#ffb300', '#42a5f5', '#ab47bc', '#26c6da', '#9ccc65', '#ff7043'];
    Object.entries(chart.lines ?? {}).forEach(([name, vals], k) => {
      const s = c.addSeries(LineSeries, { priceFormat: pf, color: colours[k % colours.length], lineWidth: 1, priceLineVisible: false, lastValueVisible: false, title: name });
      s.setData((vals as (number | null)[]).map((v, i) => v == null ? null : { time: t(chart.bars[i].t), value: v }).filter(Boolean) as any);
    });
    const marks: SeriesMarker<Time>[] = (chart.events ?? []).map((e: Row) => ({ time: t(e.t), position: e.side === 'BUY' ? 'belowBar' : 'aboveBar',
      color: e.first === 'SL' ? '#ef5350' : e.first === 'TIMEOUT' ? '#8b949e' : '#26a69a', shape: e.side === 'BUY' ? 'arrowUp' : 'arrowDown',
      text: e.first === 'TP2' ? '✓✓' : e.first === 'TP1' ? '✓' : e.first === 'SL' ? '✗' : '·' }));
    marks.sort((a, b) => Number(a.time) - Number(b.time));
    createSeriesMarkers(main, marks);
    if (plan?.entry) {
      const line = (price: string, color: string, title: string, style = 0) => main.createPriceLine({ price: Number(price), color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title });
      line(plan.entry, '#c9d1d9', 'entry');
      line(plan.sl, '#ef5350', 'SL');
      line(plan.tp1, '#26a69a', `TP1 ${pct(plan.odds?.p_tp1)}`);
      line(plan.tp2, '#26a69a', `TP2 ${pct(plan.odds?.p_tp2)}`, 2);
    }
    c.timeScale().fitContent();
    return () => c.remove();
  }, [chart, plan, precision]);
  return <div className="sck-chart-wrap">
    {failed ? <p className="sck-fail">Chart drawing is not available in this browser ({failed}). Plan levels: entry {plan?.entry ?? '–'} · SL {plan?.sl ?? '–'} ·
      TP1 {plan?.tp1 ?? '–'} · TP2 {plan?.tp2 ?? '–'} · past signals {(chart.events ?? []).length}</p> : <div ref={box} className="sck-chart" aria-label="Cockpit chart" />}
    <small>Arrows: past signals of the views on the chart (✓ TP1, ✓✓ TP2, ✗ stop). Lines: entry, SL, TP1, TP2 of the current plan.</small>
  </div>;
}

/* ---------- the decision and the plan ---------- */

function Decision({ b, open }: { b: Row; open?: (kind: string) => void }) {
  return <div className="sck-dec" aria-label="Brain decision">
    <div className="sck-dec-head">
      {pill(b.decision, DEC_CLS[b.decision])}{b.side && <b className={b.side === 'BUY' ? 'up' : 'down'}>{b.side}</b>}
      <span>probability <b>{pct(b.p, 1)}</b></span><span>random baseline {pct(b.baseline_p, 1)}</span><span>edge {b.edge_p == null ? '–' : `${(100 * b.edge_p).toFixed(1)} pp`}</span>
      <span>size × {f(b.size_multiplier)}</span><span>confidence {pct(b.confidence)}</span><span>{b.independent_views} independent views of {b.formulas} formulas · {b.eligible} proven here</span>
      {b.research_only && <span className="sck-warn" role="note">research view: never executed</span>}
    </div>
    {!!b.why?.length && <ul className="sck-why">{b.why.map((w: string, i: number) => <li key={i}>{w}</li>)}</ul>}
    <div className="sck-cols">
      <div><h4>Views (one per group learned from the data)</h4>
        <table className="cfg-table compact"><thead><tr><th>View</th><th>Family</th><th>Group</th><th>Status</th><th>Side</th><th>P TP1 now</th><th>Own cases</th><th>Weight</th><th>Speaks?</th></tr></thead>
          <tbody>{(b.views ?? []).map((v: Row) => <tr key={v.kind} className="sck-click" title="Open this formula's card" onClick={() => open?.(v.kind)}><td><b>{v.kind}</b></td><td><small>{v.family}</small></td><td><small>{v.members?.length} formula(s)</small></td>
            <td>{pill(v.status, STATUS_CLS[v.status])}</td><td>{v.side ?? '–'}</td><td>{pct(v.p, 1)}</td><td>{v.own_n ?? '–'}{v.borrowed != null && <small> · {pct(v.borrowed)} borrowed</small>}</td>
            <td>{pct(v.weight)}</td><td>{v.active ? 'yes' : <small>{v.mute}</small>}</td></tr>)}
            {!(b.views ?? []).length && <tr><td colSpan={9} className="cfg-note">No proven view on this instrument and timeframe yet.</td></tr>}</tbody></table></div>
      <div><h4>Why (contributions in percentage points)</h4>
        <table className="cfg-table compact"><tbody>{(b.contributions ?? []).map((c: Row) => <tr key={c.view}><td>{c.view}</td><td>{c.side}</td><td className={c.pp >= 0 ? 'up' : 'down'}>{c.pp >= 0 ? '+' : ''}{f(c.pp, 1)} pp</td></tr>)}
          {(b.meta?.contributions ?? []).map((c: Row) => <tr key={c.feature}><td><small>{c.feature}</small></td><td>{f(c.value, 2)}</td><td className={c.pp >= 0 ? 'up' : 'down'}>{c.pp >= 0 ? '+' : ''}{f(c.pp, 1)} pp</td></tr>)}</tbody></table>
        <h4>What would change it</h4>
        <ul className="sck-why">{(b.counterfactual ?? []).map((c: string, i: number) => <li key={i}>{c}</li>)}{!(b.counterfactual ?? []).length && <li>–</li>}</ul>
        <h4>Second opinion and the selection rule</h4>
        <p><small>Meta model: {b.meta?.used ? 'used' : 'not used'} — {b.meta?.why ?? '–'}{b.meta?.test?.brier != null && ` · test Brier ${b.meta.test.brier} vs base ${b.meta.test.brier_base}`}</small></p>
        <table className="cfg-table compact"><thead><tr><th>Top-k views</th><th>Trades</th><th>Mean R</th><th>Sharpe</th><th>Deflated</th></tr></thead>
          <tbody>{(b.selection?.variants ?? []).map((v: Row) => <tr key={v.k}><td>{v.k}{b.selection.best_k === v.k ? ' ★' : ''}</td><td>{v.trades}</td><td>{f(v.mean_r, 3)}</td><td>{f(v.sr, 3)}</td><td>{f(v.dsr, 3)}</td></tr>)}
            {!(b.selection?.variants ?? []).length && <tr><td colSpan={5}><small>{b.selection?.note ?? '–'}</small></td></tr>}</tbody></table>
        <small>Probability of backtest overfitting: {b.selection?.pbo == null ? (b.selection?.pbo_note ?? '–') : pct(b.selection.pbo)}</small>
        {!!b.portfolio?.notes?.length && <p className="sck-warn" role="note">{b.portfolio.notes.join('; ')}</p>}
      </div>
    </div>
  </div>;
}

function Plan({ p }: { p: Row }) {
  if (p.note) return <p className="cfg-note">{p.note}</p>;
  const s = p.size ?? {};
  return <div className="sck-plan" aria-label="Trade plan">
    <table className="cfg-table compact"><thead><tr><th>Level</th><th>Price</th><th>Distance</th><th>History at these distances</th><th>Why this level</th></tr></thead><tbody>
      <tr><td><b>Entry</b> ({p.order_type})</td><td>{p.entry}</td><td>–</td><td>{p.odds?.n ? `${p.odds.n} past signals` : 'no past signals'}</td><td><small>{p.entry_basis}</small></td></tr>
      <tr><td><b>SL</b></td><td className="down">{p.sl}</td><td>{p.sl_atr} ATR</td><td>stop first {pct(p.odds?.p_sl)}</td><td><small>{p.sl_basis} · learned {p.learned?.sl_atr} ATR</small></td></tr>
      <tr><td><b>TP1</b> ({Math.round(100 * p.partial)} %)</td><td className="up">{p.tp1}</td><td>{p.tp1_atr} ATR · {p.r_tp1} R</td><td>reached before the stop {pct(p.odds?.p_tp1)}</td><td><small>{p.tp1_basis}; then the stop moves to entry</small></td></tr>
      <tr><td><b>TP2</b></td><td className="up">{p.tp2}</td><td>{p.tp2_atr} ATR · {p.r_tp2} R</td><td>reached {pct(p.odds?.p_tp2)}</td><td><small>{p.tp2_basis}</small></td></tr>
      <tr><td>Invalidation</td><td>{p.invalidation}</td><td colSpan={3}><small>A close beyond the stop cancels the idea · valid {p.valid_bars} bars (until {p.valid_until?.slice(0, 16).replace('T', ' ')}) · expected {f(p.expected_r, 3)} R per trade</small></td></tr>
    </tbody></table>
    {s.note ? <p className="cfg-note">{s.note}</p> : <p><small>Size: <b>{s.quantity}</b> on {s.account} ({s.legs?.map((l: Row) => `${l.quantity} → ${l.take_profit}`).join(' + ') || 'no legs'}) · risk {s.risk_pct} % × {s.multiplier} = {s.risk_money} {s.currency} of {s.equity}{s.book ? ` (${String(s.book).toLowerCase()} book, valued ${String(s.valued_at ?? '').slice(11, 16)} UTC)` : ''} · notional {s.notional} {s.currency}</small>{!!s.notes?.length && <span className="sck-warn" role="note"> {s.notes.join('; ')}</span>}</p>}
  </div>;
}

/* ---------- the formulas table and one formula's card ---------- */

export function FormulaCard({ q, kind, close, ctx, done }: { q: string; kind: string; close: () => void; ctx: Ctx; done: () => void }) {
  const [d, , reload] = useData<Row>(`cockpit/formula?${q}&kind=${kind}`, 0, [kind, q]);
  const [feat, setFeat] = useState('session');
  const [reason, setReason] = useState('');
  const [err, setErr] = useState(''), [added, setAdded] = useState('');
  if (!d) return <div className="sck-card"><p>Loading {kind}…</p></div>;
  const st: Row = d.stats ?? {};
  const move = (status: string) => act(() => api(`cockpit/truth/cells/${d.id}/status`, 'POST', { status, reason }), setErr, () => { setReason(''); reload(); done(); });
  // 1.43.1: a proven formula joins the signal library exactly as it was measured (defaults, research's threshold)
  const toLibrary = () => act(() => api(`cockpit/truth/cells/${d.id}/library`, 'POST', { reason }), setErr,
    (r: Row) => { setReason(''); setAdded(`Added to your signal library as ${r.code} (threshold ${Number(r.threshold)}): the live board and Explain now show it.`); done(); });
  return <div className="sck-card" role="region" aria-label={`${kind} truth`}>
    <div className="sck-card-head"><b>{d.label}</b> <code>{kind}</code> {pill(d.status, STATUS_CLS[d.status])} <span>grade <b>{d.grade}</b> <small>{d.source}</small></span>
      <button type="button" className="link" onClick={close}>close</button></div>
    <p><small>{d.equation}</small></p>
    {d.note ? <p className="cfg-note">{d.note}</p> : <>
      <Kpis items={[['Events', d.n_events], ['Independent', f(d.n_eff, 1)], ['TP1 before SL', pct(d.p_tp1, 1)], ['Random baseline', pct(d.baseline_p, 1)],
        ['Edge (R)', f(d.edge_r, 3)], ['t', f(d.t_stat, 2)], ['q (FDR)', f(d.q_value, 3)], ['Calibration error', f(d.ece, 3)], ['Years positive', pct(d.stability)]]} />
      {!!d.why_not?.length && <p className="sck-warn" role="note">Not proven: {d.why_not.join('; ')}</p>}
      <div className="sck-cols">
        <div><h4>Outcomes (shrunk, with 95 % band)</h4>
          <table className="cfg-table compact"><thead><tr><th>Outcome</th><th>Probability</th><th>Raw</th><th>Band</th><th>Prior</th><th>Borrowed</th></tr></thead>
            <tbody>{Object.entries(st.labels ?? {}).map(([k, v]: [string, any]) => <tr key={k}><td>{k.toUpperCase()}</td><td>{pct(v.p, 1)}</td><td>{pct(v.raw, 1)}</td>
              <td>{pct(v.band?.[0])}–{pct(v.band?.[1])}</td><td>{pct(v.prior)}</td><td>{pct(v.borrowed)}</td></tr>)}</tbody></table>
          <h4>Out-of-sample calibration ({st.oos?.n ?? 0} predictions)</h4>
          <table className="cfg-table compact"><thead><tr><th>Predicted</th><th>Happened</th><th>Cases</th></tr></thead>
            <tbody>{(st.oos?.calibration?.bins ?? []).map((b: Row) => <tr key={b.lo}><td>{pct(b.pred)}</td><td>{pct(b.obs)}</td><td>{b.n}</td></tr>)}</tbody></table>
          <small>Brier {f(st.oos?.calibration?.brier, 4)} vs base rate {f(st.oos?.calibration?.brier_base, 4)} · out-of-sample edge {f(st.oos?.edge_r, 3)} R (t {f(st.oos?.t, 2)})</small>
          <h4>Learned stop and targets</h4>
          <p><small>SL {st.suggest?.sl_atr} ATR (80 % of winners never went further against: {st.suggest?.winners_mae_q} ATR) · TP1 {st.suggest?.tp1_atr} ATR (median best move) ·
            TP2 {st.suggest?.tp2_atr} ATR · typical bars to TP1 {st.suggest?.bars_to_tp1 ?? '–'}</small></p>
        </div>
        <div><h4>When it works / fails</h4>
          <table className="cfg-table compact"><tbody>
            {(st.works_when ?? []).map((x: Row, i: number) => <tr key={'w' + i}><td className="up">works</td><td>{sp(x.feature)} {sp(x.value)}</td><td>{pct(x.p, 1)}</td><td>{x.n} cases</td></tr>)}
            {(st.fails_when ?? []).map((x: Row, i: number) => <tr key={'f' + i}><td className="down">fails</td><td>{sp(x.feature)} {sp(x.value)}</td><td>{pct(x.p, 1)}</td><td>{x.n} cases</td></tr>)}</tbody></table>
          <label>By <select aria-label="Lift feature" value={feat} onChange={e => setFeat(e.target.value)}>{Object.keys(st.lifts ?? {}).map(k => <option key={k}>{k}</option>)}</select></label>
          <table className="cfg-table compact"><tbody>{(st.lifts?.[feat] ?? []).map((x: Row) => <tr key={x.value}><td>{sp(x.value)}</td><td>{pct(x.p, 1)}</td>
            <td className={x.lift >= 0 ? 'up' : 'down'}>{x.lift >= 0 ? '+' : ''}{(100 * x.lift).toFixed(1)} pp</td><td>{x.n}{x.enough ? '' : ' (few)'}</td></tr>)}</tbody></table>
          <h4>By year</h4>
          <table className="cfg-table compact"><tbody>{(st.years?.groups ?? []).map((g: Row) => <tr key={g.group}><td>{g.group}</td><td>{g.n}</td><td>{pct(g.hit)}</td>
            <td className={g.edge_r >= 0 ? 'up' : 'down'}>{f(g.edge_r, 3)} R</td></tr>)}</tbody></table>
          <h4>Live</h4>
          <p><small>{d.live?.n ? `${d.live.hits} of ${d.live.n} reached TP1 against ${d.live.expected} expected (z ${d.live.z ?? '–'})` : 'no live predictions resolved yet'}</small></p>
        </div>
      </div>
      <h4>Last events</h4>
      <table className="cfg-table compact"><thead><tr><th>Bar</th><th>Side</th><th>Act</th><th>Score</th><th>First</th><th>R</th><th>MFE</th><th>MAE</th><th>Market state</th><th>Session</th></tr></thead>
        <tbody>{(d.events ?? []).slice(-40).reverse().map((e: Row) => <tr key={e.t + e.side}><td>{e.t.slice(0, 16).replace('T', ' ')}</td><td>{e.side}</td><td>{sp(e.kind)}</td><td>{e.score}</td>
          <td>{e.first}</td><td className={e.r >= 0 ? 'up' : 'down'}>{f(e.r, 2)}</td><td>{f(e.mfe, 2)}</td><td>{f(e.mae, 2)}</td><td>{sp(e.ctx?.regime)}</td><td>{sp(e.ctx?.session)}</td></tr>)}</tbody></table>
      <h4>Status history</h4>
      <table className="cfg-table compact"><tbody>{(d.log ?? []).map((l: Row) => <tr key={l.id}><td>{ago(l.at)}</td><td>{sp(l.status_from) || '–'} → {sp(l.status_to)}</td><td>{l.actor}</td><td><small>{l.reason}</small></td></tr>)}</tbody></table>
      {(ctx.canOps || ctx.canRisk) && <div className="intel-bar">
        <input aria-label="Status reason" placeholder="reason (at least 5 characters)" value={reason} onChange={e => setReason(e.target.value)} />
        {ctx.may('POST', '/api/cockpit/truth/cells/{cell_id}/status', ctx.canRisk) && d.status === 'VALIDATED' && <button type="button" className="primary" disabled={reason.trim().length < 5} onClick={() => void move('PRODUCTION')}>Promote to Production</button>}
        {['VALIDATED', 'PRODUCTION'].includes(d.status) && <button type="button" disabled={reason.trim().length < 5} onClick={() => void move('WATCH')}>Put on Watch</button>}
        {d.status !== 'RETIRED' && <button type="button" disabled={reason.trim().length < 5} onClick={() => void move('RETIRED')}>Retire</button>}
        {['RETIRED', 'WATCH'].includes(d.status) && <button type="button" disabled={reason.trim().length < 5} onClick={() => void move('CANDIDATE')}>Reset to Candidate</button>}
        {ctx.may('POST', '/api/cockpit/truth/cells/{cell_id}/library', ctx.canRisk) && ['VALIDATED', 'PRODUCTION'].includes(d.status) && <button type="button" disabled={reason.trim().length < 5} title="Create a signal library entry with the parameters and threshold research measured" onClick={() => void toLibrary()}>Add to my library</button>}
      </div>}
      <Msg error={err} notice={added} />
    </>}
  </div>;
}

function Formulas({ rows, open, setOpen }: { rows: Row[]; open: string; setOpen: (k: string) => void }) {
  const [fam, setFam] = useState(''), [st, setSt] = useState(''), [side, setSide] = useState(''), [grade, setGrade] = useState(''), [find, setFind] = useState('');
  const [sort, setSort] = useState<'no' | 'p' | 'edge' | 'score'>('edge');
  const fams = useMemo(() => [...new Set(rows.map(r => r.family))].sort(), [rows]);
  const shown = rows.filter(r => (!fam || r.family === fam) && (!st || r.status === st) && (!side || (side === 'NONE' ? !r.side : r.side === side)) && (!grade || r.grade === grade)
    && (!find || `${r.kind} ${r.label}`.toLowerCase().includes(find.toLowerCase())))
    .sort((a, b) => sort === 'no' ? a.no - b.no : sort === 'p' ? (b.now?.tp1?.p ?? b.p_tp1 ?? -1) - (a.now?.tp1?.p ?? a.p_tp1 ?? -1)
      : sort === 'score' ? Math.abs(b.score ?? 0) - Math.abs(a.score ?? 0) : (b.edge_r ?? -9) - (a.edge_r ?? -9));
  return <>
    <div className="intel-bar" role="group" aria-label="Formula filters">
      <select aria-label="Family" value={fam} onChange={e => setFam(e.target.value)}><option value="">every family</option>{fams.map(x => <option key={x}>{x}</option>)}</select>
      <select aria-label="Status" value={st} onChange={e => setSt(e.target.value)}><option value="">every status</option>
        {['PRODUCTION', 'VALIDATED', 'WATCH', 'CANDIDATE', 'NEEDS_DATA', 'RETIRED', 'NOT_MEASURED'].map(x => <option key={x} value={x}>{sp(x)}</option>)}</select>
      <select aria-label="Side now" value={side} onChange={e => setSide(e.target.value)}><option value="">any side</option><option>BUY</option><option>SELL</option><option value="NONE">no signal</option></select>
      <select aria-label="Grade" value={grade} onChange={e => setGrade(e.target.value)}><option value="">every grade</option><option>A</option><option>B</option><option>C</option></select>
      <select aria-label="Sort" value={sort} onChange={e => setSort(e.target.value as any)}><option value="edge">edge over random</option><option value="p">probability now</option>
        <option value="score">strength now</option><option value="no">library number</option></select>
      <input aria-label="Find formula" placeholder="find" value={find} onChange={e => setFind(e.target.value)} />
      <small>{shown.length} of {rows.length}</small>
    </div>
    <div className="sck-scroll"><table className="cfg-table compact sck-formulas" aria-label="Formulas">
      <thead><tr><th>#</th><th>Formula</th><th>Family</th><th>Grade</th><th>Score</th><th>Side</th><th>Status</th><th>P TP1 now</th><th>P TP2</th><th>P SL</th>
        <th>Edge R</th><th>Exp R</th><th>t</th><th>q</th><th>Cases</th><th>Borrowed</th><th>Calib.</th><th>Years +</th><th>Learned SL/TP1/TP2</th><th>Best session</th></tr></thead>
      <tbody>{shown.map(r => { const now = r.now?.tp1; return <tr key={r.kind} className={`sck-click${open === r.kind ? ' sel' : ''}`} title="Open this formula's card" onClick={() => setOpen(open === r.kind ? '' : r.kind)}>
        <td>{r.no}</td><td><b>{r.kind}</b> <small>{r.label}</small></td><td><small>{r.family}</small></td><td title={r.source}>{r.grade}</td>
        <td className={(r.score ?? 0) > 0 ? 'up' : (r.score ?? 0) < 0 ? 'down' : ''}>{r.score ?? '–'}</td><td>{r.side ?? '–'}</td>
        <td>{pill(r.status, STATUS_CLS[r.status])}</td>
        <td>{now ? <>{pct(now.p, 1)} <small>({now.own_n})</small></> : pct(r.p_tp1, 1)}</td><td>{pct(r.now?.tp2?.p ?? r.p_tp2)}</td><td>{pct(r.now?.sl?.p ?? r.p_sl)}</td>
        <td className={(r.edge_r ?? 0) > 0 ? 'up' : (r.edge_r ?? 0) < 0 ? 'down' : ''}>{f(r.edge_r, 3)}</td><td>{f(r.exp_r, 3)}</td><td>{f(r.t_stat, 1)}</td><td>{f(r.q_value, 3)}</td>
        <td>{r.n_events ?? '–'}{r.n_eff != null && <small> / {f(r.n_eff, 0)}</small>}</td><td>{pct(now?.borrowed)}</td><td>{f(r.ece, 3)}</td><td>{pct(r.stability)}</td>
        <td><small>{r.suggest?.sl_atr ?? '–'} / {r.suggest?.tp1_atr ?? '–'} / {r.suggest?.tp2_atr ?? '–'}</small></td>
        <td><small>{sp(r.stats_brief?.best_session?.value)}</small></td></tr>; })}</tbody></table></div>
  </>;
}

/* ---------- sections ---------- */

function InstrumentPane({ ctx }: { ctx: Ctx }) {
  const [target, setTarget] = useState(''), [tf, setTf] = useState('H1');
  const [cands, setCands] = useState(false), [manual, setManual] = useState(''), [trade, setTrade] = useState(''), [risk, setRisk] = useState('0.5'), [book, setBook] = useState('PAPER');
  const [err, setErr] = useState(''), [msg, setMsg] = useState(''), [open, setOpenRaw] = useState('');
  const cardRef = useRef<HTMLDivElement>(null);
  const setOpen = (k: string) => { setOpenRaw(k); if (k) window.setTimeout(() => cardRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }), 0); };
  const [acc, sym] = target.split('|');
  const accounts: Row[] = useData<Row>('config/accounts', 300_000)[0]?.items ?? [];
  const q = acc ? `account_id=${acc}&symbol=${encodeURIComponent(sym)}&tf=${tf}` : '';
  const [v, vErr, reload] = useData<Row>(q ? `cockpit/view?${q}&include_candidates=${cands}&manual=${encodeURIComponent(manual)}${trade ? `&trade_account_id=${trade}` : ''}&risk_pct=${risk}&order_mode=${book}` : null, 60_000,
    [q, cands, manual, trade, risk, book]);
  const research = () => act(() => api('cockpit/truth/run', 'POST', { instruments: [`${acc}|${sym}`], timeframes: [tf] }), setErr, () => setMsg('Research started for this instrument; results appear here when it finishes.'));
  const watch = () => act(() => api('cockpit/watches', 'POST', { account_id: acc, broker_symbol: sym, timeframe: tf, trade_account_id: trade || null, mode: 'ASK',
    risk_pct: risk, order_mode: book, reason: 'watch from the cockpit' }), setErr, () => { setMsg('Watching: each new closed bar is decided and held for your approval (Decisions).'); reload(); });
  const b: Row | undefined = v?.brain;
  return <div className="sck" aria-label="Instrument cockpit">
    <Info intro="Every signal formula on this instrument and timeframe: what it says now (strength) and how often that has worked here in conditions like now (probability, with its number of cases). The Brain lets only proven views speak, decides, and builds the plan." >
      Strength is the formula's reading now (−100…+100). Probability is measured by replaying every past signal as a real trade (stop, TP1, TP2, costs), out of sample, against a random-direction baseline.
      Only formulas Validated or in Production vote; "include candidates" shows a research view that is never executed.</Info>
    <div className="intel-bar">
      <TargetPick value={target} change={setTarget} tf={tf} setTf={setTf} />
      <label><input type="checkbox" checked={cands} onChange={e => setCands(e.target.checked)} /> include candidates (research view)</label>
      <label>Manual pick <input aria-label="Manual formulas" placeholder="e.g. EMA_TREND,SUPERTREND" value={manual} onChange={e => setManual(e.target.value.toUpperCase().replace(/\s/g, ''))} /></label>
      <label>Orders to <select aria-label="Trade account" value={trade} onChange={e => setTrade(e.target.value)}><option value="">— choose to size —</option>
        {accounts.map(a => <option key={a.id} value={a.id}>{a.code}</option>)}</select></label>
      <label>Book <select aria-label="Order book" title="The size is computed from this book's equity and open positions" value={book} onChange={e => setBook(e.target.value)}><option value="PAPER">paper</option><option value="BROKER">broker</option></select></label>
      <label>Risk % <input aria-label="Risk percent" inputMode="decimal" value={risk} onChange={e => setRisk(e.target.value)} /></label>
      <button type="button" onClick={reload}>Refresh</button>
      {ctx.may('POST', '/api/cockpit/truth/run', ctx.canOps || ctx.canRisk) && acc && <button type="button" onClick={() => void research()}>Research this instrument</button>}
      {ctx.may('POST', '/api/cockpit/watches', ctx.canOps) && acc && !v?.watch && <button type="button" onClick={() => void watch()}>Watch (ask me)</button>}
      {v?.watch && <span>watched · {pill(v.watch.mode)}</span>}
    </div>
    <Msg error={err || vErr} notice={msg} />
    <Homes />
    {!acc && <p className="cfg-note">Add a collection plan in Market data to open an instrument here.</p>}
    {acc && !v && !vErr && <p className="cfg-note" role="status" aria-live="polite">Calculating every formula on {sym} {tf}… (about 5–10 s)</p>}
    {v?.note && <p className="sck-warn" role="note">{v.note}</p>}
    {v && !v.note && <>
      <Kpis items={[['Last closed bar', v.last_bar?.slice(0, 16).replace('T', ' ')], ['Close', v.close], ['ATR', f(v.atr, 5)], ['Formulas', `${v.counts.computable} of ${v.counts.formulas}`],
        ['Measured', v.counts.measured], ['Production', v.counts.production], ['Validated', v.counts.validated], ['Watch', v.counts.watch],
        ['Independent views', b?.independent_views], ['Last research', v.last_run ? `${ago(v.last_run.finished_at ?? v.last_run.started_at)} · ${sp(v.last_run.status)}` : 'never']]} />
      {!v.last_run && <p className="sck-warn" role="note">Nothing is measured yet: run the research (button above, or Research › Run now). Until then every probability is empty and the Brain skips.</p>}
      <div className="sck-ctx" aria-label="Conditions now">{Object.entries(v.context.BUY ?? {}).filter(([k]) => k !== 'bucket').map(([k, val]) =>
        <span key={k} className="cfg-pill">{v.context_labels?.[k] ?? k}: {sp(String(k === 'regime' ? `${val} (long) / ${v.context.SELL.regime} (short)` : val))}</span>)}</div>
      <div ref={cardRef}>{open && <FormulaCard q={q} kind={open} close={() => setOpen('')} ctx={ctx} done={reload} />}</div>
      {b && <Decision b={b} open={setOpen} />}
      {v.plan ? <Plan p={v.plan} /> : <p className="cfg-note">No plan: the Brain did not choose a side on the last closed bar.</p>}
      <CockpitChart chart={v.chart} plan={v.plan} precision={Number(v.instrument?.price_precision ?? 5)} />
      <h4>Every formula</h4>
      <Formulas rows={v.formulas} open={open} setOpen={setOpen} />
      <h4>Filters now</h4>
      <table className="cfg-table compact"><tbody>{(v.filters ?? []).map((x: Row) => <tr key={x.kind}><td>{x.label}</td><td>{x.score ?? '–'}</td><td><small>{x.error ?? x.reading}</small></td></tr>)}</tbody></table>
    </>}
  </div>;
}

/* 1.48.0 (EX-02): the stop of the entry still open after TP1 was FILLED: moved by COREI, or a step a person must do at
 * the broker and confirm here. Shown only when a step needs a person; "all" lists every step with its evidence. */
function ProtectionSteps({ ctx }: { ctx: Ctx }) {
  const [all, setAll] = useState(false);
  const [d, err, reload] = useData<Row>(`cockpit/protection?open_only=${all ? 'false' : 'true'}`, 30_000, [all]);
  const [f, setF] = useState<Row | null>(null), [e2, setE2] = useState('');
  const rows: Row[] = d?.items ?? [];
  const may = ctx.may('POST', '/api/cockpit/protection/{step_id}/resolve', ctx.canOps);
  const WORD: Record<string, string> = { APPLIED: 'Stop moved', MANUAL_REQUIRED: 'To do by hand', REJECTED: 'Refused by the broker', UNKNOWN: 'No answer from the broker yet',
    MANUAL_DONE: 'Moved by a person', LEFT_AS_IS: 'Left as it is', NOT_NEEDED: 'Not needed' };
  const send = () => act(() => api(`cockpit/protection/${f!.id}/resolve`, 'POST', { outcome: f!.outcome, reason: f!.reason, ...(f!.outcome === 'MOVED' ? { observed_stop: f!.observed_stop } : {}) }),
    setE2, () => { setF(null); reload(); });
  if (!rows.length && !all) return <p className="cfg-note">Protection after TP1: no step needs you. <button type="button" onClick={() => setAll(true)}>Show all steps</button></p>;
  return <div className="cfg-form" role="group" aria-label="Protection after TP1">
    <h4>Protection after TP1 <button type="button" onClick={() => setAll(!all)}>{all ? 'Only steps that need me' : 'Show all steps'}</button></h4>
    <p className="cfg-note">When exit fills confirm the first target, the stop of the entry still open goes to the agreed basis (Settings › Plan: tp1_stop, tp1_stop_basis). A bar touching TP1 is only an observation.</p>
    <Msg error={err || e2} />
    <table className="cfg-table compact" aria-label="Protection steps"><thead><tr><th>Instrument</th><th>Book</th><th>Open entry</th><th>Stop was</th><th>Stop to</th><th>Stop now</th><th>Outcome</th><th>Why</th><th /></tr></thead>
      <tbody>{rows.map((x: Row) => <tr key={x.id}><td>{x.broker_symbol} {x.timeframe}</td><td>{String(x.mode).toLowerCase()}</td><td>{x.remaining ?? '–'} of {x.quantity} <small>{x.client_order_id}</small></td>
        <td>{x.from_stop ?? '–'}</td><td>{x.to_stop} <small>{sp(x.basis)}</small></td><td>{x.stop_now ?? '–'}</td><td>{pill(WORD[x.state] ?? x.state, ['MANUAL_REQUIRED', 'REJECTED', 'UNKNOWN'].includes(x.state) ? 'warn' : 'ok')}</td>
        <td><small>{x.reason}{x.resolved_by ? ` · ${x.resolved_by}: ${x.resolution?.reason ?? ''}` : ''}</small></td>
        <td>{may && ['MANUAL_REQUIRED', 'REJECTED', 'UNKNOWN'].includes(x.state) && <span className="sck-act">
          <button type="button" className="primary" onClick={() => setF({ id: x.id, outcome: 'MOVED', observed_stop: String(x.to_stop), reason: '' })}>I moved the stop…</button>
          <button type="button" onClick={() => setF({ id: x.id, outcome: 'LEFT', reason: '' })}>Leave as it is…</button></span>}</td></tr>)}
        {!rows.length && <tr><td colSpan={9} className="cfg-note">No protection step yet.</td></tr>}</tbody></table>
    {f && <div className="cfg-form" role="form" aria-label="Confirm protection step">
      <p className="cfg-note">{f.outcome === 'MOVED' ? 'Give the stop price you now see at the broker. COREI\'s record is set to it.' : 'The stop stays where it is. Say why; it is kept in the plan history.'}</p>
      {f.outcome === 'MOVED' && <label>Stop now at the broker <input aria-label="Observed stop" inputMode="decimal" value={f.observed_stop ?? ''} onChange={e => setF({ ...f, observed_stop: e.target.value })} /></label>}
      <label>Reason <input aria-label="Protection reason" value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></label>
      <div className="cfg-actions"><button type="button" className="primary" disabled={f.reason.trim().length < 5 || (f.outcome === 'MOVED' && !f.observed_stop)} onClick={() => void send()}>Record</button>
        <button type="button" onClick={() => setF(null)}>Cancel</button></div></div>}
  </div>;
}

function DecisionsPane({ ctx }: { ctx: Ctx }) {
  const [state, setState] = useState('PENDING');
  const [d, err, reload] = useData<Row>(`cockpit/decisions${state ? `?state=${state}` : ''}`, 20_000, [state]);
  const [reason, setReason] = useState<Record<string, string>>({});
  const [e2, setE2] = useState(''), [msg, setMsg] = useState('');
  const [hist, setHist] = useState<{ id: string; items: Row[] } | null>(null);
  const history = (id: string) => hist?.id === id ? setHist(null) : void act(() => api(`cockpit/decisions/${id}/history`), setE2, r => setHist({ id, items: r.items ?? [] }));
  const go = (id: string, what: 'approve' | 'reject') => act(() => api(`cockpit/decisions/${id}/${what}`, 'POST', { reason: reason[id] || (what === 'approve' ? 'plan approved' : 'not taken') }),
    setE2, r => {   // 1.48.0 (EX-05): what became of each order, never "placed" when every order was refused
      const res = r.result;
      if (what !== 'approve') setMsg('Rejected.');
      else if (res?.all_refused) { setMsg(''); setE2(`Not placed: every order was refused — ${(res.orders ?? []).flatMap((o: Row) => o.reasons ?? []).join('; ') || r.state_reason || 'see the plan history'}`); }
      else setMsg(res ? `${(res.orders ?? []).length} order(s): ${res.text}` : `Placed ${(r.placed ?? []).length} order(s): ${(r.placed ?? []).map((o: Row) => o.state.toLowerCase()).join(', ')}`);
      reload(); });
  const mayPlace = ctx.may('POST', '/api/cockpit/decisions/{decision_id}/approve', ctx.canOps);
  return <div>
    <div className="intel-bar"><label>State <select aria-label="Decision state" value={state} onChange={e => setState(e.target.value)}><option value="">all</option>
      {['PENDING', 'SHOWN', 'PLACED', 'REJECTED', 'EXPIRED', 'SUPERSEDED', 'FAILED', 'SKIPPED'].map(s => <option key={s} value={s}>{sp(s)}</option>)}</select></label>
      <button type="button" onClick={reload}>Refresh</button>
      {ctx.may('POST', '/api/cockpit/tick', ctx.canOps) && <button type="button" onClick={() => void act(() => api('cockpit/tick', 'POST'), setE2, r => { setMsg(`Loop ran: ${r.decisions} new decision(s), ${r.expired} expired, ${r.resolved} live predictions resolved. ${(r.why_not_placed ?? []).join('; ')}`); reload(); })}>Run the loop now</button>}</div>
    <Msg error={err || e2} notice={msg} />
    <ProtectionSteps ctx={ctx} />
    <table className="cfg-table compact" aria-label="Cockpit decisions"><thead><tr><th>Bar</th><th>Instrument</th><th>Decision</th><th>Side</th><th>P</th><th>Entry</th><th>SL</th><th>TP1</th><th>TP2</th>
      <th>Size</th><th>State</th><th>Why</th><th /></tr></thead>
      <tbody>{(d?.items ?? []).map((x: Row) => { const p = x.plan ?? {}; return <Fragment key={x.id}><tr><td>{x.bar_time?.slice(0, 16).replace('T', ' ')}</td><td>{x.broker_symbol} {x.timeframe}</td>
        <td>{pill(x.decision, DEC_CLS[x.decision])}</td><td>{x.side ?? '–'}</td><td>{pct(x.p_final, 1)}</td><td>{p.entry ?? '–'}</td><td>{p.sl ?? '–'}</td><td>{p.tp1 ?? '–'}</td><td>{p.tp2 ?? '–'}</td>
        <td>{p.size?.quantity ?? '–'} <small>{x.trade_account_code}{x.order_mode ? ` · ${String(x.order_mode).toLowerCase()}` : ''}</small></td><td>{pill(x.state)}{x.why?.research_only && <span className="sck-warn"> research</span>}</td>
        <td><small>{x.state_reason || (x.why?.why ?? []).join('; ')}</small></td>
        <td>{mayPlace && ['PENDING', 'SHOWN'].includes(x.state) && x.decision === 'TAKE' && <span className="sck-act">
          <input aria-label={`Reason ${x.id}`} placeholder="reason" value={reason[x.id] ?? ''} onChange={e => setReason({ ...reason, [x.id]: e.target.value })} />
          <button type="button" className="primary" disabled={!!x.why?.research_only} onClick={() => void go(x.id, 'approve')}>Approve</button>
          <button type="button" onClick={() => void go(x.id, 'reject')}>Reject</button></span>}
          <button type="button" aria-label={`History ${x.id}`} aria-expanded={hist?.id === x.id} onClick={() => history(x.id)}>History</button></td></tr>
        {hist?.id === x.id && <tr><td colSpan={13}><table className="cfg-table compact" aria-label="Plan history"><thead><tr><th>When (UTC)</th><th>What</th><th>State</th><th>By</th><th>Why</th><th>Orders</th></tr></thead>
          <tbody>{hist!.items.map((h: Row) => <tr key={h.id}><td>{String(h.at).slice(0, 19).replace('T', ' ')}</td><td>{sp(h.event)}</td><td>{h.state ? sp(h.state) : '–'}</td><td>{h.actor}</td>
            <td><small>{h.reason}</small></td><td><small>{(h.orders ?? []).map((o: string) => o.slice(0, 8)).join(', ') || '–'}</small></td></tr>)}
            {!hist!.items.length && <tr><td colSpan={6} className="cfg-note">No history: this plan was made before 1.47.0.</td></tr>}</tbody></table>
          <small>Valid until {x.expires_at ? String(x.expires_at).slice(0, 16).replace('T', ' ') : '–'} UTC · its orders end {x.order_expires_at ? String(x.order_expires_at).slice(0, 16).replace('T', ' ') + ' UTC' : 'by their own time in force'} · made for watch revision {x.watch_version ?? '–'}{x.watch_version_now && x.watch_version && x.watch_version_now !== x.watch_version ? ` (the watch is now revision ${x.watch_version_now})` : ''}</small></td></tr>}</Fragment>; })}
        {!(d?.items ?? []).length && <tr><td colSpan={13} className="cfg-note">No decisions in this state.</td></tr>}</tbody></table>
  </div>;
}

function WatchesPane({ ctx }: { ctx: Ctx }) {
  const [d, err, reload] = useData<Row>('cockpit/watches', 30_000);
  const accounts: Row[] = useData<Row>('config/accounts', 300_000)[0]?.items ?? [];
  const blank = { target: '', timeframe: 'H1', trade_account_id: '', mode: 'SHOW', pick: 'AUTO', kinds: '', include_candidates: false, risk_pct: '0.5', order_mode: 'PAPER', status: 'ACTIVE', reason: '' };
  const [form, setForm] = useState<Row>(blank), [edit, setEdit] = useState<Row | null>(null);
  const [e2, setE2] = useState(''), [msg, setMsg] = useState('');
  const set = (k: string) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const save = () => { const [account_id, broker_symbol] = form.target.split('|');
    const body = { account_id, broker_symbol, timeframe: form.timeframe, trade_account_id: form.trade_account_id || null, mode: form.mode, pick: form.pick,
      kinds: form.kinds ? String(form.kinds).split(',').map((s: string) => s.trim().toUpperCase()).filter(Boolean) : [], include_candidates: form.include_candidates,
      risk_pct: form.risk_pct, order_mode: form.order_mode, status: form.status, reason: form.reason, ...(edit ? { version: edit.version } : {}) };
    return act(() => api(edit ? `cockpit/watches/${edit.id}` : 'cockpit/watches', edit ? 'PUT' : 'POST', body), setE2, () => { setMsg('Saved.'); setForm(blank); setEdit(null); reload(); }); };
  const open = (w: Row) => { setEdit(w); setForm({ target: `${w.account_id}|${w.broker_symbol}`, timeframe: w.timeframe, trade_account_id: w.trade_account_id ?? '', mode: w.mode, pick: w.pick,
    kinds: (w.kinds ?? []).join(','), include_candidates: w.include_candidates, risk_pct: w.risk_pct, order_mode: w.order_mode, status: w.status, reason: '' }); };
  return <div>
    <Info intro="A watch decides on every new closed bar of one instrument and timeframe. SHOW only alerts; ASK holds the plan for your approval; AUTO places it — only with every voting formula in Production, and on a broker account only after enough live decisions without drift (paper first).">
      Risk checks and kill switches always decide; AUTO drops back to ASK by itself when live results drift.</Info>
    <Msg error={err || e2} notice={msg} />
    <table className="cfg-table compact" aria-label="Watches"><thead><tr><th>Instrument</th><th>Mode</th><th>Pick</th><th>Orders to</th><th>Risk %</th><th>Order mode</th><th>Status</th><th>Live</th><th>Held</th><th>Note</th><th /></tr></thead>
      <tbody>{(d?.items ?? []).map((w: Row) => <tr key={w.id}><td>{w.broker_symbol} {w.timeframe} <small>{w.account_code}</small></td><td>{pill(w.mode, w.mode === 'AUTO' ? 'warn' : '')}</td>
        <td>{w.pick === 'MANUAL' ? (w.kinds ?? []).join(', ') : 'proven views'}{w.include_candidates && ' + candidates'}</td><td>{w.trade_account_code ?? '–'}</td><td>{w.risk_pct}</td>
        <td>{w.order_mode === 'BROKER' ? <b className="down">broker</b> : 'paper'}</td><td>{pill(w.status)}</td>
        <td>{w.live?.n ? `${w.live.hits}/${w.live.n} vs ${w.live.expected} (z ${w.live.z ?? '–'})` : '–'}</td><td>{w.pending || ''}</td><td><small>{w.mode_reason}</small></td>
        <td>{ctx.canOps && <span className="sck-act"><button type="button" onClick={() => open(w)}>Edit</button>
          <button type="button" onClick={() => void act(() => api(`cockpit/watches/${w.id}/evaluate`, 'POST'), setE2, r => { setMsg((r.decision ? `Decided: ${r.decision.decision} (${sp(r.decision.state)}). ` : `${r.note}. `) + `Nothing was placed: ${(r.why_not_placed ?? []).join('; ')}`); reload(); })}>Decide now</button></span>}</td></tr>)}
        {!(d?.items ?? []).length && <tr><td colSpan={11} className="cfg-note">No watches yet: add one below, or use "Watch" in the instrument cockpit.</td></tr>}</tbody></table>
    {ctx.canOps && <div className="cfg-form sck-form" role="form" aria-label="Watch form"><h4>{edit ? `Change ${edit.broker_symbol} ${edit.timeframe}` : 'New watch'}</h4>
      <TargetPick value={form.target} change={v => setForm({ ...form, target: v })} tf={form.timeframe} setTf={v => setForm({ ...form, timeframe: v })} />
      <label>Orders to <select aria-label="Watch trade account" value={form.trade_account_id} onChange={set('trade_account_id')}><option value="">— none (show only) —</option>
        {accounts.map(a => <option key={a.id} value={a.id}>{a.code}</option>)}</select></label>
      <label>Mode <select aria-label="Watch mode" value={form.mode} onChange={set('mode')}><option value="SHOW">Show (alert only)</option><option value="ASK">Ask (approve each)</option><option value="AUTO">Auto (place)</option></select></label>
      <label>Pick <select aria-label="Watch pick" value={form.pick} onChange={set('pick')}><option value="AUTO">proven views (Brain)</option><option value="MANUAL">my formulas</option></select></label>
      {form.pick === 'MANUAL' && <label>Formulas <input aria-label="Watch formulas" value={form.kinds} onChange={set('kinds')} placeholder="EMA_TREND,SUPERTREND" /></label>}
      <label><input type="checkbox" checked={form.include_candidates} onChange={e => setForm({ ...form, include_candidates: e.target.checked })} /> include candidates (research only)</label>
      <label>Risk % <input aria-label="Watch risk" value={form.risk_pct} onChange={set('risk_pct')} /></label>
      <label>Order mode <select aria-label="Watch order mode" value={form.order_mode} onChange={set('order_mode')}><option value="PAPER">paper</option><option value="BROKER">broker</option></select></label>
      <label>Status <select aria-label="Watch status" value={form.status} onChange={set('status')}><option>ACTIVE</option><option>PAUSED</option></select></label>
      <label>Reason <input aria-label="Watch reason" value={form.reason} onChange={set('reason')} placeholder="why (at least 5 characters)" /></label>
      {form.order_mode === 'BROKER' && <p className="sck-warn" role="note">Broker orders: real-money accounts follow your LIVE controls and four-eyes rules.</p>}
      <div className="cfg-actions"><button type="button" className="primary" disabled={!form.target || form.reason.trim().length < 5} onClick={() => void save()}>{edit ? 'Save watch' : 'Add watch'}</button>
        {edit && <button type="button" onClick={() => { setEdit(null); setForm(blank); }}>Cancel</button>}
        {edit && <button type="button" onClick={() => void act(() => api(`cockpit/watches/${edit.id}`, 'DELETE', { reason: form.reason || 'remove the watch' }), setE2, () => { setEdit(null); setForm(blank); reload(); })}>Delete</button>}</div>
    </div>}
  </div>;
}

export function ResearchPane({ ctx }: { ctx: Ctx }) {
  const [status, setStatus] = useState(''), [tf, setTf] = useState(''), [sym, setSym] = useState(''), [kind, setKind] = useState('');
  const qs = new URLSearchParams(Object.entries({ status, tf, symbol: sym, kind }).filter(([, v]) => v) as [string, string][]).toString();
  const [cells, err, reload] = useData<Row>(`cockpit/truth/cells${qs ? `?${qs}` : ''}`, 60_000, [qs]);
  const [runs, , reloadRuns] = useData<Row>('cockpit/truth/runs', 20_000);
  const [scope, setScope] = useState({ timeframes: '', instruments: '', kinds: '' });
  const [e2, setE2] = useState(''), [msg, setMsg] = useState('');
  const [card, setCard] = useState<Row | null>(null);   // 1.40.6: a research cell opens its formula card here
  const cardRef = useRef<HTMLDivElement>(null);
  const openCell = (c: Row) => { setCard(card?.id === c.id ? null : c); window.setTimeout(() => cardRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }), 0); };
  const cardQ = card ? `account_id=${card.account_id}&symbol=${encodeURIComponent(card.broker_symbol)}&tf=${card.timeframe}` : '';
  const run = () => act(() => api('cockpit/truth/run', 'POST', { timeframes: scope.timeframes ? scope.timeframes.split(',').map(s => s.trim()) : [],
    instruments: scope.instruments ? scope.instruments.split(',').map(s => s.trim()) : [], kinds: scope.kinds ? scope.kinds.split(',').map(s => s.trim().toUpperCase()) : [] }),
    setE2, () => { setMsg('Research run started.'); reloadRuns(); });
  const counts: Row = cells?.counts ?? {};
  return <div>
    <Info intro="The research factory measures every signal formula on every collected instrument and timeframe each night, and moves each through statuses: Candidate → Validated (passes every bar) → Production (a Risk approver) → Watch (failed a run or drifted live) → Retired. Only Validated and Production formulas can reach execution.">
      Promotion bars: enough independent cases, edge over a random-direction baseline after costs, t ≥ the minimum, false-discovery q across the whole run, calibration error and positive years — all in the research settings.</Info>
    <Kpis items={(['PRODUCTION', 'VALIDATED', 'WATCH', 'CANDIDATE', 'NEEDS_DATA', 'RETIRED'] as const).map(s => [sp(s), counts[s] ?? 0] as [string, ReactNode])} />
    {(ctx.canOps || ctx.canRisk) && <div className="intel-bar" role="group" aria-label="Run research">
      <input aria-label="Run timeframes" placeholder="timeframes (empty = settings)" value={scope.timeframes} onChange={e => setScope({ ...scope, timeframes: e.target.value })} />
      <input aria-label="Run instruments" placeholder="symbols (empty = collection plans)" value={scope.instruments} onChange={e => setScope({ ...scope, instruments: e.target.value })} />
      <input aria-label="Run formulas" placeholder="formulas (empty = every signal)" value={scope.kinds} onChange={e => setScope({ ...scope, kinds: e.target.value })} />
      <button type="button" className="primary" onClick={() => void run()}>Run now</button></div>}
    <Msg error={err || e2} notice={msg} />
    <Homes />
    <h4>Runs</h4>
    <table className="cfg-table compact" aria-label="Research runs"><thead><tr><th>Started</th><th>Trigger</th><th>By</th><th>Status</th><th>Cells</th><th>Validated</th><th>Needs data</th><th>Errors</th></tr></thead>
      <tbody>{(runs?.items ?? []).map((r: Row) => <tr key={r.id}><td>{ago(r.started_at)}</td><td>{sp(r.trigger)}</td><td>{r.started_by}</td><td>{pill(r.status, r.status === 'FAILED' ? 'live' : '')}</td>
        <td>{r.stats?.cells ?? '–'}</td><td>{r.stats?.validated ?? '–'}</td><td>{r.stats?.needs_data ?? '–'}</td><td><small>{r.error || (r.stats?.errors ?? []).slice(0, 2).join('; ')}</small></td></tr>)}
        {!(runs?.items ?? []).length && <tr><td colSpan={8} className="cfg-note">No run yet.</td></tr>}</tbody></table>
    <h4>Cells</h4>
    <div className="intel-bar"><select aria-label="Cell status" value={status} onChange={e => setStatus(e.target.value)}><option value="">every status</option>
      {['PRODUCTION', 'VALIDATED', 'WATCH', 'CANDIDATE', 'NEEDS_DATA', 'RETIRED'].map(s => <option key={s} value={s}>{sp(s)}</option>)}</select>
      <select aria-label="Cell timeframe" value={tf} onChange={e => setTf(e.target.value)}><option value="">every timeframe</option>{TFS.map(x => <option key={x}>{x}</option>)}</select>
      <input aria-label="Cell symbol" placeholder="symbol" value={sym} onChange={e => setSym(e.target.value.toUpperCase())} />
      <input aria-label="Cell formula" placeholder="formula" value={kind} onChange={e => setKind(e.target.value.toUpperCase())} />
      <button type="button" onClick={reload}>Refresh</button><small>click a row to open its card (status, evidence, promote)</small></div>
    <div ref={cardRef}>{card && <FormulaCard q={cardQ} kind={card.kind} close={() => setCard(null)} ctx={ctx} done={reload} />}</div>
    <div className="sck-scroll"><table className="cfg-table compact" aria-label="Research cells"><thead><tr><th>Formula</th><th>Instrument</th><th>TF</th><th>Status</th><th>Events</th><th>P TP1</th><th>Baseline</th>
      <th>Edge R</th><th>t</th><th>q</th><th>Calib.</th><th>Years +</th><th>Why not / reason</th></tr></thead>
      <tbody>{(cells?.items ?? []).map((c: Row) => <tr key={c.id} className={`sck-click${card?.id === c.id ? ' sel' : ''}`} title="Open this formula's card" onClick={() => openCell(c)}><td><b>{c.kind}</b></td><td>{c.broker_symbol} <small>{c.account_code}</small></td><td>{c.timeframe}</td>
        <td>{pill(c.status, STATUS_CLS[c.status])}</td><td>{c.n_events}</td><td>{pct(c.p_tp1, 1)}</td><td>{pct(c.baseline_p, 1)}</td>
        <td className={(c.edge_r ?? 0) > 0 ? 'up' : 'down'}>{f(c.edge_r, 3)}</td><td>{f(c.t_stat, 1)}</td><td>{f(c.q_value, 3)}</td><td>{f(c.ece, 3)}</td><td>{pct(c.stability)}</td>
        <td><small>{(c.why_not ?? []).join('; ') || c.status_reason}</small></td></tr>)}
        {!(cells?.items ?? []).length && <tr><td colSpan={13} className="cfg-note">No cells: run the research.</td></tr>}</tbody></table></div>
  </div>;
}

const GROUPS: [string, string[]][] = [
  ['Trade replay', ['sl_atr', 'tp1_atr', 'tp2_atr', 'partial', 'breakeven', 'atr_period', 'horizon', 'slippage_bps', 'commission_bps']],
  ['Events', ['threshold', 'buckets']],
  ['Context', ['path', 'event_window_hours', 'context_symbols']],
  ['Estimation and validation', ['prior_strength', 'folds', 'embargo_bars', 'min_cases', 't_min', 'fdr_q', 'ece_max', 'stability_min', 'retire_after', 'events_kept']],
  ['Factory', ['enabled', 'run_hour_utc', 'timeframes', 'max_instruments', 'history_bars', 'instruments', 'kinds']],
  ['Live truth', ['live_min', 'live_z_alarm']],
  ['Combination Brain', ['brain_statuses', 'cluster_corr', 'cluster_window', 'min_regime_cases', 'conflict_min_p', 'conflict_margin', 'weight_cap', 'weight_halflife',
    'weight_shrink', 'take_p', 'kelly_fraction', 'size_cap', 'currency_budget', 'top_k', 'meta_l2', 'meta_min_events']],
  ['Plan', ['entry', 'sl_mode', 'min_plan_r', 'valid_bars', 'max_bar_age', 'order_lifetime', 'valuation_max_age_min', 'valuation_stale', 'tp1_stop', 'tp1_stop_basis', 'structure_bars', 'sl_min_atr', 'sl_max_atr']],
  ['Evidence grades', ['grade_overrides']],
];

export function SettingsPane({ ctx }: { ctx: Ctx }) {
  const [d, err, reload] = useData<Row>('cockpit/settings', 0);
  const [val, setVal] = useState<Row | null>(null), [reason, setReason] = useState('');
  const [e2, setE2] = useState(''), [msg, setMsg] = useState('');
  useEffect(() => { if (d) setVal(Object.fromEntries(Object.entries(d.value).map(([k, v]) => [k, typeof v === 'object' ? JSON.stringify(v) : v]))); }, [d?.version]);
  if (!d || !val) return <p>Loading the research settings…</p>;
  const admin = (ctx.user.roles ?? []).includes('ADMIN');
  const save = () => { let parsed: Row;
    try { parsed = Object.fromEntries(Object.entries(val).map(([k, v]) => [k, typeof d.defaults[k] === 'object' ? JSON.parse(String(v)) : typeof d.defaults[k] === 'number' ? Number(v) : v])); }
    catch { setE2('A list or table field is not valid JSON.'); return; }
    void act(() => api('cockpit/settings', 'PUT', { value: parsed, version: d.version, reason }), setE2, () => { setMsg('Saved: the next run and every cockpit use these settings.'); setReason(''); reload(); }); };
  return <div>
    <Info intro="How the truth is measured and how the Brain decides. Changing these changes every cell at the next run; each change is versioned and audited.">Lists and tables are JSON, e.g. ["H1","H4"] or {"{\"EURUSD\": \"XAUUSD\"}"}.</Info>
    <Msg error={err || e2} notice={msg} />
    <p><small>Version {d.version} · by {d.updated_by ?? '–'} {d.updated_at ? ago(d.updated_at) : ''}</small></p>
    {GROUPS.map(([g, keys]) => <fieldset key={g} className="sck-set"><legend>{g}</legend>
      {keys.map(k => <label key={k}><span>{sp(k)}</span>{typeof d.defaults[k] === 'boolean'
        ? <input type="checkbox" aria-label={k} disabled={!admin} checked={!!val[k]} onChange={e => setVal({ ...val, [k]: e.target.checked })} />
        : <input aria-label={k} disabled={!admin} value={String(val[k] ?? '')} onChange={e => setVal({ ...val, [k]: e.target.value })} />}
        <small>default {JSON.stringify(d.defaults[k])}</small></label>)}</fieldset>)}
    {admin ? <div className="intel-bar"><input aria-label="Settings reason" placeholder="reason (at least 5 characters)" value={reason} onChange={e => setReason(e.target.value)} />
      <button type="button" className="primary" disabled={reason.trim().length < 5} onClick={save}>Save settings</button></div>
      : <p className="cfg-note">Only an administrator changes the research settings.</p>}
  </div>;
}

function GradesPane() {
  const [d] = useData<Row>('cockpit/grades', 0);
  return <table className="cfg-table compact" aria-label="Evidence grades"><thead><tr><th>Formula</th><th>Family</th><th>Role</th><th>Grade</th><th>Evidence</th></tr></thead>
    <tbody>{(d?.items ?? []).map((g: Row) => <tr key={g.kind}><td><b>{g.kind}</b> <small>{g.label}</small></td><td>{g.family}</td><td>{sp(g.role)}</td><td>{g.grade}</td><td><small>{g.source}</small></td></tr>)}</tbody></table>;
}

export default function Cockpit() {
  return <StageShell view="Cockpit" title="Signal cockpit" single allPanels={false} defaultSection="instrument" sections={[
    { id: 'instrument', label: 'Instrument cockpit', group: 'Work', hint: 'Every formula on one instrument: strength, measured probability, the Brain, the plan and the chart', render: ctx => <InstrumentPane ctx={ctx} /> },
    { id: 'decisions', label: 'Decisions', group: 'Work', hint: 'Plans held for approval, placed, rejected, expired', render: ctx => <DecisionsPane ctx={ctx} /> },
    { id: 'research', label: 'Research factory', group: 'Monitor', hint: 'Runs and every formula × instrument × timeframe with its status', render: ctx => <FormulaProof ctx={ctx} /> },
    { id: 'watches', label: 'Watches', group: 'Configure', hint: 'Which instruments are decided on every bar, and Show / Ask / Auto', render: ctx => <WatchesPane ctx={ctx} /> },
    { id: 'settings', label: 'Research settings', group: 'Configure', hint: 'Barriers, costs, validation bars, the Brain and the plan', render: ctx => <SettingsPane ctx={ctx} /> },
    { id: 'grades', label: 'Evidence grades', group: 'Overview', hint: 'A institutional or peer-reviewed · B practitioner · C unproven', render: () => <GradesPane /> },
  ]} />;
}
