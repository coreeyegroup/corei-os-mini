/** Operator-facing read-only account view. The API independently checks every account grant. */
import { useEffect, useState, type ReactNode } from 'react';
import { api, ChangePassword, TwoFactor, type Session } from './Configuration';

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
        if (epoch === request) setSession(value.account_scoped || value.mfa_setup_required ? value : null);
      }).catch(() => { if (epoch === request) setSession(null); });
    };
    check();
    window.addEventListener('corei-session', check);
    return () => { request++; window.removeEventListener('corei-session', check); };
  }, [revision]);
  // 1.13.0: a privileged user who must set up two-factor sign-in sees only that until it is done.
  if (session?.mfa_setup_required) return <main className="content cfg-signin"><h1>Two-factor sign-in</h1>
    <TwoFactor session={session} done={() => window.dispatchEvent(new Event('corei-session'))} /></main>;
  return session ? <AssignedAccounts key={session.username} session={session} reload={() => setRevision(value => value + 1)} /> : children;
}
