/* Command view (1.39.0, DEC-191, MW-87): every account the person may see, in one place, through five lenses — Person,
 * Broker, Strategy, Risk, Execution — with a "Needs attention" queue first and saved views.
 * Why it exists: running several people's accounts meant visiting Portfolio, Risk, Execution, Post-trade, Monitor and
 * Setup in turn. One grid now shows whose accounts, at which broker, how much risk is used, what is open, running and
 * broken, and the one click that fixes each problem.
 * Must never: change trading state (it only reads, and saves the person's own views), hide LIVE, a kill switch, an unknown
 * order or a red limit. Consumers: App.tsx (view "Command"). */
import { useState, type ReactNode } from 'react';
import { api } from './Configuration';
import { goto } from './nav';
import StageShell, { Kpis, Msg, ago, money, pill, useData, type Row } from './StageShell';
import { Info } from './Info';
import type { View } from './layout';
import './cockpit.css';

const SEV: Record<string, string> = { CRITICAL: 'live', WARNING: 'warn', INFO: '' };
const LEVEL: Record<string, string> = { RED: 'live', AMBER: 'warn', OK: 'ok' };
const ENVS = ['', 'PAPER', 'DEMO', 'LIVE'];
const sp = (v?: string) => (v ?? '').toLowerCase().replace(/_/g, ' ');
const env = (e: string) => e === 'LIVE' ? <b className="down">LIVE</b> : <span>{sp(e)}</span>;
const sum = (o: Row) => Object.entries(o ?? {}).map(([c, v]) => money(v, c)).join(' · ') || '–';

function Attention() {
  const [d, err, reload] = useData<Row>('command/attention', 30_000);
  const items: Row[] = d?.items ?? [];
  return <div>
    <Info intro="What needs action first, across every account you may see: broker logins, loss limits, kill switches, unknown orders, orders held for a second person, reconciliation breaks, cockpit plans to approve, formulas and strategies that drift, plus everything Home reports.">
      Each line opens the screen that fixes it.</Info>
    <div className="intel-bar"><button type="button" onClick={reload}>Refresh</button><small>{items.length} item(s)</small></div>
    <Msg error={err} />
    <table className="cfg-table compact" aria-label="Needs attention"><tbody>{items.map((x, i) => <tr key={i}><td>{pill(x.severity, SEV[x.severity])}</td><td>{x.area}</td><td><b>{x.title}</b></td>
      <td><small>{x.detail}</small></td><td>{x.goto && <button type="button" className="link" onClick={() => goto(x.goto.view as View, x.goto.section)}>Open</button>}</td></tr>)}
      {!items.length && <tr><td colSpan={5} className="cfg-note">Nothing needs attention.</td></tr>}</tbody></table>
  </div>;
}

const COLS: [string, string][] = [['code', 'Account'], ['holder', 'Holder'], ['provider', 'Broker'], ['environment', 'Env'], ['login', 'Login'], ['equity', 'Equity'], ['day_pnl', 'Day P&L'],
  ['positions', 'Positions'], ['gross_exposure', 'Exposure'], ['risk', 'Risk used'], ['kill', 'Kill switch'], ['strategies', 'Strategies'], ['orders', 'Open / unknown / held'],
  ['last_fill', 'Last fill'], ['breaks', 'Breaks'], ['watches', 'Watches']];

function cell(a: Row, k: string): ReactNode {
  switch (k) {
    case 'code': return <><b>{a.code}</b> <small>{a.name}</small></>;
    case 'holder': return <>{a.holder || '–'} <small>{sp(a.relationship)}</small></>;
    case 'provider': return <>{a.provider} <small>{a.connection}</small></>;
    case 'environment': return env(a.environment);
    case 'login': return a.login_state ? pill(a.login_state, a.login_state === 'OK' ? 'ok' : a.login_state === 'EXPIRED' ? 'live' : 'warn') : '–';
    case 'equity': return <>{money(a.equity, a.currency)}{a.equity_complete === false && <small className="sck-warn"> not all valued</small>}</>;
    case 'day_pnl': return <span className={Number(a.day_pnl) < 0 ? 'down' : Number(a.day_pnl) > 0 ? 'up' : ''}>{money(a.day_pnl, a.currency)}</span>;
    case 'positions': return a.positions;
    case 'gross_exposure': return money(a.gross_exposure, a.currency);
    case 'risk': return a.risk_worst_pct == null ? '–' : pill(`${a.risk_worst_pct} %`, a.risk_worst_pct >= 100 ? 'live' : a.risk_worst_pct >= 80 ? 'warn' : 'ok');
    case 'kill': return a.kill_switches?.length ? <b className="down">engaged</b> : '–';
    case 'strategies': return <small>{(a.strategies ?? []).join(', ') || '–'}</small>;
    case 'orders': return <>{a.open_orders} / <span className={a.unknown_orders ? 'down' : ''}>{a.unknown_orders}</span> / {a.held_orders}</>;
    case 'last_fill': return a.last_fill ? ago(a.last_fill) : '–';
    case 'breaks': return a.breaks ? <span className="down">{a.breaks}</span> : '0';
    case 'watches': return a.watches || '–';
    default: return String(a[k] ?? '–');
  }
}

function Drawer({ id, close }: { id: string; close: () => void }) {
  const [d] = useData<Row>(`command/accounts/${id}`, 30_000, [id]);
  const [tab, setTab] = useState('risk');
  if (!d) return <div className="sck-card"><p>Loading the account…</p></div>;
  const a = d.account;
  return <div className="sck-card" role="region" aria-label={`Account ${a.code}`}>
    <div className="sck-card-head"><b>{a.code}</b> {a.name} · {a.holder || 'no holder'} · {a.provider} {env(a.environment)}<button type="button" className="link" onClick={close}>close</button></div>
    <div className="acc-tabs" role="tablist">{[['risk', 'Risk & limits'], ['portfolio', 'Portfolio'], ['execution', 'Execution'], ['strategies', 'Strategies'], ['activity', 'Activity']].map(([k, l]) =>
      <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{l}</button>)}</div>
    {tab === 'risk' && <><table className="cfg-table compact"><thead><tr><th>Limit</th><th>Scope</th><th>Limit</th><th>Used</th><th>%</th></tr></thead>
      <tbody>{(a.risk ?? []).map((u: Row) => <tr key={u.kind + u.scope}><td>{sp(u.kind)}</td><td>{sp(u.scope)}</td><td>{u.limit}</td><td>{u.used ?? '–'}</td><td>{u.pct == null ? '–' : pill(`${u.pct} %`, LEVEL[u.level])}</td></tr>)}</tbody></table>
      <table className="cfg-table compact"><thead><tr><th>Every limit</th><th>Scope</th><th>Value</th><th>On</th></tr></thead>
        <tbody>{(d.limits ?? []).map((l: Row) => <tr key={l.id}><td>{sp(l.kind)}</td><td>{sp(l.scope)}</td><td>{l.value}</td><td>{l.enabled ? 'yes' : 'no'}</td></tr>)}</tbody></table>
      {!!a.kill_switches?.length && <p className="sck-warn" role="note">Kill switch engaged: {a.kill_switches.map((k: Row) => k.reason || k.scope).join('; ')}</p>}
      <button type="button" className="link" onClick={() => goto('Risk', 'limits')}>Open Risk</button></>}
    {tab === 'portfolio' && <><table className="cfg-table compact"><thead><tr><th>Symbol</th><th>Mode</th><th>Quantity</th><th>Average</th><th>Mark</th><th>Unrealised</th></tr></thead>
      <tbody>{(d.positions ?? []).map((p: Row) => <tr key={p.id}><td>{p.symbol}</td><td>{sp(p.mode)}</td><td>{p.quantity}</td><td>{p.avg_price}</td><td>{p.mark ?? '–'}</td><td>{p.unrealised ?? '–'}</td></tr>)}
        {!(d.positions ?? []).length && <tr><td colSpan={6} className="cfg-note">No open position.</td></tr>}</tbody></table>
      {!!(d.breaks ?? []).length && <><h4>Open reconciliation breaks</h4><table className="cfg-table compact"><tbody>{d.breaks.map((b: Row) => <tr key={b.id}><td>{sp(b.kind)}</td><td>{b.broker_symbol}</td>
        <td>COREI {b.corei_value ?? '–'}</td><td>broker {b.broker_value ?? '–'}</td><td>{ago(b.last_seen)}</td></tr>)}</tbody></table></>}</>}
    {tab === 'execution' && <><table className="cfg-table compact"><thead><tr><th>When</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Filled</th><th>Price</th><th>Source</th><th>State</th></tr></thead>
      <tbody>{(d.orders ?? []).map((o: Row) => <tr key={o.id}><td>{ago(o.created_at)}</td><td>{o.symbol}</td><td>{o.side}</td><td>{o.quantity}</td><td>{o.filled_qty}</td><td>{o.avg_fill_price ?? '–'}</td>
        <td>{sp(o.source)}</td><td>{pill(o.state, o.state === 'UNKNOWN' || o.state === 'REJECTED' ? 'live' : '')}</td></tr>)}</tbody></table>
      <h4>Fills</h4><table className="cfg-table compact"><tbody>{(d.fills ?? []).map((x: Row) => <tr key={x.id}><td>{ago(x.at)}</td><td>{x.symbol}</td><td>{x.side}</td><td>{x.quantity}</td><td>{x.price}</td></tr>)}</tbody></table></>}
    {tab === 'strategies' && <table className="cfg-table compact"><tbody>{(d.strategies ?? []).map((s: Row) => <tr key={s.id}><td>{s.code} v{s.version}</td><td>{s.symbol}</td><td>{pill(s.status)}</td></tr>)}
      {!(d.strategies ?? []).length && <tr><td className="cfg-note">No strategy runs on this account.</td></tr>}</tbody></table>}
    {tab === 'activity' && <table className="cfg-table compact"><tbody>{(d.activity ?? []).map((x: Row, i: number) => <tr key={i}><td>{ago(x.at)}</td><td>{x.actor}</td><td>{sp(x.action)}</td><td>{x.entity}</td><td><small>{x.reason}</small></td></tr>)}</tbody></table>}
  </div>;
}

function Grid({ rows, hidden, open, setOpen }: { rows: Row[]; hidden: string[]; open: string; setOpen: (s: string) => void }) {
  const cols = COLS.filter(([k]) => !hidden.includes(k));
  return <div className="sck-scroll"><table className="cfg-table compact sck-grid" aria-label="Accounts"><thead><tr>{cols.map(([k, l]) => <th key={k}>{l}</th>)}</tr></thead>
    <tbody>{rows.map(a => <tr key={a.id} className={`${open === a.id ? 'sel' : ''} ${a.environment === 'LIVE' ? 'sck-live' : ''}`} onClick={() => setOpen(open === a.id ? '' : a.id)}>
      {cols.map(([k]) => <td key={k}>{cell(a, k)}</td>)}</tr>)}
      {!rows.length && <tr><td colSpan={cols.length} className="cfg-note">No account matches.</td></tr>}</tbody></table></div>;
}

function Lens({ lens }: { lens: string }) {
  const [envF, setEnv] = useState(''), [q, setQ] = useState(''), [hidden, setHidden] = useState<string[]>([]), [open, setOpen] = useState('');
  const [name, setName] = useState(''), [shared, setShared] = useState(false);
  const qs = new URLSearchParams(Object.entries({ lens, env: envF, q }).filter(([, v]) => v) as [string, string][]).toString();
  const [d, err, reload] = useData<Row>(`command?${qs}`, 30_000, [qs]);
  const [views, , reloadViews] = useData<Row>('command/views', 0);
  const [e2, setE2] = useState(''), [msg, setMsg] = useState('');
  const mine: Row[] = (views?.items ?? []).filter((v: Row) => v.lens === lens);
  const apply = (v: Row) => { setEnv(v.config?.env ?? ''); setQ(v.config?.q ?? ''); setHidden(v.config?.hidden ?? []); };
  const save = () => { setE2(''); void api('command/views', 'POST', { name, lens, config: { env: envF, q, hidden }, shared }).then(() => { setMsg(`Saved "${name}".`); setName(''); reloadViews(); })
    .catch(e => setE2((e as Error).message)); };
  const k: Row = d?.kpis ?? {};
  const rowsFor = (list: Row[]) => <Grid rows={list} hidden={hidden} open={open} setOpen={setOpen} />;
  return <div className="sck" aria-label={`${sp(lens)} lens`}>
    <div className="intel-bar">
      <label>Environment <select aria-label="Environment" value={envF} onChange={e => setEnv(e.target.value)}>{ENVS.map(x => <option key={x} value={x}>{x ? sp(x) : 'all'}</option>)}</select></label>
      <input aria-label="Search accounts" placeholder="account, holder, broker, strategy" value={q} onChange={e => setQ(e.target.value)} />
      <details className="sck-cols-pick"><summary>Columns</summary>{COLS.map(([c, l]) => <label key={c}><input type="checkbox" checked={!hidden.includes(c)}
        onChange={e => setHidden(e.target.checked ? hidden.filter(x => x !== c) : [...hidden, c])} /> {l}</label>)}</details>
      {mine.length > 0 && <label>View <select aria-label="Saved view" value="" onChange={e => { const v = mine.find(x => x.id === e.target.value); if (v) apply(v); }}>
        <option value="">— saved views —</option>{mine.map(v => <option key={v.id} value={v.id}>{v.pinned ? '★ ' : ''}{v.name}{v.mine ? '' : ` (${v.owner})`}</option>)}</select></label>}
      <input aria-label="View name" placeholder="save as…" value={name} onChange={e => setName(e.target.value)} />
      <label><input type="checkbox" checked={shared} onChange={e => setShared(e.target.checked)} /> shared</label>
      <button type="button" disabled={name.trim().length < 2} onClick={save}>Save view</button>
      <button type="button" onClick={reload}>Refresh</button>
    </div>
    <Msg error={err || e2} notice={msg} />
    {d && <Kpis items={[['Accounts', k.accounts], ['LIVE', k.live], ['Equity', sum(k.equity)], ['Day P&L', sum(k.day_pnl)], ['Positions', k.positions], ['Open orders', k.open_orders],
      ['Unknown', k.unknown_orders], ['Breaks', k.breaks], ['Kill switches', k.kill_switches], ['Risk ≥ 80 %', (k.risk_amber ?? 0) + (k.risk_red ?? 0)]]} />}
    {d && lens === 'PERSON' && (d.groups ?? []).map((g: Row) => <section key={g.key} className="sck-group" aria-label={`Holder ${g.title}`}>
      <h4>{g.title} <small>{g.kpis.accounts} account(s) · equity {sum(g.kpis.equity)} · day {sum(g.kpis.day_pnl)}{g.logins?.length ? ` · logins: ${g.logins.join(', ')}` : ''}</small></h4>
      {rowsFor(g.accounts)}</section>)}
    {d && lens === 'BROKER' && <>{(d.groups ?? []).map((g: Row) => <section key={g.key} className="sck-group" aria-label={`Broker ${g.title}`}>
      <h4>{g.title} <small>{g.connections.join(', ')} · {g.kpis.accounts} account(s){g.login_expiring ? ` · ${g.login_expiring} login(s) expiring` : ''} · rejects 24 h {g.rejected_24h} · breaks {g.breaks}</small></h4>
      {rowsFor(g.accounts)}</section>)}
      <h4>Feeds</h4><table className="cfg-table compact"><tbody>{(d.feeds ?? []).map((x: Row, i: number) => <tr key={i}><td>{x.code}</td><td>{x.broker_symbol}</td><td>{x.account_code}</td><td>{pill(x.state)}</td></tr>)}</tbody></table></>}
    {d && lens === 'STRATEGY' && <><table className="cfg-table compact" aria-label="Strategy runs"><thead><tr><th>Strategy</th><th>Version</th><th>Instrument</th><th>Account</th><th>Mode</th><th>Status</th><th>Drift</th></tr></thead>
      <tbody>{(d.strategies ?? []).map((s: Row) => <tr key={s.id}><td><b>{s.strategy_code}</b> <small>{s.name}</small></td><td>v{s.version}</td><td>{s.symbol}</td><td>{s.account_code}</td>
        <td>{sp(s.mode)}</td><td>{pill(s.status)}</td><td>{s.drift?.drift ? pill(s.drift.drift.status, s.drift.drift.status === 'DRIFT' ? 'warn' : '') : '–'}</td></tr>)}
        {!(d.strategies ?? []).length && <tr><td colSpan={7} className="cfg-note">No strategy runs on these accounts.</td></tr>}</tbody></table>
      <h4>Cockpit watches</h4><table className="cfg-table compact"><tbody>{(d.watches ?? []).map((w: Row) => <tr key={w.id}><td>{w.broker_symbol} {w.timeframe}</td><td>{pill(w.mode)}</td><td>{pill(w.status)}</td>
        <td>{w.trade_account_code ?? '–'}</td><td><small>{w.mode_reason}</small></td></tr>)}</tbody></table>{rowsFor(d.accounts)}</>}
    {d && lens === 'RISK' && <div className="sck-scroll"><table className="cfg-table compact" aria-label="Risk heat map"><thead><tr><th>Account</th><th>Holder</th><th>Env</th>{(d.matrix?.kinds ?? []).map((x: string) => <th key={x}>{sp(x)}</th>)}<th>Kill switch</th></tr></thead>
      <tbody>{(d.matrix?.rows ?? []).map((r: Row) => <tr key={r.id} onClick={() => setOpen(open === r.id ? '' : r.id)}><td><b>{r.account}</b></td><td>{r.holder}</td><td>{env(r.environment)}</td>
        {(d.matrix.kinds as string[]).map(x => { const c = r.cells[x]; return <td key={x}>{c?.pct == null ? '–' : pill(`${c.pct} %`, LEVEL[c.level])}{c && <small> {c.used ?? '–'}/{c.limit}</small>}</td>; })}
        <td>{r.kill_switches?.length ? <b className="down">engaged</b> : '–'}</td></tr>)}</tbody></table></div>}
    {d && lens === 'EXECUTION' && <>
      {!!(d.pending_plans ?? []).length && <><h4>Cockpit plans waiting for approval</h4><table className="cfg-table compact"><tbody>{d.pending_plans.map((p: Row) => <tr key={p.id}>
        <td>{p.broker_symbol} {p.timeframe}</td><td>{p.side}</td><td>{p.plan?.entry} / SL {p.plan?.sl} / TP1 {p.plan?.tp1}</td><td><button type="button" className="link" onClick={() => goto('Cockpit' as View, 'decisions')}>Approve…</button></td></tr>)}</tbody></table></>}
      <div className="sck-scroll"><table className="cfg-table compact" aria-label="Order blotter"><thead><tr><th>When</th><th>Account</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Filled</th><th>Price</th><th>Slippage bp</th><th>Source</th><th>Mode</th><th>State</th><th>Why</th></tr></thead>
        <tbody>{(d.blotter ?? []).map((o: Row) => <tr key={o.id}><td>{ago(o.created_at)}</td><td>{o.account_code}</td><td>{o.symbol}</td><td>{o.side}</td><td>{o.quantity}</td><td>{o.filled_qty}</td><td>{o.avg_fill_price ?? '–'}</td>
          <td>{o.slippage_bp ?? '–'}</td><td>{sp(o.source)}</td><td>{sp(o.mode)}</td><td>{pill(o.hold_for_approval && o.state === 'APPROVED' ? 'HELD' : o.state, o.state === 'UNKNOWN' || o.state === 'REJECTED' ? 'live' : '')}</td>
          <td><small>{Array.isArray(o.reasons) ? o.reasons.join('; ') : ''}</small></td></tr>)}
          {!(d.blotter ?? []).length && <tr><td colSpan={12} className="cfg-note">No orders in the last 7 days.</td></tr>}</tbody></table></div></>}
    {open && <Drawer id={open} close={() => setOpen('')} />}
  </div>;
}

function Views() {
  const [d, err, reload] = useData<Row>('command/views', 0);
  const [e2, setE2] = useState('');
  return <div><Msg error={err || e2} />
    <table className="cfg-table compact" aria-label="Saved views"><thead><tr><th>Name</th><th>Lens</th><th>Owner</th><th>Shared</th><th>Pinned</th><th>Filters</th><th /></tr></thead>
      <tbody>{(d?.items ?? []).map((v: Row) => <tr key={v.id}><td><b>{v.name}</b></td><td>{sp(v.lens)}</td><td>{v.owner}</td><td>{v.shared ? 'yes' : 'no'}</td><td>{v.pinned ? '★' : ''}</td>
        <td><small>{JSON.stringify(v.config)}</small></td>
        <td>{v.mine && <span className="sck-act"><button type="button" onClick={() => void api(`command/views/${v.id}`, 'PUT', { name: v.name, lens: v.lens, config: v.config, shared: v.shared, pinned: !v.pinned, version: v.version })
          .then(reload).catch(e => setE2((e as Error).message))}>{v.pinned ? 'Unpin' : 'Pin'}</button>
          <button type="button" onClick={() => void api(`command/views/${v.id}`, 'DELETE').then(reload).catch(e => setE2((e as Error).message))}>Delete</button></span>}</td></tr>)}
        {!(d?.items ?? []).length && <tr><td colSpan={7} className="cfg-note">No saved views: save one from any lens.</td></tr>}</tbody></table></div>;
}

export default function CommandView() {
  return <StageShell view="Command" title="Command view" single allPanels={false} sections={[
    { id: 'attention', label: 'Needs attention', group: 'Overview', hint: 'What needs action first, across every account you may see', render: () => <Attention /> },
    { id: 'person', label: 'By person', group: 'Work', hint: 'Each holder, their accounts and everything on them', render: () => <Lens lens="PERSON" /> },
    { id: 'broker', label: 'By broker', group: 'Work', hint: 'Brokers, connections, logins, feeds and their accounts', render: () => <Lens lens="BROKER" /> },
    { id: 'strategy', label: 'By strategy', group: 'Work', hint: 'Strategy runs and cockpit watches across accounts', render: () => <Lens lens="STRATEGY" /> },
    { id: 'risk', label: 'By risk', group: 'Monitor', hint: 'Every limit used, per account: amber at 80 %, red at 100 %', render: () => <Lens lens="RISK" /> },
    { id: 'execution', label: 'By execution', group: 'Monitor', hint: 'One order blotter across accounts: unknown first', render: () => <Lens lens="EXECUTION" /> },
    { id: 'views', label: 'Saved views', group: 'Configure', hint: 'Your views and the ones shared with you', render: () => <Views /> },
  ]} />;
}
