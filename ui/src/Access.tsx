/* Access (1.33.0 DEC-182; 1.34.0 DEC-183; 1.35.0 DEC-184; completed 1.38.0 DEC-190): people, roles and organisations.
 * Why: one screen for individuals, firms, families and the developer team.
 * Navigation (1.38.0, gaps N1–N13): three groups — Me; This organisation (named); Platform · all organisations (the
 * developer's pages together, the permission map among them). One section at a time: the side list is the only way to
 * move, nothing piles up as tabs, and choosing the current section again returns a detail page to its list. A person
 * or organisation page keeps its address (?person=, ?org=). Family & delegates shows only where it applies.
 * The pages live in AccessMe, AccessTeam, AccessOrg and AccessPlatform; shared pieces in accessKit.
 * Also here: the organisation switcher (top bar) and sign-up (invitation link aware, password rules, legal links).
 * Must never: show a platform section to someone without a platform role; show an invitation code or temporary password
 * again after its dialog closes; save an audited change without its reason; use browser pop-ups. */
import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { goto, setUrlParam, urlParam } from './nav';
import StageShell, { useData, type Section } from './StageShell';
import './access.css';
import { useAudience } from './audience';
import { MyNotifications, PlatformNotifications, PlatformSignIn, RecoveryRequests } from './Notifications';
import { A, MeWait, PasswordFields, api, useMe, useMeOrError, type Row } from './accessKit';
import MyAccount, { switchOrganisation } from './AccessMe';
import Team from './AccessTeam';
import { Activity, Approvals, Family, OrgSettings, Reviews, Roles } from './AccessOrg';
import { EnterDialog, PermissionMap, PlatformInvites, PlatformLog, PlatformOrgs, PlatformSettings, PlatformUsers, TierMoves } from './AccessPlatform';

export { useMe, switchOrganisation };

/* The organisation switcher in the top bar: the current organisation, the others this person belongs to, and for the
 * platform every other organisation (entered with a reason). */
export function OrgSwitcher() {
  const [me] = useMe();
  const [tenants] = useData<Row>(me?.platform ? `${A}/platform/tenants` : null, 120_000);
  const [entering, setEntering] = useState<Row | null>(null);
  if (!me) return null;
  const orgs: Row[] = me.organisations ?? [];
  const others: Row[] = me.platform ? (tenants?.items ?? []).filter((t: Row) => !orgs.some(o => o.id === t.id) && !['ARCHIVED', 'DELETED'].includes(t.status)) : [];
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

/* ---------- the view ---------- */

export default function AccessView() {
  const [me, meError] = useMeOrError();
  const aud = useAudience();   // 1.40.0: Roles is for firms, or with "Show advanced screens"
  const [ap] = useData<Row>(me && (me.permissions ?? []).includes('org.view') ? `${A}/approvals` : null, 60_000);
  // 1.38.1: the shell mounts only once the sections are known, so it opens at the chosen or linked section.
  if (!me) return <div className="content"><MeWait what="Access" error={meError} /></div>;
  const has = (p: string) => (me.permissions ?? []).includes(p);
  const platform = !!me.platform;
  const t = me.tenant ?? {};
  const familyLike = t.kind === 'INDIVIDUAL';
  const openPerson = (mid: string) => { setUrlParam('person', mid); goto('Access', 'members'); window.setTimeout(() => window.dispatchEvent(new CustomEvent('corei-open-person', { detail: mid })), 0); };
  const s = (id: string, label: string, group: Section['group'], hint: string, body: () => ReactNode, show = true): Section | null =>
    show ? { id, label, group, hint, render: () => body() } : null;
  const waiting = ap?.count ?? 0;
  const sections = [
    s('me', 'My account', 'Overview', 'Your profile, password, two-factor sign-in, devices, sign-in history, organisations and roles.', () => <MyAccount />),
    s('notifications', 'My notifications', 'Overview', 'Connect your Telegram and e-mail; choose what reaches you, for which accounts, and quiet hours.', () => <MyNotifications />),
    s('members', 'Team', 'Work', 'People in this organisation: roles, accounts, limits, invitations and groups. Open someone for their page.', () => <PersonRoute me={me} />, has('org.view') && !(familyLike && !has('org.members.manage'))),
    s('roles', 'Roles', 'Work', 'What each role can and cannot do; adjust built-in roles; custom roles; compare roles.', () => <Roles me={me} openPerson={openPerson} />, has('org.view') && aud.sees('Access:roles')),
    s('approvals', waiting ? `Approvals (${waiting})` : 'Approvals', 'Work', 'Everything waiting for a decision, and the decisions taken.', () => <Approvals me={me} openPerson={openPerson} />, has('org.view')),
    s('delegations', 'Family & delegates', 'Work', 'Share named accounts with family, a delegate or an advisor: view, or view and trade.', () => <Family me={me} />, has('org.delegations.manage') && familyLike),
    s('reviews', 'Access reviews', 'Work', 'Roles due for confirmation, upcoming reviews, history and campaigns.', () => <Reviews me={me} />, has('org.reviews.decide') || has('org.members.manage')),
    s('activity', 'Activity', 'Work', 'Who changed access, and every sign-in, in this organisation.', () => <Activity />, has('audit.view') || has('org.members.manage') || has('org.admin')),
    s('recovery', 'Two-factor recovery', 'Work', 'People who lost their authenticator and proved it with codes: approve or reject the reset.', () => <RecoveryRequests />, has('org.members.manage') && !platform),
    s('settings', 'Settings', 'Work', 'Organisation details, security, approvals and duties, invitations, developer team access, history.', () => <OrgSettings me={me} platform={platform} />, has('org.view')),
    s('platform-orgs', 'Organisations', 'Configure', 'Every organisation: create with its owner, open, edit, enter (logged), plan and limits, isolation, delete.', () => <PlatformOrgs me={me} />, platform),
    s('platform-users', 'Logins', 'Configure', 'Every login: organisations, developer roles, lock, reset, delete.', () => <PlatformUsers />, platform),
    s('platform-invites', 'Invitations', 'Configure', 'Every invitation on the platform: pending, used, expired, revoked.', () => <PlatformInvites />, platform),
    s('platform-settings', 'Platform settings', 'Configure', 'Onboarding, legal links, developer access, ceilings, catalogue, reviews, plans, jurisdictions, history.', () => <PlatformSettings />, platform),
    s('platform-tiers', 'Isolation tiers', 'Configure', 'Each organisation\'s tier and every move to an own schema or a dedicated database.', () => <TierMoves openOrg={id => { setUrlParam('org', id); goto('Access', 'platform-orgs'); }} />, platform),
    s('platform-notify', 'Notifications', 'Configure', 'The COREI Telegram bot, the e-mail service, test sends and every delivery across organisations.', () => <PlatformNotifications />, platform),
    s('platform-signin', 'Sign-in security', 'Configure', 'Two-factor for everyone, developer logins, step-up and recovery codes, sign-in monitor, recovery requests, emergency.', () => <PlatformSignIn />, platform),
    s('platform-log', 'Access log', 'Configure', 'Every developer-team entry into an organisation, with its reason.', () => <PlatformLog />, platform),
    s('permissions', 'Permission map', 'Configure', 'Developer tool: every API action, the permission it needs and whether you can do it here.', () => <PermissionMap />, platform),
  ].filter(Boolean) as Section[];
  const urlPerson = urlParam('person'), urlOrg = urlParam('org');
  return <StageShell view="Access" single sections={sections} groupLabels={{ Overview: 'Me', Work: `This organisation · ${t.name ?? ''}`, Configure: 'Platform · all organisations' }}
    defaultSection={urlOrg && platform ? 'platform-orgs' : urlPerson ? 'members' : platform ? 'platform-orgs' : has('org.members.manage') ? 'members' : 'me'} allPanels={false} />;
}

/* Team, opened at a person when another page asks for one. */
function PersonRoute({ me }: { me: Row }) {
  const [k, setK] = useState<[number, string]>([0, '']);
  useEffect(() => { const on = (e: Event) => setK(x => [x[0] + 1, String((e as CustomEvent).detail ?? '')]); window.addEventListener('corei-open-person', on); return () => window.removeEventListener('corei-open-person', on); }, []);
  return <Team key={k[0]} me={me} initialPerson={k[1] || undefined} />;
}

/* ---------- sign-up (L1, L2, L6, L11) ---------- */

/* 1.40.1: when a session expires every open workspace shows its own sign-in form, and each asked for the sign-up options
 * and the legal links (about 25 requests in one second). They now share one request per path for a minute. */
const publicOnce = new Map<string, { at: number; p: Promise<Row> }>();
function usePublic(path: string): Row | null {
  const [v, setV] = useState<Row | null>(null);
  useEffect(() => {
    let live = true, hit = publicOnce.get(path);
    if (!hit || Date.now() - hit.at > 60_000) {
      hit = { at: Date.now(), p: api(path) };
      publicOnce.set(path, hit);
      hit.p.catch(() => publicOnce.delete(path));
    }
    hit.p.then(r => { if (live) setV(r); }, () => undefined);
    return () => { live = false; };
  }, [path]);
  return v;
}

/* Shown on the sign-in screen: with an invitation link (?invite=CODE) it opens by itself and asks only for the login,
 * name, e-mail and password — the organisation and role come from the invitation. Without one, public sign-up when the
 * platform allows it. After creating the account it signs in and the welcome steps follow. */
export function SignUp({ done }: { done: () => void }) {
  const opts = usePublic(`${A}/signup/options`);
  const code0 = urlParam('invite');
  const [open, setOpen] = useState(!!code0);
  const [f, setF] = useState<Row>({ kind: 'INDIVIDUAL', username: '', display_name: '', password: '', email: '', organisation: '', jurisdiction: 'GLOBAL', base_currency: 'USD', invite_code: code0 });
  const [again, setAgain] = useState(''), [accept, setAccept] = useState(false);
  const [inv, setInv] = useState<Row | null>(null), [invErr, setInvErr] = useState('');
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => { const c = String(f.invite_code ?? '').trim(); if (c.length < 8) { setInv(null); setInvErr(''); return; }
    const t = window.setTimeout(() => void api(`${A}/signup/invite?code=${encodeURIComponent(c)}`).then(r => { setInv(r); setInvErr('');
      setF((x: Row) => ({ ...x, username: r.login || x.username, email: x.email || r.email || '', display_name: x.display_name || r.name || '',
        kind: r.purpose === 'NEW_FIRM' ? 'FIRM' : r.purpose === 'NEW_INDIVIDUAL' ? 'INDIVIDUAL' : x.kind })); }).catch(e => { setInv(null); setInvErr((e as Error).message); }), 300);
    return () => window.clearTimeout(t); }, [f.invite_code]);
  if (!opts || !(opts.public || opts.invite || code0)) return null;
  const legal: Row = opts.legal ?? {}, min = opts.password_min ?? 6;
  const needsAccept = !!(legal.terms_url || legal.privacy_url);
  const joining = !!inv && !inv.asks_for_organisation;
  const submit = async (e: FormEvent) => { e.preventDefault(); setErr('');
    if (f.password !== again) { setErr('The two passwords differ.'); return; }
    setBusy(true);
    try {
      await api(`${A}/signup`, 'POST', { ...f, email: f.email || null, organisation: f.organisation || null, invite_code: f.invite_code || null });
      await api('operator/login', 'POST', { username: f.username, password: f.password });
      try { window.sessionStorage.setItem('corei.welcome', '1'); } catch { /* private mode */ }
      setUrlParam('invite', null); done(); window.dispatchEvent(new Event('corei-session'));
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  return <div className="cfg-signup">{!open ? <button type="button" className="linkish" onClick={() => setOpen(true)}>Create an account{opts.public ? '' : ' (with an invitation)'}</button>
    : <form className="cfg-form acc-form" onSubmit={submit} aria-label="Create an account">
      <h2>{joining ? `Join ${inv!.organisation}` : 'Create an account'}</h2>
      {inv ? <div className="acc-effect ok">{inv.invited_by} invited you to <b>{inv.organisation}</b>{inv.role ? <> as <b>{inv.role}</b></> : inv.access ? <> to {inv.access === 'TRADE' ? 'see and trade' : 'see'} shared accounts</> : null}.
        Valid until {String(inv.expires_at).slice(0, 16).replace('T', ' ')}.</div>
        : <label>Invitation code {opts.public ? '(optional)' : ''}<input value={f.invite_code} onChange={e => setF({ ...f, invite_code: e.target.value.trim() })} />{invErr && <small className="cfg-error">{invErr}</small>}</label>}
      <label>Login<input required pattern="[A-Za-z0-9._@\-]{3,80}" title={opts.login_rule} autoComplete="username" value={f.username} readOnly={!!inv?.login} onChange={e => setF({ ...f, username: e.target.value })} autoFocus={!!inv && !inv.login} />
        <small>{inv?.login ? 'Chosen for you by whoever invited you. You sign in with it.' : `${opts.login_rule}. You sign in with it.`}</small></label>
      <label>Full name<input value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} /></label>
      <label>E-mail (for password resets)<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
      <PasswordFields value={f.password} set={v => setF({ ...f, password: v })} again={again} setAgain={setAgain} min={min} />
      {!joining && <>
        {!inv && <label>I am<select value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}><option value="INDIVIDUAL">an individual</option><option value="FIRM">a firm</option></select></label>}
        {(f.kind === 'FIRM' || inv?.purpose === 'NEW_FIRM') && <label>Firm name<input value={f.organisation} onChange={e => setF({ ...f, organisation: e.target.value })} /></label>}
        <label>Country / jurisdiction<select value={f.jurisdiction} onChange={e => setF({ ...f, jurisdiction: e.target.value })}>{(opts.jurisdictions ?? []).map((j: Row) => <option key={j.code} value={j.code}>{j.name}</option>)}</select></label>
        <label>Base currency<select value={f.base_currency} onChange={e => setF({ ...f, base_currency: e.target.value })}>{['USD', 'EUR', 'GBP', 'INR', 'JPY', 'CHF', 'AUD', 'CAD', 'SGD', 'HKD', 'AED', 'ZAR'].map(c => <option key={c}>{c}</option>)}</select></label></>}
      {needsAccept && <label className="acc-check"><input type="checkbox" required checked={accept} onChange={e => setAccept(e.target.checked)} /> I accept the {legal.terms_url && <a href={legal.terms_url} target="_blank" rel="noreferrer">terms of use</a>}
        {legal.terms_url && legal.privacy_url && ' and the '}{legal.privacy_url && <a href={legal.privacy_url} target="_blank" rel="noreferrer">privacy notice</a>}</label>}
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="cfg-actions"><button className="primary" disabled={busy || (needsAccept && !accept)}>{joining ? `Join ${inv!.organisation}` : 'Create account'}</button>
        <button type="button" onClick={() => { setOpen(false); setUrlParam('invite', null); }}>Back to sign-in</button></div></form>}</div>;
}

/* ---------- forgotten password (L3) and the reset link ---------- */

export function ForgotPassword({ back }: { back: () => void }) {
  const [login, setLogin] = useState(''), [msg, setMsg] = useState(''), [err, setErr] = useState('');
  return <form className="cfg-form acc-form" aria-label="Forgotten password" onSubmit={async e => { e.preventDefault(); setErr('');
    try { setMsg((await api('operator/password/forgot', 'POST', { login })).message); } catch (x) { setErr((x as Error).message); } }}>
    <h2>Forgotten password</h2>
    <label>Your login or e-mail address<input required autoComplete="username" value={login} onChange={e => setLogin(e.target.value)} autoFocus /></label>
    {msg ? <p className="cfg-note" role="status">{msg}</p> : <small className="cfg-note">With an e-mail address on file, a link to choose a new password arrives within a minute (valid one hour). Otherwise your administrator sees the request and resets it.</small>}
    {err && <p role="alert" className="cfg-error">{err}</p>}
    <div className="cfg-actions">{!msg && <button className="primary">Send</button>}<button type="button" onClick={back}>Back to sign-in</button></div></form>;
}

export function ResetWithLink({ token, done }: { token: string; done: () => void }) {
  const [pw, setPw] = useState(''), [again, setAgain] = useState(''), [err, setErr] = useState(''), [ok, setOk] = useState('');
  return <form className="cfg-form acc-form" aria-label="Choose a new password" onSubmit={async e => { e.preventDefault(); setErr('');
    if (pw !== again) { setErr('The two passwords differ.'); return; }
    try { const r = await api('operator/password/reset', 'POST', { token, new_password: pw }); setOk(`Password changed for ${r.username}: sign in with it.`); setUrlParam('reset', null); }
    catch (x) { setErr((x as Error).message); } }}>
    <h2>Choose a new password</h2>
    {ok ? <p className="cfg-note" role="status">{ok}</p> : <PasswordFields value={pw} set={setPw} again={again} setAgain={setAgain} min={6} label="New password" />}
    {err && <p role="alert" className="cfg-error">{err}</p>}
    <div className="cfg-actions">{ok ? <button className="primary" type="button" onClick={done}>Sign in</button> : <button className="primary">Save new password</button>}</div></form>;
}

/* L11: the platform's terms and privacy notice, under the sign-in form. */
export function LegalLinks() {
  const l = usePublic(`${A}/signup/legal`);
  if (!l || !(l.terms_url || l.privacy_url)) return null;
  return <p className="acc-legal">{l.terms_url && <a href={l.terms_url} target="_blank" rel="noreferrer">Terms of use</a>}{l.terms_url && l.privacy_url && ' · '}
    {l.privacy_url && <a href={l.privacy_url} target="_blank" rel="noreferrer">Privacy notice</a>}</p>;
}
