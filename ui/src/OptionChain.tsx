/* Option chain and option chain intelligence (release 0.88.0).
 *
 * Why it exists: for Indian F&O the option chain is the market's own map of where size sits. A table of numbers is what
 * every broker shows; COREI also has to say what the chain implies (walls, gamma regime, max pain, pin risk, the expected
 * move), how sure it is (data quality, COREI vs broker IV) and how often it has been right on this underlying.
 * Purpose: one screen (Option chain) with sections: the chain, its intelligence, charts and history, participant OI,
 * rules and contracts, how every number is calculated; 0.89.0: strategy builder (payoff, risk profile, probability),
 * term structure across expiries, India VIX, per-indicator report cards.
 * Responsibilities: choose the underlying, expiry and broker account; read the chain on a timer (each read is stored
 * server-side, append-only); show it with chosen columns; preview an order from a strike (whole lots, freeze quantity,
 * expiry-day cut-off) before the normal ticket; upload the NSE participant OI file; add dated rules; sync contracts.
 * Must never: place an order (the preview only checks), invent a number the server did not send, or use the chain's
 * float analytics as money (prices are shown as the broker sent them).
 * Dependencies: React, Configuration.api, StageShell (useData, Msg, pill, Section), the /api/oc router.
 * Consumers: App (view "Option chain").
 * Architectural position: UI view over fno.* (backend) — read-mostly; writes are rules, participants and contract sync.
 */
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api } from './Configuration';
import StageShell, { Msg, pill, useData, type Row, type Section } from './StageShell';
import { useAudience } from './audience';
import { goto } from './nav';

type Sel = { underlying: string; expiry: string; account: string; width: number; every: number; cols: string[]; rule?: string };
const KEY = 'corei.oc.sel';
const COLS: [string, string][] = [['oi', 'OI'], ['chg', 'Chg OI'], ['vol', 'Volume'], ['iv', 'IV'], ['delta', 'Delta'], ['gamma', 'Gamma'], ['theta', 'Theta'], ['vega', 'Vega'], ['bidask', 'Bid / Ask'], ['ltp', 'LTP']];
const DEFAULT: Sel = { underlying: 'NIFTY', expiry: '', account: '', width: 12, every: 30, cols: ['oi', 'chg', 'vol', 'iv', 'delta', 'ltp'] };
function load(): Sel { try { return { ...DEFAULT, ...JSON.parse(localStorage.getItem(KEY) ?? '{}') }; } catch { return DEFAULT; } }

export type Leg = { kind: 'CE' | 'PE' | 'FUT'; side: 'BUY' | 'SELL'; strike?: string; lots: number; price?: string };
type Ctx = { sel: Sel; set: (p: Partial<Sel>) => void; chain: Row | null; error: string; busy: boolean; at: number; read: (broker?: boolean) => void; legs: Leg[]; setLegs: (l: Leg[]) => void };
const C = createContext<Ctx | null>(null);
const useOC = () => useContext(C)!;

const n = (v: any) => (v === null || v === undefined || v === '' ? null : Number(v));
const fmt = (v: any, d = 2) => { const x = n(v); return x === null || !isFinite(x) ? '—' : x.toLocaleString('en-IN', { maximumFractionDigits: d }); };
const kpi = (label: string, value: ReactNode, hint?: string, cls = '') => <div className={`intel-kpi ${cls}`} title={hint}><small>{label}</small><b>{value}</b></div>;
const sign = (v: any) => (n(v) ?? 0) > 0 ? 'up' : (n(v) ?? 0) < 0 ? 'down' : '';

function Provider({ children }: { children: ReactNode }) {
  const [sel, setSel] = useState<Sel>(load);
  const [chain, setChain] = useState<Row | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false), [at, setAt] = useState(0);
  const [legs, setLegsRaw] = useState<Leg[]>(() => { try { return JSON.parse(localStorage.getItem('corei.oc.legs') ?? '[]'); } catch { return []; } });
  const setLegs = (l: Leg[]) => { setLegsRaw(l); try { localStorage.setItem('corei.oc.legs', JSON.stringify(l)); } catch { /* private window */ } };
  const set = (p: Partial<Sel>) => setSel(s => { const x = { ...s, ...p }; try { localStorage.setItem(KEY, JSON.stringify(x)); } catch { /* private window */ } return x; });
  // 0.91.0: the timer shows the newest STORED read (scheduled reads on the server keep it fresh); the broker is asked only on
  // "Read now", or once when nothing is stored yet — ten open screens no longer mean ten broker reads every 30 s.
  const read = (broker = false) => {
    if (!sel.underlying || !sel.expiry) return;
    setBusy(true);
    const q = new URLSearchParams({ underlying: sel.underlying, expiry: sel.expiry, max_age: broker ? '5' : '3600' });
    if (broker && sel.account === 'AUTO') q.set('auto', 'true');   // 1.42.0: your sources in order, with fallback
    else if (broker && sel.account) q.set('account_id', sel.account);
    api(`oc/chain?${q}`).then(d => { setChain(d); setError(''); setAt(Date.now()); })
      .catch(e => { if (!broker && sel.account && /has been read yet|No .* chain/i.test(String(e.message ?? e))) read(true); else setError(String(e.message ?? e)); })
      .finally(() => setBusy(false));
  };
  useEffect(() => { setChain(null); read(); if (!sel.every) return; const t = setInterval(() => read(), sel.every * 1000); return () => clearInterval(t); },
    [sel.underlying, sel.expiry, sel.account, sel.every]);   // eslint-disable-line react-hooks/exhaustive-deps
  return <C.Provider value={{ sel, set, chain, error, busy, at, read, legs, setLegs }}>{children}</C.Provider>;
}

/* ---------- 1.28.0: the expiry picker, as in the workspace option chain ----------
 * Weekly and monthly expiries in their own groups with the days left, plus rolling rules (nearest, current / next week,
 * current / next month, at least 7 days) that move to the next expiry by themselves, and previous / next buttons. */
const RULES: [string, string][] = [['NEAREST', 'Nearest'], ['CURRENT_WEEK', 'Current week'], ['NEXT_WEEK', 'Next week'], ['CURRENT_MONTH', 'Current month'],
  ['NEXT_MONTH', 'Next month'], ['MIN_DAYS:7', 'At least 7 days']];
const istToday = () => new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);
const daysTo = (e: string) => Math.round((Date.parse(e) - Date.parse(istToday())) / 86_400_000);
const isWeekly = (x: Row) => String(x.kind ?? (x.weekly === false ? 'MONTHLY' : 'WEEKLY')).toUpperCase() === 'WEEKLY';
export function resolveRule(rule: string, items: Row[]): string {
  const live = items.filter(x => daysTo(String(x.expiry)) >= 0), wk = live.filter(isWeekly), mo = live.filter(x => !isWeekly(x));
  const pick = rule === 'NEAREST' ? live[0] : rule === 'CURRENT_WEEK' ? (wk[0] ?? live[0]) : rule === 'NEXT_WEEK' ? (wk[1] ?? live[1])
    : rule === 'CURRENT_MONTH' ? (mo[0] ?? live[0]) : rule === 'NEXT_MONTH' ? (mo[1] ?? mo[0]) : rule.startsWith('MIN_DAYS:') ? live.find(x => daysTo(String(x.expiry)) >= Number(rule.slice(9))) : undefined;
  return pick ? String(pick.expiry) : '';
}
function ExpiryChooser({ compact = false }: { compact?: boolean }) {
  const { sel, set } = useOC();
  const [exps] = useData<Row>(sel.underlying ? `oc/expiries?underlying=${encodeURIComponent(sel.underlying)}` : null, 300_000, [sel.underlying]);
  const items: Row[] = exps?.items ?? [];
  useEffect(() => {   // a rolling rule follows the list (the next expiry after one passes)
    if (!sel.rule || !items.length) return; const e = resolveRule(sel.rule, items); if (e && e !== sel.expiry) set({ expiry: e });
  }, [exps, sel.rule]);   // eslint-disable-line react-hooks/exhaustive-deps
  const nice = (e: string) => new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${e}T00:00:00Z`));
  const opt = (x: Row) => { const e = String(x.expiry), d = daysTo(e);
    return <option key={e} value={`DATE:${e}`}>{nice(e)} · {d === 0 ? 'today' : d < 0 ? 'expired' : `${d} day${d === 1 ? '' : 's'}`}{x.source === 'calendar' ? ' · calendar' : ''}</option>; };
  const wk = items.filter(isWeekly), mo = items.filter(x => !isWeekly(x));
  const value = sel.rule ? sel.rule : sel.expiry ? `DATE:${sel.expiry}` : '';
  const listed = items.some(x => String(x.expiry) === sel.expiry);
  const i = items.findIndex(x => String(x.expiry) === sel.expiry);
  const step = (k: number) => { const x = items[i + k]; if (x) set({ expiry: String(x.expiry), rule: '' }); };
  const choose = (v: string) => v.startsWith('DATE:') ? set({ expiry: v.slice(5), rule: '' }) : set({ rule: v, expiry: resolveRule(v, items) || sel.expiry });
  return <span className={`oc-expiry ${compact ? 'compact' : ''}`}>
    <button type="button" aria-label="Previous expiry" title="Previous expiry" disabled={i <= 0} onClick={() => step(-1)}>‹</button>
    {items.length ? <select aria-label="Expiry" value={value} onChange={e => choose(e.target.value)}>
      {sel.expiry && !listed && !sel.rule && <option value={`DATE:${sel.expiry}`}>{sel.expiry} · not listed</option>}
      <optgroup label={`Weekly expiries${wk.length ? '' : ' — none for this index'}`}>{wk.map(opt)}</optgroup>
      <optgroup label="Monthly expiries">{mo.map(opt)}</optgroup>
      <optgroup label="Rolling rules (move to the next expiry by themselves)">{RULES.map(([v, l]) => <option key={v} value={v}>{l}{sel.rule === v && sel.expiry ? ` → ${sel.expiry}` : ''}</option>)}</optgroup>
    </select> : <input aria-label="Expiry" type="date" value={sel.expiry} onChange={e => set({ expiry: e.target.value, rule: '' })} />}
    <button type="button" aria-label="Next expiry" title="Next expiry" disabled={i < 0 || i >= items.length - 1} onClick={() => step(1)}>›</button>
    {sel.expiry && <small className="oc-age">{daysTo(sel.expiry) >= 0 ? `${daysTo(sel.expiry)} d to expiry` : 'expired'}{sel.rule ? ' · rolling' : ''}</small>}
  </span>;
}

/* ---------- 1.42.0: what the chain on screen is — its date and time, source account, provider and freshness ---------- */
const FRESH: Record<string, string> = { LIVE: 'ok', CLOSED: 'off', STALE: 'live', NONE: 'off' };
function Freshness({ chain, age, paused }: { chain: Row | null; age: number | null; paused: boolean }) {
  if (!chain) return <span className="oc-age">—</span>;
  const f: Row = chain.freshness ?? {};
  const when = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: 'Asia/Kolkata' }).format(new Date(chain.taken_at));
  return <span className="oc-age" title={f.note ?? ''}>
    {f.state && <span role="status">{pill(f.state === 'CLOSED' ? 'MARKET_CLOSED' : f.state, FRESH[f.state] ?? '')}</span>}
    {' '}{chain.cached ? 'stored read' : 'new read'} · {when} IST · {chain.source ?? '—'}{chain.account_code ? ` · ${chain.account_code}` : ''}
    {chain.auto && <> · auto{chain.auto.used ? ` used ${chain.auto.used}` : ': no source could read'}{(chain.auto.tried ?? []).length ? ` (tried ${chain.auto.tried.map((t: Row) => t.account).join(', ')})` : ''}</>}
    {age !== null && <> · checked {age}s ago</>}{paused ? ' · paused' : ''}
    {f.state === 'STALE' && f.note && <b className="cfg-error-text"> · {f.note}</b>}
  </span>;
}

/* ---------- the selection bar every section shares ---------- */
function Picker() {
  const { sel, set, chain, busy, at, read } = useOC();
  const [uls, ulErr, reloadUls] = useData<Row>('oc/underlyings', 0), [exps, exErr, reloadExps] = useData<Row>(sel.underlying ? `oc/expiries?underlying=${encodeURIComponent(sel.underlying)}` : null, 0, [sel.underlying]);
  const [srcs] = useData<Row>('oc/sources', 60_000);   // 1.42.0: only accounts of yours that can read a chain
  const [watches] = useData<Row>('oc/watches', 60_000);
  const [tick, setTick] = useState(0), [sync, setSync] = useState('');
  const syncAcct = sel.account === 'AUTO' ? (srcs?.items ?? []).find((x: Row) => x.ready)?.account_id : sel.account;
  const doSync = () => { setSync('Syncing…'); api('oc/contracts/sync', 'POST', { account_id: syncAcct, underlying: sel.underlying })
    .then(d => { setSync(`${d.contracts} contracts, ${d.expiries} expiries synced.`); reloadUls(); reloadExps(); }).catch(e => setSync(String(e.message ?? e))); };
  useEffect(() => { const t = setInterval(() => setTick(x => x + 1), 1000); return () => clearInterval(t); }, []);
  const list: Row[] = uls?.items ?? [], ex: Row[] = exps?.items ?? [];
  useEffect(() => { if (ex.length && !sel.rule && !ex.some(e => e.expiry === sel.expiry)) set({ expiry: ex.find(e => daysTo(String(e.expiry)) >= 0)?.expiry ?? ex[0].expiry }); }, [exps]);   // eslint-disable-line react-hooks/exhaustive-deps
  const age = at ? Math.round((Date.now() - at) / 1000) : null;
  void tick;
  return <div className="intel-bar oc-pick">
    <label>Underlying <select aria-label="Underlying" value={sel.underlying} onChange={e => set({ underlying: e.target.value, expiry: '' })}>
      {[...new Set([sel.underlying, ...list.map(u => u.underlying)])].filter(Boolean).map(u => <option key={u}>{u}</option>)}</select></label>
    <label>Expiry <ExpiryChooser /></label>
    <label>Source <select aria-label="Option-chain source" value={sel.account} onChange={e => set({ account: e.target.value })}
      title="Where the chain comes from. Auto tries your sources in the order set in Access › Settings › Trading & screens, and falls back to the next when one cannot read (for example, its daily login expired).">
      <option value="">your stored reads only</option>
      {(srcs?.items ?? []).length > 0 && <option value="AUTO">Auto — your sources in order</option>}
      {(srcs?.items ?? []).map((a: Row) => <option key={a.account_id} value={a.account_id} disabled={!a.can_read}>{a.account_code} · {a.provider}{a.can_read ? (a.login_ok ? '' : ' · login needed') : ' · planned'}</option>)}
      {(srcs?.providers ?? []).filter((p: Row) => p.status !== 'BUILT').length > 0 && <optgroup label="Planned providers (not readable yet)">
        {(srcs?.providers ?? []).filter((p: Row) => p.status !== 'BUILT').map((p: Row) => <option key={p.code} disabled>{p.label ?? p.code}</option>)}</optgroup>}
    </select></label>
    <label>Strikes ± <input aria-label="Strikes each side" type="number" min={2} max={60} value={sel.width} onChange={e => set({ width: Math.max(2, Math.min(60, Number(e.target.value) || 12)) })} /></label>
    <label>Update <select aria-label="Update every" value={sel.every} onChange={e => set({ every: Number(e.target.value) })}>
      {[[0, 'paused'], [15, '15 s'], [30, '30 s'], [60, '1 min'], [180, '3 min']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
    <button onClick={() => read(true)} disabled={busy || !sel.expiry} title="Ask the broker now (with the account chosen in Read with)">{busy ? 'Reading…' : 'Read now'}</button>
    <Freshness chain={chain} age={age} paused={!sel.every} />
    {srcs && !(srcs.items ?? []).length && <span className="oc-setup" role="note">None of your broker accounts can read an option chain yet. Add an Indian broker API account (Upstox today) in Setup › Accounts; chains are never shared between organisations.</span>}
    {(() => { const bad = (watches?.items ?? []).filter((w: Row) => w.enabled && w.last_error); return bad.length > 0 &&
      <span className="cfg-error-text" role="alert">{bad.length} scheduled read{bad.length === 1 ? '' : 's'} failing{bad[0].last_ok_at ? ` since the last good read ${new Date(bad[0].last_ok_at).toLocaleString()}` : ''}: {String(bad[0].last_error).slice(0, 160)}</span>; })()}
    {exps && !ex.length && <span className="oc-setup" role="note">No {sel.underlying} contracts synced yet — {syncAcct
      ? <button onClick={doSync}>Sync contracts now</button>
      : 'choose one of your broker accounts in Source, then sync'} (gives expiries, lot and freeze quantity).</span>}
    {sync && <span className="oc-age" role="status">{sync}</span>}
    {(ulErr || exErr) && <span className="cfg-error-text" role="alert">{ulErr || exErr}</span>}
  </div>;
}

/* ---------- the chain ---------- */
function ChainTable() {
  const { sel, set, chain, error } = useOC();
  const [pick, setPick] = useState<{ strike: number; type: 'CE' | 'PE' } | null>(null);
  const intel: Row = chain?.intel ?? {}, m: Row = intel.metrics ?? {}, lv: Row = intel.levels ?? {};
  const rows: Row[] = chain?.rows ?? [];
  const atm = m.atm ?? (rows.length ? rows.reduce((a, b) => Math.abs(b.strike - (chain?.spot ?? 0)) < Math.abs(a.strike - (chain?.spot ?? 0)) ? b : a).strike : null);
  const ai = rows.findIndex(r => r.strike === atm);
  const shown = ai < 0 ? rows : rows.slice(Math.max(0, ai - sel.width), ai + sel.width + 1);
  const maxOi = Math.max(1, ...shown.flatMap(r => [n(r.ce?.oi) ?? 0, n(r.pe?.oi) ?? 0]));
  const tags = useMemo(() => new Map<string, string>((intel.buildups ?? []).map((b: Row) => [`${b.strike}${b.side}`, b.tag])), [intel.buildups]);
  const on = (c: string) => sel.cols.includes(c);
  const head = (side: 'CE' | 'PE') => { const cs = COLS.filter(([k]) => on(k)); return (side === 'CE' ? cs : [...cs].reverse()).map(([k, l]) => <th key={side + k}>{l}</th>); };
  const cell = (r: Row, k: string, side: 'ce' | 'pe', itm: boolean) => <td key={side + k} className={`${itm ? 'oc-itm' : ''} ${cls(r, k, side)}`}>{body(r, k, side)}</td>;
  const cls = (r: Row, k: string, side: 'ce' | 'pe') => { const s: Row | null = r[side]; if (!s) return ''; if (k === 'oi') return 'oc-oi'; if (k === 'iv' && s.diverge) return 'oc-div'; if (k === 'chg') return sign(n(s.oi) !== null && n(s.prev_oi) !== null ? n(s.oi)! - n(s.prev_oi)! : 0); return ''; };
  const body = (r: Row, k: string, side: 'ce' | 'pe'): ReactNode => {
    const s: Row | null = r[side];
    if (!s) return '—';
    const corei: Row = s.corei ?? {}, broker: Row = s.broker ?? {};
    switch (k) {
      case 'oi': { const oi = n(s.oi) ?? 0; const tag = tags.get(`${r.strike}${side.toUpperCase()}`);
        return <><span className={`oc-bar ${side}`} style={{ width: `${(100 * oi) / maxOi}%` }} />{fmt(oi, 0)}{tag && <i className={`oc-tag ${tag.toLowerCase()}`} title={tag.replace(/_/g, ' ').toLowerCase()}>{tag.split('_').map(w => w[0]).join('')}</i>}</>; }
      case 'chg': { const d = n(s.oi) !== null && n(s.prev_oi) !== null ? (n(s.oi)! - n(s.prev_oi)!) : null; return d === null ? '—' : fmt(d, 0); }
      case 'vol': return fmt(s.volume, 0);
      case 'iv': return <span title={`COREI ${fmt(corei.iv)} · broker ${fmt(broker.iv)}${s.diverge ? ' — they differ by more than 2 vol points' : ''}`}>{fmt(corei.iv ?? broker.iv)}{s.diverge && ' ⚠'}</span>;
      case 'delta': case 'gamma': case 'theta': case 'vega': return fmt(corei[k] ?? broker[k], k === 'gamma' ? 5 : 3);
      case 'bidask': return <small>{s.bid ?? '—'} / {s.ask ?? '—'}</small>;
      case 'ltp': return <button className="oc-ltp" title={`Check an order for ${r.strike} ${side.toUpperCase()}`} onClick={() => setPick({ strike: r.strike, type: side.toUpperCase() as 'CE' | 'PE' })}>{s.ltp ?? '—'}</button>;
    }
    return null;
  };
  const cs = COLS.filter(([k]) => on(k));
  return <section className="intel">
    <Msg error={error} />
    <div className="intel-bar oc-pick oc-panel-expiry" aria-label="Chain expiry"><b>{sel.underlying}</b><label>Expiry <ExpiryChooser compact /></label></div>
    <details className="oc-cols"><summary>Columns</summary>{COLS.map(([k, l]) => <label key={k}><input type="checkbox" checked={on(k)}
      onChange={e => set({ cols: e.target.checked ? [...sel.cols, k] : sel.cols.filter(x => x !== k) })} /> {l}</label>)}</details>
    {chain && <Summary />}
    {chain && <div className="cfg-scroll oc-scroll"><table className="cfg-table compact oc-table">
      <thead><tr><th colSpan={cs.length} className="oc-side ce">Calls</th><th className="oc-k">Strike</th><th colSpan={cs.length} className="oc-side pe">Puts</th></tr>
        <tr>{head('CE')}<th className="oc-k">Strike</th>{head('PE')}</tr></thead>
      <tbody>{shown.map(r => {
        const itmC = r.strike < (m.spot ?? chain.spot), lvl = Object.entries(lv).filter(([, v]) => v === r.strike).map(([k]) => k.replace(/_/g, ' '));
        return <tr key={r.strike} className={r.strike === atm ? 'oc-atm' : ''}>
          {cs.map(([k]) => cell(r, k, 'ce', itmC))}
          <td className="oc-k"><b>{r.strike_text ?? r.strike}</b>{lvl.length > 0 && <small className="oc-lvl">{lvl.join(' · ')}</small>}</td>
          {[...cs].reverse().map(([k]) => cell(r, k, 'pe', !itmC && r.strike !== atm))}
        </tr>; })}</tbody></table></div>}
    {!chain && !error && <p className="cfg-note">Choose an underlying and expiry. With a broker account chosen, the chain is read from the broker and stored; without one, the newest stored read is shown.</p>}
    {pick && chain && <OrderCheck strike={pick.strike} type={pick.type} close={() => setPick(null)} />}
  </section>;
}

function Summary() {
  const { chain } = useOC();
  const intel: Row = chain?.intel ?? {}, m: Row = intel.metrics ?? {}, q: Row = intel.quality ?? {};
  return <div className="intel-kpis">
    {kpi('Spot / forward', <>{fmt(m.spot ?? chain?.spot)} <small>/ {fmt(m.forward)}</small></>, 'Forward from put-call parity near the money: the level the options are priced around.')}
    {kpi('OC score', <span className={sign(intel.score)}>{fmt(intel.score, 1)}</span>, `−100 bearish … +100 bullish · agreement ${intel.agreement ?? '—'}% · confidence ${intel.confidence ?? '—'}`)}
    {kpi('Regime', <small>{intel.regime ?? '—'}</small>)}
    {kpi('PCR (OI)', fmt(m.pcr_oi, 3), `near the money ${fmt(m.pcr_near, 3)} · by volume ${fmt(m.pcr_vol, 3)}`)}
    {kpi('ATM IV', fmt(m.atm_iv), `IV rank ${fmt(m.iv_rank, 0)} · percentile ${fmt(m.iv_percentile, 0)} (${m.iv_days ?? 0} days stored) · realised ${fmt(m.realised_vol)} · VRP ${fmt(m.vrp)}`)}
    {kpi('Expected move', <>±{fmt(m.straddle)}</>, `ATM straddle (break-even move) · 1 SD ${fmt(m.move_1sd)} · ${fmt(m.days_to_expiry, 0)} days (${fmt(m.hours_to_expiry, 1)} h) to expiry`)}
    {kpi('Walls', <>{fmt(m.put_wall, 0)} – {fmt(m.call_wall, 0)}</>, 'Put wall (largest put OI) – call wall (largest call OI)')}
    {kpi('Max pain', fmt(m.max_pain, 0))}
    {m.vix != null && kpi('India VIX', fmt(m.vix), 'India VIX at this read (30-day expected volatility of NIFTY)')}
    {kpi('Gamma flip', fmt(m.gamma_flip, 0), `${m.gamma_regime ?? ''} · ${intel.gamma?.note ?? ''}`)}
    {kpi('Lot / freeze', <>{fmt(m.lot_size, 0)} / {fmt(m.freeze_qty, 0)}</>, chain?.spec?.lot_from ? `lot: ${chain.spec.lot_from}${chain.spec.freeze_from ? ` · freeze: ${chain.spec.freeze_from}` : ' · freeze: unknown (sync contracts or add a rule)'}` : '')}
    {kpi('Data quality', <span className={(q.score ?? 0) >= 80 ? 'up' : 'down'}>{fmt(q.score, 0)}%</span>, (q.notes ?? []).join(' · '))}
  </div>;
}

function OrderCheck({ strike, type, close }: { strike: number; type: 'CE' | 'PE'; close: () => void }) {
  const { sel, legs, setLegs } = useOC();
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY'), [lots, setLots] = useState(1), [out, setOut] = useState<Row | null>(null), [err, setErr] = useState('');
  useEffect(() => {
    api('oc/order-check', 'POST', { underlying: sel.underlying, expiry: sel.expiry, option_type: type, strike: String(strike), side, lots })
      .then(d => { setOut(d); setErr(''); }).catch(e => setErr(String(e.message ?? e)));
  }, [strike, type, side, lots, sel.underlying, sel.expiry]);
  return <div className="oc-check" role="dialog" aria-label="Order check">
    <header><b>{sel.underlying} {sel.expiry} {strike} {type}</b><button aria-label="Close" onClick={close}>×</button></header>
    <div className="intel-bar"><select aria-label="Side" value={side} onChange={e => setSide(e.target.value as 'BUY' | 'SELL')}><option>BUY</option><option>SELL</option></select>
      <label>Lots <input aria-label="Lots" type="number" min={1} value={lots} onChange={e => setLots(Math.max(1, Number(e.target.value) || 1))} /></label></div>
    <Msg error={err} />
    {out && <>
      <p>Quantity <b>{out.quantity ?? '—'}</b> ({out.lots} × lot {out.lot_size ?? 'unknown'}{out.lot_from ? `, ${out.lot_from}` : ''}){out.orders_needed > 1 && <> · above the freeze quantity {out.freeze_qty}: needs <b>{out.orders_needed} orders</b></>}</p>
      {(out.reasons ?? []).map((r: string) => <p key={r} className="cfg-error-text">{r}</p>)}
      {(out.notes ?? []).map((r: string) => <p key={r} className="cfg-note">{r}</p>)}
      {!(out.reasons ?? []).length && <p className="cfg-note">These checks pass. The order is sent only from the order ticket, where risk checks it again (whole lots, freeze quantity, expiry cut-off, limits).</p>}
      <div className="intel-bar"><button onClick={() => { setLegs([...legs, { kind: type, side, strike: String(strike), lots }]); goto('Option chain', 'builder'); close(); }}>Add to strategy builder</button>
        <button onClick={() => goto('Execution')}>Open the order ticket (Execution)</button></div>
    </>}
  </div>;
}

/* ---------- intelligence ---------- */
function Intel() {
  const { chain, error } = useOC();
  const intel: Row = chain?.intel ?? {}, lv: Row = intel.levels ?? {}, rc: Row = intel.report ?? {}, g: Row = intel.gamma ?? {};
  return <section className="intel">
    <Msg error={error} />
    {!chain ? <p className="cfg-note">No chain read yet for this choice.</p> : <>
      <Summary />
      <h4>Why the score is {fmt(intel.score, 1)}</h4>
      <table className="cfg-table compact"><thead><tr><th>Component</th><th>Value (−100…+100)</th><th /></tr></thead><tbody>
        {(intel.components ?? []).map((c: Row) => <tr key={c.key}><td>{c.label}</td><td className={sign(c.value)}>{fmt(c.value, 1)}</td>
          <td style={{ width: '40%' }}><span className="oc-comp"><span className={sign(c.value)} style={{ width: `${Math.abs(c.value) / 2}%`, [c.value >= 0 ? 'left' : 'right']: '50%' } as any} /></span></td></tr>)}
      </tbody></table>
      <p className="cfg-note">Score = mean of the components · agreement {intel.agreement ?? '—'}% of components on the score's side · confidence = data quality × agreement = {intel.confidence ?? '—'}.</p>
      <h4>Levels (also drawn on charts)</h4>
      <div className="intel-kpis">{Object.entries(lv).map(([k, v]) => kpi(k.replace(/_/g, ' '), fmt(v, 0)))}</div>
      <h4>Gamma map</h4>
      <p className="cfg-note">{pill(g.convention ?? 'NAIVE', g.convention === 'PARTICIPANTS' ? 'ok' : 'warn')} {g.note} Total {fmt(g.total, 0)} · {g.regime ?? '—'}.</p>
      <h4>Report card — how this underlying's intelligence has done</h4>
      <div className="intel-kpis">
        {kpi('Stayed between the walls', rc.walls_held?.n ? `${fmt(rc.walls_held.rate, 0)}% of ${rc.walls_held.n}` : 'not enough history', `Spot ${rc.horizon_hours ?? 24} h later stayed between the put and call walls`)}
        {kpi('Score called the move', rc.score_direction?.n ? `${fmt(rc.score_direction.rate, 0)}% of ${rc.score_direction.n}` : 'not enough history', 'Sign of the score vs the spot move over the horizon')}
        {([['pcr_direction', 'PCR called the move', 'PCR near the money > 1.2 read as up, < 0.8 as down'], ['max_pain_pull', 'Spot moved toward max pain', ''],
          ['move_within_straddle', 'Move stayed inside the straddle', 'Is the ATM straddle (the market’s expected move) well priced?'], ['gamma_regime', 'Gamma regime held', 'Dampening: move under 1 SD; amplifying: over']] as const)
          .map(([k, l, h]) => kpi(l, rc[k]?.n ? `${fmt(rc[k].rate, 0)}% of ${rc[k].n}` : 'not enough history', h))}
        {kpi('Expiry vs max pain', rc.max_pain_miss_pct?.n ? `${fmt(rc.max_pain_miss_pct.mean)}% off (${rc.max_pain_miss_pct.n})` : 'not enough history', 'Mean distance of the spot a day later from the max pain read the day before expiry')}
      </div>
      <h4>Build-ups since the previous read</h4>
      <table className="cfg-table compact"><thead><tr><th>Strike</th><th>Side</th><th>Build-up</th><th>OI change</th></tr></thead><tbody>
        {(intel.buildups ?? []).map((b: Row) => <tr key={`${b.strike}${b.side}`}><td>{b.strike}</td><td>{b.side}</td><td>{pill(b.tag, b.tag.endsWith('BUILDUP') ? 'warn' : '')}</td><td>{fmt(b.oi_change, 0)}</td></tr>)}
        {!(intel.buildups ?? []).length && <tr><td colSpan={4} className="cfg-note">None (needs two reads of this expiry; OI and price must both move).</td></tr>}
      </tbody></table>
      <h4>Unusual volume</h4>
      <table className="cfg-table compact"><thead><tr><th>Strike</th><th>Side</th><th>Volume</th><th>OI</th></tr></thead><tbody>
        {(intel.unusual ?? []).map((u: Row) => <tr key={`${u.strike}${u.side}`}><td>{u.strike}</td><td>{u.side}</td><td>{fmt(u.volume, 0)}</td><td>{fmt(u.oi, 0)}</td></tr>)}
        {!(intel.unusual ?? []).length && <tr><td colSpan={4} className="cfg-note">None.</td></tr>}
      </tbody></table>
      <h4>Quality</h4>
      <ul className="cfg-note">{(intel.quality?.notes ?? ['No issues.']).map((x: string) => <li key={x}>{x}</li>)}</ul>
    </>}
  </section>;
}

/* ---------- charts ---------- */
function Bars({ title, items, lines = [] }: { title: string; items: { x: number; a: number | null; b?: number | null }[]; lines?: { x: number | null; label: string }[] }) {
  const W = 760, H = 170, P = 24;
  const xs = items.map(i => i.x); if (xs.length < 2) return null;
  const lo = Math.min(...xs), hi = Math.max(...xs), vals = items.flatMap(i => [i.a ?? 0, i.b ?? 0]);
  const top = Math.max(0, ...vals), bot = Math.min(0, ...vals), span = top - bot || 1;
  const X = (v: number) => P + ((v - lo) / (hi - lo || 1)) * (W - 2 * P), Y = (v: number) => P / 2 + ((top - v) / span) * (H - P), bw = Math.max(2, (W - 2 * P) / items.length / (items.some(i => i.b !== undefined) ? 2.4 : 1.4));
  return <figure className="oc-fig"><figcaption>{title}</figcaption><svg viewBox={`0 0 ${W} ${H + 12}`} role="img" aria-label={title}>
    <line x1={P} x2={W - P} y1={Y(0)} y2={Y(0)} className="oc-axis" />
    {items.map(i => <g key={i.x}>
      {i.a !== null && <rect className="oc-a" x={X(i.x) - (i.b !== undefined ? bw : bw / 2)} width={bw} y={Math.min(Y(0), Y(i.a))} height={Math.abs(Y(i.a) - Y(0))} />}
      {i.b !== undefined && i.b !== null && <rect className="oc-b" x={X(i.x)} width={bw} y={Math.min(Y(0), Y(i.b))} height={Math.abs(Y(i.b) - Y(0))} />}</g>)}
    {lines.filter(l => l.x !== null && l.x >= lo && l.x <= hi).map((l, i) => <g key={l.label}><line className="oc-mark" x1={X(l.x!)} x2={X(l.x!)} y1={4} y2={H} /><text x={X(l.x!) + 3} y={11 + i * 11} className="oc-lab">{l.label}</text></g>)}
    <text x={P} y={H + 10} className="oc-lab">{lo}</text><text x={W - P} y={H + 10} textAnchor="end" className="oc-lab">{hi}</text>
  </svg></figure>;
}

function Lines({ title, t, series }: { title: string; t: number[]; series: { name: string; v: (number | null)[]; cls: string }[] }) {
  const W = 760, H = 150, P = 24;
  if (t.length < 2) return <p className="cfg-note">{title}: needs at least two stored reads.</p>;
  const all = series.flatMap(s => s.v.filter((x): x is number => x !== null)); if (!all.length) return null;
  const lo = Math.min(...all), hi = Math.max(...all), t0 = t[0], t1 = t[t.length - 1];
  const X = (v: number) => P + ((v - t0) / (t1 - t0 || 1)) * (W - 2 * P), Y = (v: number) => 6 + ((hi - v) / (hi - lo || 1)) * (H - 12);
  return <figure className="oc-fig"><figcaption>{title} {series.map(s => <span key={s.name} className={`oc-key ${s.cls}`}>{s.name}</span>)}</figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
      {series.map(s => <polyline key={s.name} className={`oc-line ${s.cls}`} fill="none" points={s.v.map((v, i) => v === null ? '' : `${X(t[i])},${Y(v)}`).filter(Boolean).join(' ')} />)}
      <text x={P} y={H - 2} className="oc-lab">{new Date(t0).toLocaleString()}</text><text x={W - P} y={H - 2} textAnchor="end" className="oc-lab">{fmt(lo)} … {fmt(hi)}</text>
    </svg></figure>;
}

function Charts() {
  const { sel, chain, error } = useOC();
  const [hist] = useData<Row>(sel.underlying ? `oc/history?underlying=${encodeURIComponent(sel.underlying)}${sel.expiry ? `&expiry=${sel.expiry}` : ''}&limit=500` : null, 60_000, [sel.underlying, sel.expiry]);
  const rows: Row[] = chain?.rows ?? [], m: Row = chain?.intel?.metrics ?? {}, lv: Row = chain?.intel?.levels ?? {};
  const ai = rows.findIndex(r => r.strike === m.atm), shown = ai < 0 ? rows : rows.slice(Math.max(0, ai - sel.width), ai + sel.width + 1);
  const marks = [{ x: m.spot ?? null, label: 'spot' }, { x: lv.max_pain ?? null, label: 'max pain' }, { x: lv.gamma_flip ?? null, label: 'flip' }];
  const h: Row[] = [...(hist?.items ?? [])].reverse(), t = h.map(x => new Date(x.taken_at).getTime()), col = (k: string) => h.map(x => n(x[k]));
  const gex: Row[] = chain?.intel?.gamma?.by_strike ?? [];
  return <section className="intel"><Msg error={error} />
    {chain && <>
      <Bars title="Open interest by strike (calls · puts)" items={shown.map(r => ({ x: r.strike, a: n(r.ce?.oi), b: n(r.pe?.oi) }))} lines={marks} />
      <Bars title="Change in OI since the previous day (calls · puts)" items={shown.map(r => ({ x: r.strike, a: r.ce && n(r.ce.prev_oi) !== null ? n(r.ce.oi)! - n(r.ce.prev_oi)! : null, b: r.pe && n(r.pe.prev_oi) !== null ? n(r.pe.oi)! - n(r.pe.prev_oi)! : null }))} lines={marks} />
      <Bars title={`Gamma exposure by strike (${chain.intel?.gamma?.convention ?? 'NAIVE'} convention)`} items={gex.filter(g => shown.some(r => r.strike === g.strike)).map(g => ({ x: g.strike, a: (n(g.ce) ?? 0) + (n(g.pe) ?? 0) }))} lines={marks} />
      <Bars title="IV smile — COREI (calls · puts)" items={shown.map(r => ({ x: r.strike, a: n(r.ce?.corei?.iv), b: n(r.pe?.corei?.iv) }))} lines={marks} />
    </>}
    <Term />
    <h4>History of stored reads</h4>
    <Lines title="Spot vs walls" t={t} series={[{ name: 'spot', v: col('spot'), cls: 's0' }, { name: 'call wall', v: col('call_wall'), cls: 's1' }, { name: 'put wall', v: col('put_wall'), cls: 's2' }, { name: 'max pain', v: col('max_pain'), cls: 's3' }]} />
    <Lines title="OC score" t={t} series={[{ name: 'score', v: col('score'), cls: 's0' }]} />
    <Lines title="PCR (OI)" t={t} series={[{ name: 'PCR', v: col('pcr_oi'), cls: 's1' }, { name: 'PCR near', v: col('pcr_near'), cls: 's2' }]} />
    <Lines title="ATM IV" t={t} series={[{ name: 'ATM IV', v: col('atm_iv'), cls: 's3' }]} />
  </section>;
}

/* ---------- term structure ---------- */
function Term() {
  const { sel } = useOC();
  const [data, , reload] = useData<Row>(sel.underlying ? `oc/term?underlying=${encodeURIComponent(sel.underlying)}` : null, 60_000, [sel.underlying]);
  const [exps] = useData<Row>(sel.underlying ? `oc/expiries?underlying=${encodeURIComponent(sel.underlying)}` : null, 0, [sel.underlying]);
  const [busy, setBusy] = useState(''), [err, setErr] = useState('');
  const items: Row[] = data?.items ?? [];
  const readAll = async () => {
    setErr('');
    for (const e of (exps?.items ?? []).slice(0, 6)) {
      setBusy(e.expiry);
      try { await api(`oc/chain?underlying=${encodeURIComponent(sel.underlying)}&expiry=${e.expiry}&${sel.account === 'AUTO' ? 'auto=true' : `account_id=${sel.account}`}&max_age=60`); }
      catch (x: any) { setErr(`${e.expiry}: ${x.message ?? x}`); }
    }
    setBusy(''); reload();
  };
  return <>
    <h4>Term structure — newest read of each expiry</h4>
    <div className="intel-bar">{sel.account ? <button disabled={!!busy} onClick={() => void readAll()}>{busy ? `Reading ${busy}…` : 'Read the next 6 expiries'}</button>
      : <small className="cfg-note">Choose one of your sources (or Auto) in “Source” to read every expiry.</small>}</div>
    {items.some(t => t.same_day === false) && <small className="cfg-note">Rows in grey are from an earlier day than the newest read: read every expiry again before comparing them.</small>}
    <Msg error={err} />
    {items.length >= 2 && <Bars title="ATM IV by days to expiry" items={items.map(t => ({ x: t.days, a: n(t.atm_iv) }))} />}
    <table className="cfg-table compact"><thead><tr><th>Expiry</th><th>Days</th><th>ATM IV</th><th>Straddle</th><th>1 SD</th><th>PCR</th><th>Max pain</th><th>Walls</th><th>Score</th><th>Read</th></tr></thead><tbody>
      {items.map(t => <tr key={t.expiry} className={t.same_day === false ? 'muted' : ''} title={t.same_day === false ? 'From an earlier day than the newest read' : ''}><td>{t.expiry}</td><td>{t.days}</td><td>{fmt(t.atm_iv)}</td><td>{fmt(t.straddle)}</td><td>{fmt(t.move_1sd)}</td><td>{fmt(t.pcr_oi, 3)}</td>
        <td>{fmt(t.max_pain, 0)}</td><td>{fmt(t.put_wall, 0)} – {fmt(t.call_wall, 0)}</td><td className={sign(t.score)}>{fmt(t.score, 1)}</td><td><small>{new Date(t.taken_at).toLocaleString()}{t.source ? ` · ${t.source}` : ''}</small></td></tr>)}
      {data && !items.length && <tr><td colSpan={10} className="cfg-note">No live expiry read yet.</td></tr>}
    </tbody></table>
  </>;
}

/* ---------- strategy builder ---------- */
const PRESETS: [string, (atm: number, step: number) => Leg[]][] = [
  ['Long straddle', a => [{ kind: 'CE', side: 'BUY', strike: String(a), lots: 1 }, { kind: 'PE', side: 'BUY', strike: String(a), lots: 1 }]],
  ['Short straddle', a => [{ kind: 'CE', side: 'SELL', strike: String(a), lots: 1 }, { kind: 'PE', side: 'SELL', strike: String(a), lots: 1 }]],
  ['Short strangle', (a, s) => [{ kind: 'CE', side: 'SELL', strike: String(a + 4 * s), lots: 1 }, { kind: 'PE', side: 'SELL', strike: String(a - 4 * s), lots: 1 }]],
  ['Bull call spread', (a, s) => [{ kind: 'CE', side: 'BUY', strike: String(a), lots: 1 }, { kind: 'CE', side: 'SELL', strike: String(a + 4 * s), lots: 1 }]],
  ['Bear put spread', (a, s) => [{ kind: 'PE', side: 'BUY', strike: String(a), lots: 1 }, { kind: 'PE', side: 'SELL', strike: String(a - 4 * s), lots: 1 }]],
  ['Iron condor', (a, s) => [{ kind: 'PE', side: 'BUY', strike: String(a - 8 * s), lots: 1 }, { kind: 'PE', side: 'SELL', strike: String(a - 4 * s), lots: 1 },
    { kind: 'CE', side: 'SELL', strike: String(a + 4 * s), lots: 1 }, { kind: 'CE', side: 'BUY', strike: String(a + 8 * s), lots: 1 }]],
];

function Builder() {
  const { sel, chain, legs, setLegs, error } = useOC();
  const [ivShift, setIvShift] = useState(0), [days, setDays] = useState(0), [out, setOut] = useState<Row | null>(null), [err, setErr] = useState('');
  const [anyway, setAnyway] = useState(false);   // 1.42.0: no pricing on a stale read unless the person asks
  const stale = chain?.freshness?.state === 'STALE' && !anyway;
  const rows: Row[] = chain?.rows ?? [], strikes = rows.map(r => r.strike);
  const atm = chain?.intel?.metrics?.atm ?? strikes[Math.floor(strikes.length / 2)];
  const step = strikes.length > 1 ? Math.min(...strikes.slice(1).map((k, i) => k - strikes[i])) : 50;
  const dte = n(chain?.intel?.metrics?.days_to_expiry) ?? 0;
  const key = JSON.stringify([sel.underlying, sel.expiry, legs, ivShift, days, chain?.id, stale]);
  useEffect(() => {
    if (!legs.length || !sel.expiry || stale) { setOut(null); return; }
    const t = setTimeout(() => api('oc/payoff', 'POST', { underlying: sel.underlying, expiry: sel.expiry, legs: legs.map(l => ({ ...l, price: l.price || undefined, strike: l.kind === 'FUT' ? undefined : l.strike })), iv_shift: ivShift, days_forward: days })
      .then(d => { setOut(d); setErr(''); }).catch(e => { setOut(null); setErr(String(e.message ?? e)); }), 250);
    return () => clearTimeout(t);
  }, [key]);   // eslint-disable-line react-hooks/exhaustive-deps
  const edit = (i: number, p: Partial<Leg>) => setLegs(legs.map((l, j) => j === i ? { ...l, ...p } : l));
  return <section className="intel"><Msg error={error || err} />
    {chain?.freshness?.state === 'STALE' && <p className="cfg-error-text" role="alert">The chain is stale ({chain.freshness.note}) — prices, payoff and probability of profit would be from then.{' '}
      <label><input type="checkbox" checked={anyway} onChange={e => setAnyway(e.target.checked)} /> price on it anyway</label></p>}
    <div className="intel-bar"><span>Templates (around ATM {atm ?? '—'}):</span>{PRESETS.map(([name, f]) => <button key={name} disabled={atm == null} onClick={() => setLegs(f(atm, step))}>{name}</button>)}
      <button onClick={() => setLegs([...legs, { kind: 'CE', side: 'BUY', strike: String(atm ?? ''), lots: 1 }])}>Add leg</button>
      {legs.length > 0 && <button onClick={() => setLegs([])}>Clear</button>}</div>
    <table className="cfg-table compact oc-legs"><thead><tr><th>#</th><th>Side</th><th>Type</th><th>Strike</th><th>Lots</th><th>Price (blank = chain mid)</th><th>Qty</th><th /></tr></thead><tbody>
      {legs.map((l, i) => <tr key={i}><td>{i + 1}</td>
        <td><select aria-label={`Leg ${i + 1} side`} value={l.side} onChange={e => edit(i, { side: e.target.value as Leg['side'] })}><option>BUY</option><option>SELL</option></select></td>
        <td><select aria-label={`Leg ${i + 1} type`} value={l.kind} onChange={e => edit(i, { kind: e.target.value as Leg['kind'] })}><option>CE</option><option>PE</option><option>FUT</option></select></td>
        <td>{l.kind === 'FUT' ? '—' : <select aria-label={`Leg ${i + 1} strike`} value={l.strike} onChange={e => edit(i, { strike: e.target.value })}>
          {[...new Set([l.strike, ...rows.map(r => r.strike_text ?? String(r.strike))])].map(k => <option key={k}>{k}</option>)}</select>}</td>
        <td><input aria-label={`Leg ${i + 1} lots`} type="number" min={1} value={l.lots} onChange={e => edit(i, { lots: Math.max(1, Number(e.target.value) || 1) })} /></td>
        <td><input aria-label={`Leg ${i + 1} price`} inputMode="decimal" placeholder={out?.legs?.[i]?.price ?? ''} value={l.price ?? ''} onChange={e => edit(i, { price: e.target.value })} /></td>
        <td>{out?.legs?.[i]?.qty ?? '—'}</td>
        <td><button aria-label={`Remove leg ${i + 1}`} onClick={() => setLegs(legs.filter((_, j) => j !== i))}>×</button></td></tr>)}
      {!legs.length && <tr><td colSpan={8} className="cfg-note">Pick a template, add a leg, or click an LTP in the chain › Add to strategy builder.</td></tr>}
    </tbody></table>
    <div className="intel-bar oc-sliders">
      <label>Days ahead <input aria-label="Days ahead" type="range" min={0} max={Math.max(0, dte)} value={days} onChange={e => setDays(Number(e.target.value))} /> <b>{days}</b> of {dte}</label>
      <label>IV shift <input aria-label="IV shift" type="range" min={-10} max={10} step={0.5} value={ivShift} onChange={e => setIvShift(Number(e.target.value))} /> <b>{ivShift > 0 ? '+' : ''}{ivShift}</b> pts</label>
    </div>
    {out && <>
      <div className="intel-kpis">
        {kpi(out.premium_side === 'CREDIT' ? 'Net credit' : 'Net debit', fmt(Math.abs(Number(out.net_premium))), 'Exact: Σ price × quantity')}
        {kpi('Max profit', out.max_profit === 'UNLIMITED' ? 'Unlimited' : fmt(out.max_profit), 'At expiry (exact)', 'up')}
        {kpi('Max loss', out.max_loss === 'UNLIMITED' ? 'Unlimited' : fmt(out.max_loss), 'At expiry (exact)', 'down')}
        {kpi('Breakevens', out.breakevens.length ? out.breakevens.map((b: string) => fmt(b, 0)).join(' · ') : 'none', 'At expiry (exact)')}
        {kpi('Probability of profit', `${fmt(out.pop, 1)}%`, 'Model: lognormal around the forward with the ATM IV')}
        {kpi('Δ / Γ', `${fmt(out.greeks.delta, 1)} / ${fmt(out.greeks.gamma, 3)}`, 'Position greeks now (model), in units of the underlying')}
        {kpi('Θ / day · ν / pt', `${fmt(out.greeks.theta, 0)} · ${fmt(out.greeks.vega, 0)}`, 'Model')}
        {kpi('Lot', `${out.lot_size}`, out.lot_from)}
      </div>
      <Payoff out={out} />
      <p className="cfg-note">{out.model.note}</p>
    </>}
  </section>;
}

function Payoff({ out }: { out: Row }) {
  const W = 760, H = 260, P = 34;
  const c: Row[] = out.curve; if (c.length < 2) return null;
  const xs = c.map(p => Number(p.s)), ys = c.flatMap(p => [Number(p.expiry), Number(p.model)]);
  const lo = xs[0], hi = xs[xs.length - 1], top = Math.max(0, ...ys), bot = Math.min(0, ...ys), span = top - bot || 1;
  const X = (v: number) => P + ((v - lo) / (hi - lo || 1)) * (W - 2 * P), Y = (v: number) => 8 + ((top - v) / span) * (H - 24);
  const last = out.cone[out.cone.length - 1] ?? {}, f = Number(out.forward);
  const band = (a: number, b: number, cls: string) => <rect className={cls} x={X(Math.max(lo, a))} width={Math.max(0, X(Math.min(hi, b)) - X(Math.max(lo, a)))} y={4} height={H - 16} />;
  return <figure className="oc-fig"><figcaption>Payoff — <span className="oc-key s1">at expiry (exact)</span><span className="oc-key s3">{out.days_forward ? `in ${out.days_forward} day(s)` : 'today'}{out.iv_shift ? `, IV ${out.iv_shift > 0 ? '+' : ''}${out.iv_shift}` : ''} (model)</span>
    <span className="oc-key">shaded: 1σ / 2σ range to expiry</span></figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Payoff chart">
      {last.dn2 && band(last.dn2, last.up2, 'oc-sd2')}{last.dn1 && band(last.dn1, last.up1, 'oc-sd1')}
      <line className="oc-axis" x1={P} x2={W - P} y1={Y(0)} y2={Y(0)} />
      <polyline className="oc-line s1" fill="none" points={c.map(p => `${X(Number(p.s))},${Y(Number(p.expiry))}`).join(' ')} />
      <polyline className="oc-line s3" fill="none" strokeDasharray="4 3" points={c.map(p => `${X(Number(p.s))},${Y(Number(p.model))}`).join(' ')} />
      {f >= lo && f <= hi && <g><line className="oc-mark" x1={X(f)} x2={X(f)} y1={4} y2={H - 12} /><text className="oc-lab" x={X(f) + 3} y={14}>forward {fmt(f, 0)}</text></g>}
      {out.breakevens.map((b: string) => <circle key={b} cx={X(Number(b))} cy={Y(0)} r={3} className="oc-be" />)}
      <text x={P} y={H - 2} className="oc-lab">{fmt(lo, 0)}</text><text x={W - P} y={H - 2} textAnchor="end" className="oc-lab">{fmt(hi, 0)}</text>
      <text x={P} y={12} className="oc-lab">{fmt(top, 0)}</text><text x={P} y={H - 14} className="oc-lab">{fmt(bot, 0)}</text>
    </svg></figure>;
}

/* ---------- participants ---------- */
function Participants({ canOps }: { canOps: boolean }) {
  const [data, error, reload] = useData<Row>('oc/participants?days=30', 0);
  const { platform } = useAudience();   // 1.42.0: the NSE file sets the gamma sign for every organisation — the platform uploads it
  const [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const upload = async (f: File | undefined) => {
    if (!f) return;
    try { const d = await api('oc/participants', 'POST', { text: await f.text() }); setMsg(`${d.trade_date}: ${d.participants} participants ${d.replaced ? 'replaced' : 'stored'}.`); setErr(''); reload(); }
    catch (e: any) { setErr(String(e.message ?? e)); }
  };
  const days: Row[] = data?.items ?? [];
  return <section className="intel">
    <p className="cfg-note">NSE publishes participant-wise open interest (Client, DII, FII, Pro) after each day's close and blocks automated downloads, so it is uploaded here. Once stored, the gamma map uses FII + Pro signs instead of assuming, and FII positioning becomes a score component.</p>
    {!platform && <p className="cfg-note">The platform team uploads this file for every organisation.</p>}
    {canOps && platform && <label className="intel-bar">Upload the NSE CSV (fao_participant_oi_DDMMYYYY.csv) <input aria-label="Participant OI file" type="file" accept=".csv,text/csv" onChange={e => void upload(e.target.files?.[0])} /></label>}
    <Msg error={error || err} notice={msg} />
    {days.map(d => <details key={d.trade_date} open={d === days[0]}><summary>{d.trade_date}</summary>
      <table className="cfg-table compact"><thead><tr><th>Participant</th><th>Index futures net</th><th>Index calls net</th><th>Index puts net</th></tr></thead><tbody>
        {(d.rows ?? []).map((r: Row) => <tr key={r.participant}><td>{r.participant}</td><td className={sign(r.fut_index_net)}>{fmt(r.fut_index_net, 0)}</td><td className={sign(r.call_net)}>{fmt(r.call_net, 0)}</td><td className={sign(r.put_net)}>{fmt(r.put_net, 0)}</td></tr>)}
      </tbody></table></details>)}
    {data && !days.length && <p className="cfg-note">No day uploaded yet.</p>}
  </section>;
}

/* ---------- rules and contracts ---------- */
function Rules({ canOps, canRisk }: { canOps: boolean; canRisk: boolean }) {
  const { sel } = useOC();
  const [data, error, reload] = useData<Row>('oc/rules', 0);
  const [srcs] = useData<Row>('oc/sources', 0);   // 1.42.0: only your accounts that can read contracts
  const aud = useAudience();
  const [f, setF] = useState<Row>({ exchange: 'NSE', underlying: sel.underlying, field: 'FREEZE_QTY', value: '', effective_from: '', source: '', note: '' });
  const [msg, setMsg] = useState(''), [err, setErr] = useState(''), [acct, setAcct] = useState(sel.account === 'AUTO' ? '' : sel.account);
  const add = () => api('oc/rules', 'POST', f).then(() => { setMsg('Rule added (audited).'); setErr(''); reload(); }).catch(e => setErr(String(e.message ?? e)));
  const sync = () => api('oc/contracts/sync', 'POST', { account_id: acct, underlying: sel.underlying }).then(d => { setMsg(`${sel.underlying}: ${d.contracts} contracts, ${d.expiries} expiries synced.`); setErr(''); })
    .catch(e => setErr(String(e.message ?? e)));
  return <section className="intel">
    <Msg error={error || err} notice={msg} />
    <h4>Contracts (lot, freeze quantity, tick, expiries) from the broker's contract master</h4>
    {canOps ? <div className="intel-bar"><span>{sel.underlying}</span><select aria-label="Sync account" value={acct} onChange={e => setAcct(e.target.value)}><option value="">choose a broker account</option>
      {(srcs?.items ?? []).map((a: Row) => <option key={a.account_id} value={a.account_id} disabled={!a.can_read}>{a.account_code} · {a.provider}</option>)}</select><button disabled={!acct} onClick={sync}>Sync contracts</button></div>
      : <p className="cfg-note">Trading operations can sync contracts.</p>}
    <h4>Dated rules</h4>
    <p className="cfg-note">Exchange rules change (lot sizes each January and July, expiry weekdays, freeze limits). Each rule is dated, so an old expiry keeps its old lot. The contract master wins when both exist. Shared rules are kept by the platform team for every organisation; an organisation may add its own (they win on the same date).</p>
    <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>Exchange</th><th>Underlying</th><th>Rule</th><th>Value</th><th>From</th><th>Source</th><th>Kept by</th></tr></thead><tbody>
      {(data?.items ?? []).map((r: Row) => <tr key={r.id ?? `${r.exchange}${r.underlying}${r.field}${r.effective_from}`}><td>{r.exchange}</td><td>{r.underlying}</td><td>{r.field.replace(/_/g, ' ').toLowerCase()}</td><td>{r.value}</td><td>{r.effective_from}</td><td><small>{r.source}</small></td><td><small>{r.shared === false ? 'your organisation' : 'platform (shared)'}</small></td></tr>)}
    </tbody></table></div>
    {canRisk && (aud.platform || aud.advanced) && <><h4>{aud.platform ? 'Add a rule' : "Add your organisation's own rule"}</h4><div className="intel-bar oc-form">
      <select aria-label="Rule exchange" value={f.exchange} onChange={e => setF({ ...f, exchange: e.target.value })}>{['NSE', 'BSE', 'MCX'].map(x => <option key={x}>{x}</option>)}</select>
      <input aria-label="Rule underlying" value={f.underlying} onChange={e => setF({ ...f, underlying: e.target.value.toUpperCase() })} />
      <select aria-label="Rule field" value={f.field} onChange={e => setF({ ...f, field: e.target.value })}>{['LOT_SIZE', 'FREEZE_QTY', 'WEEKLY_EXPIRY_DOW', 'MONTHLY_EXPIRY_DOW', 'STRIKE_STEP', 'TICK_SIZE'].map(x => <option key={x}>{x}</option>)}</select>
      <input aria-label="Rule value" placeholder="value" value={f.value} onChange={e => setF({ ...f, value: e.target.value })} />
      <input aria-label="Rule from" type="date" value={f.effective_from} onChange={e => setF({ ...f, effective_from: e.target.value })} />
      <input aria-label="Rule source" placeholder="source (circular, date)" value={f.source} onChange={e => setF({ ...f, source: e.target.value })} />
      <button onClick={add} disabled={!f.value || !f.effective_from || f.source.length < 3}>Add rule</button></div></>}
  </section>;
}

function Formulas() {
  return <section className="intel cfg-note oc-formulas">
    <h4>Prices and greeks</h4>
    <p>Prices are kept exactly as the broker sent them. COREI computes its own IV and greeks with Black-76 on the forward F found from put-call parity near the money (C − P = e^(−rT)(F − K)); T counts to 15:30 IST on expiry day; theta is per calendar day and vega per volatility point. Where COREI's IV and the broker's differ by more than 2 points the cell is marked ⚠.</p>
    <h4>Positioning</h4>
    <p>PCR = put OI ÷ call OI (whole chain, near the money ±5 strikes, and by volume). Walls = strikes with the largest call and put OI. Max pain = the strike where option writers pay least at expiry. Build-up compares two reads: OI up with price up = long build-up, OI up with price down = short build-up, OI down with price up = short covering, OI down with price down = long unwinding (moves under 2% are ignored).</p>
    <h4>Gamma</h4>
    <p>Gamma exposure per strike = gamma × OI × lot × F² × 1% with a sign for who is assumed short. Without participant OI the naive convention is used (hedgers long calls, short puts); with the NSE file, signs follow FII + Pro net index options. The flip is where total gamma changes sign: above it moves are damped, below it amplified. This is an estimate — who holds each option is not public.</p>
    <h4>Volatility and range</h4>
    <p>ATM IV, IV rank and percentile over stored days, realised volatility from stored spots, VRP = IV − realised, 25-delta risk reversal, the ATM straddle as the break-even move and range, and the 1 SD move F·σ·√T.</p>
    <h4>Score, confidence and report card</h4>
    <p>OC score = mean of the components (positioning, room to the walls, build-up, participants, skew), each −100…+100. Confidence = data quality × agreement. The report card replays stored reads: did spot stay between the walls 24 h later, did the score's sign call the move.</p>
    <h4>Strategy builder</h4>
    <p>Exact (Decimal): expiry P&amp;L = Σ side × lots × lot × (intrinsic − price); breakevens by exact interpolation between strikes; max profit and loss at 0, every strike and the top of the range (unlimited when the upside slope is not zero); net premium. Model: the dated curve re-prices each leg with Black-76 at its own IV ± the shift; probability of profit integrates a lognormal around the forward with the ATM IV; the cone is F·e^(±kσ√(d/365)). Margin is not computed here.</p>
    <h4>Term structure and VIX</h4>
    <p>The newest read of each live expiry: ATM IV, straddle, 1 SD move, PCR, max pain and walls side by side. India VIX is read with each NIFTY-family chain; a missing VIX never stops a read.</p>
    <h4>Orders</h4>
    <p>Before any F&O order risk checks whole lots, the freeze quantity (orders above it are refused with the number of orders needed — COREI does not slice), the expiry-day cut-off (15:00 IST, new positions only) and notes the extra 2% ELM on short options on expiry day. Reducing orders are never blocked by these checks.</p>
  </section>;
}

export default function OptionChainView() {
  const sections: Section[] = [
    { id: 'chain', label: 'Option chain', group: 'Work', hint: 'Calls and puts by strike with OI bars, change in OI, build-up tags, COREI vs broker IV and greeks — updated on a timer; click an LTP to check an order.', render: () => <ChainTable /> },
    { id: 'intel', label: 'Option chain intelligence', group: 'Overview', hint: 'What the chain implies: score with its components, regime, levels, gamma map, build-ups, unusual volume, data quality and how it has done.', render: () => <Intel /> },
    { id: 'builder', label: 'Strategy builder', group: 'Work', hint: 'Legs from templates or the chain: exact expiry payoff, breakevens, max profit and loss, net premium; model curve by date and IV, probability of profit, greeks and the 1σ/2σ range.', render: () => <Builder /> },
    { id: 'charts', label: 'Charts and history', group: 'Monitor', hint: 'OI, change in OI, gamma and IV smile by strike; term structure across expiries; spot vs walls, score, PCR and ATM IV over stored reads.', render: () => <Charts /> },
    { id: 'participants', label: 'Participant OI', group: 'Monitor', hint: 'FII, DII, Pro and Client index futures and options positions from the NSE daily file.', render: ctx => <Participants canOps={ctx.canOps} /> },
    { id: 'rules', label: 'Rules and contracts', group: 'Configure', hint: 'Dated exchange rules (lot, expiry weekday, freeze) and the broker contract master.', render: ctx => <Rules canOps={ctx.canOps} canRisk={ctx.canRisk} /> },
    { id: 'formulas', label: 'Calculations', group: 'Configure', hint: 'How every number on this screen is calculated, and its limits.', render: () => <Formulas /> },
  ];
  return <Provider><div className="oc-screen"><Picker /><StageShell view="Option chain" sections={sections} title="Option chain" /></div></Provider>;
}
