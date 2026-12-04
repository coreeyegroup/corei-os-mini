/*
 * Next steps (0.77.0): every block says what to do next, and refusals come with a way to fix them.
 *
 * Why it exists: a refusal used to arrive as one joined sentence of rule codes ("… has no MAX_ORDER_NOTIONAL …; four-eyes
 * rule is MANUAL …") with no button, and the fixes lived on four screens. A trader could not tell what to do.
 * Purpose: NextStep — one line, "Next: <what> <button>"; Blockers — each blocker in plain words with a Fix-it button to the
 * exact place; BlockerPanel — shows the blockers of any refused request, wherever it happened (api() raises the event);
 * GoLive — the pre-LIVE checklist where each step is fixed in place (risk limits per account, the second-person check,
 * an alert channel), then the LIVE switch.
 * Must never: turn LIVE on by itself, weaken a rule, or hide a blocker it cannot fix (it then says where to go).
 * Dependencies: Configuration (api, roles), ConfigControls (Alerts), nav (goto, openRef). Consumers: App, Configuration,
 * DeskControl, WorkspaceControl, StrategyStudio, MarketData.
 * Architectural position: shared UI; the rules and their wording live in the backend (trading.readiness, trading.risk).
 */
import { useEffect, useState } from 'react';
import { api, type Row } from './Configuration';
import { Alerts } from './ConfigControls';
import { goto, openRef, type Ref } from './nav';
import type { View } from './layout';

export type Blocker = { code?: string; title?: string; detail: string; fix?: string; goto?: { view: View; section?: string } | null; ref?: Ref | null };

/** One line that answers "what now?". */
export function NextStep({ text, action, onAction, tone = 'todo', label = 'Next' }: {
  text: string; action?: string; onAction?: () => void; tone?: 'todo' | 'done' | 'wait'; label?: string;
}) {
  return <p className={`next-step ${tone}`} aria-label="Next step"><b>{label}:</b> <span>{text}</span>
    {action && onAction && <button type="button" className={tone === 'todo' ? 'primary' : undefined} onClick={onAction}>{action} →</button>}</p>;
}

const fixIt = (b: Blocker) => { if (!openRef(b.ref, b.title)) if (b.goto) goto(b.goto.view, b.goto.section); };

/** Blockers in plain words, each with the way to fix it. */
export function Blockers({ items, title }: { items: Blocker[]; title?: string }) {
  if (!items.length) return null;
  return <div className="blockers" role="alert">{title && <b>{title}</b>}
    <ol>{items.map((b, i) => <li key={i}><span><b>{b.title ?? b.detail}</b>{b.title && <> — {b.detail}</>}{b.fix && <small> {b.fix}</small>}</span>
      {(b.goto || b.ref) && <button type="button" onClick={() => fixIt(b)}>Fix it →</button>}</li>)}</ol></div>;
}

/** The blockers of the last refused request, wherever it was made (api() raises 'corei-blockers'). */
export function BlockerPanel() {
  const [state, setState] = useState<{ message: string; items: Blocker[] } | null>(null);
  useEffect(() => {
    const on = (e: Event) => setState((e as CustomEvent).detail);
    window.addEventListener('corei-blockers', on);
    return () => window.removeEventListener('corei-blockers', on);
  }, []);
  if (!state) return null;
  return <aside className="blocker-panel" aria-label="What to fix">
    <header><b>{state.message}</b><button type="button" aria-label="Close" onClick={() => setState(null)}>✕</button></header>
    <Blockers items={state.items} />
    <small>Fix each item, then try again. Nothing was changed.</small>
  </aside>;
}

type Limit = { kinds: string[]; kind: string; value: string };
// The settings form saves its core fields together (trading_api.SettingsIn); they are sent back unchanged.
const SETTINGS_REQUIRED = ['runtime_enabled', 'max_quote_age_seconds', 'max_spread_atr_pct', 'block_on_event', 'min_strength', 'decision_mode', 'agree_count',
  'paper_slippage_ticks', 'default_capital'];

function ReleaseCoverage({ coverage }: { coverage?: Row }) {
  if (!coverage) return null;
  const timestamp = (value: string) => new Date(value).toLocaleString();
  const words = (value: string) => value.toLowerCase().replaceAll('_', ' ');
  return <details>
    <summary>Release evidence and coverage</summary>
    <p>Setup rules cover configured LIVE accounts, instruments and strategies. An action evaluates the scope it touches.</p>
    <ul>{coverage.setup.map((g: Row) => <li key={g.id}>{g.name} · {words(g.level)} · {words(g.state)}
      {' '}<button type="button" onClick={() => goto(g.goto.view, g.goto.section)}>Open {g.name}</button></li>)}</ul>
    <p>LIVE order sending is {coverage.order_sending.enabled ? 'on' : 'off'}.
      {coverage.order_sending.platform_blocked && ' Platform mode blocks LIVE sending.'}</p>
    <h4>Broker reconciliation per LIVE trading account</h4>
    {coverage.broker_comparisons.length === 0 && <p>No LIVE trading account is configured.</p>}
    {coverage.broker_comparisons.map((r: Row) => <div key={r.code}>
      <p><b>{r.code}</b> · {r.at ? `${words(r.status)} at ${timestamp(r.at)}` : 'no broker comparison recorded'}
        {' '}· {r.open_breaks} open breaks · {r.unknown_orders} unknown orders</p>
      {r.interval_from && r.interval_to && <p>Reported history interval {timestamp(r.interval_from)} to {timestamp(r.interval_to)}</p>}
      <ul>{['positions', 'deals', 'working_orders', 'cash'].map(k => <li key={k}>
        {words(k)} · {typeof r.coverage?.[k] === 'string' ? words(r.coverage[k]) : 'coverage unavailable'}
      </li>)}</ul>
    </div>)}
    <button type="button" onClick={() => goto('Post-trade', 'overview')}>Open reconciliation</button>
    <h4>Independent sign-offs</h4>
    <ul aria-label="Independent sign-offs">{coverage.external_signoffs.map((e: Row) => <li key={e.id}><b>{e.name}</b> · {words(e.state)}. {e.required}
      {(e.evidence ?? []).map((x: Row) => <small key={x.id} className="cfg-note"> Signed off by {x.verified_by} on {x.observed_on}{x.valid_until ? `, valid until ${x.valid_until}` : ''}: {x.claim}.</small>)}
      {e.state !== 'VERIFIED' && e.evidence_id && <small className="cfg-note"> Record a Review with gap ID <code>{e.evidence_id}</code> in the Evidence register.</small>}</li>)}</ul>
    <button type="button" onClick={() => goto('Configuration', 'evidence')}>Open the Evidence register</button>
  </details>;
}

/** The pre-LIVE checklist: each unmet rule, fixed here. LIVE itself is still switched on by a person, below. */
export function GoLive({ roles, changed }: { roles: string[]; changed: () => void }) {
  const canRisk = roles.includes('RISK_APPROVER');
  const [policy, setPolicy] = useState<Row | null>(null), [settings, setSettings] = useState<Row | null>(null), [kinds, setKinds] = useState<Row>({});
  const [limits, setLimits] = useState<Record<string, Limit[]>>({}), [reason, setReason] = useState('Pre-LIVE risk limits');
  const [waiver, setWaiver] = useState(''), [days, setDays] = useState(30), [alerts, setAlerts] = useState(false);
  const [busy, setBusy] = useState(''), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const load = async () => {
    try {
      const [p, s, l] = await Promise.all([api('config/live-readiness'), api('trading/settings'), api('trading/risk/limits')]);
      setPolicy(p); setSettings(s); setKinds(l.kinds ?? {});
      setLimits(old => Object.fromEntries((p.unmet as Row[]).filter(u => u.step === 'LIMITS').map(u =>
        [u.account_id, old[u.account_id] ?? (u.missing as string[][]).map(g => ({ kinds: g, kind: g[0], value: '' }))])));
    } catch (e) { setError((e as Error).message); }
  };
  useEffect(() => { void load(); }, []);
  const act = async (key: string, fn: () => Promise<unknown>, done: string) => {
    setBusy(key); setError(''); setNotice('');
    try { await fn(); setNotice(done); await load(); changed(); } catch (e) { setError((e as Error).message); } finally { setBusy(''); }
  };
  if (!policy) return <section className="golive" aria-label="Go LIVE checklist"><p className="cfg-note">{error || 'Checking what LIVE needs…'}</p></section>;
  const unmet = policy.unmet as Row[];
  if (!policy.accounts.length) return <section className="golive" aria-label="Go LIVE checklist">
    <NextStep tone="todo" label="LIVE account" text="Add a LIVE account with Trading permission in Setup › Accounts to check its local order policy." />
    <ReleaseCoverage coverage={policy.coverage} />
  </section>;
  const saveLimits = (accountId: string) => act('limits:' + accountId, async () => {
    for (const l of limits[accountId]) await api('trading/risk/limits', 'POST', { scope: 'ACCOUNT', target_id: accountId, kind: l.kind, value: l.value, reason });
  }, 'Limits saved.');
  const setLimit = (accountId: string, i: number, patch: Partial<Limit>) =>
    setLimits({ ...limits, [accountId]: limits[accountId].map((l, n) => n === i ? { ...l, ...patch } : l) });
  return <section className="golive" aria-label="Go LIVE checklist">
    <h3>Local LIVE order policy · {unmet.length ? `${unmet.length} requirement${unmet.length > 1 ? 's' : ''} open` : 'met'}</h3>
    <p className="cfg-note">This policy checks risk limits, approval rules, approver roles and active alert channels for LIVE order sending.</p>
    {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
    {!canRisk && unmet.length > 0 && <p className="cfg-note">These steps need the Risk approver role. Ask a Risk approver, or add the role under Setup › Users & roles.</p>}
    <ol className="golive-steps">
      {unmet.map((u, n) => <li key={n} className="todo">
        <b>{u.title ?? u.detail}</b><p>{u.detail}</p>
        {u.step === 'LIMITS' && limits[u.account_id] && <form onSubmit={e => { e.preventDefault(); void saveLimits(u.account_id); }} className="golive-form">
          {limits[u.account_id].map((l, i) => <label key={i}>
            {l.kinds.length > 1 ? <select aria-label={`Limit type ${i + 1} for ${u.account}`} value={l.kind} onChange={e => setLimit(u.account_id, i, { kind: e.target.value })}>
              {l.kinds.map(k => <option key={k} value={k}>{kinds[k] ?? k}</option>)}</select> : <span>{kinds[l.kind] ?? l.kind}</span>}
            <input aria-label={`${kinds[l.kind] ?? l.kind} for ${u.account}`} required inputMode="decimal" pattern="[0-9]+([.][0-9]+)?" placeholder="amount"
              value={l.value} onChange={e => setLimit(u.account_id, i, { value: e.target.value })} /></label>)}
          <label>Reason <input aria-label="Reason for the limits" required minLength={5} maxLength={500} value={reason} onChange={e => setReason(e.target.value)} /></label>
          <button className="primary" disabled={!canRisk || busy === 'limits:' + u.account_id}>{busy === 'limits:' + u.account_id ? 'Saving…' : `Save limits for ${u.account}`}</button>
          <small>Your amounts, in the account's currency. Change them any time in Risk › Limits.</small></form>}
        {u.step === 'SECOND_PERSON' && <div className="golive-choice">
          <div><button type="button" className="primary" disabled={!canRisk || !!busy || !settings}
            onClick={() => void act('hold', () => api('trading/settings', 'PUT', { ...Object.fromEntries(SETTINGS_REQUIRED.map(k => [k, settings![k]])), live_four_eyes: 'ALL', version: settings!.version, reason: 'Go LIVE: hold every LIVE order until released' }),
              'Every LIVE order now waits in Execution › Orders › Waiting until it is released.')}>Hold every LIVE order until released</button>
            <small>Safest. Strategy orders wait for your click (in single-user mode you may release your own).</small></div>
          <div><input aria-label="Why strategy orders may go automatically" placeholder="Why (at least 5 characters)" value={waiver} onChange={e => setWaiver(e.target.value)} />
            <select aria-label="Waiver days" value={days} onChange={e => setDays(Number(e.target.value))}>{[7, 14, 30].map(d => <option key={d} value={d}>{d} days</option>)}</select>
            <button type="button" disabled={!canRisk || !!busy || waiver.trim().length < 5}
              onClick={() => void act('waive', () => api('config/live-readiness/exceptions', 'POST', { code: 'LIVE_FOUR_EYES_NOT_ALL', reason: waiver.trim(), days }),
                `Recorded. Strategy orders go automatically for ${days} days; renew the waiver before it ends.`)}>Let strategy orders go automatically</button>
            <small>Recorded waiver with your reason; risk limits still check every order. Asks for your password.</small></div></div>}
        {u.step === 'ALERTS' && (alerts ? <div className="golive-alerts"><Alerts canEdit={canRisk || roles.includes('ADMIN')} />
          <button type="button" onClick={() => { setAlerts(false); void load(); }}>Done — check again</button></div>
          : <button type="button" className="primary" onClick={() => setAlerts(true)}>Add an alert channel here</button>)}
        {!['LIMITS', 'SECOND_PERSON', 'ALERTS'].includes(u.step) && u.goto && <button type="button" onClick={() => goto(u.goto.view, u.goto.section)}>Fix it →</button>}
      </li>)}
      {(policy.waived as Row[]).map((w, n) => <li key={'w' + n} className="waived"><b>{w.title ?? w.code}</b>
        <p>Waived until {new Date(w.exception.expires_at).toLocaleDateString()} by {w.exception.approved_by}: {w.exception.reason}</p></li>)}
      <li className={unmet.length ? 'locked' : 'todo'}><b>Turn LIVE order sending on</b>
        <p>{unmet.length ? 'Complete the local policy requirements to request order sending.' : 'The local policy is met. The LIVE card below requests order sending and applies its own controls.'}</p></li>
    </ol>
    <ReleaseCoverage coverage={policy.coverage} />
  </section>;
}
