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
import { api } from './Configuration';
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
};
const fmt = (v: any, d = 2) => { const x = v === null || v === undefined || v === '' ? NaN : Number(v); return isFinite(x) ? x.toLocaleString('en-IN', { maximumFractionDigits: d }) : '—'; };
const age = (t?: string) => t ? Math.max(0, Math.round((Date.now() - new Date(t).getTime()) / 1000)) : null;
const ageText = (s: number | null) => s === null ? '—' : s < 90 ? `${s}s` : s < 5400 ? `${Math.round(s / 60)}m` : `${Math.round(s / 3600)}h`;

/** The plan per underlying, recomputed when the settings change, on each update and when the desk engine moves. `engine` holds the
 *  desk engine's confirmed score per underlying (from the desk flow), used when direction comes from the engine or both. */
export function useFnoPlans(opt: S, deskId: string, tick: number, engine: Record<string, number | null>) {
  const [plans, setPlans] = useState<Record<string, Row>>({}), [errs, setErrs] = useState<Record<string, string>>({});
  const key = JSON.stringify(opt) + JSON.stringify(engine);
  useEffect(() => {
    let live = true;
    for (const u of opt.underlyings) {
      api('oc/plan', 'POST', { underlying: u, settings: opt, desk_id: deskId, engine_score: engine[u] ?? null })
        .then(d => { if (live) { setPlans(p => ({ ...p, [u]: d })); setErrs(e => ({ ...e, [u]: '' })); } })
        .catch(e => { if (live) setErrs(x => ({ ...x, [u]: String(e.message ?? e) })); });
    }
    return () => { live = false; };
  }, [key, tick]);   // eslint-disable-line react-hooks/exhaustive-deps
  return { plans, errs };
}

/** The F&O strip over the desk chart: each underlying (spot, future and basis, expiry, decision), the update rate, and the intraday chart. */
export function FnoBar({ opt, plans, errs, focus, setFocus, every, setEvery, tick }: { opt: S; plans: Record<string, Row>; errs: Record<string, string>;
  focus: string; setFocus: (u: string) => void; every: number; setEvery: (n: number) => void; tick: number }) {
  const today = istDate(), x0 = plans[focus], mk = x0?.market ?? {};
  const [clock, setClock] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setClock(Date.now()), 1000); return () => clearInterval(t); }, []);
  const open = x0?.market_open;
  return <section className="od" aria-label="F&O underlyings">
    <div className="od-ribbon" role="group" aria-label="F&O market ribbon">
      <span className="od-clock" title="Exchange time (NSE / BSE)"><b>{fmtTime(clock, false, IST)}</b> IST</span>
      {pill(open == null ? 'session ?' : open ? 'market open' : 'market closed', open ? 'ok' : '')}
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
  const xs: Row[] = data?.items ?? [];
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
  const add = (u: string) => api('oc/watches', 'POST', { underlying: u, expiry_rule: opt.expiry_rule, account_id: acct, every_s: ev, desk_id: deskId })
    .then(() => { setErr(''); reloadW(); }).catch(e => setErr(String(e.message ?? e)));
  const flip = (w: Row) => api(`oc/watches/${w.id}`, 'PUT', { expiry_rule: w.expiry_rule, every_s: w.every_s, enabled: !w.enabled, version: w.version }).then(reloadW).catch(e => setErr(String(e.message ?? e)));
  const run = (w: Row) => api(`oc/watches/${w.id}/run`, 'POST').then(reloadW).catch(e => setErr(String(e.message ?? e)));
  return <section className="od-block od-first" aria-label="F&O input"><h5 className="dd-sec"><span className="dd-n">F&O</span> Underlyings, expiry and option-chain reads</h5>
    <h4>Underlyings</h4>
    <div className="od-chips">{UNDERLYINGS.map(u => <label key={u} className={`pp-chip ${opt.underlyings.includes(u) ? 'ok' : ''}`}><input type="checkbox" checked={opt.underlyings.includes(u)} onChange={() => toggleUl(u)} /> {u}</label>)}</div>
    <label className="od-row">Expiry <select aria-label="Expiry rule" value={opt.expiry_rule} onChange={e => set({ expiry_rule: e.target.value })}>{RULES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
    <p className="cfg-note">Expiries follow the exchange calendar: NIFTY weekly on Tuesday, SENSEX weekly on Thursday, other indices monthly (NSE last Tuesday, BSE last Thursday); a holiday moves an expiry to the previous trading day. The broker's listed contracts win; a difference is shown below.</p>
    {opt.underlyings.map((u: string) => <Calendar key={u} underlying={u} rule={opt.expiry_rule} />)}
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
    <Providers />
  </section>;
}

function Calendar({ underlying, rule }: { underlying: string; rule: string }) {
  const [c] = useData<Row>(`oc/calendar?underlying=${encodeURIComponent(underlying)}`, 300_000, [underlying]);
  if (!c) return null;
  const r = c.rules?.[rule] ?? c.rules?.NEAREST;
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
export function FnoReadout({ opt, plans, errs, focus, setFocus, engine, open }: { opt: S; plans: Record<string, Row>; errs: Record<string, string>; focus: string;
  setFocus: (u: string) => void; engine: Record<string, number | null>; open: (k: 'oc' | 'opt') => void }) {
  const p = plans[focus];
  return <section className="od-block" aria-label="F&O readout"><h5 className="dd-sec"><span className="dd-n">F&O</span> Steps 7–8 now · {focus}</h5>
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
      <div className="od-row"><button type="button" className="primary" onClick={() => void record()}>Record plan</button><button type="button" onClick={toBuilder}>Open in strategy builder</button></div>
    </> : <p className="cfg-note">{plan ? `No legs: ${plan.decision}. ${(plan.held ?? []).join(' · ')}` : 'No plan yet.'}</p>}
    <p className="cfg-note">F&O plans are evidence, not orders. Sending an options basket (instruments from the contract master, buy legs first, freeze-quantity and margin checks, leg-failure rule) through risk and the order engine is the next release; the desk's own orders above are unchanged.</p>
    <details className="od-set"><summary>Recorded plans ({(hist?.items ?? []).length})</summary>
      <table className="cfg-table compact"><thead><tr><th>When</th><th>Underlying</th><th>Decision</th><th>Structure</th><th>Max loss</th></tr></thead><tbody>
        {(hist?.items ?? []).map((h: Row) => <tr key={h.id}><td><small>{fmtTime(h.created_at, true, IST)}</small></td><td>{h.underlying} {h.expiry}</td><td>{h.decision}</td>
          <td>{(h.structure ?? '').replace(/_/g, ' ').toLowerCase()}</td><td>{fmt(h.plan?.max_loss)}</td></tr>)}
        {hist && !hist.items?.length && <tr><td colSpan={5} className="cfg-note">None yet.</td></tr>}
      </tbody></table></details>
  </section>;
}
