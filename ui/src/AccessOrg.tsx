/* This organisation (1.38.0, DEC-190): Roles (R1–R6), Approvals (A1–A2), Family & delegates (F1–F3), Access reviews
 * (V1–V2), Activity (Y1–Y4) and Settings (S1–S12).
 * Roles: one table (holders by name), built-in roles adjusted in the organisation's own words and reset to default,
 * custom roles with a searchable editor, and a permission matrix (roles × permissions). Approvals: every decision in one
 * place, approve all, history, forgotten-password requests. Family: share named accounts by login, e-mail or invitation;
 * change or remove. Reviews: due, upcoming, history, campaigns. Activity: date, person and kind filters, paging, full CSV.
 * Settings: details, security (two-factor at sign-in, password policy, sessions, addresses), approvals and duties,
 * invitations, developer-team access, history of changes, and close the organisation.
 * Must never: save an audited change without its reason; hide that an option is not available in this version. */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { goto } from './nav';
import { Msg, useData } from './StageShell';
import { A, Bar, CurrencySelect, DangerZone, Dialog, Empty, LANGUAGES, Loading, OneTime, Tabs, TIME_ZONES, api, iso, kindWord, nice, status, tag, useAct, useConfirm, when, type Row } from './accessKit';
import { ActivityRows, InvitationsTable, useRoleNames } from './AccessTeam';

/* ---------- Roles ---------- */

function RoleEditor({ start, onClose, done }: { start: Row; onClose: () => void; done: () => void }) {
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [r, setR] = useState<Row>(start), [q, setQ] = useState('');
  const [err, , act] = useAct();
  const groups = useMemo(() => { const g: Record<string, Row[]> = {};
    for (const p of (cat?.permissions ?? []).filter((p: Row) => p.group !== 'platform' && (!q || `${p.label} ${p.code}`.toLowerCase().includes(q.toLowerCase())))) (g[p.group] ??= []).push(p); return g; }, [cat, q]);
  const code = r.code || String(r.name || '').toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 40);
  const perms: string[] = r.permissions ?? [];
  const setPerms = (list: string[]) => setR({ ...r, permissions: [...new Set(list)] });
  return <Dialog title={start.template ? `Adjust ${start.default_name ?? start.name} for this organisation` : start.version ? `Edit ${start.name}` : 'Create custom role'} onClose={onClose} wide>
    <form className="acc-form" onSubmit={async e => { e.preventDefault();
      if (await act(() => api(`${A}/roles/${code}`, 'PUT', { name: r.name, description: r.description ?? '', permissions: perms, version: r.version ?? null }), 'Saved.')) { done(); onClose(); } }}>
      {start.template && <div className="acc-effect">Your organisation's own name and permissions for this built-in role; everyone holding it follows at once. “Reset to default” on the Roles page undoes it.</div>}
      <div className="acc-grid two"><label>Name<input required value={r.name} onChange={e => setR({ ...r, name: e.target.value })} autoFocus /></label>
        <label>What it is for (one line)<input value={r.description ?? ''} onChange={e => setR({ ...r, description: e.target.value })} /></label></div>
      {!start.version && !start.template && <label>Start from<select defaultValue="" onChange={e => { const t = (cat?.templates ?? []).find((x: Row) => x.code === e.target.value); if (t) setPerms([...t.permissions]); }}>
        <option value="">an empty role</option>{(cat?.templates ?? []).filter((t: Row) => t.kind !== 'LEGACY').map((t: Row) => <option key={t.code} value={t.code}>{t.name}</option>)}</select></label>}
      <div className="acc-filters"><input type="search" aria-label="Find a permission" placeholder="Find a permission" value={q} onChange={e => setQ(e.target.value)} />
        <small>{perms.length} chosen</small></div>
      <div className="acc-perms">{Object.entries(groups).map(([grp, ps]) => { const all = ps.every(p => perms.includes(p.code));
        return <fieldset key={grp} className="acc-fieldset"><legend><label className="acc-check"><input type="checkbox" checked={all} onChange={() => setPerms(all ? perms.filter(x => !ps.some(p => p.code === x)) : [...perms, ...ps.map(p => p.code)])} /> {cat?.groups?.[grp] ?? grp}</label></legend>
          {ps.map(p => <label key={p.code} className="acc-check"><input type="checkbox" checked={perms.includes(p.code)}
            onChange={e => setPerms(e.target.checked ? [...perms, p.code] : perms.filter(x => x !== p.code))} /> {p.label}</label>)}</fieldset>; })}</div>
      <div className="acc-effect">{perms.length} permission(s). Code {code || '…'} (used in the audit trail).</div>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button><button className="primary" disabled={!code}>Save role</button></div>
    </form></Dialog>;
}

function Matrix({ roles }: { roles: Row[] }) {
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [pick, setPick] = useState<string[]>(() => roles.filter(r => r.kind !== 'LEGACY').slice(0, 8).map(r => r.code)), [q, setQ] = useState(''), [diff, setDiff] = useState(false);
  const cols = roles.filter(r => pick.includes(r.code));
  const rows = (cat?.permissions ?? []).filter((p: Row) => p.group !== 'platform' && (!q || `${p.label} ${p.code}`.toLowerCase().includes(q.toLowerCase()))
    && (!diff || new Set(cols.map(r => (r.permissions ?? []).includes(p.code))).size > 1));
  if (!cat) return <Loading />;
  return <div className="acc-page">
    <div className="acc-filters"><input type="search" aria-label="Find a permission" placeholder="Find a permission" value={q} onChange={e => setQ(e.target.value)} />
      <label className="acc-check"><input type="checkbox" checked={diff} onChange={e => setDiff(e.target.checked)} /> Only where the roles differ</label></div>
    <div className="acc-inline">{roles.map(r => <label key={r.code} className="acc-check"><input type="checkbox" checked={pick.includes(r.code)} onChange={e => setPick(e.target.checked ? [...pick, r.code] : pick.filter(x => x !== r.code))} />{r.name}</label>)}</div>
    <div className="acc-scroll"><table className="cfg-table acc-table acc-matrix"><thead><tr><th>Permission</th>{cols.map(r => <th key={r.code}>{r.name}</th>)}</tr></thead>
      <tbody>{rows.map((p: Row) => <tr key={p.code}><td>{p.label}<br /><small>{cat?.groups?.[p.group] ?? p.group}</small></td>
        {cols.map(r => <td key={r.code} className="num">{(r.permissions ?? []).includes(p.code) ? '✓' : ''}</td>)}</tr>)}</tbody></table></div></div>;
}

export function Roles({ me, openPerson }: { me: Row; openPerson: (membershipId: string) => void }) {
  const [d, error, reload] = useData<Row>(`${A}/roles`, 0);
  const [edit, setEdit] = useState<Row | null>(null), [view, setView] = useState('list');
  const [showClassic, setShowClassic] = useState(false);
  const [confirm, ask] = useConfirm(reload);
  const can = (me.permissions ?? []).includes('org.roles.manage');
  if (!d) return error ? <Msg error={error} /> : <Loading what="roles" />;
  const offered: string[] = d.offered ?? [];
  const items: Row[] = (d.items ?? []).filter((r: Row) => showClassic || r.kind !== 'LEGACY');
  const kindWord2 = (r: Row) => r.template ? (r.kind === 'LEGACY' ? 'Classic' : r.kind === 'INDIVIDUAL' ? 'Individual' : r.kind === 'BOTH' ? 'Any' : 'Firm') : 'Custom';
  const row = (r: Row) => <tr key={(r.template ? 't' : 'c') + r.code}>
    <td><b>{r.name}</b> {tag(kindWord2(r), r.template ? '' : 'ok')}{r.overridden && <> {tag('Adjusted here', 'warn')}</>}<br /><small className="acc-sub">{r.summary || r.description}</small></td>
    <td><small>{(r.can ?? []).length && !r.overridden ? (r.can as string[]).join(' · ') : `${r.permissions.length} permission(s)`}</small></td>
    <td className="acc-no"><small>{r.overridden ? '' : (r.cannot ?? []).join(' · ')}</small></td>
    <td>{(r.holder_names ?? []).length ? (r.holder_names as Row[]).map(h => <button key={h.membership_id} className="linkish acc-holder" onClick={() => openPerson(h.membership_id)}>{h.username}</button>) : '–'}</td>
    <td className="acc-actions">{can && r.code !== 'OWNER' && <>{r.template && <button onClick={() => setEdit({ ...r, permissions: [...r.permissions] })}>Adjust</button>}
      {r.overridden && <button onClick={() => ask({ title: `Reset ${r.default_name} to default`, confirm: 'Reset', reason: false, effect: <>{r.name} goes back to the platform's {r.default_name} ({r.default_permissions.length} permissions) for everyone holding it.</>,
        run: () => api(`${A}/roles/${r.code}`, 'DELETE') })}>Reset to default</button>}
      <button onClick={() => setEdit({ code: '', name: `${r.name} (copy)`, description: r.summary ?? r.description, permissions: [...r.permissions] })}>Copy</button>
      {!r.template && <><button onClick={() => setEdit({ ...r })}>Edit</button><button className="danger" onClick={() => ask({ title: `Delete ${r.name}`, confirm: 'Delete', danger: true, reason: false,
        effect: <>The custom role is deleted. People holding it must be given another role first.</>, run: () => api(`${A}/roles/${r.code}`, 'DELETE') })}>Delete</button></>}</>}</td></tr>;
  const table = (rows: Row[]) => <table className="cfg-table acc-table acc-roles"><thead><tr><th>Role</th><th>Can</th><th>Cannot</th><th>People</th><th /></tr></thead><tbody>{rows.map(row)}</tbody></table>;
  const suggested = items.filter(r => r.template && (!offered.length || offered.includes(r.code)));
  const custom = items.filter(r => !r.template);
  const others = items.filter(r => r.template && offered.length && !offered.includes(r.code));
  return <div className="acc-page">
    <Bar>{can && <button className="primary" onClick={() => setEdit({ code: '', name: '', description: '', permissions: [] })}>Create custom role</button>}</Bar>
    <Tabs tabs={[['list', 'Roles'], ['matrix', 'Compare (permission matrix)']]} value={view} set={setView} />
    <div className="acc-filters"><label className="acc-check" title="Administrator, Trading ops, Risk approver and Observer: the four roles from before organisations (1.33.0). They still work; the Owner and the newer roles replace them.">
      <input type="checkbox" checked={showClassic} onChange={e => setShowClassic(e.target.checked)} /> Show classic roles (the four from before organisations)</label></div>
    {view === 'matrix' ? <Matrix roles={items} /> : <>{table([...suggested, ...custom])}
      {others.length > 0 && <details><summary>Other built-in roles ({others.length})</summary>{table(others)}</details>}</>}
    {edit && <RoleEditor start={edit} onClose={() => setEdit(null)} done={reload} />}
    {confirm}
  </div>;
}

/* ---------- Approvals ---------- */

export function Approvals({ me, openPerson }: { me: Row; openPerson: (id: string) => void }) {
  const [d, error, reload] = useData<Row>(`${A}/approvals`, 20_000);
  const [more, , reloadMore] = useData<Row>(`${A}/approvals/more`, 30_000);
  const [tab, setTab] = useState('waiting');
  const [confirm, ask] = useConfirm(() => { reload(); reloadMore(); });
  const has = (x: string) => (me.permissions ?? []).includes(x);
  if (!d) return error ? <Msg error={error} /> : <Loading what="approvals" />;
  const mine = (d.grants ?? []).filter((g: Row) => g.proposed_by !== me.username);
  const pw: Row[] = more?.password_requests ?? [], changes: Row[] = more?.changes ?? [];
  const total = d.count + pw.length + changes.length;
  return <div className="acc-page">
    <Bar>{has('org.grants.approve') && mine.length > 1 && <button className="primary" onClick={() => ask({ title: `Approve all ${mine.length} role requests`, confirm: 'Approve all', reason: false,
      effect: <>Each request is approved in turn; separation-of-duty rules still apply, and any that cannot be approved by you are listed.</>, run: async () => {
        const r = await api(`${A}/approvals/approve-all`, 'POST', { note: 'approve all' }); if (r.skipped?.length) throw new Error(`${r.approved} approved; ${r.skipped.length} skipped: ${r.skipped.map((s: Row) => s.reason).join('; ')}`); } })}>Approve all ({mine.length})</button>}</Bar>
    <Tabs tabs={[['waiting', `Waiting (${total})`], ['history', 'History']]} value={tab} set={setTab} />
    {tab === 'history' && (!more ? <Loading /> : !(more.history ?? []).length ? <Empty text="No decisions yet." /> :
      <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Who decided</th><th>Decision</th><th>About</th><th>Note</th></tr></thead>
        <tbody>{more.history.map((h: Row, i: number) => <tr key={i}><td>{when(h.at)}</td><td>{h.actor}</td><td>{({ APPROVE: 'Approved', REJECT: 'Refused', GRANT: 'Allowed', DENY: 'Refused', REVIEW_CONFIRM: 'Kept (review)' } as Row)[h.action] ?? nice(h.action)}</td>
          <td>{h.subject ? `${h.subject} · ${nice(h.role_code ?? '')}` : nice(h.entity)}</td><td><small>{h.reason}</small></td></tr>)}</tbody></table>)}
    {tab === 'waiting' && <>
      {!total && <Empty text="Nothing is waiting for a decision." />}
      {(d.grants ?? []).length > 0 && <><h4 className="acc-h">Role requests</h4><table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Role</th><th>Accounts</th><th>Asked by</th><th>Note</th><th /></tr></thead>
        <tbody>{(d.grants ?? []).map((g: Row) => <tr key={g.id}><td><button className="linkish" onClick={() => openPerson(g.membership_id)}><b>{g.display_name || g.username}</b></button><br /><small>{g.username}</small></td><td>{g.role_name}</td>
          <td>{g.scope_kind === 'TENANT' ? 'All' : `${(g.scope_ids ?? []).length} chosen`}</td><td>{g.proposed_by}<br /><small>{when(g.created_at)}</small></td><td><small>{g.sod_note || g.reason}</small></td>
          <td className="acc-actions">{has('org.grants.approve') && g.proposed_by !== me.username ? <>
            <button className="primary" onClick={() => ask({ title: `Approve ${g.role_name} for ${g.username}`, confirm: 'Approve', reason: false, effect: <>{g.username} gets <b>{g.role_name}</b>.{g.sod_note ? ` Note: ${g.sod_note}.` : ''}</>,
              run: () => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: true }) })}>Approve</button>
            <button onClick={() => ask({ title: `Refuse ${g.role_name}`, confirm: 'Refuse', effect: <>{g.username} does not get the role.</>, run: reason => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: false, note: reason }) })}>Refuse</button></>
            : <small className="cfg-note">{g.proposed_by === me.username ? 'Your proposal: another person approves' : 'Needs an approver'}</small>}</td></tr>)}</tbody></table></>}
      {pw.length > 0 && <><h4 className="acc-h">Forgotten passwords</h4><table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Asked</th><th>From</th><th /></tr></thead>
        <tbody>{pw.map(r => <tr key={r.id}><td><b>{r.display_name || r.username}</b><br /><small>{r.username}</small></td><td>{when(r.created_at)}</td><td>{r.requested_ip || '–'}</td>
          <td className="acc-actions"><button className="primary" onClick={() => openPerson(r.membership_id)}>Open and reset</button>
            <button onClick={() => ask({ title: 'Dismiss request', confirm: 'Dismiss', reason: false, effect: <>The request is closed without a reset (for example, not made by {r.username}).</>,
              run: () => api(`${A}/password-requests/${r.id}/dismiss`, 'POST') })}>Dismiss</button></td></tr>)}</tbody></table></>}
      {(d.consents ?? []).length > 0 && <><h4 className="acc-h">Platform access requests</h4><table className="cfg-table acc-table"><tbody>{(d.consents ?? []).map((c: Row) => <tr key={c.id}>
        <td><b>{c.requested_by}</b> (developer team) asks to enter for {c.minutes} minutes</td><td>{c.reason}</td>
        <td className="acc-actions">{has('org.consents.decide') && <><button className="primary" onClick={() => ask({ title: 'Allow platform access', confirm: 'Allow', reason: false, effect: <>{c.requested_by} may enter for {c.minutes} minutes; every entry is logged.</>,
          run: () => api(`${A}/consents/${c.id}/decision`, 'POST', { approve: true }) })}>Allow</button>
          <button onClick={() => ask({ title: 'Refuse platform access', confirm: 'Refuse', reason: false, effect: <>The request is refused.</>, run: () => api(`${A}/consents/${c.id}/decision`, 'POST', { approve: false }) })}>Refuse</button></>}</td></tr>)}</tbody></table></>}
      {(d.self_approvals ?? []).length > 0 && <><h4 className="acc-h">Self-approvals to review</h4><table className="cfg-table acc-table"><tbody>{(d.self_approvals ?? []).map((s: Row) => <tr key={s.id}>
        <td>{when(s.at)}</td><td><b>{s.actor}</b> approved their own step</td><td>{nice(s.mode)}</td><td>{s.subject}</td>
        <td>{(has('org.reviews.decide') || has('risk.approve')) && <button onClick={() => ask({ title: 'Mark reviewed', confirm: 'Mark reviewed', reason: false, effect: <>You confirm you checked: {s.subject}.</>,
          run: () => api(`${A}/self-approvals/${s.id}/review`, 'POST') })}>Mark reviewed</button>}</td></tr>)}</tbody></table></>}
      {changes.length > 0 && <><h4 className="acc-h">Limits, live trading, strategies and connections ({changes.length})</h4>
        <table className="cfg-table acc-table"><thead><tr><th>Asked</th><th>By</th><th>Change</th><th /></tr></thead>
          <tbody>{changes.map(c => <tr key={c.id}><td>{when(c.requested_at)}</td><td>{c.requested_by}</td><td>{c.summary || `${nice(c.action)} ${nice(c.entity)}`}</td>
            <td><button onClick={() => goto('Configuration', 'approvals')}>Decide (four-eyes)</button></td></tr>)}</tbody></table></>}</>}
    {confirm}
  </div>;
}

/* ---------- Family and delegates ---------- */

export function Family({ me }: { me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/delegations`, 30_000);
  const [accs] = useData<Row>('config/accounts', 0);
  const [dialog, setDialog] = useState<Row | null>(null);
  const [f, setF] = useState<Row>({ who: '', access: 'VIEW', ends: '', reason: '', email: '', name: '', how: 'LOGIN' });
  const [ids, setIds] = useState<string[]>([]), [found, setFound] = useState<Row[] | null>(null), [inv, setInv] = useState<Row | null>(null);
  const [err, msg, act] = useAct(reload);
  const [confirm, ask] = useConfirm(reload);
  const can = (me.permissions ?? []).includes('org.delegations.manage');
  const accounts: Row[] = accs?.items ?? [];
  const code = (id: string) => accounts.find(a => a.id === id)?.code ?? 'account';
  useEffect(() => { if (f.how !== 'LOGIN' || f.who.length < 3) { setFound(null); return; }
    const t = window.setTimeout(() => void api(`${A}/people-find?q=${encodeURIComponent(f.who)}`).then(r => setFound(r.items)).catch(() => setFound([])), 300); return () => window.clearTimeout(t); }, [f.who, f.how]);
  const open = (g?: Row) => { setDialog(g ?? {}); setIds(g ? (g.scope_ids ?? []) : []); setF({ ...f, who: g?.username ?? '', access: g?.access ?? 'VIEW', ends: '', reason: '', how: 'LOGIN' }); setInv(null); };
  const submit = () => act(async () => {
    if (dialog?.id) { await api(`${A}/delegations/${dialog.id}`, 'PUT', { access: f.access, account_ids: ids, ends_at: iso(f.ends), reason: f.reason || 'changed' }); return; }
    if (f.how === 'INVITE') { setInv(await api(`${A}/invites`, 'POST', { purpose: 'JOIN', access: f.access, account_ids: ids, ends_at: iso(f.ends), email: f.email || null, name: f.name, days: 14 })); return; }
    await api(`${A}/delegations`, 'POST', { username: f.who, account_ids: ids, access: f.access, ends_at: iso(f.ends), reason: f.reason });
  }, 'Saved.').then(ok => { if (ok && f.how !== 'INVITE') setDialog(null); });
  return <div className="acc-page">
    <Bar>{can && <button className="primary" onClick={() => open()}>Share accounts</button>}</Bar>
    <Msg error={error} />
    {!d ? <Loading /> : !(d.items ?? []).length ? <Empty text="Nobody else has access to your accounts." /> : <table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Access</th><th>Accounts</th><th>Since</th><th>Until</th><th /></tr></thead>
      <tbody>{d.items.map((g: Row) => <tr key={g.id}><td><b>{g.display_name || g.username}</b><br /><small>{g.username}</small></td><td>{g.access === 'TRADE' ? 'View and trade' : 'View only'}</td>
        <td>{(g.scope_ids ?? []).map(code).join(', ')}</td><td>{when(g.created_at)}</td><td>{g.ends_at ? when(g.ends_at) : 'No end date'}</td>
        <td className="acc-actions">{can && <><button onClick={() => open(g)}>Change</button><button className="danger" onClick={() => ask({ title: `Remove access for ${g.username}`, confirm: 'Remove access', danger: true,
          effect: <>{g.username} can no longer see or trade these accounts.</>, run: reason => api(`${A}/grants/${g.id}/end`, 'POST', { reason }) })}>Remove</button></>}</td></tr>)}</tbody></table>}
    <h4 className="acc-h">Pending family invitations</h4>
    <InvitationsTable filter={i => !!i.scope?.access} />
    {dialog && <Dialog title={dialog.id ? `Change access for ${dialog.username}` : 'Share accounts'} onClose={() => setDialog(null)} wide>
      {inv ? <div className="acc-form"><OneTime code={inv.code} link={inv.link} note={<>{inv.emailed ? <>E-mailed to {f.email}. </> : null}When they open the link and create their login, they see the chosen accounts at once.</>} />
        <div className="acc-actions"><button className="primary" onClick={() => setDialog(null)}>Done</button></div></div>
      : <form className="acc-form" onSubmit={e => { e.preventDefault(); void submit(); }}>
        {!dialog.id && <div className="acc-inline"><label className="acc-check"><input type="radio" checked={f.how === 'LOGIN'} onChange={() => setF({ ...f, how: 'LOGIN' })} /> They have a login</label>
          <label className="acc-check"><input type="radio" checked={f.how === 'INVITE'} onChange={() => setF({ ...f, how: 'INVITE' })} /> Invite them (link, e-mailed when possible)</label></div>}
        {!dialog.id && f.how === 'LOGIN' && <label>Their login or e-mail address<input required value={f.who} onChange={e => setF({ ...f, who: e.target.value })} autoFocus />
          {found && <small>{found.length ? <>Found: {found.map(u => <button type="button" key={u.username} className="linkish" onClick={() => setF({ ...f, who: u.username })}>{u.display_name || u.username} ({u.username})</button>)}</> : 'No login matches exactly: invite them instead.'}</small>}</label>}
        {!dialog.id && f.how === 'INVITE' && <div className="acc-grid two"><label>Their name<input value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label>
          <label>Their e-mail<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label></div>}
        <fieldset className="acc-fieldset"><legend>Accounts</legend><div className="acc-checks">{accounts.map(a => <label key={a.id}><input type="checkbox" checked={ids.includes(a.id)}
          onChange={e => setIds(e.target.checked ? [...ids, a.id] : ids.filter(x => x !== a.id))} /> {a.code} <small>{a.base_currency}</small></label>)}</div></fieldset>
        <div className="acc-inline"><label className="acc-check"><input type="radio" checked={f.access === 'VIEW'} onChange={() => setF({ ...f, access: 'VIEW' })} /> View only (balances, positions, P&amp;L)</label>
          <label className="acc-check"><input type="radio" checked={f.access === 'TRADE'} onChange={() => setF({ ...f, access: 'TRADE' })} /> View and trade within limits</label></div>
        <div className="acc-grid two"><label>Until (optional)<input type="datetime-local" value={f.ends} onChange={e => setF({ ...f, ends: e.target.value })} /></label>
          <label>Reason<input value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></label></div>
        <div className="acc-effect">They will {f.access === 'TRADE' ? 'see and trade' : 'see'} {ids.length} account(s){f.ends ? ' until the date set' : ''}. Your act is the account holder's consent; they can decline it and you can remove it any time.</div>
        <Msg error={err} notice={msg} />
        <div className="acc-actions"><button type="button" onClick={() => setDialog(null)}>Cancel</button><button className="primary" disabled={!ids.length}>{dialog.id ? 'Save' : f.how === 'INVITE' ? 'Create invitation' : 'Give access'}</button></div>
      </form>}</Dialog>}
    {confirm}
  </div>;
}

/* ---------- Access reviews ---------- */

export function Reviews({ me }: { me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/reviews/page`, 60_000);
  const names = useRoleNames();
  const [tab, setTab] = useState('due');
  const [confirm, ask] = useConfirm(reload);
  const can = (me.permissions ?? []).includes('org.reviews.decide');
  if (!d) return error ? <Msg error={error} /> : <Loading what="reviews" />;
  const rn = (c: string) => names[c]?.name ?? nice(c);
  const keep = (g: Row) => ask({ title: 'Keep role', confirm: 'Keep', reason: false, effect: <>{g.username} keeps {rn(g.role_code)} for another {d.review_days} days.</>, run: () => api(`${A}/reviews/${g.id}`, 'POST', { keep: true }) });
  const drop = (g: Row) => ask({ title: 'Remove role', confirm: 'Remove', danger: true, effect: <>{g.username} loses {rn(g.role_code)}.</>, run: reason => api(`${A}/reviews/${g.id}`, 'POST', { keep: false, note: reason }) });
  const table = (rows: Row[], actions: boolean) => !rows.length ? <Empty text={tab === 'due' ? 'No access reviews are due.' : 'Nothing in the next 30 days.'} /> :
    <table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Role</th><th>Since</th><th>Last confirmed</th><th>Due</th><th /></tr></thead>
      <tbody>{rows.map(g => <tr key={g.id}><td><b>{g.username}</b></td><td>{rn(g.role_code)}{g.in_campaign && <> {tag('Campaign', 'warn')}</>}</td><td>{when(g.approved_at ?? g.created_at)}</td>
        <td>{when(g.reviewed_at, 'Never')}</td><td>{when(g.due_at)}</td>
        <td className="acc-actions">{actions && can && <><button className="primary" onClick={() => keep(g)}>Keep</button><button className="danger" onClick={() => drop(g)}>Remove</button></>}</td></tr>)}</tbody></table>;
  return <div className="acc-page">
    <Bar>{can && (d.campaign ? <button onClick={() => ask({ title: 'Close the review campaign', confirm: 'Close', reason: false, effect: <>Roles not yet reviewed follow the normal {d.review_days}-day cycle again.</>,
      run: () => api(`${A}/review-campaign`, 'DELETE') })}>Close campaign</button>
      : <button className="primary" onClick={() => ask({ title: 'Start an access review campaign', confirm: 'Start', reason: false,
        effect: <>Every active role in this organisation is due for review by the deadline; reviewers get a notice.</>,
        extra: (set, v) => <><label>Deadline<input type="date" required value={v.deadline ?? ''} onChange={e => set('deadline', e.target.value)} /></label>
          <label>Note<input value={v.note ?? ''} onChange={e => set('note', e.target.value)} placeholder="year-end recertification" /></label></>,
        run: (_, x) => api(`${A}/review-campaign`, 'POST', { deadline: new Date(`${x.deadline}T23:59:00`).toISOString(), note: x.note ?? '' }) })}>Start a review campaign</button>)}
      {can && d.due.length > 1 && <button onClick={() => ask({ title: `Keep all ${d.due.length} roles`, confirm: 'Keep all', reason: false, effect: <>{d.due.length} roles confirmed for another period.</>,
        run: async () => { for (const g of d.due) await api(`${A}/reviews/${g.id}`, 'POST', { keep: true }); } })}>Keep all due</button>}</Bar>
    {d.campaign && <div className="acc-effect">Campaign by {d.campaign.by} — every role reviewed by {when(d.campaign.deadline)}{d.campaign.note ? ` (${d.campaign.note})` : ''}.</div>}
    <small className="cfg-note">Each role is confirmed again every {d.review_days} days; left unconfirmed for twice that, it is suspended — never kept silently.</small>
    <Tabs tabs={[['due', `Due (${d.due.length})`], ['upcoming', `Next 30 days (${d.upcoming.length})`], ['history', 'History']]} value={tab} set={setTab} />
    {tab === 'due' && table(d.due, true)}
    {tab === 'upcoming' && table(d.upcoming, true)}
    {tab === 'history' && (!(d.history ?? []).length ? <Empty text="No reviews yet." /> : <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Reviewer</th><th>Decision</th><th>Person</th><th>Role</th><th>Note</th></tr></thead>
      <tbody>{d.history.map((h: Row, i: number) => <tr key={i}><td>{when(h.at)}</td><td>{h.actor}</td><td>{h.action === 'REVIEW_CONFIRM' ? 'Kept' : 'Removed'}</td><td>{h.subject}</td><td>{rn(h.role_code ?? '')}</td><td><small>{h.reason}</small></td></tr>)}</tbody></table>)}
    {confirm}
  </div>;
}

/* ---------- Activity ---------- */

export function Activity() {
  const [f, setF] = useState({ since: '', until: '', person: '', kind: '' });
  const [rows, setRows] = useState<Row[] | null>(null), [more, setMore] = useState(false), [err, setErr] = useState('');
  const qs = (offset: number, extra: Row = {}) => new URLSearchParams(Object.fromEntries(Object.entries({ ...(f.since ? { since: new Date(f.since).toISOString() } : {}),
    ...(f.until ? { until: new Date(`${f.until}T23:59:59`).toISOString() } : {}), ...(f.person ? { person: f.person } : {}), ...(f.kind ? { kind: f.kind } : {}), offset: String(offset), limit: '200', ...extra })));
  const load = async (offset = 0) => { try { const r = await api(`${A}/activity?${qs(offset)}`); setRows(offset ? [...(rows ?? []), ...r.items] : r.items); setMore(!!r.more); setErr(''); } catch (e) { setErr((e as Error).message); } };
  useEffect(() => { void load(0); }, [f.since, f.until, f.person, f.kind]); // eslint-disable-line react-hooks/exhaustive-deps
  const csv = async () => { const r = await fetch(`/api/${A}/activity?${qs(0, { format: 'csv', limit: '20000' })}`, { credentials: 'include' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(await r.blob()); a.download = 'access-activity.csv'; a.click(); };
  return <div className="acc-page">
    <Bar><button onClick={() => void csv()}>Export CSV (whole range)</button></Bar>
    <div className="acc-filters"><label className="acc-check">From <input type="date" value={f.since} onChange={e => setF({ ...f, since: e.target.value })} /></label>
      <label className="acc-check">To <input type="date" value={f.until} onChange={e => setF({ ...f, until: e.target.value })} /></label>
      <input type="search" aria-label="Person" placeholder="Person (login)" value={f.person} onChange={e => setF({ ...f, person: e.target.value })} />
      <select aria-label="Kind" value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}><option value="">Everything</option><option value="SIGN_IN">Sign-ins (good and failed)</option>
        <option value="ROLES">Roles</option><option value="PEOPLE">People and invitations</option><option value="SETTINGS">Settings</option></select></div>
    <Msg error={err} />
    {!rows ? <Loading what="activity" /> : <ActivityRows rows={rows} empty="Nothing recorded for these filters." />}
    {more && <div className="acc-actions"><button onClick={() => void load(rows?.length ?? 0)}>Load more</button></div>}
  </div>;
}

/* ---------- Settings ---------- */

function Section({ title, children, note }: { title: string; children: ReactNode; note?: ReactNode }) {
  return <section className="acc-section"><h4>{title}</h4>{note && <small className="cfg-note">{note}</small>}{children}</section>;
}

export function OrgSettings({ me, platform }: { me: Row; platform: boolean }) {
  const [d, error, reload] = useData<Row>(`${A}/settings`, 0);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [sod, , reloadSod] = useData<Row>(`${A}/sod`, 0);
  const [notices] = useData<Row>(`${A}/notices`, 60_000);
  const [hist, , reloadHist] = useData<Row>(`${A}/organisation/history`, 60_000);
  const [addr] = useData<Row>(`${A}/whoami-address`, 0);
  const names = useRoleNames();
  const [tab, setTab] = useState('details');
  const [s, setS] = useState<Row | null>(null), [p, setP] = useState<Row | null>(null);
  const [confirm, ask] = useConfirm(() => { setS(null); setP(null); reload(); reloadSod(); reloadHist(); });
  const can = (me.permissions ?? []).includes('org.settings.edit');
  const owner = (me.grants ?? []).some((g: Row) => g.role_code === 'OWNER' && g.status === 'ACTIVE');
  if (!d) return error ? <Msg error={error} /> : <Loading what="settings" />;
  const o = d.organisation, eff: Row = s ?? d.effective;
  const prof: Row = p ?? { name: o.name, kind: o.kind === 'INDIVIDUAL' && eff.family ? 'FAMILY' : o.kind, jurisdiction: o.jurisdiction, base_currency: o.base_currency,
    reg_type: o.registration?.type ?? '', reg_number: o.registration?.number ?? '', ...(o.profile ?? {}) };
  const set = (k: string, v: unknown) => setS({ ...eff, [k]: v });
  const setPr = (k: string, v: unknown) => setP({ ...prof, [k]: v });
  const dirty = !!s;
  const saveAll = () => ask({ title: 'Save settings', confirm: 'Save', effect: <>The changed settings of <b>{o.name}</b> apply now.{eff.mfa_mode !== d.effective.mfa_mode && eff.mfa_mode !== 'OFF' ? ' Two-factor at sign-in applies to you too: if yours is off, you set it up next.' : ''}</>,
    run: reason => api(`${A}/settings`, 'PUT', { settings: Object.fromEntries(Object.entries(eff).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(d.effective[k]))), reason })
      .then(x => { window.dispatchEvent(new Event('corei-me')); return x; }) });
  const ipOk = !(eff.ip_allow ?? []).length || !addr?.ip || (eff.ip_allow ?? []).some((r: string) => r.trim() === addr.ip || (r.includes('/') && addr.ip.startsWith(r.split('/')[0].split('.').slice(0, Math.max(1, Number(r.split('/')[1]) / 8)).join('.'))));
  const regs: string[] = d.jurisdiction?.rules?.registrations ?? [];
  const SELF: Record<string, string> = { SECOND_PERSON: 'A second person approves', COOLING_OFF: 'Wait a cooling-off period, then go ahead', PAPER_ONLY: 'Only on paper and demo accounts', DAILY_REVIEW: 'Go ahead; someone reviews daily' };
  const ceil: string[] = d.ceilings?.self_approval_modes ?? [];
  const num = (k: string, label: string, min: number, max: number, hint?: string) => <label>{label}<input type="number" min={min} max={max} disabled={!can} value={eff[k] ?? 0} onChange={e => set(k, Math.round(Number(e.target.value)))} />{hint && <small>{hint}</small>}</label>;
  return <div className="acc-page">
    <Tabs tabs={[['details', 'Organisation'], ['security', 'Security'], ['trading', 'Trading & screens'], ['approvals', 'Approvals & duties'], ['invites', 'Invitations'], ['platform', 'Developer team access'], ['history', 'History']]} value={tab} set={setTab} />
    {tab === 'details' && <form className="acc-form" onSubmit={e => { e.preventDefault(); ask({ title: 'Save organisation details', confirm: 'Save', effect: <>{prof.name} · {kindWord(prof.kind)} · {prof.jurisdiction} · {prof.base_currency}</>,
      run: reason => api(`${A}/organisation/profile`, 'PUT', { name: prof.name, kind: prof.kind, base_currency: prof.base_currency, registration: { type: prof.reg_type, number: prof.reg_number },
        profile: Object.fromEntries(['legal_name', 'address', 'contact_email', 'contact_phone', 'time_zone', 'language', 'logo_url', 'website', 'tax_id'].map(k => [k, prof[k] ?? ''])), reason })
        .then(() => prof.jurisdiction !== o.jurisdiction ? api(`${A}/settings`, 'PUT', { jurisdiction: prof.jurisdiction, reason }) : null) }); }}>
      <div className="acc-grid three">
        <label>Name<input disabled={!can} value={prof.name} onChange={e => setPr('name', e.target.value)} /></label>
        <label>Legal name<input disabled={!can} value={prof.legal_name ?? ''} onChange={e => setPr('legal_name', e.target.value)} /></label>
        <label>Type<select disabled={!can} value={prof.kind} onChange={e => setPr('kind', e.target.value)}><option value="FIRM">Firm</option><option value="INDIVIDUAL">Individual</option><option value="FAMILY">Family</option></select></label>
        <label>Jurisdiction<select disabled={!can} value={prof.jurisdiction} onChange={e => setPr('jurisdiction', e.target.value)}>{(cat?.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
        <label>Base currency<CurrencySelect disabled={!can} value={prof.base_currency} set={v => setPr('base_currency', v)} /></label>
        <label>Registration type<select disabled={!can} value={prof.reg_type} onChange={e => setPr('reg_type', e.target.value)}><option value="">None</option>
          {[...new Set([...regs, ...(prof.reg_type ? [prof.reg_type] : [])])].map(r => <option key={r}>{r}</option>)}<option value="OTHER">Other</option></select></label>
        <label>Registration number<input disabled={!can} value={prof.reg_number} onChange={e => setPr('reg_number', e.target.value)} /></label>
        <label>Tax number<input disabled={!can} value={prof.tax_id ?? ''} onChange={e => setPr('tax_id', e.target.value)} /></label>
        <label>Contact e-mail<input type="email" disabled={!can} value={prof.contact_email ?? ''} onChange={e => setPr('contact_email', e.target.value)} /></label>
        <label>Contact phone<input type="tel" disabled={!can} value={prof.contact_phone ?? ''} onChange={e => setPr('contact_phone', e.target.value)} /></label>
        <label>Time zone<select disabled={!can} value={prof.time_zone ?? ''} onChange={e => setPr('time_zone', e.target.value)}><option value="">Not set</option>{TIME_ZONES.map(z => <option key={z}>{z}</option>)}</select></label>
        <label>Language<select disabled={!can} value={prof.language ?? ''} onChange={e => setPr('language', e.target.value)}><option value="">Not set</option>{LANGUAGES.map(([c, n]) => <option key={c} value={c}>{n}</option>)}</select></label>
        <label>Website<input type="url" disabled={!can} value={prof.website ?? ''} onChange={e => setPr('website', e.target.value)} /></label>
        <label>Logo (web address of an image)<input type="url" disabled={!can} value={prof.logo_url ?? ''} onChange={e => setPr('logo_url', e.target.value)} /></label></div>
      <label>Address<textarea rows={2} disabled={!can} value={prof.address ?? ''} onChange={e => setPr('address', e.target.value)} /></label>
      {can && <div className="acc-actions"><button className="primary" disabled={!p}>Save details</button></div>}
      {owner && <DangerZone items={[[<><b>Close this organisation</b> — it becomes read-only (archived); nobody can trade in it; sessions in it end. The platform can reopen it or delete it.</>,
        <button className="danger" onClick={() => ask({ title: `Close ${o.name}`, confirm: 'Close organisation', danger: true, typeName: o.name,
          effect: <>{o.name} is archived now. Live accounts should be closed or moved first.</>, run: reason => api(`${A}/organisation/close`, 'POST', { confirm: o.name, reason }) })}>Close organisation</button>]]} />}
    </form>}
    {tab === 'security' && <div className="acc-form">
      <Section title="Two-factor sign-in">
        <div className="acc-inline">{[['OFF', 'Not required at sign-in'], ['PRIVILEGED', 'Required for administrators and approvers'], ['ALL', 'Required for everyone']].map(([v, l]) =>
          <label key={v} className="acc-check"><input type="radio" disabled={!can} checked={eff.mfa_mode === v} onChange={() => set('mfa_mode', v)} /> {l}</label>)}</div>
        <label className="acc-check"><input type="checkbox" disabled={!can} checked={!!eff.mfa_required} onChange={e => set('mfa_required', e.target.checked)} /> Sensitive actions (live trading, limits, credentials) also need two-factor</label>
        <small className="cfg-note">One person can be required individually on their page › Security. Single sign-on with Google or Microsoft is not available in this version.</small></Section>
      <Section title="Passwords" note={`Minimum length is set for the whole platform: ${d.password_min ?? 6} characters (Settings › Platform mode). A known breached password is refused.`}>
        <div className="acc-grid three">{num('lockout_attempts', 'Lock a login after failed attempts', 3, 50)}{num('lockout_minutes', 'For (minutes)', 1, 1440)}
          {num('password_expiry_days', 'Change every (days, 0 = never)', 0, 3650)}{num('password_reuse', 'Cannot reuse the last (passwords, 0 = any)', 0, 24)}</div></Section>
      <Section title="Sessions">
        <div className="acc-grid three"><label>Session length (hours)<input type="number" min={0.25} step={0.25} disabled={!can} value={(eff.session_minutes ?? 720) / 60} onChange={e => set('session_minutes', Math.round(Number(e.target.value) * 60))} /></label>
          {num('idle_minutes', 'Sign out after idle (minutes, 0 = never)', 0, 1440)}{num('max_sessions', 'Most sessions per person (0 = any)', 0, 100)}</div>
        <label className="acc-check"><input type="checkbox" disabled={!can} checked={!!eff.sign_in_alerts} onChange={e => set('sign_in_alerts', e.target.checked)} /> E-mail a person when they sign in from a new device (needs e-mail set up on the server)</label></Section>
      <Section title="Allowed sign-in addresses" note={<>You are signing in from <b>{addr?.ip || 'an unknown address'}</b>. Empty = any address. One address or network per line (203.0.113.7 or 203.0.113.0/24). The developer team is never blocked.</>}>
        <textarea rows={3} disabled={!can} value={(eff.ip_allow ?? []).join('\n')} onChange={e => set('ip_allow', e.target.value.split(/[\n,]/).map(x => x.trim()).filter(Boolean))} />
        {!ipOk && <p className="cfg-error" role="alert">Your current address is not in this list: you would be locked out at your next sign-in. Add it before saving.</p>}</Section>
    </div>}
    {tab === 'trading' && <div className="acc-form">
      <Section title="Order sending for this organisation">
        <div className="acc-inline">{['DEMO', 'LIVE'].map(env => <label key={env} className="acc-check"><input type="checkbox" disabled={!can}
          checked={!(eff.orders_paused ?? {})[env]} onChange={e => set('orders_paused', { ...(eff.orders_paused ?? {}), [env]: !e.target.checked })} /> {env} orders may be sent</label>)}</div>
        <small className="cfg-note">Stops new orders of this organisation only; closing positions (flatten) still works. The installation's own switch, set by the platform team, applies on top: Setup › Order sending shows it.</small></Section>
      <Section title="Option-chain sources (in order)"><OcSources order={eff.oc_sources ?? []} can={can} set={v => set('oc_sources', v)} /></Section>
      <Section title="Screens">
        <label className="acc-check"><input type="checkbox" disabled={!can} checked={!!eff.advanced_screens} onChange={e => set('advanced_screens', e.target.checked)} /> Show advanced screens</label>
        <small className="cfg-note">Adds the catalogue (instruments, symbol mappings, reference data, provider capabilities, FX rates), collection plans, backfill and gaps, and Roles, Groups and Import, for everyone in {o.name}. Nothing is removed when it is off; the screens come back when it is on.</small></Section></div>}
    {tab === 'approvals' && <div className="acc-form">
      <Section title="Who approves role changes"><div className="acc-inline">
        <label className="acc-check"><input type="radio" disabled={!can} checked={eff.grant_approval === 'SECOND_PERSON'} onChange={() => set('grant_approval', 'SECOND_PERSON')} /> A second administrator (recommended for firms)</label>
        <label className="acc-check"><input type="radio" disabled={!can} checked={eff.grant_approval === 'DIRECT'} onChange={() => set('grant_approval', 'DIRECT')} /> Active at once (individuals, very small firms)</label></div></Section>
      <Section title="When one person approves their own live step"><div className="acc-inline">
        {(cat?.self_approval_modes ?? []).map((m: string) => <label key={m} className={`acc-check${ceil.includes(m) ? '' : ' acc-disabled'}`}><input type="radio" disabled={!can || !ceil.includes(m)} checked={eff.self_approval?.mode === m}
          onChange={() => set('self_approval', { ...eff.self_approval, mode: m })} /> {SELF[m] ?? nice(m)}{ceil.includes(m) ? '' : ' (not allowed by the platform)'}</label>)}</div>
        {eff.self_approval?.mode === 'COOLING_OFF' && <label>Cooling-off minutes<input type="number" min={1} disabled={!can} value={eff.self_approval.cooling_off_minutes} onChange={e => set('self_approval', { ...eff.self_approval, cooling_off_minutes: Number(e.target.value) })} /></label>}</Section>
      <Section title="Duties"><div className="acc-grid three"><label>Duty set (which roles are suggested)<select disabled={!can} value={eff.duty_set} onChange={e => set('duty_set', e.target.value)}>{(cat?.duty_sets ?? []).map((x: string) => <option key={x} value={x}>{nice(x)}</option>)}</select></label>
        <label>Access review every (days, empty = platform default)<input type="number" min={7} disabled={!can} value={eff.review_days ?? ''} onChange={e => set('review_days', e.target.value ? Number(e.target.value) : null)} /></label></div></Section>
      <SodRules items={sod?.items ?? []} names={names} can={(me.permissions ?? []).includes('org.sod.manage')} reload={reloadSod} />
    </div>}
    {tab === 'invites' && <><Invites platform={platform} /><InvitationsTable /></>}
    {tab === 'platform' && <div className="acc-form">
      <Section title="The developer team may enter"><div className="acc-inline">{[['', `Platform default (${nice(d.transparency)})`], ['OPEN', 'Openly — every entry logged'], ['NOTIFY', 'And we are notified at each entry'], ['CONSENT', 'Only with our consent']].map(([v, l]) =>
        <label key={v} className="acc-check"><input type="radio" disabled={!can} checked={(eff.transparency ?? '') === v} onChange={() => set('transparency', v || null)} /> {l}</label>)}</div></Section>
      <Section title={`Recorded entries (${(notices?.access_log ?? []).length})`}>{!(notices?.access_log ?? []).length ? <Empty text="The developer team has not entered." /> :
        <table className="cfg-table acc-table"><tbody>{(notices?.access_log ?? []).slice(0, 50).map((l: Row) => <tr key={l.id}><td>{when(l.at)}</td><td>{l.actor}</td><td>{nice(l.action)}{l.emergency ? ' · emergency' : ''}</td><td>{l.reason}</td></tr>)}</tbody></table>}</Section></div>}
    {tab === 'history' && (!hist ? <Loading /> : !(hist.items ?? []).length ? <Empty text="No settings changes recorded." /> :
      <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Who</th><th>What changed</th><th>From → to</th><th>Reason</th></tr></thead>
        <tbody>{hist.items.map((h: Row, i: number) => <tr key={i}><td>{when(h.at)}</td><td>{h.actor}</td><td>{(h.changed ?? []).map(nice).join(', ') || nice(h.action)}</td>
          <td><small>{(h.changed ?? []).slice(0, 4).map((k: string) => `${nice(k)}: ${JSON.stringify(h.before?.[k] ?? '–')} → ${JSON.stringify(h.after?.[k] ?? '–')}`).join('; ')}</small></td><td><small>{h.reason}</small></td></tr>)}</tbody></table>)}
    {can && ['security', 'trading', 'approvals', 'platform'].includes(tab) && <div className="acc-savebar">{dirty ? <><span>Unsaved changes</span><button onClick={() => setS(null)}>Discard</button>
      <button className="primary" disabled={!ipOk} onClick={saveAll}>Save all</button></> : <small className="cfg-note">No unsaved changes</small>}</div>}
    {confirm}
  </div>;
}

function SodRules({ items, names, can, reload }: { items: Row[]; names: Record<string, Row>; can: boolean; reload: () => void }) {
  const [f, setF] = useState({ role_a: 'TRADER', role_b: 'RISK_MANAGER', mode: 'WARN', note: '' });
  const [err, , act] = useAct(reload);
  const MODE: Record<string, string> = { BLOCK: 'Block the second role', WARN: 'Warn and record', COMPENSATE: 'Allow with a daily review' };
  const roleOpts = Object.values(names).filter(r => r.kind !== 'LEGACY');
  return <Section title="Separation of duties">
    {items.length ? <table className="cfg-table acc-table"><tbody>{items.map(r => <tr key={r.id}><td><b>{names[r.role_a]?.name ?? r.role_a}</b> + <b>{names[r.role_b]?.name ?? r.role_b}</b></td><td>{MODE[r.mode]}</td><td><small>{r.note}</small></td>
      <td className="acc-actions">{r.platform ? <small>platform minimum</small> : can && <button onClick={() => void act(() => api(`${A}/sod/${r.id}`, 'DELETE'), 'Removed.')}>Remove</button>}</td></tr>)}</tbody></table> : <p className="cfg-note">No rules.</p>}
    {can && <form className="acc-inline" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/sod`, 'POST', f), 'Rule added.'); }}>
      <select aria-label="First role" value={f.role_a} onChange={e => setF({ ...f, role_a: e.target.value })}>{roleOpts.map(r => <option key={r.code} value={r.code}>{r.name}</option>)}</select>
      <span>+</span><select aria-label="Second role" value={f.role_b} onChange={e => setF({ ...f, role_b: e.target.value })}>{roleOpts.map(r => <option key={r.code} value={r.code}>{r.name}</option>)}</select>
      <select aria-label="Rule" value={f.mode} onChange={e => setF({ ...f, mode: e.target.value })}>{Object.entries(MODE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      <input aria-label="Note" placeholder="why (optional)" value={f.note} onChange={e => setF({ ...f, note: e.target.value })} /><button>Add rule</button></form>}
    {err && <p className="cfg-error">{err}</p>}</Section>;
}

export function Invites({ platform }: { platform: boolean }) {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [err, msg, act] = useAct();
  const [out, setOut] = useState<Row | null>(null);
  const [f, setF] = useState<Row>({ purpose: 'JOIN', role_code: '', days: 7, note: '', email: '', name: '' });
  return <form className="acc-form" onSubmit={e => { e.preventDefault(); void act(async () => setOut(await api(`${A}/invites`, 'POST', { ...f, role_code: f.role_code || null, email: f.email || null })), 'Invitation created.'); }}>
    <div className="acc-grid three"><label>Invitation to<select value={f.purpose} onChange={e => setF({ ...f, purpose: e.target.value })}><option value="JOIN">join this organisation</option>
      {platform && <><option value="NEW_FIRM">create a new firm (platform)</option><option value="NEW_INDIVIDUAL">create a personal organisation (platform)</option></>}</select></label>
      {f.purpose === 'JOIN' && <label>Role on joining<select value={f.role_code} onChange={e => setF({ ...f, role_code: e.target.value })}><option value="">none yet</option>
        {(roles?.items ?? []).filter((r: Row) => r.kind !== 'LEGACY').map((r: Row) => <option key={r.code} value={r.code}>{r.name}</option>)}</select></label>}
      <label>Their name<input value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label>
      <label>Their e-mail (the link is sent there)<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      <label>Valid for (days)<input type="number" min={1} max={90} value={f.days} onChange={e => setF({ ...f, days: Number(e.target.value) })} /></label>
      <label>Note (for your records)<input value={f.note} onChange={e => setF({ ...f, note: e.target.value })} /></label></div>
    <Msg error={err} notice={msg} />
    {out && <OneTime code={out.code} link={out.link} note={out.emailed ? <>E-mailed to {f.email}.</> : f.email && !out.email_configured ? <>E-mail is not set up on this server: send the link yourself.</> : null} />}
    <div className="acc-actions"><button className="primary">Create invitation</button></div></form>;
}

export { status };

/* 1.42.0: the organisation's option-chain sources in order — "Auto" in Option chain › Source tries them top to bottom and
 * falls back to the next when one cannot read (daily login expired, provider planned). Chains are never shared between
 * organisations: only this organisation's own broker accounts are listed. */
function OcSources({ order, can, set }: { order: string[]; can: boolean; set: (v: string[]) => void }) {
  const [d] = useData<Row>('oc/sources', 0);
  const items: Row[] = d?.items ?? [];
  const ids = [...order.filter(x => items.some(i => i.account_id === x)), ...items.map(i => i.account_id).filter(x => !order.includes(x))];
  const move = (i: number, k: number) => { const x = [...ids]; const [v] = x.splice(i, 1); x.splice(i + k, 0, v); set(x); };
  if (d && !items.length) return <small className="cfg-note">None of your broker accounts can read an option chain yet (Upstox today; Zerodha, Angel One, Dhan, Fyers, ICICI and Kotak are planned). Add one in Setup › Accounts.</small>;
  return <><table className="cfg-table compact"><thead><tr><th>#</th><th>Account</th><th>Provider</th><th>Today</th><th /></tr></thead><tbody>
    {ids.map((id, i) => { const s = items.find(x => x.account_id === id)!; return <tr key={id}><td>{i + 1}</td><td>{s.account_code}</td><td>{s.provider}</td>
      <td>{s.ready ? 'ready' : <small>{s.why}</small>}</td>
      <td>{can && <><button aria-label={`Move ${s.account_code} up`} disabled={i === 0} onClick={() => move(i, -1)}>↑</button><button aria-label={`Move ${s.account_code} down`} disabled={i === ids.length - 1} onClick={() => move(i, 1)}>↓</button></>}</td></tr>; })}
  </tbody></table>
    <small className="cfg-note">Option chain › Source › Auto tries these from the top and uses the next when one cannot read. Your chains are yours: no other organisation sees them, and you see no one else's.</small></>;
}
