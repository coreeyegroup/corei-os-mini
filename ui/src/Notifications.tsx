/* Notifications and sign-in security screens (1.43.0, DEC-204).
 *
 * Why it exists: each person connects their own Telegram and e-mail and chooses what reaches them; an owner approves a
 * lost-authenticator recovery; the developer sets the COREI bot, the e-mail service and the sign-in floor, and watches
 * delivery and sign-ins. Also the bell inbox, the lost-authenticator form on the sign-in page, and the step-up code.
 * Purpose: MyNotifications, RecoveryRequests, PlatformNotifications, PlatformSignIn, LostAuthenticator (the inbox is in
 * the top bar's bell: TopBar).
 * Must never: show a provider secret or a code after it is sent; offer a platform control to a customer (the server
 * refuses anyway); let Security notifications be switched off.
 * Dependencies: accessKit, qr, StageShell.useData. Consumers: Access (sections), Infrastructure.SignIn.
 * Architectural position: UI.
 */
import { useEffect, useState } from 'react';
import { useData } from './StageShell';
import { useAudience } from './audience';
import { qrSvg } from './qr';
import { Empty, Loading, api, nice, status, useAct, useConfirm, when, type Row } from './accessKit';

const N = 'notifications';
const SEV = ['INFO', 'WARNING', 'CRITICAL'];

/* ---------- My account › Notifications ---------- */

export function MyNotifications() {
  const [d, error, reload] = useData<Row>(`${N}/me`, 0);
  const [accts] = useData<Row>('config/accounts', 0);
  const [msg, err, act] = useAct(reload);
  const [link, setLink] = useState<Row | null>(null), [email, setEmail] = useState(''), [code, setCode] = useState(''), [waiting, setWaiting] = useState('');
  const [p, setP] = useState<Row | null>(null);
  useEffect(() => { if (d && !p) setP(d.prefs); }, [d, p]);
  const aud = useAudience();
  useEffect(() => {   // while a Telegram link is open, look for the new contact every 4 s
    if (!link) return;
    const t = window.setInterval(() => reload(), 4000);
    const stop = window.setTimeout(() => setLink(null), 600_000);
    return () => { window.clearInterval(t); window.clearTimeout(stop); };
  }, [link]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!d || !p) return error ? <p role="alert" className="cfg-error">{error}</p> : <Loading what="notifications" />;
  const tg = (d.contacts as Row[]).filter(c => c.kind === 'TELEGRAM');
  const cats: Row[] = d.catalogue;
  const set = (cat: string, ch: string, v: boolean) => setP({ ...p, categories: { ...p.categories, [cat]: { ...p.categories[cat], [ch]: v } } });
  const save = () => act(() => api(`${N}/me/prefs`, 'PUT', { categories: p.categories, accounts: p.accounts ?? null, quiet: p.quiet ?? null, min_severity: p.min_severity ?? 'INFO' }), 'Saved.');
  return <div className="acc-form" aria-label="My notifications">
    {msg && <p className="cfg-ok" role="status">{msg}</p>}{err && <p role="alert" className="cfg-error">{err}</p>}
    <h3>Where notifications reach you</h3>
    <table className="cfg-table compact"><thead><tr><th>Channel</th><th>Address</th><th>Status</th><th /></tr></thead><tbody>
      {(d.contacts as Row[]).map((c, i) => <tr key={c.id ?? `login${i}`}><td>{c.kind === 'TELEGRAM' ? 'Telegram' : 'E-mail'}</td><td>{c.label && c.kind === 'TELEGRAM' ? c.label : c.address}{c.source === 'login' && <small> · sign-in e-mail</small>}</td>
        <td>{status(c.status)}{c.last_error && <small className="cfg-error"> {c.last_error}</small>}</td>
        <td>{c.id && <button onClick={() => void act(() => api(`${N}/me/contacts/${c.id}`, 'DELETE'), 'Removed.')}>Disconnect</button>}</td></tr>)}
      {!(d.contacts as Row[]).length && <tr><td colSpan={4}><small>No contact yet: connect Telegram or add an e-mail address.</small></td></tr>}
    </tbody></table>
    <div className="acc-inline">
      {d.telegram_ready
        ? <button className="primary" onClick={() => void act(async () => setLink(await api(`${N}/me/telegram/link`, 'POST')), '')}>{tg.length ? 'Connect another Telegram' : 'Connect Telegram'}</button>
        : <small className="cfg-note">Telegram is not available yet: the platform team sets up the COREI bot.</small>}
      <button onClick={() => void act(() => api(`${N}/me/test`, 'POST'), 'Test sent to every connected channel and your inbox.')}>Send test</button>
    </div>
    {link && <div className="ntf-link" role="group" aria-label="Connect Telegram">
      <span dangerouslySetInnerHTML={{ __html: qrSvg(link.url, 3) }} />
      <div><b>Scan with your phone, or open the link, then press Start in Telegram.</b>
        <div><a href={link.url} target="_blank" rel="noreferrer">{link.url}</a></div>
        <small className="cfg-note">The link works once, for 10 minutes, and only for you. This page updates by itself when the bot has your chat.</small></div></div>}
    <div className="acc-inline">
      {d.email_ready ? <>
        <label>Add an e-mail address<input type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="name@example.com" /></label>
        <button disabled={!email} onClick={() => void act(async () => { const r = await api(`${N}/me/email`, 'POST', { address: email }); setWaiting(r.sent_to); setEmail(''); }, 'Code sent: enter it below.')}>Send code</button>
        {waiting && <><label>Code sent to {waiting}<input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={e => setCode(e.target.value)} /></label>
          <button className="primary" disabled={!code} onClick={() => void act(async () => { await api(`${N}/me/email/verify`, 'POST', { code }); setWaiting(''); setCode(''); }, 'Address verified.')}>Verify</button></>}
      </> : <small className="cfg-note">E-mail is not available yet: the platform team sets up the e-mail service.</small>}
    </div>

    <h3>What reaches you</h3>
    <table className="cfg-table compact"><thead><tr><th>Category</th><th>Telegram</th><th>E-mail</th><th /></tr></thead><tbody>
      {cats.filter(c => c.code !== 'PLATFORM' || aud.platform).map(c => <tr key={c.code}><td>{c.label}</td>
        {['TELEGRAM', 'EMAIL'].map(ch => <td key={ch}><input type="checkbox" aria-label={`${c.label} by ${ch}`} disabled={c.mandatory} checked={!!p.categories?.[c.code]?.[ch]} onChange={e => set(c.code, ch, e.target.checked)} /></td>)}
        <td><small>{c.mandatory ? 'always (cannot be turned off)' : ''}</small></td></tr>)}
    </tbody></table>
    <small className="cfg-note">Everything also lands in your inbox (the bell). Critical alerts (kill switch, risk breach, an order whose outcome is unknown) reach every connected channel, even in quiet hours. You receive an account's alerts only while you may see that account.</small>
    <div className="acc-inline">
      <label>At least<select value={p.min_severity ?? 'INFO'} onChange={e => setP({ ...p, min_severity: e.target.value })}>{SEV.map(s => <option key={s} value={s}>{nice(s)}</option>)}</select></label>
      <label className="acc-check"><input type="checkbox" checked={!!p.quiet} onChange={e => setP({ ...p, quiet: e.target.checked ? { from: '22:00', to: '07:00', tz: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata' } : null })} /> Quiet hours</label>
      {p.quiet && <><label>From<input type="time" value={p.quiet.from} onChange={e => setP({ ...p, quiet: { ...p.quiet, from: e.target.value } })} /></label>
        <label>To<input type="time" value={p.quiet.to} onChange={e => setP({ ...p, quiet: { ...p.quiet, to: e.target.value } })} /></label><small>{p.quiet.tz}</small></>}
    </div>
    <div className="acc-inline">
      <label className="acc-check"><input type="checkbox" checked={p.accounts == null} onChange={e => setP({ ...p, accounts: e.target.checked ? null : [] })} /> Every account I can see</label>
      {p.accounts != null && (accts?.items ?? []).map((a: Row) => <label key={a.id}><input type="checkbox" checked={p.accounts.includes(a.id)}
        onChange={e => setP({ ...p, accounts: e.target.checked ? [...p.accounts, a.id] : p.accounts.filter((x: string) => x !== a.id) })} /> {a.code}</label>)}
    </div>
    <div className="cfg-actions"><button className="primary" onClick={() => void save()}>Save choices</button></div>
  </div>;
}

/* ---------- two-factor recovery requests (owner: their organisation; platform: all) ---------- */

export function RecoveryRequests() {
  const [d, error, reload] = useData<Row>(`${N}/recovery`, 30_000);
  const [dialog, ask] = useConfirm(reload);
  if (!d) return error ? <p role="alert" className="cfg-error">{error}</p> : <Loading what="requests" />;
  const items: Row[] = d.items ?? [];
  return <div aria-label="Two-factor recovery requests">{dialog}
    <p className="cfg-note">Someone who lost their authenticator proves it with their password and a code on each connected Telegram and e-mail. Approving removes their two-factor at once and ends their sessions; they set it up again when they sign in. Nobody approves their own request.</p>
    {!items.length ? <Empty text="No recovery requests." /> :
      <table className="cfg-table compact"><thead><tr><th>Asked</th><th>Login</th><th>Organisation</th><th>Proved with</th><th>From</th><th>Status</th><th /></tr></thead><tbody>
        {items.map(r => <tr key={r.id}><td>{when(r.created_at)}</td><td>{r.display_name || r.username} <small>{r.username}</small></td><td>{r.organisation ?? '—'}</td>
          <td>{(r.channels ?? []).map((c: string) => c.toLowerCase()).join(' + ')}</td><td><small>{r.ip ?? '—'}</small></td>
          <td>{status(r.status)}{r.decided_by && <small> by {r.decided_by}</small>}</td>
          <td>{r.status === 'PENDING' && <>
            <button className="primary" onClick={() => ask({ title: `Reset two-factor for ${r.username}`, confirm: 'Approve', danger: true, reason: true,
              effect: <>Their authenticator is removed now and their sessions end. Approve only if you are sure it is them (call them).</>,
              run: (reason: string) => api(`${N}/recovery/${r.id}`, 'POST', { approve: true, reason }) })}>Approve</button>
            <button onClick={() => ask({ title: `Reject recovery for ${r.username}`, confirm: 'Reject', reason: true, effect: <>They are told it was rejected.</>,
              run: (reason: string) => api(`${N}/recovery/${r.id}`, 'POST', { approve: false, reason }) })}>Reject</button></>}</td></tr>)}
      </tbody></table>}
  </div>;
}

/* ---------- Platform › Notifications ---------- */

export function PlatformNotifications() {
  const [d, error, reload] = useData<Row>(`${N}/platform/providers`, 0);
  const [log, , reloadLog] = useData<Row>(`${N}/platform/log`, 30_000);
  const [msg, err, act] = useAct(() => { reload(); reloadLog(); });
  const [tg, setTg] = useState<Row>({}), [mail, setMail] = useState<Row>({}), [token, setToken] = useState(''), [pw, setPw] = useState('');
  const [testTo, setTestTo] = useState(''), [testKind, setTestKind] = useState('EMAIL');
  useEffect(() => { if (d) { setTg({ username: d.TELEGRAM.username ?? '' }); setMail({ host: d.EMAIL.host ?? '', port: d.EMAIL.port ?? 587, user: d.EMAIL.user ?? '', sender: d.EMAIL.sender ?? '', starttls: d.EMAIL.starttls ?? true }); } }, [d]);
  if (!d) return error ? <p role="alert" className="cfg-error">{error}</p> : <Loading what="providers" />;
  return <div className="acc-form" aria-label="Notification providers">
    {msg && <p className="cfg-ok" role="status">{msg}</p>}{err && <p role="alert" className="cfg-error">{err}</p>}
    <h3>Telegram — the COREI bot {d.TELEGRAM.ready ? status('ACTIVE') : status('NOT_SET')}</h3>
    <small className="cfg-note">One bot for the installation. Create it with @BotFather, paste its username and token. People connect their own chat from My account › Notifications (a one-time link); nobody types chat ids. The token is stored encrypted and never shown again.</small>
    <div className="acc-inline">
      <label>Bot username<input value={tg.username ?? ''} onChange={e => setTg({ ...tg, username: e.target.value })} placeholder="CoreiAlertsBot" /></label>
      <label>Bot token{d.TELEGRAM.secret_set && <small> (set — leave empty to keep)</small>}<input type="password" autoComplete="off" value={token} onChange={e => setToken(e.target.value)} /></label>
      <button className="primary" onClick={() => void act(async () => { await api(`${N}/platform/providers/TELEGRAM`, 'PUT', { settings: { username: tg.username, enabled: true }, ...(token ? { secret: token } : {}) }); setToken(''); }, 'Telegram bot saved.')}>Save</button>
    </div>
    <h3>E-mail service {d.EMAIL.ready ? status('ACTIVE') : status('NOT_SET')}{d.EMAIL.env_fallback && <small> (server settings in use)</small>}</h3>
    <small className="cfg-note">Your own mail server or a sending service's SMTP (Amazon SES, Postmark, SendGrid…). Port 587 with STARTTLS, or 465. The sending domain needs SPF, DKIM and DMARC records so mail is not marked as spam.</small>
    <div className="acc-inline">
      <label>Server<input value={mail.host ?? ''} onChange={e => setMail({ ...mail, host: e.target.value })} placeholder="email-smtp.ap-south-1.amazonaws.com" /></label>
      <label>Port<input type="number" value={mail.port ?? 587} onChange={e => setMail({ ...mail, port: Number(e.target.value) })} /></label>
      <label>User<input value={mail.user ?? ''} onChange={e => setMail({ ...mail, user: e.target.value })} /></label>
      <label>Password{d.EMAIL.secret_set && <small> (set)</small>}<input type="password" autoComplete="off" value={pw} onChange={e => setPw(e.target.value)} /></label>
      <label>From<input value={mail.sender ?? ''} onChange={e => setMail({ ...mail, sender: e.target.value })} placeholder="COREI <alerts@coreeye.in>" /></label>
      <label className="acc-check"><input type="checkbox" checked={!!mail.starttls} onChange={e => setMail({ ...mail, starttls: e.target.checked })} /> STARTTLS</label>
      <button className="primary" onClick={() => void act(async () => { await api(`${N}/platform/providers/EMAIL`, 'PUT', { settings: { ...mail, enabled: true }, ...(pw ? { secret: pw } : {}) }); setPw(''); }, 'E-mail service saved.')}>Save</button>
    </div>
    <div className="acc-inline"><label>Send a test now<select value={testKind} onChange={e => setTestKind(e.target.value)}><option value="EMAIL">E-mail to</option><option value="TELEGRAM">Telegram chat id</option></select></label>
      <input aria-label="Test recipient" value={testTo} onChange={e => setTestTo(e.target.value)} /><button disabled={!testTo} onClick={() => void act(() => api(`${N}/platform/test`, 'POST', { kind: testKind, to: testTo }), 'Sent.')}>Send test</button></div>
    <h3>Deliveries (every organisation)</h3>
    {!(log?.items ?? []).length ? <Empty text="Nothing sent yet." /> :
      <table className="cfg-table compact"><thead><tr><th>Time</th><th>Login</th><th>Organisation</th><th>Category</th><th>Title</th><th>Channel</th><th>Status</th><th>Error</th></tr></thead><tbody>
        {(log!.items as Row[]).map(r => <tr key={r.id}><td>{when(r.created_at)}</td><td>{r.username}</td><td>{r.organisation ?? '—'}</td><td>{nice(r.category)}</td><td>{r.title}</td>
          <td>{nice(r.channel)}</td><td>{status(r.status)}{r.attempts > 1 && <small> ×{r.attempts}</small>}</td><td><small>{r.last_error ?? ''}</small></td></tr>)}
      </tbody></table>}
  </div>;
}

/* ---------- Platform › Sign-in security ---------- */

export function PlatformSignIn() {
  const [d, error, reload] = useData<Row>(`${N}/platform/signin`, 60_000);
  const [msg, err, act] = useAct(reload);
  const [dialog, ask] = useConfirm(reload);
  const [p, setP] = useState<Row | null>(null);
  useEffect(() => { if (d) setP(d.policy); }, [d]);
  if (!d || !p) return error ? <p role="alert" className="cfg-error">{error}</p> : <Loading what="sign-in security" />;
  const m = d.monitor;
  return <div className="acc-form" aria-label="Sign-in security">{dialog}
    {msg && <p className="cfg-ok" role="status">{msg}</p>}{err && <p role="alert" className="cfg-error">{err}</p>}
    <h3>Rules for every organisation</h3>
    <div className="acc-inline">
      <label>Two-factor (authenticator key) at least<select value={p.mfa_floor} onChange={e => setP({ ...p, mfa_floor: e.target.value })}>
        <option value="ALL">Everyone</option><option value="PRIVILEGED">Privileged roles</option><option value="OFF">Off (organisations decide)</option></select></label>
      <label className="acc-check"><input type="checkbox" checked={!!p.platform_always} onChange={e => setP({ ...p, platform_always: e.target.checked })} /> Developer logins always</label>
      <label>Days a new person may wait<input type="number" min={0} max={90} value={p.grace_days} onChange={e => setP({ ...p, grace_days: Number(e.target.value) })} /></label>
    </div>
    <div className="acc-inline">
      <label className="acc-check"><input type="checkbox" checked={!!p.stepup_channel_codes} onChange={e => setP({ ...p, stepup_channel_codes: e.target.checked })} /> Step-up codes by Telegram or e-mail (only for people without an authenticator)</label>
      <label className="acc-check"><input type="checkbox" checked={!!p.recovery_all_channels} onChange={e => setP({ ...p, recovery_all_channels: e.target.checked })} /> Recovery needs a code on every connected channel</label>
      <label>Code valid (min)<input type="number" min={2} max={15} value={p.code_minutes} onChange={e => setP({ ...p, code_minutes: Number(e.target.value) })} /></label>
      <label>E-mail code (min)<input type="number" min={2} max={30} value={p.email_code_minutes} onChange={e => setP({ ...p, email_code_minutes: Number(e.target.value) })} /></label>
      <button className="primary" onClick={() => void act(() => api(`${N}/platform/signin`, 'PUT', { patch: p }), 'Saved: applies to every organisation now.')}>Save</button>
    </div>
    <small className="cfg-note">E-mail and Telegram codes are never accepted at sign-in: the authenticator is. They confirm sensitive actions (step-up) and prove a lost authenticator, which an owner or the platform team then resets. An organisation can be stricter than these rules, never weaker. Option kept open (not on): limiting sign-in to allowed networks for the whole installation, or putting COREI behind a VPN or access proxy.</small>
    <h3>Last {m.hours} h</h3>
    <div className="acc-inline">{Object.entries(m.counts as Row).map(([k, v]) => <span key={k}><small>{nice(k)}</small> <b>{String(v)}</b></span>)}{!Object.keys(m.counts).length && <small>Nothing yet.</small>}</div>
    <table className="cfg-table compact"><thead><tr><th>Time</th><th>Login</th><th>What</th><th>Detail</th></tr></thead><tbody>
      {(m.recent as Row[]).slice(0, 50).map((r, i) => <tr key={i}><td>{when(r.occurred_at)}</td><td>{r.actor}</td><td>{nice(r.action)}</td><td><small>{r.reason || (r.after_state ? JSON.stringify(r.after_state).slice(0, 120) : '')}</small></td></tr>)}
    </tbody></table>
    <h3>Logins without two-factor ({(m.without_two_factor as Row[]).length})</h3>
    <p><small>{(m.without_two_factor as Row[]).map(u => u.username + ((u.platform_roles ?? []).length ? ' (developer)' : '')).join(' · ') || 'None.'}</small></p>
    {(m.locked as Row[]).length > 0 && <p className="cfg-error-text">Locked now: {(m.locked as Row[]).map(u => u.username).join(', ')}</p>}
    <h3>Two-factor recovery requests</h3>
    <RecoveryRequests />
    <h3>Emergency</h3>
    <button className="danger" onClick={() => ask({ title: 'End every session', confirm: 'End all sessions', danger: true, reason: true,
      effect: <>Everyone except you is signed out now, in every organisation.</>, run: (reason: string) => api(`${N}/platform/end-sessions`, 'POST', { approve: true, reason }) })}>End every session</button>
  </div>;
}

/* ---------- lost authenticator (sign-in page) ---------- */

export function LostAuthenticator({ back }: { back: () => void }) {
  const [username, setUsername] = useState(''), [password, setPassword] = useState(''), [sent, setSent] = useState<string[] | null>(null);
  const [codes, setCodes] = useState<Row>({}), [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const chans = (sent ?? []).map(s => s.startsWith('telegram') ? 'TELEGRAM' : 'EMAIL');
  return <form className="cfg-form acc-form" aria-label="Lost authenticator" onSubmit={async e => { e.preventDefault(); setErr('');
    try {
      if (sent === null) { const r = await api('operator/recovery/start', 'POST', { username, password }); setSent(r.sent ?? []); setMsg(r.message); }
      else { const r = await api('operator/recovery/submit', 'POST', { username, password, codes }); setMsg(r.message); setSent(['done']); }
    } catch (x) { setErr((x as Error).message); } }}>
    <h2>Lost your authenticator?</h2>
    {sent?.[0] === 'done' ? <p className="cfg-note" role="status">{msg}</p> : <>
      <label>Login<input required autoComplete="username" value={username} onChange={e => setUsername(e.target.value)} disabled={sent !== null} /></label>
      <label>Password<input required type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} disabled={sent !== null} /></label>
      {sent !== null && <p className="cfg-note" role="status">{msg}{sent.length > 0 && ` Sent to: ${sent.join(', ')}.`}</p>}
      {chans.map(c => <label key={c}>Code from {c === 'TELEGRAM' ? 'Telegram' : 'e-mail'}<input required inputMode="numeric" autoComplete="one-time-code" value={codes[c] ?? ''} onChange={e => setCodes({ ...codes, [c]: e.target.value })} /></label>)}
      {sent === null && <small className="cfg-note">Codes go to your connected Telegram and e-mail. Then your organisation's owner or the platform team approves the reset, and you set up the authenticator again. Recovery codes from set-up also work at sign-in.</small>}
    </>}
    {err && <p role="alert" className="cfg-error">{err}</p>}
    <div className="cfg-actions">{sent?.[0] !== 'done' && (sent === null || chans.length > 0) && <button className="primary">{sent === null ? 'Send codes' : 'Send request'}</button>}
      <button type="button" onClick={back}>Back to sign-in</button></div></form>;
}
