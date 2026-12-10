/* Team and the person page (1.38.0, DEC-190; gaps T1–T21, N4, N9, O5, X3–X9).
 * Team: people with roles (owner first), account names, personal limits, two-factor, status and last sign-in; filters by
 * role, account, two-factor and sign-in; sort; export; Add person (login or invitation with link and e-mail), Import a
 * list, Invitations (pending, resend, revoke), Groups (a role for many people).
 * Person page: one header (breadcrumb, pills, actions), roles as rows, trading limits (orders, positions, trades a day,
 * exposure, per account / live only / paper only, instruments, trading hours, currency), security with actions (lock,
 * unlock, reset or require two-factor, reset password, sign out), activity with filters, and a danger zone. The same page
 * serves the platform for a person in any organisation (O5). The address keeps ?person= so it can be bookmarked (N4).
 * Must never: offer an action the caller cannot do without saying why; let the caller remove, suspend or lock
 * themselves or the last owner (the server refuses too); show a code or password after its dialog closes. */
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { setUrlParam, urlParam } from './nav';
import { Msg, useData } from './StageShell';
import { A, Bar, CurrencySelect, DangerZone, DetailHeader, Dialog, Empty, Loading, OneTime, Stats, Tabs, TIME_ZONES, api, downloadCsv, iso, nice, status, tag,
  useAct, useBackToList, useConfirm, useSort, when, type Ask, type Row } from './accessKit';
import { SIGN } from './AccessMe';
import { useAudience } from './audience';

export function useRoleNames(): Record<string, Row> {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  return useMemo(() => Object.fromEntries((roles?.items ?? []).map((r: Row) => [r.code, r])), [roles]);
}
const ownerFirst = (gs: Row[]) => [...gs].sort((a, b) => (a.role_code === 'OWNER' ? -1 : b.role_code === 'OWNER' ? 1 : 0));

export function RolePicker({ roles, offered, value, set, single }: { roles: Row[]; offered: string[]; value: string[]; set: (v: string[]) => void; single?: boolean }) {
  const list = roles.filter(r => r.kind !== 'LEGACY' || value.includes(r.code));
  const first = list.filter(r => !offered.length || offered.includes(r.code) || !r.template);
  const rest = list.filter(r => !first.includes(r));
  const row = (r: Row) => <label key={r.code} className={`acc-pick-row${value.includes(r.code) ? ' on' : ''}`}>
    <input type={single ? 'radio' : 'checkbox'} name="role" checked={value.includes(r.code)} onChange={e => set(single ? [r.code] : e.target.checked ? [...value, r.code] : value.filter(x => x !== r.code))} />
    <b>{r.name}</b><small>{r.summary || r.description}</small></label>;
  return <div className="acc-pick-list">{first.map(row)}
    {rest.length > 0 && <details><summary>More roles ({rest.length})</summary>{rest.map(row)}</details>}</div>;
}

export function AccountPicker({ accounts, groups, scope, setScope, ids, setIds }: { accounts: Row[]; groups: Row[]; scope: string; setScope: (s: string) => void; ids: string[]; setIds: (v: string[]) => void }) {
  return <fieldset className="acc-fieldset"><legend>Accounts</legend>
    <div className="acc-inline">{[['TENANT', 'All accounts'], ['ACCOUNT', 'Chosen accounts'], ...(groups.length ? [['ACCOUNT_GROUP', 'Account groups (desks, books)']] : [])].map(([v, l]) =>
      <label key={v} className="acc-check"><input type="radio" name="scope" checked={scope === v} onChange={() => { setScope(v); setIds([]); }} /> {l}</label>)}</div>
    {scope === 'ACCOUNT' && (accounts.length ? <div className="acc-checks">{accounts.map(a => <label key={a.id}><input type="checkbox" checked={ids.includes(a.id)}
      onChange={e => setIds(e.target.checked ? [...ids, a.id] : ids.filter(x => x !== a.id))} /> {a.code} <small>{a.name}{a.environment ? ` · ${String(a.environment).toLowerCase()}` : ''}</small></label>)}</div>
      : <p className="cfg-note">No accounts yet: connect a broker first (Setup).</p>)}
    {scope === 'ACCOUNT_GROUP' && <div className="acc-checks">{groups.map(g => <label key={g.id}><input type="checkbox" checked={ids.includes(g.id)}
      onChange={e => setIds(e.target.checked ? [...ids, g.id] : ids.filter(x => x !== g.id))} /> {g.name}</label>)}</div>}
  </fieldset>;
}

/* ---------- Add person, import, invitations, groups ---------- */

function AddPerson({ onClose, done }: { onClose: () => void; done: () => void }) {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [settings] = useData<Row>(`${A}/settings`, 0);
  const [accs] = useData<Row>('config/accounts', 0);
  const [f, setF] = useState({ display_name: '', username: '', email: '', phone: '', title: '', how: 'INVITE', password: '', days: 7 });
  const [picked, setPicked] = useState<string[]>([]), [scope, setScope] = useState('TENANT'), [ids, setIds] = useState<string[]>([]);
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false), [result, setResult] = useState<Row | null>(null);
  const byCode: Record<string, Row> = Object.fromEntries((roles?.items ?? []).map((r: Row) => [r.code, r]));
  const direct = settings?.effective?.grant_approval === 'DIRECT';
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setBusy(true);
    try {
      if (f.how === 'INVITE') {
        const r = await api(`${A}/invites`, 'POST', { purpose: 'JOIN', role_code: picked[0] ?? null, days: f.days, note: `for ${f.display_name || f.email}`, email: f.email || null, name: f.display_name });
        setResult({ ...r, invited: true }); done(); return;
      }
      const tenantScope = scope === 'TENANT';
      const added = await api(`${A}/members`, 'POST', { username: f.username, display_name: f.display_name || null, email: f.email || null, password: f.password || null,
        role_code: tenantScope ? picked[0] ?? null : null });
      const mid = added.membership.id;
      if (f.phone || f.title) await api(`${A}/people/${mid}`, 'PUT', { phone: f.phone || null, title: f.title || null });
      for (const code of tenantScope ? picked.slice(1) : picked)
        await api(`${A}/grants`, 'POST', { membership_id: mid, role_code: code, scope_kind: scope, scope_ids: ids, reason: 'added with the person' });
      setResult({ username: added.user.username, created: !!f.password }); done();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  if (result) return <Dialog title="Person added" onClose={onClose}><div className="acc-form">
    {result.invited ? <OneTime code={result.code} link={result.link} note={<>{result.emailed ? <>The invitation was e-mailed to <b>{f.email}</b>. </> : result.email_configured === false && f.email
      ? <>E-mail is not set up on this server (COREI_SMTP_HOST): send the link yourself. </> : null}They open the link, choose their login and password, and join with the chosen role. Valid {f.days} days; listed under Invitations.</>} />
      : <div className="acc-effect"><b>{result.username}</b> was added.{result.created ? ' Give them their login and temporary password; they choose their own at first sign-in.' : ' They already had a login and now belong to this organisation.'}</div>}
    <div className="acc-actions"><button className="primary" onClick={onClose}>Done</button></div></div></Dialog>;
  return <Dialog title="Add person" onClose={onClose} wide>
    <form className="acc-form" onSubmit={submit}>
      <div className="acc-grid three">
        <label>Full name<input value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} autoFocus /></label>
        <label>E-mail{f.how === 'INVITE' ? ' (the invitation is sent here)' : ''}<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
        <label>Job title<input value={f.title} placeholder="FX dealer" onChange={e => setF({ ...f, title: e.target.value })} disabled={f.how === 'INVITE'} /></label></div>
      <fieldset className="acc-fieldset"><legend>Sign-in</legend>
        <div className="acc-inline"><label className="acc-check"><input type="radio" name="how" checked={f.how === 'INVITE'} onChange={() => setF({ ...f, how: 'INVITE' })} /> Invite: they choose their own login and password (recommended)</label>
          <label className="acc-check"><input type="radio" name="how" checked={f.how === 'PASSWORD'} onChange={() => setF({ ...f, how: 'PASSWORD' })} /> Create the login now with a temporary password</label></div>
        {f.how === 'PASSWORD' ? <div className="acc-grid three">
          <label>Login<input required pattern="[A-Za-z0-9._@\-]{3,80}" title="3 to 80 letters, digits, . _ @ -" value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></label>
          <label>Temporary password (empty if the login exists)<input type="password" autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></label>
          <label>Phone<input type="tel" value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></label></div>
          : <label>Invitation valid for (days)<input type="number" min={1} max={90} value={f.days} onChange={e => setF({ ...f, days: Number(e.target.value) })} /></label>}
      </fieldset>
      <fieldset className="acc-fieldset"><legend>Roles {f.how === 'INVITE' ? '(one, given on joining)' : '(one or more)'}</legend>
        <RolePicker roles={roles?.items ?? []} offered={roles?.offered ?? []} value={picked} set={setPicked} single={f.how === 'INVITE'} /></fieldset>
      {f.how === 'PASSWORD' && <AccountPicker accounts={accs?.items ?? []} groups={[]} scope={scope} setScope={setScope} ids={ids} setIds={setIds} />}
      <div className="acc-effect">{f.how === 'INVITE' ? <>An invitation {f.email ? <>for <b>{f.email}</b></> : 'link'} is created</> : <><b>{f.display_name || f.username || 'This person'}</b> will be added</>}
        {picked.length ? <> as <b>{picked.map(c => byCode[c]?.name ?? c).join(', ')}</b></> : ' with no role yet'}.
        {picked.length > 0 && f.how === 'PASSWORD' && (direct ? ' Roles are active at once.' : ' Roles wait for a second administrator.')} Trading limits are set on their page.</div>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button>
        <button className="primary" disabled={busy || (scope !== 'TENANT' && !ids.length)}>{f.how === 'INVITE' ? 'Create invitation' : 'Add person'}</button></div>
    </form></Dialog>;
}

function ImportPeople({ onClose, done }: { onClose: () => void; done: () => void }) {
  const [text, setText] = useState('login,name,email,role\n'), [mode, setMode] = useState('INVITE'), [days, setDays] = useState(14);
  const [err, setErr] = useState<string | string[]>(''), [out, setOut] = useState<Row | null>(null), [busy, setBusy] = useState(false);
  const rows = text.trim().split('\n').filter(l => l.trim() && !/^login,/i.test(l));
  if (out) return <Dialog title="People imported" onClose={onClose} wide><div className="acc-form">
    <div className="acc-effect ok">{out.created} {out.mode === 'INVITE' ? 'invitation(s) created' : 'login(s) created'}. {out.note}</div>
    <table className="cfg-table acc-table"><thead><tr><th>Login</th><th>{out.mode === 'INVITE' ? 'Link' : 'Temporary password'}</th><th>{out.mode === 'INVITE' ? 'E-mailed' : ''}</th></tr></thead>
      <tbody>{out.people.map((p: Row) => <tr key={p.login}><td>{p.login}</td><td><code>{p.link ?? p.temporary_password}</code></td><td>{out.mode === 'INVITE' ? (p.emailed ? 'Yes' : 'No') : ''}</td></tr>)}</tbody></table>
    <div className="acc-actions"><button onClick={() => downloadCsv('corei-import-result.csv', ['login', out.mode === 'INVITE' ? 'link' : 'temporary password', 'emailed'],
      out.people.map((p: Row) => [p.login, p.link ?? p.temporary_password, p.emailed ?? '']))}>Download</button><button className="primary" onClick={onClose}>Done</button></div></div></Dialog>;
  return <Dialog title="Import a list of people" onClose={onClose} wide>
    <form className="acc-form" onSubmit={async e => { e.preventDefault(); setBusy(true); setErr('');
      try { setOut(await api(`${A}/people/import`, 'POST', { csv: text, mode, days })); done(); }
      catch (x) { const m = (x as Error).message; try { const d = JSON.parse(m); setErr(d.errors ?? m); } catch { setErr(m); } } finally { setBusy(false); } }}>
      <div className="acc-inline"><label className="acc-check"><input type="radio" checked={mode === 'INVITE'} onChange={() => setMode('INVITE')} /> Invitations (e-mailed when an address is given)</label>
        <label className="acc-check"><input type="radio" checked={mode === 'PASSWORD'} onChange={() => setMode('PASSWORD')} /> Logins with temporary passwords</label>
        {mode === 'INVITE' && <label className="acc-check">valid <input type="number" min={1} max={90} value={days} onChange={e => setDays(Number(e.target.value))} style={{ width: 60 }} /> days</label>}</div>
      <label>One person per line: login, name, e-mail, role code (e.g. TRADER). A CSV file can be opened here.
        <input type="file" accept=".csv,text/csv" onChange={e => { const file = e.target.files?.[0]; if (file) void file.text().then(setText); }} />
        <textarea className="acc-code" rows={10} value={text} onChange={e => setText(e.target.value)} /></label>
      <div className="acc-effect">{rows.length} person(s). Every line is checked first; nothing is created if one is wrong.</div>
      {Array.isArray(err) ? <ul className="cfg-error">{err.map(x => <li key={x}>{x}</li>)}</ul> : err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button><button className="primary" disabled={busy || !rows.length}>Import {rows.length}</button></div>
    </form></Dialog>;
}

export function InvitationsTable({ path = `${A}/invites`, act = A, filter }: { path?: string; act?: string; filter?: (i: Row) => boolean }) {
  const [d, error, reload] = useData<Row>(path, 30_000);
  const [st, setSt] = useState('PENDING');
  const [fresh, setFresh] = useState<Row | null>(null);
  const [confirm, ask] = useConfirm(reload);
  if (!d) return error ? <Msg error={error} /> : <Loading what="invitations" />;
  const rows = (d.items ?? []).filter((i: Row) => (!st || i.state === st) && (!filter || filter(i)));
  return <div className="acc-page">
    <div className="acc-filters"><select aria-label="Invitation state" value={st} onChange={e => setSt(e.target.value)}><option value="PENDING">Pending</option><option value="USED">Used</option>
      <option value="EXPIRED">Expired</option><option value="REVOKED">Revoked</option><option value="">All</option></select></div>
    {!rows.length ? <Empty text={st === 'PENDING' ? 'No pending invitations.' : 'None.'} /> :
      <table className="cfg-table acc-table"><thead><tr>{path.includes('platform') && <th>Organisation</th>}<th>For</th><th>Role or access</th><th>State</th><th>Created</th><th>Expires</th><th /></tr></thead>
        <tbody>{rows.map((i: Row) => <tr key={i.id}>{path.includes('platform') && <td>{i.tenant_name ?? nice(i.purpose)}</td>}
          <td><b>{i.invited_name || '–'}</b>{i.email ? <><br /><small>{i.email}{i.sent_at ? ' · e-mailed' : ''}</small></> : null}</td>
          <td>{i.scope?.access ? `${i.scope.access === 'TRADE' ? 'View and trade' : 'View'} ${i.scope.accounts?.length ?? 0} account(s)` : i.role_code ? nice(i.role_code) : nice(i.purpose)}</td>
          <td>{status(i.state)}{i.used_by ? <small> by {i.used_by}</small> : null}</td><td>{when(i.created_at)}<br /><small>{i.created_by}</small></td><td>{when(i.expires_at)}</td>
          <td className="acc-actions">{i.state === 'PENDING' || i.state === 'EXPIRED' ? <button onClick={async () => setFresh(await api(`${act}${path.includes('platform') ? '/platform' : ''}/invites/${i.id}/resend`, 'POST', { days: 7 }))}>Resend</button> : null}
            {i.state === 'PENDING' && <button className="danger" onClick={() => ask({ title: 'Revoke invitation', confirm: 'Revoke', danger: true, effect: <>The link and code stop working at once.</>,
              run: reason => api(`${act}${path.includes('platform') ? '/platform' : ''}/invites/${i.id}/revoke`, 'POST', { reason }) })}>Revoke</button>}</td></tr>)}</tbody></table>}
    {fresh && <Dialog title="Invitation sent again" onClose={() => { setFresh(null); reload(); }}><div className="acc-form">
      <OneTime code={fresh.code} link={fresh.link} note={<>{fresh.emailed ? 'E-mailed again. ' : ''}The earlier link no longer works. Valid until {when(fresh.expires_at)}.</>} />
      <div className="acc-actions"><button className="primary" onClick={() => { setFresh(null); reload(); }}>Done</button></div></div></Dialog>}
    {confirm}
  </div>;
}

function Groups({ people, manage }: { people: Row[]; manage: boolean }) {
  const [d, error, reload] = useData<Row>(`${A}/groups`, 60_000);
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [edit, setEdit] = useState<Row | null>(null), [grant, setGrant] = useState<Row | null>(null);
  const [err, msg, act] = useAct(reload);
  const [confirm, ask] = useConfirm(reload);
  if (!d) return error ? <Msg error={error} /> : <Loading what="groups" />;
  return <div className="acc-page">
    {manage && <Bar><button className="primary" onClick={() => setEdit({ name: '', description: '', members: [] })}>New group</button></Bar>}
    {!(d.items ?? []).length ? <Empty text="No groups yet: a group (desk, team) gets a role for everyone in it at once." /> :
      <table className="cfg-table acc-table"><thead><tr><th>Group</th><th>People</th><th /></tr></thead>
        <tbody>{d.items.map((g: Row) => <tr key={g.id}><td><b>{g.name}</b>{g.description ? <><br /><small>{g.description}</small></> : null}</td>
          <td>{(g.members ?? []).map((m: Row) => m.display_name || m.username).join(', ') || '–'}</td>
          <td className="acc-actions">{manage && <><button onClick={() => setGrant(g)}>Give a role</button><button onClick={() => setEdit({ ...g, members: (g.members ?? []).map((m: Row) => m.membership_id) })}>Edit</button>
            <button className="danger" onClick={() => ask({ title: `Delete ${g.name}`, confirm: 'Delete', danger: true, reason: false, effect: <>The group is deleted; people keep the roles they were given.</>,
              run: () => api(`${A}/groups/${g.id}`, 'DELETE') })}>Delete</button></>}</td></tr>)}</tbody></table>}
    {edit && <Dialog title={edit.id ? `Edit ${edit.name}` : 'New group'} onClose={() => setEdit(null)} wide><form className="acc-form" onSubmit={e => { e.preventDefault();
      void act(() => api(edit.id ? `${A}/groups/${edit.id}` : `${A}/groups`, edit.id ? 'PUT' : 'POST', { name: edit.name, description: edit.description, members: edit.members }), 'Saved.').then(ok => { if (ok) setEdit(null); }); }}>
      <div className="acc-grid two"><label>Name<input required value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} autoFocus /></label>
        <label>What it is<input value={edit.description} onChange={e => setEdit({ ...edit, description: e.target.value })} placeholder="FX desk, London" /></label></div>
      <fieldset className="acc-fieldset"><legend>People ({edit.members.length})</legend><div className="acc-checks">{people.filter(p => p.status !== 'ENDED').map(p => <label key={p.id}>
        <input type="checkbox" checked={edit.members.includes(p.id)} onChange={e => setEdit({ ...edit, members: e.target.checked ? [...edit.members, p.id] : edit.members.filter((x: string) => x !== p.id) })} /> {p.display_name || p.username}</label>)}</div></fieldset>
      <Msg error={err} notice={msg} />
      <div className="acc-actions"><button type="button" onClick={() => setEdit(null)}>Cancel</button><button className="primary">Save group</button></div></form></Dialog>}
    {grant && <Dialog title={`Give a role to ${grant.name}`} onClose={() => setGrant(null)}><form className="acc-form" onSubmit={e => { e.preventDefault(); const fd = new FormData(e.currentTarget);
      void act(async () => { const r = await api(`${A}/groups/${grant.id}/grant`, 'POST', { role_code: fd.get('role'), reason: fd.get('reason') || 'role for the group' });
        if (r.skipped?.length) throw new Error(`${r.granted} given; ${r.skipped.length} skipped: ${r.skipped.map((s: Row) => s.reason).join('; ')}`); }, 'Role given to everyone in the group.'); }}>
      <label>Role<select name="role">{(roles?.items ?? []).filter((r: Row) => r.kind !== 'LEGACY' && r.code !== 'OWNER').map((r: Row) => <option key={r.code} value={r.code}>{r.name}</option>)}</select></label>
      <label>Reason<input name="reason" placeholder="desk roles" /></label>
      <div className="acc-effect">Each of the {(grant.members ?? []).length} people gets the role on all accounts; your organisation's approval rule applies to each.</div>
      <Msg error={err} notice={msg} />
      <div className="acc-actions"><button type="button" onClick={() => setGrant(null)}>Close</button><button className="primary">Give role</button></div></form></Dialog>}
    {confirm}
  </div>;
}

/* ---------- the person page ---------- */

function AddRole({ person, onClose, done }: { person: Row; onClose: () => void; done: () => void }) {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [settings] = useData<Row>(`${A}/settings`, 0);
  const [picked, setPicked] = useState<string[]>([]), [scope, setScope] = useState('TENANT'), [ids, setIds] = useState<string[]>([]);
  const [ends, setEnds] = useState(''), [reason, setReason] = useState('');
  const [err, , act] = useAct();
  const byCode: Record<string, Row> = Object.fromEntries((roles?.items ?? []).map((r: Row) => [r.code, r]));
  const direct = settings?.effective?.grant_approval === 'DIRECT';
  return <Dialog title={`Add a role for ${person.display_name || person.username}`} onClose={onClose} wide>
    <form className="acc-form" onSubmit={async e => { e.preventDefault();
      if (await act(async () => { for (const code of picked) await api(`${A}/grants`, 'POST', { membership_id: person.membership_id, role_code: code, scope_kind: scope, scope_ids: ids, ends_at: iso(ends), reason }); }, 'Saved.')) { done(); onClose(); } }}>
      <RolePicker roles={roles?.items ?? []} offered={roles?.offered ?? []} value={picked} set={setPicked} />
      <AccountPicker accounts={person.accounts ?? []} groups={person.account_groups ?? []} scope={scope} setScope={setScope} ids={ids} setIds={setIds} />
      <div className="acc-grid two"><label>Until (optional: cover, interns)<input type="datetime-local" value={ends} onChange={e => setEnds(e.target.value)} /></label>
        <label>Reason<input value={reason} onChange={e => setReason(e.target.value)} placeholder="new desk, holiday cover…" /></label></div>
      <div className="acc-effect"><b>{person.display_name || person.username}</b> will get <b>{picked.map(c => byCode[c]?.name ?? c).join(', ') || '…'}</b> on {scope === 'TENANT' ? 'all accounts' : `${ids.length} chosen`}{ends ? ` until ${new Date(ends).toLocaleString()}` : ''}.
        {direct ? ' Active at once.' : ' Waits for a second administrator (you cannot approve your own proposal).'} Separation-of-duty rules may warn or block.</div>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button><button className="primary" disabled={!picked.length || (scope !== 'TENANT' && !ids.length)}>Add role</button></div>
    </form></Dialog>;
}

const LIMITS: [string, string][] = [['max_order_value', 'Largest order value'], ['max_order_qty', 'Largest order size (units or lots)'], ['max_position_qty', 'Largest position'],
  ['max_open_positions', 'Most open positions'], ['max_trades_per_day', 'Most trades a day'], ['max_gross_exposure', 'Largest total exposure'], ['max_daily_loss', 'Daily loss stop']];
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function LimitsForm({ p, reload, can, ask }: { p: Row; reload: () => void; can: boolean; ask: (a: Ask) => void }) {
  const L: Row = p.limits ?? {};
  const [f, setF] = useState<Row>({ ...Object.fromEntries(LIMITS.map(([k]) => [k, L[k] ?? ''])), live_allowed: L.live_allowed !== false, markets: L.markets ?? [],
    instruments: (L.instruments ?? []).join(', '), hours_on: !!L.hours, hours: L.hours ?? { start: '09:00', end: '17:00', tz: 'UTC', days: [0, 1, 2, 3, 4] },
    account_limits: L.account_limits ?? {}, limit_currency: L.limit_currency ?? 'USD', title: p.title ?? '' });
  const set = (k: string, v: unknown) => setF({ ...f, [k]: v });
  const capRow = (key: string, label: ReactNode) => { const c: Row = f.account_limits[key] ?? {};
    const put = (k: string, v: string) => set('account_limits', { ...f.account_limits, [key]: { ...c, [k]: v } });
    return <tr key={key}><td>{label}</td><td><input aria-label={`Largest order size on ${key}`} inputMode="decimal" disabled={!can} value={c.max_order_qty ?? ''} placeholder="no cap" onChange={e => put('max_order_qty', e.target.value)} /></td>
      <td><input aria-label={`Largest order value on ${key}`} inputMode="decimal" disabled={!can} value={c.max_order_value ?? ''} placeholder="no cap" onChange={e => put('max_order_value', e.target.value)} /></td></tr>; };
  const words = [...LIMITS.filter(([k]) => f[k]).map(([k, l]) => `${l.toLowerCase()} ${f[k]}`), f.live_allowed ? 'live accounts allowed' : 'demo and paper only',
    f.markets.length ? `${f.markets.length} market(s)` : 'every market', f.instruments ? `only ${f.instruments}` : 'every instrument', f.hours_on ? `${f.hours.start}–${f.hours.end} ${f.hours.tz}` : 'any time'];
  const body = () => ({ ...Object.fromEntries(LIMITS.map(([k]) => [k, f[k] || null])), live_allowed: f.live_allowed, markets: f.markets,
    instruments: String(f.instruments).split(',').map((x: string) => x.trim()).filter(Boolean), hours: f.hours_on ? f.hours : null,
    account_limits: Object.fromEntries(Object.entries(f.account_limits as Row).map(([k, v]) => [k, Object.fromEntries(Object.entries(v as Row).filter(([, x]) => x !== '' && x != null))])
      .filter(([, v]) => Object.keys(v as Row).length)), limit_currency: f.limit_currency, title: f.title });
  return <form className="acc-form" onSubmit={e => { e.preventDefault(); ask({ title: 'Save trading limits', confirm: 'Save limits',
    effect: <><b>{p.display_name || p.username}</b>: {words.join('; ')}. Checked before any order is sent. Loosening a limit on a live account may need a second risk approver.</>,
    run: reason => api(`${A}/people/${p.membership_id}/limits`, 'PUT', { ...body(), reason }) }); }}>
    <div className="acc-grid three">{LIMITS.map(([k, l]) => <label key={k}>{l}<input inputMode="decimal" disabled={!can} value={f[k]} onChange={e => set(k, e.target.value)} placeholder="no personal limit" /></label>)}
      <label>Currency of value limits<CurrencySelect value={f.limit_currency} set={v => set('limit_currency', v)} disabled={!can} /></label>
      <label>Job title (shown on Team)<input disabled={!can} value={f.title} onChange={e => set('title', e.target.value)} placeholder="FX dealer" /></label></div>
    <label className="acc-check"><input type="checkbox" disabled={!can} checked={f.live_allowed} onChange={e => set('live_allowed', e.target.checked)} /> May trade live (real-money) accounts</label>
    <fieldset className="acc-fieldset"><legend>Markets (none ticked = every market)</legend>
      <div className="acc-checks">{(p.markets ?? []).map((m: Row) => <label key={m.code}><input type="checkbox" disabled={!can} checked={f.markets.includes(m.code)}
        onChange={e => set('markets', e.target.checked ? [...f.markets, m.code] : f.markets.filter((x: string) => x !== m.code))} /> {m.name}</label>)}</div></fieldset>
    <label>Only these instruments (symbols, comma separated; empty = all)<input disabled={!can} value={f.instruments} onChange={e => set('instruments', e.target.value.toUpperCase())} placeholder="EURUSD, NIFTY, AAPL" /></label>
    <fieldset className="acc-fieldset"><legend><label className="acc-check"><input type="checkbox" disabled={!can} checked={f.hours_on} onChange={e => set('hours_on', e.target.checked)} /> Trading hours</label></legend>
      {f.hours_on && <div className="acc-inline"><input type="time" aria-label="From" disabled={!can} value={f.hours.start} onChange={e => set('hours', { ...f.hours, start: e.target.value })} /> to
        <input type="time" aria-label="To" disabled={!can} value={f.hours.end} onChange={e => set('hours', { ...f.hours, end: e.target.value })} />
        <select aria-label="Time zone" disabled={!can} value={f.hours.tz} onChange={e => set('hours', { ...f.hours, tz: e.target.value })}>{TIME_ZONES.map(z => <option key={z}>{z}</option>)}</select>
        {DAYS.map((d, i) => <label key={d} className="acc-check"><input type="checkbox" disabled={!can} checked={(f.hours.days ?? []).includes(i)}
          onChange={e => set('hours', { ...f.hours, days: e.target.checked ? [...(f.hours.days ?? []), i] : (f.hours.days ?? []).filter((x: number) => x !== i) })} />{d}</label>)}</div>}</fieldset>
    <fieldset className="acc-fieldset"><legend>Caps per account (or for all live / all demo accounts)</legend>
      <table className="cfg-table acc-table"><thead><tr><th>Where</th><th>Largest order size</th><th>Largest order value ({f.limit_currency})</th></tr></thead>
        <tbody>{capRow('LIVE', 'All live accounts')}{capRow('DEMO', 'All demo accounts')}{(p.accounts ?? []).map((a: Row) => capRow(a.id, <>{a.code} <small>{a.name} · {String(a.environment ?? '').toLowerCase()}</small></>))}</tbody></table></fieldset>
    <small className="cfg-note">Organisation, account and strategy limits still apply on top. More limit kinds (losing streak, holding time…): Risk › Limits, scope “User”.</small>
    {can && <div className="acc-actions"><button className="primary">Save limits</button></div>}
  </form>;
}

function PersonActivity({ username }: { username: string }) {
  const [kindF, setKind] = useState(''), [since, setSince] = useState('');
  const q = new URLSearchParams({ person: username, ...(kindF ? { kind: kindF } : {}), ...(since ? { since: new Date(since).toISOString() } : {}) });
  const [d, error] = useData<Row>(`${A}/activity?${q}`, 60_000);
  return <><div className="acc-filters"><select aria-label="Kind" value={kindF} onChange={e => setKind(e.target.value)}><option value="">Everything</option><option value="SIGN_IN">Sign-ins</option>
    <option value="ROLES">Roles</option><option value="PEOPLE">People</option><option value="SETTINGS">Settings</option></select>
    <label className="acc-check">From <input type="date" value={since} onChange={e => setSince(e.target.value)} /></label></div>
    {!d ? (error ? <Msg error={error} /> : <Loading />) : <ActivityRows rows={d.items ?? []} empty={`Nothing recorded for ${username}.`} />}</>;
}

export const ACTION_WORD: Record<string, string> = { ...SIGN, ADD_MEMBER: 'Added a person', PROPOSE: 'Proposed a role', APPROVE: 'Approved a role', REJECT: 'Refused a role', END: 'Ended a role',
  SET_RESTRICTIONS: 'Changed trading limits', INVITE: 'Created an invitation', CREATE: 'Created', UPDATE: 'Changed', EDIT_PERSON: 'Edited details', EDIT_PROFILE: 'Edited own profile',
  PLATFORM_ENTER: 'Developer team entered', PLATFORM_LEAVE: 'Developer team left', SIGN_UP: 'Signed up', TIER_MOVE: 'Moved isolation tier', ENDED: 'Removed from the organisation',
  SUSPENDED: 'Suspended', ACTIVE: 'Reinstated', REVOKE: 'Revoked an invitation', RESEND: 'Sent an invitation again', MAKE_OWNER: 'Made an owner', REQUIRE_MFA: 'Changed the two-factor rule',
  SETTINGS: 'Changed settings', PROFILE: 'Changed organisation details', CLOSE: 'Closed the organisation', DELETE: 'Deleted', SAVE: 'Saved a group', REVIEW_CONFIRM: 'Kept a role (review)',
  DROP_CLASSIC_ROLES: 'Dropped classic roles' };
const ENTITY: Record<string, string> = { membership: 'membership', grant: 'role', user: 'login', role: 'role definition', sod_rule: 'duty rule', invite: 'invitation', organisation: 'organisation',
  group: 'group', consent: 'platform access', settings: 'settings', delegation: 'shared access' };

export function ActivityRows({ rows, empty }: { rows: Row[]; empty: string }) {
  if (!rows.length) return <Empty text={empty} />;
  return <table className="cfg-table acc-table acc-activity"><thead><tr><th>When</th><th>Who</th><th>What</th><th>About</th><th>Address</th><th>Reason</th></tr></thead>
    <tbody>{rows.map((r: Row, i: number) => <tr key={i} className={/FAILED|BLOCKED/.test(r.action) ? 'acc-bad' : ''}><td>{when(r.at)}</td><td>{r.actor ?? ''}</td>
      <td>{ACTION_WORD[r.action] ?? nice(r.action)}</td><td>{r.subject || ENTITY[r.entity] || r.entity}</td><td>{r.ip || ''}</td><td><small>{r.reason}</small></td></tr>)}</tbody></table>;
}

function ResetPassword({ p, url, onClose, done }: { p: Row; url: string; onClose: () => void; done: () => void }) {
  const [pw, setPw] = useState(''), [reason, setReason] = useState('');
  const [err, msg, act] = useAct(done);
  return <Dialog title={`Reset password for ${p.display_name || p.username}`} onClose={onClose}>
    <form className="acc-form" onSubmit={e => { e.preventDefault(); void act(() => api(url, 'POST', url.includes('/platform/') ? { action: 'RESET_PASSWORD', temporary_password: pw, reason }
      : { temporary_password: pw, reason }), 'Password reset: give them the temporary password.'); }}>
      <div className="acc-effect">Their sessions end, any lock clears, and they choose a new password at the next sign-in.</div>
      <label>Temporary password<input type="password" autoComplete="new-password" required minLength={6} value={pw} onChange={e => setPw(e.target.value)} autoFocus /></label>
      <label>Reason<input required minLength={3} value={reason} onChange={e => setReason(e.target.value)} /></label>
      <Msg error={err} notice={msg} />
      <div className="acc-actions"><button type="button" onClick={onClose}>Close</button><button className="primary" disabled={!!msg}>Reset password</button></div>
    </form></Dialog>;
}

function EditPerson({ p, url, onClose, done }: { p: Row; url: string; onClose: () => void; done: () => void }) {
  const [f, setF] = useState({ display_name: p.display_name ?? '', email: p.email ?? '', phone: p.phone ?? '', title: p.title ?? '' });
  const [err, msg, act] = useAct(done);
  const own = p.sign_in_managed_here || url.includes('/platform/');
  return <Dialog title={`Edit ${p.display_name || p.username}`} onClose={onClose}>
    <form className="acc-form" onSubmit={e => { e.preventDefault(); const body = own ? f : { title: f.title };
      void act(() => api(url, url.includes('/platform/') ? 'POST' : 'PUT', url.includes('/platform/') ? { action: 'EDIT', ...body, reason: 'edited from the platform' } : body), 'Saved.'); }}>
      {!own && <div className="acc-effect">{p.username}'s login belongs to another organisation: its name, e-mail and phone are changed there. The job title is yours to set.</div>}
      <label>Full name<input disabled={!own} value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} /></label>
      <label>E-mail<input type="email" disabled={!own} value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      <label>Phone<input type="tel" disabled={!own} value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></label>
      <label>Job title<input value={f.title} onChange={e => setF({ ...f, title: e.target.value })} /></label>
      <Msg error={err} notice={msg} />
      <div className="acc-actions"><button type="button" onClick={onClose}>Close</button><button className="primary">Save</button></div></form></Dialog>;
}

/* tenant: set when the platform opens a person in another organisation (actions go through /platform/tenants/...). */
export function PersonPage({ id, back, me, crumbs, tenant }: { id: string; back: () => void; me: Row; crumbs: [string, (() => void) | null][]; tenant?: string }) {
  const base = tenant ? `${A}/platform/tenants/${tenant}/people/${id}` : `${A}/people/${id}`;
  const [p, error, reload] = useData<Row>(base, 30_000);
  const [tab, setTab] = useState('roles');
  const [dialog, setDialog] = useState('');
  const [confirm, ask] = useConfirm(reload);
  const has = (x: string) => !!tenant || (me.permissions ?? []).includes(x);
  const manage = has('org.members.manage');
  if (!p) return <div className="acc-page"><DetailHeader crumbs={crumbs} title="…" /><Msg error={error} />{!error && <Loading what="the person" />}</div>;
  const name = p.display_name || p.username, self = p.username === me.username;
  const grants = ownerFirst(p.grants ?? []), isOwner = grants.some(g => g.role_code === 'OWNER' && g.status === 'ACTIVE');
  const amOwner = !!tenant || (me.grants ?? []).some((g: Row) => g.role_code === 'OWNER' && g.status === 'ACTIVE');
  const signIn = !!tenant || p.sign_in_managed_here;
  const why = self ? 'You cannot do this to yourself: another administrator does it.' : '';
  const post = (path: string, body: Row) => tenant ? api(base, 'POST', body) : api(`${A}/people/${id}/${path}`, 'POST', body);
  const act = (title: string, path: string, body: Row, effect: ReactNode, danger = false, typeName?: string) => ask({ title, confirm: title.split(' ')[0], danger, effect, typeName,
    run: reason => post(path, { ...body, reason }) });
  const locked = p.user_status === 'DISABLED';
  return <div className="acc-page">
    <DetailHeader crumbs={[...crumbs, [name, null]]} title={name} sub={<>{p.username}{p.title ? ` · ${p.title}` : ''}{p.email ? ` · ${p.email}` : ''}{p.phone ? ` · ${p.phone}` : ''}</>}
      pills={<>{status(p.status)}{isOwner && tag('Owner', 'ok')}{p.two_factor ? tag('Two-factor on', 'ok') : tag('Two-factor off', 'warn')}{locked && status('LOCKED')}{p.must_change_password && tag('Temporary password', 'warn')}</>}
      actions={<>{manage && p.status === 'ACTIVE' && !tenant && <button className="primary" onClick={() => setDialog('role')}>Add role</button>}
        {manage && <button onClick={() => setDialog('edit')}>Edit</button>}
        {manage && (signIn ? <button onClick={() => setDialog('reset')}>Reset password</button>
          : <button disabled title={`${p.username}'s login belongs to another organisation or the platform: it is reset there, or by the platform owner (Platform › Logins).`}>Reset password</button>)}
        {manage && !tenant && signIn && <button onClick={() => ask({ title: `Rename login ${p.username}`, confirm: 'Rename', effect: <><b>{name}</b> signs in with the new login from now on; their sessions end. Roles, accounts and history stay; the audit keeps the old name.</>,
          extra: (set, v) => <label>New login<input required pattern="[A-Za-z0-9._@\-]{3,80}" autoComplete="off" value={v.login ?? ''} onChange={e => set('login', e.target.value.trim())} /><small>3–80 letters, digits, . _ @ -</small></label>,
          run: (reason, x) => post('rename', { new_login: x.login, reason }) })}>Rename login</button>}
        {(manage || has('security.sessions.manage')) && <button onClick={() => act(`Sign ${name} out everywhere`, 'end-sessions', tenant ? { action: 'END_SESSIONS' } : {}, <>Every session of <b>{name}</b> ends now ({p.sessions?.active ?? 0} active).</>)}>Sign out everywhere</button>}
        {amOwner && !isOwner && p.status === 'ACTIVE' && <button onClick={() => ask({ title: `Make ${name} an owner`, confirm: 'Make owner', danger: true,
          effect: <><b>{name}</b> gets every permission in this organisation, including adding administrators.</>,
          extra: tenant ? undefined : (set, v) => <label className="acc-check"><input type="checkbox" checked={!!v.step_down} onChange={e => set('step_down', e.target.checked)} /> I step down as owner (transfer ownership)</label>,
          run: (reason, x) => tenant ? api(base, 'POST', { action: 'MAKE_OWNER', reason }) : api(`${A}/people/${id}/make-owner`, 'POST', { reason, step_down: !!x.step_down }) })}>Make owner</button>}</>} />
    {!signIn && <p className="cfg-note">{p.username}'s login belongs to another organisation (or the platform): its password, two-factor and lock are managed there. Roles and limits here are yours to set.</p>}
    <Tabs tabs={[['roles', `Roles & accounts (${grants.length})`], ['limits', 'Trading limits'], ['security', 'Security'], ['activity', 'Activity']]} value={tab} set={setTab} />
    {tab === 'roles' && (!grants.length ? <Empty text={`${name} has no role yet.`}>{manage && !tenant && <button className="primary" onClick={() => setDialog('role')}>Add role</button>}</Empty> :
      <table className="cfg-table acc-table"><thead><tr><th>Role</th><th>What it is for</th><th>Accounts</th><th>Status</th><th>Approved by</th><th>Until</th><th /></tr></thead>
        <tbody>{grants.map((g: Row) => <tr key={g.id}><td><b>{g.role_name}</b></td><td><small>{g.summary}</small>{g.sod_note && <><br /><small className="cfg-error">{g.sod_note}</small></>}</td>
          <td>{g.scope_text}</td><td>{status(g.status)}</td><td>{g.status === 'PROPOSED' ? <small>asked by {g.proposed_by}</small> : g.approved_by ?? '–'}</td><td>{g.ends_at ? when(g.ends_at) : 'No end date'}</td>
          <td className="acc-actions">{g.status === 'PROPOSED' && has('org.grants.approve') && g.proposed_by !== me.username && !tenant && <>
            <button className="primary" onClick={() => ask({ title: `Approve ${g.role_name} for ${name}`, confirm: 'Approve', reason: false, effect: <>{name} gets <b>{g.role_name}</b> on {g.scope_text}.</>,
              run: () => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: true }) })}>Approve</button>
            <button onClick={() => ask({ title: `Refuse ${g.role_name}`, confirm: 'Refuse', effect: <>The proposal is refused.</>, run: reason => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: false, note: reason }) })}>Refuse</button></>}
            {g.status === 'ACTIVE' && manage && !tenant && !(g.role_code === 'OWNER' && self) && <button className="danger" onClick={() => ask({ title: `End ${g.role_name}`, confirm: 'End role', danger: true,
              effect: <>{name} loses <b>{g.role_name}</b> now.</>, run: reason => api(`${A}/grants/${g.id}/end`, 'POST', { reason }) })}>End</button>}</td></tr>)}</tbody></table>)}
    {tab === 'roles' && <p className="cfg-note">Accounts {name} can use: {(p.accounts ?? []).length ? grants.some(g => g.scope_kind === 'TENANT' && g.status === 'ACTIVE') ? `all ${(p.accounts ?? []).length} (${(p.accounts ?? []).map((a: Row) => a.code).join(', ')})`
      : grants.map(g => g.scope_text).join(', ') : 'none yet'}.</p>}
    {tab === 'limits' && (tenant ? <p className="cfg-note">Trading limits are set inside the organisation (Enter it, then Team).</p>
      : <LimitsForm key={JSON.stringify(p.limits) + p.title} p={p} reload={reload} can={manage || has('risk.limit.edit')} ask={ask} />)}
    {tab === 'security' && <table className="cfg-table acc-table acc-kv"><tbody>
      <tr><th>Two-factor sign-in</th><td>{p.two_factor ? 'On' : self ? 'Off — set it up under My account' : `Off — ${name} sets it up from their account menu`}{p.limits?.require_two_factor ? ' · required for this person' : ''}</td>
        <td className="acc-actions">{manage && signIn && p.two_factor && <button onClick={() => act(`Reset two-factor for ${name}`, 'reset-two-factor', tenant ? { action: 'RESET_MFA' } : {}, <>{self ? 'Your' : `${name}'s`} two-factor is cleared (a lost phone) and {self ? 'you' : 'they'} are signed out; {self ? 'you set' : 'they set'} it up again at the next sign-in when it is required.</>, true)}>Reset two-factor</button>}
          {manage && !tenant && <button onClick={() => act(p.limits?.require_two_factor ? 'Stop requiring two-factor' : `Require two-factor for ${name}`, 'require-two-factor', { on: !p.limits?.require_two_factor },
            <>{p.limits?.require_two_factor ? `${name} follows the organisation's rule again.` : `${name} must set up two-factor at the next sign-in, whatever the organisation's rule.`}</>)}>{p.limits?.require_two_factor ? 'Stop requiring' : 'Require two-factor'}</button>}</td></tr>
      <tr><th>Password</th><td>{p.must_change_password ? (self ? 'Temporary: change it now' : 'Temporary: must be changed at the next sign-in') : self ? 'Set by you' : `Set by ${name}`}</td>
        <td className="acc-actions">{manage && signIn && <button onClick={() => setDialog('reset')}>Reset password</button>}</td></tr>
      <tr><th>Login</th><td>{locked ? 'Locked: cannot sign in' : 'Can sign in'}</td>
        <td className="acc-actions">{manage && signIn && (locked ? <button onClick={() => act(`Unlock ${name}`, 'lock', tenant ? { action: 'UNLOCK' } : { lock: false }, <>{name} can sign in again (failed-attempt lock-outs clear too).</>)}>Unlock</button>
          : <button disabled={self} title={why} onClick={() => act(`Lock ${name}`, 'lock', tenant ? { action: 'LOCK' } : { lock: true }, <>{name} cannot sign in anywhere until unlocked; sessions end now. Roles are kept.</>, true)}>Lock</button>)}</td></tr>
      <tr><th>Last sign-in</th><td>{when(p.last_sign_in, 'Never')}</td><td /></tr>
      <tr><th>Active sessions</th><td>{p.sessions?.active ?? 0}{p.sessions?.last_seen ? ` · last seen ${when(p.sessions.last_seen)}` : ''}</td><td /></tr>
      <tr><th>Sign-in managed</th><td>{p.sign_in_managed_here ? 'Here' : tenant ? 'By the platform (you)' : 'By their home organisation or the platform'}</td><td /></tr></tbody></table>}
    {tab === 'activity' && <PersonActivity username={p.username} />}
    {manage && <DangerZone items={[
      p.status === 'ACTIVE' ? [<><b>Suspend</b> — {name} cannot sign in to this organisation until reinstated; roles are kept.</>, <button className="danger" disabled={self} title={why}
        onClick={() => tenant ? act(`Suspend ${name}`, '', { action: 'SUSPEND' }, <>{name} is suspended in this organisation.</>, true)
          : ask({ title: `Suspend ${name}`, confirm: 'Suspend', danger: true, effect: <><b>{name}</b> cannot sign in to this organisation until reinstated. Roles are kept.</>,
            run: reason => api(`${A}/members/${p.membership_id}/status`, 'POST', { status: 'SUSPENDED', reason }) })}>Suspend</button>]
        : p.status === 'SUSPENDED' ? [<><b>Reinstate</b> — {name} can sign in again with the same roles.</>, <button onClick={() => tenant ? act(`Reinstate ${name}`, '', { action: 'ACTIVATE' }, <>{name} works again.</>)
          : ask({ title: `Reinstate ${name}`, confirm: 'Reinstate', effect: <>{name} can sign in again.</>, run: reason => api(`${A}/members/${p.membership_id}/status`, 'POST', { status: 'ACTIVE', reason }) })}>Reinstate</button>] : null,
      p.status !== 'ENDED' && [<><b>Remove</b> — every role ends, sessions close; history is kept. {signIn ? 'Optionally delete the login too (when it belongs to no other organisation).' : ''}</>,
        <button className="danger" disabled={self} title={why} onClick={() => ask({ title: `Remove ${name}`, confirm: 'Remove', danger: true, typeName: p.username,
          effect: <>Every role of <b>{name}</b> ends today and their sessions close. If they run desks or have working orders, reassign those first.</>,
          extra: signIn ? (set, v) => <label className="acc-check"><input type="checkbox" checked={!!v.delete_login} onChange={e => set('delete_login', e.target.checked)} /> Also delete the login {p.username} (it can no longer sign in anywhere; its records stay)</label> : undefined,
          run: (reason, x) => tenant ? api(base, 'POST', { action: 'REMOVE', reason, delete_login: !!x.delete_login }) : api(`${A}/people/${id}/remove`, 'POST', { reason, delete_login: !!x.delete_login }) })}>Remove</button>]]} />}
    {dialog === 'role' && <AddRole person={p} onClose={() => setDialog('')} done={reload} />}
    {dialog === 'edit' && <EditPerson p={p} url={base} onClose={() => setDialog('')} done={reload} />}
    {dialog === 'reset' && <ResetPassword p={p} url={tenant ? base : `${A}/people/${id}/reset-password`} onClose={() => setDialog('')} done={reload} />}
    {confirm}
  </div>;
}

/* ---------- Team ---------- */

const limitWords = (r: Row) => {
  const out = [r.live_allowed === false && 'no live', (r.markets ?? []).length && `${r.markets.length} market(s)`, (r.instruments ?? []).length && `${r.instruments.length} instrument(s)`,
    r.hours && `${r.hours.start}–${r.hours.end}`, Object.keys(r.account_limits ?? {}).length && 'account caps'].filter(Boolean);
  return out.length ? out.join(' · ') : 'No personal limits';
};

export default function Team({ me, initialPerson }: { me: Row; initialPerson?: string }) {
  const [d, error, reload] = useData<Row>(`${A}/members`, 30_000);
  const [ov, , reloadOv] = useData<Row>(`${A}/overview`, 30_000);
  const [accs] = useData<Row>('config/accounts', 120_000);
  const names = useRoleNames();
  const [q, setQ] = useState(''), [show, setShow] = useState('CURRENT'), [role, setRole] = useState(''), [acct, setAcct] = useState(''), [mfa, setMfa] = useState(''), [seen, setSeen] = useState('');
  const [dialog, setDialog] = useState(''), [view, setView] = useState('people');
  const [open, setOpenState] = useState<string | null>(() => initialPerson || urlParam('person') || null);
  const setOpen = (v: string | null) => { setOpenState(v); setUrlParam('person', v); };
  useEffect(() => { if (initialPerson) setUrlParam('person', initialPerson); }, [initialPerson]);
  useBackToList('members', () => { setOpen(null); setView('people'); });
  useEffect(() => () => setUrlParam('person', null), []);
  const manage = (me.permissions ?? []).includes('org.members.manage');
  const accounts: Row[] = accs?.items ?? [];
  const code = (aid: string) => accounts.find(a => a.id === aid)?.code ?? '?';
  const accountText = (m: Row) => { const gs: Row[] = (m.grants ?? []).filter((g: Row) => g.status === 'ACTIVE');
    return gs.some(g => g.scope_kind === 'TENANT') ? `All (${accounts.length})` : [...new Set(gs.flatMap(g => g.scope_ids ?? []))].map(code).join(', ') || '–'; };
  const items: Row[] = d?.items ?? [];
  const aud = useAudience();   // 1.39.0: Groups and Import are for firms (or "Show advanced screens")
  const old = (v?: string) => !v || Date.now() - new Date(v).getTime() > 30 * 86400_000;
  const filtered = items.filter((m: Row) => (show === 'ALL' || (show === 'CURRENT' ? m.status !== 'ENDED' : m.status === show))
    && (!q || `${m.username} ${m.display_name} ${m.email ?? ''} ${m.title ?? ''}`.toLowerCase().includes(q.toLowerCase()))
    && (!role || (m.grants ?? []).some((g: Row) => g.role_code === role)) && (!acct || accountText(m).includes(code(acct)) || accountText(m).startsWith('All'))
    && (!mfa || (mfa === 'on') === !!m.mfa) && (!seen || (seen === 'never' ? !m.last_login_at : old(m.last_login_at))));
  const [rows, th] = useSort(filtered, 'name', { name: m => (m.display_name || m.username).toLowerCase(), status: m => m.status, seen: m => m.last_login_at ?? '',
    roles: m => ownerFirst(m.grants ?? [])[0]?.role_code ?? 'zz', mfa: m => m.mfa ? 0 : 1 });
  if (open) return <PersonPage id={open} back={() => { setOpen(null); reload(); reloadOv(); }} me={me} crumbs={[['Team', () => { setOpen(null); reload(); }]]} />;
  const exportCsv = () => downloadCsv('team.csv', ['name', 'login', 'email', 'title', 'roles', 'accounts', 'limits', 'two-factor', 'status', 'last sign-in'],
    rows.map(m => [m.display_name, m.username, m.email, m.title, ownerFirst(m.grants ?? []).map((g: Row) => names[g.role_code]?.name ?? g.role_code).join('; '), accountText(m), limitWords(m.restrictions ?? {}),
      m.mfa ? 'on' : 'off', m.status, m.last_login_at ?? 'never']));
  return <div className="acc-page">
    <Bar>{manage && <><button className="primary" onClick={() => setDialog('add')}>Add person</button>{aud.sees('Access:import') && <button onClick={() => setDialog('import')}>Import a list</button>}</>}
      <button onClick={exportCsv} disabled={!rows.length}>Export CSV</button></Bar>
    <Stats items={[['People', ov?.active], ['Waiting approval', ov?.pending_approvals, ov?.pending_approvals ? 'warn' : ''], ['Reviews due', ov?.reviews_due, ov?.reviews_due ? 'warn' : ''],
      ['Without two-factor', ov?.without_two_factor, ov?.without_two_factor ? 'warn' : ''], ['Suspended', ov?.suspended]]} />
    <Tabs tabs={aud.sees('Access:groups') ? [['people', 'People'], ['invites', 'Invitations'], ['groups', 'Groups']] : [['people', 'People'], ['invites', 'Invitations']]} value={view} set={setView} />
    {view === 'invites' && <InvitationsTable />}
    {view === 'groups' && aud.sees('Access:groups') && <Groups people={items} manage={manage} />}
    {view === 'people' && <>
      <div className="acc-filters"><input type="search" aria-label="Find a person" placeholder="Find by name, login, e-mail or title" value={q} onChange={e => setQ(e.target.value)} />
        <select aria-label="Status" value={show} onChange={e => setShow(e.target.value)}><option value="CURRENT">Active and suspended</option><option value="ACTIVE">Active only</option>
          <option value="SUSPENDED">Suspended only</option><option value="ENDED">Removed</option><option value="ALL">Everyone</option></select>
        <select aria-label="Role" value={role} onChange={e => setRole(e.target.value)}><option value="">Any role</option>{Object.values(names).filter(r => r.kind !== 'LEGACY').map(r => <option key={r.code} value={r.code}>{r.name}</option>)}</select>
        <select aria-label="Account" value={acct} onChange={e => setAcct(e.target.value)}><option value="">Any account</option>{accounts.map(a => <option key={a.id} value={a.id}>{a.code}</option>)}</select>
        <select aria-label="Two-factor" value={mfa} onChange={e => setMfa(e.target.value)}><option value="">Two-factor: any</option><option value="on">Two-factor on</option><option value="off">Two-factor off</option></select>
        <select aria-label="Last sign-in" value={seen} onChange={e => setSeen(e.target.value)}><option value="">Signed in: any</option><option value="never">Never signed in</option><option value="old">Not in 30 days</option></select></div>
      <Msg error={error} />
      {!d ? <Loading what="people" /> : !rows.length ? <Empty text={q || role || acct || mfa || seen ? 'Nobody matches.' : 'No people yet.'}>{manage && !q && <button className="primary" onClick={() => setDialog('add')}>Add person</button>}</Empty>
        : <table className="cfg-table acc-table"><thead><tr>{th('name', 'Person')}{th('roles', 'Roles')}<th>Accounts</th><th>Personal limits</th>{th('mfa', 'Two-factor')}{th('status', 'Status')}{th('seen', 'Last sign-in')}</tr></thead>
          <tbody>{rows.map((m: Row) => { const grants = ownerFirst(m.grants ?? []);
            return <tr key={m.id} className="acc-row" tabIndex={0} onClick={() => setOpen(m.id)} onKeyDown={e => { if (e.key === 'Enter') setOpen(m.id); }}>
              <td><b>{m.display_name || m.username}</b><br /><small>{m.username}{m.title ? ` · ${m.title}` : ''}</small></td>
              <td>{grants.length ? grants.map(g => <span key={g.id} className={`acc-chip${g.status === 'PROPOSED' ? ' warn' : ''}${g.role_code === 'OWNER' ? ' ok' : ''}`}>
                {names[g.role_code]?.name ?? nice(g.role_code)}{g.status === 'PROPOSED' ? ' · waiting' : ''}</span>) : <small className="cfg-note">No role</small>}</td>
              <td><small>{accountText(m)}</small></td><td><small>{limitWords(m.restrictions ?? {})}</small></td>
              <td>{m.mfa ? tag('On', 'ok') : tag('Off', 'warn')}</td><td>{status(m.user_status === 'DISABLED' ? 'LOCKED' : m.status)}</td><td><small>{when(m.last_login_at, 'Never')}</small></td></tr>; })}</tbody></table>}</>}
    {dialog === 'add' && <AddPerson onClose={() => setDialog('')} done={() => { reload(); reloadOv(); }} />}
    {dialog === 'import' && <ImportPeople onClose={() => setDialog('')} done={() => { reload(); reloadOv(); }} />}
  </div>;
}

export type { FormEvent };
