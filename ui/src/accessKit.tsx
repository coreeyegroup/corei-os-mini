/* Access kit (1.38.0, DEC-190): the pieces every Access page shares, so they look and behave the same (gaps X3–X10).
 * Why: before 1.38.0 each page drew its own header, status words, dates and destructive buttons; the gap list found
 * three header layouts, two words for one status, dates without a time zone and Remove next to Edit.
 * What: Dialog (the window standard), useConfirm (effect in words, reason, typed name), useAct, DetailHeader (breadcrumb,
 * title, pills, actions — one layout for My account, a person and an organisation), DangerZone, Stats, Tabs, Empty,
 * Loading, status and kind pills, dates with their time zone, currency and time-zone lists, sortable tables, CSV
 * download, copy to clipboard, useBackToList (the side list returns a detail page to its list).
 * Must never: show a secret after its dialog closes; run an audited change without its reason; use browser pop-ups. */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { api } from './Configuration';
import { fmtTime } from './userSettings';
import { useData, type Row } from './StageShell';
import { goto } from './nav';

export const A = 'access';
export type { Row };

export function useAct(reload?: () => void): [string, string, (f: () => Promise<unknown>, ok: string) => Promise<boolean>, () => void] {
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  return [err, msg, async (f, ok) => { setErr(''); setMsg(''); try { await f(); setMsg(ok); reload?.(); return true; } catch (e) { setErr((e as Error).message); return false; } },
    () => { setErr(''); setMsg(''); }];
}

export function useMe(): [Row | null, () => void] {
  const [me, , reload] = useMeData();
  return [me, reload];
}
/* 1.40.0: the same, with whether the server failed to answer (audience.ts treats an older server as "show everything"). */
export function useMeOrError(): [Row | null, string] {
  const [me, err] = useMeData();
  return [me, err];
}
/* Read again after signing in or out, switching organisation, or saving the organisation's settings ("corei-me"). */
function useMeData() {
  const r = useData<Row>(`${A}/me`, 60_000);
  const reload = r[2];
  useEffect(() => { const on = () => reload(); for (const e of ['corei-session', 'corei-me']) window.addEventListener(e, on);
    return () => { for (const e of ['corei-session', 'corei-me']) window.removeEventListener(e, on); }; }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  return r;
}

/* A modal in the workstation's one window standard (windows.css). */
export function Dialog({ title, children, onClose, wide }: { title: string; children: ReactNode; onClose: () => void; wide?: boolean }) {
  return <div className="win-modal" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div className={`fw win-dialog${wide ? ' wide' : ''}`} role="dialog" aria-modal="true" aria-label={title} onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } }}>
      <div className="fw-title"><span className="fw-caption"><strong>{title}</strong></span>
        <button type="button" title="Close (Esc)" aria-label="Close window" onClick={onClose}>✕</button></div>
      <div className="fw-body">{children}</div>
    </div></div>;
}

export type Ask = { title: string; effect: ReactNode; confirm: string; danger?: boolean; reason?: boolean; typeName?: string; extra?: (set: (k: string, v: unknown) => void, v: Row) => ReactNode;
  run: (reason: string, extra: Row) => Promise<unknown> };
/* A confirmation with its effect in words and, where audited, a required reason; optionally a typed name and extra fields. */
export function useConfirm(done?: () => void): [ReactNode, (a: Ask) => void] {
  const [ask, setAsk] = useState<Ask | null>(null);
  const [reason, setReason] = useState(''), [typed, setTyped] = useState(''), [err, setErr] = useState(''), [busy, setBusy] = useState(false), [extra, setExtra] = useState<Row>({});
  const close = () => { setAsk(null); setReason(''); setTyped(''); setErr(''); setExtra({}); };
  const node = ask && <Dialog title={ask.title} onClose={close}>
    <form className="acc-form" onSubmit={async e => { e.preventDefault(); setBusy(true); setErr('');
      try { await ask.run(reason.trim(), extra); close(); done?.(); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); } }}>
      <div className={`acc-effect${ask.danger ? ' danger' : ''}`}>{ask.effect}</div>
      {ask.extra?.((k, v) => setExtra(x => ({ ...x, [k]: v })), extra)}
      {ask.reason !== false && <label>Reason (kept in the audit trail)<textarea required minLength={3} rows={2} value={reason} onChange={e => setReason(e.target.value)} autoFocus /></label>}
      {ask.typeName && <label>Type <b>{ask.typeName}</b> to confirm<input value={typed} onChange={e => setTyped(e.target.value)} /></label>}
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="acc-actions"><button type="button" onClick={close}>Cancel</button>
        <button className={ask.danger ? 'danger' : 'primary'} disabled={busy || (!!ask.typeName && typed !== ask.typeName)}>{ask.confirm}</button></div>
    </form></Dialog>;
  return [node, a => setAsk(a)];
}

/* X3: one action row for every page — actions on the left, primary first; nothing else on the line. */
export function Bar({ children }: { children?: ReactNode }) {
  return children ? <div className="acc-bar"><span className="acc-bar-actions">{children}</span></div> : null;
}

export function Stats({ items }: { items: [string, ReactNode, string?][] }) {
  return <div className="intel-kpis acc-stats">{items.map(([label, value, tone]) => <div key={label} className={`intel-kpi ${tone ?? ''}`}><small>{label}</small><b>{value ?? '–'}</b></div>)}</div>;
}

export function Empty({ text, children }: { text: string; children?: ReactNode }) {
  return <div className="acc-empty"><p>{text}</p>{children}</div>;
}

/* N11: something is always on screen while a page loads. */
/* 1.43.3: while /me has not answered — loading, or (signed out / server error) a message with what to do, never an endless "Loading…". */
export function MeWait({ what, error }: { what: string; error: string }) {
  if (!error) return <Loading what={what} />;
  if (/sign in|401/i.test(error)) return <div className="cfg-note acc-signedout" role="alert"><strong>You are signed out.</strong> Sign in to see {what}.{' '}
    <button type="button" className="primary" onClick={() => goto('Overview')}>Sign in</button></div>;
  return <p role="alert" className="cfg-error">{what} could not load: {error}. It tries again every minute.</p>;
}
export function Loading({ what = '' }: { what?: string }) {
  return <p className="cfg-note acc-loading" role="status">Loading{what ? ` ${what}` : ''}…</p>;
}

export function Tabs({ tabs, value, set }: { tabs: [string, string][]; value: string; set: (v: string) => void }) {
  return <div className="acc-tabs" role="tablist">{tabs.map(([id, label]) =>
    <button key={id} role="tab" aria-selected={value === id} className={value === id ? 'on' : ''} onClick={() => set(id)}>{label}</button>)}</div>;
}

/* X4: one word per status everywhere. X10: status pills have a dot; kind pills are outlined, so the two never look alike. */
const STATUS: Record<string, [string, string]> = {
  ACTIVE: ['Active', 'ok'], APPROVED: ['Approved', 'ok'], PROPOSED: ['Waiting approval', 'warn'], REQUESTED: ['Waiting', 'warn'], INVITED: ['Invited', 'warn'],
  SUSPENDED: ['Suspended', 'off'], ENDED: ['Removed', 'off'], ARCHIVED: ['Archived', 'off'], DELETED: ['Deleted', 'live'], REJECTED: ['Refused', 'off'],
  DISABLED: ['Locked', 'live'], LOCKED: ['Locked', 'live'], FAILED: ['Failed', 'live'], SWITCHED: ['Done', 'ok'], ROLLED_BACK: ['Rolled back', 'ok'], RUNNING: ['Running', 'warn'],
  PENDING: ['Pending', 'warn'], USED: ['Used', 'ok'], REVOKED: ['Revoked', 'off'], EXPIRED: ['Expired', 'off'], CLOSED: ['Closed', 'off'] };
export const statusWord = (s: string) => STATUS[s]?.[0] ?? nice(s);
export const status = (s: string) => <span className={`acc-status ${STATUS[s]?.[1] ?? ''}`}>{statusWord(s)}</span>;
export const kindWord = (k: string, family?: boolean) => family ? 'Family' : k === 'FIRM' ? 'Firm' : k === 'INDIVIDUAL' ? 'Individual' : k === 'FAMILY' ? 'Family' : nice(k);
export const kind = (k: string, family?: boolean) => <span className="acc-kind">{kindWord(k, family)}</span>;
export const tag = (text: string, tone = '') => <span className={`acc-kind ${tone}`}>{text}</span>;
export const nice = (s: string) => String(s ?? '').toLowerCase().replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
export const iso = (local: string) => local ? new Date(local).toISOString() : null;

/* X8: a date with its time zone; an empty value is "–", a sign-in that never happened is "Never". */
const zoneAbbr = (d: Date) => { try { return new Intl.DateTimeFormat('en-GB', { timeZoneName: 'short' }).formatToParts(d).find(p => p.type === 'timeZoneName')?.value ?? ''; } catch { return ''; } };
export const when = (v?: string | null, never = '–') => { if (!v) return never; const d = new Date(v); return Number.isNaN(d.getTime()) ? String(v) : `${fmtTime(v)} ${zoneAbbr(d)}`.trim(); };
export const day = (v?: string | null) => v ? String(v).slice(0, 10) : '–';

export const CURRENCIES = ['USD', 'EUR', 'GBP', 'INR', 'JPY', 'CHF', 'AUD', 'CAD', 'SGD', 'HKD', 'AED', 'SAR', 'CNY', 'NZD', 'SEK', 'NOK', 'DKK', 'ZAR', 'BRL', 'MXN', 'KRW', 'TWD', 'THB', 'MYR', 'IDR', 'PHP', 'TRY', 'PLN', 'ILS', 'USDT', 'BTC'];
export function CurrencySelect({ value, set, disabled, label = 'Currency' }: { value: string; set: (v: string) => void; disabled?: boolean; label?: string }) {
  const list = CURRENCIES.includes(value) || !value ? CURRENCIES : [value, ...CURRENCIES];
  return <select aria-label={label} disabled={disabled} value={value} onChange={e => set(e.target.value)}>{list.map(c => <option key={c} value={c}>{c}</option>)}</select>;
}
export const TIME_ZONES: string[] = (() => { try { return (Intl as unknown as { supportedValuesOf(k: string): string[] }).supportedValuesOf('timeZone'); } catch { return ['UTC', 'Europe/London', 'Asia/Kolkata', 'America/New_York', 'Asia/Singapore', 'Asia/Dubai', 'Asia/Tokyo']; } })();
export const LANGUAGES: [string, string][] = [['en', 'English'], ['hi', 'Hindi'], ['ar', 'Arabic'], ['zh', 'Chinese'], ['fr', 'French'], ['de', 'German'], ['es', 'Spanish'], ['ja', 'Japanese'], ['pt', 'Portuguese'], ['ru', 'Russian']];

/* X5: one header for a person, an organisation and My account: breadcrumb, name, a line of facts, pills, actions. */
export function DetailHeader({ crumbs, title, sub, pills, actions }: { crumbs?: [string, (() => void) | null][]; title: ReactNode; sub?: ReactNode; pills?: ReactNode; actions?: ReactNode }) {
  return <header className="acc-head">
    {crumbs && <nav className="acc-crumbs" aria-label="Breadcrumb">{crumbs.map(([label, go], i) => <span key={i}>{go ? <button className="linkish" onClick={go}>{label}</button> : <span aria-current="page">{label}</span>}{i < crumbs.length - 1 && <span aria-hidden="true"> › </span>}</span>)}</nav>}
    <div className="acc-head-main"><div className="acc-head-title"><h2>{title}</h2>{pills && <span className="acc-head-pills">{pills}</span>}</div>
      {actions && <span className="acc-bar-actions">{actions}</span>}</div>
    {sub && <p className="acc-head-sub">{sub}</p>}
  </header>;
}

/* X7: destructive actions sit apart, at the end, each with what it does. */
export function DangerZone({ items }: { items: ([ReactNode, ReactNode] | null | false)[] }) {
  const list = items.filter(Boolean) as [ReactNode, ReactNode][];
  if (!list.length) return null;
  return <section className="acc-danger" aria-label="Danger zone"><h4>Danger zone</h4>
    <table className="cfg-table acc-table"><tbody>{list.map(([what, button], i) => <tr key={i}><td>{what}</td><td className="acc-actions">{button}</td></tr>)}</tbody></table></section>;
}

/* T20/O10: sortable columns. */
export function useSort<T extends Row>(rows: T[], initial: string, get: Record<string, (r: T) => unknown>): [T[], (key: string, label: ReactNode, cls?: string) => ReactNode] {
  const [by, setBy] = useState(initial), [dir, setDir] = useState(1);
  const sorted = useMemo(() => [...rows].sort((a, b) => { const f = get[by]; if (!f) return 0; const x = f(a), y = f(b);
    return (x == null ? 1 : y == null ? -1 : typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y))) * dir; }), [rows, by, dir]); // eslint-disable-line react-hooks/exhaustive-deps
  const th = (key: string, label: ReactNode, cls = '') => <th className={`${cls} acc-sort`} aria-sort={by === key ? (dir === 1 ? 'ascending' : 'descending') : 'none'}>
    <button type="button" onClick={() => { if (by === key) setDir(-dir); else { setBy(key); setDir(1); } }}>{label}{by === key ? (dir === 1 ? ' ▲' : ' ▼') : ''}</button></th>;
  return [sorted, th];
}

export function downloadCsv(name: string, header: string[], rows: unknown[][]) {
  const text = [header, ...rows].map(l => l.map(x => `"${String(x ?? '').replace(/"/g, '""')}"`).join(',')).join('\n');
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' })); a.download = name; a.click();
}

export function Copy({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return <button type="button" onClick={() => { void navigator.clipboard?.writeText(text).then(() => setDone(true)).catch(() => setDone(false)); }}>{done ? 'Copied' : label}</button>;
}

/* A secret shown once, with copy (and a link where there is one). */
export function OneTime({ code, link, note }: { code: string; link?: string; note?: ReactNode }) {
  return <div className="acc-effect">{note}
    {link && <><small>Invitation link</small><code className="acc-secret">{link}</code><span className="acc-actions"><Copy text={link} label="Copy link" /></span></>}
    <small>Code</small><code className="acc-secret">{code}</code><span className="acc-actions"><Copy text={code} label="Copy code" /></span>
    <small>Shown once: copy it now.</small></div>;
}

/* N5: re-selecting a section in the side list (or the explorer) takes a detail page back to its list. */
export function useBackToList(section: string, back: () => void) {
  useEffect(() => {
    const on = (e: Event) => { const d = (e as CustomEvent).detail as { view?: string; section?: string }; if (d?.view === 'Access' && d.section === section) back(); };
    window.addEventListener('corei-section-reselect', on); window.addEventListener('corei-goto', on);
    return () => { window.removeEventListener('corei-section-reselect', on); window.removeEventListener('corei-goto', on); };
  }, [section]); // eslint-disable-line react-hooks/exhaustive-deps
}

export const showPassword = (on: boolean) => on ? 'text' : 'password';
/* L6: how strong a password looks (length and kinds of characters); the server's rule (at least the platform minimum,
 * not a known breached password) decides. */
export function strength(p: string): [number, string] {
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(r => r.test(p)).length;
  const score = Math.min(4, Math.floor(p.length / 4) + kinds - 1);
  return [Math.max(0, score), ['Very weak', 'Weak', 'Fair', 'Good', 'Strong'][Math.max(0, score)]];
}
export function PasswordFields({ value, set, min, again, setAgain, label = 'Password' }: { value: string; set: (v: string) => void; min: number; again: string; setAgain: (v: string) => void; label?: string }) {
  const [show, setShow] = useState(false);
  const [score, word] = strength(value);
  return <>
    <label>{label}<span className="acc-pw"><input required minLength={min} type={showPassword(show)} autoComplete="new-password" value={value} onChange={e => set(e.target.value)} />
      <button type="button" className="linkish" onClick={() => setShow(!show)} aria-pressed={show}>{show ? 'Hide' : 'Show'}</button></span>
      <span className={`acc-strength s${score}`} aria-live="polite">{value ? `${word} · ` : ''}at least {min} characters; a known breached password is refused</span></label>
    <label>{label} again<input required type={showPassword(show)} autoComplete="new-password" value={again} onChange={e => setAgain(e.target.value)} />
      {again && again !== value && <span className="cfg-error">The two passwords differ.</span>}</label>
  </>;
}

export { api };
