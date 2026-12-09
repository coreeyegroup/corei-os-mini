/* Access (1.33.0 DEC-182; 1.34.0 DEC-183; redesigned 1.35.0 DEC-184): people, roles and organisations, task first.
 * Why: one screen for individuals, firms and the developer team — Team (people and what they may do), Roles in plain
 * words, one Approvals inbox, Access reviews, Activity, Settings as four cards, My account, and the developer console
 * (organisations with a one-step New organisation wizard, users, platform settings, isolation tiers, access log).
 * Every capability of 1.33–1.34 stays; rare options sit under Advanced.
 * Must never: show a platform section to someone without a platform role; show an invitation code or temporary
 * password again after its dialog closes; save an audited change without its reason; use browser pop-ups. */
import { useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { api, TwoFactor, type Session } from './Configuration';
import { goto } from './nav';
import StageShell, { Msg, pill, useData, when, type Row, type Section } from './StageShell';
import './access.css';
import { Info } from './Info';

const A = 'access';

function useAct(reload?: () => void): [string, string, (f: () => Promise<unknown>, ok: string) => Promise<boolean>, () => void] {
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  return [err, msg, async (f, ok) => { setErr(''); setMsg(''); try { await f(); setMsg(ok); reload?.(); return true; } catch (e) { setErr((e as Error).message); return false; } },
    () => { setErr(''); setMsg(''); }];
}

export function useMe(): [Row | null, () => void] {
  const [me, , reload] = useData<Row>(`${A}/me`, 60_000);
  return [me, reload];
}

/* ---------- shared pieces ---------- */

/* A modal in the workstation's one window standard (windows.css): the same title bar, close button, surface and type
 * as every floating window; the body scrolls and the action row stays visible at the bottom. */
function Dialog({ title, children, onClose, wide }: { title: string; children: ReactNode; onClose: () => void; wide?: boolean }) {
  return <div className="win-modal" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div className={`fw win-dialog${wide ? ' wide' : ''}`} role="dialog" aria-modal="true" aria-label={title} onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } }}>
      <div className="fw-title"><span className="fw-caption"><strong>{title}</strong></span>
        <button type="button" title="Close (Esc)" aria-label="Close window" onClick={onClose}>✕</button></div>
      <div className="fw-body">{children}</div>
    </div></div>;
}

type Ask = { title: string; effect: ReactNode; confirm: string; danger?: boolean; reason?: boolean; typeName?: string; run: (reason: string) => Promise<unknown> };
/* A confirmation with its effect in words and, where audited, a required reason. */
function useConfirm(done?: () => void): [ReactNode, (a: Ask) => void] {
  const [ask, setAsk] = useState<Ask | null>(null);
  const [reason, setReason] = useState(''), [typed, setTyped] = useState(''), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const close = () => { setAsk(null); setReason(''); setTyped(''); setErr(''); };
  const node = ask && <Dialog title={ask.title} onClose={close}>
    <form className="acc-form" onSubmit={async e => { e.preventDefault(); setBusy(true); setErr('');
      try { await ask.run(reason.trim()); close(); done?.(); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); } }}>
      <div className={`acc-effect${ask.danger ? ' danger' : ''}`}>{ask.effect}</div>
      {ask.reason !== false && <label>Reason (kept in the audit trail)<textarea required minLength={3} rows={2} value={reason} onChange={e => setReason(e.target.value)} autoFocus /></label>}
      {ask.typeName && <label>Type <b>{ask.typeName}</b> to confirm<input value={typed} onChange={e => setTyped(e.target.value)} /></label>}
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={close}>Cancel</button>
        <button className={ask.danger ? 'danger' : 'primary'} disabled={busy || (!!ask.typeName && typed !== ask.typeName)}>{ask.confirm}</button></div>
    </form></Dialog>;
  return [node, a => setAsk(a)];
}

/* The action row of a section. Its purpose is the section's explanation: behind an ⓘ (rule E), never a sentence on screen. */
function Bar({ purpose, children }: { purpose: string; children?: ReactNode }) {
  return <div className="acc-bar"><span className="acc-bar-actions">{children}</span><Info label="About this section">{purpose}</Info></div>;
}

/* Counts as one stat strip (rule D): label and value side by side on one line. */
function Stats({ items }: { items: [string, ReactNode, string?][] }) {
  return <div className="intel-kpis acc-stats">{items.map(([label, value, tone]) => <div key={label} className={`intel-kpi ${tone ?? ''}`}><small>{label}</small><b>{value ?? '–'}</b></div>)}</div>;
}

function Empty({ text, children }: { text: string; children?: ReactNode }) {
  return <div className="acc-empty"><p>{text}</p>{children}</div>;
}

const STATUS_TONE: Record<string, string> = { ACTIVE: 'ok', APPROVED: 'ok', PROPOSED: 'warn', REQUESTED: 'warn', INVITED: 'warn', SUSPENDED: 'off', ENDED: 'off',
  ARCHIVED: 'off', REJECTED: 'off', LOCKED: 'live', FAILED: 'live', SWITCHED: 'ok', ROLLED_BACK: 'ok', RUNNING: 'warn' };
const STATUS_WORD: Record<string, string> = { PROPOSED: 'Waiting approval', REQUESTED: 'Waiting', ENDED: 'Removed' };
const status = (s: string) => pill(STATUS_WORD[s] ?? s, STATUS_TONE[s] ?? '');
const kindWord = (k: string, family?: boolean) => family ? 'Family' : k === 'FIRM' ? 'Firm' : k === 'INDIVIDUAL' ? 'Individual' : k;
const nice = (s: string) => String(s ?? '').toLowerCase().replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
const iso = (local: string) => local ? new Date(local).toISOString() : null;

function useRoleNames(): Record<string, Row> {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  return useMemo(() => Object.fromEntries((roles?.items ?? []).map((r: Row) => [r.code, r])), [roles]);
}

function Tabs({ tabs, value, set }: { tabs: [string, string][]; value: string; set: (v: string) => void }) {
  return <div className="acc-tabs" role="tablist">{tabs.map(([id, label]) =>
    <button key={id} role="tab" aria-selected={value === id} className={value === id ? 'on' : ''} onClick={() => set(id)}>{label}</button>)}</div>;
}

/* ---------- organisation switcher (top bar) and entering an organisation ---------- */

export async function switchOrganisation(id: string, reason = '', emergency = false) {
  await api(`${A}/switch`, 'POST', { tenant_id: id, reason, emergency });
  window.location.reload();
}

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

/* The organisation switcher in the top bar: the current organisation, the others this person belongs to, and for the
 * platform every other organisation (entered with a reason). */
export function OrgSwitcher() {
  const [me] = useMe();
  const [tenants] = useData<Row>(me?.platform ? `${A}/platform/tenants` : null, 120_000);
  const [entering, setEntering] = useState<Row | null>(null);
  if (!me) return null;
  const orgs: Row[] = me.organisations ?? [];
  const others: Row[] = me.platform ? (tenants?.items ?? []).filter((t: Row) => !orgs.some(o => o.id === t.id)) : [];
  const cur = me.tenant ?? {};
  return <label className="org-switch" title={`${cur.kind === 'INDIVIDUAL' ? 'Personal' : 'Firm'} organisation${me.via_platform ? ' · entered as platform' : ''}`}>
    <span className="sr-only">Organisation</span>
    <select aria-label="Organisation" value={cur.id ?? ''} onChange={e => { const id = e.target.value; if (!id) return;
      if (orgs.some(o => o.id === id)) void switchOrganisation(id).catch(x => window.console.error(x));
      else setEntering(others.find(o => o.id === id) ?? { id, name: id }); }}>
      <optgroup label="My organisations">{orgs.map(o => <option key={o.id} value={o.id}>{o.name} ({String(o.kind).toLowerCase()})</option>)}</optgroup>
      {others.length > 0 && <optgroup label="Platform: enter (logged)">{others.map(o => <option key={o.id} value={o.id}>{o.name} · {o.code}</option>)}</optgroup>}
      {!orgs.some(o => o.id === cur.id) && cur.id && <option value={cur.id}>{cur.name} (platform)</option>}
    </select>
    {me.via_platform && <span className="cfg-pill warn">platform</span>}
    {me.unread_notices > 0 && <span className="cfg-pill" title="Unread organisation notices">{me.unread_notices}</span>}
    {entering && <EnterDialog org={entering} onClose={() => setEntering(null)} />}
  </label>;
}

/* ---------- My account ---------- */

function PasswordDialog({ onClose }: { onClose: () => void }) {
  const [f, setF] = useState({ current_password: '', new_password: '', again: '' });
  const [err, msg, act] = useAct();
  return <Dialog title="Change password" onClose={onClose}>
    <form className="acc-form" onSubmit={e => { e.preventDefault(); if (f.new_password !== f.again) return;
      void act(() => api('operator/password', 'POST', { current_password: f.current_password, new_password: f.new_password }), 'Password changed.'); }}>
      <label>Current password<input type="password" autoComplete="current-password" required value={f.current_password} onChange={e => setF({ ...f, current_password: e.target.value })} /></label>
      <label>New password<input type="password" autoComplete="new-password" required value={f.new_password} onChange={e => setF({ ...f, new_password: e.target.value })} /></label>
      <label>New password again<input type="password" autoComplete="new-password" required value={f.again} onChange={e => setF({ ...f, again: e.target.value })} /></label>
      {f.again && f.again !== f.new_password && <p className="cfg-error">The two new passwords differ.</p>}
      <Msg error={err} notice={msg} />
      <div className="acc-actions"><button type="button" onClick={onClose}>Close</button><button className="primary">Change password</button></div>
    </form></Dialog>;
}

function TwoFactorDialog({ onClose }: { onClose: () => void }) {
  const [session, , reload] = useData<Session>('operator/session', 0);
  return <Dialog title="Two-factor sign-in" onClose={onClose}>
    {session ? <TwoFactor session={session} done={() => { reload(); onClose(); }} cancel={onClose} /> : <p className="cfg-note">Loading…</p>}</Dialog>;
}

/* Who this login is, in one line: the developer (platform), an organisation's owner or member, or an individual. */
function identity(me: Row): { title: string; text: string; tone: string } {
  const t = me.tenant ?? {}, owner = (me.grants ?? []).some((g: Row) => g.role_code === 'OWNER' && g.status === 'ACTIVE');
  const role = (me.platform_roles ?? []).map((r: string) => nice(r.replace('PLATFORM_', ''))).join(', ');
  if ((me.platform_roles ?? []).length) return { title: `Developer · Platform ${role.toLowerCase()}`, tone: 'warn',
    text: `Every access and control on the platform. You are working inside ${t.name} (${kindWord(t.kind).toLowerCase()})${me.via_platform ? ', entered as the platform (logged)' : owner ? ' as its owner' : ''}. Create and enter organisations from Platform · Organisations.` };
  if (t.kind === 'INDIVIDUAL') return { title: 'Individual', tone: 'ok', text: `Your personal organisation ${t.name}: your own accounts${owner ? ', you are its owner' : ''}.` };
  return { title: owner ? `Firm owner · ${t.name}` : `Firm member · ${t.name}`, tone: 'ok', text: owner ? 'Everything in this firm, including adding administrators.' : 'What you can do depends on the roles below.' };
}

function MyAccount() {
  const [me, reload] = useMe();
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const names = useRoleNames();
  const [pw, setPw] = useState(false), [tf, setTf] = useState(false);
  const [confirm, ask] = useConfirm(reload);
  if (!me) return <p className="cfg-note">Loading…</p>;
  const id = identity(me), acc: Row = me.account ?? {};
  const groups: Record<string, string[]> = {};
  for (const p of (cat?.permissions ?? []) as Row[]) if ((me.permissions ?? []).includes(p.code) && p.group !== 'platform') (groups[cat?.groups?.[p.group] ?? p.group] ??= []).push(p.label);
  const grants: Row[] = me.grants ?? [];
  const main = grants.filter(g => names[g.role_code]?.kind !== 'LEGACY'), classic = grants.filter(g => names[g.role_code]?.kind === 'LEGACY');
  const roleCard = (g: Row) => <div key={g.id} className="acc-role-mini"><b>{names[g.role_code]?.name ?? nice(g.role_code)}</b>
    <small>{names[g.role_code]?.summary ?? ''}</small><small>{g.scope_kind === 'TENANT' ? 'All accounts' : `${g.scope_ids?.length ?? 0} account(s) / group(s)`}{g.ends_at ? ` · until ${when(g.ends_at)}` : ''}</small></div>;
  return <div className="acc-page">
    <Bar purpose="Who you are signed in as, your sign-in security, your organisations and what you can do here.">
      <button onClick={() => setPw(true)}>Change password</button><button onClick={reload}>Refresh</button></Bar>
    <section className={`acc-card acc-identity ${id.tone}`}><span className="acc-kicker">Signed in as</span>
      <h3>{acc.display_name || me.username} <small>{me.username}</small></h3>
      <p><b>{id.title}</b></p><p>{id.text}</p></section>
    <div className="acc-grid two">
      <section className="acc-card"><h4>Sign-in & security</h4><dl className="acc-dl">
        <dt>Two-factor sign-in</dt><dd>{acc.two_factor ? pill('On', 'ok') : pill('Off', 'warn')} <button className="linkish" onClick={() => setTf(true)}>{acc.two_factor ? 'Manage' : 'Set up'}</button></dd>
        <dt>Password</dt><dd>{acc.must_change_password ? 'Temporary: change it now' : 'Set by you'} <button className="linkish" onClick={() => setPw(true)}>Change</button></dd>
        <dt>Last sign-in</dt><dd>{acc.last_sign_in ? when(acc.last_sign_in) : '–'}</dd>
        <dt>Active sessions</dt><dd>{acc.sessions?.active ?? 0}{acc.sessions?.last_seen ? ` · last seen ${when(acc.sessions.last_seen)}` : ''}
          {acc.sessions?.active > 1 && me.membership_id && <button className="linkish" onClick={() => ask({ title: 'Sign out everywhere', confirm: 'Sign out', danger: true,
            effect: <>All your sessions end, this one included; you sign in again.</>, run: reason => api(`${A}/people/${me.membership_id}/end-sessions`, 'POST', { reason }) })}>Sign out everywhere</button>}</dd>
        {acc.email && <><dt>Email</dt><dd>{acc.email}</dd></>}</dl>
        {!acc.two_factor && (me.platform_roles ?? []).length > 0 && <p className="cfg-error">The developer login can do everything: turn on two-factor sign-in.</p>}</section>
      <section className="acc-card"><h4>My organisations</h4>
        <ul className="acc-list">{(me.organisations ?? []).map((o: Row) => <li key={o.id}><span><b>{o.name}</b> {pill(kindWord(o.kind))} {o.membership === 'OWNER' && <small>owner</small>}</span>
          {o.id === me.tenant?.id ? <small>current</small> : <button onClick={() => void switchOrganisation(o.id)}>Switch</button>}</li>)}</ul>
        {me.platform && <button className="linkish" onClick={() => goto('Access', 'platform-orgs')}>Platform · Organisations ↗</button>}</section>
    </div>
    <section className="acc-card"><h4>My roles here</h4>
      {!main.length && !classic.length && !(me.platform_roles ?? []).length && <p className="cfg-note">No role yet: ask your administrator.</p>}
      <div className="acc-grid">{(me.platform_roles ?? []).map((r: string) => { const p = (cat?.platform_roles ?? []).find((x: Row) => x.code === r);
        return <div key={r} className="acc-role-mini platform"><b>{p?.name ?? nice(r.replace('PLATFORM_', 'Platform '))}</b><small>{p?.description ?? 'Developer team role'}</small><small>Every organisation</small></div>; })}
        {main.map(roleCard)}</div>
      {classic.length > 0 && <details><summary>Classic roles from before organisations ({classic.length}) — kept, not needed when you are Owner</summary><div className="acc-grid">{classic.map(roleCard)}</div></details>}</section>
    <section className="acc-card"><details><summary><b>What I can do here</b> ({(me.permissions ?? []).length} permissions)</summary>
      <div className="acc-grid">{Object.entries(groups).map(([g, labels]) => <div key={g}><b>{g}</b><ul className="acc-can">{labels.map(l => <li key={l}>{l}</li>)}</ul></div>)}</div></details></section>
    {pw && <PasswordDialog onClose={() => setPw(false)} />}
    {tf && <TwoFactorDialog onClose={() => { setTf(false); reload(); }} />}
    {confirm}
  </div>;
}

/* ---------- Team and the person page ---------- */

function RolePicker({ roles, offered, value, set, single }: { roles: Row[]; offered: string[]; value: string[]; set: (v: string[]) => void; single?: boolean }) {
  const list = roles.filter(r => r.kind !== 'LEGACY' || value.includes(r.code));
  const first = list.filter(r => !offered.length || offered.includes(r.code) || !r.template);
  const rest = list.filter(r => !first.includes(r));
  const card = (r: Row) => <label key={r.code} className={`acc-pick${value.includes(r.code) ? ' on' : ''}`}>
    <input type={single ? 'radio' : 'checkbox'} name="role" checked={value.includes(r.code)} onChange={e => set(single ? [r.code] : e.target.checked ? [...value, r.code] : value.filter(x => x !== r.code))} />
    <b>{r.name}</b><small>{r.summary || r.description}</small></label>;
  return <div><div className="acc-picks">{first.map(card)}</div>
    {rest.length > 0 && <details><summary>More roles ({rest.length})</summary><div className="acc-picks">{rest.map(card)}</div></details>}</div>;
}

function AccountPicker({ accounts, groups, scope, setScope, ids, setIds }: { accounts: Row[]; groups: Row[]; scope: string; setScope: (s: string) => void; ids: string[]; setIds: (v: string[]) => void }) {
  return <fieldset className="acc-fieldset"><legend>Accounts</legend>
    <div className="acc-radio">{[['TENANT', 'All accounts'], ['ACCOUNT', 'Chosen accounts'], ...(groups.length ? [['GROUP', 'Account groups (desks, books)']] : [])].map(([v, l]) =>
      <label key={v}><input type="radio" name="scope" checked={scope === v} onChange={() => { setScope(v); setIds([]); }} /> {l}</label>)}</div>
    {scope === 'ACCOUNT' && (accounts.length ? <div className="acc-checks">{accounts.map(a => <label key={a.id}><input type="checkbox" checked={ids.includes(a.id)}
      onChange={e => setIds(e.target.checked ? [...ids, a.id] : ids.filter(x => x !== a.id))} /> {a.code} <small>{a.name}{a.environment ? ` · ${String(a.environment).toLowerCase()}` : ''}</small></label>)}</div>
      : <p className="cfg-note">No accounts yet: connect a broker first (Setup).</p>)}
    {scope === 'GROUP' && <div className="acc-checks">{groups.map(g => <label key={g.id}><input type="checkbox" checked={ids.includes(g.id)}
      onChange={e => setIds(e.target.checked ? [...ids, g.id] : ids.filter(x => x !== g.id))} /> {g.name}</label>)}</div>}
  </fieldset>;
}

function AddPerson({ onClose, done }: { onClose: () => void; done: () => void }) {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [settings] = useData<Row>(`${A}/settings`, 0);
  const [accs] = useData<Row>('config/accounts', 0);
  const [f, setF] = useState({ display_name: '', username: '', email: '', how: 'PASSWORD', password: '', max_order_value: '', max_daily_loss: '', live_allowed: true });
  const [picked, setPicked] = useState<string[]>([]), [scope, setScope] = useState('TENANT'), [ids, setIds] = useState<string[]>([]);
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false), [result, setResult] = useState<Row | null>(null);
  const byCode: Record<string, Row> = Object.fromEntries((roles?.items ?? []).map((r: Row) => [r.code, r]));
  const direct = settings?.effective?.grant_approval === 'DIRECT';
  const accounts: Row[] = accs?.items ?? [];
  const scopeText = scope === 'TENANT' ? 'all accounts' : `${ids.length} ${scope === 'ACCOUNT' ? 'account' : 'group'}${ids.length === 1 ? '' : 's'}`;
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setBusy(true);
    try {
      if (f.how === 'INVITE') {
        const r = await api(`${A}/invites`, 'POST', { purpose: 'JOIN', role_code: picked[0] ?? null, days: 7, note: `for ${f.display_name || f.username}` });
        setResult({ code: r.code, invited: true }); done(); return;
      }
      const tenantScope = scope === 'TENANT';
      const added = await api(`${A}/members`, 'POST', { username: f.username, display_name: f.display_name || null, email: f.email || null, password: f.password || null,
        role_code: tenantScope ? picked[0] ?? null : null });
      const mid = added.membership.id;
      for (const code of tenantScope ? picked.slice(1) : picked)
        await api(`${A}/grants`, 'POST', { membership_id: mid, role_code: code, scope_kind: scope, scope_ids: ids, reason: 'added with the person' });
      if (f.max_order_value || f.max_daily_loss || !f.live_allowed)
        await api(`${A}/people/${mid}/limits`, 'PUT', { max_order_value: f.max_order_value || null, max_daily_loss: f.max_daily_loss || null, live_allowed: f.live_allowed,
          markets: [], reason: 'limits set when added' });
      setResult({ username: added.user.username, created: !!f.password }); done();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  if (result) return <Dialog title="Person added" onClose={onClose}><div className="acc-form">
    {result.invited ? <div className="acc-effect">Send this one-time invitation code. They sign up on the sign-in page with it and join with the chosen role:
      <code className="acc-secret">{result.code}</code><small>It is shown once and expires in 7 days.</small></div>
      : <div className="acc-effect"><b>{result.username}</b> was added.{result.created ? ' Give them their login and temporary password; they must change it at first sign-in.' : ' They already had a login and now belong to this organisation.'}</div>}
    <div className="acc-actions"><button className="primary" onClick={onClose}>Done</button></div></div></Dialog>;
  return <Dialog title="Add person" onClose={onClose} wide>
    <form className="acc-form" onSubmit={submit}>
      <div className="acc-grid two">
        <label>Full name<input value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} autoFocus /></label>
        <label>Email (optional)<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      </div>
      <fieldset className="acc-fieldset"><legend>Sign-in</legend>
        <div className="acc-radio"><label><input type="radio" name="how" checked={f.how === 'PASSWORD'} onChange={() => setF({ ...f, how: 'PASSWORD' })} /> Create a login with a temporary password</label>
          <label><input type="radio" name="how" checked={f.how === 'INVITE'} onChange={() => setF({ ...f, how: 'INVITE' })} /> Send an invitation code (they choose their own login)</label></div>
        {f.how === 'PASSWORD' && <div className="acc-grid two">
          <label>Login<input required pattern="[A-Za-z0-9._@\-]{3,80}" value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></label>
          <label>Temporary password (empty if they already have a login)<input type="password" autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></label></div>}
      </fieldset>
      <fieldset className="acc-fieldset"><legend>Roles {f.how === 'INVITE' ? '(one, given on joining)' : '(one or more)'}</legend>
        <RolePicker roles={roles?.items ?? []} offered={roles?.offered ?? []} value={picked} set={setPicked} single={f.how === 'INVITE'} /></fieldset>
      {f.how === 'PASSWORD' && <>
        <AccountPicker accounts={accounts} groups={[]} scope={scope} setScope={setScope} ids={ids} setIds={setIds} />
        <details><summary>Trading limits (optional)</summary><div className="acc-grid three">
          <label>Largest order value<input inputMode="decimal" value={f.max_order_value} onChange={e => setF({ ...f, max_order_value: e.target.value })} placeholder="no person limit" /></label>
          <label>Daily loss stop<input inputMode="decimal" value={f.max_daily_loss} onChange={e => setF({ ...f, max_daily_loss: e.target.value })} placeholder="no person limit" /></label>
          <label className="acc-check"><input type="checkbox" checked={f.live_allowed} onChange={e => setF({ ...f, live_allowed: e.target.checked })} /> May trade live accounts</label></div></details></>}
      <div className="acc-effect">{f.how === 'INVITE' ? 'An invitation code is created' : <><b>{f.display_name || f.username || 'This person'}</b> will be added</>}
        {picked.length ? <> as <b>{picked.map(c => byCode[c]?.name ?? c).join(', ')}</b></> : ' with no role yet'}{f.how === 'PASSWORD' && picked.length ? <> on {scopeText}</> : ''}.
        {picked.length > 0 && f.how === 'PASSWORD' && (direct ? ' Roles are active at once (your organisation approves directly).' : ' Roles wait for a second administrator to approve.')}</div>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button>
        <button className="primary" disabled={busy || (scope !== 'TENANT' && !ids.length)}>{f.how === 'INVITE' ? 'Create invitation' : 'Add person'}</button></div>
    </form></Dialog>;
}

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

function LimitsForm({ p, reload, can }: { p: Row; reload: () => void; can: boolean }) {
  const [f, setF] = useState({ max_order_value: p.limits.max_order_value ?? '', max_daily_loss: p.limits.max_daily_loss ?? '', live_allowed: p.limits.live_allowed !== false,
    markets: (p.limits.markets ?? []) as string[], title: p.title ?? '' });
  const [confirm, ask] = useConfirm(reload);
  const words = [f.max_order_value ? `orders up to ${f.max_order_value} each` : 'no person order-value limit', f.max_daily_loss ? `stop after a ${f.max_daily_loss} loss in a day` : 'no person daily-loss stop',
    f.live_allowed ? 'live accounts allowed' : 'demo and paper accounts only', f.markets.length ? `only ${f.markets.length} market(s)` : 'every market'];
  return <form className="acc-form" onSubmit={e => { e.preventDefault(); ask({ title: 'Save trading limits', confirm: 'Save limits',
    effect: <><b>{p.display_name || p.username}</b>: {words.join('; ')}. Enforced before any order is sent. Loosening a limit on a live account may need a second risk approver.</>,
    run: reason => api(`${A}/people/${p.membership_id}/limits`, 'PUT', { ...f, max_order_value: f.max_order_value || null, max_daily_loss: f.max_daily_loss || null, reason }) }); }}>
    <div className="acc-grid three">
      <label>Largest order value (account currency)<input inputMode="decimal" disabled={!can} value={f.max_order_value} onChange={e => setF({ ...f, max_order_value: e.target.value })} placeholder="firm limits only" /></label>
      <label>Daily loss stop (account currency)<input inputMode="decimal" disabled={!can} value={f.max_daily_loss} onChange={e => setF({ ...f, max_daily_loss: e.target.value })} placeholder="firm limits only" /></label>
      <label>Job title (shown on Team)<input disabled={!can} value={f.title} onChange={e => setF({ ...f, title: e.target.value })} placeholder="FX dealer" /></label></div>
    <label className="acc-check"><input type="checkbox" disabled={!can} checked={f.live_allowed} onChange={e => setF({ ...f, live_allowed: e.target.checked })} /> May trade live (real-money) accounts</label>
    <fieldset className="acc-fieldset"><legend>Markets (none ticked = every market)</legend>
      <div className="acc-checks">{(p.markets ?? []).map((m: Row) => <label key={m.code}><input type="checkbox" disabled={!can} checked={f.markets.includes(m.code)}
        onChange={e => setF({ ...f, markets: e.target.checked ? [...f.markets, m.code] : f.markets.filter(x => x !== m.code) })} /> {m.name}</label>)}</div></fieldset>
    <p className="cfg-note">Firm, account and strategy limits still apply on top. More limit kinds (positions, lots, losing streak…): Risk › Limits, scope “User”.</p>
    {can && <div className="acc-actions"><button className="primary">Save limits</button></div>}
    {confirm}
  </form>;
}

function PersonPage({ id, back, me }: { id: string; back: () => void; me: Row }) {
  const [p, error, reload] = useData<Row>(`${A}/people/${id}`, 30_000);
  const [tab, setTab] = useState('roles');
  const [adding, setAdding] = useState(false);
  const [confirm, ask] = useConfirm(reload);
  const has = (x: string) => (me.permissions ?? []).includes(x);
  const manage = has('org.members.manage');
  if (!p) return <div className="acc-page"><button className="linkish" onClick={back}>← Team</button><Msg error={error} />{!error && <p className="cfg-note">Loading…</p>}</div>;
  const name = p.display_name || p.username;
  return <div className="acc-page">
    <button className="linkish" onClick={back}>← Team</button>
    <header className="acc-person-head"><div><h2>{name}</h2><p>{p.username}{p.title ? ` · ${p.title}` : ''} {status(p.status)} {p.two_factor ? pill('two-factor', 'ok') : pill('no two-factor', 'warn')}</p></div>
      <span className="acc-bar-actions">
        {manage && p.status === 'ACTIVE' && <button className="primary" onClick={() => setAdding(true)}>Add role</button>}
        {manage && p.sign_in_managed_here && <ResetPassword p={p} done={reload} />}
        {(manage || has('security.sessions.manage')) && <button onClick={() => ask({ title: `Sign ${name} out everywhere`, confirm: 'Sign out', effect: <>Every active session of <b>{name}</b> ends now ({p.sessions?.active ?? 0} active).</>,
          run: reason => api(`${A}/people/${p.membership_id}/end-sessions`, 'POST', { reason }) })}>Sign out everywhere</button>}
        {manage && p.status === 'ACTIVE' && <button onClick={() => ask({ title: `Suspend ${name}`, confirm: 'Suspend', danger: true, effect: <><b>{name}</b> cannot sign in to this organisation until reinstated. Roles are kept.</>,
          run: reason => api(`${A}/members/${p.membership_id}/status`, 'POST', { status: 'SUSPENDED', reason }) })}>Suspend</button>}
        {manage && p.status === 'SUSPENDED' && <button onClick={() => ask({ title: `Reinstate ${name}`, confirm: 'Reinstate', effect: <><b>{name}</b> can sign in again with the same roles.</>,
          run: reason => api(`${A}/members/${p.membership_id}/status`, 'POST', { status: 'ACTIVE', reason }) })}>Reinstate</button>}
        {manage && p.status !== 'ENDED' && <button className="danger" onClick={() => ask({ title: `Remove ${name}`, confirm: 'Remove', danger: true, typeName: p.username,
          effect: <>Every role of <b>{name}</b> ends today and their sessions close. History is kept. If they run desks or have working orders, reassign those first.</>,
          run: reason => api(`${A}/members/${p.membership_id}/status`, 'POST', { status: 'ENDED', reason }) })}>Remove</button>}
      </span></header>
    <Tabs tabs={[['roles', 'Roles & accounts'], ['limits', 'Trading limits'], ['security', 'Security'], ['activity', 'Activity']]} value={tab} set={setTab} />
    {tab === 'roles' && <div className="acc-grid">
      {!(p.grants ?? []).length && <Empty text={`${name} has no role yet.`}>{manage && <button className="primary" onClick={() => setAdding(true)}>Add role</button>}</Empty>}
      {(p.grants ?? []).map((g: Row) => <section key={g.id} className="acc-card acc-grant"><header><b>{g.role_name}</b>{status(g.status)}</header>
        <p>{g.summary}</p><dl><dt>Accounts</dt><dd>{g.scope_text}</dd>
          <dt>{g.status === 'PROPOSED' ? 'Proposed by' : 'Approved by'}</dt><dd>{g.status === 'PROPOSED' ? g.proposed_by : g.approved_by ?? '–'}</dd>
          {g.ends_at && <><dt>Until</dt><dd>{when(g.ends_at)}</dd></>}{g.sod_note && <><dt>Note</dt><dd>{g.sod_note}</dd></>}</dl>
        <div className="acc-actions">
          {g.status === 'PROPOSED' && has('org.grants.approve') && g.proposed_by !== me.username && <>
            <button className="primary" onClick={() => ask({ title: `Approve ${g.role_name} for ${name}`, confirm: 'Approve', reason: false, effect: <>{name} gets <b>{g.role_name}</b> on {g.scope_text}.</>,
              run: () => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: true }) })}>Approve</button>
            <button onClick={() => ask({ title: `Refuse ${g.role_name}`, confirm: 'Refuse', effect: <>The proposal is refused; {name} does not get the role.</>,
              run: reason => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: false, note: reason }) })}>Refuse</button></>}
          {g.status === 'ACTIVE' && manage && <button onClick={() => ask({ title: `End ${g.role_name}`, confirm: 'End role', danger: true, effect: <>{name} loses <b>{g.role_name}</b> now.</>,
            run: reason => api(`${A}/grants/${g.id}/end`, 'POST', { reason }) })}>End role</button>}</div></section>)}</div>}
    {tab === 'limits' && <LimitsForm key={JSON.stringify(p.limits) + p.title} p={p} reload={reload} can={manage || has('risk.limit.edit')} />}
    {tab === 'security' && <section className="acc-card"><dl className="acc-dl">
      <dt>Two-factor sign-in</dt><dd>{p.two_factor ? 'On' : 'Off — they set it up from their account menu'}</dd>
      <dt>Password</dt><dd>{p.must_change_password ? 'Temporary: must be changed at next sign-in' : 'Set by them'}</dd>
      <dt>Last sign-in</dt><dd>{p.last_sign_in ? when(p.last_sign_in) : 'Never'}</dd>
      <dt>Active sessions</dt><dd>{p.sessions?.active ?? 0}{p.sessions?.last_seen ? ` · last seen ${when(p.sessions.last_seen)}` : ''}</dd>
      <dt>Sign-in managed</dt><dd>{p.sign_in_managed_here ? 'Here (you can reset it)' : 'By their home organisation or the platform'}</dd></dl></section>}
    {tab === 'activity' && <ActivityTable rows={p.activity ?? []} empty={`No recorded actions by ${name} yet.`} />}
    {adding && <AddRole person={p} onClose={() => setAdding(false)} done={reload} />}
    {confirm}
  </div>;
}

function ResetPassword({ p, done }: { p: Row; done: () => void }) {
  const [open, setOpen] = useState(false), [pw, setPw] = useState(''), [reason, setReason] = useState('');
  const [err, msg, act] = useAct(done);
  return <><button onClick={() => setOpen(true)}>Reset password</button>
    {open && <Dialog title={`Reset password for ${p.display_name || p.username}`} onClose={() => setOpen(false)}>
      <form className="acc-form" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/people/${p.membership_id}/reset-password`, 'POST', { temporary_password: pw, reason }), 'Password reset: give them the temporary password.'); }}>
        <div className="acc-effect">Their sessions end, the lock (if any) clears, and they must choose a new password at the next sign-in.</div>
        <label>Temporary password<input type="password" autoComplete="new-password" required minLength={6} value={pw} onChange={e => setPw(e.target.value)} /></label>
        <label>Reason<input required minLength={3} value={reason} onChange={e => setReason(e.target.value)} /></label>
        <Msg error={err} notice={msg} />
        <div className="acc-actions"><button type="button" onClick={() => setOpen(false)}>Close</button><button className="primary" disabled={!!msg}>Reset password</button></div>
      </form></Dialog>}</>;
}

function Team({ me }: { me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/members`, 30_000);
  const [ov, , reloadOv] = useData<Row>(`${A}/overview`, 30_000);
  const names = useRoleNames();
  const [q, setQ] = useState(''), [show, setShow] = useState('current');
  const [adding, setAdding] = useState(false), [open, setOpen] = useState<string | null>(null);
  const manage = (me.permissions ?? []).includes('org.members.manage');
  const rows = (d?.items ?? []).filter((m: Row) => (show === 'all' || (show === 'current' ? m.status !== 'ENDED' : m.status === show))
    && (!q || `${m.username} ${m.display_name} ${m.email ?? ''} ${m.title ?? ''}`.toLowerCase().includes(q.toLowerCase())));
  if (open) return <PersonPage id={open} back={() => { setOpen(null); reload(); reloadOv(); }} me={me} />;
  return <div className="acc-page">
    <Bar purpose="People in this organisation, their roles, the accounts they can use and their limits.">
      {manage && <button className="primary" onClick={() => setAdding(true)}>Add person</button>}</Bar>
    <Stats items={[['People', ov?.active], ['Waiting approval', ov?.pending_approvals, ov?.pending_approvals ? 'warn' : ''], ['Reviews due', ov?.reviews_due, ov?.reviews_due ? 'warn' : ''],
      ['Without two-factor', ov?.without_two_factor, ov?.without_two_factor ? 'warn' : ''], ['Suspended', ov?.suspended]]} />
    <div className="acc-filters"><input type="search" aria-label="Find a person" placeholder="Find a person" value={q} onChange={e => setQ(e.target.value)} />
      <select aria-label="Show" value={show} onChange={e => setShow(e.target.value)}><option value="current">Current</option><option value="ACTIVE">Active</option>
        <option value="SUSPENDED">Suspended</option><option value="ENDED">Removed</option><option value="all">Everyone</option></select></div>
    <Msg error={error} />
    {d && !rows.length ? <Empty text={q ? 'Nobody matches.' : 'No people yet.'}>{manage && !q && <button className="primary" onClick={() => setAdding(true)}>Add person</button>}</Empty>
      : <table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Roles</th><th>Accounts</th><th>Limits</th><th>Status</th><th>Last sign-in</th></tr></thead>
        <tbody>{rows.map((m: Row) => { const grants: Row[] = m.grants ?? []; const r = m.restrictions ?? {};
          return <tr key={m.id} className="acc-row" tabIndex={0} onClick={() => setOpen(m.id)} onKeyDown={e => { if (e.key === 'Enter') setOpen(m.id); }}>
            <td><b>{m.display_name || m.username}</b><br /><small>{m.username}{m.title ? ` · ${m.title}` : ''}{m.mfa ? ' · two-factor' : ''}</small></td>
            <td>{grants.length ? grants.map(g => <span key={g.id} className={`acc-chip${g.status === 'PROPOSED' ? ' warn' : ''}`} title={g.status === 'PROPOSED' ? 'Waiting approval' : ''}>
              {names[g.role_code]?.name ?? nice(g.role_code)}{g.status === 'PROPOSED' ? ' · waiting' : ''}</span>) : <small className="cfg-note">No role</small>}</td>
            <td>{grants.some(g => g.scope_kind === 'TENANT' && g.status === 'ACTIVE') ? 'All' : `${new Set(grants.flatMap(g => g.scope_ids ?? [])).size} chosen`}</td>
            <td><small>{r.live_allowed === false ? 'No live · ' : ''}{(r.markets ?? []).length ? `${r.markets.length} market(s)` : 'Firm limits'}</small></td>
            <td>{status(m.status)}</td><td><small>{m.last_login_at ? when(m.last_login_at) : 'Never'}</small></td></tr>; })}</tbody></table>}
    {adding && <AddPerson onClose={() => setAdding(false)} done={() => { reload(); reloadOv(); }} />}
  </div>;
}

/* ---------- Roles ---------- */

function RoleEditor({ start, onClose, done }: { start: Row; onClose: () => void; done: () => void }) {
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [r, setR] = useState<Row>(start);
  const [err, , act] = useAct();
  const groups = useMemo(() => { const g: Record<string, Row[]> = {}; for (const p of (cat?.permissions ?? []).filter((p: Row) => p.group !== 'platform')) (g[p.group] ??= []).push(p); return g; }, [cat]);
  const code = r.code || String(r.name || '').toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 40);
  return <Dialog title={start.version ? `Edit ${start.name}` : 'Create custom role'} onClose={onClose} wide>
    <form className="acc-form" onSubmit={async e => { e.preventDefault();
      if (await act(() => api(`${A}/roles/${code}`, 'PUT', { name: r.name, description: r.description ?? '', permissions: r.permissions, version: r.version ?? null }), 'Saved.')) { done(); onClose(); } }}>
      <div className="acc-grid two"><label>Name<input required value={r.name} onChange={e => setR({ ...r, name: e.target.value })} autoFocus /></label>
        <label>What it is for (one line)<input value={r.description ?? ''} onChange={e => setR({ ...r, description: e.target.value })} /></label></div>
      {!start.version && <label>Start from<select defaultValue="" onChange={e => { const t = (cat?.templates ?? []).find((x: Row) => x.code === e.target.value); if (t) setR({ ...r, permissions: [...t.permissions] }); }}>
        <option value="">an empty role</option>{(cat?.templates ?? []).filter((t: Row) => t.kind !== 'LEGACY').map((t: Row) => <option key={t.code} value={t.code}>{t.name}</option>)}</select></label>}
      <div className="acc-perms">{Object.entries(groups).map(([grp, ps]) => <fieldset key={grp} className="acc-fieldset"><legend>{cat?.groups?.[grp] ?? grp}</legend>
        {ps.map(p => <label key={p.code} className="acc-check"><input type="checkbox" checked={(r.permissions ?? []).includes(p.code)}
          onChange={e => setR({ ...r, permissions: e.target.checked ? [...(r.permissions ?? []), p.code] : (r.permissions ?? []).filter((x: string) => x !== p.code) })} /> {p.label}</label>)}</fieldset>)}</div>
      <div className="acc-effect">{(r.permissions ?? []).length} permission(s). Code {code || '…'} (used in the audit trail).</div>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={onClose}>Cancel</button><button className="primary" disabled={!code}>Save role</button></div>
    </form></Dialog>;
}

function Roles({ me }: { me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/roles`, 0);
  const [edit, setEdit] = useState<Row | null>(null);
  const [showClassic, setShowClassic] = useState(false);
  const [confirm, ask] = useConfirm(reload);
  const can = (me.permissions ?? []).includes('org.roles.manage');
  const offered: string[] = d?.offered ?? [];
  const items: Row[] = (d?.items ?? []).filter((r: Row) => showClassic || r.kind !== 'LEGACY');
  const card = (r: Row) => <section key={(r.template ? 't' : 'c') + r.code} className="acc-card acc-rolecard">
    <header><b>{r.name}</b>{pill(r.template ? (r.kind === 'LEGACY' ? 'Classic' : r.kind === 'INDIVIDUAL' ? 'Individual' : r.kind === 'BOTH' ? 'Any' : 'Firm') : 'Custom', r.template ? '' : 'ok')}</header>
    <p>{r.summary || r.description}</p>
    {(r.can ?? []).length > 0 && <ul className="acc-can">{r.can.map((x: string) => <li key={x}>{x}</li>)}</ul>}
    {(r.cannot ?? []).length > 0 && <ul className="acc-cannot">{r.cannot.map((x: string) => <li key={x}>{x}</li>)}</ul>}
    {!r.template && !(r.can ?? []).length && <p className="cfg-note">{r.permissions.length} permission(s)</p>}
    <footer><small>{r.holders ? `${r.holders} ${r.holders === 1 ? 'person' : 'people'}` : 'Nobody yet'}</small>
      {can && <span>{r.template ? <button onClick={() => setEdit({ code: '', name: `${r.name} (custom)`, description: r.summary ?? r.description, permissions: [...r.permissions] })}>Copy</button>
        : <><button onClick={() => setEdit({ ...r })}>Edit</button><button onClick={() => ask({ title: `Delete ${r.name}`, confirm: 'Delete', danger: true, reason: false,
          effect: <>The custom role is deleted. People holding it must be given another role first.</>, run: () => api(`${A}/roles/${r.code}`, 'DELETE') })}>Delete</button></>}</span>}</footer></section>;
  return <div className="acc-page">
    <Bar purpose="Roles say what a person can and cannot do. Give one or several to a person on their Team page.">
      {can && <button className="primary" onClick={() => setEdit({ code: '', name: '', description: '', permissions: [] })}>Create custom role</button>}</Bar>
    <Msg error={error} />
    <h4 className="acc-h">Suggested for your organisation</h4>
    <div className="acc-grid cards">{items.filter(r => r.template && (!offered.length || offered.includes(r.code))).map(card)}</div>
    {items.some(r => !r.template) && <><h4 className="acc-h">Your custom roles</h4><div className="acc-grid cards">{items.filter(r => !r.template).map(card)}</div></>}
    <details><summary>All other roles</summary><div className="acc-grid cards">{items.filter(r => r.template && offered.length && !offered.includes(r.code)).map(card)}</div>
      <label className="acc-check"><input type="checkbox" checked={showClassic} onChange={e => setShowClassic(e.target.checked)} /> Show the four classic roles (from before organisations)</label></details>
    {edit && <RoleEditor start={edit} onClose={() => setEdit(null)} done={reload} />}
    {confirm}
  </div>;
}

/* ---------- Approvals, reviews, activity ---------- */

function Approvals({ me }: { me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/approvals`, 20_000);
  const [confirm, ask] = useConfirm(reload);
  const has = (x: string) => (me.permissions ?? []).includes(x);
  return <div className="acc-page">
    <Bar purpose="Everything waiting for a decision: role requests, platform access requests and self-approvals to review." />
    <Msg error={error} />
    {d && !d.count && <Empty text="Nothing is waiting for a decision." />}
    {(d?.grants ?? []).length > 0 && <><h4 className="acc-h">Role requests</h4><table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Role</th><th>Accounts</th><th>Asked by</th><th>Note</th><th></th></tr></thead>
      <tbody>{(d?.grants ?? []).map((g: Row) => <tr key={g.id}><td><b>{g.display_name || g.username}</b><br /><small>{g.username}</small></td><td>{g.role_name}</td>
        <td>{g.scope_kind === 'TENANT' ? 'All' : `${(g.scope_ids ?? []).length} chosen`}</td><td>{g.proposed_by}<br /><small>{when(g.created_at)}</small></td><td><small>{g.sod_note || g.reason}</small></td>
        <td className="acc-actions">{has('org.grants.approve') && g.proposed_by !== me.username ? <>
          <button className="primary" onClick={() => ask({ title: `Approve ${g.role_name} for ${g.username}`, confirm: 'Approve', reason: false, effect: <>{g.username} gets <b>{g.role_name}</b>.{g.sod_note ? ` Note: ${g.sod_note}.` : ''}</>,
            run: () => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: true }) })}>Approve</button>
          <button onClick={() => ask({ title: `Refuse ${g.role_name}`, confirm: 'Refuse', effect: <>{g.username} does not get the role.</>, run: reason => api(`${A}/grants/${g.id}/decision`, 'POST', { approve: false, note: reason }) })}>Refuse</button></>
          : <small className="cfg-note">{g.proposed_by === me.username ? 'Your proposal: another person approves' : 'Needs an approver'}</small>}</td></tr>)}</tbody></table></>}
    {(d?.consents ?? []).length > 0 && <><h4 className="acc-h">Platform access requests</h4><table className="cfg-table acc-table"><tbody>{(d?.consents ?? []).map((c: Row) => <tr key={c.id}>
      <td><b>{c.requested_by}</b> (developer team) asks to enter for {c.minutes} minutes</td><td>{c.reason}</td>
      <td className="acc-actions">{has('org.consents.decide') && <><button className="primary" onClick={() => ask({ title: 'Allow platform access', confirm: 'Allow', reason: false, effect: <>{c.requested_by} may enter for {c.minutes} minutes; every entry is logged.</>,
        run: () => api(`${A}/consents/${c.id}/decision`, 'POST', { approve: true }) })}>Allow</button>
        <button onClick={() => ask({ title: 'Refuse platform access', confirm: 'Refuse', reason: false, effect: <>The request is refused.</>, run: () => api(`${A}/consents/${c.id}/decision`, 'POST', { approve: false }) })}>Refuse</button></>}</td></tr>)}</tbody></table></>}
    {(d?.self_approvals ?? []).length > 0 && <><h4 className="acc-h">Self-approvals to review</h4><table className="cfg-table acc-table"><tbody>{(d?.self_approvals ?? []).map((s: Row) => <tr key={s.id}>
      <td>{when(s.at)}</td><td><b>{s.actor}</b> approved their own step</td><td>{nice(s.mode)}</td><td>{s.subject}</td>
      <td>{(has('org.reviews.decide') || has('risk.approve')) && <button onClick={() => ask({ title: 'Mark reviewed', confirm: 'Mark reviewed', reason: false, effect: <>You confirm you checked: {s.subject}.</>,
        run: () => api(`${A}/self-approvals/${s.id}/review`, 'POST') })}>Mark reviewed</button>}</td></tr>)}</tbody></table></>}
    {confirm}
  </div>;
}

function Reviews({ me }: { me: Row }) {
  const [d, error, reload] = useData<Row>(`${A}/reviews`, 60_000);
  const names = useRoleNames();
  const [confirm, ask] = useConfirm(reload);
  const can = (me.permissions ?? []).includes('org.reviews.decide');
  const items: Row[] = d?.items ?? [];
  const byPerson: Record<string, Row[]> = {};
  for (const g of items) (byPerson[g.username] ??= []).push(g);
  return <div className="acc-page">
    <Bar purpose="Every role is confirmed again after the review period. Left unconfirmed for twice the period, it is suspended — never kept silently." />
    <Msg error={error} />
    {d && !items.length && <Empty text="No access reviews are due." />}
    {Object.entries(byPerson).map(([u, gs]) => <section key={u} className="acc-card"><header className="acc-row-head"><b>{u}</b>
      {can && gs.length > 1 && <button onClick={() => ask({ title: `Keep all roles of ${u}`, confirm: 'Keep all', reason: false, effect: <>{gs.length} roles confirmed for another period.</>,
        run: async () => { for (const g of gs) await api(`${A}/reviews/${g.id}`, 'POST', { keep: true }); } })}>Keep all</button>}</header>
      <ul className="acc-list">{gs.map(g => <li key={g.id}><span>{names[g.role_code]?.name ?? nice(g.role_code)} <small>since {when(g.approved_at ?? g.created_at)}</small></span>
        {can && <span><button className="primary" onClick={() => ask({ title: 'Keep role', confirm: 'Keep', reason: false, effect: <>{u} keeps {names[g.role_code]?.name ?? g.role_code}.</>,
          run: () => api(`${A}/reviews/${g.id}`, 'POST', { keep: true }) })}>Keep</button>
          <button onClick={() => ask({ title: 'Remove role', confirm: 'Remove', danger: true, effect: <>{u} loses {names[g.role_code]?.name ?? g.role_code}.</>,
            run: reason => api(`${A}/reviews/${g.id}`, 'POST', { keep: false, note: reason }) })}>Remove</button></span>}</li>)}</ul></section>)}
    {confirm}
  </div>;
}

const ACTION_WORD: Record<string, string> = { ADD_MEMBER: 'Added a person', PROPOSE: 'Proposed a role', APPROVE: 'Approved a role', REJECT: 'Refused a role', END: 'Ended a role',
  SET_RESTRICTIONS: 'Changed trading limits', RESET_PASSWORD: 'Reset a password', END_SESSIONS: 'Signed someone out', INVITE: 'Created an invitation', CREATE: 'Created',
  UPDATE: 'Changed', PLATFORM_ENTER: 'Developer team entered', PLATFORM_LEAVE: 'Developer team left', SIGN_UP: 'Signed up', TIER_MOVE: 'Moved isolation tier' };

function ActivityTable({ rows, empty }: { rows: Row[]; empty: string }) {
  if (!rows.length) return <Empty text={empty} />;
  return <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Who</th><th>What</th><th>Details</th></tr></thead>
    <tbody>{rows.map((r: Row, i: number) => <tr key={i}><td><small>{when(r.at)}</small></td><td>{r.actor ?? ''}</td>
      <td>{ACTION_WORD[r.action] ?? nice(r.action)} <small className="cfg-note">{r.entity}</small></td><td><small>{r.reason}</small></td></tr>)}</tbody></table>;
}

function Activity() {
  const [d, error] = useData<Row>(`${A}/activity`, 60_000);
  const [q, setQ] = useState('');
  const rows: Row[] = (d?.items ?? []).filter((r: Row) => !q || JSON.stringify(r).toLowerCase().includes(q.toLowerCase()));
  const csv = () => { const lines = [['when', 'who', 'action', 'entity', 'reason'], ...rows.map(r => [r.at, r.actor, r.action, r.entity, r.reason])]
    .map(l => l.map((x: unknown) => `"${String(x ?? '').replace(/"/g, '""')}"`).join(',')).join('\n');
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([lines], { type: 'text/csv' })); a.download = 'access-activity.csv'; a.click(); };
  return <div className="acc-page">
    <Bar purpose="Who changed access in this organisation, and every entry by the developer team."><button onClick={csv} disabled={!rows.length}>Export CSV</button></Bar>
    <div className="acc-filters"><input type="search" aria-label="Filter activity" placeholder="Filter by person or action" value={q} onChange={e => setQ(e.target.value)} /></div>
    <Msg error={error} /><ActivityTable rows={rows} empty="No access changes recorded yet." /></div>;
}

/* ---------- Family and delegates ---------- */

function Family({ me }: { me: Row }) {
  const [d, , reload] = useData<Row>(`${A}/members`, 30_000);
  const [accs] = useData<Row>('config/accounts', 0);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ username: '', access: 'VIEW', ends: '', reason: '' });
  const [ids, setIds] = useState<string[]>([]);
  const [err, msg, act] = useAct(reload);
  const [confirm, ask] = useConfirm(reload);
  const links = (d?.items ?? []).flatMap((m: Row) => (m.grants ?? []).filter((g: Row) => g.origin === 'DELEGATION' && g.status === 'ACTIVE').map((g: Row) => ({ ...g, username: m.username })));
  const accounts: Row[] = accs?.items ?? [];
  const code = (id: string) => accounts.find(a => a.id === id)?.code ?? 'account';
  return <div className="acc-page">
    <Bar purpose="Give a family member, a delegate or an advisor access to named accounts only — view, or view and trade.">
      {(me.permissions ?? []).includes('org.delegations.manage') && <button className="primary" onClick={() => setOpen(true)}>Link a person</button>}</Bar>
    {!links.length ? <Empty text="Nobody else has access to your accounts." /> : <table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Access</th><th>Accounts</th><th>Until</th><th></th></tr></thead>
      <tbody>{links.map((g: Row) => <tr key={g.id}><td><b>{g.username}</b></td><td>{g.role_code === 'DELEGATE_TRADER' ? 'View and trade' : 'View only'}</td>
        <td>{(g.scope_ids ?? []).map(code).join(', ')}</td><td>{g.ends_at ? when(g.ends_at) : 'No end date'}</td>
        <td><button onClick={() => ask({ title: `Remove access for ${g.username}`, confirm: 'Remove access', danger: true, effect: <>{g.username} can no longer see or trade these accounts.</>,
          run: reason => api(`${A}/grants/${g.id}/end`, 'POST', { reason }) })}>Remove</button></td></tr>)}</tbody></table>}
    {open && <Dialog title="Link a person to your accounts" onClose={() => setOpen(false)} wide>
      <form className="acc-form" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/delegations`, 'POST', { username: f.username, account_ids: ids, access: f.access, ends_at: iso(f.ends), reason: f.reason }), 'Access given.').then(ok => { if (ok) setOpen(false); }); }}>
        <label>Their login (they sign up first, or you invite them)<input required value={f.username} onChange={e => setF({ ...f, username: e.target.value })} autoFocus /></label>
        <fieldset className="acc-fieldset"><legend>Accounts</legend><div className="acc-checks">{accounts.map(a => <label key={a.id}><input type="checkbox" checked={ids.includes(a.id)}
          onChange={e => setIds(e.target.checked ? [...ids, a.id] : ids.filter(x => x !== a.id))} /> {a.code} <small>{a.base_currency}</small></label>)}</div></fieldset>
        <div className="acc-radio"><label><input type="radio" checked={f.access === 'VIEW'} onChange={() => setF({ ...f, access: 'VIEW' })} /> View only (balances, positions, P&amp;L)</label>
          <label><input type="radio" checked={f.access === 'TRADE'} onChange={() => setF({ ...f, access: 'TRADE' })} /> View and trade within limits</label></div>
        <div className="acc-grid two"><label>Until (optional)<input type="datetime-local" value={f.ends} onChange={e => setF({ ...f, ends: e.target.value })} /></label>
          <label>Reason<input value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></label></div>
        <div className="acc-effect"><b>{f.username || 'They'}</b> will {f.access === 'TRADE' ? 'see and trade' : 'see'} {ids.length} account(s){f.ends ? ' until the date set' : ''}. Your act is the account holder's consent; you can remove it any time.
          Trading by a firm for an individual needs the firm's registration where the jurisdiction requires one.</div>
        <Msg error={err} notice={msg} />
        <div className="acc-actions"><button type="button" onClick={() => setOpen(false)}>Cancel</button><button className="primary" disabled={!ids.length}>Give access</button></div>
      </form></Dialog>}
    {confirm}
  </div>;
}

/* ---------- Settings (four cards) ---------- */

function SettingsCard({ title, summary, children, advanced }: { title: string; summary: ReactNode; children?: ReactNode; advanced?: ReactNode }) {
  const [open, setOpen] = useState(false);
  return <section className="acc-card acc-setting"><header><h4>{title}</h4>{children && <button onClick={() => setOpen(!open)}>{open ? 'Close' : 'Edit'}</button>}</header>
    <div className="acc-summary">{summary}</div>{open && <div className="acc-setting-body">{children}{advanced && <details><summary>Advanced</summary>{advanced}</details>}</div>}</section>;
}

function OrgSettings({ me, platform }: { me: Row; platform: boolean }) {
  const [d, error, reload] = useData<Row>(`${A}/settings`, 0);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [sod, , reloadSod] = useData<Row>(`${A}/sod`, 0);
  const [notices] = useData<Row>(`${A}/notices`, 60_000);
  const names = useRoleNames();
  const [s, setS] = useState<Row | null>(null);
  const [confirm, ask] = useConfirm(() => { setS(null); reload(); reloadSod(); });
  const can = (me.permissions ?? []).includes('org.settings.edit');
  const eff = s ?? d?.effective;
  if (!d || !eff) return <Msg error={error} />;
  const o = d.organisation;
  const set = (k: string, v: unknown) => setS({ ...eff, [k]: v });
  const save = (what: string) => ask({ title: `Save ${what}`, confirm: 'Save', effect: <>The {what.toLowerCase()} of <b>{o.name}</b> change now.</>,
    run: reason => api(`${A}/settings`, 'PUT', { settings: eff, reason }) });
  const ceil: string[] = d.ceilings?.self_approval_modes ?? [];
  const SELF: Record<string, string> = { SECOND_PERSON: 'A second person approves', COOLING_OFF: 'Wait a cooling-off period, then go ahead', PAPER_ONLY: 'Only on paper and demo accounts', DAILY_REVIEW: 'Go ahead; someone reviews daily' };
  return <div className="acc-page">
    <Bar purpose="How this organisation signs in, approves access and lets the developer team in." />
    <SettingsCard title="Organisation" summary={<>{o.name} · {kindWord(o.kind)} · jurisdiction {o.jurisdiction} · base currency {o.base_currency}{o.registration?.type ? ` · registered ${o.registration.type} ${o.registration.number ?? ''}` : ''}</>}>
      {can && <OrgProfile o={o} cat={cat} rules={d.jurisdiction?.rules} ask={ask} />}</SettingsCard>
    <div className="acc-grid two">
      <SettingsCard title="Security" summary={<>Two-factor {eff.mfa_required ? 'required for sensitive actions' : 'optional'} · sessions last {Math.round(eff.session_minutes / 60 * 10) / 10} h ·
        {(eff.ip_allow ?? []).length ? ` sign-in from ${(eff.ip_allow ?? []).length} address(es) only` : ' sign-in from any address'}</>}
        advanced={can && <label>Allowed sign-in addresses (comma separated; empty = any)<input value={(eff.ip_allow ?? []).join(', ')} onChange={e => set('ip_allow', e.target.value.split(',').map(x => x.trim()).filter(Boolean))} /></label>}>
        {can && <><label className="acc-check"><input type="checkbox" checked={!!eff.mfa_required} onChange={e => set('mfa_required', e.target.checked)} /> Require two-factor sign-in for sensitive actions</label>
          <label>Session length (hours)<input type="number" min={0.25} step={0.25} value={eff.session_minutes / 60} onChange={e => set('session_minutes', Math.round(Number(e.target.value) * 60))} /></label>
          <div className="acc-actions"><button className="primary" onClick={() => save('Security settings')}>Save</button></div></>}</SettingsCard>
      <SettingsCard title="Approvals & duties" summary={<>Role changes {eff.grant_approval === 'DIRECT' ? 'are active at once' : 'need a second administrator'} · own live steps: {SELF[eff.self_approval.mode]?.toLowerCase()}
        {eff.self_approval.mode === 'COOLING_OFF' ? ` (${eff.self_approval.cooling_off_minutes} min)` : ''} · {(sod?.items ?? []).length} separation-of-duty rule(s)</>}
        advanced={<><label>Duty set (which roles are suggested)<select disabled={!can} value={eff.duty_set} onChange={e => set('duty_set', e.target.value)}>{(cat?.duty_sets ?? []).map((x: string) => <option key={x} value={x}>{nice(x)}</option>)}</select></label>
          <label>Access review every (days, empty = platform default)<input type="number" min={7} disabled={!can} value={eff.review_days ?? ''} onChange={e => set('review_days', e.target.value ? Number(e.target.value) : null)} /></label>
          <SodRules items={sod?.items ?? []} names={names} can={(me.permissions ?? []).includes('org.sod.manage')} reload={reloadSod} />
          {can && <div className="acc-actions"><button className="primary" onClick={() => save('Approval settings')}>Save</button></div>}</>}>
        {can && <><fieldset className="acc-fieldset"><legend>Who approves role changes</legend><div className="acc-radio">
          <label><input type="radio" checked={eff.grant_approval === 'SECOND_PERSON'} onChange={() => set('grant_approval', 'SECOND_PERSON')} /> A second administrator (recommended for firms)</label>
          <label><input type="radio" checked={eff.grant_approval === 'DIRECT'} onChange={() => set('grant_approval', 'DIRECT')} /> Active at once (individuals, very small firms)</label></div></fieldset>
          <fieldset className="acc-fieldset"><legend>When one person approves their own live step</legend><div className="acc-radio">
            {(cat?.self_approval_modes ?? []).map((m: string) => <label key={m} className={ceil.includes(m) ? '' : 'acc-disabled'}><input type="radio" disabled={!ceil.includes(m)} checked={eff.self_approval.mode === m}
              onChange={() => set('self_approval', { ...eff.self_approval, mode: m })} /> {SELF[m] ?? nice(m)}{ceil.includes(m) ? '' : ' (not allowed by the platform)'}</label>)}</div>
            {eff.self_approval.mode === 'COOLING_OFF' && <label>Cooling-off minutes<input type="number" min={1} value={eff.self_approval.cooling_off_minutes} onChange={e => set('self_approval', { ...eff.self_approval, cooling_off_minutes: Number(e.target.value) })} /></label>}</fieldset>
          <div className="acc-actions"><button className="primary" onClick={() => save('Approval settings')}>Save</button></div></>}</SettingsCard>
      <SettingsCard title="Sign-up & invitations" summary={<>People join by an invitation code or are added on Team.</>}>
        <Invites platform={platform} /></SettingsCard>
      <SettingsCard title="Developer team access" summary={<>The developer team may enter: {({ OPEN: 'openly (logged)', NOTIFY: 'and you are notified', CONSENT: 'only with your consent' } as Row)[eff.transparency ?? d.transparency]}
        {eff.transparency ? '' : ' (platform default)'} · {(notices?.access_log ?? []).length} recorded entr{(notices?.access_log ?? []).length === 1 ? 'y' : 'ies'}</>}
        advanced={<table className="cfg-table compact"><tbody>{(notices?.access_log ?? []).slice(0, 20).map((l: Row) => <tr key={l.id}><td>{when(l.at)}</td><td>{l.actor}</td><td>{nice(l.action)}{l.emergency ? ' · emergency' : ''}</td><td>{l.reason}</td></tr>)}</tbody></table>}>
        {can && <><div className="acc-radio">{[['', `Platform default (${nice(d.transparency)})`], ['OPEN', 'Open — every entry logged'], ['NOTIFY', 'Notify us at each entry'], ['CONSENT', 'Ask our consent first']].map(([v, l]) =>
          <label key={v}><input type="radio" checked={(eff.transparency ?? '') === v} onChange={() => set('transparency', v || null)} /> {l}</label>)}</div>
          <div className="acc-actions"><button className="primary" onClick={() => save('Developer team access')}>Save</button></div></>}</SettingsCard>
    </div>
    {confirm}
  </div>;
}

function OrgProfile({ o, cat, rules, ask }: { o: Row; cat: Row | null; rules?: Row; ask: (a: Ask) => void }) {
  const [f, setF] = useState({ name: o.name, jurisdiction: o.jurisdiction, type: o.registration?.type ?? '', number: o.registration?.number ?? '', base_currency: o.base_currency });
  return <form className="acc-form" onSubmit={e => { e.preventDefault(); ask({ title: 'Save organisation details', confirm: 'Save', effect: <>{f.name} · {f.jurisdiction} · {f.base_currency}</>,
    run: reason => api(`${A}/settings`, 'PUT', { name: f.name, jurisdiction: f.jurisdiction, registration: { type: f.type, number: f.number }, base_currency: f.base_currency.toUpperCase(), reason }) }); }}>
    <div className="acc-grid three"><label>Name<input value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label>
      <label>Jurisdiction<select value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value })}>{(cat?.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
      <label>Base currency<input value={f.base_currency} onChange={e => setF({ ...f, base_currency: e.target.value.toUpperCase() })} /></label>
      <label>Registration type<input value={f.type} placeholder={(rules?.registrations ?? []).join(' / ')} onChange={e => setF({ ...f, type: e.target.value })} /></label>
      <label>Registration number<input value={f.number} onChange={e => setF({ ...f, number: e.target.value })} /></label></div>
    <div className="acc-actions"><button className="primary">Save details</button></div></form>;
}

function SodRules({ items, names, can, reload }: { items: Row[]; names: Record<string, Row>; can: boolean; reload: () => void }) {
  const [f, setF] = useState({ role_a: 'TRADER', role_b: 'RISK_MANAGER', mode: 'WARN', note: '' });
  const [err, , act] = useAct(reload);
  const MODE: Record<string, string> = { BLOCK: 'Block the second role', WARN: 'Warn and record', COMPENSATE: 'Allow with a daily review' };
  const roleOpts = Object.values(names).filter(r => r.kind !== 'LEGACY');
  return <div><h5>Separation of duties</h5>
    {items.length ? <ul className="acc-list">{items.map(r => <li key={r.id}><span><b>{names[r.role_a]?.name ?? r.role_a}</b> + <b>{names[r.role_b]?.name ?? r.role_b}</b>: {MODE[r.mode]}{r.note ? ` · ${r.note}` : ''}</span>
      {r.platform ? <small>platform minimum</small> : can && <button onClick={() => void act(() => api(`${A}/sod/${r.id}`, 'DELETE'), 'Removed.')}>Remove</button>}</li>)}</ul> : <p className="cfg-note">No rules.</p>}
    {can && <form className="acc-inline" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/sod`, 'POST', f), 'Rule added.'); }}>
      <select aria-label="First role" value={f.role_a} onChange={e => setF({ ...f, role_a: e.target.value })}>{roleOpts.map(r => <option key={r.code} value={r.code}>{r.name}</option>)}</select>
      <span>+</span><select aria-label="Second role" value={f.role_b} onChange={e => setF({ ...f, role_b: e.target.value })}>{roleOpts.map(r => <option key={r.code} value={r.code}>{r.name}</option>)}</select>
      <select aria-label="Rule" value={f.mode} onChange={e => setF({ ...f, mode: e.target.value })}>{Object.entries(MODE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      <input aria-label="Note" placeholder="why (optional)" value={f.note} onChange={e => setF({ ...f, note: e.target.value })} /><button>Add rule</button></form>}
    {err && <p className="cfg-error">{err}</p>}</div>;
}

function Invites({ platform }: { platform: boolean }) {
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [err, msg, act] = useAct();
  const [code, setCode] = useState('');
  const [f, setF] = useState<Row>({ purpose: 'JOIN', role_code: '', days: 7, note: '' });
  return <form className="acc-form" onSubmit={e => { e.preventDefault(); void act(async () => { const r = await api(`${A}/invites`, 'POST', { ...f, role_code: f.role_code || null }); setCode(r.code); }, 'Invitation created.'); }}>
    <div className="acc-grid two"><label>Invitation to<select value={f.purpose} onChange={e => setF({ ...f, purpose: e.target.value })}><option value="JOIN">join this organisation</option>
      {platform && <><option value="NEW_FIRM">create a new firm (platform)</option><option value="NEW_INDIVIDUAL">create a personal organisation (platform)</option></>}</select></label>
      {f.purpose === 'JOIN' && <label>Role on joining<select value={f.role_code} onChange={e => setF({ ...f, role_code: e.target.value })}><option value="">none yet</option>
        {(roles?.items ?? []).filter((r: Row) => r.kind !== 'LEGACY').map((r: Row) => <option key={r.code} value={r.code}>{r.name}</option>)}</select></label>}
      <label>Valid for (days)<input type="number" min={1} max={90} value={f.days} onChange={e => setF({ ...f, days: Number(e.target.value) })} /></label>
      <label>Note (for your records)<input value={f.note} onChange={e => setF({ ...f, note: e.target.value })} /></label></div>
    <Msg error={err} notice={msg} />
    {code && <div className="acc-effect">Send this code; it is shown once: <code className="acc-secret">{code}</code></div>}
    <div className="acc-actions"><button className="primary">Create invitation</button></div></form>;
}

/* ---------- Permission map ---------- */

function PermissionMap() {
  const [d, error] = useData<Row>(`${A}/endpoints`, 300_000);
  const [q, setQ] = useState(''), [mine, setMine] = useState('all');
  const rows = useMemo(() => (d?.items ?? []).filter((r: Row) => (!q || `${r.method} ${r.path} ${r.permission}`.toLowerCase().includes(q.toLowerCase()))
    && (mine === 'all' || (mine === 'yes') === r.you)), [d, q, mine]);
  return <div className="acc-page">
    <Bar purpose={`Every action of the platform (${d?.count ?? '…'}), the permission it needs, and whether you can do it here. ${d?.unmapped ?? 0} without a permission.`} />
    <div className="acc-filters"><input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder="orders, risk/limits, strategy.edit…" aria-label="Find an action" />
      <select value={mine} onChange={e => setMine(e.target.value)} aria-label="Filter by access"><option value="all">All actions</option><option value="yes">What I can do</option><option value="no">What I cannot do</option></select></div>
    <Msg error={error} />
    <table className="cfg-table acc-table"><thead><tr><th>Action</th><th>Permission</th><th>Classic roles</th><th>You</th></tr></thead>
      <tbody>{rows.slice(0, 400).map((r: Row) => <tr key={`${r.method} ${r.path}`}><td><code>{r.method} {r.path}</code></td><td>{r.permission === 'AUTH' ? 'signed in (checks its own rules)' : r.permission}</td>
        <td><small>{(r.classic ?? []).join(', ')}</small></td><td>{r.you ? pill('yes', 'ok') : pill('no')}</td></tr>)}</tbody></table>
    {rows.length > 400 && <p className="cfg-note">Showing 400 of {rows.length}: narrow the search.</p>}</div>;
}

/* ---------- developer console ---------- */

function NewOrganisation({ onClose, done, open }: { onClose: () => void; done: () => void; open: (id: string) => void }) {
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [step, setStep] = useState(0);
  const [f, setF] = useState({ kind: 'FIRM', name: '', code: '', jurisdiction: 'GLOBAL', base_currency: 'USD', team_size: '2-5', owner_name: '', owner_username: '', owner_email: '',
    how: 'INVITE', temporary_password: '', plan: 'STANDARD', max_people: '', live_trading: false });
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false), [out, setOut] = useState<Row | null>(null);
  const kinds: [string, string, string][] = [['FIRM', 'Firm', 'A trading firm, fund or desk with several people and duties'], ['INDIVIDUAL', 'Individual', 'One person trading their own accounts'],
    ['FAMILY', 'Family', 'A family head with members who view or trade shared accounts']];
  const steps = ['Type', 'Details', 'Owner', 'Plan', 'Review'];
  const ok = [true, f.name.trim().length >= 2, f.owner_username.trim().length >= 3 && (f.how === 'INVITE' || f.temporary_password.length >= 6), true, true];
  const create = async () => { setBusy(true); setErr('');
    try { setOut(await api(`${A}/platform/organisations`, 'POST', { kind: f.kind, name: f.name, code: f.code || null, jurisdiction: f.jurisdiction, base_currency: f.base_currency,
      team_size: f.kind === 'FIRM' ? f.team_size : null, owner_username: f.owner_username, owner_name: f.owner_name, owner_email: f.owner_email || null,
      temporary_password: f.how === 'PASSWORD' ? f.temporary_password : null, invite: f.how === 'INVITE', plan: f.plan, live_trading: f.live_trading,
      max_people: f.max_people ? Number(f.max_people) : null })); done(); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  if (out) return <Dialog title="Organisation created" onClose={onClose}><div className="acc-form">
    <div className="acc-effect ok">{out.summary}</div>
    {out.invitation_code ? <div className="acc-effect">Send {f.owner_name || out.owner} this one-time invitation code. They choose their password on the sign-in page (Create an account) and become the owner:
      <code className="acc-secret">{out.invitation_code}</code><small>Shown once; valid 14 days. A new code: organisation page › Owner invitation.</small></div>
      : <div className="acc-effect">Give {f.owner_name || out.owner} their login <b>{out.owner}</b> and the temporary password you chose. They must change it and set up two-factor at first sign-in.</div>}
    <div className="acc-actions"><button onClick={() => { setOut(null); setStep(0); setF({ ...f, name: '', code: '', owner_name: '', owner_username: '', owner_email: '', temporary_password: '' }); }}>Create another</button>
      <button className="primary" onClick={() => { onClose(); open(out.organisation.id); }}>Open organisation</button></div></div></Dialog>;
  return <Dialog title="New organisation" onClose={onClose} wide>
    <ol className="acc-steps">{steps.map((s, i) => <li key={s} className={i === step ? 'on' : i < step ? 'done' : ''}>{s}</li>)}</ol>
    <form className="acc-form" onSubmit={e => { e.preventDefault(); if (step < 4) setStep(step + 1); else void create(); }}>
      {step === 0 && <div className="acc-picks three">{kinds.map(([k, l, h]) => <label key={k} className={`acc-pick${f.kind === k ? ' on' : ''}`}>
        <input type="radio" name="kind" checked={f.kind === k} onChange={() => setF({ ...f, kind: k })} /><b>{l}</b><small>{h}</small></label>)}</div>}
      {step === 1 && <div className="acc-grid two">
        <label>{f.kind === 'FIRM' ? 'Firm name' : f.kind === 'FAMILY' ? 'Family name' : 'Person\'s name'}<input required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} autoFocus /></label>
        <label>Short code (optional)<input value={f.code} pattern="[A-Za-z0-9_\-]{2,40}" placeholder="made from the name" onChange={e => setF({ ...f, code: e.target.value })} /></label>
        <label>Jurisdiction<select value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value })}>{(cat?.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
        <label>Base currency<input value={f.base_currency} pattern="[A-Z]{3,5}" onChange={e => setF({ ...f, base_currency: e.target.value.toUpperCase() })} /></label>
        {f.kind === 'FIRM' && <label>Team size (sets suggested roles and approvals)<select value={f.team_size} onChange={e => setF({ ...f, team_size: e.target.value })}>
          <option value="1">1 person (one owner, approves directly)</option><option value="2-5">2–5 people (lean duties, approves directly)</option>
          <option value="6-50">6–50 people (full duties, second-person approval)</option><option value="50+">50+ people (full duties, second-person approval)</option></select></label>}</div>}
      {step === 2 && <><div className="acc-grid two">
        <label>Owner's full name<input value={f.owner_name} onChange={e => setF({ ...f, owner_name: e.target.value })} autoFocus /></label>
        <label>Owner's email (optional)<input type="email" value={f.owner_email} onChange={e => setF({ ...f, owner_email: e.target.value })} /></label>
        <label>Owner's login<input required pattern="[A-Za-z0-9._@\-]{3,80}" value={f.owner_username} onChange={e => setF({ ...f, owner_username: e.target.value })} /></label></div>
        <div className="acc-radio"><label><input type="radio" checked={f.how === 'INVITE'} onChange={() => setF({ ...f, how: 'INVITE' })} /> Send an invitation code — they choose their own password (recommended)</label>
          <label><input type="radio" checked={f.how === 'PASSWORD'} onChange={() => setF({ ...f, how: 'PASSWORD' })} /> Set a temporary password now — they must change it at first sign-in</label></div>
        {f.how === 'PASSWORD' && <label>Temporary password (at least 6 characters)<input type="password" autoComplete="new-password" value={f.temporary_password} onChange={e => setF({ ...f, temporary_password: e.target.value })} /></label>}</>}
      {step === 3 && <div className="acc-grid two">
        <label>Plan<input value={f.plan} onChange={e => setF({ ...f, plan: e.target.value.toUpperCase() })} /></label>
        <label>Most people (optional)<input type="number" min={1} value={f.max_people} onChange={e => setF({ ...f, max_people: e.target.value })} placeholder="platform ceiling" /></label>
        <label className="acc-check"><input type="checkbox" checked={f.live_trading} onChange={e => setF({ ...f, live_trading: e.target.checked })} /> Allow live (real-money) trading</label></div>}
      {step === 4 && <div className="acc-effect">Creates <b>{f.name}</b> ({kindWord(f.kind === 'FAMILY' ? 'INDIVIDUAL' : f.kind, f.kind === 'FAMILY')}, {f.jurisdiction}, {f.base_currency}) with <b>{f.owner_username}</b> as Owner,
        {f.how === 'INVITE' ? ' who joins with a one-time invitation code' : ' with a temporary password they must change'}. Live trading {f.live_trading ? 'allowed' : 'off'}; plan {f.plan}.
        {f.kind === 'FIRM' ? ` Team size ${f.team_size}: ${['1', '2-5'].includes(f.team_size) ? 'roles approved directly' : 'roles approved by a second person'}.` : ''}</div>}
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={step ? () => setStep(step - 1) : onClose}>{step ? 'Back' : 'Cancel'}</button>
        <button className="primary" disabled={!ok[step] || busy}>{step < 4 ? 'Continue' : 'Create organisation'}</button></div>
    </form></Dialog>;
}

function OrgPage({ id, back }: { id: string; back: () => void }) {
  const [d, error, reload] = useData<Row>(`${A}/platform/tenants/${id}`, 30_000);
  const [people] = useData<Row>(`${A}/platform/tenants/${id}/people`, 60_000);
  const [moves, , reloadMoves] = useData<Row>(`${A}/platform/tier-moves?tenant_id=${id}`, 60_000);
  const [tab, setTab] = useState('overview');
  const [entering, setEntering] = useState(false);
  const [code, setCode] = useState('');
  const [confirm, ask] = useConfirm(() => { reload(); reloadMoves(); });
  const [plan, setPlan] = useState<Row | null>(null);
  if (!d) return <div className="acc-page"><button className="linkish" onClick={back}>← Organisations</button><Msg error={error} /></div>;
  const o = d.organisation, ov = d.overview, home = o.code === 'HOME';
  const pf = plan ?? { plan: o.plan, max_people: o.limits?.max_people ?? '', live: o.features?.['trading.live'] !== false };
  const patch = (title: string, body: Row, effect: ReactNode, danger = false) => ask({ title, confirm: title.split(' ')[0], danger, effect, run: reason => api(`${A}/platform/tenants/${id}`, 'PUT', { ...body, reason }) });
  return <div className="acc-page">
    <button className="linkish" onClick={back}>← Organisations</button>
    <header className="acc-person-head"><div><h2>{o.name}</h2><p>{o.code} · {pill(kindWord(o.kind, o.settings?.family))} {status(o.status)} · owner {d.owners.join(', ') || 'none yet'}</p></div>
      <span className="acc-bar-actions"><button className="primary" onClick={() => setEntering(true)}>Enter</button>
        {!home && <button onClick={async () => setCode((await api(`${A}/platform/tenants/${id}/owner-invite`, 'POST')).code)}>Owner invitation</button>}
        {!home && (o.status === 'ACTIVE' ? <button onClick={() => patch('Suspend organisation', { status: 'SUSPENDED' }, <>{o.name} becomes read-only for its people until reactivated.</>, true)}>Suspend</button>
          : <button onClick={() => patch('Reactivate organisation', { status: 'ACTIVE' }, <>{o.name} works again.</>)}>Reactivate</button>)}
        {!home && o.status !== 'ARCHIVED' && <button className="danger" onClick={() => patch('Archive organisation', { status: 'ARCHIVED' }, <>{o.name} is closed; its records are kept.</>, true)}>Archive</button>}</span></header>
    {code && <div className="acc-effect">One-time owner invitation code (shown once, 14 days): <code className="acc-secret">{code}</code></div>}
    <Tabs tabs={[['overview', 'Overview'], ['people', 'People'], ['plan', 'Plan & limits'], ['advanced', 'Advanced'], ['activity', 'Platform entries']]} value={tab} set={setTab} />
    {tab === 'overview' && <><Stats items={[['People', ov.active], ['Demo accounts', ov.accounts?.DEMO ?? 0], ['Live accounts', ov.accounts?.LIVE ?? 0, ov.accounts?.LIVE ? 'warn' : ''],
      ['Waiting approval', ov.pending_approvals], ['Without two-factor', ov.without_two_factor, ov.without_two_factor ? 'warn' : '']]} />
      <section className="acc-card"><dl className="acc-dl"><dt>Jurisdiction</dt><dd>{o.jurisdiction} · base currency {o.base_currency}</dd><dt>Live trading</dt><dd>{o.features?.['trading.live'] === false ? 'Off' : 'Allowed'}</dd>
        <dt>Role approval</dt><dd>{d.settings.grant_approval === 'DIRECT' ? 'Direct' : 'Second person'} · duty set {nice(d.settings.duty_set)}</dd><dt>Isolation</dt><dd>{o.isolation === 'POOLED' ? 'Shared tables' : `${nice(o.isolation)} · ${o.isolation_target ?? ''}`}</dd>
        <dt>Last sign-in</dt><dd>{ov.last_sign_in ? when(ov.last_sign_in) : 'Never'}</dd><dt>Created</dt><dd>{when(o.created_at)} by {o.created_by}</dd></dl></section></>}
    {tab === 'people' && ((people?.items ?? []).length ? <table className="cfg-table acc-table"><thead><tr><th>Person</th><th>Roles</th><th>Status</th><th>Last sign-in</th></tr></thead>
      <tbody>{(people?.items ?? []).map((m: Row) => <tr key={m.id}><td><b>{m.display_name || m.username}</b><br /><small>{m.username}</small></td>
        <td>{(m.grants ?? []).map((g: Row) => <span key={g.id} className="acc-chip">{nice(g.role_code)}</span>)}</td><td>{status(m.status)}</td><td><small>{m.last_login_at ? when(m.last_login_at) : 'Never'}</small></td></tr>)}</tbody></table>
      : <Empty text="No people yet: the owner joins with the invitation code." />)}
    {tab === 'plan' && <form className="acc-form acc-card" onSubmit={e => { e.preventDefault(); patch('Save plan and limits', { plan: pf.plan, limits: { ...(o.limits ?? {}), max_people: pf.max_people ? Number(pf.max_people) : undefined },
      features: { ...(o.features ?? {}), 'trading.live': pf.live } }, <>Plan {pf.plan}; {pf.max_people ? `at most ${pf.max_people} people` : 'platform ceiling for people'}; live trading {pf.live ? 'allowed' : 'off'}.</>); setPlan(null); }}>
      <div className="acc-grid three"><label>Plan<input value={pf.plan} onChange={e => setPlan({ ...pf, plan: e.target.value.toUpperCase() })} /></label>
        <label>Most people<input type="number" min={1} value={pf.max_people} onChange={e => setPlan({ ...pf, max_people: e.target.value })} /></label>
        <label className="acc-check"><input type="checkbox" checked={pf.live} onChange={e => setPlan({ ...pf, live: e.target.checked })} /> Live trading allowed</label></div>
      <details><summary>All feature switches</summary><pre className="acc-pre">{JSON.stringify(o.features ?? {}, null, 2)}</pre></details>
      <div className="acc-actions"><button className="primary">Save</button></div></form>}
    {tab === 'advanced' && <section className="acc-card"><h4>Isolation tier</h4>
      <p>{o.isolation === 'POOLED' ? 'Shared tables, kept apart by row-level security.' : o.isolation === 'SCHEMA' ? `Its own schema (${o.isolation_target}).` : `A dedicated database (${o.isolation_target})${o.isolation_url ? ` served at ${o.isolation_url}` : ''}.`}</p>
      {!home && <div className="acc-actions">{o.isolation !== 'POOLED' ? <button onClick={() => ask({ title: 'Move back to the shared tables', confirm: 'Roll back', danger: true,
        effect: <>Rows written since the move are copied back; the schema is kept, renamed, as evidence.</>, run: reason => api(`${A}/platform/tenants/${id}/tier/rollback`, 'POST', { reason }) })}>Roll back to shared</button>
        : <><button onClick={() => ask({ title: 'Move to its own schema', confirm: 'Move', danger: true, effect: <>Refused while an order is in flight. Trading pauses for the copy (seconds); every table is verified before the switch.</>,
          run: reason => api(`${A}/platform/tenants/${id}/tier`, 'POST', { to: 'SCHEMA', reason }) })}>Own schema</button>
          <DatabaseMove id={id} ask={ask} /></>}</div>}
      <h5>Moves</h5>{(moves?.items ?? []).length ? <ul className="acc-list">{moves!.items.map((m: Row) => <li key={m.id}><span>{when(m.created_at)} · {nice(m.from_tier)} → {nice(m.to_tier)} {status(m.state)}</span>
        <small>{(m.steps ?? []).map((x: Row) => x.step).join(' → ')}</small></li>)}</ul> : <p className="cfg-note">No moves.</p>}</section>}
    {tab === 'activity' && <ActivityTable rows={(d.recent_entries ?? []).map((l: Row) => ({ ...l, action: `PLATFORM_${l.action}`, entity: l.mode ?? '' }))} empty="The developer team has not entered this organisation." />}
    {entering && <EnterDialog org={o} onClose={() => setEntering(false)} />}
    {confirm}
  </div>;
}

function DatabaseMove({ id, ask }: { id: string; ask: (a: Ask) => void }) {
  const [open, setOpen] = useState(false), [env, setEnv] = useState('COREI_TIER_DB_'), [url, setUrl] = useState('https://');
  return <>{<button onClick={() => setOpen(true)}>Dedicated database</button>}
    {open && <Dialog title="Move to a dedicated database" onClose={() => setOpen(false)}><form className="acc-form" onSubmit={e => { e.preventDefault(); setOpen(false);
      ask({ title: 'Move to a dedicated database', confirm: 'Move', danger: true, effect: <>Copies the organisation, its people and the catalogue rows it uses to the database named by {env}, verifies every table, then sends its people to {url}.</>,
        run: reason => api(`${A}/platform/tenants/${id}/tier`, 'POST', { to: 'DATABASE', target: env, url, reason }) }); }}>
      <label>Server environment variable holding the database address<input value={env} onChange={e => setEnv(e.target.value.toUpperCase())} /></label>
      <label>Web address of the dedicated COREI instance<input value={url} onChange={e => setUrl(e.target.value)} /></label>
      <div className="acc-actions"><button type="button" onClick={() => setOpen(false)}>Cancel</button><button className="primary">Continue</button></div></form></Dialog>}</>;
}

function PlatformOrgs() {
  const [d, error, reload] = useData<Row>(`${A}/platform/tenants`, 30_000);
  const [q, setQ] = useState(''), [kind, setKind] = useState(''), [st, setSt] = useState('');
  const [wizard, setWizard] = useState(false), [open, setOpen] = useState<string | null>(null);
  const items: Row[] = d?.items ?? [];
  const rows = items.filter(t => (!q || `${t.name} ${t.code} ${t.owners ?? ''}`.toLowerCase().includes(q.toLowerCase())) && (!kind || (kind === 'FAMILY' ? t.settings?.family : t.kind === kind && !t.settings?.family)) && (!st || t.status === st));
  if (open) return <OrgPage id={open} back={() => { setOpen(null); reload(); }} />;
  return <div className="acc-page">
    <Bar purpose="Every firm and individual on the platform. Create one with its owner's login, open it, or enter it (logged)."><button className="primary" onClick={() => setWizard(true)}>New organisation</button></Bar>
    <Stats items={[['Organisations', items.length], ['Firms', items.filter(t => t.kind === 'FIRM').length], ['Individuals', items.filter(t => t.kind === 'INDIVIDUAL').length],
      ['People', items.reduce((n, t) => n + Number(t.members ?? 0), 0)], ['Suspended', items.filter(t => t.status === 'SUSPENDED').length, items.some(t => t.status === 'SUSPENDED') ? 'warn' : '']]} />
    <div className="acc-filters"><input type="search" aria-label="Find an organisation" placeholder="Find by name, code or owner" value={q} onChange={e => setQ(e.target.value)} />
      <select aria-label="Kind" value={kind} onChange={e => setKind(e.target.value)}><option value="">Every kind</option><option value="FIRM">Firms</option><option value="INDIVIDUAL">Individuals</option><option value="FAMILY">Families</option></select>
      <select aria-label="Status" value={st} onChange={e => setSt(e.target.value)}><option value="">Every status</option><option value="ACTIVE">Active</option><option value="SUSPENDED">Suspended</option><option value="ARCHIVED">Archived</option></select></div>
    <Msg error={error} />
    {d && !rows.length ? <Empty text="No organisation matches." /> : <table className="cfg-table acc-table"><thead><tr><th>Organisation</th><th>Kind</th><th>Owner</th><th>People</th><th>Jurisdiction</th><th>Isolation</th><th>Status</th></tr></thead>
      <tbody>{rows.map(t => <tr key={t.id} className="acc-row" tabIndex={0} onClick={() => setOpen(t.id)} onKeyDown={e => { if (e.key === 'Enter') setOpen(t.id); }}>
        <td><b>{t.name}</b><br /><small>{t.code}</small></td><td>{pill(kindWord(t.kind, t.settings?.family))}</td><td>{t.owners ?? <small className="cfg-note">invitation pending</small>}</td>
        <td>{t.members}</td><td>{t.jurisdiction}</td><td><small>{t.isolation === 'POOLED' ? 'Shared' : nice(t.isolation)}</small></td><td>{status(t.status)}</td></tr>)}</tbody></table>}
    {wizard && <NewOrganisation onClose={() => setWizard(false)} done={reload} open={id => setOpen(id)} />}
  </div>;
}

function PlatformUsers() {
  const [d, error, reload] = useData<Row>(`${A}/platform/users`, 60_000);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [q, setQ] = useState('');
  const [edit, setEdit] = useState<Row | null>(null), [roles, setRoles] = useState<string[]>([]);
  const [confirm, ask] = useConfirm(reload);
  const rows = (d?.items ?? []).filter((u: Row) => !q || `${u.username} ${u.display_name} ${u.email ?? ''}`.toLowerCase().includes(q.toLowerCase()));
  return <div className="acc-page">
    <Bar purpose="Every login on the platform, the organisations it belongs to, and developer-team roles." />
    <div className="acc-filters"><input type="search" aria-label="Find a user" placeholder="Find a user" value={q} onChange={e => setQ(e.target.value)} /></div>
    <Msg error={error} />
    <table className="cfg-table acc-table"><thead><tr><th>User</th><th>Organisations</th><th>Developer team roles</th><th>Last sign-in</th><th></th></tr></thead>
      <tbody>{rows.map((u: Row) => <tr key={u.id}><td><b>{u.display_name || u.username}</b><br /><small>{u.username} · {nice(u.status)}{u.mfa ? ' · two-factor' : ''}</small></td>
        <td><small>{(u.memberships ?? []).map((m: Row) => `${m.tenant}${m.status !== 'ACTIVE' ? ` (${String(m.status).toLowerCase()})` : ''}`).join(', ') || '–'}</small></td>
        <td>{(u.platform_roles ?? []).map((r: string) => <span key={r} className="acc-chip warn">{nice(r.replace('PLATFORM_', ''))}</span>)}</td>
        <td><small>{u.last_login_at ? when(u.last_login_at) : 'Never'}</small></td>
        <td><button onClick={() => { setEdit(u); setRoles(u.platform_roles ?? []); }}>Developer roles</button></td></tr>)}</tbody></table>
    {edit && <Dialog title={`Developer team roles for ${edit.username}`} onClose={() => setEdit(null)}><form className="acc-form" onSubmit={e => { e.preventDefault(); const u = edit; setEdit(null);
      ask({ title: 'Save developer roles', confirm: 'Save', danger: roles.includes('PLATFORM_OWNER'), effect: <>{u.username}: {roles.length ? roles.map(r => nice(r.replace('PLATFORM_', ''))).join(', ') : 'no developer role'}.
        {roles.includes('PLATFORM_OWNER') ? ' Owner = every access and control in every organisation.' : ''}</>, run: reason => api(`${A}/platform/users/${u.id}/platform-roles`, 'PUT', { platform_roles: roles, reason }) }); }}>
      {(cat?.platform_roles ?? []).map((r: Row) => <label key={r.code} className="acc-pick-line"><input type="checkbox" checked={roles.includes(r.code)} onChange={e => setRoles(e.target.checked ? [...roles, r.code] : roles.filter(x => x !== r.code))} />
        <span><b>{r.name}</b><small>{r.description}</small></span></label>)}
      <div className="acc-actions"><button type="button" onClick={() => setEdit(null)}>Cancel</button><button className="primary">Continue</button></div></form></Dialog>}
    {confirm}
  </div>;
}

function PlatformSettings() {
  const [d, error, reload] = useData<Row>(`${A}/platform/settings`, 0);
  const [confirm, ask] = useConfirm(reload);
  const [jur, setJur] = useState<Row | null>(null);
  if (!d) return <Msg error={error} />;
  const st: Row = d.settings;
  const put = (key: string, value: unknown, what: ReactNode) => ask({ title: 'Save platform setting', confirm: 'Save', effect: what, run: reason => api(`${A}/platform/settings/${key}`, 'PUT', { value, version: st[key].version, reason }) });
  const ob = st.onboarding?.value ?? {}, tr = st.access_transparency?.value ?? {}, ce = st.ceilings?.value ?? {};
  const OB: Record<string, string> = { owner_family: 'Owners invite family members', in_house: 'Organisations invite their own people', invited_firms: 'The platform invites new firms',
    public_individuals: 'Anyone may sign up as an individual', public_firms: 'Any firm may sign up' };
  const MODES = ['SECOND_PERSON', 'COOLING_OFF', 'PAPER_ONLY', 'DAILY_REVIEW'];
  return <div className="acc-page">
    <Bar purpose="Rules for every organisation on the platform. Each change is versioned and audited." />
    <div className="acc-grid two">
      <SettingsCard title="Sign-up & onboarding" summary={<>{Object.entries(OB).filter(([k]) => ob[k]).map(([, v]) => v).join(' · ') || 'Nobody may join'}</>}
        advanced={<RawSetting k="onboarding" v={st.onboarding} put={put} />}>
        {Object.entries(OB).map(([k, l]) => <label key={k} className="acc-check"><input type="checkbox" checked={!!ob[k]} onChange={() => put('onboarding', { ...ob, [k]: !ob[k] }, <>{l}: {ob[k] ? 'off' : 'on'}.</>)} /> {l}</label>)}
        <p className="cfg-note">Public sign-up may need a licence where you serve others: check the jurisdiction profiles.</p></SettingsCard>
      <SettingsCard title="Developer team access" summary={<>Individuals: {nice(tr.individual ?? tr.default)} · firms: {nice(tr.firm ?? tr.default)} · home: {nice(tr.home ?? tr.default)}</>}
        advanced={<RawSetting k="access_transparency" v={st.access_transparency} put={put} />}>
        {(['individual', 'firm', 'default'] as const).map(k => <label key={k}>{k === 'default' ? 'Other' : nice(k) + 's'}<select value={tr[k] ?? tr.default} onChange={e => put('access_transparency', { ...tr, [k]: e.target.value }, <>{nice(k)}: {nice(e.target.value)}.</>)}>
          <option value="OPEN">Open (logged)</option><option value="NOTIFY">Notify the organisation</option><option value="CONSENT">Ask its consent</option></select></label>)}</SettingsCard>
      <SettingsCard title="Limits & ceilings" summary={<>Live trading for individuals {ce.live_trading?.INDIVIDUAL === false ? 'off' : 'allowed'}, firms {ce.live_trading?.FIRM === false ? 'off' : 'allowed'} · at most {ce.max_members?.INDIVIDUAL} people per individual, {ce.max_members?.FIRM} per firm</>}
        advanced={<RawSetting k="ceilings" v={st.ceilings} put={put} />}>
        {(['INDIVIDUAL', 'FIRM'] as const).map(k => <label key={k} className="acc-check"><input type="checkbox" checked={ce.live_trading?.[k] !== false}
          onChange={e => put('ceilings', { ...ce, live_trading: { ...(ce.live_trading ?? {}), [k]: e.target.checked } }, <>Live trading for {kindWord(k).toLowerCase()}s: {e.target.checked ? 'allowed' : 'off'}.</>)} /> Live trading allowed for {kindWord(k).toLowerCase()}s</label>)}
        <fieldset className="acc-fieldset"><legend>Self-approval choices organisations may use</legend>{MODES.map(m => <label key={m} className="acc-check"><input type="checkbox" checked={(ce.self_approval_modes ?? []).includes(m)}
          onChange={e => put('ceilings', { ...ce, self_approval_modes: e.target.checked ? [...(ce.self_approval_modes ?? []), m] : (ce.self_approval_modes ?? []).filter((x: string) => x !== m) }, <>{nice(m)}: {e.target.checked ? 'allowed' : 'not allowed'}.</>)} /> {nice(m)}</label>)}</fieldset></SettingsCard>
      <SettingsCard title="Catalogue & duties" summary={<>Instruments and providers edited by {st.catalogue_writes?.value?.mode === 'ORG_ADMINS' ? 'each organisation\'s admins' : 'the platform only'} · access reviews every {st.access_review_days?.value} days ·
        home admins {st.home_admins_are_platform?.value ? 'act as the developer team' : 'are a normal organisation'}</>}
        advanced={<><RawSetting k="duty_sets" v={st.duty_sets} put={put} /></>}>
        <div className="acc-radio">{[['PLATFORM_ONLY', 'Only the platform edits instruments and providers'], ['ORG_ADMINS', 'Each organisation\'s admins may edit them']].map(([v, l]) =>
          <label key={v}><input type="radio" checked={(st.catalogue_writes?.value?.mode ?? 'PLATFORM_ONLY') === v} onChange={() => put('catalogue_writes', { mode: v }, <>{l}.</>)} /> {l}</label>)}</div>
        <label>Access reviews every (days)<input type="number" min={7} defaultValue={st.access_review_days?.value} onBlur={e => { const v = Number(e.target.value); if (v && v !== st.access_review_days?.value) put('access_review_days', v, <>Reviews every {v} days.</>); }} /></label>
        <label className="acc-check"><input type="checkbox" checked={!!st.home_admins_are_platform?.value} onChange={e => put('home_admins_are_platform', e.target.checked, <>Home administrators {e.target.checked ? 'act as the developer team' : 'no longer act as the developer team'}.</>)} /> Home organisation administrators act as the developer team</label></SettingsCard>
    </div>
    <section className="acc-card"><header className="acc-row-head"><h4>Jurisdictions</h4><button onClick={() => setJur({ code: '', name: '', rules: { static_ip_required: false, algo_id_required: false, licensed_modes: [], registrations: [] }, notes: '' })}>Add jurisdiction</button></header>
      <table className="cfg-table acc-table"><thead><tr><th>Jurisdiction</th><th>Rules</th><th>Notes</th><th></th></tr></thead>
        <tbody>{(d.jurisdictions ?? []).map((j: Row) => <tr key={j.code}><td><b>{j.name}</b><br /><small>{j.code}</small></td>
          <td><small>{[j.rules?.static_ip_required && 'static IP', j.rules?.algo_id_required && 'algo ID', (j.rules?.registrations ?? []).length && `registrations: ${(j.rules.registrations ?? []).join(', ')}`].filter(Boolean).join(' · ') || 'none'}</small></td>
          <td><small>{j.notes}</small></td><td><button onClick={() => setJur(j)}>Edit</button></td></tr>)}</tbody></table></section>
    {jur && <JurisdictionDialog j={jur} onClose={() => setJur(null)} done={reload} />}
    {confirm}
  </div>;
}

function RawSetting({ k, v, put }: { k: string; v: Row; put: (key: string, value: unknown, what: ReactNode) => void }) {
  const [text, setText] = useState(JSON.stringify(v?.value, null, 2)), [bad, setBad] = useState(false);
  return <div className="acc-form"><label>Raw value ({k}, version {v?.version})<textarea className="acc-code" rows={Math.min(12, text.split('\n').length + 1)} value={text} onChange={e => { setText(e.target.value); setBad(false); }} /></label>
    {bad && <p className="cfg-error">Not valid JSON.</p>}
    <div className="acc-actions"><button onClick={() => { try { put(k, JSON.parse(text), <>{k} replaced with the raw value.</>); } catch { setBad(true); } }}>Save raw value</button></div></div>;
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

function TierMoves() {
  const [d, error] = useData<Row>(`${A}/platform/tier-moves`, 30_000);
  const [t] = useData<Row>(`${A}/platform/tenants`, 120_000);
  const name = (id: string) => (t?.items ?? []).find((x: Row) => x.id === id)?.name ?? 'organisation';
  return <div className="acc-page">
    <Bar purpose="Moves of an organisation to its own schema or a dedicated database, and back. Each step is recorded; a failure changes nothing and resumes trading." />
    <Msg error={error} />
    {d && !(d.items ?? []).length ? <Empty text="No organisation has moved. Start a move from an organisation's page › Advanced." /> :
      <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Organisation</th><th>Move</th><th>State</th><th>Steps</th><th>By · reason</th></tr></thead>
        <tbody>{(d?.items ?? []).map((m: Row) => <tr key={m.id}><td><small>{when(m.created_at)}</small></td><td>{name(m.tenant_id)}</td><td>{nice(m.from_tier)} → {nice(m.to_tier)}<br /><small>{m.target}</small></td>
          <td>{status(m.state)}</td><td><small>{(m.steps ?? []).map((x: Row) => x.step + (x.error ? ` (${x.error})` : '')).join(' → ')}</small></td><td><small>{m.requested_by} · {m.reason}</small></td></tr>)}</tbody></table>}</div>;
}

function PlatformLog() {
  const [d, error] = useData<Row>(`${A}/platform/access-log`, 30_000);
  const [q, setQ] = useState(''), [em, setEm] = useState(false);
  const rows = (d?.items ?? []).filter((l: Row) => (!q || JSON.stringify(l).toLowerCase().includes(q.toLowerCase())) && (!em || l.emergency));
  return <div className="acc-page">
    <Bar purpose="Every time the developer team entered an organisation, with the reason, and every consent." />
    <div className="acc-filters"><input type="search" aria-label="Filter the log" placeholder="Filter by person or organisation" value={q} onChange={e => setQ(e.target.value)} />
      <label className="acc-check"><input type="checkbox" checked={em} onChange={e => setEm(e.target.checked)} /> Emergencies only</label></div>
    <Msg error={error} />
    {d && !rows.length ? <Empty text="No entries." /> : <table className="cfg-table acc-table"><thead><tr><th>When</th><th>Who</th><th>Organisation</th><th>What</th><th>Reason</th></tr></thead>
      <tbody>{rows.map((l: Row) => <tr key={l.id}><td><small>{when(l.at)}</small></td><td>{l.actor}</td><td>{l.tenant_code}</td><td>{nice(l.action)}{l.mode ? ` · ${nice(l.mode)}` : ''}{l.emergency ? ' · emergency' : ''}</td><td><small>{l.reason}</small></td></tr>)}</tbody></table>}</div>;
}

/* ---------- the view ---------- */

export default function AccessView() {
  const [me] = useMe();
  if (!me) return <StageShell view="Access" sections={[{ id: 'me', label: 'My account', group: 'Overview', hint: 'Your sign-in and organisations.', render: () => <p className="cfg-note">Loading…</p> }]} allPanels={false} />;
  const has = (p: string) => (me.permissions ?? []).includes(p);
  const platform = !!me.platform;
  const individual = me.tenant?.kind === 'INDIVIDUAL';
  const s = (id: string, label: string, group: Section['group'], hint: string, body: () => ReactNode, show = true): Section | null =>
    show ? { id, label, group, hint, render: () => body() } : null;
  const sections = [
    s('me', 'My account', 'Overview', 'Your sign-in, your organisations, your roles and what you can do here.', () => <MyAccount />),
    s('members', 'Team', 'Work', 'People in this organisation: roles, accounts, limits. Add a person; open someone for their page.', () => <Team me={me} />, has('org.view') && !(individual && !has('org.members.manage'))),
    s('roles', 'Roles', 'Work', 'What each role can and cannot do; custom roles.', () => <Roles me={me} />, has('org.view')),
    s('approvals', 'Approvals', 'Work', 'Role requests, platform access requests and self-approvals waiting for a decision.', () => <Approvals me={me} />, has('org.view')),
    s('delegations', 'Family & delegates', 'Work', 'Give view or trade access to named accounts.', () => <Family me={me} />, has('org.delegations.manage')),
    s('reviews', 'Access reviews', 'Monitor', 'Roles due for confirmation.', () => <Reviews me={me} />, has('org.reviews.decide') || has('org.members.manage')),
    s('activity', 'Activity', 'Monitor', 'Access changes and developer-team entries in this organisation.', () => <Activity />, has('audit.view') || has('org.members.manage') || has('org.admin')),
    s('permissions', 'Permission map', 'Monitor', 'Every action, the permission it needs, and whether you can do it here.', () => <PermissionMap />, has('org.view')),
    s('settings', 'Settings', 'Configure', 'Organisation details, security, approvals and duties, invitations, developer team access.', () => <OrgSettings me={me} platform={platform} />, has('org.view')),
    s('platform-orgs', 'Platform · Organisations', 'Configure', 'Every organisation: New organisation (with its owner), open, enter (logged), suspend, plan, isolation.', () => <PlatformOrgs />, platform),
    s('platform-users', 'Platform · Users', 'Configure', 'Every login and developer-team roles.', () => <PlatformUsers />, platform),
    s('platform-settings', 'Platform · Settings', 'Configure', 'Onboarding, developer access, ceilings, catalogue, duties, jurisdictions.', () => <PlatformSettings />, platform),
    s('platform-tiers', 'Platform · Isolation tiers', 'Monitor', 'Moves to an own schema or a dedicated database, step by step.', () => <TierMoves />, platform),
    s('platform-log', 'Platform · Access log', 'Monitor', 'Every developer-team entry into an organisation.', () => <PlatformLog />, platform),
  ].filter(Boolean) as Section[];
  return <StageShell view="Access" sections={sections} groupLabels={{ Overview: 'Me', Work: 'Organisation', Monitor: 'Oversight', Configure: 'Settings & platform' }}
    defaultSection={platform ? 'platform-orgs' : has('org.members.manage') ? 'members' : 'me'} initialTabs={platform ? ['platform-orgs', 'members', 'settings'] : ['me', 'members', 'settings']} allPanels={false} />;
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
      <label>Invitation code {opts.public ? '(optional)' : ''} <input value={f.invite_code} onChange={e => setF({ ...f, invite_code: e.target.value })} /></label>
      <label>I am <select value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}><option value="INDIVIDUAL">an individual</option><option value="FIRM">a firm</option></select></label>
      <label>Login <input required value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></label>
      <label>Full name <input value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} /></label>
      <label>Password <input required type="password" autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></label>
      <label>Email <input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      {f.kind === 'FIRM' && !f.invite_code && <label>Firm name <input value={f.organisation} onChange={e => setF({ ...f, organisation: e.target.value })} /></label>}
      <label>Country / jurisdiction <select value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value })}>{(opts.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
      <label>Base currency <input value={f.base_currency} onChange={e => setF({ ...f, base_currency: e.target.value.toUpperCase() })} /></label>
      {err && <p role="alert" className="cfg-error">{err}</p>}{msg && <p className="cfg-note">{msg}</p>}
      <button className="primary">Create account</button></form>}</div>;
}
