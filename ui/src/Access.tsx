/* Access (1.33.0, DEC-182; 1.34.0, DEC-183): organisations, members, roles, grants, delegations, settings, the permission
 * map (which permission each action needs, and whether you hold it), and the developer (platform) console with
 * organisation isolation tiers (own schema / dedicated database: pause, copy, verify, switch, rollback).
 * Why: every person acts through a membership in an organisation and the role grants it holds; the developer login has
 * every access and control, each use logged and shown to the organisation it touched.
 * Must never: show a platform section to someone without a platform role; display an invitation code again after it is
 * created; send a grant without saying who must approve it. */
import { useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { api } from './Configuration';
import StageShell, { Msg, pill, useData, when, type Row, type Section } from './StageShell';

const A = 'access';

function useAct(reload?: () => void): [string, string, (f: () => Promise<unknown>, ok: string) => Promise<void>] {
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  return [err, msg, async (f, ok) => { setErr(''); setMsg(''); try { await f(); setMsg(ok); reload?.(); } catch (e) { setErr((e as Error).message); } }];
}

export function useMe(): [Row | null, () => void] {
  const [me, , reload] = useData<Row>(`${A}/me`, 60_000);
  return [me, reload];
}

export async function switchOrganisation(id: string, viaPlatform: boolean) {
  let reason = '', emergency = false;
  if (viaPlatform) {
    reason = window.prompt('Why are you entering this organisation? (shown to it, kept in the access log)') ?? '';
    if (!reason) return;
  }
  try { await api(`${A}/switch`, 'POST', { tenant_id: id, reason, emergency }); }
  catch (e) {
    const m = (e as Error).message;
    if (viaPlatform && /consent/i.test(m) && window.confirm(`${m}\n\nEnter as an emergency now? The organisation is notified at once.`))
      await api(`${A}/switch`, 'POST', { tenant_id: id, reason, emergency: true });
    else { window.alert(m); return; }
  }
  window.location.reload();
}

/* The organisation switcher in the top bar: the current organisation, the others this person belongs to, and the
 * platform console for platform roles. */
export function OrgSwitcher() {
  const [me] = useMe();
  const [tenants] = useData<Row>(me?.platform ? `${A}/platform/tenants` : null, 120_000);
  if (!me) return null;
  const orgs: Row[] = me.organisations ?? [];
  const others: Row[] = me.platform ? (tenants?.items ?? []).filter((t: Row) => !orgs.some(o => o.id === t.id)) : [];
  const cur = me.tenant ?? {};
  return <label className="org-switch" title={`${cur.kind === 'INDIVIDUAL' ? 'Personal' : 'Firm'} organisation${me.via_platform ? ' · entered as platform' : ''}`}>
    <span className="sr-only">Organisation</span>
    <select aria-label="Organisation" value={cur.id ?? ''} onChange={e => { const id = e.target.value; if (id) void switchOrganisation(id, !orgs.some(o => o.id === id)); }}>
      <optgroup label="My organisations">{orgs.map(o => <option key={o.id} value={o.id}>{o.name} ({String(o.kind).toLowerCase()})</option>)}</optgroup>
      {others.length > 0 && <optgroup label="Platform: enter (logged)">{others.map(o => <option key={o.id} value={o.id}>{o.name} · {o.code}</option>)}</optgroup>}
      {!orgs.some(o => o.id === cur.id) && cur.id && <option value={cur.id}>{cur.name} (platform)</option>}
    </select>
    {me.via_platform && <span className="cfg-pill warn">platform</span>}
    {me.unread_notices > 0 && <span className="cfg-pill" title="Unread organisation notices">{me.unread_notices}</span>}
  </label>;
}

/* ---------- sections ---------- */

function MyAccess() {
  const [me, reload] = useMe();
  if (!me) return <p className="cfg-note">Loading…</p>;
  return <div className="cfg-pane">
    <p><b>{me.tenant?.name}</b> · {pill(me.tenant?.kind ?? '')} {pill(me.tenant?.status ?? '')} · jurisdiction {me.tenant?.jurisdiction} · base currency {me.tenant?.base_currency}
      {me.via_platform && <> · {pill('entered as platform', 'warn')}</>}</p>
    <h4>My organisations</h4>
    <table className="cfg-table compact"><tbody>{(me.organisations ?? []).map((o: Row) => <tr key={o.id}><td>{o.name}</td><td>{pill(o.kind)}</td><td>{pill(o.membership)}</td>
      <td>{o.id === me.tenant?.id ? 'current' : <button onClick={() => void switchOrganisation(o.id, false)}>Switch</button>}</td></tr>)}</tbody></table>
    <h4>My roles here</h4>
    <p>{(me.grants ?? []).map((g: Row) => <span key={g.id}>{pill(g.role_code)} <small>{g.scope_kind !== 'TENANT' ? `${g.scope_kind.toLowerCase()} scope` : ''}{g.ends_at ? ` until ${when(g.ends_at)}` : ''}</small> </span>)}
      {me.platform_roles?.length > 0 && <> · platform: {me.platform_roles.map((r: string) => <span key={r}>{pill(r, 'warn')} </span>)}</>}</p>
    <details><summary>{me.permissions?.length} permissions (classic roles: {(me.classic_roles ?? []).join(', ')})</summary>
      <p className="cfg-note">{(me.permissions ?? []).join(' · ')}</p>
      {(me.duty_permissions ?? []).length > 0 && <p className="cfg-note">Checked per action (duty roles): {me.duty_permissions.join(' · ')}</p>}</details>
    <button onClick={reload}>Refresh</button>
  </div>;
}

function Members() {
  const [d, error, reload] = useData<Row>(`${A}/members`, 30_000);
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [accs] = useData<Row>('config/accounts', 0);
  const [err, msg, act] = useAct(reload);
  const [f, setF] = useState<Row>({ username: '', password: '', role_code: '' });
  const [g, setG] = useState<Row>({ membership_id: '', role_code: 'TRADER', scope_kind: 'TENANT', scope_ids: [] as string[], ends_at: '', reason: '' });
  const offered: string[] = roles?.offered ?? [];
  const roleList: Row[] = roles?.items ?? [];
  const add = (e: FormEvent) => { e.preventDefault(); void act(() => api(`${A}/members`, 'POST', { username: f.username, password: f.password || null, role_code: f.role_code || null }), 'Member added.'); };
  const grant = (e: FormEvent) => { e.preventDefault(); void act(() => api(`${A}/grants`, 'POST', { ...g, ends_at: g.ends_at ? new Date(g.ends_at).toISOString() : null }), 'Grant proposed (or active, by the organisation\'s approval setting).'); };
  return <div className="cfg-pane"><Msg error={error || err} notice={msg} />
    <table className="cfg-table compact"><thead><tr><th>Person</th><th>Kind</th><th>Status</th><th>Grants</th><th></th></tr></thead>
      <tbody>{(d?.items ?? []).map((m: Row) => <tr key={m.id}><td>{m.username}<br /><small>{m.display_name}{m.mfa ? ' · 2FA' : ''}</small></td><td>{pill(m.kind)}</td><td>{pill(m.status)}</td>
        <td>{(m.grants ?? []).map((x: Row) => <div key={x.id}>{pill(x.role_code)} {pill(x.status, x.status === 'PROPOSED' ? 'warn' : '')}
          <small> {x.scope_kind !== 'TENANT' ? `${x.scope_kind.toLowerCase()} ×${x.scope_ids.length}` : 'whole organisation'}{x.ends_at ? ` · until ${when(x.ends_at)}` : ''}{x.origin !== 'GRANT' ? ` · ${String(x.origin).toLowerCase()}` : ''}</small>
          {x.status === 'PROPOSED' && <><button onClick={() => void act(() => api(`${A}/grants/${x.id}/decision`, 'POST', { approve: true }), 'Approved.')}>Approve</button>
            <button onClick={() => void act(() => api(`${A}/grants/${x.id}/decision`, 'POST', { approve: false, note: window.prompt('Why refuse?') ?? '' }), 'Refused.')}>Refuse</button></>}
          {x.status === 'ACTIVE' && <button onClick={() => { const r = window.prompt('Why end this grant?'); if (r) void act(() => api(`${A}/grants/${x.id}/end`, 'POST', { reason: r }), 'Ended.'); }}>End</button>}</div>)}</td>
        <td>{m.status === 'ACTIVE' ? <button onClick={() => { const r = window.prompt('Why suspend?'); if (r) void act(() => api(`${A}/members/${m.id}/status`, 'POST', { status: 'SUSPENDED', reason: r }), 'Suspended.'); }}>Suspend</button>
          : m.status === 'SUSPENDED' && <button onClick={() => void act(() => api(`${A}/members/${m.id}/status`, 'POST', { status: 'ACTIVE', reason: 'reinstated' }), 'Reinstated.')}>Reinstate</button>}
          {m.status !== 'ENDED' && <button onClick={() => { const r = window.prompt('Why remove? (grants end, sessions close)'); if (r) void act(() => api(`${A}/members/${m.id}/status`, 'POST', { status: 'ENDED', reason: r }), 'Removed.'); }}>Remove</button>}</td></tr>)}</tbody></table>
    <form className="cfg-form" onSubmit={add} aria-label="Add a member"><h4>Add a member</h4>
      <label>Username <input required value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></label>
      <label>Temporary password (new people) <input type="password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></label>
      <label>Role <select value={f.role_code} onChange={e => setF({ ...f, role_code: e.target.value })}><option value="">none yet</option>
        {roleList.filter(r => !offered.length || offered.includes(r.code) || !r.template).map(r => <option key={r.code} value={r.code}>{r.name}</option>)}</select></label>
      <button>Add</button></form>
    <form className="cfg-form" onSubmit={grant} aria-label="Grant a role"><h4>Grant a role</h4>
      <label>Member <select required value={g.membership_id} onChange={e => setG({ ...g, membership_id: e.target.value })}><option value="">—</option>
        {(d?.items ?? []).filter((m: Row) => m.status === 'ACTIVE').map((m: Row) => <option key={m.id} value={m.id}>{m.username}</option>)}</select></label>
      <label>Role <select value={g.role_code} onChange={e => setG({ ...g, role_code: e.target.value })}>{roleList.map(r => <option key={r.code} value={r.code}>{r.name}{r.template ? '' : ' (custom)'}</option>)}</select></label>
      <label>Scope <select value={g.scope_kind} onChange={e => setG({ ...g, scope_kind: e.target.value, scope_ids: [] })}><option value="TENANT">whole organisation</option><option value="ACCOUNT">named accounts</option><option value="GROUP">account groups (desks / books)</option></select></label>
      {g.scope_kind === 'ACCOUNT' && <label>Accounts <select multiple value={g.scope_ids} onChange={e => setG({ ...g, scope_ids: [...e.target.selectedOptions].map(o => o.value) })}>
        {(accs?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code}</option>)}</select></label>}
      {g.scope_kind === 'GROUP' && <label>Group ids (comma separated) <input onChange={e => setG({ ...g, scope_ids: e.target.value.split(',').map(x => x.trim()).filter(Boolean) })} /></label>}
      <label>Ends (optional, e.g. holiday cover) <input type="datetime-local" value={g.ends_at} onChange={e => setG({ ...g, ends_at: e.target.value })} /></label>
      <label>Reason <input value={g.reason} onChange={e => setG({ ...g, reason: e.target.value })} /></label>
      <button>Propose</button>
      <small className="cfg-note">Nobody approves a grant they proposed or a grant to themselves. Separation-of-duty rules may block it, warn, or ask for a daily review.</small></form>
  </div>;
}

function Roles() {
  const [d, error, reload] = useData<Row>(`${A}/roles`, 0);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [err, msg, act] = useAct(reload);
  const [edit, setEdit] = useState<Row | null>(null);
  const groups = useMemo(() => { const g: Record<string, Row[]> = {}; for (const p of (cat?.permissions ?? []).filter((p: Row) => p.group !== 'platform')) (g[p.group] ??= []).push(p); return g; }, [cat]);
  const save = () => edit && void act(() => api(`${A}/roles/${edit.code}`, 'PUT', { name: edit.name, description: edit.description ?? '', permissions: edit.permissions, version: edit.version ?? null }), 'Role saved.');
  return <div className="cfg-pane"><Msg error={error || err} notice={msg} />
    <p className="cfg-note">Duty set: <b>{d?.duty_set}</b>. Templates come from the platform; copy one to make your own role (one person may hold several roles; your organisation decides).</p>
    <table className="cfg-table compact"><thead><tr><th>Role</th><th>Kind</th><th>Permissions</th><th></th></tr></thead>
      <tbody>{(d?.items ?? []).map((r: Row) => <tr key={(r.template ? 't' : 'c') + r.code}><td><b>{r.name}</b><br /><small>{r.code} · {r.description}</small></td><td>{pill(r.template ? (r.kind ?? 'template') : 'custom')}</td>
        <td><small>{r.permissions.length}</small></td><td><button onClick={() => setEdit(r.template ? { code: `${r.code}_COPY`, name: `${r.name} (copy)`, description: r.description, permissions: [...r.permissions] } : { ...r })}>{r.template ? 'Copy' : 'Edit'}</button>
          {!r.template && <button onClick={() => void act(() => api(`${A}/roles/${r.code}`, 'DELETE'), 'Role deleted.')}>Delete</button>}</td></tr>)}</tbody></table>
    {edit && <fieldset className="cfg-form" aria-label="Role editor"><legend>Role {edit.code}</legend>
      <label>Code <input value={edit.code} onChange={e => setEdit({ ...edit, code: e.target.value.toUpperCase() })} /></label>
      <label>Name <input value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></label>
      {Object.entries(groups).map(([grp, ps]) => <div key={grp}><b>{cat?.groups?.[grp] ?? grp}</b> {ps.map(p => <label key={p.code} className="inline" title={p.code}>
        <input type="checkbox" checked={edit.permissions.includes(p.code)} onChange={e => setEdit({ ...edit, permissions: e.target.checked ? [...edit.permissions, p.code] : edit.permissions.filter((x: string) => x !== p.code) })} /> {p.label}</label>)}</div>)}
      <button className="primary" onClick={save}>Save role</button><button onClick={() => setEdit(null)}>Close</button></fieldset>}
  </div>;
}

function Sod() {
  const [d, error, reload] = useData<Row>(`${A}/sod`, 0);
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [err, msg, act] = useAct(reload);
  const [f, setF] = useState<Row>({ role_a: 'TRADER', role_b: 'RISK_MANAGER', mode: 'WARN', note: '' });
  const codes: string[] = (roles?.items ?? []).map((r: Row) => r.code);
  return <div className="cfg-pane"><Msg error={error || err} notice={msg} />
    <p className="cfg-note">Pairs of roles one person should not hold together. Block refuses the grant; warn records it; compensate allows it when a second person reviews daily. Platform rules are minimums an organisation cannot remove.</p>
    <table className="cfg-table compact"><tbody>{(d?.items ?? []).map((r: Row) => <tr key={r.id}><td>{pill(r.role_a)} × {pill(r.role_b)}</td><td>{pill(r.mode, r.mode === 'BLOCK' ? 'live' : 'warn')}</td><td>{r.note}</td>
      <td>{r.platform ? pill('platform') : <button onClick={() => void act(() => api(`${A}/sod/${r.id}`, 'DELETE'), 'Removed.')}>Remove</button>}</td></tr>)}</tbody></table>
    <form className="cfg-form" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/sod`, 'POST', f), 'Rule added.'); }}>
      <select value={f.role_a} onChange={e => setF({ ...f, role_a: e.target.value })}>{codes.map(c => <option key={c}>{c}</option>)}</select>
      <select value={f.role_b} onChange={e => setF({ ...f, role_b: e.target.value })}>{codes.map(c => <option key={c}>{c}</option>)}</select>
      <select value={f.mode} onChange={e => setF({ ...f, mode: e.target.value })}><option>BLOCK</option><option>WARN</option><option>COMPENSATE</option></select>
      <input placeholder="note" value={f.note} onChange={e => setF({ ...f, note: e.target.value })} /><button>Add rule</button></form>
  </div>;
}

function Reviews() {
  const [d, error, reload] = useData<Row>(`${A}/reviews`, 60_000);
  const [err, msg, act] = useAct(reload);
  return <div className="cfg-pane"><Msg error={error || err} notice={msg} />
    <p className="cfg-note">Grants not confirmed within the review period are listed here; left for twice the period, they are suspended (never kept silently).</p>
    <table className="cfg-table compact"><tbody>{(d?.items ?? []).map((g: Row) => <tr key={g.id}><td>{g.username}</td><td>{pill(g.role_code)}</td><td>since {when(g.approved_at ?? g.created_at)}</td>
      <td><button onClick={() => void act(() => api(`${A}/reviews/${g.id}`, 'POST', { keep: true }), 'Confirmed.')}>Keep</button>
        <button onClick={() => void act(() => api(`${A}/reviews/${g.id}`, 'POST', { keep: false, note: 'access review' }), 'Removed.')}>Remove</button></td></tr>)}
      {!(d?.items ?? []).length && <tr><td className="cfg-note">Nothing due.</td></tr>}</tbody></table></div>;
}

function Delegations() {
  const [accs] = useData<Row>('config/accounts', 0);
  const [err, msg, act] = useAct();
  const [f, setF] = useState<Row>({ username: '', account_ids: [] as string[], access: 'VIEW', ends_at: '', reason: '' });
  return <div className="cfg-pane"><Msg error={err} notice={msg} />
    <p className="cfg-note">Give a family member, a delegate trader or an advisor access to named accounts only. They see it in their organisation switcher; you can end it any time (Members).
      Trading by a firm for an individual needs the firm's registration where the jurisdiction requires one.</p>
    <form className="cfg-form" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/delegations`, 'POST', { ...f, ends_at: f.ends_at ? new Date(f.ends_at).toISOString() : null }), 'Access given.'); }}>
      <label>Their username <input required value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></label>
      <label>Accounts <select multiple required value={f.account_ids} onChange={e => setF({ ...f, account_ids: [...e.target.selectedOptions].map(o => o.value) })}>
        {(accs?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.code} ({a.base_currency})</option>)}</select></label>
      <label>Access <select value={f.access} onChange={e => setF({ ...f, access: e.target.value })}><option value="VIEW">view only</option><option value="TRADE">view and trade</option></select></label>
      <label>Ends (optional) <input type="datetime-local" value={f.ends_at} onChange={e => setF({ ...f, ends_at: e.target.value })} /></label>
      <label>Reason <input value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></label><button>Give access</button></form></div>;
}

function OrgSettings() {
  const [d, error, reload] = useData<Row>(`${A}/settings`, 0);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [err, msg, act] = useAct(reload);
  const [s, setS] = useState<Row | null>(null);
  const eff = s ?? d?.effective;
  if (!d || !eff) return <Msg error={error} />;
  const o = d.organisation;
  const set = (k: string, v: unknown) => setS({ ...eff, [k]: v });
  return <div className="cfg-pane"><Msg error={err} notice={msg} />
    <fieldset className="cfg-form"><legend>{o.name} · {String(o.kind).toLowerCase()}</legend>
      <label>Self-approval (one person approving their own live run) <select value={eff.self_approval.mode} onChange={e => set('self_approval', { ...eff.self_approval, mode: e.target.value })}>
        {(cat?.self_approval_modes ?? []).map((m: string) => <option key={m} value={m} disabled={!(d.ceilings?.self_approval_modes ?? []).includes(m)}>{m.toLowerCase().replace(/_/g, ' ')}</option>)}</select></label>
      {eff.self_approval.mode === 'COOLING_OFF' && <label>Cooling-off minutes <input type="number" min={1} value={eff.self_approval.cooling_off_minutes} onChange={e => set('self_approval', { ...eff.self_approval, cooling_off_minutes: Number(e.target.value) })} /></label>}
      <label>Role grants <select value={eff.grant_approval} onChange={e => set('grant_approval', e.target.value)}><option value="SECOND_PERSON">approved by a second person</option><option value="DIRECT">active at once (small firms)</option></select></label>
      <label>Duty set <select value={eff.duty_set} onChange={e => set('duty_set', e.target.value)}>{(cat?.duty_sets ?? []).map((x: string) => <option key={x}>{x}</option>)}</select></label>
      <label className="inline"><input type="checkbox" checked={!!eff.mfa_required} onChange={e => set('mfa_required', e.target.checked)} /> Two-factor required for sensitive actions</label>
      <label>Session length (minutes) <input type="number" min={15} value={eff.session_minutes} onChange={e => set('session_minutes', Number(e.target.value))} /></label>
      <label>IP allow-list (comma separated, empty = any) <input value={(eff.ip_allow ?? []).join(', ')} onChange={e => set('ip_allow', e.target.value.split(',').map(x => x.trim()).filter(Boolean))} /></label>
      <label>Platform access to this organisation <select value={eff.transparency ?? ''} onChange={e => set('transparency', e.target.value || null)}>
        <option value="">platform default ({d.transparency})</option><option value="OPEN">open (logged)</option><option value="NOTIFY">notify us</option><option value="CONSENT">ask our consent</option></select></label>
      <label>Access review every (days) <input type="number" min={7} value={eff.review_days ?? ''} placeholder="platform default" onChange={e => set('review_days', e.target.value ? Number(e.target.value) : null)} /></label>
      <button className="primary" onClick={() => void act(() => api(`${A}/settings`, 'PUT', { settings: eff, reason: window.prompt('Reason for the change?') || 'settings' }), 'Saved.')}>Save settings</button></fieldset>
    <fieldset className="cfg-form"><legend>Jurisdiction and registration</legend>
      <p className="cfg-note">Jurisdiction {o.jurisdiction}{d.jurisdiction ? `: ${d.jurisdiction.notes}` : ''}</p>
      <label>Jurisdiction <select defaultValue={o.jurisdiction} id="acc-jur">{(cat?.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.code} · {j.name}</option>)}</select></label>
      <label>Registration type <input id="acc-regtype" defaultValue={o.registration?.type ?? ''} placeholder={(d.jurisdiction?.rules?.registrations ?? []).join(' / ')} /></label>
      <label>Registration number <input id="acc-regno" defaultValue={o.registration?.number ?? ''} /></label>
      <label>Base currency (consolidated view) <input id="acc-ccy" defaultValue={o.base_currency} /></label>
      <button onClick={() => { const v = (id: string) => (document.getElementById(id) as HTMLInputElement).value;
        void act(() => api(`${A}/settings`, 'PUT', { jurisdiction: v('acc-jur'), registration: { type: v('acc-regtype'), number: v('acc-regno') }, base_currency: v('acc-ccy').toUpperCase(), reason: 'jurisdiction and registration' }), 'Saved.'); }}>Save</button></fieldset>
  </div>;
}

function Notices() {
  const [d, error, reload] = useData<Row>(`${A}/notices`, 30_000);
  const [err, msg, act] = useAct(reload);
  return <div className="cfg-pane"><Msg error={error || err} notice={msg} />
    <h4>Platform access requests</h4>
    <table className="cfg-table compact"><tbody>{(d?.consents ?? []).map((c: Row) => <tr key={c.id}><td>{c.requested_by}</td><td>{c.reason}</td><td>{c.minutes} min</td><td>{pill(c.status)}</td>
      <td>{c.status === 'REQUESTED' && <><button onClick={() => void act(() => api(`${A}/consents/${c.id}/decision`, 'POST', { approve: true }), 'Allowed.')}>Allow</button>
        <button onClick={() => void act(() => api(`${A}/consents/${c.id}/decision`, 'POST', { approve: false }), 'Refused.')}>Refuse</button></>}</td></tr>)}</tbody></table>
    <h4>Who from the platform entered (access log)</h4>
    <table className="cfg-table compact"><tbody>{(d?.access_log ?? []).map((l: Row) => <tr key={l.id}><td>{when(l.at)}</td><td>{l.actor}</td><td>{pill(l.action)}</td><td>{l.mode}{l.emergency ? ' · emergency' : ''}</td><td>{l.reason}</td></tr>)}</tbody></table>
    <h4>Self-approvals to review</h4>
    <table className="cfg-table compact"><tbody>{(d?.self_approvals ?? []).map((s: Row) => <tr key={s.id}><td>{when(s.at)}</td><td>{s.actor}</td><td>{pill(s.mode)}</td><td>{s.subject}</td>
      <td>{s.reviewed_by ? `reviewed by ${s.reviewed_by}` : <button onClick={() => void act(() => api(`${A}/self-approvals/${s.id}/review`, 'POST'), 'Reviewed.')}>Mark reviewed</button>}</td></tr>)}</tbody></table>
    <h4>Notices</h4>
    <table className="cfg-table compact"><tbody>{(d?.items ?? []).map((n: Row) => <tr key={n.id}><td>{when(n.at)}</td><td>{pill(n.kind)}</td><td>{n.text}</td></tr>)}</tbody></table></div>;
}

function Invites({ platform }: { platform: boolean }) {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [err, msg, act] = useAct();
  const [code, setCode] = useState('');
  const [f, setF] = useState<Row>({ purpose: 'JOIN', role_code: '', days: 7, note: '' });
  return <div className="cfg-pane"><Msg error={err} notice={msg} />
    <form className="cfg-form" onSubmit={e => { e.preventDefault(); void act(async () => { const r = await api(`${A}/invites`, 'POST', { ...f, role_code: f.role_code || null }); setCode(r.code); }, 'Invitation created: the code is shown once.'); }}>
      <label>Invitation <select value={f.purpose} onChange={e => setF({ ...f, purpose: e.target.value })}><option value="JOIN">join this organisation</option>
        {platform && <><option value="NEW_FIRM">create a new firm</option><option value="NEW_INDIVIDUAL">create a personal organisation</option></>}</select></label>
      {f.purpose === 'JOIN' && <label>Role on joining <select value={f.role_code} onChange={e => setF({ ...f, role_code: e.target.value })}><option value="">none</option>{(roles?.items ?? []).map((r: Row) => <option key={r.code} value={r.code}>{r.name}</option>)}</select></label>}
      <label>Valid for days <input type="number" min={1} max={90} value={f.days} onChange={e => setF({ ...f, days: Number(e.target.value) })} /></label>
      <label>Note <input value={f.note} onChange={e => setF({ ...f, note: e.target.value })} /></label><button>Create invitation</button></form>
    {code && <p className="cfg-note">Code (send it to the person; shown once): <code>{code}</code></p>}</div>;
}

/* ---------- platform (developer) console ---------- */

function PlatformOrgs() {
  const [d, error, reload] = useData<Row>(`${A}/platform/tenants`, 30_000);
  const [err, msg, act] = useAct(reload);
  const [f, setF] = useState<Row>({ code: '', name: '', kind: 'FIRM', jurisdiction: 'GLOBAL', base_currency: 'USD', owner_username: '', duty_set: 'FULL' });
  const patch = (t: Row, body: Row) => { const r = window.prompt('Reason?'); if (r) void act(() => api(`${A}/platform/tenants/${t.id}`, 'PUT', { ...body, reason: r }), 'Saved.'); };
  return <div className="cfg-pane"><Msg error={error || err} notice={msg} />
    <table className="cfg-table compact"><thead><tr><th>Organisation</th><th>Kind</th><th>Status</th><th>Members</th><th>Jurisdiction</th><th>Plan / isolation</th><th></th></tr></thead>
      <tbody>{(d?.items ?? []).map((t: Row) => <tr key={t.id}><td><b>{t.name}</b><br /><small>{t.code} · {t.origin.toLowerCase()}</small></td><td>{pill(t.kind)}</td><td>{pill(t.status, t.status === 'ACTIVE' ? 'ok' : 'warn')}</td>
        <td>{t.members}</td><td>{t.jurisdiction}</td><td>{t.plan} · {t.isolation.toLowerCase()}</td>
        <td><button onClick={() => void switchOrganisation(t.id, true)}>Enter</button>
          <button onClick={() => { const r = window.prompt('Reason for the access request?'); if (r) void act(() => api(`${A}/platform/consents`, 'POST', { tenant_id: t.id, reason: r, minutes: 120 }), 'Requested.'); }}>Request consent</button>
          {t.code !== 'HOME' && (t.status === 'ACTIVE' ? <button onClick={() => patch(t, { status: 'SUSPENDED' })}>Suspend</button> : <button onClick={() => patch(t, { status: 'ACTIVE' })}>Reactivate</button>)}
          {t.code !== 'HOME' && t.status !== 'ARCHIVED' && <button onClick={() => patch(t, { status: 'ARCHIVED' })}>Archive</button>}
          <button onClick={() => { const v = window.prompt('Plan, features JSON — e.g. STANDARD,{"trading.live":false}', `${t.plan},${JSON.stringify(t.features ?? {})}`); if (!v) return;
            const [plan, ...rest] = v.split(','); try { patch(t, { plan, features: JSON.parse(rest.join(',') || '{}') }); } catch { window.alert('Features must be JSON.'); } }}>Plan & features</button>
          {t.code !== 'HOME' && <TierActions t={t} act={act} />}</td></tr>)}</tbody></table>
    <form className="cfg-form" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/platform/tenants`, 'POST', { ...f, owner_username: f.owner_username || null }), 'Organisation created.'); }} aria-label="Create an organisation">
      <h4>Create an organisation</h4>
      <label>Code <input required value={f.code} onChange={e => setF({ ...f, code: e.target.value })} /></label>
      <label>Name <input required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label>
      <label>Kind <select value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}><option value="FIRM">firm</option><option value="INDIVIDUAL">individual</option></select></label>
      <label>Jurisdiction <input value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value.toUpperCase() })} /></label>
      <label>Base currency <input value={f.base_currency} onChange={e => setF({ ...f, base_currency: e.target.value.toUpperCase() })} /></label>
      <label>Duty set <select value={f.duty_set} onChange={e => setF({ ...f, duty_set: e.target.value })}>{['FULL', 'LEAN', 'SINGLE_OWNER', 'INDIVIDUAL', 'CUSTOM'].map(x => <option key={x}>{x}</option>)}</select></label>
      <label>Owner (existing username) <input value={f.owner_username} onChange={e => setF({ ...f, owner_username: e.target.value })} /></label><button>Create</button></form></div>;
}

/* Isolation tier (1.34.0): an organisation moves to its own schema or a dedicated database by the automated procedure
 * (no order in flight → pause → copy → verify every table → switch → resume), and back by rollback. */
function TierActions({ t, act }: { t: Row; act: (f: () => Promise<unknown>, ok: string) => Promise<void> }) {
  const url = `${A}/platform/tenants/${t.id}/tier`;
  if (t.isolation !== 'POOLED')
    return <button onClick={() => { const r = window.prompt(`Move ${t.name} back to the shared tables? Its rows are copied back. Reason:`); if (r) void act(() => api(`${url}/rollback`, 'POST', { reason: r }), 'Moved back to the shared tables.'); }}>Roll back tier</button>;
  return <>
    <button onClick={() => { const r = window.prompt(`Move ${t.name} to its own schema? Trading pauses for the copy (seconds). Reason:`); if (r) void act(() => api(url, 'POST', { to: 'SCHEMA', reason: r }), 'Moved to its own schema (verified).'); }}>Own schema</button>
    <button onClick={() => { const env = window.prompt('Environment variable on this server holding the dedicated database address (COREI_TIER_DB_…):', 'COREI_TIER_DB_'); if (!env) return;
      const web = window.prompt('Web address of the dedicated COREI instance (people are sent there):', 'https://'); const r = window.prompt('Reason:'); if (r) void act(() => api(url, 'POST', { to: 'DATABASE', target: env, url: web, reason: r }), 'Moved to its dedicated database (verified).'); }}>Dedicated database</button></>;
}

function TierMoves() {
  const [d, error] = useData<Row>(`${A}/platform/tier-moves`, 30_000);
  return <div className="cfg-pane"><Msg error={error} />
    <p className="cfg-note">Every move: no order in flight → pause (firm-wide HALTED) → copy → verify (rows and checksum of every table) → switch → resume. A failure changes nothing and resumes trading.</p>
    <table className="cfg-table compact"><thead><tr><th>When</th><th>Organisation</th><th>From → to</th><th>Target</th><th>State</th><th>Steps</th><th>By · reason</th></tr></thead>
      <tbody>{(d?.items ?? []).map((m: Row) => <tr key={m.id}><td>{when(m.created_at)}</td><td><small>{m.tenant_id}</small></td><td>{m.from_tier.toLowerCase()} → {m.to_tier.toLowerCase()}</td>
        <td>{m.target}</td><td>{pill(m.state, m.state === 'FAILED' ? 'live' : m.state === 'SWITCHED' || m.state === 'ROLLED_BACK' ? 'ok' : 'warn')}</td>
        <td><small>{(m.steps ?? []).map((x: Row) => x.step + (x.error ? ` (${x.error})` : '')).join(' → ')}</small></td><td>{m.requested_by} · {m.reason}</td></tr>)}</tbody></table></div>;
}

/* The permission map (1.34.0): every action of the platform, the permission it needs, the classic roles that could
 * always do it, and whether you can now. */
function PermissionMap() {
  const [d, error] = useData<Row>(`${A}/endpoints`, 300_000);
  const [q, setQ] = useState(''), [mine, setMine] = useState('all');
  const rows = useMemo(() => (d?.items ?? []).filter((r: Row) => (!q || `${r.method} ${r.path} ${r.permission}`.toLowerCase().includes(q.toLowerCase()))
    && (mine === 'all' || (mine === 'yes') === r.you)), [d, q, mine]);
  return <div className="cfg-pane"><Msg error={error} />
    <p className="cfg-note">{d?.count ?? '…'} actions, {d?.unmapped ?? 0} without a permission. Duty roles are checked against the permission; the four classic roles keep exactly what they could always do.</p>
    <div className="cfg-form"><label>Find <input value={q} onChange={e => setQ(e.target.value)} placeholder="orders, risk/limits, strategy.edit…" aria-label="Find an action" /></label>
      <label>Show <select value={mine} onChange={e => setMine(e.target.value)} aria-label="Filter by access"><option value="all">all</option><option value="yes">what I can do</option><option value="no">what I cannot do</option></select></label></div>
    <table className="cfg-table compact"><thead><tr><th>Action</th><th>Permission</th><th>Classic roles</th><th>You</th></tr></thead>
      <tbody>{rows.slice(0, 400).map((r: Row) => <tr key={`${r.method} ${r.path}`}><td><code>{r.method} {r.path}</code></td><td>{r.permission === 'AUTH' ? 'signed in (checks its own rules)' : r.permission}</td>
        <td><small>{(r.classic ?? []).join(', ')}</small></td><td>{r.you ? pill('yes', 'ok') : pill('no')}</td></tr>)}</tbody></table>
    {rows.length > 400 && <p className="cfg-note">Showing 400 of {rows.length}: narrow the search.</p>}</div>;
}

function JsonSetting({ k, v, reload }: { k: string; v: Row; reload: () => void }) {
  const [text, setText] = useState(JSON.stringify(v.value, null, 2));
  const [err, msg, act] = useAct(reload);
  return <fieldset className="cfg-form"><legend>{k}</legend><Msg error={err} notice={msg} />
    <textarea rows={Math.min(14, text.split('\n').length + 1)} value={text} onChange={e => setText(e.target.value)} style={{ fontFamily: 'monospace', width: '100%' }} />
    <small className="cfg-note">v{v.version} · {v.updated_by} · {when(v.updated_at)}</small>
    <button onClick={() => { let value; try { value = JSON.parse(text); } catch { window.alert('Not valid JSON.'); return; }
      void act(() => api(`${A}/platform/settings/${k}`, 'PUT', { value, version: v.version, reason: window.prompt('Reason?') || 'platform setting' }), 'Saved.'); }}>Save</button></fieldset>;
}

function PlatformSettings() {
  const [d, error, reload] = useData<Row>(`${A}/platform/settings`, 0);
  const [err, msg, act] = useAct(reload);
  if (!d) return <Msg error={error} />;
  const ob = d.settings.onboarding;
  const toggle = (k: string) => void act(() => api(`${A}/platform/settings/onboarding`, 'PUT', { value: { ...ob.value, [k]: !ob.value[k] }, version: ob.version, reason: `onboarding ${k}` }), 'Saved.');
  return <div className="cfg-pane"><Msg error={err} notice={msg} />
    <fieldset className="cfg-form"><legend>Who can join (onboarding modes)</legend>
      {['owner_family', 'in_house', 'invited_firms', 'public_individuals', 'public_firms'].map(k => <label key={k} className="inline"><input type="checkbox" checked={!!ob.value[k]} onChange={() => toggle(k)} /> {k.replace(/_/g, ' ')}</label>)}
      <small className="cfg-note">Per jurisdiction overrides (by_jurisdiction) below. Public modes may need a licence where you serve others: check the jurisdiction profiles.</small></fieldset>
    {Object.entries(d.settings as Row).map(([k, v]) => <JsonSetting key={`${k}-${(v as Row).version}`} k={k} v={v as Row} reload={reload} />)}
    <h4>Jurisdiction rule profiles</h4>
    {(d.jurisdictions ?? []).map((j: Row) => <JurisdictionEditor key={j.code} j={j} reload={reload} />)}
    <JurisdictionEditor j={{ code: '', name: '', rules: { static_ip_required: false, algo_id_required: false, licensed_modes: [] }, notes: '' }} reload={reload} />
  </div>;
}

function JurisdictionEditor({ j, reload }: { j: Row; reload: () => void }) {
  const [code, setCode] = useState(j.code), [name, setName] = useState(j.name), [rules, setRules] = useState(JSON.stringify(j.rules)), [notes, setNotes] = useState(j.notes);
  const [err, msg, act] = useAct(reload);
  return <div className="cfg-form inline-form"><Msg error={err} notice={msg} />
    <input aria-label="Jurisdiction code" value={code} placeholder="new code" size={6} onChange={e => setCode(e.target.value.toUpperCase())} disabled={!!j.code} />
    <input aria-label="Jurisdiction name" value={name} onChange={e => setName(e.target.value)} />
    <input aria-label="Rules JSON" value={rules} onChange={e => setRules(e.target.value)} style={{ fontFamily: 'monospace', minWidth: 280 }} />
    <input aria-label="Notes" value={notes} onChange={e => setNotes(e.target.value)} />
    <button onClick={() => { let r; try { r = JSON.parse(rules); } catch { window.alert('Rules must be JSON.'); return; }
      void act(() => api(`${A}/platform/jurisdictions/${code}`, 'PUT', { name, rules: r, notes }), 'Saved.'); }}>Save</button></div>;
}

function PlatformUsers() {
  const [d, error, reload] = useData<Row>(`${A}/platform/users`, 60_000);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [err, msg, act] = useAct(reload);
  return <div className="cfg-pane"><Msg error={error || err} notice={msg} />
    <table className="cfg-table compact"><thead><tr><th>User</th><th>Organisations</th><th>Platform roles</th><th></th></tr></thead>
      <tbody>{(d?.items ?? []).map((u: Row) => <tr key={u.id}><td>{u.username}<br /><small>{u.status}{u.mfa ? ' · 2FA' : ''}</small></td>
        <td><small>{(u.memberships ?? []).map((m: Row) => `${m.tenant} (${String(m.kind).toLowerCase()})`).join(', ')}</small></td>
        <td>{(u.platform_roles ?? []).map((r: string) => <span key={r}>{pill(r, 'warn')} </span>)}</td>
        <td><button onClick={() => { const v = window.prompt(`Platform roles for ${u.username} (comma separated): ${(cat?.platform_roles ?? []).map((r: Row) => r.code).join(', ')}`, (u.platform_roles ?? []).join(',')); if (v === null) return;
          void act(() => api(`${A}/platform/users/${u.id}/platform-roles`, 'PUT', { platform_roles: v.split(',').map(x => x.trim()).filter(Boolean), reason: window.prompt('Reason?') || 'platform roles' }), 'Saved.'); }}>Platform roles</button></td></tr>)}</tbody></table>
    <p className="cfg-note">Developer / platform owner = every access and every control in every organisation; each entry into an organisation is logged and shown to it.</p></div>;
}

function PlatformLog() {
  const [d, error] = useData<Row>(`${A}/platform/access-log`, 30_000);
  return <div className="cfg-pane"><Msg error={error} />
    <table className="cfg-table compact"><thead><tr><th>When</th><th>Who</th><th>Organisation</th><th>Action</th><th>Mode</th><th>Reason</th></tr></thead>
      <tbody>{(d?.items ?? []).map((l: Row) => <tr key={l.id}><td>{when(l.at)}</td><td>{l.actor}</td><td>{l.tenant_code}</td><td>{pill(l.action)}</td><td>{l.mode}{l.emergency ? ' · emergency' : ''}</td><td>{l.reason}</td></tr>)}</tbody></table></div>;
}

export default function AccessView() {
  const [me] = useMe();
  const has = (p: string) => (me?.permissions ?? []).includes(p);
  const platform = !!me?.platform;
  const s = (id: string, label: string, group: Section['group'], hint: string, body: () => ReactNode, show = true): Section | null =>
    show ? { id, label, group, hint, render: () => body() } : null;
  const sections = [
    s('me', 'My access', 'Overview', 'Your organisation, your roles and permissions here, and the organisations you can switch to.', () => <MyAccess />),
    s('members', 'Members & grants', 'Work', 'People in this organisation and the roles they hold (scope, end date, approval).', () => <Members />, has('org.view')),
    s('roles', 'Roles', 'Work', 'Platform role templates and your own roles (permissions in groups).', () => <Roles />, has('org.view')),
    s('sod', 'Separation of duties', 'Work', 'Role pairs one person should not hold together.', () => <Sod />, has('org.view')),
    s('reviews', 'Access reviews', 'Monitor', 'Grants due for confirmation.', () => <Reviews />, has('org.reviews.decide') || has('org.members.manage')),
    s('delegations', 'Family & delegates', 'Work', 'Give view or trade access to named accounts.', () => <Delegations />, has('org.delegations.manage')),
    s('notices', 'Notices & platform access', 'Monitor', 'Platform access requests, who entered, self-approvals to review, notices.', () => <Notices />, has('org.view')),
    s('invites', 'Invitations', 'Work', 'Invite people to join (or, for the platform, to create an organisation).', () => <Invites platform={platform} />, has('org.members.manage') || platform),
    s('permissions', 'Permission map', 'Monitor', 'Every action, the permission it needs, and whether you can do it here.', () => <PermissionMap />, has('org.view')),
    s('settings', 'Organisation settings', 'Configure', 'Self-approval, grant approval, duty set, two-factor, sessions, IP allow-list, platform access, jurisdiction and registration.', () => <OrgSettings />, has('org.view')),
    s('platform-orgs', 'Platform · Organisations', 'Configure', 'Every organisation: create, enter (logged), consent, suspend, archive, plan, isolation, features.', () => <PlatformOrgs />, platform),
    s('platform-settings', 'Platform · Settings', 'Configure', 'Onboarding modes, transparency, ceilings, catalogue writes, duty sets, review period, jurisdictions.', () => <PlatformSettings />, platform),
    s('platform-users', 'Platform · Users', 'Configure', 'Every user, their organisations and platform roles.', () => <PlatformUsers />, platform),
    s('platform-tiers', 'Platform · Isolation tiers', 'Monitor', 'Organisation moves to an own schema or a dedicated database, and rollbacks, step by step.', () => <TierMoves />, platform),
    s('platform-log', 'Platform · Access log', 'Monitor', 'Every platform entry into an organisation and every consent.', () => <PlatformLog />, platform),
  ].filter(Boolean) as Section[];
  return <StageShell view="Access" sections={sections} groupLabels={{ Overview: 'Me', Work: 'Organisation', Monitor: 'Oversight', Configure: 'Settings & platform' }} defaultSection="me"
    initialTabs={['me', 'members', 'settings']} />;
}

/* Sign-up, shown on the sign-in screen when an onboarding mode allows it (public, or with an invitation code). */
export function SignUp({ done }: { done: () => void }) {
  const [opts] = useData<Row>(`${A}/signup/options`, 0);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState<Row>({ kind: 'INDIVIDUAL', username: '', display_name: '', password: '', email: '', organisation: '', jurisdiction: 'GLOBAL', base_currency: 'USD', invite_code: '' });
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  if (!opts || !(opts.public || opts.invite)) return null;
  const submit = async (e: FormEvent) => { e.preventDefault(); setErr('');
    try { await api(`${A}/signup`, 'POST', { ...f, email: f.email || null, organisation: f.organisation || null, invite_code: f.invite_code || null }); setMsg('Account created: sign in.'); done(); }
    catch (x) { setErr((x as Error).message); } };
  return <div className="cfg-signup">{!open ? <button type="button" onClick={() => setOpen(true)}>Create an account{opts.public ? '' : ' (with an invitation)'}</button>
    : <form className="cfg-form" onSubmit={submit} aria-label="Create an account">
      <label>I am <select value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}><option value="INDIVIDUAL">an individual</option><option value="FIRM">a firm</option></select></label>
      <label>Username <input required value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></label>
      <label>Name <input value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} /></label>
      <label>Password <input required type="password" autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></label>
      <label>Email <input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      {f.kind === 'FIRM' && <label>Firm name <input value={f.organisation} onChange={e => setF({ ...f, organisation: e.target.value })} /></label>}
      <label>Country / jurisdiction <select value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value })}>{(opts.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
      <label>Base currency <input value={f.base_currency} onChange={e => setF({ ...f, base_currency: e.target.value.toUpperCase() })} /></label>
      <label>Invitation code {opts.public ? '(optional)' : ''} <input value={f.invite_code} onChange={e => setF({ ...f, invite_code: e.target.value })} /></label>
      {err && <p role="alert" className="cfg-error">{err}</p>}{msg && <p className="cfg-note">{msg}</p>}
      <button className="primary">Create account</button></form>}</div>;
}
