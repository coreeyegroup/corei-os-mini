/* Platform · all organisations (1.38.0, DEC-190; gaps O1–O11, U1–U4, G1–G3, I1, the access log, P1–P2, L8–L9, N10, N12).
 * Organisations: sortable list with plan, live accounts, created and last activity; families counted apart; deleted ones
 * hidden unless asked; New organisation wizard (currency list, the short code explained, what team size changes, the
 * owner's invitation link with copy and e-mail). Organisation page: edit (name, code, type, jurisdiction, currency),
 * owner invitations listed, people opened and managed, plan catalogue with trial and end dates and billing, limits on
 * people, accounts, live accounts, connections and strategies, feature switches, isolation, and a danger zone
 * (suspend, archive, delete). Logins: filters and flags, a login opened with every action. Invitations, platform settings
 * (one save per card, history of versions, jurisdictions with delete, plans, legal links), isolation tiers listing every
 * organisation, the access log with dates and export, and the permission map (a developer tool).
 * Must never: offer Enter on an archived or deleted organisation; delete the home organisation; show a code twice. */
import { useMemo, useState, type ReactNode } from 'react';
import { setUrlParam, urlParam } from './nav';
import { Msg, useData } from './StageShell';
import { A, Bar, Copy, CurrencySelect, DangerZone, DetailHeader, Dialog, Empty, Loading, OneTime, Stats, Tabs, api, downloadCsv, kind, kindWord, nice, status, tag,
  useAct, useBackToList, useConfirm, useSort, when, type Ask, type Row } from './accessKit';
import { InvitationsTable, PersonPage } from './AccessTeam';
import { switchOrganisation } from './AccessMe';

function EnterDialog({ org, onClose }: { org: Row; onClose: () => void }) {
  const [reason, setReason] = useState(''), [err, setErr] = useState(''), [consent, setConsent] = useState(false);
  const go = async (emergency: boolean) => {
    setErr('');
    try { await switchOrganisation(org.id, reason, emergency); }
    catch (e) { const m = (e as Error).message; setErr(m); if (/consent/i.test(m)) setConsent(true); }
  };
  return <Dialog title={`Enter ${org.name}`} onClose={onClose}>
    <form className="acc-form" onSubmit={e => { e.preventDefault(); void go(false); }}>
      <div className="acc-effect">You will act inside <b>{org.name}</b> with full access. The entry and your reason are logged and shown to the organisation;
        depending on its setting it is notified or asked for consent first. A banner stays on screen until you switch back.</div>
      <label>Reason (shown to the organisation)<textarea required minLength={3} rows={2} value={reason} onChange={e => setReason(e.target.value)} autoFocus /></label>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button>
        {consent && <button type="button" className="danger" disabled={reason.trim().length < 3} onClick={() => void go(true)}>Enter as an emergency (notifies at once)</button>}
        <button className="primary">Enter</button></div>
    </form></Dialog>;
}
export { EnterDialog };

const TEAM: Record<string, string> = { '1': 'One owner; roles active at once; the owner may approve their own live steps under the chosen rule.',
  '2-5': 'Lean duties (fewer suggested roles); roles active at once.', '6-50': 'Full duties (trader, risk, operations kept apart); every role change needs a second administrator.',
  '50+': 'Full duties; every role change needs a second administrator; access reviews matter most here.' };

function NewOrganisation({ onClose, done, open }: { onClose: () => void; done: () => void; open: (id: string) => void }) {
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [ps] = useData<Row>(`${A}/platform/settings`, 0);
  const plans: Row[] = ps?.settings?.plans?.value ?? [];
  const [step, setStep] = useState(0);
  const [f, setF] = useState({ kind: 'FIRM', name: '', code: '', jurisdiction: 'GLOBAL', base_currency: 'USD', team_size: '2-5', owner_name: '', owner_username: '', owner_email: '',
    how: 'INVITE', temporary_password: '', plan: 'STANDARD', max_people: '', live_trading: false });
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false), [out, setOut] = useState<Row | null>(null);
  const kinds: [string, string, string][] = [['FIRM', 'Firm', 'A trading firm, fund or desk with several people and duties'], ['INDIVIDUAL', 'Individual', 'One person trading their own accounts'],
    ['FAMILY', 'Family', 'A family head with members who view or trade shared accounts']];
  const steps = ['Type', 'Details', 'Owner', 'Plan', 'Review'];
  const ok = [true, f.name.trim().length >= 2, f.owner_username.trim().length >= 3 && (f.how === 'INVITE' || f.temporary_password.length >= 6), true, true];
  const auto = ((f.kind === 'FIRM' ? 'F-' : 'P-') + f.name.toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_|_$/g, '')).slice(0, 32);
  const create = async () => { setBusy(true); setErr('');
    try { setOut(await api(`${A}/platform/organisations`, 'POST', { kind: f.kind, name: f.name, code: f.code || null, jurisdiction: f.jurisdiction, base_currency: f.base_currency,
      team_size: f.kind === 'FIRM' ? f.team_size : null, owner_username: f.owner_username, owner_name: f.owner_name, owner_email: f.owner_email || null,
      temporary_password: f.how === 'PASSWORD' ? f.temporary_password : null, invite: f.how === 'INVITE', plan: f.plan, live_trading: f.live_trading,
      max_people: f.max_people ? Number(f.max_people) : null })); done(); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  if (out) return <Dialog title="Organisation created" onClose={onClose}><div className="acc-form">
    <div className="acc-effect ok">{out.summary}</div>
    {out.invitation_code ? <OneTime code={out.invitation_code} link={out.invitation_link} note={<>{out.emailed ? <>E-mailed to <b>{out.email}</b>. </> : null}
      {f.owner_name || out.owner} opens the link, chooses a password and becomes the owner. Valid 14 days; listed on the organisation's page › Invitations.</>} />
      : <div className="acc-effect">Give {f.owner_name || out.owner} the login <b>{out.owner}</b> and the temporary password you chose (<Copy text={out.owner} label="Copy login" />). They choose their own password, then two-factor where required, at first sign-in.</div>}
    <div className="acc-actions"><button onClick={() => { setOut(null); setStep(0); setF({ ...f, name: '', code: '', owner_name: '', owner_username: '', owner_email: '', temporary_password: '' }); }}>Create another</button>
      <button className="primary" onClick={() => { onClose(); open(out.organisation.id); }}>Open organisation</button></div></div></Dialog>;
  return <Dialog title="New organisation" onClose={onClose} wide>
    <ol className="acc-steps">{steps.map((s, i) => <li key={s} className={i === step ? 'on' : i < step ? 'done' : ''}>{s}</li>)}</ol>
    <form className="acc-form" onSubmit={e => { e.preventDefault(); if (step < 4) setStep(step + 1); else void create(); }}>
      {step === 0 && <div className="acc-pick-list">{kinds.map(([k, l, h]) => <label key={k} className={`acc-pick-row${f.kind === k ? ' on' : ''}`}>
        <input type="radio" name="kind" checked={f.kind === k} onChange={() => setF({ ...f, kind: k })} /><b>{l}</b><small>{h}</small></label>)}</div>}
      {step === 1 && <div className="acc-grid two">
        <label>{f.kind === 'FIRM' ? 'Firm name' : f.kind === 'FAMILY' ? 'Family name' : 'Person\'s name'}<input required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} autoFocus /></label>
        <label>Short code<input value={f.code} pattern="[A-Za-z0-9_\-]{2,40}" placeholder={auto || 'made from the name'} onChange={e => setF({ ...f, code: e.target.value.toUpperCase() })} />
          <small>A short unique name for this organisation in the audit trail, the address bar and the developer's lists. Empty: {auto || 'made from the name'}.</small></label>
        <label>Jurisdiction<select value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value })}>{(cat?.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
        <label>Base currency<CurrencySelect value={f.base_currency} set={v => setF({ ...f, base_currency: v })} /></label>
        {f.kind === 'FIRM' && <label>Team size<select value={f.team_size} onChange={e => setF({ ...f, team_size: e.target.value })}>
          <option value="1">1 person</option><option value="2-5">2–5 people</option><option value="6-50">6–50 people</option><option value="50+">50+ people</option></select>
          <small>{TEAM[f.team_size]} Change later under Settings › Approvals &amp; duties.</small></label>}</div>}
      {step === 2 && <><div className="acc-grid two">
        <label>Owner's full name<input value={f.owner_name} onChange={e => setF({ ...f, owner_name: e.target.value })} autoFocus /></label>
        <label>Owner's e-mail (the invitation is sent here)<input type="email" value={f.owner_email} onChange={e => setF({ ...f, owner_email: e.target.value })} /></label>
        <label>Owner's login<input required pattern="[A-Za-z0-9._@\-]{3,80}" title="3 to 80 letters, digits, . _ @ -" value={f.owner_username} onChange={e => setF({ ...f, owner_username: e.target.value })} /></label></div>
        <div className="acc-inline"><label className="acc-check"><input type="radio" checked={f.how === 'INVITE'} onChange={() => setF({ ...f, how: 'INVITE' })} /> Invitation link — they choose their own password (recommended)</label>
          <label className="acc-check"><input type="radio" checked={f.how === 'PASSWORD'} onChange={() => setF({ ...f, how: 'PASSWORD' })} /> Temporary password now — they change it at first sign-in</label></div>
        {f.how === 'PASSWORD' && <label>Temporary password (at least 6 characters)<input type="password" autoComplete="new-password" value={f.temporary_password} onChange={e => setF({ ...f, temporary_password: e.target.value })} /></label>}</>}
      {step === 3 && <div className="acc-grid two">
        <label>Plan<select value={f.plan} onChange={e => { const pl = plans.find(x => x.code === e.target.value); setF({ ...f, plan: e.target.value, max_people: pl?.limits?.max_people ? String(pl.limits.max_people) : f.max_people }); }}>
          {[...new Set(['STANDARD', ...plans.map(x => x.code), f.plan])].map(c => <option key={c} value={c}>{plans.find(x => x.code === c)?.name ?? nice(c)}</option>)}</select>
          <small>Plans are defined under Platform settings › Plans.</small></label>
        <label>Most people (optional)<input type="number" min={1} value={f.max_people} onChange={e => setF({ ...f, max_people: e.target.value })} placeholder="platform ceiling" /></label>
        <label className="acc-check"><input type="checkbox" checked={f.live_trading} onChange={e => setF({ ...f, live_trading: e.target.checked })} /> Allow live (real-money) trading</label></div>}
      {step === 4 && <div className="acc-effect">Creates <b>{f.name}</b> ({kindWord(f.kind)}, {f.jurisdiction}, {f.base_currency}, code {f.code || auto}) with <b>{f.owner_username}</b> as Owner,
        {f.how === 'INVITE' ? ` invited by link${f.owner_email ? ` (e-mailed to ${f.owner_email} when e-mail is set up)` : ''}` : ' with a temporary password they must change'}. Live trading {f.live_trading ? 'allowed' : 'off'}; plan {f.plan}.
        {f.kind === 'FIRM' ? ` ${TEAM[f.team_size]}` : ''}</div>}
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={step ? () => setStep(step - 1) : onClose}>{step ? 'Back' : 'Cancel'}</button>
        <button className="primary" disabled={!ok[step] || busy}>{step < 4 ? 'Continue' : 'Create organisation'}</button></div>
    </form></Dialog>;
}

function EditOrg({ o, cat, onClose, ask }: { o: Row; cat: Row | null; onClose: () => void; ask: (a: Ask) => void }) {
  const [f, setF] = useState({ name: o.name, code: o.code, kind: o.settings?.family ? 'FAMILY' : o.kind, jurisdiction: o.jurisdiction, base_currency: o.base_currency });
  return <Dialog title={`Edit ${o.name}`} onClose={onClose}><form className="acc-form" onSubmit={e => { e.preventDefault(); onClose();
    ask({ title: 'Save organisation', confirm: 'Save', effect: <>{f.name} ({f.code}) · {kindWord(f.kind)} · {f.jurisdiction} · {f.base_currency}{f.code !== o.code ? '. Links that name the old code stop working.' : ''}</>,
      run: reason => api(`${A}/platform/tenants/${o.id}`, 'PUT', { ...f, reason }) }); }}>
    <div className="acc-grid two"><label>Name<input required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label>
      <label>Code<input required pattern="[A-Za-z0-9_\-]{2,40}" disabled={o.code === 'HOME'} value={f.code} onChange={e => setF({ ...f, code: e.target.value.toUpperCase() })} /></label>
      <label>Type<select value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}><option value="FIRM">Firm</option><option value="INDIVIDUAL">Individual</option><option value="FAMILY">Family</option></select></label>
      <label>Jurisdiction<select value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value })}>{(cat?.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
      <label>Base currency<CurrencySelect value={f.base_currency} set={v => setF({ ...f, base_currency: v })} /></label></div>
    <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button><button className="primary">Continue</button></div></form></Dialog>;
}

const LIMIT_KEYS: [string, string][] = [['max_people', 'People'], ['max_accounts', 'Accounts'], ['max_live_accounts', 'Live accounts'], ['max_connections', 'Broker connections'], ['max_strategies', 'Strategies']];

function PlanForm({ o, plans, ask }: { o: Row; plans: Row[]; ask: (a: Ask) => void }) {
  const [f, setF] = useState<Row>({ plan: o.plan, ...Object.fromEntries(LIMIT_KEYS.map(([k]) => [k, o.limits?.[k] ?? ''])), live: o.features?.['trading.live'] !== false,
    features: { ...(o.features ?? {}) }, trial_ends: o.billing?.trial_ends ?? '', ends_on: o.billing?.ends_on ?? '', billing_email: o.billing?.billing_email ?? '', price: o.billing?.price ?? '',
    currency: o.billing?.currency ?? o.base_currency ?? 'USD', period: o.billing?.period ?? 'MONTH', notes: o.billing?.notes ?? '', newFeature: '' });
  const set = (k: string, v: unknown) => setF({ ...f, [k]: v });
  const usePlan = (code: string) => { const pl = plans.find(x => x.code === code); setF({ ...f, plan: code, ...(pl ? { ...Object.fromEntries(LIMIT_KEYS.map(([k]) => [k, pl.limits?.[k] ?? ''])),
    price: pl.price ?? '', currency: pl.currency ?? f.currency, period: pl.period ?? f.period, trial_ends: pl.trial_days ? new Date(Date.now() + pl.trial_days * 86400_000).toISOString().slice(0, 10) : f.trial_ends,
    features: { ...f.features, ...(pl.features ?? {}) } } : {}) }); };
  return <form className="acc-form" onSubmit={e => { e.preventDefault(); ask({ title: 'Save plan, limits and billing', confirm: 'Save',
    effect: <>Plan {f.plan}; {LIMIT_KEYS.filter(([k]) => f[k]).map(([k, l]) => `${l.toLowerCase()} ≤ ${f[k]}`).join(', ') || 'no organisation limits'}; live trading {f.live ? 'allowed' : 'off'}. Limits are enforced at once.</>,
    run: reason => api(`${A}/platform/tenants/${o.id}`, 'PUT', { plan: f.plan, limits: Object.fromEntries(LIMIT_KEYS.filter(([k]) => f[k] !== '' && f[k] != null).map(([k]) => [k, Number(f[k])])),
      features: { ...f.features, 'trading.live': f.live }, billing: { trial_ends: f.trial_ends || null, ends_on: f.ends_on || null, billing_email: f.billing_email, price: f.price, currency: f.currency, period: f.period, notes: f.notes }, reason }) }); }}>
    <div className="acc-grid three"><label>Plan<select value={f.plan} onChange={e => usePlan(e.target.value)}>{[...new Set([f.plan, 'STANDARD', ...plans.map(x => x.code)])].map(c => <option key={c} value={c}>{plans.find(x => x.code === c)?.name ?? nice(c)}</option>)}</select></label>
      <label>Trial ends<input type="date" value={f.trial_ends} onChange={e => set('trial_ends', e.target.value)} /></label><label>Plan ends<input type="date" value={f.ends_on} onChange={e => set('ends_on', e.target.value)} /></label>
      <label>Price<input inputMode="decimal" value={f.price} onChange={e => set('price', e.target.value)} /></label><label>Currency<CurrencySelect value={f.currency} set={v => set('currency', v)} /></label>
      <label>Billed every<select value={f.period} onChange={e => set('period', e.target.value)}><option value="MONTH">Month</option><option value="QUARTER">Quarter</option><option value="YEAR">Year</option><option value="NONE">Not billed</option></select></label>
      <label>Billing e-mail<input type="email" value={f.billing_email} onChange={e => set('billing_email', e.target.value)} /></label></div>
    <label>Billing notes (invoices are issued outside COREI)<input value={f.notes} onChange={e => set('notes', e.target.value)} /></label>
    <fieldset className="acc-fieldset"><legend>Limits (empty = no limit)</legend><div className="acc-grid three">{LIMIT_KEYS.map(([k, l]) => <label key={k}>Most {l.toLowerCase()}<input type="number" min={0} value={f[k]} onChange={e => set(k, e.target.value)} /></label>)}</div></fieldset>
    <fieldset className="acc-fieldset"><legend>Features</legend>
      <label className="acc-check"><input type="checkbox" checked={f.live} onChange={e => set('live', e.target.checked)} /> Live (real-money) trading allowed</label>
      {Object.entries(f.features as Row).filter(([k]) => k !== 'trading.live').map(([k, v]) => <label key={k} className="acc-check"><input type="checkbox" checked={v !== false} onChange={e => set('features', { ...f.features, [k]: e.target.checked })} /> {k}</label>)}
      <span className="acc-inline"><input aria-label="New feature switch" placeholder="feature.name" value={f.newFeature} onChange={e => set('newFeature', e.target.value)} />
        <button type="button" disabled={!f.newFeature} onClick={() => setF({ ...f, features: { ...f.features, [f.newFeature]: true }, newFeature: '' })}>Add switch</button></span></fieldset>
    <div className="acc-actions"><button className="primary">Save</button></div></form>;
}

function OrgPage({ id, back, me }: { id: string; back: () => void; me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/platform/tenants/${id}`, 30_000);
  const [people] = useData<Row>(`${A}/platform/tenants/${id}/people`, 60_000);
  const [moves, , reloadMoves] = useData<Row>(`${A}/platform/tier-moves?tenant_id=${id}`, 60_000);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [ps] = useData<Row>(`${A}/platform/settings`, 0);
  const [tab, setTab] = useState('overview'), [dialog, setDialog] = useState(''), [inv, setInv] = useState<Row | null>(null);
  const [person, setPersonState] = useState<string | null>(() => urlParam('person') || null);
  const setPerson = (v: string | null) => { setPersonState(v); setUrlParam('person', v); };
  const [confirm, ask] = useConfirm(() => { reload(); reloadMoves(); });
  if (!d) return <div className="acc-page"><DetailHeader crumbs={[['Organisations', back]]} title="…" /><Msg error={error} />{!error && <Loading what="the organisation" />}</div>;
  const o = d.organisation, ov = d.overview, home = o.code === 'HOME', closed = ['ARCHIVED', 'DELETED'].includes(o.status);
  if (person) return <PersonPage id={person} tenant={id} me={me} back={() => setPerson(null)} crumbs={[['Organisations', back], [o.name, () => setPerson(null)]]} />;
  const patch = (title: string, body: Row, effect: ReactNode, danger = false) => ask({ title, confirm: title.split(' ')[0], danger, effect, run: reason => api(`${A}/platform/tenants/${id}`, 'PUT', { ...body, reason }) });
  return <div className="acc-page">
    <DetailHeader crumbs={[['Organisations', back], [o.name, null]]} title={o.name} sub={<>{o.code} · {o.jurisdiction} · {o.base_currency} · owner {d.owners.join(', ') || 'not joined yet'} · created {when(o.created_at)} by {o.created_by}</>}
      pills={<>{kind(o.kind, o.settings?.family)}{status(o.status)}{tag(o.plan ?? 'STANDARD')}</>}
      actions={<>{!closed && <button className="primary" onClick={() => setDialog('enter')}>Enter</button>}<button onClick={() => setDialog('edit')}>Edit</button>
        {!home && !closed && <button onClick={() => ask({ title: 'Invite an owner', confirm: 'Create invitation', reason: false, effect: <>A one-time link that makes its user an owner of {o.name} (14 days). Earlier invitations stay listed under Invitations.</>,
          extra: (set, v) => <><label>Their name<input value={v.name ?? ''} onChange={e => set('name', e.target.value)} /></label><label>Their e-mail<input type="email" value={v.email ?? ''} onChange={e => set('email', e.target.value)} /></label></>,
          run: async (_, x) => setInv(await api(`${A}/platform/tenants/${id}/owner-invite-email`, 'POST', { email: x.email ?? '', name: x.name ?? '' })) })}>Invite an owner</button>}</>} />
    {inv && <><OneTime code={inv.code} link={inv.link} note={inv.emailed ? <>E-mailed to the owner.</> : null} /><div className="acc-actions"><button onClick={() => setInv(null)}>Hide</button></div></>}
    <Tabs tabs={[['overview', 'Overview'], ['people', `People (${(people?.items ?? []).length})`], ['invites', 'Invitations'], ['plan', 'Plan, limits & billing'], ['advanced', 'Isolation'], ['activity', 'Platform entries']]} value={tab} set={setTab} />
    {tab === 'overview' && <><Stats items={[['People', ov.active], ['Demo accounts', ov.accounts?.DEMO ?? 0], ['Live accounts', ov.accounts?.LIVE ?? 0, ov.accounts?.LIVE ? 'warn' : ''],
      ['Waiting approval', ov.pending_approvals], ['Without two-factor', ov.without_two_factor, ov.without_two_factor ? 'warn' : '']]} />
      <table className="cfg-table acc-table acc-kv"><tbody><tr><th>Live trading</th><td>{o.features?.['trading.live'] === false ? 'Off' : 'Allowed'}</td></tr>
        <tr><th>Role approval</th><td>{d.settings.grant_approval === 'DIRECT' ? 'Direct' : 'Second person'} · duty set {nice(d.settings.duty_set)}</td></tr>
        <tr><th>Two-factor at sign-in</th><td>{({ OFF: 'Not required', PRIVILEGED: 'Administrators and approvers', ALL: 'Everyone' } as Row)[d.settings.mfa_mode ?? 'OFF']}</td></tr>
        <tr><th>Isolation</th><td>{o.isolation === 'POOLED' ? 'Shared tables' : `${nice(o.isolation)} · ${o.isolation_target ?? ''}`}</td></tr>
        <tr><th>Plan</th><td>{o.plan}{o.billing?.trial_ends ? ` · trial ends ${o.billing.trial_ends}` : ''}{o.billing?.ends_on ? ` · ends ${o.billing.ends_on}` : ''}</td></tr>
        <tr><th>Last sign-in</th><td>{when(ov.last_sign_in, 'Never')}</td></tr></tbody></table></>}
    {tab === 'people' && ((people?.items ?? []).length ? <table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Roles</th><th>Two-factor</th><th>Status</th><th>Last sign-in</th></tr></thead>
      <tbody>{(people?.items ?? []).map((m: Row) => <tr key={m.id} className="acc-row" tabIndex={0} onClick={() => setPerson(m.id)} onKeyDown={e => { if (e.key === 'Enter') setPerson(m.id); }}>
        <td><b>{m.display_name || m.username}</b><br /><small>{m.username}</small></td>
        <td>{(m.grants ?? []).map((g: Row) => <span key={g.id} className={`acc-chip${g.role_code === 'OWNER' ? ' ok' : ''}`}>{nice(g.role_code)}</span>)}</td>
        <td>{m.mfa ? tag('On', 'ok') : tag('Off', 'warn')}</td><td>{status(m.user_status === 'DISABLED' ? 'LOCKED' : m.status)}</td><td><small>{when(m.last_login_at, 'Never')}</small></td></tr>)}</tbody></table>
      : <Empty text="No people yet: the owner joins with the invitation." />)}
    {tab === 'invites' && <InvitationsTable path={`${A}/platform/tenants/${id}/invites`} />}
    {tab === 'plan' && <PlanForm key={o.version} o={o} plans={ps?.settings?.plans?.value ?? []} ask={ask} />}
    {tab === 'advanced' && <section className="acc-section"><h4>Isolation tier</h4>
      <p>{o.isolation === 'POOLED' ? 'Shared tables, kept apart by row-level security.' : o.isolation === 'SCHEMA' ? `Its own schema (${o.isolation_target}).` : `A dedicated database (${o.isolation_target})${o.isolation_url ? ` served at ${o.isolation_url}` : ''}.`}</p>
      {!home && <div className="acc-actions">{o.isolation !== 'POOLED' ? <button onClick={() => ask({ title: 'Move back to the shared tables', confirm: 'Roll back', danger: true,
        effect: <>Rows written since the move are copied back; the schema is kept, renamed, as evidence.</>, run: reason => api(`${A}/platform/tenants/${id}/tier/rollback`, 'POST', { reason }) })}>Roll back to shared</button>
        : <><button onClick={() => ask({ title: 'Move to its own schema', confirm: 'Move', danger: true, effect: <>Refused while an order is in flight. Trading pauses for the copy (seconds); every table is verified before the switch.</>,
          run: reason => api(`${A}/platform/tenants/${id}/tier`, 'POST', { to: 'SCHEMA', reason }) })}>Own schema</button>
          <button onClick={() => ask({ title: 'Move to a dedicated database', confirm: 'Move', danger: true, effect: <>Copies the organisation to the database named by a server environment variable, verifies every table, then sends its people to the instance's address.</>,
            extra: (set, v) => <><label>Server environment variable holding the database address<input value={v.target ?? 'COREI_TIER_DB_'} onChange={e => set('target', e.target.value.toUpperCase())} /></label>
              <label>Web address of the dedicated COREI instance<input value={v.url ?? 'https://'} onChange={e => set('url', e.target.value)} /></label></>,
            run: (reason, x) => api(`${A}/platform/tenants/${id}/tier`, 'POST', { to: 'DATABASE', target: x.target, url: x.url, reason }) })}>Dedicated database</button></>}</div>}
      <h5>Moves</h5>{(moves?.items ?? []).length ? <table className="cfg-table acc-table"><tbody>{moves!.items.map((m: Row) => <tr key={m.id}><td>{when(m.created_at)}</td><td>{nice(m.from_tier)} → {nice(m.to_tier)}</td><td>{status(m.state)}</td>
        <td><small>{(m.steps ?? []).map((x: Row) => x.step).join(' → ')}</small></td></tr>)}</tbody></table> : <p className="cfg-note">No moves.</p>}</section>}
    {tab === 'activity' && (!(d.recent_entries ?? []).length ? <Empty text="The developer team has not entered this organisation." /> :
      <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Who</th><th>What</th><th>Reason</th></tr></thead><tbody>{d.recent_entries.map((l: Row) => <tr key={l.id}><td>{when(l.at)}</td><td>{l.actor}</td>
        <td>{nice(l.action)}{l.mode ? ` · ${nice(l.mode)}` : ''}</td><td><small>{l.reason}</small></td></tr>)}</tbody></table>)}
    {!home && <DangerZone items={[
      o.status === 'ACTIVE' ? [<><b>Suspend</b> — read-only for its people until reactivated.</>, <button className="danger" onClick={() => patch('Suspend organisation', { status: 'SUSPENDED' }, <>{o.name} becomes read-only for its people.</>, true)}>Suspend</button>]
        : o.status !== 'DELETED' ? [<><b>Reactivate</b> — {o.name} works again.</>, <button onClick={() => patch('Reactivate organisation', { status: 'ACTIVE' }, <>{o.name} works again.</>)}>Reactivate</button>] : null,
      o.status !== 'ARCHIVED' && o.status !== 'DELETED' && [<><b>Archive</b> — closed and read-only; records kept; can be reactivated.</>, <button className="danger" onClick={() => patch('Archive organisation', { status: 'ARCHIVED' }, <>{o.name} is closed; its records are kept.</>, true)}>Archive</button>],
      o.status !== 'DELETED' && [<><b>Delete</b> — hidden for good; every membership ends; logins that belong only to it are deleted; trading records and audit are kept for retention. Live accounts must be archived first.</>,
        <button className="danger" onClick={() => ask({ title: `Delete ${o.name}`, confirm: 'Delete organisation', danger: true, typeName: o.code,
          effect: <>{o.name} and its logins that belong nowhere else are deleted. This cannot be undone from the screens.</>, run: reason => api(`${A}/platform/tenants/${id}/delete`, 'POST', { confirm: o.code, reason }) })}>Delete</button>]]} />}
    {dialog === 'enter' && <EnterDialog org={o} onClose={() => setDialog('')} />}
    {dialog === 'edit' && <EditOrg o={o} cat={cat} onClose={() => setDialog('')} ask={ask} />}
    {confirm}
  </div>;
}

export function PlatformOrgs({ me }: { me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/platform/tenants`, 30_000);
  const [q, setQ] = useState(''), [kindF, setKind] = useState(''), [st, setSt] = useState('LIVE'), [plan, setPlan] = useState('');
  const [wizard, setWizard] = useState(false);
  const [open, setOpenState] = useState<string | null>(() => urlParam('org') || null);
  const setOpen = (v: string | null) => { setOpenState(v); setUrlParam('org', v); if (!v) setUrlParam('person', null); };
  useBackToList('platform-orgs', () => setOpen(null));
  const items: Row[] = d?.items ?? [];
  const isFam = (t: Row) => !!(t.family ?? t.settings?.family);
  const filtered = items.filter(t => (!q || `${t.name} ${t.code} ${t.owners ?? ''}`.toLowerCase().includes(q.toLowerCase()))
    && (!kindF || (kindF === 'FAMILY' ? isFam(t) : t.kind === kindF && !isFam(t))) && (st === 'LIVE' ? t.status !== 'DELETED' : !st || t.status === st) && (!plan || t.plan === plan));
  const [rows, th] = useSort(filtered, 'name', { name: t => t.name.toLowerCase(), kind: t => isFam(t) ? 'FAMILY' : t.kind, people: t => Number(t.members), live: t => Number(t.live_accounts ?? 0),
    plan: t => t.plan, created: t => t.created_at, last: t => t.last_activity ?? '', status: t => t.status });
  if (open) return <OrgPage id={open} back={() => { setOpen(null); reload(); }} me={me} />;
  const live = items.filter(t => t.status !== 'DELETED');
  return <div className="acc-page">
    <Bar><button className="primary" onClick={() => setWizard(true)}>New organisation</button>
      <button onClick={() => downloadCsv('organisations.csv', ['name', 'code', 'kind', 'owner', 'people', 'live accounts', 'plan', 'created', 'last activity', 'status'],
        rows.map(t => [t.name, t.code, isFam(t) ? 'FAMILY' : t.kind, t.owners, t.members, t.live_accounts, t.plan, t.created_at, t.last_activity, t.status]))} disabled={!rows.length}>Export CSV</button></Bar>
    <Stats items={[['Organisations', live.length], ['Firms', live.filter(t => t.kind === 'FIRM').length], ['Individuals', live.filter(t => t.kind === 'INDIVIDUAL' && !isFam(t)).length],
      ['Families', live.filter(isFam).length], ['People', live.reduce((n, t) => n + Number(t.members ?? 0), 0)], ['Suspended', live.filter(t => t.status === 'SUSPENDED').length, live.some(t => t.status === 'SUSPENDED') ? 'warn' : '']]} />
    <div className="acc-filters"><input type="search" aria-label="Find an organisation" placeholder="Find by name, code or owner" value={q} onChange={e => setQ(e.target.value)} />
      <select aria-label="Kind" value={kindF} onChange={e => setKind(e.target.value)}><option value="">Every kind</option><option value="FIRM">Firms</option><option value="INDIVIDUAL">Individuals</option><option value="FAMILY">Families</option></select>
      <select aria-label="Status" value={st} onChange={e => setSt(e.target.value)}><option value="LIVE">Not deleted</option><option value="ACTIVE">Active</option><option value="SUSPENDED">Suspended</option><option value="ARCHIVED">Archived</option><option value="DELETED">Deleted</option><option value="">All</option></select>
      <select aria-label="Plan" value={plan} onChange={e => setPlan(e.target.value)}><option value="">Every plan</option>{[...new Set(items.map(t => t.plan))].map(p => <option key={p} value={p}>{p}</option>)}</select></div>
    <Msg error={error} />
    {!d ? <Loading what="organisations" /> : !rows.length ? <Empty text="No organisation matches." /> : <table className="cfg-table acc-table"><thead><tr>{th('name', 'Organisation')}{th('kind', 'Kind')}<th>Owner</th>{th('people', 'People', 'num')}
      {th('live', 'Live accounts', 'num')}{th('plan', 'Plan')}{th('created', 'Created')}{th('last', 'Last sign-in')}{th('status', 'Status')}</tr></thead>
      <tbody>{rows.map(t => <tr key={t.id} className="acc-row" tabIndex={0} onClick={() => setOpen(t.id)} onKeyDown={e => { if (e.key === 'Enter') setOpen(t.id); }}>
        <td><b>{t.name}</b><br /><small>{t.code}</small></td><td>{kind(t.kind, isFam(t))}</td><td>{t.owners ?? <small className="cfg-note">invitation pending</small>}</td>
        <td className="num">{t.members}</td><td className="num">{t.live_accounts ?? 0}</td><td>{t.plan}</td><td><small>{when(t.created_at)}</small></td><td><small>{when(t.last_activity, 'Never')}</small></td><td>{status(t.status)}</td></tr>)}</tbody></table>}
    {wizard && <NewOrganisation onClose={() => setWizard(false)} done={reload} open={id => setOpen(id)} />}
  </div>;
}

/* ---------- Logins ---------- */

function LoginPage({ u, onClose, done, cat, tenants }: { u: Row; onClose: () => void; done: () => void; cat: Row | null; tenants: Row[] }) {
  const [confirm, ask] = useConfirm(() => { done(); });
  const [roles, setRoles] = useState<string[]>(u.platform_roles ?? []), [f, setF] = useState({ display_name: u.display_name ?? '', email: u.email ?? '', phone: u.phone ?? '' });
  const [err, msg, act] = useAct(done);
  const action = (a: string, title: string, effect: ReactNode, danger = false, typeName?: string, pw = false) => ask({ title, confirm: title.split(' ')[0], danger, typeName, effect,
    extra: pw ? (set, v) => <label>Temporary password<input type="password" autoComplete="new-password" minLength={6} required value={v.pw ?? ''} onChange={e => set('pw', e.target.value)} /></label> : undefined,
    run: (reason, x) => api(`${A}/platform/users/${u.id}/action`, 'POST', { action: a, reason, ...(pw ? { temporary_password: x.pw } : {}) }) });
  const locked = u.status === 'DISABLED';
  const name = (tid: string) => tenants.find(t => t.id === tid)?.name ?? '';
  return <Dialog title={`Login ${u.username}`} onClose={onClose} wide><div className="acc-form">
    <DetailHeader title={u.display_name || u.username} sub={<>{u.username}{u.email ? ` · ${u.email}` : ''} · home {u.home_name ?? name(u.home_tenant_id)} · created {when(u.created_at)}</>}
      pills={<>{status(u.status === 'DISABLED' ? 'LOCKED' : u.status)}{u.mfa ? tag('Two-factor on', 'ok') : tag('Two-factor off', 'warn')}{(u.flags ?? []).map((x: string) => <span key={x}>{tag(x, 'warn')}</span>)}</>} />
    <table className="cfg-table acc-table"><thead><tr><th>Organisation</th><th>As</th><th>Status</th></tr></thead><tbody>{(u.memberships ?? []).map((m: Row) => <tr key={m.membership_id}><td>{m.name} <small>{m.tenant}</small></td><td>{nice(m.kind)}</td><td>{status(m.status)}</td></tr>)}</tbody></table>
    {u.status !== 'DELETED' && <><form className="acc-grid three" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/platform/users/${u.id}`, 'PUT', f), 'Saved.'); }}>
      <label>Full name<input value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} /></label><label>E-mail<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      <label>Phone<input value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></label><span className="acc-actions"><button>Save details</button></span></form>
      <fieldset className="acc-fieldset"><legend>Developer team roles</legend>{(cat?.platform_roles ?? []).map((r: Row) => <label key={r.code} className="acc-check"><input type="checkbox" checked={roles.includes(r.code)}
        onChange={e => setRoles(e.target.checked ? [...roles, r.code] : roles.filter(x => x !== r.code))} /> <b>{r.name}</b> <small>{r.description}</small></label>)}
        <span className="acc-actions"><button disabled={JSON.stringify(roles) === JSON.stringify(u.platform_roles ?? [])} onClick={() => ask({ title: 'Save developer roles', confirm: 'Save', danger: roles.includes('PLATFORM_OWNER'),
          effect: <>{u.username}: {roles.length ? roles.map(r => nice(r.replace('PLATFORM_', ''))).join(', ') : 'no developer role'}.{roles.includes('PLATFORM_OWNER') ? ' Owner = every access and control in every organisation.' : ''}</>,
          run: reason => api(`${A}/platform/users/${u.id}/platform-roles`, 'PUT', { platform_roles: roles, reason }) })}>Save roles</button></span></fieldset>
      <div className="acc-actions">{locked || u.locked_out ? <button onClick={() => action('UNLOCK', `Unlock ${u.username}`, <>{u.username} can sign in again.</>)}>Unlock</button>
        : <button onClick={() => action('LOCK', `Lock ${u.username}`, <>{u.username} cannot sign in anywhere; sessions end now.</>, true)}>Lock</button>}
        <button onClick={() => action('RESET_PASSWORD', `Reset password of ${u.username}`, <>Sessions end; they choose a new password at the next sign-in.</>, false, undefined, true)}>Reset password</button>
        {u.mfa && <button onClick={() => action('RESET_MFA', `Reset two-factor of ${u.username}`, <>Two-factor is cleared (a lost phone); they set it up again when required.</>, true)}>Reset two-factor</button>}
        <button onClick={() => action('END_SESSIONS', `Sign ${u.username} out everywhere`, <>{u.sessions} session(s) end now.</>)}>Sign out everywhere</button>
        <button onClick={() => ask({ title: `Rename login ${u.username}`, confirm: 'Rename', effect: <>They sign in with the new login from now on; their sessions end. History, roles and accounts stay with the person; the audit keeps the old name.</>,
          extra: (set, v) => <label>New login<input required pattern="[A-Za-z0-9._@\-]{3,80}" autoComplete="off" value={v.login ?? ''} onChange={e => set('login', e.target.value.trim())} /><small>3–80 letters, digits, . _ @ -</small></label>,
          run: (reason, x) => api(`${A}/platform/users/${u.id}/rename`, 'POST', { new_login: x.login, reason }) })}>Rename login</button></div>
      {(u.former_names ?? []).length > 0 && <small className="cfg-note">Former logins: {u.former_names.map((r: Row) => `${r.old_name} (until ${when(r.renamed_at)}, by ${r.renamed_by})`).join(' · ')}</small>}
      {!u.email && (u.memberships ?? []).some((m: Row) => m.kind === 'OWNER') && <p className="cfg-error" role="alert">This owner has no e-mail: a forgotten password can only be reset by the platform team. Add one above.</p>}
      <DangerZone items={[[<><b>Delete login</b> — it can no longer sign in anywhere; name and e-mail are cleared; memberships end; records and audit stay.</>,
        <button className="danger" onClick={() => action('DELETE', `Delete login ${u.username}`, <>The login {u.username} is deleted.</>, true, u.username)}>Delete login</button>]]} /></>}
    <Msg error={err} notice={msg} />
    {confirm}</div></Dialog>;
}

function NewLogin({ onClose, done, tenants }: { onClose: () => void; done: () => void; tenants: Row[] }) {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [f, setF] = useState({ username: '', display_name: '', email: '', temporary_password: '', tenant_id: '', role_code: '' });
  const [err, msg, act] = useAct(done);
  return <Dialog title="New login" onClose={onClose}><form className="acc-form" onSubmit={e => { e.preventDefault();
    void act(() => api(`${A}/platform/users`, 'POST', { ...f, email: f.email || null, tenant_id: f.tenant_id || null, role_code: f.role_code || null }), 'Login created: give them the login and temporary password.'); }}>
    <div className="acc-grid two"><label>Login<input required pattern="[A-Za-z0-9._@\-]{3,80}" value={f.username} onChange={e => setF({ ...f, username: e.target.value })} autoFocus /></label>
      <label>Full name<input value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} /></label>
      <label>E-mail<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      <label>Temporary password<input type="password" required minLength={6} autoComplete="new-password" value={f.temporary_password} onChange={e => setF({ ...f, temporary_password: e.target.value })} /></label>
      <label>Organisation (optional)<select value={f.tenant_id} onChange={e => setF({ ...f, tenant_id: e.target.value })}><option value="">None (home)</option>{tenants.filter(t => t.status === 'ACTIVE').map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
      {f.tenant_id && <label>Role<select value={f.role_code} onChange={e => setF({ ...f, role_code: e.target.value })}><option value="">none yet</option>{(roles?.items ?? []).filter((r: Row) => r.kind !== 'LEGACY').map((r: Row) => <option key={r.code} value={r.code}>{r.name}</option>)}</select></label>}</div>
    <Msg error={err} notice={msg} />
    <div className="acc-actions"><button type="button" onClick={onClose}>Close</button><button className="primary" disabled={!!msg}>Create login</button></div></form></Dialog>;
}

export function PlatformUsers() {
  const [d, error, reload] = useData<Row>(`${A}/platform/users`, 60_000);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [t] = useData<Row>(`${A}/platform/tenants`, 120_000);
  const tenants: Row[] = t?.items ?? [];
  const [q, setQ] = useState(''), [org, setOrg] = useState(''), [mfa, setMfa] = useState(''), [st, setSt] = useState('LIVE'), [flag, setFlag] = useState('');
  const [open, setOpen] = useState<string | null>(null), [creating, setCreating] = useState(false);
  const items: Row[] = d?.items ?? [];
  const filtered = items.filter(u => (!q || `${u.username} ${u.display_name} ${u.email ?? ''}`.toLowerCase().includes(q.toLowerCase()))
    && (!org || (u.memberships ?? []).some((m: Row) => m.tenant_id === org)) && (!mfa || (mfa === 'on') === !!u.mfa)
    && (st === 'LIVE' ? u.status !== 'DELETED' : !st || u.status === st) && (!flag || (u.flags ?? []).includes(flag)));
  const [rows, th] = useSort(filtered, 'name', { name: u => u.username, status: u => u.status, seen: u => u.last_login_at ?? '', created: u => u.created_at });
  const sel = items.find(u => u.id === open);
  return <div className="acc-page">
    <Bar><button className="primary" onClick={() => setCreating(true)}>New login</button>
      <button onClick={() => downloadCsv('logins.csv', ['login', 'name', 'email', 'status', 'two-factor', 'organisations', 'developer roles', 'last sign-in', 'flags'],
        rows.map(u => [u.username, u.display_name, u.email, u.status, u.mfa ? 'on' : 'off', (u.memberships ?? []).map((m: Row) => m.tenant).join('; '), (u.platform_roles ?? []).join('; '), u.last_login_at ?? 'never', (u.flags ?? []).join('; ')]))}>Export CSV</button></Bar>
    <Stats items={[['Logins', items.filter(u => u.status !== 'DELETED').length], ['No organisation', items.filter(u => (u.flags ?? []).includes('no organisation')).length, 'warn'],
      ['Never signed in', items.filter(u => (u.flags ?? []).includes('never signed in')).length], ['Without two-factor', items.filter(u => (u.flags ?? []).includes('no two-factor')).length, 'warn'],
      ['Locked', items.filter(u => u.status === 'DISABLED' || u.locked_out).length]]} />
    <div className="acc-filters"><input type="search" aria-label="Find a login" placeholder="Find by login, name or e-mail" value={q} onChange={e => setQ(e.target.value)} />
      <select aria-label="Organisation" value={org} onChange={e => setOrg(e.target.value)}><option value="">Every organisation</option>{tenants.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
      <select aria-label="Two-factor" value={mfa} onChange={e => setMfa(e.target.value)}><option value="">Two-factor: any</option><option value="on">On</option><option value="off">Off</option></select>
      <select aria-label="Status" value={st} onChange={e => setSt(e.target.value)}><option value="LIVE">Not deleted</option><option value="ACTIVE">Active</option><option value="DISABLED">Locked</option><option value="DELETED">Deleted</option><option value="">All</option></select>
      <select aria-label="Flag" value={flag} onChange={e => setFlag(e.target.value)}><option value="">Any flag</option><option value="no organisation">No organisation</option><option value="never signed in">Never signed in</option>
        <option value="locked out">Locked out (failed sign-ins)</option><option value="no two-factor">No two-factor</option></select></div>
    <Msg error={error} />
    {!d ? <Loading what="logins" /> : !rows.length ? <Empty text="No login matches." /> : <table className="cfg-table acc-table"><thead><tr>{th('name', 'Login')}<th>Organisations</th><th>Developer roles</th><th>Two-factor</th>{th('status', 'Status')}{th('seen', 'Last sign-in')}<th>Flags</th></tr></thead>
      <tbody>{rows.map((u: Row) => <tr key={u.id} className="acc-row" tabIndex={0} onClick={() => setOpen(u.id)} onKeyDown={e => { if (e.key === 'Enter') setOpen(u.id); }}>
        <td><b>{u.display_name || u.username}</b><br /><small>{u.username}{u.email ? ` · ${u.email}` : ''}</small></td>
        <td><small>{(u.memberships ?? []).map((m: Row) => `${m.tenant}${m.status !== 'ACTIVE' ? ` (${String(m.status).toLowerCase()})` : ''}`).join(', ') || '–'}</small></td>
        <td>{(u.platform_roles ?? []).map((r: string) => <span key={r} className="acc-chip warn">{nice(r.replace('PLATFORM_', ''))}</span>)}</td>
        <td>{u.mfa ? tag('On', 'ok') : tag('Off', 'warn')}</td><td>{status(u.status === 'DISABLED' ? 'LOCKED' : u.status)}</td><td><small>{when(u.last_login_at, 'Never')}</small></td>
        <td>{(u.flags ?? []).filter((x: string) => x !== 'no two-factor').map((x: string) => <span key={x} className="acc-chip warn">{x}</span>)}</td></tr>)}</tbody></table>}
    {sel && <LoginPage u={sel} cat={cat} tenants={tenants} onClose={() => setOpen(null)} done={reload} />}
    {creating && <NewLogin tenants={tenants} onClose={() => setCreating(false)} done={reload} />}
  </div>;
}

export function PlatformInvites() {
  return <div className="acc-page"><InvitationsTable path={`${A}/platform/invites`} /></div>;
}

/* ---------- Platform settings ---------- */

function Card({ title, children, save, dirty, reset }: { title: string; children: ReactNode; save?: () => void; dirty?: boolean; reset?: () => void }) {
  return <section className="acc-section"><h4>{title}</h4>{children}
    {save && <div className="acc-actions">{dirty && <><small>Unsaved</small><button onClick={reset}>Discard</button></>}<button className="primary" disabled={!dirty} onClick={save}>Save</button></div>}</section>;
}

export function PlatformSettings() {
  const [d, error, reload] = useData<Row>(`${A}/platform/settings`, 0);
  const [hist, , reloadHist] = useData<Row>(`${A}/platform/settings/history`, 0);
  const [confirm, ask] = useConfirm(() => { reload(); reloadHist(); setDraft({}); });
  const [draft, setDraft] = useState<Row>({}), [jur, setJur] = useState<Row | null>(null), [tab, setTab] = useState('rules');
  if (!d) return error ? <Msg error={error} /> : <Loading what="platform settings" />;
  const st: Row = d.settings;
  const val = (k: string, dflt: unknown = {}) => draft[k] ?? st[k]?.value ?? dflt;
  const edit = (k: string, v: unknown) => setDraft({ ...draft, [k]: v });
  const put = (key: string, what: ReactNode) => ask({ title: 'Save platform setting', confirm: 'Save', effect: what,
    run: reason => api(`${A}/platform/settings/${key}`, 'PUT', { value: draft[key], version: st[key]?.version ?? 0, reason }) });
  const card = (k: string) => ({ dirty: k in draft, reset: () => { const n = { ...draft }; delete n[k]; setDraft(n); } });
  const ob = val('onboarding'), tr = val('access_transparency'), ce = val('ceilings'), plans: Row[] = val('plans', []), legal = val('legal_links');
  const OB: Record<string, string> = { owner_family: 'Owners invite family members', in_house: 'Organisations invite their own people', invited_firms: 'The platform invites new firms',
    public_individuals: 'Anyone may sign up as an individual', public_firms: 'Any firm may sign up' };
  const MODES = ['SECOND_PERSON', 'COOLING_OFF', 'PAPER_ONLY', 'DAILY_REVIEW'];
  return <div className="acc-page">
    <Tabs tabs={[['rules', 'Rules'], ['plans', 'Plans'], ['jurisdictions', 'Jurisdictions'], ['history', 'History']]} value={tab} set={setTab} />
    {tab === 'rules' && <div className="acc-grid two">
      <Card title="Sign-up & onboarding" save={() => put('onboarding', <>{Object.entries(OB).filter(([k]) => ob[k]).map(([, v]) => v).join(' · ') || 'Nobody may join'}.</>)} {...card('onboarding')}>
        {Object.entries(OB).map(([k, l]) => <label key={k} className="acc-check"><input type="checkbox" checked={!!ob[k]} onChange={() => edit('onboarding', { ...ob, [k]: !ob[k] })} /> {l}</label>)}
        <small className="cfg-note">Public sign-up may need a licence where you serve others: check the jurisdiction profiles.</small></Card>
      <Card title="Legal links (sign-in and sign-up)" save={() => put('legal_links', <>Terms: {legal.terms_url || 'none'}; privacy: {legal.privacy_url || 'none'}.</>)} {...card('legal_links')}>
        <label>Terms of use (web address)<input type="url" value={legal.terms_url ?? ''} onChange={e => edit('legal_links', { ...legal, terms_url: e.target.value })} /></label>
        <label>Privacy notice (web address)<input type="url" value={legal.privacy_url ?? ''} onChange={e => edit('legal_links', { ...legal, privacy_url: e.target.value })} /></label>
        <small className="cfg-note">When set, sign-in shows both links and sign-up asks people to accept them.</small></Card>
      <Card title="Developer team access" save={() => put('access_transparency', <>Individuals {nice(tr.individual ?? tr.default)}, firms {nice(tr.firm ?? tr.default)}, others {nice(tr.default)}.</>)} {...card('access_transparency')}>
        {(['individual', 'firm', 'default'] as const).map(k => <label key={k}>{k === 'default' ? 'Other organisations' : nice(k) + 's'}<select value={tr[k] ?? tr.default} onChange={e => edit('access_transparency', { ...tr, [k]: e.target.value })}>
          <option value="OPEN">Open (logged)</option><option value="NOTIFY">Notify the organisation</option><option value="CONSENT">Ask its consent</option></select></label>)}</Card>
      <Card title="Limits & ceilings" save={() => put('ceilings', <>Ceilings saved.</>)} {...card('ceilings')}>
        {(['INDIVIDUAL', 'FIRM'] as const).map(k => <label key={k} className="acc-check"><input type="checkbox" checked={ce.live_trading?.[k] !== false}
          onChange={e => edit('ceilings', { ...ce, live_trading: { ...(ce.live_trading ?? {}), [k]: e.target.checked } })} /> Live trading allowed for {kindWord(k).toLowerCase()}s</label>)}
        {(['INDIVIDUAL', 'FIRM'] as const).map(k => <label key={'m' + k}>Most people in an {kindWord(k).toLowerCase()} organisation<input type="number" min={1} value={ce.max_members?.[k] ?? ''}
          onChange={e => edit('ceilings', { ...ce, max_members: { ...(ce.max_members ?? {}), [k]: e.target.value ? Number(e.target.value) : undefined } })} /></label>)}
        <fieldset className="acc-fieldset"><legend>Self-approval choices organisations may use</legend>{MODES.map(m => <label key={m} className="acc-check"><input type="checkbox" checked={(ce.self_approval_modes ?? []).includes(m)}
          onChange={e => edit('ceilings', { ...ce, self_approval_modes: e.target.checked ? [...(ce.self_approval_modes ?? []), m] : (ce.self_approval_modes ?? []).filter((x: string) => x !== m) })} /> {nice(m)}</label>)}</fieldset></Card>
      <Card title="Catalogue (instruments and providers)" save={() => put('catalogue_writes', <>{val('catalogue_writes').mode === 'ORG_ADMINS' ? 'Each organisation\'s admins edit the catalogue.' : 'Only the platform edits the catalogue.'}</>)} {...card('catalogue_writes')}>
        {[['PLATFORM_ONLY', 'Only the platform edits instruments and providers'], ['ORG_ADMINS', 'Each organisation\'s admins may edit them']].map(([v, l]) =>
          <label key={v} className="acc-check"><input type="radio" checked={(val('catalogue_writes').mode ?? 'PLATFORM_ONLY') === v} onChange={() => edit('catalogue_writes', { mode: v })} /> {l}</label>)}</Card>
      <Card title="Access reviews" save={() => put('access_review_days', <>Reviews every {val('access_review_days', 90)} days.</>)} {...card('access_review_days')}>
        <label>Every (days, for organisations that do not set their own)<input type="number" min={7} max={730} value={val('access_review_days', 90)} onChange={e => edit('access_review_days', Number(e.target.value))} /></label></Card>
      <Card title="Home organisation" save={() => put('home_admins_are_platform', <>Home administrators {val('home_admins_are_platform', true) ? 'act as the developer team' : 'are a normal organisation'}.</>)} {...card('home_admins_are_platform')}>
        <label className="acc-check"><input type="checkbox" checked={!!val('home_admins_are_platform', true)} onChange={e => edit('home_admins_are_platform', e.target.checked)} /> Home organisation administrators act as the developer team</label></Card>
      <Card title="Duty sets (advanced)" save={() => put('duty_sets', <>Duty sets replaced.</>)} {...card('duty_sets')}>
        <RawJson value={val('duty_sets')} set={v => edit('duty_sets', v)} /></Card>
    </div>}
    {tab === 'plans' && <Card title="Plan catalogue" save={() => put('plans', <>{plans.length} plan(s).</>)} {...card('plans')}>
      <table className="cfg-table acc-table"><thead><tr><th>Code</th><th>Name</th><th>Price</th><th>Currency</th><th>Every</th><th>Trial days</th>{LIMIT_KEYS.map(([, l]) => <th key={l}>Most {l.toLowerCase()}</th>)}<th /></tr></thead>
        <tbody>{plans.map((p, i) => { const up = (k: string, v: unknown) => edit('plans', plans.map((x, j) => j === i ? { ...x, [k]: v } : x));
          const upL = (k: string, v: string) => up('limits', { ...(p.limits ?? {}), [k]: v ? Number(v) : undefined });
          return <tr key={i}><td><input aria-label="Code" value={p.code} onChange={e => up('code', e.target.value.toUpperCase())} /></td><td><input aria-label="Name" value={p.name ?? ''} onChange={e => up('name', e.target.value)} /></td>
            <td><input aria-label="Price" inputMode="decimal" value={p.price ?? ''} onChange={e => up('price', e.target.value)} /></td><td><CurrencySelect value={p.currency ?? 'USD'} set={v => up('currency', v)} /></td>
            <td><select aria-label="Period" value={p.period ?? 'MONTH'} onChange={e => up('period', e.target.value)}><option value="MONTH">Month</option><option value="QUARTER">Quarter</option><option value="YEAR">Year</option><option value="NONE">Free</option></select></td>
            <td><input aria-label="Trial days" type="number" min={0} value={p.trial_days ?? ''} onChange={e => up('trial_days', e.target.value ? Number(e.target.value) : undefined)} /></td>
            {LIMIT_KEYS.map(([k]) => <td key={k}><input aria-label={k} type="number" min={0} value={p.limits?.[k] ?? ''} onChange={e => upL(k, e.target.value)} /></td>)}
            <td><button className="danger" onClick={() => edit('plans', plans.filter((_, j) => j !== i))}>Remove</button></td></tr>; })}</tbody></table>
      <div className="acc-actions"><button onClick={() => edit('plans', [...plans, { code: `PLAN_${plans.length + 1}`, name: '', currency: 'USD', period: 'MONTH', limits: {} }])}>Add plan</button></div>
      <small className="cfg-note">A plan fills an organisation's limits and billing when chosen on its page; payments are taken outside COREI.</small></Card>}
    {tab === 'jurisdictions' && <section className="acc-section"><Bar><button className="primary" onClick={() => setJur({ code: '', name: '', rules: { static_ip_required: false, algo_id_required: false, licensed_modes: [], registrations: [] }, notes: '' })}>Add jurisdiction</button></Bar>
      <table className="cfg-table acc-table"><thead><tr><th>Jurisdiction</th><th>Code</th><th>Rules</th><th>Registrations</th><th>Notes</th><th /></tr></thead>
        <tbody>{(d.jurisdictions ?? []).map((j: Row) => <tr key={j.code}><td><b>{j.name}</b></td><td>{j.code}</td>
          <td><small>{[j.rules?.static_ip_required && 'static IP', j.rules?.algo_id_required && 'algorithm ID'].filter(Boolean).join(' · ') || 'none'}</small></td>
          <td><small>{(j.rules?.registrations ?? []).join(', ') || '–'}</small></td><td><small>{j.notes}</small></td>
          <td className="acc-actions"><button onClick={() => setJur(j)}>Edit</button>{j.code !== 'GLOBAL' && <button className="danger" onClick={() => ask({ title: `Delete ${j.name}`, confirm: 'Delete', danger: true,
            effect: <>Refused while an organisation uses it.</>, run: reason => api(`${A}/platform/jurisdictions/${j.code}`, 'DELETE', { reason }) })}>Delete</button>}</td></tr>)}</tbody></table></section>}
    {tab === 'history' && (!hist ? <Loading /> : !(hist.items ?? []).length ? <Empty text="No changes recorded." /> :
      <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Who</th><th>Setting</th><th>Version</th><th>Reason</th><th>Value</th></tr></thead>
        <tbody>{hist.items.map((h: Row, i: number) => <tr key={i}><td>{when(h.at)}</td><td>{h.actor}</td><td>{nice(h.key ?? '')}</td><td className="num">{h.version}</td><td><small>{h.reason}</small></td>
          <td><details><summary>show</summary><pre className="acc-pre">{JSON.stringify(h.after, null, 2)}</pre></details></td></tr>)}</tbody></table>)}
    {jur && <JurisdictionDialog j={jur} onClose={() => setJur(null)} done={reload} />}
    {confirm}
  </div>;
}

function RawJson({ value, set }: { value: unknown; set: (v: unknown) => void }) {
  const [text, setText] = useState(JSON.stringify(value, null, 2)), [bad, setBad] = useState(false);
  return <><textarea className="acc-code" rows={Math.min(12, text.split('\n').length + 1)} value={text} onChange={e => { setText(e.target.value); try { set(JSON.parse(e.target.value)); setBad(false); } catch { setBad(true); } }} />
    {bad && <p className="cfg-error">Not valid JSON.</p>}</>;
}

function JurisdictionDialog({ j, onClose, done }: { j: Row; onClose: () => void; done: () => void }) {
  const [f, setF] = useState({ code: j.code, name: j.name, notes: j.notes, static_ip: !!j.rules?.static_ip_required, algo: !!j.rules?.algo_id_required,
    registrations: (j.rules?.registrations ?? []).join(', '), licensed: (j.rules?.licensed_modes ?? []) as string[] });
  const [raw, setRaw] = useState(JSON.stringify(j.rules ?? {}, null, 2)), [useRaw, setUseRaw] = useState(false);
  const [err, , act] = useAct(done);
  const rules = () => useRaw ? JSON.parse(raw) : { ...(j.rules ?? {}), static_ip_required: f.static_ip, algo_id_required: f.algo,
    registrations: String(f.registrations).split(',').map((x: string) => x.trim()).filter(Boolean), licensed_modes: f.licensed };
  return <Dialog title={j.code ? `Jurisdiction ${j.name}` : 'Add jurisdiction'} onClose={onClose} wide>
    <form className="acc-form" onSubmit={async e => { e.preventDefault(); let r; try { r = rules(); } catch { return; }
      if (await act(() => api(`${A}/platform/jurisdictions/${f.code}`, 'PUT', { name: f.name, rules: r, notes: f.notes }), 'Saved.')) onClose(); }}>
      <div className="acc-grid two"><label>Code<input required disabled={!!j.code} pattern="[A-Z]{2,8}" value={f.code} onChange={e => setF({ ...f, code: e.target.value.toUpperCase() })} /></label>
        <label>Name<input required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label></div>
      <label className="acc-check"><input type="checkbox" checked={f.static_ip} onChange={e => setF({ ...f, static_ip: e.target.checked })} /> Broker API orders need a registered static IP</label>
      <label className="acc-check"><input type="checkbox" checked={f.algo} onChange={e => setF({ ...f, algo: e.target.checked })} /> Orders carry an algorithm ID</label>
      <label>Registrations for serving others (comma separated)<input value={f.registrations} onChange={e => setF({ ...f, registrations: e.target.value })} /></label>
      <fieldset className="acc-fieldset"><legend>Sign-up modes that need a licence here</legend>{['public_individuals', 'public_firms'].map(m => <label key={m} className="acc-check"><input type="checkbox" checked={f.licensed.includes(m)}
        onChange={e => setF({ ...f, licensed: e.target.checked ? [...f.licensed, m] : f.licensed.filter(x => x !== m) })} /> {nice(m)}</label>)}</fieldset>
      <label>Notes<textarea rows={2} value={f.notes} onChange={e => setF({ ...f, notes: e.target.value })} /></label>
      <details><summary>Advanced: all rules as raw JSON</summary><label className="acc-check"><input type="checkbox" checked={useRaw} onChange={e => setUseRaw(e.target.checked)} /> Save the raw rules instead of the form</label>
        <textarea className="acc-code" rows={8} value={raw} onChange={e => setRaw(e.target.value)} /></details>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button><button className="primary">Save</button></div></form></Dialog>;
}

/* ---------- Isolation tiers, access log, permission map ---------- */

export function TierMoves({ openOrg }: { openOrg: (id: string) => void }) {
  const [d, error] = useData<Row>(`${A}/platform/tier-moves`, 30_000);
  const [t] = useData<Row>(`${A}/platform/tenants-tiers`, 60_000);
  const name = (id: string) => (t?.items ?? []).find((x: Row) => x.id === id)?.name ?? 'organisation';
  return <div className="acc-page">
    <small className="cfg-note">Moves start on an organisation's page › Isolation (pause, copy, verify, switch); a failure changes nothing and resumes trading.</small>
    <h4 className="acc-h">Organisations by tier</h4>
    {!t ? <Loading /> : <table className="cfg-table acc-table"><thead><tr><th>Organisation</th><th>Tier</th><th>Where</th><th>Since</th><th>Status</th></tr></thead>
      <tbody>{(t.items ?? []).map((o: Row) => <tr key={o.id} className="acc-row" tabIndex={0} onClick={() => openOrg(o.id)}><td><b>{o.name}</b><br /><small>{o.code}</small></td>
        <td>{o.isolation === 'POOLED' ? 'Shared tables' : nice(o.isolation)}</td><td><small>{o.isolation_target ?? '–'}{o.isolation_url ? ` · ${o.isolation_url}` : ''}</small></td><td>{when(o.isolation_since)}</td><td>{status(o.status)}</td></tr>)}</tbody></table>}
    <h4 className="acc-h">Moves</h4><Msg error={error} />
    {!d ? <Loading /> : !(d.items ?? []).length ? <Empty text="No organisation has moved." /> :
      <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Organisation</th><th>Move</th><th>State</th><th>Steps</th><th>By · reason</th></tr></thead>
        <tbody>{(d.items ?? []).map((m: Row) => <tr key={m.id}><td><small>{when(m.created_at)}</small></td><td>{name(m.tenant_id)}</td><td>{nice(m.from_tier)} → {nice(m.to_tier)}<br /><small>{m.target}</small></td>
          <td>{status(m.state)}</td><td><small>{(m.steps ?? []).map((x: Row) => x.step + (x.error ? ` (${x.error})` : '')).join(' → ')}</small></td><td><small>{m.requested_by} · {m.reason}</small></td></tr>)}</tbody></table>}</div>;
}

export function PlatformLog() {
  const [since, setSince] = useState(''), [until, setUntil] = useState(''), [q, setQ] = useState(''), [em, setEm] = useState(false);
  const qs = new URLSearchParams({ ...(since ? { since: new Date(since).toISOString() } : {}), ...(until ? { until: new Date(`${until}T23:59:59`).toISOString() } : {}) });
  const [d, error] = useData<Row>(`${A}/platform/access-log?${qs}`, 30_000);
  const rows = (d?.items ?? []).filter((l: Row) => (!q || JSON.stringify(l).toLowerCase().includes(q.toLowerCase())) && (!em || l.emergency));
  return <div className="acc-page">
    <Bar><button disabled={!rows.length} onClick={() => downloadCsv('platform-access-log.csv', ['when', 'who', 'organisation', 'what', 'emergency', 'reason'], rows.map((l: Row) => [l.at, l.actor, l.tenant_code, l.action, l.emergency ? 'yes' : '', l.reason]))}>Export CSV</button></Bar>
    <div className="acc-filters"><label className="acc-check">From <input type="date" value={since} onChange={e => setSince(e.target.value)} /></label>
      <label className="acc-check">To <input type="date" value={until} onChange={e => setUntil(e.target.value)} /></label>
      <input type="search" aria-label="Filter the log" placeholder="Person or organisation" value={q} onChange={e => setQ(e.target.value)} />
      <label className="acc-check"><input type="checkbox" checked={em} onChange={e => setEm(e.target.checked)} /> Emergencies only</label></div>
    <Msg error={error} />
    {!d ? <Loading what="the access log" /> : !rows.length ? <Empty text={since || until || q || em ? 'No entries for these filters.' : 'The developer team has not entered any organisation yet. Every entry (with its reason) and every consent will be listed here.'} />
      : <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Who</th><th>Organisation</th><th>What</th><th>Reason</th></tr></thead>
        <tbody>{rows.map((l: Row) => <tr key={l.id}><td><small>{when(l.at)}</small></td><td>{l.actor}</td><td>{l.tenant_code}</td><td>{nice(l.action)}{l.mode ? ` · ${nice(l.mode)}` : ''}{l.emergency ? ' · emergency' : ''}</td><td><small>{l.reason}</small></td></tr>)}</tbody></table>}</div>;
}

export function PermissionMap() {
  const [d, error] = useData<Row>(`${A}/endpoints`, 300_000);
  const [q, setQ] = useState(''), [mine, setMine] = useState('all'), [shown, setShown] = useState(200);
  const rows = useMemo(() => (d?.items ?? []).filter((r: Row) => (!q || `${r.method} ${r.path} ${r.permission}`.toLowerCase().includes(q.toLowerCase()))
    && (mine === 'all' || (mine === 'yes') === r.you)), [d, q, mine]);
  return <div className="acc-page">
    <small className="cfg-note">A developer tool: every API action ({d?.count ?? '…'}), the permission it needs and whether you can do it here; {d?.unmapped ?? 0} without a permission. Roles in words: Roles › Compare.</small>
    <div className="acc-filters"><input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder="orders, risk/limits, strategy.edit…" aria-label="Find an action" />
      <select value={mine} onChange={e => setMine(e.target.value)} aria-label="Filter by access"><option value="all">All actions</option><option value="yes">What I can do</option><option value="no">What I cannot do</option></select></div>
    <Msg error={error} />
    {!d ? <Loading /> : <table className="cfg-table acc-table"><thead><tr><th>Action</th><th>Permission</th><th>Classic roles</th><th>You</th></tr></thead>
      <tbody>{rows.slice(0, shown).map((r: Row) => <tr key={`${r.method} ${r.path}`}><td><code>{r.method} {r.path}</code></td><td>{r.permission === 'AUTH' ? 'signed in (checks its own rules)' : r.permission}</td>
        <td><small>{(r.classic ?? []).join(', ')}</small></td><td>{r.you ? tag('Yes', 'ok') : tag('No')}</td></tr>)}</tbody></table>}
    {rows.length > shown && <div className="acc-actions"><small>{shown} of {rows.length}</small><button onClick={() => setShown(shown + 400)}>Show more</button></div>}</div>;
}

export { Copy };
