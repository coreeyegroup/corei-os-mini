/*
 * Execute panel (0.79.0): the order ticket, inline in every workspace template, pre-filled from what the template found.
 *
 * Why it exists: each template ended in "open Execution" — the trader had to leave the decision, find the ticket and
 * retype instrument, side, prices and stops. The owner asked for execution to be open in every template.
 * Purpose: one compact ticket used by the Execution intelligence workspace (the plan), the research workspace (a scan
 * result) and every deployment desk (its accounts and instruments): account, paper or real, side, quantity, market or
 * limit, stop-loss and take-profit, reason; one press for paper, a second confirming press for a real order (LIVE says
 * so in red); the same idempotent ticket key so a double press is one order; the result with a link to the order.
 * Must never: bypass the server (orders go through POST /api/trading/orders: risk check, kill switches, order-sending
 * switch, LIVE second-person rule), send a real order on one press, or pick an account or quantity the trader did not see.
 * Dependencies: Configuration (api), StageShell (useData), nav (openOrder, openScopedTicket). Consumers: ExecutionWorkspace,
 * WorkspaceControl, DeskControl.
 * Architectural position: UI over the existing OMS ticket (trading/oms.py: ticket).
 */
import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { api } from './Configuration';
import { useData, type Row } from './StageShell';
import { openOrder, openScopedTicket, type TicketOrigin } from './nav';

export type Preset = { instrument_id?: string | null; symbol?: string | null; account_id?: string | null; side?: 'BUY' | 'SELL' | null; quantity?: string | null;
  order_type?: 'MARKET' | 'LIMIT'; limit_price?: string | null; stop_loss?: string | null; take_profit?: string | null; reason?: string;
  origin?: TicketOrigin };

const key = () => `ws-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

export default function ExecutePanel({ preset, accountIds, instrumentIds, title = 'Execute', onClose }: {
  preset: Preset; accountIds?: string[]; instrumentIds?: string[]; title?: string; onClose?: () => void;
}) {
  const [accountsData] = useData<Row>('config/accounts', 0), [instrumentsData] = useData<Row>('config/instruments', 0);
  const accounts: Row[] = (accountsData?.items ?? []).filter((a: Row) => !accountIds?.length || accountIds.includes(a.id));
  const instruments: Row[] = (instrumentsData?.items ?? []).filter((i: Row) => !instrumentIds?.length || instrumentIds.includes(i.id));
  const presetInstrument = preset.instrument_id ?? instruments.find(i => i.symbol === preset.symbol)?.id ?? '';
  const start = useMemo(() => ({ mode: 'PAPER', account_id: preset.account_id && accounts.some(a => a.id === preset.account_id) ? preset.account_id : '',
    instrument_id: presetInstrument, side: preset.side ?? 'BUY', quantity: preset.quantity ?? '', order_type: preset.order_type ?? 'MARKET', limit_price: preset.limit_price ?? '',
    stop_loss: preset.stop_loss ?? '', take_profit: preset.take_profit ?? '', reason: preset.reason ?? '', origin: preset.origin }),
    // a new preset (another plan or row) starts a new ticket
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [JSON.stringify(preset), presetInstrument, accounts.length]);
  const [f, setF] = useState<Row>(start), [k, setK] = useState(key()), [confirm, setConfirm] = useState(false), [out, setOut] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => { setF(start); setK(key()); setConfirm(false); setOut(null); setErr(''); }, [start]);
  const newTicket = () => { setK(key()); setOut(null); setErr(''); setConfirm(false); };
  const set = (patch: Row) => { setF({ ...f, ...patch }); setConfirm(false); if (out) newTicket(); };
  const acct = accounts.find(a => a.id === f.account_id), ins = instruments.find(i => i.id === f.instrument_id);
  const real = f.mode === 'BROKER', live = real && acct?.environment === 'LIVE';
  const send = async (e: FormEvent) => {
    e.preventDefault(); setErr('');
    if (busy) return;
    if (real && !confirm) { setConfirm(true); return; }
    setConfirm(false); setBusy(true);
    try {
      const o = await api('trading/orders', 'POST', { mode: f.mode, account_id: f.account_id, instrument_id: f.instrument_id, side: f.side, quantity: f.quantity,
        order_type: f.order_type, limit_price: f.order_type === 'LIMIT' ? f.limit_price : null, stop_price: null,
        stop_loss: f.stop_loss || null, take_profit: f.take_profit || null, time_in_force: 'GTC', ticket_key: k, reason: f.reason, origin: f.origin });
      setOut(o);
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  return <section className="exec-panel" aria-label={title}>
    <header><b>{title}</b>{onClose && <button type="button" aria-label="Close execute" onClick={onClose}>✕</button>}</header>
    <form onSubmit={send}>
      <div className="exec-row">
        <label>Account <select aria-label="Execute account" required value={f.account_id} onChange={e => set({ account_id: e.target.value })}>
          <option value="">Choose…</option>{accounts.map(a => <option key={a.id} value={a.id}>{a.code} · {a.environment ?? ''}{a.trading_permission && a.trading_permission !== 'TRADING' ? ' · data only' : ''}</option>)}</select></label>
        <label>Order goes to <select aria-label="Execute mode" value={f.mode} onChange={e => set({ mode: e.target.value })}>
          <option value="PAPER">Paper (COREI fills it)</option><option value="BROKER">Real (sent to the broker)</option></select></label>
        <label>Instrument <select aria-label="Execute instrument" required value={f.instrument_id} onChange={e => set({ instrument_id: e.target.value })}>
          <option value="">Choose…</option>{instruments.map(i => <option key={i.id} value={i.id}>{i.symbol}</option>)}</select></label>
        <label>Side <select aria-label="Execute side" value={f.side} onChange={e => set({ side: e.target.value })}><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label>
        <label>Quantity <input aria-label="Execute quantity" required inputMode="decimal" pattern="[0-9]+([.][0-9]+)?" placeholder="lots" value={f.quantity} onChange={e => set({ quantity: e.target.value })} /></label>
      </div>
      <div className="exec-row">
        <label>Type <select aria-label="Execute type" value={f.order_type} onChange={e => set({ order_type: e.target.value })}><option value="MARKET">Market</option><option value="LIMIT">Limit</option></select></label>
        {f.order_type === 'LIMIT' && <label>Limit price <input aria-label="Execute limit" required inputMode="decimal" value={f.limit_price} onChange={e => set({ limit_price: e.target.value })} /></label>}
        <label>Stop-loss <input aria-label="Execute stop loss" inputMode="decimal" value={f.stop_loss} onChange={e => set({ stop_loss: e.target.value })} /></label>
        <label>Take-profit <input aria-label="Execute take profit" inputMode="decimal" value={f.take_profit} onChange={e => set({ take_profit: e.target.value })} /></label>
        <label className="exec-reason">Reason <input aria-label="Execute reason" maxLength={500} value={f.reason} onChange={e => set({ reason: e.target.value })} /></label>
      </div>
      {real && <p className={live ? 'cfg-error' : 'cfg-note'}>{live ? 'LIVE account: real money. ' : 'Real order on a demo account. '}It goes through the risk check and only when order sending is on
        for this environment{live ? '; a manual LIVE order waits for a second person unless your Go LIVE choice says otherwise' : ''}.</p>}
      {confirm && <p role="alert" className="cfg-error">Send {f.side} {f.quantity} {ins?.symbol ?? ''} {f.order_type.toLowerCase()}{f.order_type === 'LIMIT' ? ` at ${f.limit_price}` : ''} to the broker on {acct?.code ?? ''}? Press again to confirm.</p>}
      <div className="exec-row">
        <button className={real ? 'danger' : 'primary'} disabled={busy}>{busy ? 'Sending…' : real ? (confirm ? 'Confirm: send the real order' : 'Place real order') : 'Place paper order'}</button>
        <button type="button" disabled={busy || !f.account_id || !f.instrument_id} onClick={() => openScopedTicket({
          account_id: f.account_id, instrument_id: f.instrument_id, mode: f.mode, side: f.side, quantity: f.quantity,
          order_type: f.order_type, limit_price: f.limit_price, stop_loss: f.stop_loss, take_profit: f.take_profit,
          time_in_force: 'GTC', reason: f.reason, origin: f.origin, ticket_key: k,
        })}>Open the full ticket ↗</button>
        {(out || err) && <button type="button" disabled={busy} onClick={newTicket}>Start a new ticket</button>}
      </div>
    </form>
    {err && <p role="alert" className="cfg-error">{err}</p>}
    {out && <div role="status">{(out.legs ?? [out]).map((o: Row) => <p key={o.id ?? o.client_order_id}><b>{o.duplicate ? 'Already placed (same ticket): ' : ''}{o.side} {o.quantity}</b> → {o.state}
      {o.avg_fill_price ? ` at ${o.avg_fill_price}` : ''}{o.hold_for_approval ? ' · waiting for a second person' : ''}
      {o.id && <> <button type="button" className="link" onClick={() => openOrder(o.id)}>Inspect order</button></>}</p>)}
      {(out.reasons ?? []).length > 0 && <ul>{out.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>}</div>}
  </section>;
}
