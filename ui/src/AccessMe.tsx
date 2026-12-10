/* My account (1.38.0, DEC-190; gaps M1–M12): who I am, my profile, password and two-factor sign-in (with a QR code),
 * my devices and sign-in history, my organisations and roles, what I can do, and access others shared with me.
 * Must never: show the two-factor key or recovery codes after their step closes; sign out another person's session. */
import { useMemo, useState } from 'react';
import { goto } from './nav';
import { Msg, useData } from './StageShell';
import { qrSvg } from './qr';
import { A, Copy, DangerZone, DetailHeader, Dialog, Empty, Loading, PasswordFields, Tabs, api, downloadCsv, kind, kindWord, nice, status, tag, useAct, useConfirm, useMe, when, type Row } from './accessKit';

export async function switchOrganisation(id: string, reason = '', emergency = false) {
  await api(`${A}/switch`, 'POST', { tenant_id: id, reason, emergency });
  window.location.reload();
}

export function PasswordDialog({ onClose, min = 6 }: { onClose: () => void; min?: number }) {
  const [cur, setCur] = useState(''), [pw, setPw] = useState(''), [again, setAgain] = useState('');
  const [err, msg, act] = useAct();
  return <Dialog title="Change password" onClose={onClose}>
    <form className="acc-form" onSubmit={e => { e.preventDefault(); if (pw !== again) return;
      void act(() => api('operator/password', 'POST', { current_password: cur, new_password: pw }), 'Password changed. Your other sessions were signed out.'); }}>
      <label>Current password<input type="password" autoComplete="current-password" required value={cur} onChange={e => setCur(e.target.value)} autoFocus /></label>
      <PasswordFields value={pw} set={setPw} again={again} setAgain={setAgain} min={min} label="New password" />
      <Msg error={err} notice={msg} />
      <div className="acc-actions"><button type="button" onClick={onClose}>Close</button><button className="primary" disabled={!!msg || pw !== again}>Change password</button></div>
    </form></Dialog>;
}

const APPS = ['Google Authenticator', 'Microsoft Authenticator', 'Authy', '1Password', 'Bitwarden', 'Apple Passwords (iOS 18+)'];

function Recovery({ codes, done }: { codes: string[]; done: () => void }) {
  return <div className="acc-form" aria-label="Recovery codes">
    <div className="acc-effect ok">Save these 10 recovery codes (a password manager, or printed). Each signs you in once if you lose your phone. They are not shown again.</div>
    <pre className="cfg-codes acc-codes">{codes.join('\n')}</pre>
    <div className="acc-actions"><Copy text={codes.join('\n')} label="Copy codes" />
      <button type="button" onClick={() => downloadCsv('corei-recovery-codes.csv', ['recovery code'], codes.map(c => [c]))}>Download</button>
      <button className="primary" onClick={done}>I saved them</button></div></div>;
}

/* M1–M3: set up with a QR code; when on: recovery codes left, new codes, move to a new phone, turn off. */
export function TwoFactorPanel({ required, done }: { required?: boolean; done: () => void }) {
  const [st, , reload] = useData<Row>('operator/mfa/status', 0);
  const [step, setStep] = useState<'intro' | 'scan' | 'codes' | 'manage'>('intro');
  const [setup, setSetup] = useState<Row | null>(null), [code, setCode] = useState(''), [password, setPassword] = useState('');
  const [codes, setCodes] = useState<string[] | null>(null), [mode, setMode] = useState<'' | 'new-codes' | 'off'>('');
  const [err, , act] = useAct();
  if (!st) return <Loading />;
  if (codes) return <Recovery codes={codes} done={() => { setCodes(null); reload(); done(); }} />;
  if (st.enabled && step !== 'scan') return <div className="acc-form">
    <table className="cfg-table acc-table"><tbody>
      <tr><th>Two-factor sign-in</th><td>{status('ACTIVE')} since {when(st.since)}</td></tr>
      <tr><th>Recovery codes left</th><td>{st.recovery_codes_left} of 10{st.recovery_codes_left <= 3 ? ' — make new ones' : ''}</td></tr></tbody></table>
    {!mode && <div className="acc-actions"><button onClick={() => setMode('new-codes')}>New recovery codes</button>
      <button onClick={() => setMode('off')}>Move to a new phone</button>{!required && <button className="danger" onClick={() => setMode('off')}>Turn off</button>}</div>}
    {mode && <form className="acc-form" onSubmit={e => { e.preventDefault(); void act(async () => {
      if (mode === 'new-codes') setCodes((await api('operator/mfa/recovery-codes', 'POST', { password, code })).recovery_codes);
      else { await api('operator/mfa/disable', 'POST', { password, code }); setStep('intro'); setMode(''); reload(); }
    }, 'Done.'); }}>
      <div className="acc-effect">{mode === 'new-codes' ? 'Ten new codes replace the old ones (the old ones stop working).'
        : 'Two-factor sign-in is turned off; set it up again on the new phone straight after.'}{required ? ' Your organisation requires it: you will be asked to set it up at once.' : ''}</div>
      <label>Your password<input type="password" required autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} autoFocus /></label>
      <label>Code from the app (or a recovery code)<input required inputMode="numeric" autoComplete="one-time-code" value={code} onChange={e => setCode(e.target.value)} /></label>
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={() => setMode('')}>Cancel</button><button className="primary">{mode === 'new-codes' ? 'Make new codes' : 'Turn off'}</button></div></form>}
  </div>;
  if (step === 'intro' || !setup) return <div className="acc-form">
    <div className="acc-effect">{required ? <b>Your organisation requires two-factor sign-in. </b> : null}
      You need an authenticator app on your phone, for example {APPS.join(', ')}. After a password, COREI asks for the app's 6-digit code at sign-in and before sensitive actions.
      <ol className="acc-ol"><li>Open the app and choose “add account” / “scan a QR code”.</li><li>Scan the code shown next (or type the key).</li><li>Enter the 6-digit code the app shows.</li><li>Save your 10 recovery codes.</li></ol></div>
    {err && <p role="alert" className="cfg-error">{err}</p>}
    <div className="acc-actions"><button className="primary" onClick={() => void act(async () => { setSetup(await api('operator/mfa/start', 'POST')); setStep('scan'); }, '')}>Show the QR code</button></div></div>;
  return <form className="acc-form" onSubmit={e => { e.preventDefault(); void act(async () => setCodes((await api('operator/mfa/confirm', 'POST', { code })).recovery_codes), ''); }}>
    <div className="acc-qr-row"><div className="acc-qr" aria-label="QR code for your authenticator app" dangerouslySetInnerHTML={{ __html: qrSvg(setup.uri, 4) }} />
      <div className="acc-form"><small>Cannot scan? Type this key in the app (time-based, 6 digits, 30 seconds):</small>
        <code className="acc-secret" aria-label="Authenticator key">{String(setup.secret).replace(/(.{4})/g, '$1 ').trim()}</code>
        <span className="acc-actions"><Copy text={setup.secret} label="Copy key" /><a href={setup.uri}>Open in the app (on this phone)</a></span></div></div>
    <label>6-digit code from the app<input required inputMode="numeric" pattern="[0-9 ]{6,8}" autoComplete="one-time-code" value={code} onChange={e => setCode(e.target.value)} autoFocus /></label>
    {err && <p role="alert" className="cfg-error">{err}</p>}
    <div className="acc-actions"><button type="button" onClick={() => setStep('intro')}>Back</button><button className="primary">Turn on</button></div></form>;
}

function ProfileDialog({ me, onClose, done }: { me: Row; onClose: () => void; done: () => void }) {
  const [f, setF] = useState({ display_name: me.display_name ?? '', email: me.email ?? '', phone: me.phone ?? '' });
  const [err, msg, act] = useAct(done);
  return <Dialog title="Edit my profile" onClose={onClose}><form className="acc-form" onSubmit={e => { e.preventDefault(); void act(() => api(`${A}/me/profile`, 'PUT', f), 'Saved.'); }}>
    <label>Full name<input required value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} autoFocus /></label>
    <label>E-mail (for invitations, password resets and sign-in alerts)<input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></label>
    <label>Phone<input type="tel" value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></label>
    <small className="cfg-note">Time zone, date format and language are workstation settings (Settings › Time &amp; region).</small>
    <Msg error={err} notice={msg} />
    <div className="acc-actions"><button type="button" onClick={onClose}>Close</button><button className="primary">Save</button></div></form></Dialog>;
}

function identity(me: Row): string {
  const t = me.tenant ?? {}, owner = (me.grants ?? []).some((g: Row) => g.role_code === 'OWNER' && g.status === 'ACTIVE');
  if ((me.platform_roles ?? []).length) return `Developer · Platform ${(me.platform_roles ?? []).map((r: string) => nice(r.replace('PLATFORM_', '')).toLowerCase()).join(', ')} — every access and control`;
  if (t.kind === 'INDIVIDUAL') return owner ? 'Individual · owner of your personal organisation' : 'Individual';
  return owner ? `Firm owner · ${t.name}` : `Firm member · ${t.name}`;
}

export default function MyAccount() {
  const [me, reload] = useMe();
  const [prof, , reloadProf] = useData<Row>(`${A}/me/profile`, 0);
  const [cat] = useData<Row>(`${A}/catalogue`, 0);
  const [roles] = useData<Row>(`${A}/roles`, 0);
  const [settings] = useData<Row>(`${A}/settings`, 0);
  const [tab, setTab] = useState('security');
  const [sessions, , reloadSessions] = useData<Row>(tab === 'devices' ? `${A}/me/sessions` : null, 30_000);
  const [history] = useData<Row>(tab === 'history' ? `${A}/me/history` : null, 60_000);
  const [shared, , reloadShared] = useData<Row>(`${A}/me/shared`, 120_000);
  const [pw, setPw] = useState(false), [tf, setTf] = useState(false), [edit, setEdit] = useState(false), [q, setQ] = useState('');
  const [confirm, ask] = useConfirm(() => { reload(); reloadSessions(); reloadShared(); });
  const names: Record<string, Row> = useMemo(() => Object.fromEntries((roles?.items ?? []).map((r: Row) => [r.code, r])), [roles]);
  const perms = useMemo(() => {
    const out: [string, string, string][] = [];
    for (const p of (cat?.permissions ?? []) as Row[]) if ((me?.permissions ?? []).includes(p.code)) out.push([cat?.groups?.[p.group] ?? p.group, p.label, p.code]);
    return out.filter(r => !q || r.join(' ').toLowerCase().includes(q.toLowerCase()));
  }, [cat, me, q]);
  if (!me) return <Loading what="your account" />;
  const acc: Row = me.account ?? {}, p: Row = prof ?? {};
  const name = acc.display_name && acc.display_name !== me.username ? acc.display_name : me.username;
  const grants: Row[] = [...(me.grants ?? [])].sort((a, b) => (a.role_code === 'OWNER' ? -1 : b.role_code === 'OWNER' ? 1 : 0));
  const main = grants.filter(g => names[g.role_code]?.kind !== 'LEGACY'), classic = grants.filter(g => names[g.role_code]?.kind === 'LEGACY');
  const owner = grants.some(g => g.role_code === 'OWNER');
  const eff: Row = settings?.effective ?? {};
  const roleRow = (g: Row) => <tr key={g.id}><td><b>{names[g.role_code]?.name ?? nice(g.role_code)}</b></td><td>{names[g.role_code]?.summary ?? ''}</td>
    <td>{g.scope_kind === 'TENANT' ? 'All accounts' : `${g.scope_ids?.length ?? 0} account(s)`}</td><td>{g.ends_at ? when(g.ends_at) : 'No end date'}</td></tr>;
  return <div className="acc-page">
    <DetailHeader title={name} sub={<>{name !== me.username ? <>{me.username} · </> : null}{identity(me)}{p.email ? ` · ${p.email}` : ''}</>}
      pills={<>{acc.two_factor ? tag('Two-factor on', 'ok') : tag('Two-factor off', 'warn')}{kind(me.tenant?.kind)}{me.via_platform && tag('Entered as platform', 'warn')}</>}
      actions={<><button className="primary" onClick={() => setEdit(true)}>Edit profile</button><button onClick={() => setPw(true)}>Change password</button>
        <button onClick={() => setTf(true)}>{acc.two_factor ? 'Two-factor sign-in' : 'Set up two-factor'}</button></>} />
    {!acc.two_factor && ((me.platform_roles ?? []).length > 0 || owner) && <p className="cfg-error" role="alert">This login can do everything here: turn on two-factor sign-in.</p>}
    <Tabs tabs={[['security', 'Profile & security'], ['devices', 'Devices'], ['history', 'Sign-in history'], ['roles', 'Organisations & roles'], ['can', 'What I can do'],
      ...((shared?.items ?? []).length ? [['shared', `Shared with me (${shared!.items.length})`] as [string, string]] : [])]} value={tab} set={setTab} />
    {tab === 'security' && <table className="cfg-table acc-table acc-kv"><tbody>
      <tr><th>Full name</th><td>{acc.display_name || '–'}</td><td><button className="linkish" onClick={() => setEdit(true)}>Edit</button></td></tr>
      <tr><th>E-mail</th><td>{p.email || 'Not set — needed for password resets by e-mail and sign-in alerts'}</td><td><button className="linkish" onClick={() => setEdit(true)}>Edit</button></td></tr>
      <tr><th>Phone</th><td>{p.phone || '–'}</td><td><button className="linkish" onClick={() => setEdit(true)}>Edit</button></td></tr>
      <tr><th>Password</th><td>{acc.must_change_password ? 'Temporary: change it now' : `Changed ${when(p.password_changed_at, 'before 1.38.0')}`}{eff.password_expiry_days ? ` · expires every ${eff.password_expiry_days} days` : ''}</td>
        <td><button className="linkish" onClick={() => setPw(true)}>Change</button></td></tr>
      <tr><th>Two-factor sign-in</th><td>{acc.two_factor ? 'On (authenticator app)' : 'Off'}{eff.mfa_mode && eff.mfa_mode !== 'OFF' ? ` · your organisation requires it for ${eff.mfa_mode === 'ALL' ? 'everyone' : 'administrators and approvers'}` : ''}</td>
        <td><button className="linkish" onClick={() => setTf(true)}>{acc.two_factor ? 'Manage' : 'Set up'}</button></td></tr>
      <tr><th>Passkeys and security keys</th><td>Not available in this version (planned: WebAuthn sign-in)</td><td /></tr>
      <tr><th>Sign-in alerts</th><td>{eff.sign_in_alerts ? `On: an e-mail${p.email ? '' : ' (add an e-mail address)'} when you sign in from a new device` : 'Off (an administrator turns them on under Settings › Security)'}</td><td /></tr>
      <tr><th>Last sign-in</th><td>{when(acc.last_sign_in, 'Never')}</td><td /></tr>
      <tr><th>Active sessions</th><td>{acc.sessions?.active ?? 0}{acc.sessions?.last_seen ? ` · last seen ${when(acc.sessions.last_seen)}` : ''}</td><td><button className="linkish" onClick={() => setTab('devices')}>Devices</button></td></tr>
      <tr><th>Automation keys</th><td>Keys for your own scripts and integrations</td><td><button className="linkish" onClick={() => goto('Configuration', 'integrations')}>Setup › Integrations</button></td></tr>
    </tbody></table>}
    {tab === 'devices' && (!sessions ? <Loading what="devices" /> : <table className="cfg-table acc-table"><thead><tr><th>Device</th><th>Address</th><th>Signed in</th><th>Last seen</th><th>Ends</th><th /></tr></thead>
      <tbody>{(sessions.items ?? []).map((s: Row) => <tr key={s.id}><td><b>{s.device}</b>{s.current && <> {tag('This device', 'ok')}</>}</td><td>{s.ip || '–'}</td><td>{when(s.started)}</td><td>{when(s.last_seen)}</td><td>{when(s.expires)}</td>
        <td className="acc-actions">{!s.current && <button onClick={() => ask({ title: `Sign out ${s.device}`, confirm: 'Sign out', reason: false, effect: <>That session ends now; whoever uses it must sign in again.</>,
          run: () => api(`${A}/me/sessions/${s.id}`, 'DELETE') })}>Sign out</button>}</td></tr>)}</tbody></table>)}
    {tab === 'devices' && me.membership_id && (sessions?.items ?? []).length > 1 && <div className="acc-actions"><button onClick={() => ask({ title: 'Sign out everywhere', confirm: 'Sign out everywhere', danger: true,
      effect: <>Every session ends, this one included; you sign in again.</>, run: reason => api(`${A}/people/${me.membership_id}/end-sessions`, 'POST', { reason }) })}>Sign out everywhere</button></div>}
    {tab === 'history' && (!history ? <Loading what="history" /> : !(history.items ?? []).length ? <Empty text="No sign-in recorded yet." /> :
      <table className="cfg-table acc-table"><thead><tr><th>When</th><th>What</th><th>Address</th><th>Device</th><th>By</th><th>Note</th></tr></thead>
        <tbody>{history.items.map((h: Row, i: number) => <tr key={i} className={/FAILED|BLOCKED/.test(h.action) ? 'acc-bad' : ''}><td>{when(h.at)}</td><td>{SIGN[h.action] ?? nice(h.action)}</td>
          <td>{h.ip || '–'}</td><td>{h.device || '–'}</td><td>{h.by}</td><td><small>{h.note}</small></td></tr>)}</tbody></table>)}
    {tab === 'roles' && <>
      <table className="cfg-table acc-table"><thead><tr><th>Organisation</th><th>Kind</th><th>I am</th><th /></tr></thead>
        <tbody>{(me.organisations ?? []).map((o: Row) => <tr key={o.id}><td><b>{o.name}</b></td><td>{kind(o.kind)}</td><td>{o.membership === 'OWNER' ? 'Owner' : nice(o.membership)}</td>
          <td className="acc-actions">{o.id === me.tenant?.id ? tag('Current', 'ok') : <button onClick={() => void switchOrganisation(o.id)}>Switch</button>}</td></tr>)}</tbody></table>
      <h4 className="acc-h">My roles in {me.tenant?.name}</h4>
      {!main.length && !classic.length && !(me.platform_roles ?? []).length ? <Empty text="No role yet: ask your administrator." /> :
        <table className="cfg-table acc-table"><thead><tr><th>Role</th><th>What it is for</th><th>Accounts</th><th>Until</th></tr></thead>
          <tbody>{(me.platform_roles ?? []).map((r: string) => <tr key={r}><td><b>{(cat?.platform_roles ?? []).find((x: Row) => x.code === r)?.name ?? nice(r)}</b></td>
            <td>{(cat?.platform_roles ?? []).find((x: Row) => x.code === r)?.description ?? 'Developer team role'}</td><td>Every organisation</td><td>No end date</td></tr>)}
            {main.map(roleRow)}</tbody></table>}
      {classic.length > 0 && <details><summary>Classic roles from before organisations ({classic.length}){owner ? ' — not needed while you are Owner' : ''}</summary>
        <table className="cfg-table acc-table"><tbody>{classic.map(roleRow)}</tbody></table>
        {owner && <div className="acc-actions"><button onClick={() => ask({ title: 'Drop my classic roles', confirm: 'Drop classic roles', danger: true,
          effect: <>Your classic roles ({classic.map(g => names[g.role_code]?.name ?? g.role_code).join(', ')}) end. The Owner role keeps every permission in this organisation.</>,
          run: reason => api(`${A}/me/drop-classic-roles`, 'POST', { reason }) })}>Drop classic roles</button></div>}</details>}</>}
    {tab === 'can' && <><div className="acc-filters"><input type="search" aria-label="Find a permission" placeholder={`Find among ${(me.permissions ?? []).length} permissions`} value={q} onChange={e => setQ(e.target.value)} /></div>
      <table className="cfg-table acc-table"><thead><tr><th>Area</th><th>I can</th><th>Code</th></tr></thead>
        <tbody>{perms.map(([g, l, c]) => <tr key={c}><td>{g}</td><td>{l}</td><td><small><code>{c}</code></small></td></tr>)}</tbody></table></>}
    {tab === 'shared' && <table className="cfg-table acc-table"><thead><tr><th>Organisation</th><th>Access</th><th>Accounts</th><th>Given by</th><th>Until</th><th /></tr></thead>
      <tbody>{(shared?.items ?? []).map((g: Row) => <tr key={g.id}><td><b>{g.organisation}</b></td><td>{g.access}</td><td>{g.accounts}</td><td>{g.proposed_by}</td><td>{g.ends_at ? when(g.ends_at) : 'No end date'}</td>
        <td className="acc-actions"><button onClick={() => void switchOrganisation(g.tenant_id)}>Open</button><button onClick={() => ask({ title: `Decline access to ${g.organisation}`, confirm: 'Decline', danger: true, reason: false,
          effect: <>You no longer see{g.access === 'Trade' ? ' or trade' : ''} these accounts; the owner is told.</>, run: () => api(`${A}/me/shared/${g.id}/decline`, 'POST') })}>Decline</button></td></tr>)}</tbody></table>}
    <DangerZone items={[me.membership_id && [<>Sign out of every device, this one included.</>, <button className="danger" onClick={() => ask({ title: 'Sign out everywhere', confirm: 'Sign out everywhere', danger: true,
      effect: <>Every session ends, this one included.</>, run: reason => api(`${A}/people/${me.membership_id}/end-sessions`, 'POST', { reason }) })}>Sign out everywhere</button>]]} />
    {pw && <PasswordDialog onClose={() => { setPw(false); reload(); reloadProf(); }} />}
    {tf && <Dialog title="Two-factor sign-in" onClose={() => { setTf(false); reload(); }} wide><TwoFactorPanel required={eff.mfa_mode === 'ALL'} done={() => { setTf(false); reload(); }} /></Dialog>}
    {edit && prof && <ProfileDialog me={{ ...p, display_name: acc.display_name }} onClose={() => setEdit(false)} done={() => { reload(); reloadProf(); }} />}
    {confirm}
  </div>;
}

export const SIGN: Record<string, string> = { SIGN_IN: 'Signed in', SIGN_IN_FAILED: 'Failed sign-in', SIGN_IN_BLOCKED: 'Sign-in blocked (address)', CHANGE_PASSWORD: 'Changed password',
  RESET_PASSWORD: 'Password reset', PASSWORD_FORGOTTEN: 'Asked for a password reset', MFA_ENABLED: 'Turned on two-factor', MFA_DISABLED: 'Turned off two-factor',
  MFA_RESET: 'Two-factor reset by an administrator', MFA_RECOVERY_CODES: 'New recovery codes', LOCK: 'Login locked', UNLOCK: 'Login unlocked',
  END_SESSIONS: 'Signed out everywhere', END_SESSION: 'Signed out one device', REAUTH_FAILED: 'Failed confirmation' };

export { kindWord };
