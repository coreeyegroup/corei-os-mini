/** Operator-facing read-only account view. The API independently checks every account grant. */
import { useEffect, useState, type ReactNode } from 'react';
import { api, ChangePassword, type Session } from './Configuration';
import { TwoFactorPanel } from './AccessMe';

type Account = { id: string; code: string; base_currency: string };
type BookRow = { id: string; symbol: string; mode: string; quantity: string; side?: string; avg_price?: string;
  price?: string; state?: string; created_at?: string; at?: string };
type Book = { accounts: Account[]; positions: BookRow[]; orders: BookRow[]; fills: BookRow[] };
type Column = [string, keyof BookRow];

const positionColumns: Column[] = [['Instrument', 'symbol'], ['Book', 'mode'], ['Quantity', 'quantity'], ['Average price', 'avg_price']];
const orderColumns: Column[] = [['Instrument', 'symbol'], ['Book', 'mode'], ['Side', 'side'], ['Quantity', 'quantity'], ['State', 'state'], ['Created', 'created_at']];
const fillColumns: Column[] = [['Instrument', 'symbol'], ['Book', 'mode'], ['Side', 'side'], ['Quantity', 'quantity'], ['Price', 'price'], ['Time', 'at']];

function BookTable({ title, rows, columns }: { title: string; rows: BookRow[]; columns: Column[] }) {
  return <section>
    <h2>{title}</h2>
    {rows.length ? <div className="cfg-scroll" tabIndex={0} aria-label={title}>
      <table className="cfg-table" aria-label={title}>
        <thead><tr>{columns.map(([label, key]) => <th scope="col" key={key}>{label}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.id}>{columns.map(([, key]) => <td key={key}>{row[key] ?? '—'}</td>)}</tr>)}</tbody>
      </table>
    </div> : <p>No records in this account.</p>}
  </section>;
}

function AssignedAccounts({ session, reload }: { session: Session; reload: () => void }) {
  const [book, setBook] = useState<Book | null>(null);
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [account, setAccount] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [changing, setChanging] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    if (session.must_change_password) return;
    let active = true;
    setError('');
    setBook(null);
    void api(account ? `trading/assigned-books?account_id=${encodeURIComponent(account)}` : 'trading/assigned-books')
      .then((data: Book) => {
        if (!active) return;
        if (account) setBook(data);
        else {
          setAccounts(data.accounts);
          if (data.accounts.length) setAccount(data.accounts[0].id);
        }
      })
      .catch((err: Error) => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [account, refresh, session.must_change_password, session.username]);
  const accountInfo = accounts?.find(item => item.id === account);
  return <main className="content">
    <h1>Assigned accounts</h1>
    <p>Signed in as {session.display_name || session.username}. Account access is read only.</p>
    <div className="cfg-actions">
      {!session.must_change_password && <button type="button" onClick={() => setChanging(true)}>Change password</button>}
      <button type="button" onClick={() => void api('operator/logout', 'POST').catch((err: Error) => setError(err.message))}>Sign out</button>
    </div>
    {error && <p role="alert" className="cfg-error">{error}</p>}
    {session.must_change_password || changing ? <ChangePassword session={session}
      done={() => { setChanging(false); reload(); }} cancel={session.must_change_password ? undefined : () => setChanging(false)} /> :
      <>
        {accounts === null && !error && <p role="status">Loading assigned accounts…</p>}
        {accounts?.length === 0 && <p>No accounts are assigned. Contact your workstation administrator.</p>}
        {!!accounts?.length && <div className="cfg-toolbar">
          <label>Account <select value={account} onChange={event => { setBook(null); setAccount(event.target.value); }}>
            {accounts.map(item => <option key={item.id} value={item.id}>{item.code} · {item.base_currency}</option>)}
          </select></label>
          <button type="button" onClick={() => setRefresh(value => value + 1)}>Refresh</button>
        </div>}
        {account && !book && !error && <p role="status">Loading {accountInfo?.code ?? 'account'}…</p>}
        {book && <><BookTable title="Open positions" rows={book.positions} columns={positionColumns} />
          <BookTable title="Latest orders (up to 100)" rows={book.orders} columns={orderColumns} />
          <BookTable title="Latest fills (up to 100)" rows={book.fills} columns={fillColumns} /></>}
      </>}
  </main>;
}

export function WorkstationAccess({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let request = 0;
    const check = () => {
      const epoch = ++request;
      void api('operator/session').then((value: Session) => {
        let welcome = false;
        try { welcome = window.sessionStorage.getItem('corei.welcome') === '1'; } catch { /* private mode */ }
        if (epoch === request) setSession(value.account_scoped || value.mfa_setup_required || value.must_change_password || welcome ? value : null);
      }).catch(() => { if (epoch === request) setSession(null); });
    };
    check();
    window.addEventListener('corei-session', check);
    return () => { request++; window.removeEventListener('corei-session', check); };
  }, [revision]);
  // 1.38.0 (L4, L5, L7): one welcome flow for every first sign-in — new password (when it was set by someone else),
  // two-factor (when required, or offered), then where to start. An account-scoped observer keeps their own screen.
  let welcome = false;
  try { welcome = window.sessionStorage.getItem('corei.welcome') === '1'; } catch { /* private mode */ }
  if (session && !session.account_scoped && (session.must_change_password || session.mfa_setup_required || welcome))
    return <Welcome session={session} reload={() => window.dispatchEvent(new Event('corei-session'))} />;
  return session ? <AssignedAccounts key={session.username} session={session} reload={() => setRevision(value => value + 1)} /> : children;
}

/* The welcome steps after a first sign-in (1.38.0, L4–L7): who set the temporary password and why, the organisation,
 * the roles given, a new password, two-factor (required or offered, with a QR code), and where to start. */
function Welcome({ session, reload }: { session: Session; reload: () => void }) {
  const w = (session as Session & { welcome?: Record<string, any> }).welcome ?? {};
  const steps = [session.must_change_password && 'password', 'two-factor', 'ready'].filter(Boolean) as string[];
  const [skipped, setSkipped] = useState(false);
  useEffect(() => { try { window.sessionStorage.setItem('corei.welcome', '1'); } catch { /* private mode */ } }, []);   // the steps continue after each reload
  const step = session.must_change_password ? 'password' : session.mfa_setup_required || (!session.mfa_enabled && !skipped) ? 'two-factor' : 'ready';
  const finish = (where?: [string, string]) => { try { window.sessionStorage.removeItem('corei.welcome'); } catch { /* private mode */ }
    reload(); if (where) window.setTimeout(() => window.dispatchEvent(new CustomEvent('corei-goto', { detail: { view: where[0], section: where[1] } })), 50); };
  return <main className="content cfg-signin acc-welcome"><div className="eyebrow">WELCOME</div>
    <h1>Welcome{session.display_name ? `, ${session.display_name}` : ''}</h1>
    <ol className="acc-steps">{steps.map(x => <li key={x} className={x === step ? 'on' : steps.indexOf(x) < steps.indexOf(step) ? 'done' : ''}>{x === 'password' ? 'Your password' : x === 'two-factor' ? 'Two-factor sign-in' : 'Ready'}</li>)}</ol>
    {w.organisation && <p className="cfg-note">You are joining <b>{w.organisation}</b>{(w.roles ?? []).length ? <> as <b>{w.roles.join(', ')}</b></> : null}.</p>}
    {step === 'password' && <><p className="cfg-note">{w.password_set_by ? <>Your password was {w.reset ? 'reset' : 'set'} by <b>{w.password_set_by}</b>{w.password_reason ? ` (${w.password_reason})` : ''}. </> : 'Your password is temporary. '}
      Choose your own to continue; nobody else will know it.</p>
      <ChangePassword session={session} done={reload} />
      <button className="link" onClick={() => void api('operator/logout', 'POST').then(() => window.location.reload())}>Sign out</button></>}
    {step === 'two-factor' && <>{session.mfa_setup_required ? <p className="cfg-note">Your organisation requires two-factor sign-in for your role. Set it up to continue.</p>
      : <p className="cfg-note">Recommended: a code from your phone at each sign-in keeps your account safe even if your password leaks.</p>}
      <TwoFactorPanel required={session.mfa_setup_required} done={reload} />
      {!session.mfa_setup_required && <div className="cfg-actions"><button type="button" onClick={() => setSkipped(true)}>Later</button></div>}</>}
    {step === 'ready' && <><p>You are set up.{w.organisation ? ` ${w.organisation} is open.` : ''} Where would you like to start?</p>
      <div className="cfg-actions"><button className="primary" onClick={() => finish()}>Continue</button><button onClick={() => finish(['Overview', ''])}>Home</button><button onClick={() => finish(['Access', 'me'])}>My account</button>
        <button onClick={() => finish(['Access', 'members'])}>Team</button><button onClick={() => finish(['Configuration', 'guide'])}>Setup guide</button></div></>}
  </main>;
}
