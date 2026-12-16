/*
 * Institutional controls screens: health board and setup checklist, four-eyes
 * approvals, control policies, alert channels, CSV import, re-authentication,
 * daily broker login, symbol specifications and the credential-use log.
 * Rules live in the backend; these screens show its answers.
 */
import { goto, hasRef, openRef } from './nav';
import { useEffect, useState, type FormEvent } from 'react';
import FloatingWindow from './FloatingWindow';
import { NextStep } from './NextStep';
import { api, BLOCKERS, Choice, Env, Field, needsCode, Status, type Navigate, type Row } from './Configuration';

const when = (v?: string | null) => v ? new Date(v).toLocaleString() : '—';
const label = (code: string) => BLOCKERS[code] ?? code.replace(/_/g, ' ').toLowerCase();

/* ---------- health board ---------- */

export function HealthBoard({ navigate }: { navigate: Navigate }) {
  const [data, setData] = useState<Row | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const load = async () => { setBusy(true); try { setData(await api('config/health')); setError(''); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } };
  useEffect(() => { void load(); const t = window.setInterval(() => void load(), 30_000); return () => window.clearInterval(t); }, []);
  if (error) return <p role="alert" className="cfg-error">{error}</p>;
  if (!data) return <p className="cfg-note">Loading…</p>;
  const byProvider = new Map<string, { code: string; id: string; connections: Row[] }>();
  type Entry = { code: string; id: string; connections: Row[] };
  for (const c of data.connections) {
    const entry: Entry = byProvider.get(c.provider_id) ?? { code: c.provider_code, id: c.provider_id, connections: [] };
    entry.connections.push(c as Row); byProvider.set(c.provider_id, entry);
  }
  const accountsOf = (cid: string) => data.accounts.filter((a: Row) => a.connection_id === cid);
  const live = data.controls.find((c: Row) => c.environment === 'LIVE'), demo = data.controls.find((c: Row) => c.environment === 'DEMO');
  const next = data.checklist.find((c: Row) => !c.done);
  return <div className="cfg-health">
    <div className="cfg-tiles">
      <div className="cfg-tile"><span>Accounts</span><strong>{data.summary.accounts}</strong></div>
      <div className="cfg-tile"><span>Ready for data</span><strong>{data.summary.data_ready}</strong></div>
      <div className={`cfg-tile ${data.summary.trading_ready ? 'ok' : ''}`}><span>Ready to trade</span><strong>{data.summary.trading_ready}</strong></div>
      <div className={`cfg-tile ${data.summary.with_warnings ? 'warn' : ''}`}><span>With warnings</span><strong>{data.summary.with_warnings}</strong></div>
      <button type="button" className={`cfg-tile ${data.pending_approvals ? 'warn' : ''}`} onClick={() => navigate('approvals')}><span>Awaiting approval</span><strong>{data.pending_approvals}</strong></button>
      <button type="button" className={`cfg-tile ${data.failed_alerts ? 'warn' : ''}`} onClick={() => navigate('alerts')}><span>Failed alerts</span><strong>{data.failed_alerts}</strong></button>
    </div>
    <div className="cfg-health-row">
      <section className="cfg-panel">
        <h3>Controls and server</h3>
        <dl className="cfg-desc">
          <dt>Order sending</dt><dd><Env value="LIVE" /> {live?.trading_enabled ? <strong className="cfg-live-on">ON</strong> : 'off'} · <Env value="DEMO" /> {demo?.trading_enabled ? 'ON' : 'off'}</dd>
          <dt>Four-eyes on LIVE changes</dt><dd>{data.four_eyes_live_changes ? 'On' : <span className="cfg-pill warn">Off</span>}</dd>
          <dt>Outbound IP</dt><dd>{data.network.egress_ip ?? <span className="cfg-pill warn">Unknown</span>}<small className="cfg-note"> — register this with broker API apps that require a static IP</small></dd>
          <dt>Clock synchronised</dt><dd>{data.network.clock_synchronised === true ? 'Yes (NTP)' : data.network.clock_synchronised === false ? <span className="cfg-pill warn">No — fix NTP before trading</span> : 'Unknown'}</dd>
          <dt>Server time (UTC)</dt><dd>{data.network.server_time_utc}</dd>
        </dl>
        <button type="button" onClick={() => void load()} disabled={busy}>{busy ? 'Refreshing…' : 'Refresh'}</button>
      </section>
      <section className="cfg-panel">
        <h3>Set-up checklist</h3>
        <ol className="cfg-checklist-steps">{data.checklist.map((c: Row) => <li key={c.step} className={c.done ? 'done' : ''}>
          <span aria-hidden>{c.done ? '✓' : '○'}</span><button type="button" className="cfg-link" onClick={() => c.section === 'plans' ? goto('Market data', 'plans') : navigate(c.section)}>{c.step}</button>{c.how && <small className="cfg-note"> {c.how}</small>}</li>)}</ol>
        {next ? <p className="cfg-note">Next: {next.step}.</p> : <p className="cfg-ok">All set-up steps are done.</p>}
      </section>
    </div>
    <section className="cfg-panel" aria-label="Accounts next step">
      <h3>Accounts · next step</h3>
      {data.accounts.length === 0 ? <NextStep text="Add your first account (Setup › Accounts)." action="Add account" onAction={() => navigate('accounts')} />
        : <table className="cfg-table compact"><thead><tr><th>Account</th><th>Environment</th><th>Next step</th><th /></tr></thead><tbody>
          {data.accounts.map((a: Row) => { const b = (a.data_blockers ?? [])[0] ?? (a.trading_permission === 'TRADING' ? (a.trading_blockers ?? [])[0] : undefined);
            return <tr key={a.id}><td>{a.code}</td><td><Env value={a.environment} /></td>
              <td className={b ? 'next-cell' : 'cfg-ok'}>{b ? BLOCKERS[b] ?? b : a.trading_permission === 'TRADING' ? 'Ready to trade' : 'Ready for data (read only)'}</td>
              <td>{b && <button type="button" onClick={() => navigate('accounts', a.id)}>Fix it →</button>}</td></tr>; })}</tbody></table>}
    </section>
    <section className="cfg-panel cfg-next">
      <button type="button" className="primary" onClick={() => navigate('brokers')}>Open Connectivity →</button>
      <span className="cfg-note">{data.accounts.length} account(s) · {data.connections.length} server/API record(s). Add, log in and check readiness there.</span>
    </section>
  </div>;
}

/* ---------- approvals ---------- */

export function Approvals({ me, roles, changed }: { me: string; roles: string[]; changed: () => void }) {
  const [items, setItems] = useState<Row[] | null>(null), [status, setStatus] = useState('PENDING'), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(''), [note, setNote] = useState<Record<string, string>>({}), [approvers, setApprovers] = useState(2);
  const canDecide = roles.includes('TRADING_OPS') || roles.includes('RISK_APPROVER');
  const load = async () => { try { const r = await api(`config/approvals${status ? '?status=' + status : ''}`); setItems(r.items); setApprovers(r.approvers ?? 2); setError(''); } catch (e) { setError((e as Error).message); } };
  const sole = approvers <= 1 && roles.includes('RISK_APPROVER');
  useEffect(() => { void load(); }, [status]);
  async function act(id: string, path: string, body?: Row) {
    setBusy(id); setError(''); setNotice('');
    try { const r = await api(`config/approvals/${id}/${path}`, 'POST', body); setNotice(`Change ${String(r.status).toLowerCase()}.`); await load(); changed(); }
    catch (e) { setError((e as Error).message); await load(); } finally { setBusy(''); }
  }
  return <div className="cfg-approvals">
    <p className="cfg-note"><b>Why approvals exist:</b> anything that can put money at risk on a LIVE account — a new LIVE server or account, a LIVE address, a LIVE password, turning a LIVE account back on — waits here until a second person with the Risk approver role approves it (four-eyes). It stops one person, or one stolen login, from pointing real money somewhere new. DEMO changes never wait. Passwords inside a request are encrypted and erased once it is decided.</p>
    {sole && <p className="cfg-warn">You are the only Risk approver, so nobody else can approve. Add a second user with the Risk approver role (Setup › Users) — or approve your own request below with a written reason: it is recorded as self-approved in the audit log and sent as a critical alert.</p>}
    <div className="cfg-toolbar"><Choice label="Show" value={status} options={[['PENDING', 'Waiting'], ['APPLIED', 'Applied'], ['REJECTED', 'Rejected'], ['FAILED', 'Failed'], ['WITHDRAWN', 'Withdrawn'], ['', 'All']]} onChange={setStatus} /></div>
    {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
    {!items ? <p className="cfg-note">Loading…</p> : items.length === 0 ? <p className="cfg-empty">{status === 'PENDING' ? 'Nothing is waiting for approval.' : 'No requests.'}</p> :
      <ul className="cfg-requests">{items.map(r => <li key={r.id} className="cfg-panel">
        <div className="cfg-request-head"><strong>{r.action.replace(/_/g, ' ').toLowerCase()}</strong><Status value={r.status} /></div>
        <p>{r.summary}</p>
        <small className="cfg-note">Asked by {r.requested_by} · {when(r.requested_at)}{r.reason ? ` · ${r.reason}` : ''}
          {r.decided_by ? ` · decided by ${r.decided_by} ${when(r.decided_at)}${r.decision_note ? ': ' + r.decision_note : ''}` : ''}</small>
        {r.status === 'PENDING' && <div className="cfg-actions">
          {r.requested_by === me && sole ? <><input aria-label={`Reason for ${r.id}`} placeholder="Why you approve your own LIVE change (required)" value={note[r.id] ?? ''} onChange={e => setNote({ ...note, [r.id]: e.target.value })} />
            <button type="button" className="primary" disabled={busy === r.id || (note[r.id] ?? '').trim().length < 8} onClick={() => void act(r.id, 'decision', { approve: true, note: note[r.id] ?? '' })}>Approve as the only approver</button>
            <button type="button" disabled={busy === r.id} onClick={() => void act(r.id, 'withdraw')}>Withdraw</button></>
            : r.requested_by === me ? <><span className="cfg-note">Waiting for a second person with the Risk approver role.</span>
            <button type="button" disabled={busy === r.id} onClick={() => void act(r.id, 'withdraw')}>Withdraw</button></>
            : canDecide ? <><input aria-label={`Note for ${r.id}`} placeholder="Note (optional)" value={note[r.id] ?? ''} onChange={e => setNote({ ...note, [r.id]: e.target.value })} />
              <button type="button" className="primary" disabled={busy === r.id} onClick={() => void act(r.id, 'decision', { approve: true, note: note[r.id] ?? '' })}>Approve and apply</button>
              <button type="button" className="danger" disabled={busy === r.id} onClick={() => void act(r.id, 'decision', { approve: false, note: note[r.id] ?? '' })}>Reject</button></>
            : <span className="cfg-note">Needs Trading operations or Risk approver.</span>}
        </div>}
      </li>)}</ul>}
  </div>;
}

/* ---------- reference data (1.10.0) ---------- */

const FEE_FIELDS: [string, string][] = [['commission_per_lot', 'Commission per lot'], ['commission_bps', 'Commission (bps of value)'], ['min_commission', 'Minimum commission'],
  ['exchange_fee_bps', 'Exchange fee (bps)'], ['regulatory_fee_bps', 'Regulatory fee (bps)'], ['stamp_bps_buy', 'Stamp duty on buys (bps)'], ['tax_on_charges_pct', 'Tax on charges (%)'],
  ['spread_markup_ticks', 'Spread mark-up (ticks)'], ['swap_long_per_lot', 'Swap long per lot per night'], ['swap_short_per_lot', 'Swap short per lot per night'],
  ['funding_bps_8h', 'Funding (bps per 8 h)'], ['borrow_bps_day', 'Borrowing (bps per day)']];

/** Markets and their closed days, corporate actions and versioned fee schedules — the reference data every market shares. */
export function ReferenceData({ roles }: { roles: string[] }) {
  const can = roles.includes('RISK_APPROVER') || roles.includes('ADMIN');
  const [tab, setTab] = useState<'markets' | 'holidays' | 'actions' | 'fees'>('markets');
  const [data, setData] = useState<Record<string, Row[]>>({}), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [draft, setDraft] = useState<Row>({});
  const load = async () => { try { const [m, h, c, f] = await Promise.all(['markets', 'holidays', 'corporate-actions', 'fee-schedules'].map(x => api(`trading/reference/${x}`)));
    setData({ markets: m.items, holidays: h.items, actions: c.items, fees: f.items }); setError(''); } catch (e) { setError((e as Error).message); } };
  useEffect(() => { void load(); }, []);
  useEffect(() => { setDraft({}); setNotice(''); }, [tab]);
  const post = async (path: string, body: Row) => { setError(''); try { await api(`trading/reference/${path}`, 'POST', body); setDraft({}); setNotice('Recorded.'); await load(); } catch (e) { setError((e as Error).message); } };
  const input = (k: string, label: string, extra: Row = {}) => <Field key={k} label={label}><input aria-label={label} value={draft[k] ?? ''} onChange={e => setDraft({ ...draft, [k]: e.target.value })} {...extra} /></Field>;
  const reason = <Field label="Reason (kept in the audit log)"><input aria-label="Reference reason" required minLength={5} value={draft.reason ?? ''} onChange={e => setDraft({ ...draft, reason: e.target.value })} /></Field>;
  const marketChoice = <Field label="Market"><Choice label="Holiday market" value={draft.market ?? ''} options={[['', 'Choose…'], ...(data.markets ?? []).map((m: Row) => [m.code, `${m.code} · ${m.name}`] as [string, string])]} onChange={v => setDraft({ ...draft, market: v })} /></Field>;
  return <div className="cfg-pane">
    <p className="cfg-note">Reference data read as it was on each day: contracts are versioned automatically on every change; closed days stop orders; splits back-adjust older prices; costs come from the fee schedule in force.</p>
    <div className="cfg-tabs" role="tablist">{([['markets', 'Markets'], ['holidays', 'Holidays'], ['actions', 'Corporate actions'], ['fees', 'Fee schedules']] as const).map(([k, l]) =>
      <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{l}</button>)}</div>
    {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
    {tab === 'markets' && <table className="cfg-table" aria-label="Markets"><thead><tr><th>Market</th><th>Name</th><th>Time zone</th><th>Session</th><th>Days</th><th>Note</th></tr></thead>
      <tbody>{(data.markets ?? []).map((m: Row) => <tr key={m.code}><td><code>{m.code}</code></td><td>{m.name}</td><td>{m.time_zone}</td><td>{m.open ? `${m.open.slice(0, 5)}–${m.close.slice(0, 5)}` : 'round the clock'}</td><td>{m.days.join(' ')}</td><td>{m.note}</td></tr>)}</tbody></table>}
    {tab === 'holidays' && <>{can && <form className="cfg-form cfg-panel" aria-label="Add holiday" onSubmit={e => { e.preventDefault(); void post('holidays', draft); }}>
        <div className="cfg-pair">{marketChoice}{input('day', 'Day', { type: 'date', required: true })}</div>
        <div className="cfg-pair">{input('name', 'Holiday name', { required: true, minLength: 2 })}{input('source', 'Source (circular, notice)', { required: true, minLength: 2 })}</div>
        {reason}<div className="cfg-actions"><button className="primary">Add closed day</button></div></form>}
      <table className="cfg-table" aria-label="Holidays"><thead><tr><th>Market</th><th>Day</th><th>Name</th><th>Source</th><th>By</th></tr></thead>
        <tbody>{(data.holidays ?? []).map((h: Row) => <tr key={h.market + h.day}><td>{h.market}</td><td>{h.day}</td><td>{h.name}</td><td>{h.source}</td><td>{h.recorded_by}</td></tr>)}</tbody></table>
      <p className="cfg-note">Indian exchanges also use the imported F&amp;O holiday calendar and the fixed national holidays.</p></>}
    {tab === 'actions' && <>{can && <form className="cfg-form cfg-panel" aria-label="Add corporate action" onSubmit={e => { e.preventDefault(); void post('corporate-actions', draft); }}>
        <div className="cfg-pair">{input('instrument_id', 'Instrument ID', { required: true })}<Field label="Kind"><Choice label="Corporate action kind" value={draft.kind ?? 'SPLIT'} options={[['SPLIT', 'Split'], ['BONUS', 'Bonus issue'], ['CONSOLIDATION', 'Consolidation'], ['DIVIDEND', 'Dividend']]} onChange={v => setDraft({ ...draft, kind: v })} /></Field>{input('ex_date', 'Ex-date', { type: 'date', required: true })}</div>
        {(draft.kind ?? 'SPLIT') === 'DIVIDEND' ? <div className="cfg-pair">{input('cash_amount', 'Cash per share', { inputMode: 'decimal' })}{input('currency', 'Currency')}</div>
          : <div className="cfg-pair">{input('ratio_new', 'New (for)', { inputMode: 'decimal' })}{input('ratio_old', 'Old', { inputMode: 'decimal' })}</div>}
        {input('source', 'Source', { required: true, minLength: 2 })}{reason}<div className="cfg-actions"><button className="primary">Record</button></div></form>}
      <table className="cfg-table" aria-label="Corporate actions"><thead><tr><th>Instrument</th><th>Kind</th><th>Ex-date</th><th>Terms</th><th>Source</th></tr></thead>
        <tbody>{(data.actions ?? []).map((c: Row) => <tr key={c.id}><td>{c.symbol}</td><td>{c.kind.toLowerCase()}</td><td>{c.ex_date}</td><td>{c.kind === 'DIVIDEND' ? `${c.cash_amount} ${c.currency ?? ''}` : `${c.ratio_new} for ${c.ratio_old}`}</td><td>{c.source}</td></tr>)}</tbody></table></>}
    {tab === 'fees' && <>{can && <form className="cfg-form cfg-panel" aria-label="Add fee schedule" onSubmit={e => { e.preventDefault();
        void post('fee-schedules', Object.fromEntries(Object.entries({ ...draft, triple_swap_weekday: draft.triple_swap_weekday ? Number(draft.triple_swap_weekday) : undefined } as Row).filter(([, v]) => v !== '' && v !== undefined))); }}>
        <p className="cfg-note">A schedule is never edited: add a new one with a later "valid from". The most specific schedule in force applies: instrument, then asset class on the server, then the server, then the asset class.</p>
        <div className="cfg-pair">{input('name', 'Schedule name', { required: true, minLength: 2 })}{input('currency', 'Currency', { required: true })}{input('valid_from', 'Valid from', { type: 'date', required: true })}{input('valid_to', 'Valid to (blank: open)', { type: 'date' })}</div>
        <div className="cfg-pair">{input('connection_id', 'Server (connection ID)')}{input('asset_class', 'Asset class (FX, OPTION…)')}{input('instrument_id', 'Instrument ID')}{input('triple_swap_weekday', 'Triple swap day (1 Mon … 7 Sun)', { type: 'number', min: 1, max: 7 })}</div>
        <div className="cfg-grid">{FEE_FIELDS.map(([k, l]) => input(k, l, { inputMode: 'decimal' }))}</div>
        {reason}<div className="cfg-actions"><button className="primary">Add schedule</button></div></form>}
      <table className="cfg-table" aria-label="Fee schedules"><thead><tr><th>Name</th><th>Applies to</th><th>Valid</th><th>Commission</th><th>Fees</th><th>Swap long / short</th></tr></thead>
        <tbody>{(data.fees ?? []).map((f: Row) => <tr key={f.id}><td>{f.name}</td><td>{[f.instrument_id && 'instrument', f.asset_class, f.connection_id && 'server'].filter(Boolean).join(' · ')}</td>
          <td>{f.valid_from} → {f.valid_to ?? 'open'}</td><td>{Number(f.commission_per_lot) ? `${f.commission_per_lot}/lot` : ''}{Number(f.commission_bps) ? ` ${f.commission_bps} bps` : ''} {f.currency}</td>
          <td>{['exchange_fee_bps', 'regulatory_fee_bps', 'stamp_bps_buy'].filter(k => Number(f[k])).map(k => `${k.split('_')[0]} ${f[k]} bps`).join(', ') || '–'}</td>
          <td>{f.swap_long_per_lot} / {f.swap_short_per_lot}{f.triple_swap_weekday ? ` (×3 day ${f.triple_swap_weekday})` : ''}</td></tr>)}</tbody></table></>}
  </div>;
}

/* ---------- provider capabilities (1.9.0) ---------- */

/** What each broker adapter declares it supports — the same declaration the conformance kit tests. */
export function Capabilities() {
  const [items, setItems] = useState<Row[] | null>(null), [error, setError] = useState('');
  useEffect(() => { api('trading/adapters').then(r => setItems(r.items)).catch(e => setError((e as Error).message)); }, []);
  if (error) return <p role="alert" className="cfg-error">{error}</p>;
  if (!items) return <p className="cfg-note">Loading…</p>;
  const yes = (b: boolean) => b ? 'yes' : 'no';
  const rows: [string, (c: Row) => string][] = [['Orders', c => c.orders.toLowerCase()], ['Market data', c => yes(c.market_data)], ['Environments', c => c.environments.join(', ')],
    ['Asset classes', c => c.asset_classes.join(', ')], ['Order types', c => c.order_types.join(', ') || '–'], ['Time in force', c => c.time_in_force.join(', ') || '–'],
    ['Amend at the broker', c => c.native_modify ? c.modify_fields.map((f: string) => f.replace('_', ' ')).join(', ') : 'no'], ['Partial fills', c => yes(c.partial_fills)],
    ['Stops attached', c => yes(c.attached_stops)], ['Position model', c => c.position_model], ['Order book depth', c => c.depth_levels ? `${c.depth_levels} levels` : 'not streamed'],
    ['Found by client ID after a lost answer', c => c.status_by_client_id ? c.client_id : 'no'], ['Statements', c => c.statements], ['Order rate', c => c.order_rate],
    ['Exchange rate', c => c.exchange_rate], ['Regulatory', c => c.regulatory.join('; ') || '–']];
  return <div className="cfg-pane">
    <p className="cfg-note">Every broker connection goes through one contract: the same operations and the same three failure kinds (not sent, refused, outcome unknown). Each adapter declares what it supports; a new provider joins by passing the conformance kit.</p>
    <table className="cfg-table" aria-label="Provider capabilities"><thead><tr><th />{items.map(c => <th key={c.name}><code>{c.name}</code></th>)}</tr></thead>
      <tbody>{rows.map(([label, fn]) => <tr key={label}><th scope="row">{label}</th>{items.map(c => <td key={c.name}>{fn(c)}</td>)}</tr>)}</tbody></table>
    <ul className="cfg-note">{items.map(c => <li key={c.name}><code>{c.name}</code>: {c.description}.</li>)}</ul>
  </div>;
}

/* ---------- evidence register (1.5.0) ---------- */

const EVIDENCE_KINDS: [string, string][] = [['TEST', 'Test run'], ['DRILL', 'Failure drill'], ['DEMO_RUN', 'DEMO run'], ['LIVE_RUN', 'LIVE run'],
  ['REVIEW', 'Review'], ['SCREENSHOT', 'Screenshot'], ['DOCUMENT', 'Document']];

/** What each readiness claim rests on: recorded proof per gap ID, insert-only, withdrawn by a new record, with expiry. */
export function Evidence({ roles }: { roles: string[] }) {
  const can = roles.includes('RISK_APPROVER') || roles.includes('ADMIN');
  const today = new Date().toISOString().slice(0, 10);
  const blank = { claim: '', gap_ids: '', kind: 'TEST', environment: 'NONE', artifact: '', commit_sha: '', observed_on: today, valid_until: '', note: '' };
  const [items, setItems] = useState<Row[] | null>(null), [summary, setSummary] = useState<Row[]>([]), [gap, setGap] = useState('');
  const [draft, setDraft] = useState<Row | null>(null), [why, setWhy] = useState<Record<string, string>>({}), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const load = async () => {
    try { const [l, s] = await Promise.all([api(`governance/evidence${gap ? '?gap=' + encodeURIComponent(gap) : ''}`), api('governance/evidence/summary')]);
      setItems(l.items); setSummary(s.items); setError(''); } catch (e) { setError((e as Error).message); } };
  useEffect(() => { void load(); }, [gap]);
  async function save(e: FormEvent) {
    e.preventDefault(); if (!draft) return; setError(''); setNotice('');
    try { await api('governance/evidence', 'POST', { ...draft, gap_ids: String(draft.gap_ids).split(/[\s,]+/).filter(Boolean).map((g: string) => g.toUpperCase()),
      valid_until: draft.valid_until || null }); setDraft(null); setNotice('Evidence recorded.'); await load(); }
    catch (err) { setError((err as Error).message); }
  }
  async function withdraw(id: string) {
    setError(''); setNotice('');
    try { await api(`governance/evidence/${id}/withdraw`, 'POST', { reason: why[id] ?? '' }); setNotice('Withdrawn: a withdrawal record was added.'); await load(); }
    catch (err) { setError((err as Error).message); }
  }
  return <div className="cfg-evidence">
    <p className="cfg-note"><b>Why evidence is recorded:</b> readiness for DEMO and LIVE rests on proof — a test run, a failure drill, a DEMO run, a review — not on someone saying so.
      Each record names the gap IDs it covers (Gap register), where the proof is and until when it counts. Records are never edited: a mistake is withdrawn by a new record.</p>
    {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
    <section className="cfg-panel" aria-label="Evidence per gap"><h3>Per gap ID</h3>
      {summary.length === 0 ? <p className="cfg-empty">No evidence recorded yet.</p> :
        <table className="cfg-table compact"><thead><tr><th>Gap</th><th>Current</th><th>Expired</th><th>Withdrawn</th><th>Latest</th></tr></thead><tbody>
          {summary.map(g => <tr key={g.gap_id}><td><button type="button" className="cfg-link" onClick={() => setGap(g.gap_id)}>{g.gap_id}</button></td>
            <td>{g.current ? g.current : <span className="cfg-pill warn">0</span>}</td><td>{g.expired}</td><td>{g.withdrawn}</td><td>{g.latest ?? '–'}</td></tr>)}</tbody></table>}
    </section>
    <div className="cfg-toolbar">{gap && <button type="button" onClick={() => setGap('')}>All gaps (showing {gap})</button>}
      {can && !draft && <button type="button" className="primary" onClick={() => setDraft({ ...blank, gap_ids: gap })}>Record evidence</button>}
      {!can && <span className="cfg-note">Recording evidence needs the Risk approver or Administrator role.</span>}</div>
    {draft && <form className="cfg-form cfg-panel" aria-label="Record evidence" onSubmit={save}>
      <Field label="Claim" hint="What this proves, in one sentence"><input aria-label="Evidence claim" required minLength={5} maxLength={500} value={draft.claim} onChange={e => setDraft({ ...draft, claim: e.target.value })} /></Field>
      <div className="cfg-pair"><Field label="Gap IDs" hint="e.g. C-05 PS-4"><input aria-label="Evidence gap IDs" value={draft.gap_ids} onChange={e => setDraft({ ...draft, gap_ids: e.target.value })} /></Field>
        <Field label="Kind"><Choice label="Evidence kind" value={draft.kind} options={EVIDENCE_KINDS} onChange={v => setDraft({ ...draft, kind: v })} /></Field>
        <Field label="Environment"><Choice label="Evidence environment" value={draft.environment} options={[['NONE', 'None'], ['PAPER', 'Paper'], ['DEMO', 'DEMO'], ['LIVE', 'LIVE']]} onChange={v => setDraft({ ...draft, environment: v })} /></Field></div>
      <div className="cfg-pair"><Field label="Where the proof is" hint="Link, file or run reference — never a password"><input aria-label="Evidence artifact" maxLength={1000} value={draft.artifact} onChange={e => setDraft({ ...draft, artifact: e.target.value })} /></Field>
        <Field label="Commit" hint="Release commit it applies to"><input aria-label="Evidence commit" pattern="[0-9a-f]{7,40}" value={draft.commit_sha} onChange={e => setDraft({ ...draft, commit_sha: e.target.value.trim().toLowerCase() })} /></Field></div>
      <div className="cfg-pair"><Field label="Observed on"><input aria-label="Evidence observed on" type="date" required value={draft.observed_on} onChange={e => setDraft({ ...draft, observed_on: e.target.value })} /></Field>
        <Field label="Valid until" hint="Blank: no expiry"><input aria-label="Evidence valid until" type="date" value={draft.valid_until} onChange={e => setDraft({ ...draft, valid_until: e.target.value })} /></Field></div>
      <Field label="Note"><input aria-label="Evidence note" maxLength={1000} value={draft.note} onChange={e => setDraft({ ...draft, note: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Record</button><button type="button" onClick={() => setDraft(null)}>Cancel</button></div></form>}
    {!items ? <p className="cfg-note">Loading…</p> : items.length === 0 ? <p className="cfg-empty">No records.</p> :
      <table className="cfg-table" aria-label="Evidence records"><thead><tr><th>Status</th><th>Claim</th><th>Gaps</th><th>Kind</th><th>Observed</th><th>Valid until</th><th>Proof</th><th>By</th><th /></tr></thead><tbody>
        {items.map(r => <tr key={r.id}><td><Status value={r.status} /></td><td>{r.claim}{r.note ? <small className="cfg-note"> · {r.note}</small> : null}</td><td>{(r.gap_ids ?? []).join(', ')}</td>
          <td>{r.kind.replace('_', ' ').toLowerCase()}{r.environment !== 'NONE' ? ` · ${r.environment}` : ''}</td><td>{r.observed_on}</td><td>{r.valid_until ?? '–'}</td>
          <td>{r.artifact ? <code>{r.artifact}</code> : '–'}{r.commit_sha ? <small> · {r.commit_sha}</small> : null}</td><td>{r.verified_by}</td>
          <td>{can && ['CURRENT', 'EXPIRED'].includes(r.status) && <span className="cfg-actions"><input aria-label={`Withdraw reason ${r.id}`} placeholder="Why withdraw" value={why[r.id] ?? ''} onChange={e => setWhy({ ...why, [r.id]: e.target.value })} />
            <button type="button" disabled={(why[r.id] ?? '').trim().length < 5} onClick={() => void withdraw(r.id)}>Withdraw</button></span>}</td></tr>)}</tbody></table>}
  </div>;
}

/* ---------- policies ---------- */

export function Policies({ roles, changed }: { roles: string[]; changed: () => void }) {
  const [items, setItems] = useState<Row[] | null>(null), [edit, setEdit] = useState<Row | null>(null), [error, setError] = useState('');
  const can = roles.includes('RISK_APPROVER');
  const load = async () => { try { setItems((await api('config/policies')).items); } catch (e) { setError((e as Error).message); } };
  useEffect(() => { void load(); }, []);
  async function save(e: FormEvent) {
    e.preventDefault(); if (!edit) return; setError('');
    try { await api(`config/policies/${edit.key}`, 'PUT', { value: edit.kind === 'bool' ? edit.value === true || edit.value === 'true' : edit.kind === 'object' ? edit.value : Number(edit.value), version: edit.version, reason: edit.reason ?? '' });
      setEdit(null); await load(); changed(); }
    catch (err) { setError((err as Error).message); }
  }
  const names: Row = { four_eyes_live_changes: 'Four-eyes on LIVE changes', reauth_minutes: 'Password re-entry valid for (minutes)', expiry_warning_days: 'Warn before expiry (days)', india_account_scope: 'Indian account scope (whose accounts may trade)' };
  return <section className="cfg-panel cfg-policies">
    <h3>Policies</h3>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    <table className="cfg-table compact"><tbody>{items?.map(p => <tr key={p.key}>
      <td><strong>{names[p.key] ?? p.key}</strong><br /><small className="cfg-note">{p.description}</small></td>
      <td>{p.kind === 'bool' ? (p.value ? 'On' : <span className="cfg-pill warn">Off</span>) : p.kind === 'object' ? Object.entries(p.value ?? {}).filter(([, v]) => v !== '').map(([k, v]) => `${k}: ${v}`).join(' · ') : String(p.value)}</td>
      <td><small className="cfg-note">{p.updated_by} · {when(p.updated_at)}</small></td>
      <td>{can && <button type="button" onClick={() => setEdit({ ...p, reason: '' })}>Change…</button>}</td></tr>)}</tbody></table>
    {!can && <p className="cfg-note">Changing a policy needs the Risk approver role.</p>}
    {edit && <form className="cfg-form" onSubmit={save}>
      <h4>{names[edit.key] ?? edit.key}</h4>
      {edit.kind === 'bool' ? <Field label="Value"><Choice label="Value" value={String(edit.value)} options={[['true', 'On'], ['false', 'Off']]} onChange={v => setEdit({ ...edit, value: v === 'true' })} /></Field>
        : edit.key === 'india_account_scope' ? <>
          <Field label="Scope"><Choice label="Scope" value={edit.value.mode} options={[['OWN_ONLY', 'Own and firm accounts only'], ['OWN_AND_FAMILY', 'Own, firm and family accounts'], ['CLIENTS_REGISTERED', 'Clients too (registered firm)']]}
            onChange={v => setEdit({ ...edit, value: { ...edit.value, mode: v } })} /></Field>
          <Field label="Registration type"><Choice label="Registration type" value={edit.value.registration_type ?? ''} options={[['', '—'], ['RA', 'Research analyst (RA)'], ['IA', 'Investment adviser (IA)'], ['PMS', 'Portfolio manager (PMS)'], ['BROKER_ALGO_PROVIDER', 'Broker-empanelled algo provider'], ['STOCK_BROKER', 'Stock broker'], ['OTHER', 'Other']]}
            onChange={v => setEdit({ ...edit, value: { ...edit.value, registration_type: v } })} /></Field>
          <Field label="Registration number"><input aria-label="Registration number" value={edit.value.registration_number ?? ''} onChange={e => setEdit({ ...edit, value: { ...edit.value, registration_number: e.target.value } })} /></Field></>
        : <Field label="Value"><input aria-label="Value" type="number" value={edit.value} onChange={e => setEdit({ ...edit, value: e.target.value })} /></Field>}
      <Field label="Reason (recorded in audit log)"><input aria-label="Policy reason" required minLength={5} maxLength={500} value={edit.reason} onChange={e => setEdit({ ...edit, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Save policy</button><button type="button" onClick={() => setEdit(null)}>Cancel</button></div>
    </form>}
  </section>;
}

/* ---------- alerts ---------- */

const EVENTS: [string, string][] = [['LIVE_CHANGE', 'LIVE changes'], ['APPROVAL_NEEDED', 'Approval needed'], ['ORDER_SENDING', 'Order sending switched'],
  ['LOGIN_FAILED', 'Connection or login failed'], ['ROUTE_FALLBACK', 'Moved to another address'], ['EXPIRY', 'Account or mandate expiring'],
  ['MARKET_DATA', 'Market data: outage, quality or feed switch'], ['DATA_INTEGRITY', 'Data integrity: file check, backup or disk'],
  ['INTEL_RULE', 'Market intelligence rule fired'], ['KILL_SWITCH', 'Kill switch engaged (by a person or a loss limit)'], ['TRADING', 'Orders: refused, unknown outcome, filled'], ['RISK', 'Risk: warnings, breaches, trading states, playbook steps and approvals']];

export function Alerts({ canEdit }: { canEdit: boolean }) {
  const [channels, setChannels] = useState<Row[] | null>(null), [outbox, setOutbox] = useState<Row[]>([]), [edit, setEdit] = useState<Row | null>(null);
  const [error, setError] = useState(''), [notice, setNotice] = useState('');
  const load = async () => { try { setChannels((await api('config/alerts/channels')).items); setOutbox((await api('config/alerts/outbox')).items); } catch (e) { setError((e as Error).message); } };
  useEffect(() => { void load(); }, []);
  async function save(e: FormEvent) {
    e.preventDefault(); if (!edit) return; setError('');
    const body: Row = { kind: edit.kind, name: edit.name, target: edit.target, events: edit.events, status: edit.status ?? 'ACTIVE', ...(edit.secret ? { secret: edit.secret } : {}) };
    try { if (edit.id) await api(`config/alerts/channels/${edit.id}`, 'PUT', { ...body, version: edit.version }); else await api('config/alerts/channels', 'POST', body);
      setEdit(null); setNotice('Channel saved.'); await load(); }
    catch (err) { setError((err as Error).message); }
  }
  async function test(id: string) { try { await api(`config/alerts/channels/${id}/test`, 'POST'); setNotice('Test queued; it is sent within about 15 seconds.'); window.setTimeout(() => void load(), 16_000); } catch (e) { setError((e as Error).message); } }
  async function remove(id: string) { if (!window.confirm('Delete this alert channel?')) return; try { await api(`config/alerts/channels/${id}`, 'DELETE'); await load(); } catch (e) { setError((e as Error).message); } }
  const targetLabel = (kind: string) => kind === 'EMAIL' ? 'E-mail address' : kind === 'TELEGRAM' ? 'Telegram chat ID or @channel' : 'Webhook URL (https)';
  return <div className="cfg-alerts">
    <p className="cfg-note">Alerts are queued in the same transaction as the change that causes them and retried up to 5 times. E-mail needs the server's SMTP settings (COREI_SMTP_*); Telegram needs a bot token.</p>
    {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
    <div className="cfg-toolbar">{canEdit && <button className="primary" onClick={() => setEdit({ kind: 'TELEGRAM', name: '', target: '', events: EVENTS.map(e => e[0]), status: 'ACTIVE' })}>New channel</button>}</div>
    {channels && channels.length === 0 && <p className="cfg-empty">No alert channels yet.</p>}
    {channels && channels.length > 0 && <table className="cfg-table"><thead><tr><th>Name</th><th>Kind</th><th>Target</th><th>Events</th><th>Last sent</th><th>Status</th><th /></tr></thead><tbody>
      {channels.map(c => <tr key={c.id}><td>{c.name}</td><td>{c.kind}</td><td>{c.target}</td><td>{c.events.length}</td><td>{when(c.last_sent_at)}{c.failed_count ? <> <span className="cfg-pill warn">{c.failed_count} failed</span></> : null}</td>
        <td><Status value={c.status} /></td><td className="cfg-row-actions">{canEdit && <><button type="button" onClick={() => void test(c.id)}>Test</button>
          <button type="button" onClick={() => setEdit({ ...c, secret: '' })}>Edit</button><button type="button" onClick={() => void remove(c.id)}>✕</button></>}</td></tr>)}</tbody></table>}
    <h3>Recent alerts</h3>
    <table className="cfg-table compact"><thead><tr><th>Time</th><th>Event</th><th>Title</th><th>Channel</th><th>Status</th><th>About</th></tr></thead><tbody>
      {outbox.map(o => <tr key={o.id}><td>{when(o.created_at)}</td><td>{o.event}</td><td>{o.title}</td><td>{o.channel ?? (o.status === 'SKIPPED' ? 'no channel' : '—')}</td>
        <td>{o.status}{o.last_error ? <small className="cfg-note" title={o.last_error}> · {o.last_error.slice(0, 60)}</small> : null}</td>
        <td>{hasRef(o.refs) ? <button type="button" onClick={() => openRef(o.refs, o.title)}>Open {o.refs.order_id ? 'order' : o.refs.run_id ? 'run' : o.refs.deployment_id ? 'deployment' : 'plan'} ↗</button>
          : o.refs?.symbol ?? '—'}</td></tr>)}
      {!outbox.length && <tr><td colSpan={6} className="cfg-note">No alerts yet.</td></tr>}</tbody></table>
    {edit && <FloatingWindow storageKey="corei-os-mini.alert-window.v1" title={edit.id ? `Alert channel · ${edit.name}` : 'New alert channel'} onClose={() => setEdit(null)}
      footer={<div className="cfg-actions"><button className="primary" form="cfg-alert-form">Save channel</button></div>}>
      <form id="cfg-alert-form" className="cfg-form" onSubmit={save}>
        <Field label="Kind"><Choice label="Kind" value={edit.kind} options={[['TELEGRAM', 'Telegram'], ['EMAIL', 'E-mail'], ['WEBHOOK', 'Webhook']]} onChange={v => setEdit({ ...edit, kind: v })} /></Field>
        <Field label="Name"><input aria-label="Channel name" required maxLength={120} value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
        <Field label={targetLabel(edit.kind)}><input aria-label="Target" required maxLength={500} value={edit.target} onChange={e => setEdit({ ...edit, target: e.target.value })} /></Field>
        {edit.kind !== 'EMAIL' && <Field label={edit.kind === 'TELEGRAM' ? 'Bot token' : 'Signing secret (optional)'} hint={edit.has_secret ? 'Saved; leave empty to keep it' : 'Stored encrypted; never shown again'}>
          <input aria-label="Channel secret" type="password" autoComplete="new-password" value={edit.secret ?? ''} onChange={e => setEdit({ ...edit, secret: e.target.value })} /></Field>}
        <Field label="Send these events"><div className="cfg-checks">{EVENTS.map(([k, l]) => <label key={k}><input type="checkbox" checked={edit.events.includes(k)}
          onChange={e => setEdit({ ...edit, events: e.target.checked ? [...edit.events, k] : edit.events.filter((x: string) => x !== k) })} /> {l}</label>)}</div></Field>
        <Field label="Status"><Choice label="Channel status" value={edit.status ?? 'ACTIVE'} options={['ACTIVE', 'INACTIVE']} onChange={v => setEdit({ ...edit, status: v })} /></Field>
        {error && <p role="alert" className="cfg-error">{error}</p>}
      </form>
    </FloatingWindow>}
  </div>;
}

/* ---------- CSV import ---------- */

export function ImportAccounts({ close, done }: { close: () => void; done: () => void }) {
  const [text, setText] = useState(''), [result, setResult] = useState<Row | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  async function run(dryRun: boolean) {
    setBusy(true); setError('');
    try { const r = await api('config/accounts/import', 'POST', { csv: text, dry_run: dryRun }); setResult(r); if (r.applied) done(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <FloatingWindow storageKey="corei-os-mini.import-window.v1" width={760} title="Import accounts from CSV" subtitle="Checked first; applied all-or-nothing"
    onClose={close} footer={<div className="cfg-actions">
      <button type="button" disabled={busy || !text} onClick={() => void run(true)}>Check</button>
      <button type="button" className="primary" disabled={busy || !result?.ok || result?.dry_run === false} onClick={() => void run(false)}>Import {result?.counts?.ok ?? ''} accounts</button></div>}>
    <div className="cfg-form">
      <p className="cfg-note">Columns (first line): connection_code, code, name, external_account_id, base_currency, and optionally holder_name, trading_permission,
        relationship, mandate_reference, mandate_expires_on, margin_mode, expires_on, groups (codes separated by |). Passwords are never imported from files; add them per account.</p>
      <label className="cfg-filebutton">Choose CSV file…<input type="file" accept=".csv,text/csv" onChange={async e => { const f = e.target.files?.[0]; if (f) { setText(await f.text()); setResult(null); } }} /></label>
      <Field label="CSV"><textarea aria-label="CSV" rows={8} value={text} onChange={e => { setText(e.target.value); setResult(null); }} spellCheck={false} /></Field>
      {error && <p role="alert" className="cfg-error">{error}</p>}
      {result && <><p className={result.ok ? 'cfg-ok' : 'cfg-error'} role="status">{result.applied ? `Imported ${result.counts.ok} accounts.` : result.ok ? `All ${result.counts.ok} rows are valid. Choose Import to add them.` : `${result.counts.error} row(s) have problems. Nothing was imported.`}</p>
        <table className="cfg-table compact"><thead><tr><th>Line</th><th>Account ID</th><th>Result</th></tr></thead><tbody>
          {result.rows.map((r: Row) => <tr key={r.line}><td>{r.line}</td><td>{r.code}</td><td>{r.status === 'OK' ? <span className="cfg-pill ok">OK</span> : <span className="cfg-error">{r.message}</span>}</td></tr>)}</tbody></table></>}
    </div>
  </FloatingWindow>;
}

/* ---------- re-authentication ---------- */

export function ReauthDialog({ done }: { done: (ok: boolean) => void }) {
  const [password, setPassword] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [code, setCode] = useState(''), [askCode, setAskCode] = useState(false), [byChannel, setByChannel] = useState(false), [sent, setSent] = useState('');
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try { await api('operator/reauth', 'POST', { password, ...(askCode || byChannel ? { code } : {}) }); setPassword(''); setCode(''); done(true); }
    catch (err) {
      if (needsCode(err)) setAskCode(true);
      if ((err as { detail?: { code?: string } })?.detail?.code === 'STEP_UP_CODE_REQUIRED') setByChannel(true);   // 1.43.0: no authenticator yet
      setError((err as Error).message);
    } finally { setBusy(false); }
  }
  async function sendCode() {
    setError('');
    try { const r = await api('operator/reauth/code', 'POST'); setSent(`Code sent to ${(r.sent ?? []).join(', ')}.`); } catch (err) { setError((err as Error).message); }
  }
  return <div className="cfg-modal" role="dialog" aria-modal="true" aria-label="Confirm with your password">
    <form className="cfg-form cfg-modal-box" onSubmit={submit}>
      <h3>Confirm it is you</h3>
      <p className="cfg-note">This action changes passwords, order sending, approvals, policies or installs a software update. Enter your COREI password to continue.
        It is then not asked again for a while: 5 minutes in Production, 60 in Development (Settings › Policies: reauth_minutes, reauth_minutes_development; 0 switches it off in Development).</p>
      <Field label="Your password"><input aria-label="Your password" type="password" autoComplete="current-password" autoFocus required value={password} onChange={e => setPassword(e.target.value)} /></Field>
      {askCode && <Field label="Authenticator code"><input aria-label="Authenticator code" required inputMode="numeric" autoComplete="one-time-code" value={code} onChange={e => setCode(e.target.value)} /></Field>}
      {byChannel && !askCode && <Field label="Code sent to your Telegram or e-mail"><input aria-label="Step-up code" required inputMode="numeric" autoComplete="one-time-code" value={code} onChange={e => setCode(e.target.value)} />
        <button type="button" onClick={() => void sendCode()}>Send code</button>{sent && <small> {sent}</small>}</Field>}
      {error && <p role="alert" className="cfg-error">{error}</p>}
      <div className="cfg-actions"><button className="primary" disabled={busy}>Confirm</button><button type="button" onClick={() => done(false)}>Cancel</button></div>
    </form>
  </div>;
}

/* ---------- daily broker login (Upstox) ---------- */

export function BrokerLogin({ account, canEdit, reload }: { account: Row; canEdit: boolean; reload: () => void }) {
  const [totp, setTotp] = useState(''), [pin, setPin] = useState(''), [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  const expires = account.session_token_expires_at, valid = expires && new Date(expires) > new Date();
  async function start() {
    setError(''); try { const { authorize_url } = await api(`config/accounts/${account.id}/broker-login/start`, 'POST'); window.location.assign(authorize_url); }
    catch (e) { setError((e as Error).message); }
  }
  async function withTotp(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try { const r = await api(`config/accounts/${account.id}/broker-login/totp`, 'POST', { totp, pin }); setTotp(''); setPin(''); setNotice(`Logged in until ${when(r.expires_at)}.`); reload(); }
    catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  return <section className="cfg-credential">
    <h3>Today's broker login</h3>
    <p className="cfg-note">{valid ? <>Logged in · valid until {when(expires)}.</> : <>Not logged in today. The broker requires the account holder's 2FA every trading day (SEBI framework); the token expires at 03:30 IST.</>}</p>
    {canEdit && <>
      <div className="cfg-actions"><button type="button" className="primary" onClick={() => void start()}>Log in with the broker…</button>
        <small className="cfg-note">Opens the broker's login page; you return here when done.</small></div>
      <details className="cfg-more"><summary>Log in with authenticator code and PIN instead</summary>
        <form className="cfg-form" onSubmit={withTotp} autoComplete="off">
          <div className="cfg-pair"><Field label="Authenticator code"><input aria-label="Authenticator code" inputMode="numeric" pattern="\d{6}" required value={totp} onChange={e => setTotp(e.target.value)} /></Field>
            <Field label="PIN"><input aria-label="PIN" type="password" inputMode="numeric" pattern="\d{6}" required value={pin} onChange={e => setPin(e.target.value)} /></Field></div>
          <div className="cfg-actions"><button disabled={busy}>Log in</button><small className="cfg-note">Neither is stored.</small></div>
        </form></details></>}
    {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
  </section>;
}

/* ---------- symbol specifications and order check ---------- */

export function SymbolSpecs({ account, canEdit, refresh = 0 }: { account: Row; canEdit: boolean; refresh?: number }) {
  const [filter, setFilter] = useState('');
  const [items, setItems] = useState<Row[] | null>(null), [form, setForm] = useState<Row | null>(null), [check, setCheck] = useState<Row>({ broker_symbol: '', side: 'BUY', volume: '' });
  const [result, setResult] = useState<Row | null>(null), [error, setError] = useState('');
  const load = async () => { try { setItems((await api(`config/accounts/${account.id}/symbol-specs`)).items); } catch (e) { setError((e as Error).message); } };
  useEffect(() => { void load(); }, [account.id, refresh]);
  const shown = (items ?? []).filter(s => !filter || s.broker_symbol.toLowerCase().includes(filter.toLowerCase()));
  async function add(e: FormEvent) {
    e.preventDefault(); if (!form) return; setError('');
    try { await api(`config/accounts/${account.id}/symbol-specs`, 'POST', { broker_symbol: form.broker_symbol, spec: { digits: Number(form.digits), volume_min: form.volume_min,
      volume_max: form.volume_max, volume_step: form.volume_step, filling_modes: form.filling_modes, stops_level_points: Number(form.stops_level_points || 0), trade_mode: form.trade_mode } });
      setForm(null); await load(); }
    catch (err) { setError((err as Error).message); }
  }
  async function run(e: FormEvent) {
    e.preventDefault(); setError('');
    try { setResult(await api(`config/accounts/${account.id}/order-check`, 'POST', { ...check, volume: String(check.volume) })); } catch (err) { setError((err as Error).message); }
  }
  const set = (k: string, v: unknown) => setForm({ ...form, [k]: v });
  return <details className="cfg-more cfg-specs"><summary>Broker's order limits on this account ({items?.length ?? 0} symbols)</summary>
    <p className="cfg-note">These are the <strong>broker's</strong> hard limits for each symbol on this account: the smallest lot it accepts, the increment, its maximum, the filling modes and the minimum stop distance. They are <strong>not your trade size</strong>. The size of each order is flexible and decided per order by the strategy, signal strength and portfolio risk; COREI only checks that the chosen size is one the broker will accept (for example rounding 0.137 lots to the broker's 0.01 step). The limits are read from the broker at login; until then they can be entered by hand.</p>
    {items && items.length > 12 && <input className="cfg-search" aria-label="Find symbol" placeholder={`Find among ${items.length} symbols`} value={filter} onChange={e => setFilter(e.target.value)} />}
    {shown.length > 0 && <table className="cfg-table compact"><thead><tr><th>Symbol</th><th>Lots (min / step / max)</th><th>Filling</th><th>Stops</th><th>Mode</th><th>Source</th></tr></thead><tbody>
      {shown.slice(0, 200).map(s => <tr key={s.broker_symbol}><td>{s.broker_symbol}</td><td>{s.spec.volume_min} / {s.spec.volume_step} / {s.spec.volume_max}</td><td>{s.spec.filling_modes?.join(', ')}</td>
        <td>{s.spec.stops_level_points ?? 0} pts</td><td>{s.spec.trade_mode ?? 'FULL'}</td><td>{s.source === 'BROKER' ? 'Broker' : 'Manual'} · {when(s.read_at)}</td></tr>)}</tbody></table>}
    {shown.length > 200 && <p className="cfg-note">Showing 200 of {shown.length}; type to narrow.</p>}
    {canEdit && !form && <button type="button" onClick={() => setForm({ broker_symbol: '', digits: 2, volume_min: '0.01', volume_step: '0.01', volume_max: '100', filling_modes: ['IOC'], stops_level_points: 0, trade_mode: 'FULL' })}>Enter the broker's limits for a symbol…</button>}
    {form && <form className="cfg-form" onSubmit={add}>
      <div className="cfg-pair"><Field label="Broker symbol"><input aria-label="Spec symbol" required value={form.broker_symbol} onChange={e => set('broker_symbol', e.target.value)} /></Field>
        <Field label="Price digits"><input aria-label="Spec digits" type="number" min={0} max={12} value={form.digits} onChange={e => set('digits', e.target.value)} /></Field></div>
      <div className="cfg-pair"><Field label="Broker accepts: smallest lot / increment / largest"><span className="cfg-address-edit"><input aria-label="Spec min" value={form.volume_min} onChange={e => set('volume_min', e.target.value)} />
        <input aria-label="Spec step" value={form.volume_step} onChange={e => set('volume_step', e.target.value)} /><input aria-label="Spec max" value={form.volume_max} onChange={e => set('volume_max', e.target.value)} /></span></Field>
        <Field label="Stops level (points)"><input aria-label="Spec stops" type="number" min={0} value={form.stops_level_points} onChange={e => set('stops_level_points', e.target.value)} /></Field></div>
      <Field label="Filling modes allowed"><div className="cfg-checks">{['FOK', 'IOC', 'RETURN'].map(m => <label key={m}><input type="checkbox" checked={form.filling_modes.includes(m)}
        onChange={e => set('filling_modes', e.target.checked ? [...form.filling_modes, m] : form.filling_modes.filter((x: string) => x !== m))} /> {m}</label>)}</div></Field>
      <Field label="Trade mode"><Choice label="Spec trade mode" value={form.trade_mode} options={['FULL', 'LONG_ONLY', 'SHORT_ONLY', 'CLOSE_ONLY', 'DISABLED']} onChange={v => set('trade_mode', v)} /></Field>
      <div className="cfg-actions"><button className="primary">Save rules</button><button type="button" onClick={() => setForm(null)}>Cancel</button></div>
    </form>}
    <form className="cfg-form cfg-order-check" onSubmit={run}>
      <strong>Would the broker accept this order? (nothing is sent)</strong>
      <div className="cfg-pair"><Field label="Symbol"><input aria-label="Check symbol" required value={check.broker_symbol} onChange={e => setCheck({ ...check, broker_symbol: e.target.value })} /></Field>
        <Field label="Side and lots"><span className="cfg-address-edit"><Choice label="Check side" value={check.side} options={['BUY', 'SELL']} onChange={v => setCheck({ ...check, side: v })} />
          <input aria-label="Check volume" required inputMode="decimal" value={check.volume} onChange={e => setCheck({ ...check, volume: e.target.value })} /></span></Field></div>
      <div className="cfg-actions"><button>Check</button></div>
      {result && (result.ok ? <p className="cfg-ok">The broker should accept this order{result.filling ? ` (filling ${result.filling})` : ''}.</p>
        : <ul className="cfg-warnings">{result.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>)}
    </form>
    {error && <p role="alert" className="cfg-error">{error}</p>}
  </details>;
}

/* ---------- read real data from the broker (MT5) ---------- */

export function BrokerRead({ account, canEdit, onRead, platform = 'MT5', inTree = false }: { account: Row; canEdit: boolean; onRead: () => void; platform?: string; inTree?: boolean }) {
  const [reads, setReads] = useState<Row[] | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const load = async () => { try { setReads((await api(`config/accounts/${account.id}/broker-reads`)).items); } catch (e) { setError((e as Error).message); } };
  useEffect(() => { void load(); }, [account.id]);
  async function read() {
    setBusy(true); setError('');
    try { await api(`config/accounts/${account.id}/read-from-broker`, 'POST', {}); await load(); onRead(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const last = reads?.[0];
  // FIX: the session login is optional and kept on the connection, so the check can always run.
  const hasPassword = platform === 'FIX' || Boolean(account.investor_credential_kind || account.master_credential_kind);
  return <section className="cfg-panel cfg-broker-read" aria-label="Read from broker">
    <header><strong>Real data from the broker</strong>
      {canEdit && <button type="button" className="primary" disabled={busy || !hasPassword} onClick={() => void read()}>{busy ? 'Logging in…' : 'Log in and read now'}</button>}</header>
    {platform === 'FIX' ? <p className="cfg-note">Logs on to the FIX session with its CompIDs (and session login, if saved on the connection), measures the venue's clock, then logs out. Nothing is traded.</p>
    : <p className="cfg-note">One read-only login {account.investor_credential_kind ? 'with the investor password' : 'with the master password (save an investor password to read without trading rights)'}.
      COREI stores the margin mode, leverage, group and stop-out, the server clock offset, the address that answered, and every symbol's broker limits. Nothing is traded.</p>}
    {!hasPassword && <p className="cfg-note">{inTree ? 'Save the account\'s password first: Open record › Credential.' : 'Save a password above first.'}</p>}
    {last && (last.connected
      ? <dl className="cfg-facts">
          <div><dt>Last read</dt><dd>{when(last.read_at)} by {last.requested_by}</dd></div>
          <div><dt>Answered</dt><dd>{last.host}:{last.port}{last.connect_ms != null ? ` · ${last.connect_ms} ms` : ''}</dd></div>
          <div><dt>Margin mode</dt><dd>{last.stored?.facts?.margin_mode ?? 'not reported'}</dd></div>
          <div><dt>Leverage</dt><dd>{last.stored?.facts?.leverage ? `1:${last.stored.facts.leverage}` : '—'}</dd></div>
          <div><dt>Group</dt><dd>{last.stored?.facts?.broker_group ?? '—'}</dd></div>
          <div><dt>Balance</dt><dd>{last.stored?.facts?.balance != null ? `${last.stored.facts.balance} ${last.stored.facts.currency ?? ''}` : '—'}</dd></div>
          <div><dt>Server clock</dt><dd>{last.server_time_offset_minutes != null ? `UTC${last.server_time_offset_minutes >= 0 ? '+' : '−'}${Math.abs(last.server_time_offset_minutes) / 60}h` : '—'}</dd></div>
          <div><dt>Symbols</dt><dd>{last.symbols_stored} stored of {last.symbols_available}{last.symbols_unmapped?.length ? ` · ${last.symbols_unmapped.length} need mapping` : ''}</dd></div>
        </dl>
      : <p role="status" className="cfg-error">Last login failed {when(last.read_at)}: {last.error}</p>)}
    {last && last.attempts?.length > 0 && <details className="cfg-more"><summary>Addresses tried ({last.attempts.length})</summary>
      <table className="cfg-table compact"><tbody>{last.attempts.map((a: Row, i: number) => <tr key={i}><td>{a.host}:{a.port}</td><td>{a.ok ? 'Logged in' : a.error}</td><td>{a.ms != null ? `${a.ms} ms` : ''}</td></tr>)}</tbody></table></details>}
    {reads && reads.length > 1 && <details className="cfg-more"><summary>Earlier reads ({reads.length - 1})</summary>
      <table className="cfg-table compact"><tbody>{reads.slice(1).map(r => <tr key={r.id}><td>{when(r.read_at)}</td><td>{r.requested_by}</td><td>{r.connected ? `${r.host} · ${r.symbols_stored} symbols` : r.error}</td></tr>)}</tbody></table></details>}
    {error && <p role="alert" className="cfg-error">{error}</p>}
  </section>;
}

/* ---------- routes: the account's ordered ways in, with automatic failover (DEC-69) ---------- */

const ROUTE_METHODS: [string, string][] = [['TERMINAL_BRIDGE', 'Terminal bridge (official MT5 terminal)'], ['DIRECT', 'Direct SDK'], ['TERMINAL_PUSH', 'Terminal push - COREI EA (optional)']];
const ROUTE_LOCATIONS: [string, string][] = [['WINDOWS_VPS', 'Windows VPS'], ['WINDOWS_PC', 'Windows PC (office/home)'], ['DOCKER', 'Docker on the COREI server'], ['COREI_SERVER', 'COREI server'], ['OTHER', 'Other']];
const methodName = (m: string) => ({ TERMINAL_BRIDGE: 'Terminal bridge', DIRECT: 'Direct SDK', TERMINAL_PUSH: 'EA push' } as Row)[m] ?? m;
const locationName = (l: string) => (ROUTE_LOCATIONS.find(x => x[0] === l) ?? [l, l])[1];
const ROUTE_BLANK: Row = { label: '', method: 'TERMINAL_BRIDGE', location: 'WINDOWS_VPS', host: '', port: 9443, fingerprint: '', priority: 10, enabled: true, notes: '', node_id: '' };

export function AccountRoutes({ account, canEdit, onChange }: { account: Row; canEdit: boolean; onChange?: () => void }) {
  const [data, setData] = useState<Row | null>(null), [edit, setEdit] = useState<Row | null>(null), [token, setToken] = useState<Row | null>(null);
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState('');
  const base = `config/accounts/${account.id}/routes`;
  const [nodes, setNodes] = useState<Row[]>([]);
  const load = async () => { try { setData(await api(base)); } catch (e) { setError((e as Error).message); } };
  useEffect(() => { void api('config/bridge-nodes').then(d => setNodes(d.items)).catch(() => setNodes([])); }, [account.id]);
  const useNode = async (n: Row) => {
    try { const r = await api(`config/bridge-nodes/${n.id}/attach`, 'POST', { account_ids: [account.id], priority: (routes.length + 1) * 10 });
      await done(r.added.length ? `Route through ${n.name} added.` : `${account.code} already uses ${n.name}.`); } catch (e) { fail(e); }
  };
  useEffect(() => { void load(); const t = window.setInterval(() => void load(), 20_000); return () => window.clearInterval(t); }, [account.id]);
  const routes: Row[] = data?.items ?? [];
  const done = async (message: string) => { setNotice(message); setError(''); await load(); onChange?.(); };
  const fail = (e: unknown) => { setError((e as Error).message); setNotice(''); };
  const body = (r: Row) => ({ label: r.label, method: r.method, location: r.location, host: r.host || null, port: r.port ? Number(r.port) : null,
    fingerprint: r.node_id ? null : r.fingerprint || null, priority: Number(r.priority), enabled: Boolean(r.enabled), notes: r.notes ?? '', node_id: r.node_id || null });
  async function save(e: FormEvent) {
    e.preventDefault(); if (!edit) return;
    try { if (edit.id) await api(`${base}/${edit.id}`, 'PUT', { ...body(edit), version: edit.version }); else await api(base, 'POST', body(edit));
      setEdit(null); await done('Route saved.'); } catch (err) { fail(err); }
  }
  async function remove(r: Row) {
    if (!window.confirm(`Delete route "${r.label}"? Its token is deleted with it.`)) return;
    try { await api(`${base}/${r.id}`, 'DELETE'); await done('Route deleted.'); } catch (e) { fail(e); }
  }
  // 1.19.1: switch the machine a route goes through without opening its editor (a broken node is visible and replaceable).
  async function switchNode(r: Row, nodeId: string) {
    const n = nodes.find(x => x.id === nodeId);
    try { await api(`${base}/${r.id}`, 'PUT', { ...body(r), node_id: nodeId, version: r.version }); await done(`${r.label} now goes through ${n?.name ?? 'the chosen node'}.`); }
    catch (e) { fail(e); }
  }
  async function toggle(r: Row) { try { await api(`${base}/${r.id}`, 'PUT', { ...body(r), enabled: !r.enabled, version: r.version }); await done(r.enabled ? 'Route switched off.' : 'Route switched on.'); } catch (e) { fail(e); } }
  async function move(r: Row, dir: -1 | 1) {
    const i = routes.findIndex(x => x.id === r.id), other = routes[i + dir]; if (!other) return;
    try {
      // Re-number so the order is explicit: 10, 20, 30… with the two swapped.
      const order = routes.map(x => x.id); [order[i], order[i + dir]] = [order[i + dir], order[i]];
      for (const [n, id] of order.entries()) { const x = routes.find(y => y.id === id)!; if (x.priority !== (n + 1) * 10) await api(`${base}/${id}`, 'PUT', { ...body(x), priority: (n + 1) * 10, version: x.version }); }
      await done('Order changed.');
    } catch (e) { fail(e); await load(); }
  }
  async function test(r: Row) {
    setBusy(r.id); setError(''); setNotice('');
    try { const res = await api(`config/accounts/${account.id}/read-from-broker`, 'POST', { route_id: r.id, max_symbols: 0 });
      if (res.connected) await done(`${r.label}: logged in${res.host ? ` (${res.host}${res.port ? ':' + res.port : ''})` : ''}.`); else { setError(`${r.label}: ${res.error ?? 'login failed'}`); await load(); } }
    catch (e) { fail(e); } finally { setBusy(''); }
  }
  async function saveToken(e: FormEvent) {
    e.preventDefault(); if (!token) return;
    try { await api(`${base}/${token.id}/token`, 'PUT', { token: token.value }); setToken(null); await done('Token saved (encrypted; it is not shown again).'); } catch (err) { fail(err); }
  }
  async function newToken(r: Row) {
    if (r.token_saved && !window.confirm('Issue a new push token? The EA keeps working only after you paste the new one.')) return;
    try { const res = await api(`${base}/${r.id}/new-token`, 'POST'); setToken({ ...r, issued: res.token }); await load(); } catch (e) { fail(e); }
  }
  const state = (r: Row) => r.active_since ? <span className="cfg-pill ok">In use</span>
    : !r.enabled ? <span className="cfg-pill off">Off</span>
    : r.needs_token && !r.token_saved ? <span className="cfg-pill warn">Token missing</span> : <span className="cfg-pill">Standby</span>;
  return <section className="cfg-panel cfg-routes" aria-label="Connection routes">
    <header><strong>Connection routes · failover</strong>
      {canEdit && nodes.filter(n => n.status !== 'DISABLED' && !routes.some(r => r.node_id === n.id)).map(n =>
        <button key={n.id} type="button" className={n.status === 'ACTIVE' ? 'primary' : undefined} title={`${n.mode === 'TUNNEL' ? 'Tunnel' : 'Direct'} · ${n.host ?? 'not enrolled yet'} · bridge ${n.bridge_version || '?'}${n.last_check?.error ? ` · ${n.last_check.error}` : ''}`}
          onClick={() => void useNode(n)}>Use bridge {n.name}{n.status !== 'ACTIVE' ? ` (${String(n.status).toLowerCase()})` : ''}</button>)}
      {canEdit && <button type="button" onClick={() => setEdit({ ...ROUTE_BLANK, priority: (routes.length + 1) * 10, node_id: nodes.find(n => n.status !== 'DISABLED')?.id ?? '' })}>Add route</button>}</header>
    {nodes.length === 0 && <p className="cfg-note">Tip: register a Windows machine once under <a href="#" onClick={e => { e.preventDefault(); goto('Configuration', 'bridges'); }}>Setup › Bridge nodes</a>
      (one code, nothing to copy); every account then uses it with one click, without entering fingerprints or tokens.</p>}
    <p className="cfg-note">COREI uses the first route that is on. If it fails {data?.switch_after_failures ?? 2} times in a row it moves to the next one
      (alert: route fallback) and goes back to the first after {Math.round((data?.failback_seconds ?? 300) / 60)} minutes at the next reconnect.
      {routes.length === 0 && ' No routes yet: the server\'s own method is used.'}</p>
    {routes.length > 0 && <div className="cfg-scroll"><table className="cfg-table compact cfg-routes-table"><thead><tr><th>#</th><th>Route</th><th>Address</th><th>State</th><th /></tr></thead><tbody>
      {routes.map((r, i) => <tr key={r.id}>
        <td>{i + 1}</td>
        <td><strong>{r.label}</strong><br /><small className="cfg-note">{methodName(r.method)} · {locationName(r.location)}{r.notes ? ` · ${r.notes}` : ''}</small></td>
        <td>{r.method === 'TERMINAL_BRIDGE' && r.node_id ? <span>{canEdit && nodes.length > 1
            ? <select aria-label={`Bridge node of ${r.label}`} value={r.node_id} onChange={e => void switchNode(r, e.target.value)}>
                {nodes.map(n => <option key={n.id} value={n.id} disabled={n.status === 'DISABLED'}>{n.name} · {String(n.status).toLowerCase()}</option>)}</select>
            : <>node <b>{r.node_name}</b></>}<br /><small className="cfg-note">{r.node_host ? `${r.node_host}:${r.node_port}` : 'not enrolled yet'} · {String(r.node_status).toLowerCase()}</small></span>
          : r.method === 'TERMINAL_BRIDGE' ? `${r.host}:${r.port}` : r.method === 'DIRECT' ? 'server addresses'
          : r.terminal ? <span title={`pushes: ${r.terminal.pushes} · from ${r.terminal.remote_ip ?? '?'}`}>EA {r.terminal.ea_version ?? '?'} · {r.terminal.login}@{r.terminal.server ?? '?'} · build {r.terminal.build ?? '?'}<br /><small className="cfg-note">last push {when(r.terminal.last_push_at)}</small></span>
          : <small className="cfg-note">EA not seen yet</small>}</td>
        <td>{state(r)}<br /><small className="cfg-note">{r.last_ok_at ? `OK ${when(r.last_ok_at)}` : 'never OK'}</small>
          {r.last_error && <><br /><small className="cfg-error-text" title={r.last_error}>{when(r.last_error_at)}: {String(r.last_error).slice(0, 70)}</small></>}</td>
        <td><div className="cfg-route-actions">
          <button type="button" disabled={busy === r.id || (r.needs_token && !r.token_saved)} onClick={() => void test(r)}>{busy === r.id ? 'Testing...' : 'Test'}</button>
          {canEdit && <>
            <button type="button" aria-label="Move up" title="Try earlier" disabled={i === 0} onClick={() => void move(r, -1)}>↑</button>
            <button type="button" aria-label="Move down" title="Try later" disabled={i === routes.length - 1} onClick={() => void move(r, 1)}>↓</button>
            {r.method === 'TERMINAL_BRIDGE' && !r.node_id && <button type="button" onClick={() => setToken({ ...r, value: '' })}>{r.token_saved ? 'Replace token' : 'Enter token'}</button>}
            {r.method === 'TERMINAL_PUSH' && <button type="button" onClick={() => void newToken(r)}>{r.token_saved ? 'New token' : 'Issue token'}</button>}
            <button type="button" onClick={() => void toggle(r)}>{r.enabled ? 'Switch off' : 'Switch on'}</button>
            <button type="button" onClick={() => setEdit({ ...r, host: r.host ?? '', port: r.port ?? '', fingerprint: r.fingerprint ?? '', node_id: r.node_id ?? '' })}>Edit</button>
            <button type="button" onClick={() => void remove(r)}>Delete</button></>}
        </div></td></tr>)}</tbody></table></div>}
    <details className="cfg-more"><summary>How to set up each route</summary>
      <ul className="cfg-note">
        <li><strong>Recommended: a bridge node.</strong> Setup › Bridge nodes › <em>Connect a Windows machine</em> gives two lines to paste into PowerShell on the VPS or PC;
          the machine installs the bridge and registers itself (no fingerprint or token to copy). Then <em>Use bridge …</em> above, or tick “Default for new MT5 accounts”.</li>
        <li><strong>Windows VPS</strong> (by hand): install the broker's MT5 terminal and log in once, then run the set-up script as Administrator:{' '}
          <code>setup-corei-bridge.ps1 -Name {String(account.code).toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 40)} -Mode Direct -CoreiIp &lt;COREI server IP&gt;</code>. It prints host, port, fingerprint and token for <em>Add route</em>.</li>
        <li><strong>Windows PC</strong> (office/home, no open port): same script with <code>-Mode Tunnel -SshTarget user@&lt;COREI server&gt; -TunnelPort 9450</code>; the PC opens an SSH tunnel out to COREI. Route host <code>127.0.0.1</code>, port <code>9450</code>.</li>
        <li><strong>Docker on the COREI server</strong>: <code>sudo bash scripts/use-mt5-docker.sh {account.code}</code> (Wine; least stable, keep it as a lower route).</li>
        <li><strong>EA push</strong> (optional): add a Terminal push route, issue its token, attach COREI_Push to a chart in the terminal with this account code and the token, and allow WebRequest to the COREI address.</li>
        <li><strong>Direct SDK</strong>: needs an SDK as new as the broker's server; useful as a last route.</li>
      </ul>
      <p className="cfg-note">Save every file into <code>C:\corei-setup</code> with exactly these names, replacing the old ones (if the browser adds “(1)” to a name, delete the old file and download again).
        First installation: <code>setup-corei-bridge.ps1</code>. Updating an installed bridge: <code>update-corei-bridge.ps1 -Name &lt;name&gt;</code>.</p>
      <p className="cfg-actions"><a href="/api/md/bridge/files/setup-corei-bridge.ps1" download>Download setup-corei-bridge.ps1</a>
        <a href="/api/md/bridge/files/update-corei-bridge.ps1" download>Download update-corei-bridge.ps1</a>
        <a href="/api/md/bridge/files/corei_mt5_bridge.py" download>Download corei_mt5_bridge.py</a>
        <a href="/api/md/push/ea" download>Download COREI_Push.mq5 (EA)</a></p>
      <p className="cfg-note">Put the two files in one folder on the Windows machine. One bridge serves every account: for each login it makes a portable copy of the installed terminal (once) and runs it, so add the same host, port, fingerprint and token as a route on every account that should use that machine.</p>
    </details>
    {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
    {edit && <FloatingWindow storageKey="corei-os-mini.route-window.v1" title={edit.id ? `Route · ${edit.label}` : `New route · ${account.code}`} onClose={() => setEdit(null)}
      footer={<div className="cfg-actions"><button className="primary" form="cfg-route-form">Save route</button><button type="button" onClick={() => setEdit(null)}>Cancel</button></div>}>
      <form id="cfg-route-form" className="cfg-form" onSubmit={save}>
        <Field label="Name" hint="e.g. Windows VPS London, Office PC, Docker, EA push"><input aria-label="Route name" required maxLength={80} value={edit.label} onChange={e => setEdit({ ...edit, label: e.target.value })} /></Field>
        <Field label="Method"><Choice label="Method" value={edit.method} options={ROUTE_METHODS} onChange={v => setEdit({ ...edit, method: v })} /></Field>
        <Field label="Where it runs"><Choice label="Where it runs" value={edit.location} options={ROUTE_LOCATIONS} onChange={v => setEdit({ ...edit, location: v })} /></Field>
        {edit.method === 'TERMINAL_BRIDGE' && <Field label="Bridge node" hint="A machine registered under Setup › Bridge nodes: its address, fingerprint and token are used. Or enter them by hand.">
          <select aria-label="Bridge node" value={edit.node_id ?? ''} onChange={e => setEdit({ ...edit, node_id: e.target.value })}>
            <option value="">Enter the address by hand…</option>{nodes.map(n => <option key={n.id} value={n.id}>{n.name} · {n.mode === 'TUNNEL' ? 'tunnel' : n.host ?? 'not enrolled'} · {String(n.status).toLowerCase()}</option>)}</select></Field>}
        {edit.method === 'TERMINAL_BRIDGE' && !edit.node_id && <>
          <Field label="Bridge host" hint="The VPS's IP or name; 127.0.0.1 for an SSH tunnel or Docker on this server"><input aria-label="Bridge host" required maxLength={253} value={edit.host} onChange={e => setEdit({ ...edit, host: e.target.value })} /></Field>
          <Field label="Bridge port"><input aria-label="Bridge port" required type="number" min={1} max={65535} value={edit.port} onChange={e => setEdit({ ...edit, port: e.target.value })} /></Field>
          <Field label="Certificate fingerprint (SHA-256)" hint="Printed by the set-up script or the bridge at start"><input aria-label="Fingerprint" required value={edit.fingerprint} onChange={e => setEdit({ ...edit, fingerprint: e.target.value })} /></Field>
        </>}
        <Field label="Order" hint="Lower is tried first"><input aria-label="Order" type="number" min={0} max={1000} value={edit.priority} onChange={e => setEdit({ ...edit, priority: e.target.value })} /></Field>
        <Field label="On"><input aria-label="Route on" type="checkbox" checked={Boolean(edit.enabled)} onChange={e => setEdit({ ...edit, enabled: e.target.checked })} /></Field>
        <Field label="Notes"><input aria-label="Notes" maxLength={500} value={edit.notes ?? ''} onChange={e => setEdit({ ...edit, notes: e.target.value })} /></Field>
        {error && <p role="alert" className="cfg-error">{error}</p>}
      </form>
    </FloatingWindow>}
    {token && <FloatingWindow storageKey="corei-os-mini.route-token.v1" title={`Token · ${token.label}`} onClose={() => setToken(null)}
      footer={token.issued ? <div className="cfg-actions"><button type="button" onClick={() => setToken(null)}>Done</button></div>
        : <div className="cfg-actions"><button className="primary" form="cfg-route-token">Save token</button></div>}>
      {token.issued ? <div className="cfg-form"><p className="cfg-note">Paste this into the COREI EA's Token input. It is shown only now.</p>
          <input aria-label="Issued token" readOnly value={token.issued} onFocus={e => e.target.select()} /></div>
        : <form id="cfg-route-token" className="cfg-form" onSubmit={saveToken}>
          <Field label="Bridge token" hint="The contents of corei-bridge.token on the Windows machine (the set-up script prints it). Stored encrypted; never shown again.">
            <input aria-label="Bridge token" type="password" autoComplete="new-password" required minLength={16} value={token.value} onChange={e => setToken({ ...token, value: e.target.value })} /></Field>
          {error && <p role="alert" className="cfg-error">{error}</p>}
        </form>}
    </FloatingWindow>}
  </section>;
}

/* ---------- credential-use log ---------- */

export function CredentialUse({ owner, id }: { owner: string; id: string }) {
  const [items, setItems] = useState<Row[] | null>(null);
  useEffect(() => { void api(`config/${owner}/${id}/credential-use`).then(d => setItems(d.items)).catch(() => setItems([])); }, [owner, id]);
  return <details className="cfg-more"><summary>Password use log ({items?.length ?? 0})</summary>
    <p className="cfg-note">Every time COREI reads a stored password or token, who and why is recorded here. This log cannot be edited.</p>
    {items && items.length > 0 ? <table className="cfg-table compact"><thead><tr><th>Time</th><th>Used by</th><th>Purpose</th></tr></thead><tbody>
      {items.map((u, i) => <tr key={i}><td>{when(u.used_at)}</td><td>{u.used_by}</td><td>{u.purpose}</td></tr>)}</tbody></table> : <p className="cfg-note">Not used yet.</p>}
  </details>;
}
