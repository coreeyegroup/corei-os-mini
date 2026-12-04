/* Options cockpit — the professional one-screen trading view of an Options desk (release 1.0.0).
 *
 * Why it exists: a trader must answer five questions in seconds — what is the market doing, what should I do, with which
 * contract, how much can I lose, how did this signal do before — without crossing four levels of tabs or opening settings
 * scattered over three columns. The cockpit puts the options intelligence (regime, forecast, the trade with the best
 * expected value after costs) beside the chart and the chain, with orders, positions, the journal, the signal report and
 * every input's value one dock tab away, and all of the desk's F&O settings in one drawer with presets and a diff.
 * Purpose: `Cockpit` (watchlist · chart + chain · signal card + trade ticket · dock), `CockpitSettings` (the drawer),
 * `useFnoIntel` (the /api/oc/intel hook).
 * Must never: send an order itself (a trade becomes a basket only through FnoBasket → risk → the order engine, paper by
 * default), present the prior forecast as calibrated, hide a missing input, or save on its own (the desk's Save writes the
 * whole config; the drawer shows what will change).
 * Dependencies: React, Configuration.api, StageShell (useData, Msg, pill), OptionsDesk (blocks reused unchanged), /api/oc/*.
 * Consumers: DeskControl (Options desk, view "Cockpit"). Architectural position: UI over fno.intelligence and fno.signals.
 */
import { useState, type ReactNode } from 'react';
import { api } from './Configuration';
import { Msg, pill, useData, type Row } from './StageShell';
import { ExpiryPick, FnoBasket, FnoBaskets, FnoCoverage, FnoJournal, FnoPositions, MiniChain, OPTIONS_DEFAULT, ruleOf, setRuleOf, useFnoPlans } from './OptionsDesk';
import { IST } from './userSettings';
import './options-cockpit.css';

type S = Record<string, any>;
const fmt = (v: any, d = 2) => { const x = v === null || v === undefined || v === '' ? NaN : Number(v); return isFinite(x) ? x.toLocaleString('en-IN', { maximumFractionDigits: d }) : '—'; };
const pct = (v: any, d = 0) => v == null ? '—' : `${(Number(v) * 100).toFixed(d)}%`;
const REG: Record<string, [string, string]> = { TREND_UP: ['Trend up', 'ok'], TREND_DOWN: ['Trend down', 'bad'], RANGE: ['Range', ''], BREAKOUT_PENDING: ['Breakout pending', 'warn'],
  VOL_EXPANSION: ['Volatility expanding', 'warn'], PIN: ['Expiry pin', 'warn'], MIXED: ['Mixed', ''], EVENT: ['Event ahead', 'warn'] };

export const useFnoIntel = (opt: S, deskId: string, tick: number, engine: Record<string, number | null>) => useFnoPlans(opt, deskId, tick, engine, 'oc/intel');

/** The direction gauge: p(up) on a 0–100% bar with the 50% line and the desk's edge threshold. */
function Gauge({ p, edge }: { p: number; edge: number }) {
  const up = p >= edge, dn = p <= 1 - edge;
  return <div className="ck-gauge" role="meter" aria-label="Probability the index is up" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p * 100)}>
    <div className="ck-gauge-bar"><i className={up ? 'up' : dn ? 'down' : ''} style={{ left: `${Math.min(p, 0.5) * 100}%`, width: `${Math.abs(p - 0.5) * 100}%` }} />
      <b style={{ left: '50%' }} /><em style={{ left: `${edge * 100}%` }} /><em style={{ left: `${(1 - edge) * 100}%` }} /></div>
    <div className="ck-gauge-n"><span className={up ? 'od-pos' : dn ? 'od-neg' : ''}>{pct(p)}</span> <small>up</small></div>
  </div>;
}

/** The index at the horizon: 5–95% range with the 25–75% box, the median and the spot. */
function Range({ q, spot }: { q: Record<string, number>; spot: number }) {
  const lo = q['5'], hi = q['95'], w = hi - lo || 1, x = (v: number) => `${Math.max(0, Math.min(100, (v - lo) / w * 100))}%`;
  return <div className="ck-range" aria-label="Forecast range of the index">
    <div className="ck-range-bar"><i style={{ left: x(q['25']), width: `calc(${x(q['75'])} - ${x(q['25'])})` }} /><b style={{ left: x(q['50']) }} title="median" /><em style={{ left: x(spot) }} title="spot now" /></div>
    <div className="ck-range-n"><span>{fmt(lo, 0)}</span><span>median <b>{fmt(q['50'], 0)}</b></span><span>{fmt(hi, 0)}</span></div>
  </div>;
}

/** What the market is doing and what the intelligence expects, with every reason and its own reliability. */
export function SignalCard({ x, err, opt, onRecord }: { x?: Row; err?: string; opt: S; onRecord: () => Promise<Row> }) {
  const [msg, setMsg] = useState(''), [e2, setE2] = useState('');
  if (!x) return <section className="ck-card" aria-label="Signal"><h4>Signal</h4><p className="cfg-note">{err || 'Reading…'}</p></section>;
  const r = x.regime, f = x.forecast, ft = x.features, [rl, rc] = REG[r.regime] ?? [r.regime, ''];
  const edge = Number(opt.intel?.min_prob_edge ?? 0.55), stale = x.read_age_s > Number(opt.max_read_age_s ?? 180);
  return <section className="ck-card" aria-label="Signal">
    <header><h4>{x.underlying} <small>{x.expiry} · {x.expiry_source?.toLowerCase?.() ?? ''}</small></h4>
      <span className={`ck-age ${stale ? 'stale' : ''}`} title="age of the option-chain read this signal used">read {x.read_age_s < 120 ? `${x.read_age_s} s` : `${Math.round(x.read_age_s / 60)} min`} ago</span></header>
    <div className="ck-regime"><span className={`ck-chip ${rc}`}>{rl}</span> <small>{r.confidence}% · {r.why.join('; ')}</small></div>
    <p className="ck-play">{r.playbook}</p>
    {ft.event != null && <div className="ck-kv"><span>Next event</span><b className={ft.event_in_horizon ? 'cfg-error-text' : ''}>{ft.event}</b>
      <small>{ft.event_minutes != null ? (ft.event_minutes < 600 ? `in ${Math.round(ft.event_minutes)} min` : `in ${(ft.event_minutes / 1440).toFixed(1)} days`) : ''}{ft.event_in_horizon ? ' · inside the holding horizon' : ''}</small></div>}
    <div className="ck-kv"><span>Next {f.horizon_min} min</span><Gauge p={f.p_up} edge={edge} />
      <span className={`ck-chip ${f.calibration.state === 'PRIOR' ? 'warn' : 'ok'}`} title={f.calibration.note ?? `fitted on ${f.calibration.n} labelled signals`}>
        {f.calibration.state === 'MODEL' ? `${f.calibration.model} · ${f.calibration.n} labels` : f.calibration.state === 'CALIBRATED' ? `calibrated · ${f.calibration.n}` : `prior · ${f.calibration.n} labelled`}</span></div>
    {f.models && Object.keys(f.models).length > 1 && <div className="ck-kv"><span>Models</span><small>{Object.entries(f.models).map(([k, v]) => `${k} ${pct(v)}${k === f.model_used ? ' ✓' : ''}`).join(' · ')}</small></div>}
    {f.distribution && <><div className="ck-kv"><span>Index range</span><small>σ {fmt(f.distribution.sigma, 0)} pts · vol {fmt(f.distribution.vol_used, 1)}%</small></div>
      <Range q={f.distribution.quantiles} spot={ft.spot} /></>}
    <div className="ck-kv"><span>Option prices (IV)</span><b className={f.p_iv_up >= 0.55 ? 'od-pos' : f.p_iv_up <= 0.45 ? 'od-neg' : ''}>{f.p_iv_up >= 0.55 ? 'rising' : f.p_iv_up <= 0.45 ? 'falling' : 'steady'}</b>
      <small>{pct(f.p_iv_up)} · expected {f.iv_change_expected >= 0 ? '+' : ''}{fmt(f.iv_change_expected, 2)} pts · ATM IV {fmt(ft.atm_iv, 1)} · IV rank {fmt(ft.iv_rank, 0)}</small></div>
    <h5 className="ck-h">Why</h5>
    <ul className="ck-why">{f.contributions.slice(0, 6).map((c: Row) => <li key={c.key}><span>{c.label}</span>
      <i className={c.contribution >= 0 ? 'up' : 'down'} style={{ width: `${Math.min(100, Math.abs(c.contribution) * 120)}%` }} /><b>{c.contribution >= 0 ? '+' : ''}{c.contribution.toFixed(2)}</b></li>)}</ul>
    {(f.missing.length > 0 || x.missing.length > 0) && <p className="ck-missing" title={x.missing.join('\n')}>Not used (no data): {[...f.missing, ...x.missing.map((m: string) => m.split(':')[0])].filter((v, i, a) => a.indexOf(v) === i).join(', ')}</p>}
    <div className="od-row"><button type="button" onClick={() => onRecord().then(d => { setMsg(d.signal_id ? `Recorded signal ${String(d.signal_id).slice(0, 8)} — labelled after ${f.horizon_min} min.` : 'Already recorded for this read.'); setE2(''); }).catch(e => setE2(String(e.message ?? e)))}>Record signal</button>
      <small>Momentum baseline {pct(f.p_momentum)} · model {f.model}</small></div>
    <Msg error={e2} notice={msg} />
  </section>;
}

/** The trades worth taking, by expected value per rupee at risk after every Indian cost, and the chosen one as a basket. */
export function TradeTicket({ x }: { x?: Row }) {
  const [pick, setPick] = useState(0), [all, setAll] = useState(false);
  if (!x) return null;
  const t = x.trade, cands: Row[] = (t.candidates ?? []).filter((c: Row) => !(c.why_not ?? []).length), ch = t.chosen;
  const c = cands[pick] ?? null, isChosen = !!ch && c && pick === 0;
  return <section className="ck-card" aria-label="Trade ticket">
    <header><h4>Trade</h4><span className={`ck-chip ${t.decision === 'PLAN' ? 'ok' : t.decision === 'HOLD' ? 'warn' : ''}`}>{t.decision}</span>
      <small>{t.evaluated} trades valued · {t.exchange} costs · hold {t.horizon_min} min</small></header>
    {t.evidence === 'PRIOR' && <p className="ck-evidence" role="note">The expected values rest on the uncalibrated prior forecast: trade them on paper until the Signal report shows an edge.</p>}
    {!!t.held?.length && <ul className="ck-held">{t.held.map((h: string) => <li key={h}>{h}</li>)}</ul>}
    {cands.length > 0 && <div className="ck-cands" role="tablist" aria-label="Best trades">{cands.slice(0, 3).map((k, i) =>
      <button key={i} role="tab" aria-selected={pick === i} className={pick === i ? 'on' : ''} onClick={() => setPick(i)}>
        <b>{k.label}</b><small>{k.legs.map((l: Row) => `${l.side === 'BUY' ? '+' : '−'}${l.strike} ${l.kind}`).join(' ')}</small>
        <span className={Number(k.ev_lot) >= 0 ? 'od-pos' : 'od-neg'}>EV ₹{fmt(k.ev_lot, 0)}/lot</span><small>PoP {pct(k.pop)} · max loss ₹{fmt(k.max_loss_lot, 0)}</small></button>)}</div>}
    {c && <dl className="ck-dl">
      <dt>{c.debit ? 'Debit' : 'Credit'} per unit</dt><dd>₹{c.net_entry}</dd>
      <dt>Expected value</dt><dd className={Number(c.ev_lot) >= 0 ? 'od-pos' : 'od-neg'}>₹{fmt(c.ev_lot)} per lot <small>({fmt(c.ev_per_risk * 100, 1)}% of the risk)</small></dd>
      <dt>Probability of profit</dt><dd>{pct(c.pop)} <small>after costs, at the horizon</small></dd>
      <dt>Max loss</dt><dd>₹{fmt(c.max_loss_lot)} per lot {c.defined_risk ? <small>(exact at expiry, with costs)</small> : <small className="cfg-error-text">(stress 1-in-100 × 1.5: the loss is not capped)</small>}</dd>
      <dt>Costs</dt><dd title={Object.entries(c.costs_lot).filter(([k]) => !['rates', 'on', 'exchange_name', 'total'].includes(k)).map(([k, v]) => `${k} ₹${v}`).join('\n')}>₹{c.costs_lot.total} per lot <small>STT ₹{c.costs_lot.stt} · exchange ₹{c.costs_lot.exchange} · GST ₹{c.costs_lot.gst} · brokerage ₹{c.costs_lot.brokerage}</small></dd>
      <dt>Greeks per lot</dt><dd><small>Δ {fmt(c.greeks_lot.delta, 1)} · Γ {fmt(c.greeks_lot.gamma, 4)} · Θ ₹{fmt(c.greeks_lot.theta, 0)}/day · ν ₹{fmt(c.greeks_lot.vega, 0)}/pt</small></dd>
      {isChosen && <><dt>Size</dt><dd><b>{ch.lots} lot(s)</b> · qty {ch.qty} · max loss ₹{fmt(ch.max_loss_rupees)} · EV ₹{fmt(ch.ev_rupees)}</dd>
        <dt>Exit</dt><dd>{ch.exit_rule}<br /><small>index target {Array.isArray(ch.index_target) ? '' : fmt(ch.index_target, 0)} · index stop {Array.isArray(ch.index_stop) ? ch.index_stop.map((v: number) => fmt(v, 0)).join(' / ') : fmt(ch.index_stop, 0)}</small></dd></>}
    </dl>}
    {c && <FnoBasket underlying={x.underlying} expiry={x.expiry} label={c.label} held={t.held}
      exitPlan={isChosen ? { debit: !!ch.debit, entry_value: ch.entry, stop_value: Number(ch.stop_value) > 0 ? ch.stop_value : null, target_value: Number(ch.target_value) > 0 ? ch.target_value : null, exit_after_min: ch.time_exit_min } : null}
      legs={c.legs.map((l: Row) => ({ strike: l.strike, kind: l.kind, side: l.side, lots: isChosen ? ch.lots : 1 }))} />}
    <details open={all} onToggle={e => setAll((e.target as HTMLDetailsElement).open)}><summary>Every structure (best of each) and why not</summary>
      <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>Structure</th><th>Legs</th><th>EV / lot</th><th>PoP</th><th>Max loss / lot</th><th>Why not</th></tr></thead>
        <tbody>{(t.by_structure ?? []).map((k: Row) => <tr key={k.structure}><td>{k.label}</td><td><small>{k.legs.map((l: Row) => `${l.side === 'BUY' ? '+' : '−'}${l.strike} ${l.kind}`).join(' ')}</small></td>
          <td className={Number(k.ev_lot) >= 0 ? 'od-pos' : 'od-neg'}>₹{fmt(k.ev_lot, 0)}</td><td>{pct(k.pop)}</td><td>₹{fmt(k.max_loss_lot, 0)}{k.defined_risk ? '' : ' *'}</td>
          <td><small>{(k.why_not ?? []).join('; ') || '—'}</small></td></tr>)}</tbody></table></div>
      <small>* not defined risk: a stress loss, not a cap.</small></details>
  </section>;
}

/** How the forecasts did: Brier score against momentum and a coin flip, calibration, per regime, the chosen trades' marks. */
export function SignalReport({ focus, horizon, minSamples = 200 }: { focus: string; horizon: number; minSamples?: number }) {
  const [days, setDays] = useState(30), [src, setSrc] = useState('');
  const [ms] = useData<Row>(`oc/intel/models?underlying=${focus}&horizon=${horizon}&min_samples=${minSamples}`, 300_000, [focus, horizon, minSamples]);
  const [d, err] = useData<Row>(`oc/intel/report?underlying=${focus}&horizon=${horizon}&days=${days}${src ? `&source=${src}` : ''}`, 60_000, [focus, horizon, days, src]);
  return <section className="od-block" aria-label="Signal report">
    <div className="od-row">Last <select aria-label="Report days" value={days} onChange={e => setDays(Number(e.target.value))}>{[7, 30, 90, 365].map(n => <option key={n} value={n}>{n} days</option>)}</select>
      <select aria-label="Report source" value={src} onChange={e => setSrc(e.target.value)}><option value="">desk + shadow</option><option value="DESK">desk only</option><option value="SHADOW">shadow only</option></select>
      <small>{focus} · horizon {horizon} min · labelled from the first read after the horizon</small></div>
    <Msg error={err} />
    {d && <>
      <p className={d.verdict.startsWith('EDGE') ? 'od-pos' : d.verdict.startsWith('NO_EDGE') ? 'cfg-error-text' : 'cfg-note'}><b>{d.verdict.split(':')[0].replace('_', ' ')}</b>{d.verdict.slice(d.verdict.indexOf(':'))}</p>
      <dl className="ck-dl ck-dl-row"><dt>Labelled</dt><dd>{d.n} <small>({d.pending} waiting)</small></dd><dt>Brier model</dt><dd>{d.brier.model ?? '—'}</dd>
        <dt>Momentum</dt><dd>{d.brier.momentum ?? '—'}</dd><dt>Coin flip</dt><dd>{d.brier.coin_flip ?? '—'}</dd><dt>Hit rate</dt><dd>{d.hit_rate == null ? '—' : `${d.hit_rate}% of ${d.called}`}</dd>
        <dt>Trades marked</dt><dd>{d.trades.n ? `${d.trades.n} · avg ₹${fmt(d.trades.avg_pnl_lot)} / lot · ${d.trades.win_rate}% up` : '—'}</dd></dl>
      <div className="ck-two">
        <div className="cfg-scroll"><table className="cfg-table compact" aria-label="Calibration"><thead><tr><th>p(up)</th><th>n</th><th>Predicted</th><th>Observed</th></tr></thead>
          <tbody>{d.bins.map((b: Row) => <tr key={b.from}><td>{pct(b.from)}–{pct(b.to)}</td><td>{b.n}</td><td>{pct(b.predicted)}</td><td className={Math.abs(b.observed - b.predicted) > 0.1 ? 'cfg-error-text' : ''}>{pct(b.observed)}</td></tr>)}
            {!d.bins.length && <tr><td colSpan={4} className="cfg-note">No labelled signals yet: shadow signals are recorded on every scheduled read.</td></tr>}</tbody></table></div>
        <div className="cfg-scroll"><table className="cfg-table compact" aria-label="By regime"><thead><tr><th>Regime</th><th>n</th><th>Brier</th><th>Momentum</th><th>Hit</th></tr></thead>
          <tbody>{d.regimes.map((g: Row) => <tr key={g.regime}><td>{(REG[g.regime] ?? [g.regime])[0]}</td><td>{g.n}</td><td>{g.brier}</td><td>{g.brier_momentum}</td><td>{g.hit_rate == null ? '—' : `${g.hit_rate}%`}</td></tr>)}</tbody></table></div>
      </div>
      <h5 className="ck-h">Models</h5>
      <div className="cfg-scroll"><table className="cfg-table compact" aria-label="Forecast models"><thead><tr><th>Model</th><th>Available</th><th>Trained on</th><th>Holdout Brier</th><th>Brier on these signals</th><th>About</th></tr></thead>
        <tbody>{(ms?.items ?? []).map((m: Row) => { const r = (d.models ?? []).find((x: Row) => x.model === m.id);
          return <tr key={m.id}><td>{m.id}</td><td>{m.available ? pill('yes', 'ok') : <small className="cfg-error-text">{m.reason}</small>}</td><td>{m.trained_on || '—'}</td><td>{m.holdout_brier ?? '—'}</td>
            <td>{r ? `${r.brier} (${r.n})` : '—'}</td><td><small>{m.label}</small></td></tr>; })}</tbody></table></div>
    </>}
  </section>;
}

/** The market events calendar (RBI, budget, CPI, Fed, results …): the intelligence's EVENT input; add one or import a CSV. */
export function EventsPanel({ focus }: { focus: string }) {
  const [d, err, reload] = useData<Row>('oc/events?days=60&back=3', 60_000);
  const [f, setF] = useState<Row>({ at: '', name: '', kind: 'CENTRAL_BANK', impact: 'HIGH', underlyings: '' }), [csv, setCsv] = useState(''), [why, setWhy] = useState('');
  const [msg, setMsg] = useState(''), [e2, setE2] = useState('');
  const done = (m: string) => { setMsg(m); setE2(''); reload(); };
  const add = () => api('oc/events', 'POST', { ...f, underlyings: String(f.underlyings).split(/[,; ]+/).filter(Boolean) }).then(() => done('Event added.')).catch(e => setE2(String(e.message ?? e)));
  const imp = () => api('oc/events/import', 'POST', { csv, source: 'csv import' }).then(r => done(`Imported ${r.added}, already there ${r.already}${r.errors.length ? `, ${r.errors.length} row(s) with errors: ${r.errors.slice(0, 3).map((x: Row) => `line ${x.line}: ${x.error}`).join('; ')}` : ''}.`)).catch(e => setE2(String(e.message ?? e)));
  const del = (id: string) => api(`oc/events/${id}?reason=${encodeURIComponent(why)}`, 'DELETE').then(() => done('Event removed.')).catch(e => setE2(String(e.message ?? e)));
  const items: Row[] = d?.items ?? [];
  return <section className="od-block" aria-label="Events calendar">
    <Msg error={err || e2} notice={msg} />
    <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>When (IST)</th><th>Event</th><th>Kind</th><th>Impact</th><th>Underlyings</th><th>Source</th><th /></tr></thead><tbody>
      {items.map(x => <tr key={x.id} className={x.underlyings.length && !x.underlyings.includes(focus) ? 'cfg-note' : ''}><td>{new Intl.DateTimeFormat('en-GB', { timeZone: IST, weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(x.at))}</td>
        <td>{x.name}</td><td>{x.kind.toLowerCase().replace('_', ' ')}</td><td>{pill(x.impact, x.impact === 'HIGH' ? 'bad' : x.impact === 'MEDIUM' ? 'warn' : '')}</td><td>{x.underlyings.join(', ') || 'all'}</td><td><small>{x.source}</small></td>
        <td><button type="button" disabled={why.trim().length < 5} title={why.trim().length < 5 ? 'write a reason first' : 'remove this event'} onClick={() => void del(x.id)}>Remove</button></td></tr>)}
      {d && !items.length && <tr><td colSpan={7} className="cfg-note">No events in the next 60 days: add RBI policy, budget, CPI, Fed and results dates so the forecast knows them.</td></tr>}</tbody></table></div>
    <div className="od-row" role="group" aria-label="Add event">
      <input aria-label="Event time" placeholder="2026-12-05 10:00 (IST)" value={f.at} onChange={e => setF({ ...f, at: e.target.value })} />
      <input aria-label="Event name" placeholder="RBI policy" value={f.name} onChange={e => setF({ ...f, name: e.target.value })} />
      <select aria-label="Event kind" value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}>{['CENTRAL_BANK', 'BUDGET', 'INFLATION', 'GDP', 'FED', 'RESULTS', 'ELECTION', 'EXPIRY', 'GLOBAL', 'OTHER'].map(k => <option key={k} value={k}>{k.toLowerCase().replace('_', ' ')}</option>)}</select>
      <select aria-label="Event impact" value={f.impact} onChange={e => setF({ ...f, impact: e.target.value })}>{['HIGH', 'MEDIUM', 'LOW'].map(k => <option key={k}>{k}</option>)}</select>
      <input aria-label="Event underlyings" placeholder="all (or NIFTY, BANKNIFTY)" value={f.underlyings} onChange={e => setF({ ...f, underlyings: e.target.value })} />
      <button type="button" disabled={f.at.length < 10 || f.name.length < 2} onClick={() => void add()}>Add</button></div>
    <details><summary>Import a CSV (at,name,kind,impact[,underlyings])</summary>
      <textarea aria-label="Events CSV" rows={4} value={csv} onChange={e => setCsv(e.target.value)} placeholder={'at,name,kind,impact,underlyings\n2026-12-05 10:00,RBI policy,CENTRAL_BANK,HIGH,\n2026-12-12,US CPI,INFLATION,MEDIUM,'} />
      <button type="button" disabled={csv.length < 10} onClick={() => void imp()}>Import</button></details>
    <label className="od-row">Reason to remove <input aria-label="Event remove reason" value={why} onChange={e => setWhy(e.target.value)} placeholder="at least 5 characters" /></label>
  </section>;
}

/** Every input of the signal with its value — nothing on screen that the model did not see, nothing the model saw that is hidden. */
function Inputs({ x }: { x?: Row }) {
  if (!x) return null;
  const names: Record<string, string> = { ret_15: 'Index 15 min %', ret_30: 'Index 30 min %', ret_60: 'Index 60 min %', ret_60_sigma: '60-min move (σ)', slope_pct_h: 'Slope %/h', trend_r2: 'Trend R²',
    rv_intraday: 'Realised vol (intraday) %', atm_iv: 'ATM IV %', iv_vs_rv: 'IV − realised', iv_chg_30: 'ATM IV change 30 min', iv_rank: 'IV rank', skew_rr25: 'Skew (25Δ RR)',
    pcr_near: 'PCR near', pcr_chg_30: 'PCR change 30 min', call_wall: 'Call wall', put_wall: 'Put wall', call_wall_shift: 'Call wall moved (60 min)', put_wall_shift: 'Put wall moved (60 min)',
    wall_room: 'Wall room (+ up)', to_flip_sigma: 'Distance to gamma flip (σ)', to_max_pain_sigma: 'To max pain (σ)', gamma_regime: 'Gamma regime', oc_score: 'Option-chain score',
    buildup: 'Build-up', participants: 'Participants (FII)', quality: 'Data quality', vix: 'India VIX', basis: 'Futures basis', min_to_close: 'Minutes to close', days_to_expiry: 'Days to expiry', reads: 'Reads today',
    event: 'Next event', event_minutes: 'Minutes to the event', event_in_horizon: 'Event inside the horizon', events_today: 'Events today' };
  return <div className="cfg-scroll" role="region" aria-label="Signal inputs" tabIndex={0}><table className="cfg-table compact ck-inputs"><tbody>
    {Object.entries(names).map(([k, l]) => <tr key={k}><th>{l}</th><td className={x.features[k] == null ? 'cfg-note' : ''}>{x.features[k] == null ? 'no data' : typeof x.features[k] === 'number' ? fmt(x.features[k], 3) : String(x.features[k])}</td></tr>)}
  </tbody></table>{x.missing.length > 0 && <ul className="ck-missing">{x.missing.map((m: string) => <li key={m}>{m}</li>)}</ul>}</div>;
}

/** The cockpit: watchlist · chart and chain · signal and trade · dock (positions, orders, journal, signal report, inputs). */
export function Cockpit({ opt, setOpt, deskId, focus, setFocus, tick, intel, chart, cov, covReload, session, broker, openSettings }: {
  opt: S; setOpt: (p: S) => void; deskId: string; focus: string; setFocus: (u: string) => void; tick: number; intel: { plans: Record<string, Row>; errs: Record<string, string> };
  chart: ReactNode; cov: Row | null; covReload: () => void; session?: Row | null; broker?: Row | null; openSettings: () => void }) {
  const [dock, setDock] = useState<'positions' | 'orders' | 'journal' | 'report' | 'inputs' | 'events'>('positions');
  const x = intel.plans[focus], ss = session?.[focus];
  const login = (broker?.accounts ?? []).map((a: Row) => `${a.code} ${a.login?.status === 'VALID' || a.login?.status === 'EXPIRING' ? `login ${Math.floor((a.login.minutes_left ?? 0) / 60)} h` : 'login needed'}`);
  const record = () => api('oc/intel', 'POST', { underlying: focus, settings: opt, desk_id: deskId, record: true });
  return <div className="ck" aria-label="Options cockpit">
    <div className="ck-top" role="toolbar" aria-label="Cockpit bar">
      <b>{focus}</b>
      {x && <span>{fmt(x.features.spot)} <small>{x.features.ret_30 != null ? `${x.features.ret_30 >= 0 ? '+' : ''}${fmt(x.features.ret_30, 2)}% 30m` : ''}</small></span>}
      {pill(ss ? (ss.open ? 'market open' : 'market closed') : 'session …', ss?.open ? 'ok' : '')}
      {ss && !ss.open && ss.next_open && <small>opens {new Intl.DateTimeFormat('en-GB', { timeZone: IST, weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(ss.next_open))} IST</small>}
      {login.map((l: string) => <small key={l} className={l.includes('needed') ? 'cfg-error-text' : ''}>{l}</small>)}
      <span className="ck-sp" />
      <small>hold {opt.intel?.horizon_min ?? 60} min · budget ₹{fmt(opt.max_loss, 0)}</small>
      <button type="button" onClick={openSettings} aria-label="Desk settings" title="All F&O settings, presets and what will change (S)">⚙ Settings</button>
    </div>
    {/* 1.3.0: every index's expiry at once — each its own exchange dates (weekly / monthly) or a rolling rule; Save keeps it */}
    <div className="ck-expbar" role="group" aria-label="Expiries">{opt.underlyings.map((u: string) => <label key={u} className={`ck-exp${u === focus ? ' on' : ''}`}>
      <b>{u}</b><ExpiryPick underlying={u} value={ruleOf(opt, u)} onChange={v => setOpt(setRuleOf(opt, u, v))} />
      {intel.plans[u] && <small className="ck-exp-now">trading {intel.plans[u].expiry}</small>}</label>)}
      <small className="ck-exp-help">Each index has its own expiries (NIFTY weekly Tue · SENSEX weekly Thu · others monthly). Save the desk to keep a choice.</small></div>
    <FnoCoverage cov={cov} rule={opt.expiry_rule} reload={covReload} />
    <div className="ck-grid">
      <nav className="ck-rail" aria-label="Watchlist">{opt.underlyings.map((u: string) => { const y = intel.plans[u], g = y ? REG[y.regime.regime] ?? [y.regime.regime, ''] : null;
        return <button key={u} type="button" className={u === focus ? 'on' : ''} aria-current={u === focus ? 'true' : undefined} onClick={() => setFocus(u)}>
          <b>{u}</b><span>{y ? fmt(y.features.spot, 0) : intel.errs[u] ? '—' : '…'}</span>
          {y && <small className="ck-rail-exp">exp {y.expiry}</small>}
          {y ? <><span className={`ck-chip ${g![1]}`}>{g![0]}</span><small>{pct(y.forecast.p_up)} up · {y.trade.decision.toLowerCase()}</small></>
            : <small className="cfg-error-text" title={intel.errs[u]}>{intel.errs[u] ? 'no read' : 'reading…'}</small>}
          {cov?.[u] && cov[u].status !== 'COVERED' && <small className="cfg-error-text">{cov[u].status.replace('_', ' ').toLowerCase()}</small>}</button>; })}</nav>
      <div className="ck-main">
        <div className="ck-chart">{chart}</div>
        <MiniChain underlying={focus} tick={tick} plan={x ? { expiry: x.expiry, levels: x.levels } : undefined} cov={cov?.[focus]} />
      </div>
      <div className="ck-side"><SignalCard x={x} err={intel.errs[focus]} opt={opt} onRecord={record} /><TradeTicket key={`${focus}${x?.snapshot_id}`} x={x} /></div>
    </div>
    <div className="ck-dock">
      <nav className="mw-tabs" role="tablist" aria-label="Cockpit dock">{([['positions', 'Positions'], ['orders', 'Orders'], ['journal', 'Journal'], ['report', 'Signal report'], ['inputs', 'Signal inputs'], ['events', 'Events']] as const).map(([k, l]) =>
        <button key={k} role="tab" aria-selected={dock === k} aria-current={dock === k ? 'page' : undefined} onClick={() => setDock(k)}>{l}</button>)}</nav>
      {dock === 'positions' && <FnoPositions sels={{}} focus={focus} />}
      {dock === 'orders' && <FnoBaskets />}
      {dock === 'journal' && <FnoJournal focus={focus} />}
      {dock === 'report' && <SignalReport focus={focus} horizon={Number(opt.intel?.horizon_min ?? 60)} minSamples={Number(opt.intel?.min_samples ?? 200)} />}
      {dock === 'events' && <EventsPanel focus={focus} />}
      {dock === 'inputs' && <Inputs x={x} />}
    </div>
  </div>;
}

/* ---------- the settings drawer: every F&O setting in one place, presets, and what will change ---------- */
type F = { path: string; label: string; help: string; kind: 'num' | 'bool' | 'time' | 'select' | 'multi' | 'overrides'; opts?: [string, string][]; min?: number; max?: number; step?: number };
const RULES: [string, string][] = [['NEAREST', 'Nearest'], ['CURRENT_WEEK', 'Current week'], ['NEXT_WEEK', 'Next week'], ['CURRENT_MONTH', 'Current month'], ['NEXT_MONTH', 'Next month'], ['MIN_DAYS:7', 'At least 7 days']];
const ULS: [string, string][] = ['NIFTY', 'SENSEX', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50', 'BANKEX', 'SENSEX50'].map(u => [u, u]);
const STRUCTS: [string, string][] = [['LONG_CALL', 'Buy call'], ['LONG_PUT', 'Buy put'], ['BULL_CALL_SPREAD', 'Bull call spread'], ['BEAR_PUT_SPREAD', 'Bear put spread'],
  ['BULL_PUT_SPREAD', 'Bull put spread (credit)'], ['BEAR_CALL_SPREAD', 'Bear call spread (credit)'], ['LONG_STRADDLE', 'Long straddle'], ['LONG_STRANGLE', 'Long strangle'],
  ['IRON_CONDOR', 'Iron condor'], ['SHORT_PUT', 'Sell put (naked)'], ['SHORT_CALL', 'Sell call (naked)'], ['SHORT_STRANGLE', 'Short strangle (naked)'], ['SHORT_STRADDLE', 'Short straddle (naked)']];
export const SECTIONS: [string, F[]][] = [
  ['Universe & expiry', [
    { path: 'underlyings', label: 'Underlyings', help: 'Indices the cockpit watches (watchlist).', kind: 'multi', opts: ULS },
    { path: 'expiry_rule', label: 'Default expiry rule', help: 'Rolls by itself to the next expiry; any underlying can instead take a fixed date below. The scheduled reads must cover it (Read coverage).', kind: 'select', opts: RULES },
    { path: 'expiry_overrides', label: 'Expiry per underlying', help: 'Pick an exact expiry date from the exchange list (fixed dates), or a rolling rule for that index; "desk default" follows the rule above.', kind: 'overrides', opts: RULES }]],
  ['Signal', [
    { path: 'intel.horizon_min', label: 'Holding horizon (min)', help: 'The forecast, the trade value and the time stop are measured over this.', kind: 'num', min: 5, max: 375 },
    { path: 'intel.min_prob_edge', label: 'Directional edge p(up)', help: 'A bullish trade needs p(up) at least this; a bearish one at most 1 − this.', kind: 'num', min: 0.5, max: 0.95, step: 0.01 },
    { path: 'direction_from', label: 'Desk engine in the forecast', help: 'OC: chain only. ENGINE / BOTH: the desk engine score is an input too.', kind: 'select', opts: [['OC', 'Chain only'], ['ENGINE', 'Engine'], ['BOTH', 'Both']] },
    { path: 'intel.model', label: 'Model that decides', help: 'prior-v1 always; logit-v1 and sklearn-gbm once trained on enough labels (Signal report › Models); auto: the best holdout Brier that beats a coin flip.', kind: 'select',
      opts: [['prior-v1', 'Prior (stated weights)'], ['logit-v1', 'Logistic regression (trained)'], ['sklearn-gbm', 'Gradient boosting (scikit-learn)'], ['auto', 'Auto: best measured']] },
    { path: 'intel.trade_through_events', label: 'Trade through events', help: 'Off: no new trade while a high- or medium-impact event is inside the holding horizon.', kind: 'bool' },
    { path: 'intel.use_calibration', label: 'Use calibration', help: 'Replace the prior with the calibration once enough signals are labelled.', kind: 'bool' },
    { path: 'intel.min_samples', label: 'Labels before calibrating', help: 'Labelled signals needed before the calibration is used.', kind: 'num', min: 30, max: 100000 }]],
  ['Trades', [
    { path: 'allowed', label: 'Structures', help: 'What the optimiser may choose; naked sells also need "defined risk only" off.', kind: 'multi', opts: STRUCTS },
    { path: 'defined_risk_only', label: 'Defined risk only', help: 'On: no naked short options (their loss has no cap).', kind: 'bool' },
    { path: 'wing_steps', label: 'Spread width (strikes)', help: 'Width of spreads and condor wings in strike steps.', kind: 'num', min: 1, max: 40 },
    { path: 'intel.strikes_around', label: 'Strikes around ATM', help: 'Candidates within ATM ± this many strikes.', kind: 'num', min: 2, max: 30 },
    { path: 'intel.min_ev', label: 'Minimum EV per lot (₹)', help: 'After costs; below it the trade is not taken.', kind: 'num', min: -100000, max: 100000 },
    { path: 'intel.top_n', label: 'Trades shown', help: 'Best trades listed in the ticket.', kind: 'num', min: 1, max: 10 }]],
  ['Risk & sizing', [
    { path: 'max_loss', label: 'Max loss per trade (₹)', help: 'Lots are sized so the max loss (exact for defined risk) stays within this.', kind: 'num', min: 1, max: 100000000 },
    { path: 'max_lots', label: 'Max lots', help: 'Upper bound on lots whatever the budget.', kind: 'num', min: 1, max: 1000 }]],
  ['Timing', [
    { path: 'no_entry_first_min', label: 'No entry in the first (min)', help: 'Skip the opening minutes.', kind: 'num', min: 0, max: 120 },
    { path: 'no_entry_after', label: 'No entry after (IST)', help: 'Last time for a new trade.', kind: 'time' },
    { path: 'time_exit', label: 'Exit by (IST)', help: 'Every position is closed by this time.', kind: 'time' },
    { path: 'max_read_age_s', label: 'Max read age (s)', help: 'Older chain reads hold the trade (STALE_READ).', kind: 'num', min: 15, max: 3600 },
    { path: 'min_quality', label: 'Min data quality', help: 'Below it the trade is held (DATA_QUALITY).', kind: 'num', min: 0, max: 100 }]],
  ['Liquidity & costs', [
    { path: 'selector.max_spread_pct', label: 'Max bid/ask spread %', help: 'Legs wider than this are excluded.', kind: 'num', min: 0.1, max: 50, step: 0.1 },
    { path: 'selector.min_oi', label: 'Min open interest', help: 'Legs with less OI are excluded.', kind: 'num', min: 0, max: 100000000 },
    { path: 'intel.brokerage_per_order', label: 'Brokerage per order (₹)', help: "Your broker's charge per executed order (statutory charges are added by date).", kind: 'num', min: 0, max: 1000 },
    { path: 'intel.slippage_ticks', label: 'Exit slippage (ticks)', help: 'Beyond half the spread, on exit.', kind: 'num', min: 0, max: 50 }]],
  ['Learning', [
    { path: 'intel.record_shadow', label: 'Shadow signals', help: 'Store a signal on every scheduled read (the data the report and calibration learn from).', kind: 'bool' }]],
];
export const PRESETS: [string, string, S][] = [
  ['Intraday buyer', 'Buy direction with defined risk; short horizon; stricter edge.', { allowed: ['LONG_CALL', 'LONG_PUT', 'BULL_CALL_SPREAD', 'BEAR_PUT_SPREAD'], defined_risk_only: true, 'intel.horizon_min': 45, 'intel.min_prob_edge': 0.58, max_read_age_s: 120 }],
  ['Premium seller', 'Sell premium inside the walls, defined risk only.', { allowed: ['BULL_PUT_SPREAD', 'BEAR_CALL_SPREAD', 'IRON_CONDOR'], defined_risk_only: true, 'intel.horizon_min': 120, 'intel.min_prob_edge': 0.55 }],
  ['Hedged spreads', 'Every spread and the condor; medium horizon.', { allowed: ['BULL_CALL_SPREAD', 'BEAR_PUT_SPREAD', 'BULL_PUT_SPREAD', 'BEAR_CALL_SPREAD', 'IRON_CONDOR'], defined_risk_only: true, 'intel.horizon_min': 90 }],
  ['Expiry day', 'Short horizon, spreads, condor and straddle; later cut-offs.', { allowed: ['BULL_CALL_SPREAD', 'BEAR_PUT_SPREAD', 'BULL_PUT_SPREAD', 'BEAR_CALL_SPREAD', 'IRON_CONDOR', 'LONG_STRADDLE'], 'intel.horizon_min': 30, min_days: 0, no_entry_after: '14:45', time_exit: '15:15' }],
];
const get = (o: S, p: string) => p.split('.').reduce((a: any, k) => a?.[k], o);
const withDefaults = (o: S): S => ({ ...OPTIONS_DEFAULT, ...o, intel: { ...OPTIONS_DEFAULT.intel, ...(o.intel ?? {}) }, selector: { ...OPTIONS_DEFAULT.selector, ...(o.selector ?? {}) } });
/** A patch for setOpt from dotted paths (one level of nesting: intel.x, selector.x). */
export const patchOf = (o: S, vals: S) => {
  const out: S = {};
  for (const [p, v] of Object.entries(vals)) { const [a, b] = p.split('.'); if (b) out[a] = { ...(out[a] ?? withDefaults(o)[a]), [b]: v }; else out[a] = v; }
  return out;
};
const show = (v: any) => Array.isArray(v) ? v.join(', ') || '—' : typeof v === 'boolean' ? (v ? 'on' : 'off') : v && typeof v === 'object' ? (Object.entries(v).map(([k, x]) => `${k} ${x}`).join(', ') || 'none') : String(v ?? '—');

export function CockpitSettings({ opt, saved, setOpt, onSave, dirty, close }: { opt: S; saved: S; setOpt: (p: S) => void; onSave: () => void; dirty: boolean; close: () => void }) {
  const o = withDefaults(opt), sv = withDefaults(saved);
  const [sec, setSec] = useState(SECTIONS[0][0]);
  const all = SECTIONS.flatMap(([s, fs]) => fs.map(f => ({ ...f, s })));
  const changed = all.filter(f => JSON.stringify(get(o, f.path)) !== JSON.stringify(get(sv, f.path)));
  const set = (p: string, v: any) => setOpt(patchOf(o, { [p]: v }));
  const field = (f: F) => {
    const v = get(o, f.path), mod = changed.some(c => c.path === f.path);
    const id = `ck-f-${f.path}`;
    return <div key={f.path} className={`ck-field ${mod ? 'mod' : ''}`}>
      <label htmlFor={id}>{f.label}{mod && <i title={`saved: ${show(get(sv, f.path))}`}> ●</i>}</label>
      {f.kind === 'bool' ? <input id={id} type="checkbox" checked={!!v} onChange={e => set(f.path, e.target.checked)} />
        : f.kind === 'select' ? <select id={id} value={v} onChange={e => set(f.path, e.target.value)}>{f.opts!.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        : f.kind === 'time' ? <input id={id} type="time" value={v} onChange={e => set(f.path, e.target.value)} />
        : f.kind === 'overrides' ? <div id={id} className="ck-multi ck-exps" role="group" aria-label={f.label}>{(o.underlyings ?? []).map((u: string) => <label key={u}><b>{u}</b>{' '}
            <ExpiryPick underlying={u} label={`Expiry for ${u}`} value={(v ?? {})[u] ?? ''} deskRule={o.expiry_rule}
              onChange={x => { const n = { ...(v ?? {}) }; if (x && x !== o.expiry_rule) n[u] = x; else delete n[u]; set(f.path, n); }} /></label>)}</div>
        : f.kind === 'multi' ? <div id={id} className="ck-multi" role="group" aria-label={f.label}>{f.opts!.map(([k, l]) => <label key={k}><input type="checkbox" checked={(v ?? []).includes(k)}
            onChange={e => set(f.path, e.target.checked ? [...(v ?? []), k] : (v ?? []).filter((x: string) => x !== k))} /> {l}</label>)}</div>
        : <input id={id} type="number" min={f.min} max={f.max} step={f.step ?? 1} value={v ?? ''} onChange={e => set(f.path, typeof v === 'string' ? e.target.value : Number(e.target.value))} />}
      <small>{f.help}</small>
    </div>;
  };
  return <aside className="ck-drawer" role="dialog" aria-modal="false" aria-label="Cockpit settings" onKeyDown={e => { if (e.key === 'Escape') close(); }}>
    <header><h4>Desk settings</h4><button type="button" aria-label="Close settings" onClick={close}>×</button></header>
    <div className="ck-presets" role="group" aria-label="Presets">{PRESETS.map(([n, h, p]) => <button key={n} type="button" title={h} onClick={() => setOpt(patchOf(o, p))}>{n}</button>)}</div>
    <div className="ck-drawer-body">
      <nav className="ck-secs" aria-label="Setting sections">{SECTIONS.map(([s]) => { const n = changed.filter(c => c.s === s).length;
        return <button key={s} type="button" className={sec === s ? 'on' : ''} aria-current={sec === s ? 'true' : undefined} onClick={() => setSec(s)}>{s}{n ? <i> {n}</i> : null}</button>; })}</nav>
      <div className="ck-fields">{SECTIONS.find(([s]) => s === sec)![1].map(field)}
        {changed.some(c => c.s === sec) && <button type="button" onClick={() => setOpt(patchOf(o, Object.fromEntries(changed.filter(c => c.s === sec).map(c => [c.path, get(sv, c.path)]))))}>Revert this section</button>}</div>
    </div>
    <footer aria-label="Changes">
      {changed.length ? <><b>{changed.length} change(s) not saved</b><ul>{changed.map(c => <li key={c.path}>{c.label}: <s>{show(get(sv, c.path))}</s> → <b>{show(get(o, c.path))}</b></li>)}</ul></>
        : <small>{dirty ? 'Other desk changes are not saved.' : 'No changes.'}</small>}
      <div className="od-row"><button type="button" className="primary" disabled={!dirty} onClick={onSave}>Save desk</button><small>The cockpit uses the settings on screen at once; Save keeps them.</small></div>
    </footer>
  </aside>;
}
