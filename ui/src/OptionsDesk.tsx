/* Options desk (India) — the F&O layer of a My Workspaces desk (template OPTIONS; 0.91.0, rebuilt as a layer in 0.92.0).
 *
 * Why it exists: an Options desk is the full Custom desk (sources, instruments, timeframes; market intelligence, signal
 * intelligence, strategies, decision engine, AI check, trade plan; environments, hand-off, accounts) with an F&O layer added
 * in each column, never in place of it: Input gains underlyings, the expiry rule, the exchange-calendar check, scheduled
 * option-chain reads and data providers; Processing gains two steps (option chain intelligence with the volatility view and
 * direction, which can take the desk engine's score; options structure, strikes, size, exits and gates); Output gains the
 * F&O plan (legs, payoff numbers, record it, open it in the strategy builder) and the recorded plans.
 * Purpose: the blocks DeskControl places in its own columns, plus the plan hook they share.
 * Must never: send an order (options baskets through risk and the OMS is the next release), invent a value the server did
 * not send, show model numbers (PoP, greeks) as exact, or save on its own (the desk's Save writes the whole config).
 * Dependencies: React, Configuration.api, StageShell (useData, Msg, pill), nav.goto, /api/oc/*.
 * Consumers: DeskControl (Desk, template OPTIONS). Architectural position: UI over fno.options_engine and fno.scheduler.
 */
import { useEffect, useState } from 'react';
import { api, brokerLogin } from './Configuration';
import { Msg, pill, useData, type Row } from './StageShell';
import { goto } from './nav';
import { IST, fmtTime } from './userSettings';

type S = Record<string, any>;
const UNDERLYINGS = ['NIFTY', 'SENSEX', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50', 'BANKEX', 'SENSEX50'];
const RULES: [string, string][] = [['NEAREST', 'Nearest'], ['CURRENT_WEEK', 'Current week'], ['NEXT_WEEK', 'Next week'], ['CURRENT_MONTH', 'Current month'],
  ['NEXT_MONTH', 'Next month'], ['MIN_DAYS:7', 'At least 7 days']];
const STRUCTS: [string, string, boolean][] = [['LONG_CALL', 'Long call', false], ['LONG_PUT', 'Long put', false], ['BULL_CALL_SPREAD', 'Bull call spread', false],
  ['BEAR_PUT_SPREAD', 'Bear put spread', false], ['BULL_PUT_SPREAD', 'Bull put spread (credit)', false], ['BEAR_CALL_SPREAD', 'Bear call spread (credit)', false],
  ['LONG_STRADDLE', 'Long straddle', false], ['LONG_STRANGLE', 'Long strangle', false], ['IRON_CONDOR', 'Iron condor', false],
  ['SHORT_STRANGLE', 'Short strangle', true], ['SHORT_STRADDLE', 'Short straddle', true], ['SHORT_PUT', 'Short put', true], ['SHORT_CALL', 'Short call', true]];
/** Upstox index keys of each underlying (as fno.providers.Upstox.INDEX_KEYS): the desk chart opens on the index. */
export const INDEX_KEYS: Record<string, string> = { NIFTY: 'NSE_INDEX|Nifty 50', BANKNIFTY: 'NSE_INDEX|Nifty Bank', FINNIFTY: 'NSE_INDEX|Nifty Fin Service',
  MIDCPNIFTY: 'NSE_INDEX|NIFTY MID SELECT', NIFTYNXT50: 'NSE_INDEX|Nifty Next 50', SENSEX: 'BSE_INDEX|SENSEX', BANKEX: 'BSE_INDEX|BANKEX', SENSEX50: 'BSE_INDEX|SNSX50' };
/** Today's date at the exchange (IST), not the computer's or UTC's. */
const istDate = (ms = Date.now()) => new Intl.DateTimeFormat('en-CA', { timeZone: IST }).format(new Date(ms));

export const OPTIONS_DEFAULT: S = {
  underlyings: ['NIFTY'], expiry_rule: 'NEAREST', direction_from: 'BOTH', direction_threshold: 20, sell_iv_rank: 60, buy_iv_rank: 30, vrp_sell: 2, vrp_buy: -1,
  allowed: ['LONG_CALL', 'LONG_PUT', 'BULL_CALL_SPREAD', 'BEAR_PUT_SPREAD', 'BULL_PUT_SPREAD', 'BEAR_CALL_SPREAD', 'LONG_STRADDLE', 'IRON_CONDOR'],
  defined_risk_only: true, entry_strike: { mode: 'ATM_OFFSET', offset: 0, delta: 0.3, premium: '100' }, short_strike: { mode: 'DELTA', offset: 0, delta: 0.25, premium: '100' },
  wing_steps: 4, max_loss: '10000', max_lots: 10, stop_pct: 50, target_pct: 60, time_exit: '15:10', no_entry_after: '14:30', no_entry_first_min: 15,
  min_quality: 80, max_read_age_s: 180, min_days: 0, min_report_rate: 0,
  // 0.93.0: which call or put to buy (fno.selector.SelectorSettings)
  selector: { enabled: true, mode: 'BUY', sell_delta_min: 0.15, sell_delta_max: 0.35, sell_stop_pct: 60, strikes_around: 6, min_premium: '10', max_premium: '1000', max_spread_pct: 3, min_volume: 1000, min_oi: 10000,
    delta_min: 0.3, delta_max: 0.65, hold_minutes: 60, target_sigma: 1.5, stop_sigma: 0.75, use_walls: true, max_sl_pct: 35, min_rr: 1.5, lookback_reads: 10,
    avoid_rich_iv: true, size_on: 'PREMIUM', weights: { edge: 30, flow: 20, trend: 20, iv: 10, liquidity: 15, theta: 5 } },
  // 1.0.0: forecast, regime and the expected-value trade choice (fno.ev.IntelSettings)
  intel: { enabled: true, horizon_min: 60, strikes_around: 8, brokerage_per_order: '20', slippage_ticks: 1, min_ev: '0', min_prob_edge: 0.55, top_n: 3,
    use_calibration: true, min_samples: 200, record_shadow: true, trade_through_events: false, model: 'prior-v1' },
  expiry_overrides: {},
};
const fmt = (v: any, d = 2) => { const x = v === null || v === undefined || v === '' ? NaN : Number(v); return isFinite(x) ? x.toLocaleString('en-IN', { maximumFractionDigits: d }) : '—'; };
const age = (t?: string) => t ? Math.max(0, Math.round((Date.now() - new Date(t).getTime()) / 1000)) : null;
const ageText = (s: number | null) => s === null ? '—' : s < 90 ? `${s}s` : s < 5400 ? `${Math.round(s / 60)}m` : `${Math.round(s / 3600)}h`;

/** 0.93.0: the contract selection per underlying (which call or put to buy, entry / stop / target on its premium). */
export const useFnoSelect = (opt: S, deskId: string, tick: number, engine: Record<string, number | null>) =>
  useFnoPlans(opt.selector?.enabled === false ? { ...opt, underlyings: [] } : opt, deskId, tick, engine, 'oc/select');

/** The plan per underlying, recomputed when the settings change, on each update and when the desk engine moves. `engine` holds the
 *  desk engine's confirmed score per underlying (from the desk flow), used when direction comes from the engine or both. */
export function useFnoPlans(opt: S, deskId: string, tick: number, engine: Record<string, number | null>, path: 'oc/plan' | 'oc/select' | 'oc/intel' = 'oc/plan') {
  const [plans, setPlans] = useState<Record<string, Row>>({}), [errs, setErrs] = useState<Record<string, string>>({});
  const key = JSON.stringify(opt) + JSON.stringify(engine);
  useEffect(() => {
    let live = true;
    for (const u of opt.underlyings) {
      api(path, 'POST', { underlying: u, settings: opt, desk_id: deskId, engine_score: engine[u] ?? null })
        .then(d => { if (live) { setPlans(p => ({ ...p, [u]: d })); setErrs(e => ({ ...e, [u]: '' })); } })
        .catch(e => { if (live) setErrs(x => ({ ...x, [u]: String(e.message ?? e) })); });
    }
    return () => { live = false; };
  }, [key, tick]);   // eslint-disable-line react-hooks/exhaustive-deps
  return { plans, errs };
}

/** The F&O strip over the desk chart: each underlying (spot, future and basis, expiry, decision), the update rate, and the intraday chart. */
export function FnoBar({ opt, plans, errs, focus, setFocus, every, setEvery, tick, broker, session }: { opt: S; plans: Record<string, Row>; errs: Record<string, string>;
  focus: string; setFocus: (u: string) => void; every: number; setEvery: (n: number) => void; tick: number; broker?: Row | null; session?: Row | null }) {
  const today = istDate(), x0 = plans[focus], mk = x0?.market ?? {};
  const [clock, setClock] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setClock(Date.now()), 1000); return () => clearInterval(t); }, []);
  const ss = session?.[focus], open = ss?.open ?? x0?.market_open;   // 0.98.0: the exchange calendar's session now, even before any read
  return <section className="od" aria-label="F&O underlyings">
    <div className="od-ribbon" role="group" aria-label="F&O market ribbon">
      <span className="od-clock" title="Exchange time (NSE / BSE)"><b>{fmtTime(clock, false, IST)}</b> IST</span>
      {pill(open == null ? 'session …' : open ? 'market open' : 'market closed', open ? 'ok' : '')}
      {ss && (ss.open ? <small>closes {fmtTime(ss.closes_at, false, IST).slice(0, 5)} IST</small> : ss.next_open && <small>opens {new Intl.DateTimeFormat('en-GB', { timeZone: IST, weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(ss.next_open))} IST</small>)}
      {(broker?.accounts ?? []).filter((a: Row) => a.underlyings?.length).map((a: Row) => <LoginChip key={a.account_id} a={a} />)}
      {x0 && <>
        <span title="Put/call ratio of open interest">PCR <b>{fmt(mk.pcr)}</b></span>
        <span title="Strike where option buyers lose the most at expiry">Max pain <b>{fmt(mk.max_pain, 0)}</b></span>
        <span title="Implied volatility at the money">ATM IV <b>{fmt(mk.atm_iv, 1)}%</b></span>
        <span title="ATM IV against its stored range (needs stored days)">IV rank <b>{mk.iv_rank == null ? '—' : fmt(mk.iv_rank, 0)}</b></span>
        <span title="India VIX at the read">VIX <b>{fmt(mk.vix)}</b></span>
        <span title="Put wall to call wall (highest open interest)">Walls <b>{fmt(x0.levels?.put_wall, 0)}–{fmt(x0.levels?.call_wall, 0)}</b></span>
        <span title={`Expiry ${x0.expiry} (${x0.expiry_source})`}>Expiry <b>{x0.expiry === today ? 'TODAY' : mk.days_to_expiry != null ? `${mk.days_to_expiry} d` : x0.expiry}</b></span>
        <span title="Age of the read these figures come from">read <b>{ageText(age(x0.taken_at))}</b> ago</span>
      </>}
    </div>
    <header className="od-top">
      {pill('F&O · India', 'ok')}
      {opt.underlyings.map((u: string) => { const x = plans[u]; return <button key={u} type="button" className={`od-ul ${u === focus ? 'on' : ''}`} onClick={() => setFocus(u)}
        title={errs[u] || (x ? `read ${ageText(age(x.taken_at))} ago · expiry ${x.expiry} (${x.expiry_source})` : '')}>
        <b>{u}</b> {x ? <>{fmt(x.spot)} {x.future != null && <small>fut {fmt(x.future)} ({x.basis >= 0 ? '+' : ''}{fmt(x.basis)})</small>} <small>· {x.expiry}{x.expiry === today ? ' · EXPIRY DAY' : ''}</small>
          {' '}{pill(x.decision, x.decision === 'PLAN' ? 'ok' : x.decision === 'HOLD' ? 'warn' : '')}</> : <small className="cfg-error-text">{errs[u] ? 'no read' : '…'}</small>}</button>; })}
      <label>Update <select aria-label="Options desk update" value={every} onChange={e => setEvery(Number(e.target.value))}>{[[0, 'paused'], [15, '15 s'], [30, '30 s'], [60, '1 min']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
    </header>
    {errs[focus] && <Msg error={errs[focus]} />}
    <Intraday underlying={focus} plan={plans[focus]} tick={tick} />
  </section>;
}

/* ---------- chart: the underlying's intraday option picture from stored reads ---------- */
function Intraday({ underlying, plan, tick }: { underlying: string; plan?: Row; tick: number }) {
  const atm = plan?.atm;
  const q = plan ? `oc/intraday?underlying=${encodeURIComponent(underlying)}&expiry=${plan.expiry}&hours=8${atm ? `&strikes=${atm}` : ''}` : null;
  const [data] = useData<Row>(q, 0, [q, tick]);
  // 1.1.0: only the session of the newest read (09:15–15:30 IST): reads before the open drew a flat line from 05:28 on the live desk
  const all: Row[] = data?.items ?? [];
  const ist = (v: string) => { const d = new Date(new Date(v).getTime() + 330 * 60_000); return isNaN(d.getTime()) ? { day: '', min: -1 } : { day: d.toISOString().slice(0, 10), min: d.getUTCHours() * 60 + d.getUTCMinutes() }; };
  const lastDay = all.length ? ist(all[all.length - 1].taken_at).day : '';
  const xs: Row[] = all.filter(x => { const k = ist(x.taken_at); return k.day === lastDay && k.min >= 555 && k.min <= 930; });
  if (!plan) return <p className="cfg-note od-chart">No stored read for {underlying} yet — add a scheduled read in Input.</p>;
  if (xs.length < 2) return <p className="cfg-note od-chart">Intraday chart: needs at least two stored reads of {underlying} {plan.expiry} (a scheduled read every minute fills it).</p>;
  const W = 900, H = 180, P = 30, t = xs.map(x => new Date(x.taken_at).getTime()), t0 = t[0], t1 = t[t.length - 1];
  const X = (v: number) => P + ((v - t0) / (t1 - t0 || 1)) * (W - 2 * P);
  const line = (vals: (number | null)[], cls: string) => { const ok = vals.filter((v): v is number => v != null); if (ok.length < 2) return null;
    const lo = Math.min(...ok), hi = Math.max(...ok), Y = (v: number) => 8 + ((hi - v) / (hi - lo || 1)) * (H - 24);
    return <polyline className={`oc-line ${cls}`} fill="none" points={vals.map((v, i) => v == null ? '' : `${X(t[i])},${Y(v)}`).filter(Boolean).join(' ')} />; };
  const n = (v: any) => v == null ? null : Number(v);
  return <figure className="oc-fig od-chart"><figcaption>{underlying} {plan.expiry} today — <span className="oc-key s0">spot</span><span className="oc-key s1">ATM straddle</span>
    <span className="oc-key s2">PCR</span><span className="oc-key s3">max pain</span> <small>(each line on its own scale · {xs.length} reads)</small></figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Options intraday chart">
      {line(xs.map(x => n(x.spot)), 's0')}{line(xs.map(x => n(x.straddle)), 's1')}{line(xs.map(x => n(x.pcr_oi)), 's2')}{line(xs.map(x => n(x.max_pain)), 's3')}
      <text x={P} y={H - 2} className="oc-lab">{fmtTime(t0, false, IST)} IST</text><text x={W - P} y={H - 2} textAnchor="end" className="oc-lab">{fmtTime(t1, false, IST)} IST</text>
    </svg></figure>;
}

/* ---------- Input ---------- */
export function FnoInput({ opt, set, deskId, tick }: { opt: S; set: (p: S) => void; deskId: string; tick: number }) {
  const [watches, wErr, reloadW] = useData<Row>('oc/watches', 0, [tick]);
  const [accts] = useData<Row>('config/accounts', 0);
  const [acct, setAcct] = useState(''), [ev, setEv] = useState(60), [err, setErr] = useState('');
  const toggleUl = (u: string) => set({ underlyings: opt.underlyings.includes(u) ? opt.underlyings.filter((x: string) => x !== u) : [...opt.underlyings, u].slice(0, 10) });
  const mine: Row[] = (watches?.items ?? []).filter((w: Row) => opt.underlyings.includes(w.underlying));
  const add = (u: string) => api('oc/watches', 'POST', { underlying: u, expiry_rule: ruleOf(opt, u), account_id: acct, every_s: ev, desk_id: deskId })
    .then(() => { setErr(''); reloadW(); }).catch(e => setErr(String(e.message ?? e)));
  const flip = (w: Row) => api(`oc/watches/${w.id}`, 'PUT', { expiry_rule: w.expiry_rule, every_s: w.every_s, enabled: !w.enabled, version: w.version }).then(reloadW).catch(e => setErr(String(e.message ?? e)));
  const run = (w: Row) => api(`oc/watches/${w.id}/run`, 'POST').then(reloadW).catch(e => setErr(String(e.message ?? e)));
  return <section className="od-block od-first" aria-label="F&O input"><h5 className="dd-sec">F&O · underlyings, expiry and option-chain reads</h5>
    <h4>Underlyings</h4>
    <div className="od-chips">{UNDERLYINGS.map(u => <label key={u} className={`pp-chip ${opt.underlyings.includes(u) ? 'ok' : ''}`}><input type="checkbox" checked={opt.underlyings.includes(u)} onChange={() => toggleUl(u)} /> {u}</label>)}</div>
    <label className="od-row">Default expiry for every underlying <select aria-label="Expiry rule" value={opt.expiry_rule} onChange={e => set({ expiry_rule: e.target.value })}>{RULES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
    <div className="od-exps" role="group" aria-label="Expiry per underlying">{opt.underlyings.map((u: string) => <label key={u} className="od-row"><b>{u}</b>
      <ExpiryPick underlying={u} value={(opt.expiry_overrides ?? {})[u] ?? ''} deskRule={opt.expiry_rule} onChange={v => set(setRuleOf(opt, u, v))} /></label>)}</div>
    <p className="cfg-note">Expiries follow the exchange calendar: NIFTY weekly on Tuesday, SENSEX weekly on Thursday, other indices monthly (NSE last Tuesday, BSE last Thursday); a holiday moves an expiry to the previous trading day. The broker's listed contracts win; a difference is shown below.</p>
    {opt.underlyings.map((u: string) => <Calendar key={u} underlying={u} rule={ruleOf(opt, u)} />)}
    <h4>Scheduled reads (server, market hours)</h4>
    <Msg error={wErr || err} />
    <table className="cfg-table compact od-watch"><thead><tr><th>Underlying</th><th>Expiry</th><th>Every</th><th>Last</th><th /></tr></thead><tbody>
      {mine.map(w => <tr key={w.id}><td>{w.underlying} <small>{w.account_code}</small></td><td>{w.expiry_rule}{w.last_expiry && <small> · {w.last_expiry}</small>}</td><td>{w.every_s}s</td>
        <td className={w.last_error ? 'down' : w.stale ? 'warn' : ''} title={w.last_error ?? ''}>{w.last_ok_at ? `${ageText(age(w.last_ok_at))} ago` : '—'}{w.last_error && ' ⚠'}{!w.market_open && <small> · market closed</small>}</td>
        <td><button onClick={() => void flip(w)}>{w.enabled ? 'Pause' : 'Resume'}</button> <button onClick={() => void run(w)}>Read now</button></td></tr>)}
      {!mine.length && <tr><td colSpan={5} className="cfg-note">No scheduled read for these underlyings: plans go stale without one.</td></tr>}
    </tbody></table>
    <div className="od-row"><select aria-label="Read account" value={acct} onChange={e => setAcct(e.target.value)}><option value="">broker account…</option>
      {(accts?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code}</option>)}</select>
      <select aria-label="Read every" value={ev} onChange={e => setEv(Number(e.target.value))}>{[30, 60, 120, 300].map(v => <option key={v} value={v}>{v}s</option>)}</select>
      {opt.underlyings.filter((u: string) => !mine.some(w => w.underlying === u)).map((u: string) => <button key={u} disabled={!acct} onClick={() => void add(u)}>+ {u}</button>)}</div>
    <p className="cfg-note">Direction from the desk engine (or both) needs the underlying's index among the instruments above, so market intelligence, signals and strategies score it.</p>
    <FnoBroker />
    <Providers />
  </section>;
}

function Calendar({ underlying, rule }: { underlying: string; rule: string }) {
  const [c] = useData<Row>(`oc/calendar?underlying=${encodeURIComponent(underlying)}`, 300_000, [underlying]);
  if (!c) return null;
  const r = rule.startsWith('DATE:') ? { expiry: rule.slice(5), kind: 'fixed', days: Math.round((Date.parse(rule.slice(5)) - Date.now()) / 86_400_000) + 1, source: 'chosen from the list' }
    : c.rules?.[rule] ?? c.rules?.NEAREST;
  return <div className="od-cal"><b>{underlying}</b> {pill(c.status === 'OK' ? 'calendar = broker' : c.status === 'NOT_SYNCED' ? 'calendar only' : 'calendar ≠ broker', c.status === 'OK' ? 'ok' : 'warn')}
    {' '}<small>{r?.expiry ? `→ ${r.expiry} (${r.kind ?? ''}, ${r.days} d, ${r.source})` : r?.reason}</small>
    <small className="od-next">{(c.calendar ?? []).slice(0, 5).map((x: Row) => `${x.expiry}${x.kind === 'MONTHLY' ? ' M' : ''}${x.shifted ? '*' : ''}`).join(' · ')}{(c.calendar ?? []).some((x: Row) => x.shifted) && ' (* moved for a holiday)'}</small>
    {c.status === 'MISMATCH' && <small className="cfg-error-text"> Only at broker: {c.only_broker.join(', ') || '—'} · only in calendar: {c.only_calendar.join(', ') || '—'}</small>}</div>;
}

function Providers() {
  const [d] = useData<Row>('oc/providers', 0);
  return <details className="od-prov"><summary>Data providers</summary><table className="cfg-table compact"><tbody>
    {(d?.items ?? []).map((p: Row) => <tr key={p.code}><td>{p.label}</td><td>{pill(p.status, p.status === 'BUILT' ? 'ok' : '')}</td>
      <td><small>{Object.entries(p.capabilities ?? {}).filter(([, v]) => v).map(([k]) => k).join(', ')}</small></td></tr>)}
  </tbody></table><p className="cfg-note">Brokers are added as providers behind one interface; a planned broker is refused plainly, never replaced by another.</p></details>;
}

/* ---------- Processing: two steps added after the desk's own six ---------- */
function Step({ n, title, status, children }: { n: number; title: string; status?: string; children: React.ReactNode }) {
  return <div className={`od-step ${status ?? ''}`}><div className="od-sn">{n}</div><div><b>{title}</b><div>{children}</div></div></div>;
}
const pick = (p: Row | undefined, k: string) => ((p?.reasons ?? []) as string[]).filter(r => k === 'v' ? /IV|gamma/.test(r) : k === 'd' ? /direction/.test(r) : /→|no allowed/.test(r));
const UlTabs = ({ opt, focus, setFocus, plans }: { opt: S; focus: string; setFocus: (u: string) => void; plans: Record<string, Row> }) =>
  opt.underlyings.length > 1 ? <nav className="od-chips" aria-label="Underlying">{opt.underlyings.map((u: string) =>
    <button key={u} type="button" className={`pp-chip ${u === focus ? 'ok' : ''}`} aria-pressed={u === focus} onClick={() => setFocus(u)}>{u} {plans[u]?.decision ?? ''}</button>)}</nav> : null;

/** Step card notes and chips for the two F&O steps (the desk shows them like its own steps). */
export const fnoNote = (k: string, opt: S) => k === 'oc'
  ? `${opt.underlyings.join(', ') || 'no underlying'} · direction from ${opt.direction_from === 'OC' ? 'option chain' : opt.direction_from === 'ENGINE' ? 'desk engine' : 'chain + engine'} ± ${opt.direction_threshold}`
  : `${opt.allowed.length} structure(s)${opt.defined_risk_only ? ' · defined risk' : ''} · max loss ₹${opt.max_loss} · ≤ ${opt.max_lots} lots`;
export function fnoChips(k: string, opt: S, plans: Record<string, Row>, errs: Record<string, string>) {
  return <>{opt.underlyings.slice(0, 4).map((u: string) => { const p = plans[u];
    if (!p) return <span key={u} className="pp-chip bad" title={errs[u] || 'no stored read'}>{u} {errs[u] ? '⚠ no read' : '…'}</span>;
    return k === 'oc' ? <span key={u} className={`pp-chip ${p.direction === 'BULL' ? 'ok' : p.direction === 'BEAR' ? 'bad' : ''}`}
        title={`${u}: OC ${p.oc_score} · ${p.regime} · volatility ${String(p.vol_view).toLowerCase()} · direction ${String(p.direction).toLowerCase()}${p.direction_score != null ? ` ${p.direction_score}` : ''}`}>{u} {p.direction?.toLowerCase()} · {String(p.vol_view ?? '').toLowerCase()}</span>
      : <span key={u} className={`pp-chip ${p.decision === 'PLAN' ? 'ok' : 'warn'}`} title={(p.held ?? []).join(' · ') || p.decision}>{u} {p.structure ? p.structure.replace(/_/g, ' ').toLowerCase() : p.decision}{p.lots ? ` × ${p.lots}` : ''}</span>; })}</>;
}

/** Steps 7–8 on the page (0.92.1): the focused underlying's chain read, view, direction, structure, strikes and size, without opening a window. */
/** 1.2.0: the live result of step 7, 8 or 9 for the underlying in focus, inside that step's own card (same alignment as
 *  steps 1–6). Replaces the separate "F&O steps 7–9 now" block, whose numbering and indentation did not line up. */
export function FnoStepDetail({ k, opt, plans, sels, errs, focus, setFocus, engine, open }: { k: 'oc' | 'opt' | 'sel'; opt: S; plans: Record<string, Row>; sels: Record<string, Row>;
  errs: Record<string, string>; focus: string; setFocus: (u: string) => void; engine: Record<string, number | null>; open: (k: 'oc' | 'opt' | 'sel') => void }) {
  const p = plans[focus], r = sels[focus];
  const label = k === 'oc' ? 'Option chain intelligence' : k === 'opt' ? 'Options structure' : 'Contract selector';
  const ul = opt.underlyings.length > 1 && <span className="pp-ul" role="tablist" aria-label={`${label}: underlying`}>{opt.underlyings.map((u: string) =>
    <button key={u} type="button" role="tab" aria-selected={u === focus} className={u === focus ? 'on' : ''} onClick={e => { e.stopPropagation(); setFocus(u); }}>{u}</button>)}</span>;
  const body = !p ? <span className="cfg-note">{errs[focus] || `Waiting for a stored read of ${focus}: add a scheduled read in Input.`}</span>
    : k === 'oc' ? <><span className="pp-dl"><b>{focus}</b> OC <b>{fmt(p.oc_score, 1)}</b> · {p.regime}</span>
        <span className="pp-dl">volatility {pill(p.vol_view, p.vol_view === 'NEUTRAL' ? '' : 'ok')} · direction {pill(p.direction, p.direction === 'NEUTRAL' ? '' : 'ok')}
          <small> engine {engine[focus] == null ? 'not scoring' : fmt(engine[focus], 1)}{p.direction_score != null ? ` · used ${fmt(p.direction_score, 1)}` : ''}</small></span></>
    : k === 'opt' ? <><span className="pp-dl"><b>{focus}</b> {p.structure ? p.structure.replace(/_/g, ' ').toLowerCase() : 'no structure'} · {(p.legs ?? []).map((l: Row) => `${l.side} ${l.strike} ${l.kind}`).join(' · ') || '—'}</span>
        <span className="pp-dl">{pill(p.decision, p.decision === 'PLAN' ? 'ok' : p.decision === 'HOLD' ? 'warn' : '')}{p.lots ? ` ${p.lots} lot(s) · max loss ${fmt(p.max_loss)}` : ''}</span>
        {(p.held ?? []).map((h: string) => <span key={h} className="pp-dl cfg-error-text">{h}</span>)}</>
    : <><span className="pp-dl"><b>{focus}</b> {r?.chosen ? <>{r.chosen.side ?? 'BUY'} <b>{r.chosen.strike} {r.chosen.kind}</b> @ {r.chosen.entry} · stop {r.chosen.stop} · target {r.chosen.target} · R:R {r.chosen.rr}</> : (r?.decision ?? '…')}
        {' '}{r && pill(r.decision, r.decision === 'PLAN' ? 'ok' : r.decision === 'HOLD' ? 'warn' : '')}</span>
        {(r?.held ?? []).slice(0, 2).map((h: string) => <span key={h} className="pp-dl cfg-error-text">{h}</span>)}</>;
  return <div className="pp-detail" aria-label={`F&O step ${k === 'oc' ? 7 : k === 'opt' ? 8 : 9} now`}>{k === 'oc' && ul}{body}
    <button type="button" className="link pp-dl" onClick={() => open(k)}>{k === 'sel' ? 'Candidates, settings and reasons' : 'Settings and reasons'}</button></div>;
}

/** 1.2.0: the expiry of one underlying, picked like in a broker terminal: the exchange's fixed dates (listed contracts, or the
 *  calendar when none are synced) as a dropdown — each with weekday, weekly/monthly and days left — plus the rolling rules
 *  (Nearest, Current week …) for a desk that should move to the next expiry by itself. Value: a rule or "DATE:yyyy-mm-dd". */
export function ExpiryPick({ underlying, value, onChange, label = `Expiry for ${underlying}`, deskRule }: { underlying: string; value: string; onChange: (v: string) => void;
  label?: string; deskRule?: string }) {
  const [d] = useData<Row>(`oc/expiries?underlying=${encodeURIComponent(underlying)}`, 300_000, [underlying]);
  const items: Row[] = d?.items ?? [];
  const today = new Date(new Date().getTime() + 330 * 60_000).toISOString().slice(0, 10);
  const days = (e: string) => Math.round((Date.parse(e) - Date.parse(today)) / 86_400_000);
  const nice = (e: string) => new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${e}T00:00:00Z`));
  const kind = (x: Row) => String(x.kind ?? (x.weekly ? 'WEEKLY' : 'MONTHLY')).toUpperCase();
  const fixed = value.startsWith('DATE:') ? value.slice(5) : null;
  const known = !fixed || items.some(x => String(x.expiry) === fixed);
  const fromCal = items.some(x => x.source === 'calendar');
  // 1.3.0: weekly and monthly dates in their own groups (each index has its own: NIFTY weekly Tuesday on NSE, SENSEX weekly
  // Thursday on BSE, the others monthly only); dates from the exchange calendar are marked until the broker's list confirms them
  const opt = (x: Row) => { const e = String(x.expiry), n = days(e);
    return <option key={e} value={`DATE:${e}`}>{nice(e)} · {n === 0 ? 'today' : `${n} day${n === 1 ? '' : 's'}`}{x.source === 'calendar' ? ' · calendar' : ''}</option>; };
  const wk = items.filter(x => kind(x) === 'WEEKLY'), mo = items.filter(x => kind(x) !== 'WEEKLY');
  return <select aria-label={label} value={value} onChange={e => onChange(e.target.value)} className="od-exp"
    title={fromCal ? `${underlying}: dates from the exchange calendar — not yet confirmed by the broker's contract list (synced daily at 08:45 IST)` : `${underlying}: the broker's listed expiries`}>
    {deskRule !== undefined && <option value="">desk default ({(RULES.find(r => r[0] === deskRule)?.[1] ?? deskRule).toLowerCase()})</option>}
    {fixed && !known && <option value={value}>{nice(fixed)} · {fixed < today ? 'expired' : 'not listed'}</option>}
    <optgroup label={`Weekly expiries${wk.length ? '' : ' — none for this index'}`}>{wk.map(opt)}</optgroup>
    <optgroup label="Monthly expiries">{mo.map(opt)}{d && !items.length && <option disabled value="none">no expiry listed — sync contracts</option>}</optgroup>
    <optgroup label="Rolling rules (move to the next expiry by themselves)">{RULES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</optgroup>
  </select>;
}

/** The effective expiry rule of one underlying in a desk (its own choice, else the desk default). */
export const ruleOf = (opt: S, u: string): string => (opt.expiry_overrides ?? {})[u] ?? opt.expiry_rule;
/** Set one underlying's expiry: the desk default when it equals it, else a per-underlying choice. */
export const setRuleOf = (opt: S, u: string, v: string): S => { const o = { ...(opt.expiry_overrides ?? {}) }; if (!v || v === opt.expiry_rule) delete o[u]; else o[u] = v; return { expiry_overrides: o }; };

export function FnoReadout({ opt, plans, sels, errs, focus, setFocus, engine, open }: { opt: S; plans: Record<string, Row>; sels: Record<string, Row>; errs: Record<string, string>; focus: string;
  setFocus: (u: string) => void; engine: Record<string, number | null>; open: (k: 'oc' | 'opt' | 'sel') => void }) {
  const p = plans[focus], r = sels[focus];
  return <section className="od-block" aria-label="F&O readout"><h5 className="dd-sec">Steps 7–9 now · {focus}</h5>
    <UlTabs opt={opt} focus={focus} setFocus={setFocus} plans={plans} />
    {!p ? <p className="cfg-note">{errs[focus] || `Waiting for a stored read of ${focus}: add a scheduled read in Input.`}</p> : <div className="od-readout">
      <Step n={7} title="Option chain intelligence" status={p.direction === 'NEUTRAL' ? '' : 'ok'}>
        OC <b>{fmt(p.oc_score, 1)}</b> · {p.regime} · volatility {pill(p.vol_view, p.vol_view === 'NEUTRAL' ? '' : 'ok')} · direction {pill(p.direction, p.direction === 'NEUTRAL' ? '' : 'ok')}
        <small> engine {engine[focus] == null ? 'not scoring' : fmt(engine[focus], 1)}{p.direction_score != null ? ` · used ${fmt(p.direction_score, 1)}` : ''}</small>
        <div><button type="button" className="link" onClick={() => open('oc')}>Settings and reasons</button></div></Step>
      <Step n={8} title="Options structure & size" status={p.decision === 'PLAN' ? 'ok' : 'warn'}>
        {p.structure ? p.structure.replace(/_/g, ' ').toLowerCase() : 'no structure'} · {(p.legs ?? []).map((l: Row) => `${l.side} ${l.strike} ${l.kind}`).join(' · ') || '—'}
        {' '}· {pill(p.decision, p.decision === 'PLAN' ? 'ok' : p.decision === 'HOLD' ? 'warn' : '')}{p.lots ? ` ${p.lots} lot(s) · max loss ${fmt(p.max_loss)}` : ''}
        {(p.held ?? []).map((h: string) => <div key={h} className="cfg-error-text"><small>{h}</small></div>)}
        <div><button type="button" className="link" onClick={() => open('opt')}>Settings and reasons</button></div></Step>
      {opt.selector?.enabled !== false && <Step n={9} title="Contract selector" status={r?.decision === 'PLAN' ? 'ok' : 'warn'}>
        {r?.chosen ? <>{r.chosen.side ?? 'BUY'} <b>{r.chosen.strike} {r.chosen.kind}</b> @ {r.chosen.entry} · stop {r.chosen.stop} · target {r.chosen.target} · R:R {r.chosen.rr}</> : (r?.decision ?? '…')}
        {' '}{r && pill(r.decision, r.decision === 'PLAN' ? 'ok' : r.decision === 'HOLD' ? 'warn' : '')}
        {(r?.held ?? []).slice(0, 2).map((h: string) => <div key={h} className="cfg-error-text"><small>{h}</small></div>)}
        <div><button type="button" className="link" onClick={() => open('sel')}>Candidates, settings and reasons</button></div></Step>}
    </div>}
  </section>;
}

export function FnoIntel({ opt, set, plans, focus, setFocus, engine }: { opt: S; set: (p: S) => void; plans: Record<string, Row>; focus: string; setFocus: (u: string) => void; engine: Record<string, number | null> }) {
  const p = plans[focus];
  return <section className="od-win" aria-label="Option chain intelligence">
    <p className="cfg-note">Added on top of steps 1–6: the option chain's own read (walls, max pain, PCR, IV, gamma) and the volatility view. Direction can come from the chain, from the desk engine (market intelligence, signals and strategies above), or both.</p>
    <UlTabs opt={opt} focus={focus} setFocus={setFocus} plans={plans} />
    {!p ? <p className="cfg-note">Waiting for a stored read of {focus}: add a scheduled read in Input.</p> : <>
      <Step n={1} title="Data" status={p.held?.some((h: string) => /STALE|QUALITY/.test(h)) ? 'warn' : 'ok'}>read {ageText(age(p.taken_at))} ago · expiry {p.expiry} ({p.expiry_source})</Step>
      <Step n={2} title="Option chain intelligence">OC score <b>{fmt(p.oc_score, 1)}</b> · {p.regime} · walls {fmt(p.levels?.put_wall, 0)}–{fmt(p.levels?.call_wall, 0)} · max pain {fmt(p.levels?.max_pain, 0)}</Step>
      <Step n={3} title="Volatility view">{pill(p.vol_view, p.vol_view === 'NEUTRAL' ? '' : 'ok')} <small>{pick(p, 'v').join(' · ')}</small></Step>
      <Step n={4} title="Direction">{pill(p.direction, p.direction === 'NEUTRAL' ? '' : 'ok')} <small>desk engine {engine[focus] == null ? 'not scoring this underlying' : fmt(engine[focus], 1)} · {pick(p, 'd').join(' · ')}</small></Step>
    </>}
    <details className="od-set" open><summary>Direction and volatility settings</summary>
      <label className="od-row">Direction from <select aria-label="Direction from" value={opt.direction_from} onChange={e => set({ direction_from: e.target.value })}>
        <option value="OC">option chain score</option><option value="ENGINE">desk engine</option><option value="BOTH">both (average)</option></select>
        ± <input aria-label="Direction threshold" type="number" min={1} max={100} value={opt.direction_threshold} onChange={e => set({ direction_threshold: Number(e.target.value) })} /></label>
      <label className="od-row">Sell premium at IV rank ≥ <input aria-label="Sell IV rank" type="number" value={opt.sell_iv_rank} onChange={e => set({ sell_iv_rank: Number(e.target.value) })} />
        buy ≤ <input aria-label="Buy IV rank" type="number" value={opt.buy_iv_rank} onChange={e => set({ buy_iv_rank: Number(e.target.value) })} /></label>
      <label className="od-row">IV − realised: sell ≥ <input aria-label="VRP sell" type="number" step={0.5} value={opt.vrp_sell} onChange={e => set({ vrp_sell: Number(e.target.value) })} />
        buy ≤ <input aria-label="VRP buy" type="number" step={0.5} value={opt.vrp_buy} onChange={e => set({ vrp_buy: Number(e.target.value) })} /></label>
      <p className="cfg-note">To make the option chain a vote inside the desk engine as well, tick Option chain in step 4 (Decision engine).</p>
    </details>
  </section>;
}

export function FnoStructure({ opt, set, plans, focus, setFocus }: { opt: S; set: (p: S) => void; plans: Record<string, Row>; focus: string; setFocus: (u: string) => void }) {
  const p = plans[focus];
  const setRule = (k: 'entry_strike' | 'short_strike', x: S) => set({ [k]: { ...opt[k], ...x } });
  return <section className="od-win" aria-label="Options structure and size">
    <UlTabs opt={opt} focus={focus} setFocus={setFocus} plans={plans} />
    {p && <>
      <Step n={5} title="Structure" status={p.structure ? 'ok' : 'warn'}>{p.structure ? p.structure.replace(/_/g, ' ').toLowerCase() : 'none'} <small>{pick(p, 's').join(' · ')}</small></Step>
      <Step n={6} title="Strikes and expiry">{(p.legs ?? []).map((l: Row) => `${l.side} ${l.strike} ${l.kind}`).join(' · ') || '—'} <small>· {p.expiry}</small></Step>
      <Step n={7} title="Plan and size" status={p.decision === 'PLAN' ? 'ok' : 'warn'}>{p.decision}{p.lots ? ` · ${p.lots} lot(s) × ${p.lot_size}` : ''}{p.max_loss ? ` · max loss ${fmt(p.max_loss)}` : ''}
        {(p.held ?? []).map((h: string) => <div key={h} className="cfg-error-text"><small>{h}</small></div>)}</Step>
    </>}
    <details className="od-set" open><summary>Structures</summary>
      <label className="od-row"><input type="checkbox" checked={opt.defined_risk_only} onChange={e => set({ defined_risk_only: e.target.checked })} /> Defined risk only (naked selling refused)</label>
      <div className="od-chips">{STRUCTS.map(([v, l, naked]) => <label key={v} className={`pp-chip ${opt.allowed.includes(v) ? 'ok' : ''}`} title={naked ? 'unlimited or large loss: needs “defined risk only” off' : ''}>
        <input type="checkbox" checked={opt.allowed.includes(v)} onChange={e => set({ allowed: e.target.checked ? [...opt.allowed, v] : opt.allowed.filter((x: string) => x !== v) })} /> {l}{naked && ' ⚠'}</label>)}</div>
    </details>
    <details className="od-set" open><summary>Strikes</summary>
      {(['entry_strike', 'short_strike'] as const).map(k => <label key={k} className="od-row">{k === 'entry_strike' ? 'Bought leg' : 'Sold leg'}
        <select aria-label={`${k} mode`} value={opt[k].mode} onChange={e => setRule(k, { mode: e.target.value })}><option value="ATM_OFFSET">ATM ± steps</option><option value="DELTA">by delta</option><option value="PREMIUM">by premium</option><option value="WALL">at the OI wall</option></select>
        {opt[k].mode === 'ATM_OFFSET' && <input aria-label={`${k} offset`} type="number" min={-20} max={20} value={opt[k].offset} onChange={e => setRule(k, { offset: Number(e.target.value) })} />}
        {opt[k].mode === 'DELTA' && <input aria-label={`${k} delta`} type="number" step={0.05} min={0.05} max={0.95} value={opt[k].delta} onChange={e => setRule(k, { delta: Number(e.target.value) })} />}
        {opt[k].mode === 'PREMIUM' && <input aria-label={`${k} premium`} inputMode="decimal" value={opt[k].premium} onChange={e => setRule(k, { premium: e.target.value })} />}</label>)}
      <label className="od-row">Spread / condor width <input aria-label="Wing steps" type="number" min={1} max={40} value={opt.wing_steps} onChange={e => set({ wing_steps: Number(e.target.value) })} /> strike steps</label>
    </details>
    <details className="od-set" open><summary>Size, exits and gates</summary>
      <label className="od-row">Max loss per position ₹<input aria-label="Max loss" inputMode="decimal" value={opt.max_loss} onChange={e => set({ max_loss: e.target.value })} />
        max lots <input aria-label="Max lots" type="number" min={1} value={opt.max_lots} onChange={e => set({ max_lots: Number(e.target.value) })} /></label>
      <label className="od-row">Stop at <input aria-label="Stop %" type="number" min={1} max={100} value={opt.stop_pct} onChange={e => set({ stop_pct: Number(e.target.value) })} />% · target at
        <input aria-label="Target %" type="number" min={1} max={100} value={opt.target_pct} onChange={e => set({ target_pct: Number(e.target.value) })} />% · exit by
        <input aria-label="Time exit" type="time" value={opt.time_exit} onChange={e => set({ time_exit: e.target.value })} /></label>
      <label className="od-row">No entry after <input aria-label="No entry after" type="time" value={opt.no_entry_after} onChange={e => set({ no_entry_after: e.target.value })} /> or in the first
        <input aria-label="Opening minutes" type="number" min={0} max={120} value={opt.no_entry_first_min} onChange={e => set({ no_entry_first_min: Number(e.target.value) })} /> min</label>
      <label className="od-row">Data quality ≥ <input aria-label="Min quality" type="number" value={opt.min_quality} onChange={e => set({ min_quality: Number(e.target.value) })} />
        read age ≤ <input aria-label="Max read age" type="number" min={15} value={opt.max_read_age_s} onChange={e => set({ max_read_age_s: Number(e.target.value) })} />s</label>
      <label className="od-row">Days to expiry ≥ <input aria-label="Min days" type="number" min={0} value={opt.min_days} onChange={e => set({ min_days: Number(e.target.value) })} />
        report-card hit rate ≥ <input aria-label="Min report rate" type="number" min={0} max={100} value={opt.min_report_rate} onChange={e => set({ min_report_rate: Number(e.target.value) })} />% (0 off)</label>
      <p className="cfg-note">The desk's own step 6 (trade plan & size) still sizes orders on its instruments; these settings size the options position.</p>
    </details>
  </section>;
}

/* ---------- Output: the F&O plan, added after the desk's own outputs ---------- */
export function FnoOutput({ opt, plans, focus, setFocus, deskId, engine }: { opt: S; plans: Record<string, Row>; focus: string; setFocus: (u: string) => void; deskId: string; engine: Record<string, number | null> }) {
  const plan = plans[focus];
  const [hist, , reload] = useData<Row>(`oc/plans?desk_id=${deskId}&limit=20`, 60_000);
  const [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const record = () => api('oc/plan', 'POST', { underlying: plan!.underlying, settings: opt, desk_id: deskId, record: true, engine_score: engine[plan!.underlying] ?? null })
    .then(d => { setMsg(`Recorded plan ${d.plan_id.slice(0, 8)} (${d.decision}) with the read it used.`); setErr(''); reload(); }).catch(e => setErr(String(e.message ?? e)));
  const toBuilder = () => {
    try { localStorage.setItem('corei.oc.legs', JSON.stringify((plan!.legs ?? []).map((l: Row) => ({ kind: l.kind, side: l.side, strike: l.strike, lots: l.lots }))));
      const sel = JSON.parse(localStorage.getItem('corei.oc.sel') ?? '{}'); localStorage.setItem('corei.oc.sel', JSON.stringify({ ...sel, underlying: plan!.underlying, expiry: plan!.expiry })); } catch { /* private window */ }
    goto('Option chain', 'builder');
  };
  const credit = plan?.premium_side === 'CREDIT';
  return <section className="od-block" aria-label="F&O plan">
    <UlTabs opt={opt} focus={focus} setFocus={setFocus} plans={plans} />
    <Msg error={err} notice={msg} />
    {plan?.legs?.length ? <>
      <table className="cfg-table compact"><caption>{plan.underlying} · expiry {plan.expiry} · lot {plan.lot_size}</caption><thead><tr><th>Side</th><th>Strike</th><th>Type</th><th>Lots</th><th>Price</th></tr></thead><tbody>
        {plan.legs.map((l: Row, i: number) => <tr key={i}><td className={l.side === 'BUY' ? 'up' : 'down'}>{l.side}</td><td>{l.strike}</td><td>{l.kind}</td><td>{l.lots}</td><td>{l.price}</td></tr>)}
      </tbody></table>
      <div className="intel-kpis">
        <div className="intel-kpi"><small>{credit ? 'Net credit' : 'Net debit'}</small><b>{fmt(Math.abs(Number(plan.net_premium)))}</b></div>
        <div className="intel-kpi"><small>Max profit</small><b className="up">{plan.max_profit === 'UNLIMITED' ? 'Unlimited' : fmt(plan.max_profit)}</b></div>
        <div className="intel-kpi"><small>Max loss</small><b className="down">{fmt(plan.max_loss)}</b></div>
        <div className="intel-kpi"><small>Breakevens</small><b>{(plan.breakevens ?? []).map((b: string) => fmt(b, 0)).join(' · ') || '—'}</b></div>
        <div className="intel-kpi" title="model estimate"><small>PoP (model)</small><b>{fmt(plan.pop, 1)}%</b></div>
      </div>
      {plan.exits && <p className="cfg-note">Exits: {plan.exits.rule} — stop at ₹{fmt(plan.exits.stop_loss_rupees)}{plan.exits.target_rupees && `, target at ₹${fmt(plan.exits.target_rupees)}`}.</p>}
      <div className="od-row"><button type="button" onClick={() => void record()}>Record plan</button><button type="button" onClick={toBuilder}>Open in strategy builder</button></div>
      <FnoBasket underlying={plan.underlying} expiry={plan.expiry} legs={plan.legs.map((l: Row) => ({ strike: l.strike, kind: l.kind, side: l.side, lots: l.lots }))} label={String(plan.structure ?? 'plan')}
        held={plan.decision === 'PLAN' ? [] : plan.held} />
    </> : <p className="cfg-note">{plan ? `No legs: ${plan.decision}. ${(plan.held ?? []).join(' · ')}` : 'No plan yet.'}</p>}
    <details className="od-set"><summary>Recorded plans ({(hist?.items ?? []).length})</summary>
      <table className="cfg-table compact"><thead><tr><th>When</th><th>Underlying</th><th>Decision</th><th>Structure</th><th>Max loss</th></tr></thead><tbody>
        {(hist?.items ?? []).map((h: Row) => <tr key={h.id}><td><small>{fmtTime(h.created_at, true, IST)}</small></td><td>{h.underlying} {h.expiry}</td><td>{h.decision}</td>
          <td>{(h.structure ?? '').replace(/_/g, ' ').toLowerCase()}</td><td>{fmt(h.plan?.max_loss)}</td></tr>)}
        {hist && !hist.items?.length && <tr><td colSpan={5} className="cfg-note">None yet.</td></tr>}
      </tbody></table></details>
  </section>;
}

/* ---------- 0.93.0 Processing step 9: contract selector (which call or put, entry / stop / target on its premium) ---------- */
const COMP: [string, string, string][] = [['edge', 'Gain', 'expected premium gain at the target index level after the horizon (Black-76), against the price paid'],
  ['flow', 'Flow', "this contract's build-up over the reads, plus the opposite side's writers today"], ['trend', 'Trend', "the premium's slope over the reads and where it stands against its average"],
  ['iv', 'IV', 'cheaper IV than at the money, and a low IV rank, are better for a buyer'], ['liquidity', 'Liq', 'tight bid/ask spread'], ['theta', 'Decay', 'time decay over the horizon, as % of the premium']];
const tag = (b?: string) => b ? b.replace(/_/g, ' ').toLowerCase() : '—';

export const selNote = (opt: S) => { const x = opt.selector ?? {}; return x.enabled === false ? 'off' :
  `${String(x.mode ?? 'BUY').toLowerCase()} · ATM ± ${x.strikes_around} · Δ ${x.mode === 'SELL' ? `${x.sell_delta_min}–${x.sell_delta_max}` : `${x.delta_min}–${x.delta_max}`} · ${x.hold_minutes} min · R:R ≥ ${x.min_rr}`; };
export function selChips(opt: S, sels: Record<string, Row>, errs: Record<string, string>) {
  return <>{opt.underlyings.slice(0, 4).map((u: string) => { const r = sels[u];
    if (!r) return <span key={u} className="pp-chip bad" title={errs[u] || 'no read'}>{u} {errs[u] ? '⚠' : '…'}</span>;
    const c = r.chosen; return <span key={u} className={`pp-chip ${r.decision === 'PLAN' ? 'ok' : 'warn'}`} title={(r.held ?? []).join(' · ') || r.decision}>
      {u} {c ? `${c.side === 'SELL' ? 'sell ' : ''}${c.strike} ${c.kind} @ ${c.entry}` : r.decision}</span>; })}</>;
}

/** The selector's window: settings, and every candidate with its data, six scores and the reasons (or why it was left out). */
export function FnoSelector({ opt, set, sels, errs, focus, setFocus }: { opt: S; set: (p: S) => void; sels: Record<string, Row>; errs: Record<string, string>;
  focus: string; setFocus: (u: string) => void }) {
  const x = { ...OPTIONS_DEFAULT.selector, ...(opt.selector ?? {}) }, r = sels[focus];
  const put = (p: Row) => set({ selector: { ...x, ...p } });
  const num = (k: string, label: string, step = 1, min?: number, max?: number, unit = '') => <label className="od-row">{label}
    <input aria-label={label} type="number" step={step} min={min} max={max} value={x[k]} onChange={e => put({ [k]: Number(e.target.value) })} />{unit}</label>;
  return <section className="od-win" aria-label="Contract selector">
    <p className="cfg-note">Which call (bull view) or put (bear view) to buy, from every contract near the money: its premium, spread, volume, OI and OI change, IV, the four greeks, build-up and the premium's trend over the stored reads. Entry, stop and target are on the option's premium, repriced at the index levels the view implies. Model figures are estimates.</p>
    <UlTabs opt={opt} focus={focus} setFocus={setFocus} plans={sels} />
    {!r ? <p className="cfg-note">{errs[focus] || `Waiting for a stored read of ${focus}.`}</p> : <>
      <Step n={9} title={`Contract · ${r.kind ?? 'none'}`} status={r.decision === 'PLAN' ? 'ok' : 'warn'}>
        {r.chosen ? <><b>{r.chosen.contract}</b> · entry {r.chosen.entry} · stop {r.chosen.stop} · target {r.chosen.target} · R:R {r.chosen.rr}</> : r.decision}
        <small> · direction {String(r.direction).toLowerCase()} · {r.index_levels ?? (r.sigma_points != null ? `σ ${r.sigma_points} pts` : '')}</small>
        {(r.held ?? []).map((h: string) => <div key={h} className="cfg-error-text"><small>{h}</small></div>)}
        {(r.reasons ?? []).length > 0 && <div><small>{r.reasons.join(' · ')}</small></div>}</Step>
      <div className="cfg-scroll od-rank" role="region" aria-label="Candidate contracts" tabIndex={0}>
        <table className="cfg-table compact"><caption>{focus} {r.expiry} · {r.kind} candidates, best first · {r.reads_used} earlier read(s) for trend and flow</caption>
          <thead><tr><th>#</th><th>Strike</th><th>Premium</th><th>Spread</th><th>Δ</th><th>Γ</th><th>Θ/day</th><th>Vega</th><th>IV</th><th>OI</th><th>ΔOI day</th><th>ΔOI reads</th><th>Volume</th><th>Build-up</th><th title="premium slope per read over the reads">Slope</th>
            {COMP.map(([k, l, t]) => <th key={k} title={t}>{l}</th>)}<th>Score</th></tr></thead>
          <tbody>{(r.candidates ?? []).map((c: Row, i: number) => <tr key={c.strike} className={c.excluded?.length ? 'od-out' : r.chosen?.strike === c.strike ? 'od-pick' : ''}
            title={c.excluded?.length ? `left out: ${c.excluded.join(' · ')}` : (c.why ?? []).join(' · ')}>
            <td>{c.excluded?.length ? '—' : i + 1}</td><td><b>{c.strike}</b> {c.kind}</td><td>{c.premium}</td><td>{c.spread_pct == null ? '—' : `${c.spread_pct}%`}</td>
            <td>{fmt(c.delta, 2)}</td><td>{fmt(c.gamma, 4)}</td><td>{fmt(c.theta, 1)}</td><td>{fmt(c.vega, 1)}</td><td>{fmt(c.iv, 1)}</td><td>{fmt(c.oi, 0)}</td>
            <td>{fmt(c.oi_chg_day, 0)}</td><td>{fmt(c.oi_chg_short, 0)}</td><td>{fmt(c.volume, 0)}</td><td>{tag(c.buildup)}</td><td>{c.premium_slope_pct == null ? '—' : `${c.premium_slope_pct > 0 ? '+' : ''}${c.premium_slope_pct}%`}</td>
            {COMP.map(([k]) => { const v = c.components?.[k]; return <td key={k} className={v == null ? '' : v > 0 ? 'od-pos' : v < 0 ? 'od-neg' : ''}>{v == null ? '—' : fmt(v, 0)}</td>; })}
            <td><b>{c.excluded?.length ? <small className="cfg-error-text">{c.excluded[0]}</small> : fmt(c.score, 1)}</b></td></tr>)}</tbody></table></div>
    </>}
    <details className="od-set" open><summary>Candidates and filters</summary>
      <label className="od-row"><input type="checkbox" checked={x.enabled} onChange={e => put({ enabled: e.target.checked })} /> Selector on (one call or put)</label>
      <label className="od-row">Mode <select aria-label="Selector mode" value={x.mode ?? 'BUY'} onChange={e => put({ mode: e.target.value })}>
        <option value="BUY">Buy (call in a bull view, put in a bear view)</option><option value="SELL">Sell (put in a bull view, call in a bear view)</option>
        <option value="AUTO">Auto (sell when the volatility view says sell premium, else buy)</option></select></label>
      {x.mode !== 'BUY' && <p className="cfg-note">A sold option has no defined loss: it is held while "defined risk only" is on (step 8), sized on its stop, and the broker blocks margin for it (checked in Broker mode baskets).</p>}
      {num('strikes_around', 'Strikes around ATM ±', 1, 1, 30)}
      <label className="od-row">Premium ₹<input aria-label="Min premium" inputMode="decimal" value={x.min_premium} onChange={e => put({ min_premium: e.target.value })} />
        to ₹<input aria-label="Max premium" inputMode="decimal" value={x.max_premium} onChange={e => put({ max_premium: e.target.value })} /></label>
      {num('max_spread_pct', 'Bid/ask spread ≤', 0.5, 0.5, 50, '%')}
      {num('min_volume', 'Volume ≥', 100, 0)}{num('min_oi', 'OI ≥', 1000, 0)}
      {x.mode !== 'BUY' && <label className="od-row">Sold leg delta from <input aria-label="Sell delta min" type="number" step={0.05} min={0.01} max={0.99} value={x.sell_delta_min} onChange={e => put({ sell_delta_min: Number(e.target.value) })} />
        to <input aria-label="Sell delta max" type="number" step={0.05} min={0.01} max={0.99} value={x.sell_delta_max} onChange={e => put({ sell_delta_max: Number(e.target.value) })} /></label>}
      <label className="od-row">Delta from <input aria-label="Delta min" type="number" step={0.05} min={0.01} max={0.99} value={x.delta_min} onChange={e => put({ delta_min: Number(e.target.value) })} />
        to <input aria-label="Delta max" type="number" step={0.05} min={0.01} max={0.99} value={x.delta_max} onChange={e => put({ delta_max: Number(e.target.value) })} /></label>
      {num('lookback_reads', 'Trend and flow over the last', 1, 2, 200, ' reads')}
    </details>
    <details className="od-set" open><summary>Entry, stop, target and size</summary>
      {num('hold_minutes', 'Horizon', 5, 5, 7200, ' min')}
      {num('target_sigma', 'Target: index moves', 0.25, 0.25, 6, ' σ in the view’s direction')}
      <label className="od-row"><input type="checkbox" checked={x.use_walls} onChange={e => put({ use_walls: e.target.checked })} /> Cap the target at the opposite OI wall</label>
      {num('stop_sigma', 'Stop: index moves', 0.25, 0.25, 6, ' σ against the view')}
      {num('max_sl_pct', 'Stop never risks more than', 5, 5, 90, '% of the premium')}
      {x.mode !== 'BUY' && num('sell_stop_pct', 'A sold leg stops when the premium rises', 5, 5, 300, '%')}
      {num('min_rr', 'Reward / risk ≥', 0.25, 0, 20)}
      <label className="od-row">Size on <select aria-label="Size on" value={x.size_on} onChange={e => put({ size_on: e.target.value })}>
        <option value="PREMIUM">the whole premium (a gap can jump the stop)</option><option value="STOP">entry − stop</option></select> within max loss ₹{opt.max_loss}, ≤ {opt.max_lots} lots</label>
      <label className="od-row"><input type="checkbox" checked={x.avoid_rich_iv} onChange={e => put({ avoid_rich_iv: e.target.checked })} /> Hold a buy when the volatility view says sell premium</label>
    </details>
    <SelectorBacktest opt={opt} focus={focus} />
    <details className="od-set"><summary>Score weights</summary>
      {COMP.map(([k, l, t]) => <label key={k} className="od-row" title={t}>{l} <input aria-label={`Weight ${l}`} type="number" min={0} max={100} value={x.weights[k]}
        onChange={e => put({ weights: { ...x.weights, [k]: Number(e.target.value) } })} /> <small>{t}</small></label>)}
    </details>
  </section>;
}

/** Output: the selected contract, its levels, size, record, and its premium chart with the levels drawn (IST). */
export function FnoPick({ opt, sels, focus, setFocus, deskId, engine, tick }: { opt: S; sels: Record<string, Row>; focus: string; setFocus: (u: string) => void;
  deskId: string; engine: Record<string, number | null>; tick: number }) {
  const r = sels[focus], c = r?.chosen;
  const [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const record = () => api('oc/select', 'POST', { underlying: focus, settings: opt, desk_id: deskId, record: true, engine_score: engine[focus] ?? null })
    .then(d => { setMsg(`Recorded selection ${d.plan_id.slice(0, 8)} (${d.decision}) with the read it used.`); setErr(''); }).catch(e => setErr(String(e.message ?? e)));
  const q = c ? `oc/intraday?underlying=${encodeURIComponent(focus)}&expiry=${r.expiry}&hours=8&strikes=${c.strike}` : null;
  const [data] = useData<Row>(q, 0, [q, tick]);
  return <section className="od-block" aria-label="Selected contract">
    <UlTabs opt={opt} focus={focus} setFocus={setFocus} plans={sels} />
    <Msg error={err} notice={msg} />
    {!r ? <p className="cfg-note">No selection yet.</p> : !c ? <p className="cfg-note">No contract: {r.decision}. {[...(r.reasons ?? []), ...(r.held ?? [])].join(' · ')}</p> : <>
      <p className="od-contract"><b>{c.side ?? 'BUY'} {c.contract}</b> {pill(r.decision, r.decision === 'PLAN' ? 'ok' : 'warn')} <small>score {fmt(c.score, 1)} · {c.index_levels}</small></p>
      <div className="intel-kpis">
        <div className="intel-kpi"><small>Entry</small><b>{c.entry}</b></div>
        <div className="intel-kpi"><small>Stop</small><b className="down">{c.stop}</b></div>
        <div className="intel-kpi"><small>Target</small><b className="up">{c.target}</b></div>
        <div className="intel-kpi"><small>Reward : risk</small><b>{c.rr}</b></div>
        <div className="intel-kpi"><small>Lots × lot</small><b>{c.lots ?? '—'} × {r.lot_size}</b></div>
        <div className="intel-kpi"><small>Risk to stop</small><b className="down">{fmt(c.risk_rupees)}</b></div>
        <div className="intel-kpi"><small>Reward at target</small><b className="up">{fmt(c.reward_rupees)}</b></div>
        <div className="intel-kpi" title={c.side === 'SELL' ? c.worst_case : 'a long option can lose its whole premium (a gap jumps the stop)'}><small>Worst case{c.side === 'SELL' ? '' : ' (premium)'}</small>
          <b className={c.side === 'SELL' ? 'down' : ''}>{c.side === 'SELL' ? 'Unlimited' : fmt(c.worst_case_rupees)}</b></div>
      </div>
      {(r.held ?? []).map((h: string) => <p key={h} className="cfg-error-text"><small>{h}</small></p>)}
      <p className="cfg-note">Trail: {c.trail}.</p>
      <PremiumChart rows={data?.items ?? []} strike={c.strike} kind={c.kind} levels={{ entry: c.entry, stop: c.stop, target: c.target }} />
      <div className="od-row"><button type="button" onClick={() => void record()}>Record selection</button></div>
      {c.lots && <FnoBasket underlying={focus} expiry={r.expiry} legs={[{ strike: c.strike, kind: c.kind, side: c.side ?? 'BUY', lots: c.lots }]} stop={c.stop} target={c.target} label={`${c.side ?? 'BUY'} ${c.strike} ${c.kind}`} held={r.decision === 'PLAN' ? [] : r.held} />}
    </>}
  </section>;
}

function PremiumChart({ rows, strike, kind, levels }: { rows: Row[]; strike: string; kind: string; levels: Record<string, string> }) {
  const key = Object.keys(rows.at(-1)?.strikes ?? {}).find(k => Number(k) === Number(strike));
  const pts = rows.map(x => ({ t: new Date(x.taken_at).getTime(), v: key ? Number(x.strikes?.[key]?.[`${kind.toLowerCase()}_ltp`]) : NaN })).filter(p => isFinite(p.v));
  if (pts.length < 2) return <p className="cfg-note">Premium chart of {strike} {kind}: needs at least two stored reads today.</p>;
  const W = 900, H = 160, P = 34, lv = Object.values(levels).map(Number), all = [...pts.map(p => p.v), ...lv];
  const lo = Math.min(...all), hi = Math.max(...all), t0 = pts[0].t, t1 = pts.at(-1)!.t;
  const X = (t: number) => P + ((t - t0) / (t1 - t0 || 1)) * (W - 2 * P), Y = (v: number) => 8 + ((hi - v) / (hi - lo || 1)) * (H - 26);
  return <figure className="oc-fig od-chart"><figcaption>{strike} {kind} premium today, with entry, stop and target</figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${strike} ${kind} premium chart`}>
      {(['target', 'entry', 'stop'] as const).map(k => <g key={k}><line x1={P} x2={W - P} y1={Y(Number(levels[k]))} y2={Y(Number(levels[k]))} className={`od-lvl ${k}`} />
        <text x={W - P + 2} y={Y(Number(levels[k])) + 4} className="oc-lab">{k} {levels[k]}</text></g>)}
      <polyline className="oc-line s0" fill="none" points={pts.map(p => `${X(p.t)},${Y(p.v)}`).join(' ')} />
      <text x={P} y={H - 2} className="oc-lab">{fmtTime(t0, false, IST)} IST</text><text x={W - P} y={H - 2} textAnchor="end" className="oc-lab">{fmtTime(t1, false, IST)} IST</text>
    </svg></figure>;
}

/* ---------- 0.94.0 broker: daily login, daily preparation, contract master, holidays, positions ---------- */
const LOGIN_TONE: Record<string, string> = { VALID: 'ok', EXPIRING: 'warn', EXPIRED: 'bad', NONE: 'bad' };
const left = (m?: number | null) => m == null ? '' : m >= 120 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`;

/** The ribbon's login state of an account that reads chains, with the daily 2FA one click away when it is needed. */
function LoginChip({ a }: { a: Row }) {
  const l = a.login ?? {};
  return <span className="od-login" title={l.expires_at ? `${a.code}: login valid until ${fmtTime(l.expires_at, true, IST)} IST` : `${a.code}: no login today`}>
    {pill(`${a.code} ${l.status === 'VALID' || l.status === 'EXPIRING' ? `login ${left(l.minutes_left)}` : l.status === 'EXPIRED' ? 'login expired' : 'not logged in'}`, LOGIN_TONE[l.status] ?? '')}
    {l.status !== 'VALID' && <button type="button" className="link" onClick={() => void brokerLogin(a.account_id)}>Log in</button>}</span>;
}

const stepText = (r?: Row | null) => !r ? 'not run today' : r.ok ? `done ${fmtTime(r.at, false, IST)} IST` : `failed ${fmtTime(r.at, false, IST)} IST (attempt ${r.attempts})`;

/** Input: each Upstox account's daily login, today's preparation (contracts and holidays), the contract master's age and the next holidays. */
export function FnoBroker() {
  const [b, err, reload] = useData<Row>('oc/broker', 60_000);
  const [plans] = useData<Row>('md/plans', 120_000);
  // 0.97.0 data check: an index collected ALWAYS keeps stale after-hours quotes as candles (seen live: NIFTY 50 bars at 20:10–23:55 IST)
  const always: Row[] = (plans?.items ?? []).filter((p: Row) => p.status !== 'ARCHIVED' && /^(NSE|BSE)_INDEX\|/.test(String(p.broker_symbol)) && p.schedule === 'ALWAYS');
  const [busy, setBusy] = useState(''), [msg, setMsg] = useState(''), [e2, setE2] = useState('');
  const run = (id: string) => { setBusy(id); setE2(''); api('oc/prep/run', 'POST', { account_id: id })
    .then(r => { setMsg(`Preparation: contracts ${r.contracts?.ok ? 'synced' : 'failed'}, holidays ${r.holidays?.ok ? 'imported' : 'failed'}.`); reload(); })
    .catch(x => setE2(String(x.message ?? x))).finally(() => setBusy('')); };
  return <details className="od-set" open aria-label="Broker and daily preparation"><summary>Broker login and daily preparation</summary>
    <Msg error={err || e2} notice={msg} />
    <p className="cfg-note">Every trading day the account holder logs in once (2FA; Upstox logins end at 03:30 IST). After 08:45 IST, once the login is valid, the server syncs the contract master of every underlying the account reads and imports the exchange holidays (Mondays, or when none are known). Reads stop with LOGIN_NEEDED while the login is missing.</p>
    {b && !b.accounts?.length && <p className="cfg-note">No Upstox account yet: add one in Setup › Accounts.</p>}
    {(b?.accounts ?? []).map((a: Row) => <div key={a.account_id} className="od-broker">
      <div className="od-row"><b>{a.code}</b> <LoginChip a={a} /> <small>reads {a.underlyings?.join(', ') || 'nothing yet'}</small></div>
      <div className="od-row"><small>Contracts: {stepText(a.prep?.contracts)}{a.prep?.contracts && !a.prep.contracts.ok ? ` — ${Object.entries(a.prep.contracts.detail ?? {}).filter(([, v]: any) => v?.error).map(([u, v]: any) => `${u}: ${v.error}`).join(' · ')}` : ''}</small></div>
      <div className="od-row"><small>Holidays: {stepText(a.prep?.holidays)}{a.prep?.holidays?.ok === false ? ` — ${a.prep.holidays.detail?.error ?? ''}` : ''}</small></div>
      <button type="button" disabled={busy === a.account_id || a.login?.status === 'EXPIRED' || a.login?.status === 'NONE'} onClick={() => run(a.account_id)}
        title={a.login?.status === 'EXPIRED' || a.login?.status === 'NONE' ? 'log in first' : 'sync contracts and import holidays now'}>{busy === a.account_id ? 'Running…' : 'Run preparation now'}</button>
    </div>)}
    {b && <table className="cfg-table compact od-watch"><caption>Contract master (lot size, freeze quantity, expiries)</caption><thead><tr><th>Underlying</th><th>Contracts</th><th>Listed</th><th>Synced (IST)</th></tr></thead><tbody>
      {Object.entries(b.contracts ?? {}).map(([u, c]: [string, any]) => <tr key={u}><td>{u}</td><td>{c.contracts}</td><td>{c.today ? pill('today', 'ok') : <>{c.seen_on} {pill('stale', 'warn')}</>}</td><td>{fmtTime(c.synced_at, !c.today, IST)}</td></tr>)}
      {!Object.keys(b.contracts ?? {}).length && <tr><td colSpan={4} className="cfg-note">Never synced.</td></tr>}</tbody></table>}
    {b && <p className="cfg-note">Next holidays · NSE: {b.holidays?.NSE?.next?.join(', ') || 'none known'} · BSE: {b.holidays?.BSE?.next?.join(', ') || 'none known'}
      {b.holidays?.NSE && !b.holidays.NSE.imported_ahead ? ' · only the fixed national holidays are known: import the exchange list (Monitor › Calendar) when NSE publishes it' : ''}</p>}
    {always.map(p => <p key={p.id} className="cfg-error-text" role="note">{p.broker_symbol} is collected ALWAYS: after-hours quotes become flat candles on the chart. Set its schedule to market hours (SESSIONS) in Market data.
      <button type="button" className="link" onClick={() => goto('Market data')}>Market data ↗</button></p>)}
  </details>;
}

/** Output 6: the F&O positions at the broker (read-only), P&L computed from the broker's values, the selected contract marked. */
export function FnoPositions({ sels, focus }: { sels: Record<string, Row>; focus: string }) {
  const [b] = useData<Row>('oc/broker', 60_000);
  const [pp] = useData<Row>('trading/paper-accounts', 0);
  // 0.98.0: COREI's paper books first (where baskets fill), then broker accounts logged in today
  const accts: Row[] = [...(pp?.items ?? []).filter((x: Row) => x.status !== 'ARCHIVED').map((x: Row) => ({ account_id: x.id, code: `${x.code} (paper)`, paper: true })),
    ...(b?.accounts ?? []).filter((a: Row) => a.login?.status === 'VALID' || a.login?.status === 'EXPIRING').map((a: Row) => ({ ...a, code: `${a.code} (broker)` }))];
  const [pick, setPick] = useState('');
  const id = accts.some(a => a.account_id === pick) ? pick : accts[0]?.account_id || '';
  const isPaper = !!accts.find(a => a.account_id === id)?.paper;
  const [p, err, reload] = useData<Row>(id ? `oc/book?account_id=${id}` : null, 15_000, [id]);
  const [confirm, setConfirm] = useState(''), [why, setWhy] = useState(''), [msg, setMsg] = useState(''), [e2, setE2] = useState('');
  useEffect(() => { const f = () => reload(); window.addEventListener('corei-baskets-changed', f); return () => window.removeEventListener('corei-baskets-changed', f); }, [reload]);
  const exitAll = () => api('oc/exit-all', 'POST', { account_id: id, reason: why, confirm }).then(r => { setMsg(`Exit all: ${r.closed} close order(s).`); setE2(''); setConfirm(''); reload(); })
    .catch(e => setE2(String(e.message ?? e)));
  const openN = (p?.items ?? []).filter((x: Row) => x.open).length;
  const c = sels[focus]?.chosen, exp = sels[focus]?.expiry;
  const mine = (x: Row) => c && x.underlying === focus && x.strike === String(c.strike) && x.kind === c.kind && x.expiry === exp;
  return <section className="od-block" aria-label="Broker positions">
    {!accts.length ? <p className="cfg-note">No paper account and no broker account logged in today.</p> : <>
      <div className="od-row">Account <select aria-label="Positions account" value={id} onChange={e => setPick(e.target.value)}>{accts.map(a => <option key={a.account_id} value={a.account_id}>{a.code}</option>)}</select>
        <button type="button" onClick={reload}>Refresh</button> {p && <span>Day P&L <b className={Number(p.pnl) >= 0 ? 'up' : 'down'}>{fmt(p.pnl)}</b></span>}</div>
      <Msg error={err || e2} notice={msg} />
      {p && <div className="cfg-scroll" role="region" aria-label="Positions table" tabIndex={0}><table className="cfg-table compact"><thead><tr><th>Contract</th><th>P&L</th><th>LTP</th><th>Avg</th><th>Lots</th><th>Qty</th><th>Broker P&L</th></tr></thead><tbody>
        {(p.items ?? []).map((x: Row) => <tr key={x.instrument_key} className={mine(x) ? 'od-pick' : x.open ? '' : 'od-out'} title={x.mapped ? '' : 'not in the synced contract master'}>
          <td>{x.mapped ? `${x.underlying} ${x.strike} ${x.kind}` : x.symbol}<br /><small>{x.mapped ? x.expiry : ''}</small>{mine(x) && <> {pill('selected', 'ok')}</>}{!x.open && <small> closed</small>}</td>
          <td className={Number(x.pnl) >= 0 ? 'od-pos' : 'od-neg'}><b>{fmt(x.pnl)}</b></td><td>{x.last_price ?? '—'}</td><td>{x.average_price}</td>
          <td>{x.lots ?? '—'}</td><td>{x.quantity}</td><td>{fmt(x.broker_pnl)}{x.pnl_differs && <small className="cfg-error-text" title="the broker's figure differs from its own values"> ≠</small>}</td></tr>)}
        {!(p.items ?? []).length && <tr><td colSpan={7} className="cfg-note">No F&O positions today.</td></tr>}</tbody></table></div>}
      {p && <p className="cfg-note">{p.note}{isPaper ? '' : ' Read-only: square off at the broker.'}</p>}
      {isPaper && openN > 0 && <div className="od-row od-exit" role="group" aria-label="Exit all">
        <input aria-label="Exit reason" placeholder="reason" value={why} onChange={e => setWhy(e.target.value)} />
        <input aria-label="Type EXIT ALL" placeholder="type EXIT ALL" value={confirm} onChange={e => setConfirm(e.target.value)} />
        <button type="button" className="danger" disabled={confirm !== 'EXIT ALL' || why.trim().length < 5} onClick={() => void exitAll()}>Exit all {openN} option position(s)</button></div>}
    </>}
  </section>;
}

/* ---------- 0.95.0 options baskets: review, then place through risk and the order engine (paper first) ---------- */
type Leg = { strike: string | number; kind: string; side: string; lots: number };
const newKey = () => `ob-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

/** Review a basket (legs buy-first, slices under the freeze quantity, limits from the read, margin for broker), then place it. */
export function FnoBasket({ underlying, expiry, legs, stop, target, planId, label, held, exitPlan }: { underlying: string; expiry: string; legs: Leg[];
  stop?: string; target?: string; planId?: string; label: string; held?: string[]; exitPlan?: Row | null }) {
  const [paper] = useData<Row>('trading/paper-accounts', 0);
  const [b] = useData<Row>('oc/broker', 60_000);
  const [mode, setMode] = useState<'PAPER' | 'BROKER'>('PAPER'), [acct, setAcct] = useState(''), [buf, setBuf] = useState(4), [protect, setProtect] = useState(true);
  const [pv, setPv] = useState<Row | null>(null), [done, setDone] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const [key, setKey] = useState(newKey());
  const [enforce, setEnforce] = useState(true), [atBroker, setAtBroker] = useState(false);   // 1.1.0: the basket's exit plan, enforced by COREI
  const papers: Row[] = (paper?.items ?? []).filter((x: Row) => x.status !== 'ARCHIVED');
  const brokers: Row[] = (b?.accounts ?? []);
  const list = mode === 'PAPER' ? papers.map(x => ({ id: x.id, label: `${x.code} (paper, ${x.currency})` })) : brokers.map(x => ({ id: x.account_id, label: `${x.code} (broker)` }));
  const id = list.some(x => x.id === acct) ? acct : list[0]?.id ?? '';
  const single = legs.length === 1;   // 0.97.0: a sold leg carries its stop (above) and target (below) too
  const body = () => ({ account_id: id, mode, underlying, expiry, buffer_ticks: buf, ticket_key: key, plan_id: planId || null,
    legs: legs.map(l => ({ strike: String(l.strike), kind: l.kind, side: l.side, lots: l.lots })),
    ...(single && protect && stop && !exitPlan ? { stop_loss: stop } : {}), ...(single && protect && target && !exitPlan ? { take_profit: target } : {}),
    ...(exitPlan && enforce ? { exit_plan: { ...exitPlan, enforce_at_broker: mode === 'BROKER' && atBroker } } : {}) });
  const review = () => { setBusy(true); setErr(''); setDone(null); api('oc/basket/preview', 'POST', body()).then(setPv).catch(e => { setPv(null); setErr(String(e.message ?? e)); }).finally(() => setBusy(false)); };
  const place = () => { setBusy(true); setErr(''); api('oc/basket', 'POST', body()).then(d => { setDone(d); setPv(null); setKey(newKey()); window.dispatchEvent(new Event('corei-baskets-changed')); })
    .catch(e => setErr(String(e.message ?? e))).finally(() => setBusy(false)); };
  useEffect(() => { setPv(null); setDone(null); }, [JSON.stringify(legs), mode, id, buf, protect, enforce, atBroker, JSON.stringify(exitPlan)]);   // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="od-basket" role="group" aria-label={`Basket: ${label}`}>
    {!!held?.length && <p className="cfg-error-text" role="note">The desk says HOLD: {held.join(' · ')}. Review only if you mean to override it.</p>}
    <div className="od-row">
      <select aria-label="Basket mode" value={mode} onChange={e => setMode(e.target.value as 'PAPER' | 'BROKER')}>
        <option value="PAPER">Paper (simulated fills)</option><option value="BROKER">Broker (the account's own environment)</option></select>
      <select aria-label="Basket account" value={id} onChange={e => setAcct(e.target.value)}>{list.length ? list.map(x => <option key={x.id} value={x.id}>{x.label}</option>) : <option value="">{mode === 'PAPER' ? 'no paper account: add one in Portfolio › Paper accounts' : 'no Upstox account'}</option>}</select>
      <label>buffer <input aria-label="Buffer ticks" type="number" min={0} max={100} value={buf} onChange={e => setBuf(Number(e.target.value))} /> ticks</label>
      {single && (stop || target) && !exitPlan && <label><input type="checkbox" checked={protect} onChange={e => setProtect(e.target.checked)} /> stop {stop} · target {target} on the order</label>}
      {exitPlan && <label title="COREI watches the basket's net value on every chain read and closes all its legs through risk the first time a level is reached">
        <input type="checkbox" aria-label="Enforce exits" checked={enforce} onChange={e => setEnforce(e.target.checked)} /> enforce exits: {exitPlan.debit ? 'value' : 'cost to close'}
        {exitPlan.stop_value ? ` stop ${exitPlan.stop_value}` : ''}{exitPlan.target_value ? ` · target ${exitPlan.target_value}` : ''}{exitPlan.trail_pct ? ` · trail ${exitPlan.trail_pct}%` : ''}{exitPlan.exit_after_min ? ` · ${exitPlan.exit_after_min} min` : ''}{exitPlan.exit_at ? ` · by ${exitPlan.exit_at}` : ''}</label>}
      {exitPlan && enforce && mode === 'BROKER' && <label><input type="checkbox" aria-label="Enforce at the broker" checked={atBroker} onChange={e => setAtBroker(e.target.checked)} /> also close broker legs automatically</label>}
      <button type="button" disabled={busy || !id} onClick={review}>Review basket</button>
    </div>
    <Msg error={err} />
    {pv && <>
      <p className="cfg-note">{pv.legs.length} leg(s), {pv.orders} order(s), buy legs first · read {pv.read_age_s} s old (limit {pv.quote_age_limit_s} s)</p>
      <div className="cfg-scroll" role="region" aria-label="Basket legs" tabIndex={0}><table className="cfg-table compact">
        <thead><tr><th>#</th><th>Leg</th><th>Limit (IOC)</th><th>Lots × lot</th><th>Slices</th><th>Bid / ask</th></tr></thead>
        <tbody>{pv.legs.map((l: Row) => <tr key={l.n}><td>{l.n + 1}</td><td className={l.side === 'BUY' ? 'od-pos' : 'od-neg'}>{l.side} {l.strike} {l.kind}</td><td><b>{l.limit_price ?? '—'}</b></td>
          <td>{l.lots} × {l.lot_size} = {l.quantity}</td><td title={l.freeze_qty ? `freeze quantity ${l.freeze_qty}` : ''}>{l.slices.join(' + ')}</td><td>{l.bid ?? '—'} / {l.ask ?? '—'}</td></tr>)}</tbody></table></div>
      <p className="cfg-note">Net {pv.premium_side === 'DEBIT' ? 'debit' : 'credit'} at the limits ₹{fmt(Math.abs(Number(pv.net_premium)))}{pv.margin ? ` · broker margin ₹${pv.margin.required ?? '?'} of ₹${pv.margin.available ?? '?'} available` : ''}.</p>
      {(pv.problems ?? []).map((p: string) => <p key={p} className="cfg-error-text">{p}</p>)}
      <div className="od-row"><button type="button" className="primary" disabled={busy || !pv.can_place} onClick={place}>
        Place {pv.orders} order(s) — {mode === 'PAPER' ? 'paper' : 'broker'}</button>
        <small>{mode === 'BROKER' ? "Sent by the dispatcher after risk; the account's environment (DEMO / LIVE) and four-eyes apply." : 'Fills simulated at the read’s prices.'} Every order passes risk, or none is placed.</small></div>
    </>}
    {done && <p className="cfg-note" role="status">Basket {done.id.slice(0, 8)}: <b>{done.state}</b> · {done.orders.map((o: Row) => `${o.side} ${o.broker_symbol} ${o.state.toLowerCase()}`).join(' · ')}{done.duplicate ? ' (already placed)' : ''}</p>}
  </div>;
}

/** Output: recent baskets, each order's state, and unwind for a basket that did not complete. */
export function FnoBaskets() {
  const [d, err, reload] = useData<Row>('oc/baskets?limit=10', 15_000);
  const [why, setWhy] = useState(''), [msg, setMsg] = useState(''), [e2, setE2] = useState('');
  useEffect(() => { const f = () => reload(); window.addEventListener('corei-baskets-changed', f); return () => window.removeEventListener('corei-baskets-changed', f); }, [reload]);
  const unwind = (id: string) => api(`oc/baskets/${id}/unwind`, 'POST', { reason: why }).then(r => { setMsg(`Unwind requested: ${r.closes.length} close order(s).`); setE2(''); reload(); }).catch(e => setE2(String(e.message ?? e)));
  // 1.1.0: close a basket now, cancel or re-price a working order (through the order engine; reason required, audited)
  const close = (id: string) => api(`oc/baskets/${id}/close`, 'POST', { reason: why }).then(r => { setMsg(`Closed: ${r.orders.length} close order(s).`); setE2(''); reload(); }).catch(e => setE2(String(e.message ?? e)));
  const cancel = (oid: string) => api(`trading/orders/${oid}/cancel`, 'POST', { reason: why }).then(() => { setMsg('Cancel requested.'); setE2(''); reload(); }).catch(e => setE2(String(e.message ?? e)));
  const [px, setPx] = useState<Record<string, string>>({});
  const modify = (oid: string) => api(`trading/orders/${oid}/modify`, 'POST', { limit_price: px[oid], reason: why }).then(() => { setMsg('New limit sent.'); setE2(''); reload(); }).catch(e => setE2(String(e.message ?? e)));
  const working = (o: Row) => ['APPROVED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED'].includes(o.state);
  const okWhy = why.trim().length >= 5;
  const items: Row[] = d?.items ?? [];
  return <section className="od-block" aria-label="Options baskets">
    <Msg error={err || e2} notice={msg} />
    {!items.length ? <p className="cfg-note">No baskets yet.</p> : <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>When (IST)</th><th>Basket</th><th>State</th><th>Orders</th><th>Exit plan</th><th /></tr></thead><tbody>
      {items.map(b => { const xp = b.exit_plan; return <tr key={b.id}><td>{fmtTime(b.created_at, true, IST)}</td><td>{b.underlying} {b.expiry} · {b.mode.toLowerCase()}</td>
        <td>{pill(b.state, b.state === 'COMPLETE' ? 'ok' : b.state === 'WORKING' ? '' : 'warn')}</td>
        <td>{b.orders.map((o: Row) => <div key={o.id} className="od-ord"><small>{o.side} {o.broker_symbol.split('|').pop()} {o.filled_qty}/{o.quantity} {o.state.toLowerCase()}</small>
          {working(o) && <><button type="button" disabled={!okWhy} title={okWhy ? 'cancel this order' : 'write a reason first'} onClick={() => void cancel(o.id)}>Cancel</button>
            <input aria-label={`New limit ${o.id}`} className="od-px" placeholder="limit" value={px[o.id] ?? ''} onChange={e => setPx({ ...px, [o.id]: e.target.value })} />
            <button type="button" disabled={!okWhy || !Number(px[o.id])} onClick={() => void modify(o.id)}>Modify</button></>}</div>)}</td>
        <td>{b.exit ? <span>{pill(`${b.exit.why.toLowerCase()} exit`, b.exit.why === 'TARGET' ? 'ok' : 'warn')} <small>at {b.exit.net_value}</small></span>
          : xp ? <small>{xp.debit ? 'value' : 'cost'} {b.value_now ?? '—'} · stop {xp.stop_value ?? '—'} · target {xp.target_value ?? '—'}{xp.trail_pct ? ` · trail ${xp.trail_pct}%` : ''}{xp.exit_after_min ? ` · ${xp.exit_after_min} min` : ''}{b.mode === 'BROKER' && !xp.enforce_at_broker ? ' · not enforced at the broker' : ''}</small>
          : <small>none</small>}</td>
        <td>{b.can_unwind && <button type="button" disabled={!okWhy} title={okWhy ? 'close the filled legs' : 'write a reason first'} onClick={() => void unwind(b.id)}>Unwind filled legs</button>}
          {!b.exit && b.state === 'COMPLETE' && <button type="button" className="danger" disabled={!okWhy} title={okWhy ? 'close every open leg now' : 'write a reason first'} onClick={() => void close(b.id)}>Close now</button>}</td></tr>; })}
    </tbody></table></div>}
    {items.length > 0 && <label className="od-row">Reason (for cancel, modify, close, unwind) <input aria-label="Unwind reason" value={why} onChange={e => setWhy(e.target.value)} placeholder="at least 5 characters, e.g. sell leg did not fill" /></label>}
  </section>;
}

/* ---------- 0.96.0 overview: the option chain around the money, beside the index chart and the decision card ---------- */
const kfmt = (v: unknown) => { const n = Number(v); return v == null || !isFinite(n) ? '—' : Math.abs(n) >= 1e5 ? `${(n / 1e5).toFixed(1)}L` : Math.abs(n) >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(Math.round(n)); };

/** The stored chain (no broker call) for the plan's expiry: ATM ± 8 strikes — CE OI, ΔOI, IV, LTP | strike | LTP, IV, ΔOI, OI —
 *  with the ATM, the OI walls, max pain and the selected contract marked. */
export function MiniChain({ underlying, plan, sel, tick, span = 8, cov }: { underlying: string; plan?: Row; sel?: Row; tick: number; span?: number; cov?: Row }) {
  const exp = plan?.expiry ?? cov?.expiry;   // 0.98.0: the desk's expiry even when no plan could be made
  const [d, err] = useData<Row>(exp ? `oc/chain?underlying=${encodeURIComponent(underlying)}&expiry=${exp}` : null, 0, [exp, tick]);
  const rows: Row[] = d?.rows ?? [];
  const spot = Number(d?.spot ?? plan?.spot);
  const i0 = rows.length ? rows.reduce((b, r, i) => Math.abs(Number(r.strike) - spot) < Math.abs(Number(rows[b].strike) - spot) ? i : b, 0) : 0;
  const near = rows.slice(Math.max(0, i0 - span), i0 + span + 1);
  const lv = d?.intel?.levels ?? plan?.levels ?? {}, pick = sel?.chosen;
  const maxOi = Math.max(1, ...near.flatMap(r => [Number(r.ce?.oi) || 0, Number(r.pe?.oi) || 0]));
  const side = (s: Row | null | undefined, kind: 'CE' | 'PE', k: string) => {
    const doi = s?.oi != null && s?.prev_oi != null ? Number(s.oi) - Number(s.prev_oi) : null, mine = pick && pick.kind === kind && String(pick.strike) === k;
    const cells = [<td key="oi" className="od-oi"><span className="od-bar" style={{ width: `${Math.round((Number(s?.oi) || 0) / maxOi * 100)}%` }} />{kfmt(s?.oi)}</td>,
      <td key="d" className={doi == null ? '' : doi > 0 ? 'od-pos' : 'od-neg'}>{doi == null ? '—' : `${doi > 0 ? '+' : ''}${kfmt(doi)}`}</td>,
      <td key="iv" className="od-iv">{fmt(s?.corei?.iv ?? s?.broker?.iv, 1)}</td>, <td key="l" className={mine ? 'od-pick-cell' : ''}><b>{s?.ltp ?? '—'}</b>{mine && <small> ← pick</small>}</td>];
    return kind === 'CE' ? cells : cells.reverse();
  };
  return <section className="od-ov-chain" aria-label="Option chain around the money">
    <header className="od-row"><b>{underlying} {exp ?? ''}</b> <small>{d ? `read ${ageText(age(d.taken_at))} ago · spot ${fmt(spot)} · walls ${fmt(lv.put_wall, 0)}–${fmt(lv.call_wall, 0)} · max pain ${fmt(lv.max_pain, 0)}` : ''}</small>
      <button type="button" className="link" onClick={() => goto('Option chain', 'workspace')}>Full chain ↗</button></header>
    <Msg error={err} />
    {near.length > 0 && near.every(r => !Number(r.ce?.oi) && !Number(r.pe?.oi) && !Number(r.ce?.ltp) && !Number(r.pe?.ltp)) && <p className="cfg-error-text" role="note">
      Nothing trades in {underlying} {exp}: every strike near the money has no open interest and no price. Choose a nearer expiry for {underlying} (Settings › Universe &amp; expiry › per-underlying expiry).</p>}
    {!near.length ? <p className="cfg-note">{exp ? `No stored read of ${underlying} ${exp} yet${cov && cov.status !== 'COVERED' ? ': schedule it above' : ''}.` : (cov?.reason ?? 'No expiry for this rule.')}</p> : <div className="cfg-scroll"><table className="cfg-table compact od-chain">
      <caption>Calls left, puts right · CW call wall · PW put wall · MP max pain</caption>
      <thead><tr><th>CE OI</th><th>ΔOI</th><th className="od-iv">IV</th><th>LTP</th><th>Strike</th><th>LTP</th><th className="od-iv">IV</th><th>ΔOI</th><th>PE OI</th></tr></thead>
      <tbody>{near.map(r => { const k = r.strike_text ?? String(r.strike), ks = Number(r.strike);
        const atm = r === rows[i0], tags = ([[Number(lv.call_wall), 'CW', 'call wall'], [Number(lv.put_wall), 'PW', 'put wall'], [Number(lv.max_pain), 'MP', 'max pain']] as const).filter(([v]) => v === ks);
        return <tr key={k} className={`${atm ? 'od-atm' : ''} ${ks < spot ? 'od-itm-ce' : 'od-itm-pe'}`}>{side(r.ce, 'CE', k)}
          <th scope="row" title={tags.map(t => t[2]).join(' · ') || (atm ? 'at the money' : '')}>{k}{tags.map(t => <span key={t[1]} className="od-tag" aria-label={t[2]}>{t[1]}</span>)}</th>{side(r.pe, 'PE', k)}</tr>; })}</tbody>
    </table></div>}
  </section>;
}

/** Step 9 window: the selector's rules replayed on the stored reads, and how the recorded selections turned out. */
export function SelectorBacktest({ opt, focus }: { opt: S; focus: string }) {
  const [days, setDays] = useState(5), [bt, setBt] = useState<Row | null>(null), [rep, setRep] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const run = () => { setBusy(true); setErr('');
    Promise.all([api('oc/selector/backtest', 'POST', { underlying: focus, settings: opt, days }), api('oc/selector/report', 'POST', { underlying: focus, settings: opt, days })])
      .then(([a, b]) => { setBt(a); setRep(b); }).catch(e => setErr(String(e.message ?? e))).finally(() => setBusy(false)); };
  const card = (x: Row, title: string) => { const m = x.summary; return <div className="intel-kpis" aria-label={title}>
    <div className="intel-kpi"><small>{title}</small><b>{m.trades}</b></div>
    <div className="intel-kpi"><small>Win rate</small><b>{m.win_rate == null ? '—' : `${m.win_rate}%`}</b></div>
    <div className="intel-kpi"><small>Average R</small><b className={Number(m.avg_r) >= 0 ? 'up' : 'down'}>{m.avg_r ?? '—'}</b></div>
    <div className="intel-kpi"><small>Total R · max DD</small><b>{m.total_r} · {m.max_drawdown_r}</b></div>
    <div className="intel-kpi"><small>P&L ₹ (lots as sized)</small><b>{fmt(m.pnl)}</b></div>
    <div className="intel-kpi"><small>Exits T/S/H/Time/Day</small><b>{['TARGET', 'STOP', 'HORIZON', 'TIME_EXIT', 'DAY_END'].map(k => m.by_exit[k]).join('/')}</b></div></div>; };
  return <details className="od-set" aria-label="Selector backtest"><summary>Backtest on stored reads and report card</summary>
    <p className="cfg-note">Replays these exact settings on {focus}'s stored reads (nearest expiry), one position at a time, no look-ahead: enter at the chosen entry on PLAN, exit at the stop, target, horizon, time exit or day end — whichever comes first, at the level crossed. Slippage and charges are not included; a sample, not a forecast.</p>
    <div className="od-row">Last <input aria-label="Backtest days" type="number" min={1} max={60} value={days} onChange={e => setDays(Number(e.target.value))} /> day(s)
      <button type="button" disabled={busy} onClick={run}>{busy ? 'Running…' : 'Run backtest'}</button></div>
    <Msg error={err} />
    {bt && <>
      <p className="cfg-note">{bt.reads} read(s){bt.capped ? ' (capped)' : ''} · decisions: PLAN {bt.decisions.PLAN} · HOLD {bt.decisions.HOLD} · WAIT {bt.decisions.WAIT}. {(bt.notes ?? []).join(' ')}</p>
      {card(bt, 'Backtest trades')}
      <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>Entry (IST)</th><th>Contract</th><th>Entry</th><th>Stop</th><th>Target</th><th>Exit</th><th>Why</th><th>R</th></tr></thead><tbody>
        {(bt.trades ?? []).slice(-30).reverse().map((t: Row) => <tr key={`${t.at}${t.contract}`}><td>{fmtTime(t.at, true, IST)}</td><td>{t.strike} {t.kind}</td><td>{t.entry}</td><td>{t.stop}</td><td>{t.target}</td>
          <td>{t.exit ?? '—'}</td><td>{String(t.why).replace('_', ' ').toLowerCase()}</td><td className={t.r > 0 ? 'od-pos' : t.r < 0 ? 'od-neg' : ''}>{t.r ?? '—'}</td></tr>)}
        {!bt.trades?.length && <tr><td colSpan={8} className="cfg-note">No PLAN on these reads with these settings.</td></tr>}</tbody></table></div>
    </>}
    {rep && <>{card(rep, `Recorded selections (${rep.recorded})`)}</>}
  </details>;
}


/* ---------- 0.98.0 read coverage, journal ---------- */
/** Does a scheduled read cover the expiry this desk trades? One click schedules (and reads) what is missing. */
export function FnoCoverage({ cov, rule, reload }: { cov: Row | null; rule: string; reload: () => void }) {
  const [busy, setBusy] = useState(false), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const gaps = Object.entries(cov ?? {}).filter(([, c]: [string, any]) => ['NO_WATCH', 'NO_READ', 'STALE', 'NO_EXPIRY', 'ILLIQUID'].includes(c.status));
  if (!gaps.length) return null;
  const fix = async () => { setBusy(true); setErr(''); let n = 0;
    try {
      for (const [u, c] of (gaps as [string, any][]).filter(([, c]) => c.status !== 'ILLIQUID')) {
        let wid = c.watch?.id;
        if (!wid && c.suggest_account_id && c.expiry) wid = (await api('oc/watches', 'POST', { underlying: u, expiry_rule: c.rule ?? rule, account_id: c.suggest_account_id, every_s: 30 })).id;
        if (wid) { await api(`oc/watches/${wid}/run`, 'POST', {}).catch(() => null); n++; }
      }
      setMsg(`${n} read(s) scheduled and run now.`); reload();
    } catch (e) { setErr(String((e as Error).message ?? e)); } finally { setBusy(false); } };
  return <div className="od-coverage" role="alert" aria-label="Read coverage">
    <b>The desk's expiry is not being read</b>
    <ul>{gaps.map(([u, c]: [string, any]) => <li key={u}><b>{u}</b> {c.expiry ? <>trades <b>{c.expiry}</b> ({(c.rule ?? rule).replace('_', ' ').toLowerCase()})</> : 'has no expiry for this rule'} —{' '}
      {c.status === 'NO_WATCH' ? <>no scheduled read covers it{c.suggest_account_id ? '' : ': choose a broker account under Input › Scheduled reads'}</>
        : c.status === 'NO_READ' ? <>scheduled ({c.watch?.rule.replace('_', ' ').toLowerCase()} via {c.watch?.account_code}), not read yet{c.watch?.last_error ? `: ${c.watch.last_error}` : ''}</>
        : c.status === 'STALE' ? <>last read {ageText(c.read_age_s)} ago in market hours{c.watch?.last_error ? `: ${c.watch.last_error}` : ''}</>
        : c.status === 'ILLIQUID' ? <>read, but nothing trades in it (no ATM IV, data quality {c.quality ?? '—'}): give {u} a nearer expiry in Settings › Universe &amp; expiry</> : c.reason}</li>)}</ul>
    {gaps.some(([, c]: [string, any]) => c.status !== 'ILLIQUID' && (c.suggest_account_id || c.watch)) && <button type="button" className="primary" disabled={busy} onClick={() => void fix()}>{busy ? 'Scheduling…' : 'Schedule and read now'}</button>}
    <Msg error={err} notice={msg} />
  </div>;
}

/** Every recorded plan and selection (with its outcome) and every basket, newest first. */
export function FnoJournal({ focus }: { focus: string }) {
  const [days, setDays] = useState(7), [only, setOnly] = useState(false);
  const [d, err] = useData<Row>(`oc/journal?days=${days}${only ? `&underlying=${focus}` : ''}`, 30_000, [days, only, focus]);
  const items: Row[] = d?.items ?? [];
  const what = (x: Row) => x.kind === 'BASKET' ? (x.orders ?? []).map((o: Row) => `${o.side} ${String(o.broker_symbol).split('|').pop()} ${o.filled_qty}/${o.quantity}`).join(' · ')
    : x.chosen ? `${x.chosen.side ?? 'BUY'} ${x.chosen.strike} ${x.chosen.kind} @ ${x.chosen.entry} · stop ${x.chosen.stop} · target ${x.chosen.target}`
    : (x.legs ?? []).map((l: Row) => `${l.side} ${l.strike} ${l.kind}`).join(' · ') || (x.structure ?? '').replace(/_/g, ' ').toLowerCase();
  return <section className="od-block" aria-label="Desk journal">
    <div className="od-row">Last <select aria-label="Journal days" value={days} onChange={e => setDays(Number(e.target.value))}>{[1, 7, 30, 90].map(n => <option key={n} value={n}>{n} day(s)</option>)}</select>
      <label><input type="checkbox" checked={only} onChange={e => setOnly(e.target.checked)} /> only {focus}</label></div>
    <Msg error={err} />
    <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>When (IST)</th><th>Kind</th><th>Underlying</th><th>What</th><th>Decision / state</th><th>Outcome</th><th>By</th></tr></thead><tbody>
      {items.map(x => <tr key={`${x.kind}${x.id}`}><td>{fmtTime(x.at, true, IST)}</td><td>{x.kind.toLowerCase()}{x.mode ? ` · ${x.mode.toLowerCase()}` : ''}</td><td>{x.underlying} {x.expiry}</td>
        <td><small>{what(x)}</small></td><td>{pill(x.decision, x.decision === 'PLAN' || x.decision === 'COMPLETE' ? 'ok' : x.decision === 'INCOMPLETE' || x.decision === 'FAILED' ? 'bad' : 'warn')}</td>
        <td>{x.outcome ? <span className={Number(x.outcome.r) > 0 ? 'od-pos' : Number(x.outcome.r) < 0 ? 'od-neg' : ''}>{String(x.outcome.why).replace('_', ' ').toLowerCase()} {x.outcome.r != null ? `${x.outcome.r} R` : ''}</span> : '—'}</td><td>{x.actor}</td></tr>)}
      {d && !items.length && <tr><td colSpan={7} className="cfg-note">Nothing recorded in this period: record a plan or a selection, or place a basket.</td></tr>}</tbody></table></div>
  </section>;
}
